// BrOS Arcade renderer. SPDX-License-Identifier: MIT
#include "gfx.h"
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <EGL/egl.h>
#include <pango/pangocairo.h>
#include <fontconfig/fontconfig.h>
#include <cairo.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>

#define MAX_SHAPES 8192
#define TEXT_CACHE 384
#define BLOOM_MAX 6

Col col_hex(uint32_t rgb) {
    return (Col){((rgb >> 16) & 255) / 255.f, ((rgb >> 8) & 255) / 255.f, (rgb & 255) / 255.f, 1.f};
}
Col col_white_hot(Col c, float t) {
    Col w = {1, 1, 1, c.a};
    return col_mix(c, w, t);
}
Col pal_stop(const Palette *p, int i) {
    int n = p->n > 0 ? p->n : 1;
    i %= n;
    if (i < 0) i += n;
    return p->rainbow[i];
}
Col pal_rainbow(const Palette *p, float t) {
    int n = p->n > 0 ? p->n : 1;
    if (n == 1) return p->rainbow[0];
    float f = (t - floorf(t)) * (float)n;
    int i = (int)floorf(f);
    float k = f - (float)i;
    k = k * k * (3 - 2 * k);
    return col_mix(p->rainbow[i % n], p->rainbow[(i + 1) % n], k);
}

// ------------------------------------------------------------------------------------------------ shaders
#define GLSL_HEAD "#version 300 es\nprecision highp float;\nprecision highp int;\n"

#include "shader.inc"

static const char *VS_SHAPE = GLSL_HEAD
    "layout(location=0) in vec2 a_q;\n"
    "layout(location=1) in vec4 a_rect;\n"
    "layout(location=2) in vec2 a_rot;\n"
    "layout(location=3) in vec4 a_shape;\n"
    "layout(location=4) in vec4 a_fill;\n"
    "layout(location=5) in vec4 a_edge;\n"
    "layout(location=6) in vec4 a_extra;\n"
    "uniform vec2 u_view;\n"
    "out vec2 v_p; flat out vec2 v_h; flat out vec4 v_shape; flat out vec4 v_fill; flat out vec4 v_edge; flat out vec4 v_extra;\n"
    "void main(){\n"
    "  float m = a_shape.w*4.0 + 2.0;\n"
    "  vec2 ext = a_rect.zw + vec2(m);\n"
    "  vec2 l = a_q*ext;\n"
    "  vec2 w = a_rect.xy + vec2(l.x*a_rot.x - l.y*a_rot.y, l.x*a_rot.y + l.y*a_rot.x);\n"
    "  v_p = l; v_h = a_rect.zw; v_shape = a_shape; v_fill = a_fill; v_edge = a_edge; v_extra = a_extra;\n"
    "  gl_Position = vec4(w.x/u_view.x*2.0-1.0, 1.0-w.y/u_view.y*2.0, 0.0, 1.0);\n"
    "}\n";

static const char *FS_COMMON =
    "uniform vec3 u_rb[8]; uniform int u_nrb; uniform float u_time; uniform float u_density;\n"
    "vec3 rainbow(float t){ if(u_nrb<=1) return u_rb[0]; float f=fract(t)*float(u_nrb); int i=int(floor(f));"
    " int j=i+1; if(j>=u_nrb) j=0; float k=fract(f); k=k*k*(3.0-2.0*k); return mix(u_rb[i],u_rb[j],k);}\n";

static const char *FS_SHAPE =
    "in vec2 v_p; flat in vec2 v_h; flat in vec4 v_shape; flat in vec4 v_fill; flat in vec4 v_edge; flat in vec4 v_extra;\n"
    "out vec4 o;\n"
    "float sdBox(vec2 p, vec2 b, float c){ vec2 q=abs(p)-b; float d=length(max(q,0.0))+min(max(q.x,q.y),0.0);"
    " if(c>0.0){ float dc=(abs(p.x)+abs(p.y)-(b.x+b.y-c))*0.70710678; d=max(d,dc);} return d;}\n"
    "float sdHex(vec2 p, float r){ const vec3 k=vec3(-0.866025404,0.5,0.577350269); p=abs(p);"
    " p-=2.0*min(dot(k.xy,p),0.0)*k.xy; p-=vec2(clamp(p.x,-k.z*r,k.z*r),r); return length(p)*sign(p.y);}\n"
    "float sdOct(vec2 p, float r){ const vec3 k=vec3(-0.9238795325,0.3826834323,0.4142135623); p=abs(p);"
    " p-=2.0*min(dot(vec2(k.x,k.y),p),0.0)*vec2(k.x,k.y); p-=2.0*min(dot(vec2(-k.x,k.y),p),0.0)*vec2(-k.x,k.y);"
    " p-=vec2(clamp(p.x,-k.z*r,k.z*r),r); return length(p)*sign(p.y);}\n"
    "float ndot(vec2 a, vec2 b){return a.x*b.x-a.y*b.y;}\n"
    "float sdRhombus(vec2 p, vec2 b){ p=abs(p); float h=clamp(ndot(b-2.0*p,b)/dot(b,b),-1.0,1.0);"
    " float d=length(p-0.5*b*vec2(1.0-h,1.0+h)); return d*sign(p.x*b.y+p.y*b.x-b.x*b.y);}\n"
    "float sdTri(vec2 p, float r){ p=vec2(-p.y,-p.x); const float k=1.7320508; p.x=abs(p.x)-r; p.y=p.y+r/k;"
    " if(p.x+k*p.y>0.0) p=vec2(p.x-k*p.y,-k*p.x-p.y)/2.0; p.x-=clamp(p.x,-2.0*r,0.0); return -length(p)*sign(p.y);}\n"
    "float sdKite(vec2 p, float h){ vec2 v[4]; v[0]=vec2(h,0.0); v[1]=vec2(-0.78*h,0.72*h); v[2]=vec2(-0.38*h,0.0); v[3]=vec2(-0.78*h,-0.72*h);"
    " float d=dot(p-v[0],p-v[0]); float s=1.0; int j=3; for(int i=0;i<4;i++){ vec2 e=v[j]-v[i]; vec2 w=p-v[i];"
    " vec2 b=w-e*clamp(dot(w,e)/dot(e,e),0.0,1.0); d=min(d,dot(b,b)); bvec3 c=bvec3(p.y>=v[i].y,p.y<v[j].y,e.x*w.y>e.y*w.x);"
    " if(all(c)||all(not(c))) s*=-1.0; j=i;} return s*sqrt(d);}\n"
    "void main(){\n"
    "  int t=int(v_shape.x+0.5); int ty=t&15; int fl=t>>4;\n"
    "  vec2 p=v_p; vec2 h=v_h; float p1=v_shape.y, ew=v_shape.z, gl=v_shape.w; float d;\n"
    "  if(ty==0) d=sdBox(p,h,p1);\n"
    "  else if(ty==1) d=length(p)-h.x;\n"
    "  else if(ty==2 || ty==11){ float L=max(h.x-h.y,0.0); d=length(vec2(max(abs(p.x)-L,0.0),p.y))-h.y; }\n"
    "  else if(ty==3) d=sdHex(p,h.y);\n"
    "  else if(ty==4) d=sdHex(p.yx,h.x*0.8660254);\n"
    "  else if(ty==5) d=sdKite(p,h.x);\n"
    "  else if(ty==6) d=abs(length(p)-p1)-ew*0.5;\n"
    "  else if(ty==7) d=sdTri(p,h.x*0.8660254);\n"
    "  else if(ty==8) d=sdRhombus(p,h);\n"
    "  else if(ty==10){ vec2 q=p/h; d=(length(q)-1.0)*min(h.x,h.y); if(p1>0.0) d=max(d,(p1-1.0)*h.y-p.y); }\n"
    "  else d=sdOct(p,h.x);\n"
    "  float cov=clamp(0.5-d,0.0,1.0);\n"
    "  vec3 ergb = ((fl&1)!=0) ? rainbow(atan(p.y,p.x)/6.2831853+v_extra.x) : v_edge.rgb;\n"
    "  float eI=v_edge.a;\n"
    "  vec4 f=v_fill;\n"
    "  if((fl&4)!=0){ f.rgb=mix(rainbow(v_extra.x+(p.x/max(h.x,1.0)*0.5+0.5)*v_extra.y),vec3(1.0),v_extra.z)*(v_extra.w>0.0?v_extra.w:1.0);"
    " if((fl&1)==0) ergb=f.rgb; }\n"
    // Analytic sphere and capsule normals, with a cool rim and a small upper-left softbox.
    "  if(ty==10 || ty==11){\n"
    "    float L=max(h.x-h.y,0.0); vec2 q=ty==10 ? p/h : vec2(p.x-clamp(p.x,-L,L),p.y)/h.y;\n"
    "    vec3 n=vec3(q,sqrt(max(0.0,1.0-dot(q,q)))); float key=max(0.0,dot(n,vec3(-.42,-.68,.6)));\n"
    "    float rim=pow(1.0-n.z,2.0); float glint=pow(max(0.0,dot(n,vec3(-.4,-.52,.754))),32.0);\n"
    "    f.rgb=f.rgb*(vec3(.49,.56,.73)+.6*key)+vec3(.16,.24,.36)*rim+vec3(.25,.28,.31)*glint;\n"
    "  }\n"
    "  if(ty==4){\n"
    "    float R=h.x; vec2 q=p/R; float a=atan(q.y,q.x); float fa=floor(a/1.0471976+0.5)*1.0471976;\n"
    "    vec2 n=vec2(cos(fa),sin(fa)); float tb=sdHex(p.yx,R*0.42);\n"
    "    float lit=0.55+0.75*max(0.0,dot(n,normalize(vec2(-0.55,-0.85))));\n"
    "    float b = tb<0.0 ? 1.25 : lit; b *= 1.0 - 0.25*clamp(0.5+tb*0.5,0.0,1.0)*step(0.0,tb)*0.0;\n"
    "    float facetLine = (1.0-smoothstep(0.0,1.2,abs(tb)))*0.6;\n"
    "    vec2 sp=p-vec2(-0.28,-0.34)*R; float spec=exp(-dot(sp,sp)/(R*R*0.018));\n"
    "    f.rgb = f.rgb*b + vec3(spec*0.9) + f.rgb*facetLine*0.8 + vec3(facetLine*0.25);\n"
    "  }\n"
    "  float fa2 = ((fl&8)!=0) ? 0.0 : f.a*cov;\n"
    "  if((fl&16)!=0){ float sl=0.5+0.5*cos(gl_FragCoord.y*6.2831853/(3.0*u_density)); f.rgb*=mix(1.0,0.78+0.22*sl,0.8); }\n"
    "  vec4 c=vec4(f.rgb*fa2,fa2);\n"
    "  if(ew>0.0){\n"
    "    float eb = (ty==6) ? cov : cov*clamp(0.5+(d+ew),0.0,1.0);\n"
    "    float core = exp(-pow((d+ew*0.5)/(ew*0.32+0.35),2.0));\n"
    "    if(ty==6) core=exp(-pow((abs(length(p)-p1))/(ew*0.32+0.35),2.0));\n"
    "    vec3 ec = mix(ergb, vec3(1.0), clamp(core*0.55*min(eI,1.5),0.0,0.85))*eI;\n"
    "    float ea = eb*clamp(eI,0.0,1.0);\n"
    "    c = vec4(ec*eb, ea) + c*(1.0-ea);\n"
    "  }\n"
    "  if(gl>0.0){\n"
    "    float od=max(d,0.0); float g=exp(-od/gl)*(1.0-smoothstep(0.55,1.0,od/(gl*4.0)))*(1.0-cov);\n"
    "    float ig=exp(-max(-d-ew,0.0)/(gl*0.6))*cov*0.35;\n"
    "    c.rgb += ergb*eI*(g*0.6+ig*0.5);\n"
    "  }\n"
    "  if((fl&2)!=0) c.a=0.0;\n"
    "  o=c;\n"
    "}\n";

