#include "Crystal.h"
#include <QFile>
#include <QColor>

#include "../../core/lib/gl_program.h"

Crystal::Lens::Lens() {
    QFile shader("bigbro/crystal/interior.frag");
    if(!shader.open(QIODevice::ReadOnly)) qFatal("Missing crystal shader");

    const char *vertex=R"(#version 300 es
        void main() {
            vec2 uv=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
            gl_Position=vec4(uv*2.-1.,0.,1.);
        })";
    auto source=shader.readAll();
    source.replace("/*CUES*/",QString("const float firstLight=float(%1), alignment=float(%2), ignition=float(%3), settled=float(%4);")
        .arg(Cue::firstLight).arg(Cue::alignment).arg(Cue::ignition).arg(Cue::settled).toUtf8());
    auto link=[&](const QByteArray &code) {
        char log[4096]={};
        GLuint id=bros_link_program(vertex,code.constData(),nullptr,log,sizeof log);
        if(!id) qFatal("Crystal shader: %s",log);
        return id;
    };
    program=link(source);
    source.insert(source.indexOf('\n')+1,"#define VOLUME_PASS 1\n");
    volume=link(source);
    glUseProgram(volume);
    glUniform1i(glGetUniformLocation(volume,"turbulence"),1);
    glUseProgram(program);
    glUniform1i(glGetUniformLocation(program,"chargeMap"),2);
    glGenFramebuffers(1,&target);
    glGenTextures(1,&field);
    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D,field);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    unsigned char samples[32*32*32*3];
    unsigned seed=19;
    for(auto &value:samples) {
        seed=1664525u*seed+1013904223u;
        value=seed>>24;
    }
    glGenTextures(1,&noise);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_3D,noise);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexImage3D(GL_TEXTURE_3D,0,GL_RGB8,32,32,32,0,GL_RGB,GL_UNSIGNED_BYTE,samples);
    glActiveTexture(GL_TEXTURE0);
}
Crystal::Lens::~Lens() {
    glDeleteTextures(1,&noise);
    glDeleteTextures(1,&field);
    glDeleteFramebuffers(1,&target);
    glDeleteProgram(program);
    glDeleteProgram(volume);
}

void Crystal::Lens::draw(GLuint backdrop,QSize size,QPoint center,float scale,
                         float seconds,QColor primary,QColor secondary,QColor warm,
                         const QList<QColor> &facets, State state) {
    GLint destination;
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING,&destination);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_3D,noise);
    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D,field);
    int fw=qRound(120*scale),fh=qRound(24*scale);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER,target);
    if(capacity.width()<2*fw || capacity.height()<2*fh) {
        capacity={2*fw,2*fh};
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,2*fw,2*fh,0,GL_RGBA,GL_UNSIGNED_BYTE,nullptr);
        glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,field,0);
        if(glCheckFramebufferStatus(GL_DRAW_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE)
            qFatal("Cannot allocate crystal field");
    }
    GLuint pass=volume;
    auto loc=[&](const char *name){return glGetUniformLocation(pass,name);};
    auto color=[&](const char *name,QColor c){glUniform3f(loc(name),c.redF(),c.greenF(),c.blueF());};
    auto use=[&](QPoint middle) {
        glUseProgram(pass);
        glUniform2f(loc("origin"),middle.x(),middle.y());
        glUniform1f(loc("scale"),scale);
        glUniform1f(loc("time"),seconds);
        glUniform4f(loc("state"),state.thinking,state.acting,state.approval,state.failed);
        glUniform1i(loc("overlay"),state.overlay);
        color("hot",primary);
        color("cold",secondary);
        color("sun",warm);
    };
    use({fw,fh});
    glViewport(0,0,2*fw,2*fh);
    glDrawArrays(GL_TRIANGLES,0,3);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER,destination);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D,backdrop);
    pass=program;
    use(center);
    glUniform2f(loc("resolution"),size.width(),size.height());
    glUniform2f(loc("storageSize"),capacity.width(),capacity.height());
    int count=qMin(8,int(facets.size()));
    glUniform1i(loc("facetCount"),count);
    for(int i=0;i<count;++i) {
        auto name=QByteArray("facets[")+QByteArray::number(i)+"]";
        color(name.constData(),facets.at(i));
    }
    int w=qRound(152*scale),h=qRound(50*scale);
    glViewport(center.x()-w,center.y()-h,2*w,2*h);
    glDrawArrays(GL_TRIANGLES,0,3);
}
