// Offscreen GLES worker. One request produces one frame. No timer, display
// connection, compositor surface or access to the user's screen.
#include "Crystal.h"
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include "../../core/lib/offscreen_egl.h"
#include <GLES2/gl2ext.h>
#include <gbm.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <QtEndian>
#include <QCoreApplication>
#include <QDate>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QPainter>
#include <QSaveFile>
#include <QUrl>
#include <cmath>
#include <ctime>

namespace {
constexpr int W=324,H=88;

bool context(bool benchmark) {
    EGLDisplay display;
    if(benchmark) {
        int fd=open("/dev/dri/renderD128",O_RDWR|O_CLOEXEC);
        if(fd<0) return false;
        auto gbm=gbm_create_device(fd);
        if(!gbm) return false;
        display=eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR,gbm,nullptr);
        if(!eglInitialize(display,nullptr,nullptr)) return false;
    } else {
        display=bros_offscreen_display();
        if(!display) return false;
    }
    EGLint attributes[]={EGL_CONTEXT_CLIENT_VERSION,3,EGL_NONE};
    auto ctx=eglCreateContext(display,bros_offscreen_config(display,EGL_OPENGL_ES3_BIT),EGL_NO_CONTEXT,attributes);
    return eglMakeCurrent(display,EGL_NO_SURFACE,EGL_NO_SURFACE,ctx);
}

struct Frame {
    Crystal::Lens lens;
    QImage image{W,H,QImage::Format_RGBA8888};
    QColor hot{"#ff2bd6"},cold{"#00e8ff"},sun{"#00e8ff"};
    QList<QColor> facets;
    GLuint black,output,fbo;
    int files[2]={memfd_create("crystal",MFD_CLOEXEC),memfd_create("crystal",MFD_CLOEXEC)};
    int index=0;
    // BITMAPV4HEADER with straight RGBA masks. Qt reads this without
    // deflating or filtering a PNG. A negative height means top-down.
    static constexpr int header=122;
    bool initializeFiles() {
        uchar bmp[header]={ 'B','M' };
        qToLittleEndian<quint32>(header+W*H*4,bmp+2);
        qToLittleEndian<quint32>(header,bmp+10);
        qToLittleEndian<quint32>(108,bmp+14);
        qToLittleEndian<quint32>(W,bmp+18);
        qToLittleEndian<qint32>(-H,bmp+22);
        qToLittleEndian<quint16>(1,bmp+26);
        qToLittleEndian<quint16>(32,bmp+28);
        qToLittleEndian<quint32>(3,bmp+30);
        qToLittleEndian<quint32>(W*H*4,bmp+34);
        for(int i=0;i<4;i++) qToLittleEndian<quint32>(255u<<(8*i),bmp+54+i*4);
        qToLittleEndian<quint32>(0x73524742,bmp+70);
        for(int fd:files)
            if(fd<0 || pwrite(fd,bmp,header,0)!=header) return false;
        return true;
    }
    Frame() {
        glGenTextures(1,&black);
        glBindTexture(GL_TEXTURE_2D,black);
        GLuint zero=0;
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,&zero);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
        glGenTextures(1,&output);
        glBindTexture(GL_TEXTURE_2D,output);
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,W,H,0,GL_RGBA,GL_UNSIGNED_BYTE,nullptr);
        glGenFramebuffers(1,&fbo);
        glBindFramebuffer(GL_FRAMEBUFFER,fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,output,0);
        if(glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE)
            qFatal("No crystal frame target");
    }
    void palette(QJsonObject deck) {
        auto colors=deck["rainbow"].toArray();
        if(colors.size()<3) return;
        facets.clear();
        sun=QColor(colors.first().toString());
        hot=QColor(colors.at(1).toString());
        cold=QColor(colors.last().toString());
        if(colors.size()==7 || deck["accent2"].toString().toLower()=="#ff2bd6") {
            cold=QColor(deck["accent"].toString());
            hot=QColor(deck["accent2"].toString());
            if(colors.size()==7) {
                for(auto c:colors) facets.append(QColor(c.toString()));
                sun=facets.at(2);
            }
        }
    }
    void draw(float t,Crystal::State state) {
        state.overlay=true;
        lens.draw(black,{W,H},{W/2,H/2},7.f/6.f,t,hot,cold,sun,facets,state);
    }
    // Qt's software renderer consumes ordinary images. Alternate two
    // anonymous files. File descriptors disappear even on abrupt shutdown.
    QString publish() {
        glReadPixels(0,0,W,H,GL_RGBA,GL_UNSIGNED_BYTE,image.bits());
        if(glGetError()!=GL_NO_ERROR) return {};
        int fd=files[index^=1];
        if(pwrite(fd,image.constBits(),image.sizeInBytes(),header)!=image.sizeInBytes()) return {};
        return QString("/proc/%1/fd/%2").arg(getpid()).arg(fd);
    }
};