static const char *VS_FULL = GLSL_HEAD
    "layout(location=0) in vec2 a_q;\n"
    "uniform vec4 u_rect; uniform vec2 u_view;\n"   // rect in px (x,y,w,h); u_rect.z<=0 = fullscreen
    "out vec2 v_px;\n"
    "void main(){ vec2 uv=a_q*0.5+0.5; vec2 px = u_rect.z>0.0 ? u_rect.xy+uv*u_rect.zw : uv*u_view;"
    " v_px=px; gl_Position=vec4(px.x/u_view.x*2.0-1.0, 1.0-px.y/u_view.y*2.0, 0.0, 1.0);}\n";

static const char *FS_FLOOR =
    "in vec2 v_px; out vec4 o;\n"
    "uniform vec4 u_rect; uniform float u_cell; uniform vec3 u_tint; uniform float u_amount;\n"
    "void main(){\n"
    "  vec2 q=(v_px-u_rect.xy)/u_cell; vec2 f=abs(fract(q+0.5)-0.5)*u_cell;\n"
    "  float dotc=exp(-dot(f,f)/(u_density*u_density*1.4));\n"
    "  float line=exp(-min(f.x,f.y)/(0.6*u_density));\n"
    "  float a=(dotc*0.55+line*0.06)*u_amount;\n"
    "  o=vec4(u_tint*a, 0.0);\n"
    "}\n";

#define SDF_K 16
#define SDF_RANGE 0.75f
static const char *FS_WALLS =
    "in vec2 v_px; out vec4 o;\n"
    "uniform sampler2D u_sdf; uniform ivec2 u_gs; uniform vec2 u_org; uniform float u_cell;\n"
    "uniform vec3 u_tint; uniform vec4 u_wfill; uniform float u_thick, u_pulse;\n"
    "void main(){\n"
    "  vec2 q=(v_px-u_org)/u_cell;\n"
    "  vec2 dd=texture(u_sdf,(q+0.5)/vec2(u_gs+1)).rg*0.75; float best=dd.r, eu=dd.g;\n"
    "  if(best>0.70) discard;\n"
    "  float d=(best-u_thick)*u_cell;\n"     // px, negative inside
    "  float cov=clamp(0.5-d,0.0,1.0);\n"
    "  float lw=1.6*u_density;\n"
    "  float eb=cov*clamp(0.5+(d+lw),0.0,1.0);\n"
    "  float core=exp(-pow((d+lw*0.5)/(lw*0.33+0.3),2.0));\n"
    "  float fil=exp(-pow(eu*u_cell/(0.8*u_density),2.0))*cov;\n"   // the inner filament
    "  float sheen=0.5+0.5*sin((q.x+q.y)*0.35-u_time*0.6);\n"
    "  vec3 body=u_wfill.rgb*(0.85+0.3*sheen); float ba=u_wfill.a*cov;\n"
    "  vec4 r=vec4(body*ba,ba);\n"
    "  float ig=exp(-max(-d-lw,0.0)/(u_cell*0.12))*cov;\n"
    "  r.rgb += u_tint*ig*0.30;\n"
    "  r.rgb += u_tint*fil*0.22;\n"
    "  vec3 ec=mix(u_tint,vec3(1.0),core*0.5)*(0.88+u_pulse);\n"
    "  r = vec4(ec*eb, eb) + r*(1.0-eb);\n"
    "  float od=max(d,0.0); float g=exp(-od/(u_cell*0.10))*(1.0-smoothstep(0.30,0.5,best))*(1.0-cov);\n"
    "  r.rgb += u_tint*g*(0.45+u_pulse);\n"
    "  o=r;\n"
    "}\n";

static const char *VS_TEXT = GLSL_HEAD
    "layout(location=0) in vec2 a_q;\n"
    "uniform vec4 u_rect; uniform vec2 u_view; out vec2 v_uv;\n"
    "void main(){ vec2 uv=a_q*0.5+0.5; v_uv=uv; vec2 px=u_rect.xy+uv*u_rect.zw;"
    " gl_Position=vec4(px.x/u_view.x*2.0-1.0, 1.0-px.y/u_view.y*2.0, 0.0, 1.0);}\n";
static const char *FS_TEXT = GLSL_HEAD
    "in vec2 v_uv; out vec4 o; uniform sampler2D u_tex; uniform vec4 u_col;\n"
    "uniform vec2 u_view; uniform float u_edge;\n"
    "void main(){ float a=texture(u_tex,v_uv).r*u_col.a; float x=gl_FragCoord.x;\n"
    "  if(u_edge>0.0) a*=smoothstep(0.0,u_edge,min(x,u_view.x-x)); o=vec4(u_col.rgb*a,a); }\n";

static const char *FS_DOWN = GLSL_HEAD
    "out vec4 o; uniform sampler2D u_src; uniform vec2 u_texel; uniform vec2 u_view; uniform int u_pre;\n"
    "vec3 S(vec2 uv){ return texture(u_src,uv).rgb; }\n"
    "void main(){ vec2 uv=gl_FragCoord.xy/u_view; vec2 t=u_texel;\n"
    "  vec3 a=S(uv+t*vec2(-2,2)),b=S(uv+t*vec2(0,2)),c=S(uv+t*vec2(2,2));\n"
    "  vec3 d=S(uv+t*vec2(-2,0)),e=S(uv),f=S(uv+t*vec2(2,0));\n"
    "  vec3 g=S(uv+t*vec2(-2,-2)),h=S(uv+t*vec2(0,-2)),i=S(uv+t*vec2(2,-2));\n"
    "  vec3 j=S(uv+t*vec2(-1,1)),k=S(uv+t*vec2(1,1)),l=S(uv+t*vec2(-1,-1)),m=S(uv+t*vec2(1,-1));\n"
    "  vec3 r=e*0.125+(a+c+g+i)*0.03125+(b+d+f+h)*0.0625+(j+k+l+m)*0.125;\n"
    "  if(u_pre==1){ float w=max(r.r,max(r.g,r.b)); r*=smoothstep(0.18,0.9,w); }\n"
    "  o=vec4(max(r,0.0),1.0); }\n";
