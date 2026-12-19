#include "Crystal.h"
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QPainter>
#include <chrono>
#include <ctime>
#include <sys/resource.h>

int main(int argc,char **argv) {
    auto display=eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA,EGL_DEFAULT_DISPLAY,nullptr);
    if(!eglInitialize(display,nullptr,nullptr)) qFatal("No surfaceless EGL");
    EGLint options[]={EGL_CONTEXT_CLIENT_VERSION,3,EGL_NONE};
    auto context=eglCreateContext(display,EGL_NO_CONFIG_KHR,EGL_NO_CONTEXT,options);
    if(!eglMakeCurrent(display,EGL_NO_SURFACE,EGL_NO_SURFACE,context)) qFatal("No GLES 3");
    fprintf(stderr,"Renderer %s\n",glGetString(GL_RENDERER));
    Crystal::Lens lens;
    QString mode=argc>1?argv[1]:"movie";
    QString deck=argc>2?argv[2]:"vaporwave";
    bool pale=deck=="pale";
    bool portrait=mode.endsWith("-large.png");
    bool quick=mode=="repeat";
    bool wake=mode=="wake" || quick;
    if(mode!="movie" && mode!="idle" && !wake && mode!="cost" && argc!=4) {
        fprintf(stderr,"Expected movie, wake, repeat, idle, cost, or an output PNG path followed by Deck and seconds.\n");
        return 1;
    }
    QString path="longboard/decks/"+(pale?"vaporwave":deck)+"/";
    QFile file(path+"deck.json");
    if(!file.open(QIODevice::ReadOnly)) return 1;
    auto palette=QJsonDocument::fromJson(file.readAll()).object()["palette"].toObject();
    auto colors=palette["rainbow"].toArray();
    if(colors.size()<3) return 1;
    QColor hot(colors.at(1).toString()),cold(colors.last().toString()),sun(colors.first().toString());
    QList<QColor> facets;
    if(deck=="zalgo") {
        cold=QColor(palette["accent"].toString());
        hot=QColor(palette["accent2"].toString());
    }
    if(deck=="golden-era") {
        for(auto c:colors) facets.append(QColor(c.toString()));
        cold=QColor(palette["accent"].toString());
        hot=QColor(palette["accent2"].toString());
        sun=facets.at(2);
    }
    if(deck=="hellfire") sun=QColor("#ffab46");
    QImage paper(pale?"longboard/decks/hyperborea/wallpaper-2.jpg":path+"wallpaper.jpg");
    if(paper.isNull()) return 2;
    paper=paper.scaledToWidth(portrait?4096:2048,Qt::SmoothTransformation);
    if(pale) {
        QPainter p(&paper);
        p.fillRect(paper.rect(),QColor(242,250,255,190));
    }
    QImage image=(portrait?paper.copy(608,0,2880,864):paper.copy(304,pale?430:0,1440,360))
                    .convertToFormat(QImage::Format_RGBA8888);
    GLuint textures[2],target;
    glGenTextures(2,textures);
    for(auto id:textures) {
        glBindTexture(GL_TEXTURE_2D,id);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,image.width(),image.height(),0,GL_RGBA,GL_UNSIGNED_BYTE,image.constBits());
    }
    glGenFramebuffers(1,&target);
    glBindFramebuffer(GL_FRAMEBUFFER,target);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,textures[1],0);
    if(glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE) return 3;
    auto draw=[&](float t,int factor) {
        lens.draw(textures[0],image.size(),{factor==1?180:900,180},factor*7.f/6.f,t,hot,cold,sun,facets);
    };
    if(mode=="cost") {
        draw(8,1);
        glFinish();
        for(float start:{-1.f,0.f,8.f}) {
            auto begin=std::clock();
            auto wall=std::chrono::steady_clock::now();
            for(int i=0;i<96;++i) draw(start<0?start:start+i/15.f,1);
            glFinish();
            double elapsed=std::chrono::duration<double>(std::chrono::steady_clock::now()-wall).count();
            rusage usage{};
            getrusage(RUSAGE_SELF,&usage);
            fprintf(stderr,"start %.1f: %.3f ms CPU/frame, %.3f ms elapsed/frame, RSS peak %ld KiB\n",
                start,(std::clock()-begin)*1000./CLOCKS_PER_SEC/96,elapsed*1000/96,usage.ru_maxrss);
        }
        return glGetError()!=GL_NO_ERROR;
    }
    bool video=mode=="movie" || mode=="idle" || wake;
    const int count=mode=="movie"?1272:mode=="idle"?1080:quick?36:wake?192:1;
    int start=0,end=count;
    if(video && argc==5) {
        start=QString(argv[3]).toInt();
        end=QString(argv[4]).toInt();
        if(start<0 || start>=end || end>count) return 1;
    }
    for(int n=start;n<end;++n) {
        float t=video?n/24.f+(mode=="idle"?Crystal::Cue::settled:0.f):QString(argv[3]).toFloat();
        if(quick) t=Crystal::Cue::repeatTime(t);
        if(portrait) {
            lens.draw(textures[0],image.size(),{1440,432},10.5f,t,hot,cold,sun,facets);
        } else {
            draw(t,1);
            draw(t,3);
        }
        glReadPixels(0,0,image.width(),image.height(),GL_RGBA,GL_UNSIGNED_BYTE,image.bits());
        if(glGetError()!=GL_NO_ERROR) return 4;
        if(!video) return image.save(mode)?0:5;
        if(fwrite(image.bits(),1,image.sizeInBytes(),stdout)!=size_t(image.sizeInBytes())) return 6;
    }
}