int measure(Frame &frame) {
    printf("Renderer %s, 280x56, transport %dx%d\n",glGetString(GL_RENDERER),W,H);
    if(!QByteArray((const char*)glGetString(GL_EXTENSIONS)).split(' ').contains("GL_EXT_disjoint_timer_query"))
        return 4;
    auto generate=(PFNGLGENQUERIESEXTPROC)eglGetProcAddress("glGenQueriesEXT");
    auto begin=(PFNGLBEGINQUERYEXTPROC)eglGetProcAddress("glBeginQueryEXT");
    auto end=(PFNGLENDQUERYEXTPROC)eglGetProcAddress("glEndQueryEXT");
    auto read=(PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
    if(!generate || !begin || !end || !read) return 5;
    GLuint query;
    generate(1,&query);
    QImage canvas(W,H,QImage::Format_ARGB32_Premultiplied);
    struct Phase { const char *name; float start,step; Crystal::State weights; };
    const Phase phases[]={{"dormant",0,0,{}},{"waking",0,8.f/48,{}},{"idle",8,1.f/30,{}},
                          {"acting",13,1.f/30,{0,1}},{"approval",12,0,{0,0,1}}};
    for(auto &phase:phases) {
        frame.draw(phase.start,phase.weights);
        glFinish();
        GLint disjoint;
        glGetIntegerv(GL_GPU_DISJOINT_EXT,&disjoint);
        constexpr int count=48;
        QElapsedTimer timer;
        timer.start();
        auto cpu=std::clock();
        double gpu=0,transfer=0;
        for(int i=0;i<count;i++) {
            begin(GL_TIME_ELAPSED_EXT,query);
            frame.draw(phase.start+i*phase.step,phase.weights);
            end(GL_TIME_ELAPSED_EXT);
            auto start=std::clock();
            auto path=frame.publish();
            QImage loaded(path);
            if(loaded.isNull()) return 6;
            QPainter painter(&canvas);
            painter.drawImage(0,0,loaded);
            painter.end();
            transfer+=double(std::clock()-start)/CLOCKS_PER_SEC;
            GLuint64 ns=0;
            read(query,GL_QUERY_RESULT_EXT,&ns);
            gpu+=ns*1.e-6;
        }
        double elapsed=timer.nsecsElapsed()*1.e-6/count;
        double process=double(std::clock()-cpu)*1000/CLOCKS_PER_SEC/count;
        glGetIntegerv(GL_GPU_DISJOINT_EXT,&disjoint);
        if(disjoint || glGetError()!=GL_NO_ERROR) return 7;
        printf("%s n=%d GPU_draw=%.3f CPU_total=%.3f CPU_copy_decode_blend=%.3f wall=%.3f ms/frame\n",
               phase.name,count,gpu/count,process,transfer*1000/count,elapsed);
        fflush(stdout);
    }
    return 0;
}

bool firstToday() {
    QString state=qEnvironmentVariable("HYPRBRO_STATE");
    if(state.isEmpty()) state=qEnvironmentVariable("XDG_STATE_HOME",QDir::homePath()+"/.local/state")+"/hyprbro";
    QDir directory(state+"/bigbro");
    if(!directory.mkpath(".")) return true;
    QFile last(directory.filePath("crystal-day"));
    auto day=QDate::currentDate().toString(Qt::ISODate).toUtf8();
    if(last.open(QIODevice::ReadOnly) && last.readAll()==day) return false;
    QSaveFile save(last.fileName());
    if(save.open(QIODevice::WriteOnly) && save.write(day)==day.size()) save.commit();
    return true;
}
}