static const char *FS_UP = GLSL_HEAD
    "out vec4 o; uniform sampler2D u_src; uniform vec2 u_texel; uniform vec2 u_view; uniform float u_k;\n"
    "void main(){ vec2 uv=gl_FragCoord.xy/u_view; vec2 t=u_texel;\n"
    "  vec3 r=texture(u_src,uv).rgb*4.0;\n"
    "  r+=(texture(u_src,uv+vec2(t.x,0)).rgb+texture(u_src,uv-vec2(t.x,0)).rgb+texture(u_src,uv+vec2(0,t.y)).rgb+texture(u_src,uv-vec2(0,t.y)).rgb)*2.0;\n"
    "  r+=texture(u_src,uv+t).rgb+texture(u_src,uv-t).rgb+texture(u_src,uv+vec2(t.x,-t.y)).rgb+texture(u_src,uv+vec2(-t.x,t.y)).rgb;\n"
    "  o=vec4(r/16.0*u_k,1.0); }\n";

// house CRT: scanline profile from bouncer/shaders/scanlines.glsl (MIT, same project)
static const char *FS_COMP =
    "out vec4 o; uniform sampler2D u_scene, u_bloom; uniform vec2 u_view;\n"
    "uniform vec3 u_bg, u_acc, u_acc2; uniform float u_bgamt, u_split, u_edge;\n"
    "uniform vec4 u_crt; uniform vec4 u_fx; uniform vec4 u_tv; uniform vec2 u_shake; uniform float u_hasbloom;\n"
    "float hb_scanline(float y, float scale){ return 0.5+0.5*cos(y*6.28318/(3.0*scale)); }\n"
    "float hb_scan_tint(float sl, float amount){ return mix(1.0, 0.70+0.30*sl, amount); }\n"
    "float hash(vec2 p){ return fract(52.9829189*fract(dot(p,vec2(0.06711056,0.00583715)))); }\n"
    "uniform vec2 u_c1, u_c2, u_c3; uniform vec3 u_rbc;\n"
    "vec3 backdrop(vec2 fc){ vec2 uv=vec2(fc.x,u_view.y-fc.y)/u_view; float asp=u_view.x/u_view.y; vec2 a=vec2(uv.x*asp,uv.y);\n"
    "  vec3 c=u_bg*(1.05-0.25*uv.y);\n"
    "  c += u_acc *(0.16*u_bgamt)*exp(-length(a-u_c1)*2.2);\n"
    "  c += u_acc2*(0.16*u_bgamt)*exp(-length(a-u_c2)*2.2);\n"
    "  c += u_rbc*(0.035*u_bgamt)*exp(-length((a-u_c3)*vec2(0.6,1.6))*2.0);\n"
    "  return c; }\n"
    "vec3 shoulder(vec3 x){ x=max(x,0.0); float m=max(x.r,max(x.g,x.b)); const float k=0.80; if(m<=k) return x;"
    " float mm=k+(1.0-k)*(1.0-exp(-(m-k)/(1.0-k))); vec3 c=x*(mm/m); float wh=1.0-exp(-max(m-1.0,0.0)*0.35); return mix(c,vec3(mm),wh*0.55); }\n"
    "void main(){\n"
    "  float scan=u_crt.x, mask=u_crt.y, curve=u_crt.z, vig=u_crt.w;\n"
    "  float aberr=u_fx.x, bk=u_fx.y, kick=u_fx.z, dim=u_fx.w;\n"
    "  float openp=u_tv.x, closep=u_tv.y, desat=u_tv.z;\n"
    "  vec2 fc=gl_FragCoord.xy; vec2 uv=fc/u_view;\n"
    "  vec2 cc=uv*2.0-1.0;\n"
    "  if(curve>0.0){ cc*=1.0+curve*0.045*dot(cc,cc); uv=cc*0.5+0.5; }\n"
    "  if(uv.x<0.0||uv.y<0.0||uv.x>1.0||uv.y>1.0){ o=vec4(0,0,0,1); return; }\n"
    // CRT warm-up (open) / switch-off (close): vertical squash around the center line
    "  float vs=1.0; float hs=1.0; float lineb=0.0;\n"
    "  if(openp<1.0){ float k=clamp(openp,0.0,1.0);\n"
    "    float a=smoothstep(0.0,0.28,k); float b=smoothstep(0.22,1.0,k);\n"
    "    hs=mix(0.004,1.0,a); vs=mix(0.0035,1.0,b*b*(3.0-2.0*b)); lineb=(1.0-b)*2.2; }\n"
    "  if(closep>0.0){ float k=clamp(closep,0.0,1.0);\n"
    "    float a=smoothstep(0.0,0.55,k); float b=smoothstep(0.62,1.0,k);\n"
    "    vs=mix(1.0,0.0035,a*a*a); hs=mix(1.0,0.004,b*b); lineb=a*2.6*(1.0-b*0.4); }\n"
    "  vec2 c2=uv-0.5; vec2 suv=vec2(c2.x/hs, c2.y/vs)+0.5;\n"
    "  float band=step(abs(c2.y),0.5*vs+0.5/u_view.y*1.7)*step(abs(c2.x),0.5*hs+1.0/u_view.x);\n"
    "  suv+=u_shake/u_view;\n"
    "  vec2 dir=suv-0.5; float ab=(aberr*0.0012+kick*0.005)*dot(dir,dir)*2.0+kick*0.0012;\n"
    "  vec4 sc=texture(u_scene,suv); vec3 s=sc.rgb;\n"
    "  if(u_split>0.5){ s.r=texture(u_scene,suv+dir*ab).r; s.b=texture(u_scene,suv-dir*ab).b; }\n"
    "  vec3 b=u_hasbloom>0.5 ? texture(u_bloom,suv).rgb : vec3(0.0);\n"
    "  float sl=hb_scanline(fc.y,u_density);\n"
    "  float lum=dot(s,vec3(0.299,0.587,0.114));\n"
    "  float emis=smoothstep(0.30,0.95,lum+dot(b,vec3(0.33))*0.6);\n"
    "  s*=hb_scan_tint(sl, scan*emis);\n"
    "  b*=1.0-(1.0-sl)*0.5*scan;\n"
    "  if(u_edge>0.0){ float k=smoothstep(0.0,u_edge,min(fc.x,u_view.x-fc.x)); s*=k; b*=k; sc.a*=k; }\n"
    "  vec3 c=(u_bgamt>0.0 ? backdrop(gl_FragCoord.xy-u_shake)*(1.0-sc.a) : vec3(0.0))+s+b*bk;\n"
    "  if(mask>0.0){ float m=mod(fc.x,3.0*u_density)/(3.0*u_density); vec3 mk=vec3(step(m,0.333),step(0.333,m)*step(m,0.666),step(0.666,m));"
    "    c*=mix(vec3(1.0),0.75+0.5*mk,mask*0.35*emis); }\n"
    "  c=shoulder(c);\n"
    "  float g=dot(c,vec3(0.299,0.587,0.114)); c=mix(c,vec3(g),desat);\n"
    "  c*=1.0-dim;\n"
    "  float r=length(cc*vec2(1.0,0.9)); c*=1.0-vig*0.55*smoothstep(0.55,1.45,r);\n"
    "  if(openp<1.0||closep>0.0){ float dy=abs(c2.y)*u_view.y; float dx=abs(c2.x)*u_view.x;"
    "    float lw=max(0.5*vs*u_view.y,1.0); float glow=exp(-max(dy-lw,0.0)/(4.0*u_density))*step(dx,0.5*hs*u_view.x+2.0);"
    "    c=c*band+vec3(0.80,0.90,1.0)*lineb*glow*0.6; c+=vec3(0.80,0.90,1.0)*lineb*0.25*exp(-dy/(40.0*u_density))*exp(-dx/(0.35*u_view.x));"
    "    c*=mix(1.0,0.70+0.30*sl,0.6*(1.0-min(openp,1.0)+closep)); }\n"
    "  c+=(hash(fc+fract(u_tv.w))-0.5)/255.0;\n"
    "  o=vec4(c,1.0);\n"
    "}\n";

static const char *VS_CARD = GLSL_HEAD
    "layout(location=0) in vec2 a_q;\n"
    "uniform vec2 u_view; uniform vec4 u_card; uniform float u_ang;\n"   // card: cx, cy, w, h
    "out vec2 v_uv; out float v_shade;\n"
    "void main(){ vec2 l=a_q*0.5*u_card.zw; float ca=cos(u_ang), sa=sin(u_ang);\n"
    "  float x=l.x*ca; float z=l.x*sa; float D=u_card.z*2.2; float w=(D+z)/D;\n"
    "  vec2 ndcC=vec2(u_card.x/u_view.x*2.0-1.0, 1.0-u_card.y/u_view.y*2.0);\n"
    "  vec2 ndcS=vec2(2.0/u_view.x, -2.0/u_view.y);\n"
    "  gl_Position=vec4(ndcC*w+ndcS*vec2(x,l.y), 0.0, w);\n"
    "  v_uv=vec2(a_q.x*0.5+0.5, 0.5-a_q.y*0.5); v_shade=ca; }\n";
