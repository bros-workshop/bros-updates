// SPDX-License-Identifier: MIT
// glr FRAG W H SPP OUT [--u name=v[,v,v,v]]... [--tex name=file.rgba8:WxH]... [--frames N --fps F --t0 T] [--tile N]
// Headless fragment shader renderer: low-priority context, small tiles, float accumulation. OUT gets float16 RGB, frames back to back.
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES
#include <GL/gl.h>
#include <GL/glext.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <vector>
#include <fstream>
#include <sstream>
using namespace std;
static string slurp(const string&p){ifstream f(p,ios::binary);stringstream s;s<<f.rdbuf();return s.str();}
static string expand(const string&p){string dir=p.substr(0,p.rfind('/')+1),o;istringstream in(slurp(p));string l;while(getline(in,l)){if(l.rfind("#include \"",0)==0){o+=expand(dir+l.substr(10,l.find('"',10)-10));}else o+=l+"\n";}return o;}
static GLuint sh(GLenum t,const string&s){GLuint h=glCreateShader(t);const char*c=s.c_str();glShaderSource(h,1,&c,0);glCompileShader(h);GLint ok;glGetShaderiv(h,GL_COMPILE_STATUS,&ok);if(!ok){char b[8000];glGetShaderInfoLog(h,8000,0,b);fprintf(stderr,"%s\n",b);exit(1);}return h;}
int main(int c,char**v){
  if(c<6)return 2; string frag=v[1],out=v[5];int W=atoi(v[2]),H=atoi(v[3]),spp=atoi(v[4]),frames=1,tile=256;float fps=30,t0=0;int f0=0;int rx=0,ry=0,rw=0,rh=0;
  vector<pair<string,vector<float>>> us;vector<string> kn;vector<vector<float>> kv_;vector<pair<string,string>> tx;
  for(int i=6;i<c;i++){string a=v[i];auto kv=[&](){string s=v[++i];auto e=s.find('=');return make_pair(s.substr(0,e),s.substr(e+1));};
    if(a=="--u"){auto p=kv();vector<float>f;stringstream s(p.second);string x;while(getline(s,x,','))f.push_back(atof(x.c_str()));us.push_back({p.first,f});}
    else if(a=="--tex")tx.push_back(kv());else if(a=="--keys"){ifstream f(v[++i]);string l,x;getline(f,l);stringstream h(l);while(h>>x)kn.push_back(x);while(getline(f,l)){stringstream r(l);vector<float>q;float z;while(r>>z)q.push_back(z);if(q.size()==kn.size())kv_.push_back(q);}}else if(a=="--f0")f0=atoi(v[++i]);else if(a=="--frames")frames=atoi(v[++i]);else if(a=="--fps")fps=atof(v[++i]);else if(a=="--t0")t0=atof(v[++i]);else if(a=="--rect")sscanf(v[++i],"%d,%d,%d,%d",&rx,&ry,&rw,&rh);else if(a=="--tile")tile=atoi(v[++i]);}
  auto gpd=(PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
  EGLDisplay D=gpd(EGL_PLATFORM_SURFACELESS_MESA,EGL_DEFAULT_DISPLAY,0);if(!eglInitialize(D,0,0)){fprintf(stderr,"no egl\n");return 1;}
  eglBindAPI(EGL_OPENGL_API);EGLint ca[]={EGL_CONTEXT_MAJOR_VERSION,4,EGL_CONTEXT_MINOR_VERSION,5,0x3100,0x3103,EGL_NONE};
  EGLContext C=eglCreateContext(D,EGL_NO_CONFIG_KHR,EGL_NO_CONTEXT,ca);if(!C){fprintf(stderr,"no ctx\n");return 1;}eglMakeCurrent(D,EGL_NO_SURFACE,EGL_NO_SURFACE,C);
  GLuint P=glCreateProgram();glAttachShader(P,sh(GL_VERTEX_SHADER,"#version 450\nvoid main(){vec2 p=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);gl_Position=vec4(p,0,1);}"));
  glAttachShader(P,sh(GL_FRAGMENT_SHADER,"#version 450\nout vec4 fragColor;uniform vec2 iRes;uniform float iTime;uniform int iSample;uniform int iFrame;\n"+expand(frag)));glLinkProgram(P);
  GLint ok;glGetProgramiv(P,GL_LINK_STATUS,&ok);if(!ok){char b[4000];glGetProgramInfoLog(P,4000,0,b);fprintf(stderr,"%s\n",b);return 1;}
  GLuint T,F,A;glGenTextures(1,&T);glBindTexture(GL_TEXTURE_2D,T);glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA32F,W,H);glGenFramebuffers(1,&F);glBindFramebuffer(GL_FRAMEBUFFER,F);
  glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,T,0);glGenVertexArrays(1,&A);glBindVertexArray(A);glUseProgram(P);glViewport(0,0,W,H);
  auto U=[&](const char*n){return glGetUniformLocation(P,n);};glUniform2f(U("iRes"),W,H);
  for(auto&u:us){GLint l=U(u.first.c_str());auto&f=u.second;if(f.size()==1)glUniform1f(l,f[0]);if(f.size()==2)glUniform2fv(l,1,f.data());if(f.size()==3)glUniform3fv(l,1,f.data());if(f.size()==4)glUniform4fv(l,1,f.data());}
  int unit=1;for(auto&t:tx){auto k=t.second.rfind(':');string f=t.second.substr(0,k);int w,h;sscanf(t.second.c_str()+k+1,"%dx%d",&w,&h);string b=slurp(f);GLuint x;glGenTextures(1,&x);glActiveTexture(GL_TEXTURE0+unit);glBindTexture(GL_TEXTURE_2D,x);
    glTexImage2D(GL_TEXTURE_2D,0,GL_SRGB8_ALPHA8,w,h,0,GL_RGBA,GL_UNSIGNED_BYTE,b.data());glGenerateMipmap(GL_TEXTURE_2D);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR_MIPMAP_LINEAR);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);glUniform1i(U(t.first.c_str()),unit++);}
  FILE*o=fopen(out.c_str(),"wb");vector<unsigned short> px((size_t)W*H*3);glEnable(GL_SCISSOR_TEST);
  for(int f=0;f<frames;f++){glUniform1f(U("iTime"),t0+(f0+f)/fps);glUniform1i(U("iFrame"),f0+f);if(kv_.size())for(size_t z=0;z<kn.size();z++)glUniform1f(U(kn[z].c_str()),kv_[min<size_t>(f0+f,kv_.size()-1)][z]);int SP=spp;for(size_t z=0;z<kn.size();z++)if(kn[z]=="spp"&&kv_.size())SP=(int)kv_[min<size_t>(f0+f,kv_.size()-1)][z];glDisable(GL_SCISSOR_TEST);glClearColor(0,0,0,0);glClear(GL_COLOR_BUFFER_BIT);glEnable(GL_SCISSOR_TEST);glEnable(GL_BLEND);glBlendFunc(GL_ONE,GL_ONE);
    if(!rw){rw=W;rh=H;}for(int y=H-ry-rh;y<H-ry;y+=tile)for(int x=rx;x<rx+rw;x+=tile){glScissor(x,y,min(tile,rx+rw-x),min(tile,H-ry-y));for(int s=0;s<SP;s++){glUniform1i(U("iSample"),s);glDrawArrays(GL_TRIANGLES,0,3);glFinish();}}
    glPixelStorei(GL_PACK_ALIGNMENT,1);vector<float> fl((size_t)W*H*3);glReadPixels(0,0,W,H,GL_RGB,GL_FLOAT,fl.data());
    for(float&q:fl)q/=SP;static vector<_Float16> hf;hf.resize(fl.size());for(size_t i=0;i<fl.size();i++)hf[i]=(_Float16)(fl[i]>60000?60000:fl[i]);fwrite(hf.data(),2,hf.size(),o);}
  fclose(o);return 0;}