int main(int argc,char **argv) {
    QElapsedTimer startup;
    startup.start();
    QCoreApplication app(argc,argv);
    bool bench=app.arguments().contains("--measure");
    if(!QDir::setCurrent(qEnvironmentVariable("HYPRBRO_ROOT",QDir::currentPath())) || !context(bench)) return 2;
    Frame frame;
    if(!frame.initializeFiles()) return 3;

    // Verify the software-side alpha decoder before replacing the strand.
    frame.draw(0,{});
    QImage check(frame.publish());
    if(check.isNull() || !check.hasAlphaChannel() || check.pixelColor(0,0).alpha()!=0) return 9;
    if(bench) {
        // Include the worker's real alpha check, then publish the first
        // requested frame and composite it as the software window would.
        double ready=startup.nsecsElapsed()*1.e-6;
        frame.draw(0,{});
        QImage first(frame.publish());
        if(first.isNull()) return 6;
        QImage canvas(W,H,QImage::Format_ARGB32_Premultiplied);
        canvas.fill(Qt::black);
        QPainter painter(&canvas);
        painter.drawImage(0,0,first);
        painter.end();
        printf("main_to_ready=%.3f main_to_first_blend=%.3f ms\n",ready,startup.nsecsElapsed()*1.e-6);
        fflush(stdout);
        return app.arguments().contains("--startup-only")?0:measure(frame);
    }
    QFile input;
    if(!input.open(stdin,QIODevice::ReadOnly|QIODevice::Unbuffered)) return 8;
    QElapsedTimer clock;
    bool first=true,full=false,interrupted=false;
    float previous=0,motion=0;
    Crystal::State state;
    puts("ready");
    fflush(stdout);
    for(;;) {
        auto line=input.readLine();
        if(line.isEmpty()) break;
        auto request=QJsonDocument::fromJson(line).object();
        if(request.isEmpty()) break;
        frame.palette(request["deck"].toObject());
        auto phase=request["phase"].toString();
        bool still=request["still"].toBool();
        // A clocked preview uses the return wake and never consumes today's wake.
        const double preview=request["previewTime"].toDouble(-1);
        if(first) { full=preview<0 && firstToday(); clock.start(); }
        float now=preview>=0?preview:clock.nsecsElapsed()*1.e-9;
        float dt=qMax(0.f,now-previous);
        previous=now;
        auto approach=[&](float &v,bool active) {
            v+=((active?1.f:0.f)-v)*(still?1.f:1.f-expf(-dt*7.8f));
        };
        approach(state.thinking,phase=="thinking" || phase=="checking");
        approach(state.acting,phase=="acting");
        approach(state.approval,phase=="approval");
        approach(state.failed,phase=="failed");
        if(still || phase!="idle") interrupted=true;
        bool waking=!interrupted && now<(full?Crystal::Cue::settled:Crystal::Cue::repeat);
        float wake=full?now:Crystal::Cue::repeatTime(now);
        if(waking) motion=0;
        else motion+=dt*(1.f-.98f*state.approval);
        float t=still?12.f:waking?wake:Crystal::Cue::settled+motion;
        frame.draw(t,state);
        QString path=frame.publish();
        if(path.isEmpty()) return 3;
        printf("%s %s\n",first && !still && !interrupted?(full?"full":"short"):"frame",qPrintable(path));
        fflush(stdout);
        if(first) clock.restart();
        first=false;
    }
}