static const char *FS_CARD =
    "in vec2 v_uv; in float v_shade; out vec4 o; uniform sampler2D u_tex; uniform float u_alpha; uniform float u_ang; uniform float u_cut; uniform vec4 u_card;\n"
    "void main(){ vec4 c=texture(u_tex,v_uv);\n"
    "  float sh=mix(0.45,1.0,abs(v_shade));\n"
    "  float sweep=exp(-pow((v_uv.x+v_uv.y*0.35-0.5-sin(u_ang)*0.9)*6.0,2.0))*0.10*(1.0-abs(v_shade));\n"
    "  vec2 e=min(v_uv,1.0-v_uv); float ed=min(e.x,e.y);\n"
    "  float edge=exp(-ed*160.0)*(1.0-abs(v_shade))*1.2;\n"
    "  vec3 ec=rainbow(v_uv.y*0.5+v_uv.x*0.3+u_time*0.1);\n"
    "  vec3 rgb=c.rgb*sh+vec3(sweep)+ec*edge;\n"
    "  float a=max(c.a, edge)*u_alpha;\n"
    "  o=vec4(rgb*u_alpha, a);\n"
    "  if(u_cut>0.0) o*=smoothstep(-0.75,0.75,dot(e,u_card.zw)-u_cut); }\n";

// ------------------------------------------------------------------------------------------------ state
typedef struct {
    uint64_t key;
    char *s;
    GLuint tex;
    int w, h;       // texture px
    int lw;         // logical advance px
    int ox, oy;     // offset of the logical box inside the texture
    unsigned used;
} TextEntry;

typedef struct {
    GLuint fbo, tex;
    int w, h;
} Target;

struct Gfx {
    int w, h;
    float density;
    double time;
    unsigned frame;
    Palette pal;
    GLuint quad_vbo, quad_vao, inst_vbo, shape_vao;
    int pet_style;
    GLuint p_head;
    GLuint p_handheld, handheld;
    int handheld_w, handheld_h;
    GLuint p_shape, p_floor, p_walls, p_text, p_down, p_up, p_comp, p_card;
    Shape *batch;
    float *upload;
    int nbatch;
    Target scene, layer, bloom[BLOOM_MAX];
    GLenum hdr_fmt;
    float bg_amount, hud_edge;
    bool bg_drift;
    // walls: distance fields baked per grid (two faces alternate)
    struct { uint64_t key; GLuint tex; int gw, gh; } wsdf[4];
    int wsdf_next;
    bool in_layer;
    int vw, vh;   // current viewport
    int grid_w, grid_h;
    TextEntry text[TEXT_CACHE];
    PangoFontDescription *fonts[FONT_COUNT];
    PangoContext *pctx;
    PangoFontMap *fmap;
    bool clip_on;
    float clip[4];
    bool outer_on;
    float outer[4];
    // timer
    GLuint queries[4];
    int qhead;
    bool qok;
    double gpu_ms;
    PFNGLGENQUERIESEXTPROC GenQ;
    PFNGLBEGINQUERYEXTPROC BeginQ;
    PFNGLENDQUERYEXTPROC EndQ;
    PFNGLGETQUERYOBJECTUI64VEXTPROC GetQ64;
    PFNGLGETQUERYOBJECTIVEXTPROC GetQi;
};

static const char *prof(void) { const char *p = getenv("ARCADE_PROF"); return p ? p : ""; }
#define PROF(w) (strstr(prof(), w) != NULL)

static GLuint compile(GLenum type, const char *src) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, 1, &src, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[4096];
        glGetShaderInfoLog(s, sizeof log, NULL, log);
        fprintf(stderr, "arcade: shader compile failed:\n%s\n", log);
        exit(2);
    }
    return s;
}
static GLuint program(const char *vs, const char *fs_body, bool common) {
    size_t n = strlen(GLSL_HEAD) + strlen(FS_COMMON) + strlen(fs_body) + 8;
    char *fs = malloc(n);
    if (common)
        snprintf(fs, n, "%s%s%s", GLSL_HEAD, FS_COMMON, fs_body);
    else
        snprintf(fs, n, "%s", fs_body);
    GLuint p = glCreateProgram();
    GLuint a = compile(GL_VERTEX_SHADER, vs), b = compile(GL_FRAGMENT_SHADER, fs);
    free(fs);
    glAttachShader(p, a);
    glAttachShader(p, b);
    glLinkProgram(p);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[4096];
        glGetProgramInfoLog(p, sizeof log, NULL, log);
        fprintf(stderr, "arcade: link failed:\n%s\n", log);
        exit(2);
    }
    glDeleteShader(a);
    glDeleteShader(b);
    return p;
}
static GLint U(GLuint p, const char *n) { return glGetUniformLocation(p, n); }

static void target_make(Target *t, int w, int h, GLenum fmt) {
    if (w < 1) w = 1;
    if (h < 1) h = 1;
    if (t->fbo && t->w == w && t->h == h) return;
    if (!t->fbo) {
        glGenFramebuffers(1, &t->fbo);
        glGenTextures(1, &t->tex);
    }
    t->w = w;
    t->h = h;
    glBindTexture(GL_TEXTURE_2D, t->tex);
    GLenum type = fmt == GL_RGBA16F ? GL_HALF_FLOAT : GL_UNSIGNED_BYTE;
    glTexImage2D(GL_TEXTURE_2D, 0, fmt, w, h, 0, GL_RGBA, type, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glBindFramebuffer(GL_FRAMEBUFFER, t->fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, t->tex, 0);
}

static void set_common(Gfx *g, GLuint p) {
    float rb[24] = {0};
    for (int i = 0; i < g->pal.n && i < 8; i++) {
        rb[i * 3] = g->pal.rainbow[i].r;
        rb[i * 3 + 1] = g->pal.rainbow[i].g;
        rb[i * 3 + 2] = g->pal.rainbow[i].b;
    }
    glUniform3fv(U(p, "u_rb"), 8, rb);
    glUniform1i(U(p, "u_nrb"), g->pal.n > 0 ? g->pal.n : 1);
    glUniform1f(U(p, "u_time"), (float)g->time);
    glUniform1f(U(p, "u_density"), g->density);
}

static void load_fonts(Gfx *g, const char *font_dir) {
    if (font_dir) {
        DIR *d = opendir(font_dir);
        if (d) {
            struct dirent *e;
            while ((e = readdir(d))) {
                if (e->d_name[0] == '.') continue;
                char sub[1024];
                snprintf(sub, sizeof sub, "%s/%s", font_dir, e->d_name);
                DIR *d2 = opendir(sub);
                if (!d2) continue;
                struct dirent *f;
                while ((f = readdir(d2))) {
                    size_t n = strlen(f->d_name);
                    if (n > 4 && (!strcmp(f->d_name + n - 4, ".ttf") || !strcmp(f->d_name + n - 4, ".otf"))) {
                        char p[1300];
                        snprintf(p, sizeof p, "%s/%s", sub, f->d_name);
                        FcConfigAppFontAddFile(FcConfigGetCurrent(), (const FcChar8 *)p);
                    }
                }
                closedir(d2);
            }
            closedir(d);
        }
    }
    g->fmap = pango_cairo_font_map_new();
    g->pctx = pango_font_map_create_context(g->fmap);
    cairo_font_options_t *fo = cairo_font_options_create();
    cairo_font_options_set_antialias(fo, CAIRO_ANTIALIAS_GRAY);
    cairo_font_options_set_hint_style(fo, CAIRO_HINT_STYLE_SLIGHT);
    cairo_font_options_set_hint_metrics(fo, CAIRO_HINT_METRICS_OFF);
    pango_cairo_context_set_font_options(g->pctx, fo);
    cairo_font_options_destroy(fo);
    const char *names[FONT_COUNT] = {
        "Chakra Petch Medium", "Chakra Petch Light", "Inter", "Inter Semi-Bold",
        "JetBrains Mono", "JetBrains Mono Bold",
    };
    for (int i = 0; i < FONT_COUNT; i++) g->fonts[i] = pango_font_description_from_string(names[i]);
}

Gfx *gfx_create(const char *font_dir) {
    Gfx *g = calloc(1, sizeof *g);
    g->density = 1;
    g->batch = calloc(MAX_SHAPES, sizeof(Shape));
    g->upload = calloc(MAX_SHAPES, sizeof(float) * 24);
    static const float q[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glGenBuffers(1, &g->quad_vbo);
    glBindBuffer(GL_ARRAY_BUFFER, g->quad_vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof q, q, GL_STATIC_DRAW);
    glGenVertexArrays(1, &g->quad_vao);
    glBindVertexArray(g->quad_vao);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, 0);
    glGenVertexArrays(1, &g->shape_vao);
    glBindVertexArray(g->shape_vao);
    glBindBuffer(GL_ARRAY_BUFFER, g->quad_vbo);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, 0);
    glGenBuffers(1, &g->inst_vbo);
    glBindBuffer(GL_ARRAY_BUFFER, g->inst_vbo);
    glBufferData(GL_ARRAY_BUFFER, MAX_SHAPES * 24 * sizeof(float), NULL, GL_STREAM_DRAW);
    const int sizes[] = {4, 2, 4, 4, 4, 4};
    const int offs[] = {0, 4, 6, 10, 14, 18};
    for (int i = 0; i < 6; i++) {
        glEnableVertexAttribArray(1 + i);
        glVertexAttribPointer(1 + i, sizes[i], GL_FLOAT, GL_FALSE, 24 * sizeof(float), (void *)(offs[i] * sizeof(float)));
        glVertexAttribDivisor(1 + i, 1);
    }
    glBindVertexArray(0);
    g->p_shape = program(VS_SHAPE, FS_SHAPE, true);
    g->p_floor = program(VS_FULL, FS_FLOOR, true);
    g->p_walls = program(VS_FULL, FS_WALLS, true);
    g->p_text = program(VS_TEXT, FS_TEXT, false);
    g->p_down = program(VS_FULL, FS_DOWN, false);
    g->p_up = program(VS_FULL, FS_UP, false);
    g->p_comp = program(VS_FULL, FS_COMP, true);
    g->p_card = program(VS_CARD, FS_CARD, true);
    // HDR if renderable
    g->hdr_fmt = PROF("hdr") ? GL_RGBA16F : GL_RGBA8;   // 8-bit: half the bandwidth (measured -1.1 ms on Iris Xe)
    target_make(&g->scene, 4, 4, g->hdr_fmt);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        g->hdr_fmt = GL_RGBA8;
        glDeleteFramebuffers(1, &g->scene.fbo);
        glDeleteTextures(1, &g->scene.tex);
        memset(&g->scene, 0, sizeof g->scene);
        target_make(&g->scene, 4, 4, g->hdr_fmt);
    }
    load_fonts(g, font_dir);
    // GPU timer (EXT_disjoint_timer_query), optional
    const char *ext = (const char *)glGetString(GL_EXTENSIONS);
    if (ext && strstr(ext, "GL_EXT_disjoint_timer_query")) {
        g->GenQ = (PFNGLGENQUERIESEXTPROC)eglGetProcAddress("glGenQueriesEXT");
        g->BeginQ = (PFNGLBEGINQUERYEXTPROC)eglGetProcAddress("glBeginQueryEXT");
        g->EndQ = (PFNGLENDQUERYEXTPROC)eglGetProcAddress("glEndQueryEXT");
        g->GetQ64 = (PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
        g->GetQi = (PFNGLGETQUERYOBJECTIVEXTPROC)eglGetProcAddress("glGetQueryObjectivEXT");
        if (g->GenQ && g->BeginQ && g->EndQ && g->GetQ64 && g->GetQi) {
            g->GenQ(4, g->queries);
            g->qok = true;
        }
    }
    g->gpu_ms = -1;
    return g;
}

void gfx_destroy(Gfx *g) {
    if (!g) return;
    if (g->p_head) glDeleteProgram(g->p_head);
    if (g->p_handheld) glDeleteProgram(g->p_handheld);
    if (g->handheld) glDeleteTextures(1, &g->handheld);
    for (int i = 0; i < TEXT_CACHE; i++)
        if (g->text[i].tex) {
            glDeleteTextures(1, &g->text[i].tex);
            free(g->text[i].s);
        }
    for (int i = 0; i < FONT_COUNT; i++) pango_font_description_free(g->fonts[i]);
    g_object_unref(g->pctx);
    g_object_unref(g->fmap);
    free(g->batch);
    free(g->upload);
    free(g);
}

void gfx_set_palette(Gfx *g, const Palette *p) { g->pal = *p; }
const Palette *gfx_palette(Gfx *g) { return &g->pal; }
int gfx_w(Gfx *g) { return g->w; }
int gfx_h(Gfx *g) { return g->h; }
float gfx_density(Gfx *g) { return g->density; }
double gfx_time(Gfx *g) { return g->time; }
double gfx_gpu_ms(Gfx *g) { return g->gpu_ms; }

static void viewport(Gfx *g, int w, int h) {
    g->vw = w;
    g->vh = h;
    glViewport(0, 0, w, h);
}

void gfx_begin(Gfx *g, int w, int h, float density, double time) {
    g->w = w;
    g->h = h;
    g->density = density > 0 ? density : 1;
    g->time = time;
    g->frame++;
    if (g->qok) {
        // read the oldest query if ready
        GLuint q = g->queries[(g->qhead + 1) & 3];
        GLint avail = 0;
        // glGenQueries reserves names. Query objects exist only after their first BeginQ.
        if (g->frame > 4) g->GetQi(q, GL_QUERY_RESULT_AVAILABLE_EXT, &avail);
        if (avail) {
            GLuint64 ns = 0;
            g->GetQ64(q, GL_QUERY_RESULT_EXT, &ns);
            if (ns > 0) g->gpu_ms = ns / 1e6;
        }
        g->qhead = (g->qhead + 1) & 3;
        g->BeginQ(GL_TIME_ELAPSED_EXT, g->queries[g->qhead]);
    }
    target_make(&g->scene, w, h, g->hdr_fmt);
    glBindFramebuffer(GL_FRAMEBUFFER, g->scene.fbo);
    viewport(g, w, h);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_SCISSOR_TEST);
    g->clip_on = false;
    g->outer_on = false;
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    g->nbatch = 0;
    g->bg_amount = g->hud_edge = 0;
}

void gfx_flush(Gfx *g) {
    if (!g->nbatch) return;
    if (PROF("noshapes")) { g->nbatch = 0; return; }
    float *u = g->upload;
    for (int i = 0; i < g->nbatch; i++) {
        const Shape *s = &g->batch[i];
        float *o = u + i * 24;
        o[0] = s->cx; o[1] = s->cy; o[2] = s->hx; o[3] = s->hy;
        o[4] = s->rc; o[5] = s->rs;
        o[6] = s->type; o[7] = s->p1; o[8] = s->ew; o[9] = s->glow;
        o[10] = s->fill.r; o[11] = s->fill.g; o[12] = s->fill.b; o[13] = s->fill.a;
        o[14] = s->edge.r; o[15] = s->edge.g; o[16] = s->edge.b; o[17] = s->edge.a;
        o[18] = s->extra[0]; o[19] = s->extra[1]; o[20] = s->extra[2]; o[21] = s->extra[3];
        o[22] = 0; o[23] = 0;
    }
    glUseProgram(g->p_shape);
    set_common(g, g->p_shape);
    glUniform2f(U(g->p_shape, "u_view"), (float)g->vw, (float)g->vh);
    glBindVertexArray(g->shape_vao);
    glBindBuffer(GL_ARRAY_BUFFER, g->inst_vbo);
    glBufferData(GL_ARRAY_BUFFER, MAX_SHAPES * 24 * sizeof(float), NULL, GL_STREAM_DRAW);
    glBufferSubData(GL_ARRAY_BUFFER, 0, g->nbatch * 24 * sizeof(float), u);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, g->nbatch);
    glBindVertexArray(0);
    g->nbatch = 0;
}

void gfx_push(Gfx *g, const Shape *s) {
    if (g->nbatch >= MAX_SHAPES) gfx_flush(g);
    g->batch[g->nbatch++] = *s;
}

void gfx_outer_clip(Gfx *g, float x, float y, float w, float h) {
    gfx_flush(g);
    g->outer_on = w > 0 && h > 0;
    g->outer[0] = x; g->outer[1] = y; g->outer[2] = w; g->outer[3] = h;
    gfx_clip(g, 0, 0, 0, 0);
}

void gfx_clip(Gfx *g, float x, float y, float w, float h) {
    gfx_flush(g);
    if (w <= 0 || h <= 0) {
        if (g->outer_on) { x = g->outer[0]; y = g->outer[1]; w = g->outer[2]; h = g->outer[3]; }
        else {
            glDisable(GL_SCISSOR_TEST);
            g->clip_on = false;
            return;
        }
    } else if (g->outer_on) {
        float x1 = fminf(x + w, g->outer[0] + g->outer[2]), y1 = fminf(y + h, g->outer[1] + g->outer[3]);
        x = fmaxf(x, g->outer[0]); y = fmaxf(y, g->outer[1]);
        w = fmaxf(x1 - x, 1); h = fmaxf(y1 - y, 1);
    }
    glEnable(GL_SCISSOR_TEST);
    int ix = (int)floorf(x), iy = (int)floorf(y), iw = (int)ceilf(w), ih = (int)ceilf(h);
    glScissor(ix, g->vh - iy - ih, iw, ih);
    g->clip_on = true;
}

void gfx_box(Gfx *g, float x, float y, float w, float h, float chamfer, Col fill, Col edge, float ew, float glow) {
    Shape s = shape(SH_BOX, x + w / 2, y + h / 2, w / 2, h / 2);
    s.p1 = chamfer;
    s.fill = fill;
    s.edge = edge;
    s.ew = ew;
    s.glow = glow;
    gfx_push(g, &s);
}

void gfx_line(Gfx *g, float x0, float y0, float x1, float y1, float r, Col fill, float glow) {
    float dx = x1 - x0, dy = y1 - y0, L = sqrtf(dx * dx + dy * dy);
    Shape s = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + r, r);
    if (L > 1e-4f) {
        s.rc = dx / L;
        s.rs = dy / L;
    }
    s.fill = fill;
    s.glow = glow;
    s.edge = col_a(fill, glow > 0 ? 1.0f : 0.0f);
    gfx_push(g, &s);
}

void gfx_glow(Gfx *g, float cx, float cy, float r, Col c) {
    Shape s = shape(SH_CIRCLE, cx, cy, 0.5f, 0.5f);
    s.type = SH_CIRCLE + 16 * SF_ADD;
    s.glow = r / 4.0f;
    s.edge = c;
    s.edge.a = c.a;
    s.fill = col(0, 0, 0, 0);
    gfx_push(g, &s);
}

static void draw_full(Gfx *g, GLuint p, float rx, float ry, float rw, float rh) {
    glUniform4f(U(p, "u_rect"), rx, ry, rw, rh);
    glUniform2f(U(p, "u_view"), (float)g->vw, (float)g->vh);
    glBindVertexArray(g->quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindVertexArray(0);
}

void gfx_set_pet_style(Gfx *g, int style) { g->pet_style = style; }
int gfx_pet_style(Gfx *g) { return g->pet_style; }

// Same premultiplied output and pixel coordinates as the desktop tile.
// Limit the fragment work to the head and its glow, even in a full-screen game.
void gfx_pet_head(Gfx *g, float x, float y, float radius, float facing, bool calm, int plane,
                  const float pose[22][4]) {
    if (radius <= 0) return;
    gfx_flush(g);
    if (!g->p_head) g->p_head = program(VS_FULL, FS_HEAD, false);
    GLuint p = g->p_head;
    float half = ceilf(3.45f * radius);
    glUseProgram(p);
    glUniform4fv(U(p, "u"), 22, &pose[0][0]);
    glUniform4f(U(p, "view"), half, half, facing, 0);
    glUniform2f(U(p, "canvas"), 2*half, 2*half);
    glUniform2f(U(p, "headState"), 0, calm);
    glUniform1i(U(p, "plane"), plane);
    draw_full(g, p, x-half, y-half, 2*half, 2*half);
}

void gfx_background(Gfx *g, float amount, bool drift) {
    // drawn by the composite pass under the scene (saves a full-screen write per frame)
    g->bg_amount = PROF("nobg") ? 0 : amount;
    g->bg_drift = drift;
}

void gfx_floor(Gfx *g, float x, float y, float w, float h, float cell, Col tint, float amount) {
    gfx_flush(g);
    if (PROF("nofloor")) return;
    glUseProgram(g->p_floor);
    set_common(g, g->p_floor);
    glUniform1f(U(g->p_floor, "u_cell"), cell);
    glUniform3f(U(g->p_floor, "u_tint"), tint.r, tint.g, tint.b);
    glUniform1f(U(g->p_floor, "u_amount"), amount);
    draw_full(g, g->p_floor, x, y, w, h);
}

// the wall skeleton: every wall cell's center, joined to wall neighbors; 2x2 wall blocks are filled. Distances
// in cells: octagonal norm (chamfered tubes) and euclidean (the filament). Baked once per grid.
static float oct_n(float x, float y) { x = fabsf(x); y = fabsf(y); return fmaxf(fmaxf(x, y), (x + y) * 0.70710678f); }
static bool wall_at(const uint8_t *grid, int gw, int gh, int x, int y) {
    return x >= 0 && y >= 0 && x < gw && y < gh && grid[y * gw + x];
}
static GLuint bake_walls(const uint8_t *grid, int gw, int gh) {
    int tw = (gw + 1) * SDF_K, th = (gh + 1) * SDF_K;
    uint8_t *px = malloc((size_t)tw * th * 2);
    for (int j = 0; j < th; j++)
        for (int i = 0; i < tw; i++) {
            float qx = -0.5f + (i + 0.5f) / SDF_K, qy = -0.5f + (j + 0.5f) / SDF_K;
            int cx = (int)floorf(qx), cy = (int)floorf(qy);
            float best = 9, eu = 9;
            for (int dy = -1; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++) {
                    int kx = cx + dx, ky = cy + dy;
                    if (!wall_at(grid, gw, gh, kx, ky)) continue;
                    float ex = kx + 0.5f, ey = ky + 0.5f, vx = qx - ex, vy = qy - ey;
                    best = fminf(best, oct_n(vx, vy));
                    eu = fminf(eu, sqrtf(vx * vx + vy * vy));
                    bool r = wall_at(grid, gw, gh, kx + 1, ky), d = wall_at(grid, gw, gh, kx, ky + 1);
                    if (r) {
                        float x = fminf(fmaxf(qx, ex), ex + 1), wx = qx - x;
                        best = fminf(best, oct_n(wx, vy));
                        eu = fminf(eu, sqrtf(wx * wx + vy * vy));
                    }
                    if (d) {
                        float y = fminf(fmaxf(qy, ey), ey + 1), wy = qy - y;
                        best = fminf(best, oct_n(vx, wy));
                        eu = fminf(eu, sqrtf(vx * vx + wy * wy));
                    }
                    // 45-degree rails: a diagonal neighbor with both cells between it open gets a straight
                    // diagonal tube (perpendicular to a 45-degree line the octagonal norm is the euclidean one)
                    for (int sx = -1; sx <= 1; sx += 2) {
                        if (!wall_at(grid, gw, gh, kx + sx, ky + 1) || wall_at(grid, gw, gh, kx + sx, ky) || wall_at(grid, gw, gh, kx, ky + 1)) continue;
                        float bx = ex + sx, by = ey + 1, sdx = bx - ex, sdy = by - ey;
                        float tt = ((qx - ex) * sdx + (qy - ey) * sdy) / 2.0f;
                        tt = fminf(fmaxf(tt, 0), 1);
                        float wx = qx - (ex + sdx * tt), wy = qy - (ey + sdy * tt);
                        float e2 = sqrtf(wx * wx + wy * wy);
                        best = fminf(best, (tt > 0 && tt < 1) ? e2 : oct_n(wx, wy));
                        eu = fminf(eu, e2);
                    }
                    if (r && d && wall_at(grid, gw, gh, kx + 1, ky + 1)) {
                        float wx = qx - fminf(fmaxf(qx, ex), ex + 1), wy = qy - fminf(fmaxf(qy, ey), ey + 1);
                        best = fminf(best, oct_n(wx, wy));
                    }
                }
            px[((size_t)j * tw + i) * 2] = (uint8_t)lroundf(fminf(best / SDF_RANGE, 1) * 255);
            px[((size_t)j * tw + i) * 2 + 1] = (uint8_t)lroundf(fminf(eu / SDF_RANGE, 1) * 255);
        }
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RG8, tw, th, 0, GL_RG, GL_UNSIGNED_BYTE, px);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    free(px);
    return tex;
}

void gfx_walls(Gfx *g, const uint8_t *grid, int gw, int gh, float x, float y, float cell, Col tint, Col fill, float thick, float pulse) {
    gfx_flush(g);
    if (PROF("nowalls")) return;
    uint64_t key = 1469598103934665603ULL ^ ((uint64_t)gw << 40) ^ ((uint64_t)gh << 20);
    for (int i = 0; i < gw * gh; i++) key = (key ^ grid[i]) * 1099511628211ULL;
    GLuint tex = 0;
    for (int i = 0; i < 4; i++)
        if (g->wsdf[i].tex && g->wsdf[i].key == key) tex = g->wsdf[i].tex;
    if (!tex) {
        int k = g->wsdf_next++ & 3;
        if (g->wsdf[k].tex) glDeleteTextures(1, &g->wsdf[k].tex);
        tex = g->wsdf[k].tex = bake_walls(grid, gw, gh);
        g->wsdf[k].key = key;
    }
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUseProgram(g->p_walls);
    set_common(g, g->p_walls);
    glUniform1i(U(g->p_walls, "u_sdf"), 0);
    glUniform2i(U(g->p_walls, "u_gs"), gw, gh);
    glUniform2f(U(g->p_walls, "u_org"), x, y);
    glUniform1f(U(g->p_walls, "u_cell"), cell);
    glUniform3f(U(g->p_walls, "u_tint"), tint.r, tint.g, tint.b);
    glUniform4f(U(g->p_walls, "u_wfill"), fill.r, fill.g, fill.b, fill.a);
    glUniform1f(U(g->p_walls, "u_thick"), thick);
    glUniform1f(U(g->p_walls, "u_pulse"), pulse);
    draw_full(g, g->p_walls, x - cell * 0.5f, y - cell * 0.5f, gw * cell + cell, gh * cell + cell);
}

// ------------------------------------------------------------------------------------------------ text
static uint64_t fnv(const char *s, uint64_t h) {
    while (*s) {
        h ^= (unsigned char)*s++;
        h *= 1099511628211ULL;
    }
    return h;
}

static TextEntry *text_get(Gfx *g, int font, float px, const char *s, float track) {
    int ipx = (int)lroundf(px * 4);   // quarter-px steps
    int itr = (int)lroundf(track * 1000);
    uint64_t key = fnv(s, 1469598103934665603ULL ^ ((uint64_t)font << 56) ^ ((uint64_t)ipx << 24) ^ (uint64_t)(itr & 0xffffff));
    int slot = (int)(key % TEXT_CACHE);
    TextEntry *best = NULL;
    for (int i = 0; i < 8; i++) {
        TextEntry *e = &g->text[(slot + i) % TEXT_CACHE];
        if (e->tex && e->key == key && e->s && !strcmp(e->s, s)) {
            e->used = g->frame;
            return e;
        }
        if (!best || !e->tex || (best->tex && e->used < best->used)) best = e;
    }
    TextEntry *e = best;
    if (e->tex) {
        glDeleteTextures(1, &e->tex);
        free(e->s);
        e->tex = 0;
    }
    PangoLayout *L = pango_layout_new(g->pctx);
    PangoFontDescription *fd = pango_font_description_copy(g->fonts[font]);
    pango_font_description_set_absolute_size(fd, ipx / 4.0 * PANGO_SCALE);
    pango_layout_set_font_description(L, fd);
    pango_font_description_free(fd);
    if (itr) {
        PangoAttrList *al = pango_attr_list_new();
        pango_attr_list_insert(al, pango_attr_letter_spacing_new((int)(track * ipx / 4.0 * PANGO_SCALE)));
        pango_layout_set_attributes(L, al);
        pango_attr_list_unref(al);
    }
    pango_layout_set_text(L, s, -1);
    PangoRectangle ink, log;
    pango_layout_get_pixel_extents(L, &ink, &log);
    int x0 = ink.x < log.x ? ink.x : log.x, y0 = ink.y < log.y ? ink.y : log.y;
    int x1 = ink.x + ink.width > log.x + log.width ? ink.x + ink.width : log.x + log.width;
    int y1 = ink.y + ink.height > log.y + log.height ? ink.y + ink.height : log.y + log.height;
    x0 -= 2; y0 -= 2; x1 += 2; y1 += 2;
    int w = x1 - x0, h = y1 - y0;
    if (w < 1) w = 1;
    if (h < 1) h = 1;
    cairo_surface_t *cs = cairo_image_surface_create(CAIRO_FORMAT_A8, w, h);
    cairo_t *cr = cairo_create(cs);
    cairo_move_to(cr, -x0, -y0);
    pango_cairo_show_layout(cr, L);
    cairo_destroy(cr);
    cairo_surface_flush(cs);
    glGenTextures(1, &e->tex);
    glBindTexture(GL_TEXTURE_2D, e->tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, cairo_image_surface_get_stride(cs));
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, w, h, 0, GL_RED, GL_UNSIGNED_BYTE, cairo_image_surface_get_data(cs));
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    cairo_surface_destroy(cs);
    g_object_unref(L);
    e->key = key;
    e->s = strdup(s);
    e->w = w;
    e->h = h;
    e->lw = log.width;
    e->ox = log.x - x0;
    e->oy = log.y - y0;
    e->used = g->frame;
    return e;
}

float gfx_text_w(Gfx *g, int font, float px, const char *s, float track) {
    if (!s || !*s) return 0;
    return (float)text_get(g, font, px, s, track)->lw;
}

float gfx_text(Gfx *g, int font, float px, const char *s, float x, float y, int align, Col c, float track) {
    if (!s || !*s || c.a <= 0) return 0;
    TextEntry *e = text_get(g, font, px, s, track);
    gfx_flush(g);
    float lx = x;
    if (align == AL_CENTER) lx = x - e->lw * 0.5f;
    else if (align == AL_RIGHT) lx = x - e->lw;
    float tx = roundf(lx) - e->ox, ty = roundf(y) - e->oy;
    glUseProgram(g->p_text);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, e->tex);
    glUniform1i(U(g->p_text, "u_tex"), 0);
    glUniform1f(U(g->p_text, "u_edge"), g->hud_edge);
    glUniform4f(U(g->p_text, "u_col"), c.r, c.g, c.b, c.a);
    glUniform4f(U(g->p_text, "u_rect"), tx, ty, (float)e->w, (float)e->h);
    glUniform2f(U(g->p_text, "u_view"), (float)g->vw, (float)g->vh);
    glBindVertexArray(g->quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindVertexArray(0);
    return (float)e->lw;
}

// ------------------------------------------------------------------------------------------------ layer
void gfx_layer_begin(Gfx *g, int w, int h) {
    gfx_flush(g);
    target_make(&g->layer, w, h, g->hdr_fmt);
    glBindFramebuffer(GL_FRAMEBUFFER, g->layer.fbo);
    viewport(g, w, h);
    glDisable(GL_SCISSOR_TEST);
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    g->in_layer = true;
}
void gfx_layer_end(Gfx *g) {
    gfx_flush(g);
    glBindFramebuffer(GL_FRAMEBUFFER, g->scene.fbo);
    viewport(g, g->w, g->h);
    g->in_layer = false;
}
void gfx_layer_draw(Gfx *g, float cx, float cy, float w, float h, float angle, float alpha, float cut) {
    gfx_flush(g);
    glUseProgram(g->p_card);
    set_common(g, g->p_card);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, g->layer.tex);
    glUniform1i(U(g->p_card, "u_tex"), 0);
    glUniform2f(U(g->p_card, "u_view"), (float)g->vw, (float)g->vh);
    glUniform4f(U(g->p_card, "u_card"), cx, cy, w, h);
    glUniform1f(U(g->p_card, "u_ang"), angle);
    glUniform1f(U(g->p_card, "u_alpha"), alpha);
    glUniform1f(U(g->p_card, "u_cut"), cut);
    glBindVertexArray(g->quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindVertexArray(0);
}

// ------------------------------------------------------------------------------------------------ finish
static void pass(Gfx *g, GLuint p, Target *dst, int w, int h) {
    if (dst) {
        glBindFramebuffer(GL_FRAMEBUFFER, dst->fbo);
        viewport(g, dst->w, dst->h);
    } else {
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
        viewport(g, w, h);
    }
    glUniform4f(U(p, "u_rect"), 0, 0, 0, 0);
    glUniform2f(U(p, "u_view"), (float)g->vw, (float)g->vh);
    glBindVertexArray(g->quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

void gfx_finish(Gfx *g, const Post *post) {
    gfx_flush(g);
    glDisable(GL_SCISSOR_TEST);
    int levels = PROF("nobloom") ? 0 : post->bloom_levels;
    if (levels > BLOOM_MAX) levels = BLOOM_MAX;
    if (post->bloom <= 0) levels = 0;
    glDisable(GL_BLEND);
    if (levels > 0) {
        // the chain starts at quarter resolution: the first 13-tap pass reads the full-res scene with a doubled
        // stride (bilinear taps), which is plenty for a soft halo and saves the half-res level (~0.3 ms on Iris Xe)
        int w = g->w / 4, h = g->h / 4;
        for (int i = 0; i < levels; i++) {
            target_make(&g->bloom[i], w, h, g->hdr_fmt);
            w = w / 2 > 1 ? w / 2 : 1;
            h = h / 2 > 1 ? h / 2 : 1;
        }
        glUseProgram(g->p_down);
        glUniform1i(U(g->p_down, "u_src"), 0);
        glActiveTexture(GL_TEXTURE0);
        for (int i = 0; i < levels; i++) {
            Target *src = i == 0 ? &g->scene : &g->bloom[i - 1];
            glBindTexture(GL_TEXTURE_2D, src->tex);
            float st = i == 0 ? 2.0f : 1.0f;
            glUniform2f(U(g->p_down, "u_texel"), st / src->w, st / src->h);
            glUniform1i(U(g->p_down, "u_pre"), i == 0);
            pass(g, g->p_down, &g->bloom[i], 0, 0);
        }
        glUseProgram(g->p_up);
        glUniform1i(U(g->p_up, "u_src"), 0);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE);
        for (int i = levels - 1; i > 0; i--) {
            glBindTexture(GL_TEXTURE_2D, g->bloom[i].tex);
            glUniform2f(U(g->p_up, "u_texel"), 1.0f / g->bloom[i].w, 1.0f / g->bloom[i].h);
            glUniform1f(U(g->p_up, "u_k"), 0.9f);
            pass(g, g->p_up, &g->bloom[i - 1], 0, 0);
        }
        glDisable(GL_BLEND);
    }
    glUseProgram(g->p_comp);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, g->scene.tex);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, levels > 0 ? g->bloom[0].tex : g->scene.tex);
    glActiveTexture(GL_TEXTURE0);
    glUniform1i(U(g->p_comp, "u_scene"), 0);
    glUniform1i(U(g->p_comp, "u_bloom"), 1);
    set_common(g, g->p_comp);
    glUniform1f(U(g->p_comp, "u_hasbloom"), levels > 0 ? 1.0f : 0.0f);
    glUniform3f(U(g->p_comp, "u_bg"), g->pal.bg.r, g->pal.bg.g, g->pal.bg.b);
    glUniform3f(U(g->p_comp, "u_acc"), g->pal.accent.r, g->pal.accent.g, g->pal.accent.b);
    glUniform3f(U(g->p_comp, "u_acc2"), g->pal.accent2.r, g->pal.accent2.g, g->pal.accent2.b);
    glUniform1f(U(g->p_comp, "u_bgamt"), g->bg_amount);
    g->hud_edge = post->edge_fade;
    glUniform1f(U(g->p_comp, "u_edge"), post->edge_fade);
    // the channel split only where it can be seen: medium/full CRT, or a hit's kick
    glUniform1f(U(g->p_comp, "u_split"), (post->aberr > 0.5f || post->kick > 0.02f) ? 1.0f : 0.0f);
    {   // the backdrop's light pools: positions depend on time only, so they are computed here, not per pixel
        float t = g->bg_drift ? (float)g->time : 0.0f, asp = (float)g->w / (float)(g->h > 0 ? g->h : 1);
        glUniform2f(U(g->p_comp, "u_c1"), 0.18f * asp + 0.04f * sinf(t * 0.11f), 1.02f + 0.03f * cosf(t * 0.13f));
        glUniform2f(U(g->p_comp, "u_c2"), 0.86f * asp + 0.05f * cosf(t * 0.09f), -0.05f + 0.03f * sinf(t * 0.12f));
        glUniform2f(U(g->p_comp, "u_c3"), 0.55f * asp + 0.20f * sinf(t * 0.05f), 0.55f);
        Col rc = pal_rainbow(&g->pal, t * 0.01f + 0.15f);
        glUniform3f(U(g->p_comp, "u_rbc"), rc.r, rc.g, rc.b);
    }
    glUniform4f(U(g->p_comp, "u_crt"), post->scan, post->mask, post->curve, post->vignette);
    glUniform4f(U(g->p_comp, "u_fx"), post->aberr, post->bloom, post->kick, post->dim);
    glUniform4f(U(g->p_comp, "u_tv"), post->open, post->close, post->desat, (float)fmod(g->time, 97.0));
    glUniform2f(U(g->p_comp, "u_shake"), post->shake_x, post->shake_y);
    pass(g, g->p_comp, NULL, g->w, g->h);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    if (g->qok) g->EndQ(GL_TIME_ELAPSED_EXT);
}

// No filtering between source pixels. Round the origin as well as the scale on odd-sized displays.
void gfx_handheld(Gfx *g, const uint32_t *pixels, int w, int h, int stride, Post post) {
    static const char *fs = GLSL_HEAD
        "in vec2 v_uv; out vec4 o; uniform sampler2D u_tex; uniform float u_gain;\n"
        "void main(){ o=vec4(texture(u_tex,v_uv).rgb*u_gain,1.0); }\n";
    if (!g->p_handheld) {
        g->p_handheld = program(VS_TEXT, fs, false);
        glGenTextures(1, &g->handheld);
    }
    bool crt = post.scan > 0;
    if (!crt) {
        // CRT off bypasses the composite's tone mapping, vignette and grain.
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
    }
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_BLEND);
    float scale = fminf((float)g->w / w, (float)g->h / h);
    if (scale >= 1) scale = floorf(scale);
    int dw = (int)roundf(w * scale), dh = (int)roundf(h * scale);
    GLuint p = g->p_handheld;
    glUseProgram(p);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, g->handheld);
    if (w != g->handheld_w || h != g->handheld_h) {
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        g->handheld_w = w;
        g->handheld_h = h;
    }
    glPixelStorei(GL_UNPACK_ROW_LENGTH, stride);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    glUniform1i(U(p, "u_tex"), 0);
    glUniform1f(U(p, "u_gain"), crt ? 1.0f : 1.0f - post.dim);
    glUniform4f(U(p, "u_rect"), (g->w - dw) / 2, (g->h - dh) / 2, dw, dh);
    glUniform2f(U(p, "u_view"), g->w, g->h);
    glBindVertexArray(g->quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindVertexArray(0);
    glEnable(GL_BLEND);
    if (crt) {
        post.bloom = 0;
        gfx_finish(g, &post);
    } else if (g->qok) g->EndQ(GL_TIME_ELAPSED_EXT);
}

// icon mode: the scene target with alpha (glows become translucent color), straight RGBA PNG
void gfx_begin_icon(Gfx *g, int w, int h, float density) {
    gfx_begin(g, w, h, density, 0);
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
}
bool gfx_save_scene_png(Gfx *g, const char *path) {
    gfx_flush(g);
    glBindFramebuffer(GL_FRAMEBUFFER, g->scene.fbo);
    float *px = malloc((size_t)g->w * g->h * 4 * sizeof(float));
    if (g->hdr_fmt == GL_RGBA8) {   // an 8-bit scene reads back as bytes (GL_FLOAT is only for float targets)
        uint8_t *b = malloc((size_t)g->w * g->h * 4);
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glReadPixels(0, 0, g->w, g->h, GL_RGBA, GL_UNSIGNED_BYTE, b);
        for (size_t i = 0; i < (size_t)g->w * g->h * 4; i++) px[i] = b[i] / 255.0f;
        free(b);
    } else {
        glReadPixels(0, 0, g->w, g->h, GL_RGBA, GL_FLOAT, px);
    }
    cairo_surface_t *cs = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, g->w, g->h);
    cairo_surface_flush(cs);
    uint8_t *d = cairo_image_surface_get_data(cs);
    int st = cairo_image_surface_get_stride(cs);
    for (int y = 0; y < g->h; y++)
        for (int x = 0; x < g->w; x++) {
            const float *p = px + ((size_t)(g->h - 1 - y) * g->w + x) * 4;
            float r = p[0], gg = p[1], b = p[2], a = p[3];
            float m = fmaxf(r, fmaxf(gg, b));
            float ao = fminf(1.0f, fmaxf(a, m));
            if (m > 1.0f) { r /= m; gg /= m; b /= m; }   // keep the hue of over-bright light
            // cairo wants premultiplied ARGB; light (alpha 0) becomes translucent color
            uint32_t A = (uint32_t)lroundf(ao * 255), R = (uint32_t)lroundf(fminf(r, ao) * 255),
                     G = (uint32_t)lroundf(fminf(gg, ao) * 255), B = (uint32_t)lroundf(fminf(b, ao) * 255);
            ((uint32_t *)(d + (size_t)y * st))[x] = (A << 24) | (R << 16) | (G << 8) | B;
        }
    cairo_surface_mark_dirty(cs);
    bool ok = cairo_surface_write_to_png(cs, path) == CAIRO_STATUS_SUCCESS;
    cairo_surface_destroy(cs);
    free(px);
    return ok;
}

void gfx_read(Gfx *g, uint8_t *buf) {
    gfx_flush(g);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    uint8_t *tmp = malloc((size_t)g->w * g->h * 4);
    glReadPixels(0, 0, g->w, g->h, GL_RGBA, GL_UNSIGNED_BYTE, tmp);
    for (int y = 0; y < g->h; y++) memcpy(buf + (size_t)y * g->w * 4, tmp + (size_t)(g->h - 1 - y) * g->w * 4, (size_t)g->w * 4);
    free(tmp);
}

bool gfx_save_png(Gfx *g, const char *path) {
    uint8_t *buf = malloc((size_t)g->w * g->h * 4);
    gfx_read(g, buf);
    cairo_surface_t *cs = cairo_image_surface_create(CAIRO_FORMAT_RGB24, g->w, g->h);
    cairo_surface_flush(cs);
    uint8_t *d = cairo_image_surface_get_data(cs);
    int st = cairo_image_surface_get_stride(cs);
    for (int y = 0; y < g->h; y++)
        for (int x = 0; x < g->w; x++) {
            uint8_t *s = buf + ((size_t)y * g->w + x) * 4;
            uint32_t *o = (uint32_t *)(d + (size_t)y * st) + x;
            *o = 0xff000000u | ((uint32_t)s[0] << 16) | ((uint32_t)s[1] << 8) | s[2];
        }
    cairo_surface_mark_dirty(cs);
    bool ok = cairo_surface_write_to_png(cs, path) == CAIRO_STATUS_SUCCESS;
    cairo_surface_destroy(cs);
    free(buf);
    return ok;
}
