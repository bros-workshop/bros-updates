"""Moonshine's first picture: somebody left the bottle open. bottle.py 3840 2160 out.png "n=700e6,spp=8,tile=240" """
import numpy as np

import glab
import moth
import post
from glab import Prog, Tex, draw

SCENE = moth.NOISE + """
uniform sampler2D fly, refl, air; uniform float time, aspect, px, ground, expo; uniform vec3 bottle; uniform float bs; uniform vec2 jit; uniform float haze;
#define PER 2.6
const vec3 HONEY=vec3(1.,.46,.055), EMBER=vec3(1.,.22,.02), PALE=vec3(1.,.74,.30);
float hash(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
float fbm(vec3 p){float a=.5,s=0.;for(int i=0;i<5;i++){s+=a*gn(p);p=p*2.03+7.1;a*=.5;}return s;}
mat2 rot(float a){float c=cos(a),s=sin(a);return mat2(c,-s,s,c);}
// a cut bottle: planes only, so every edge is sharp. Height one, standing on y=0
float gem(vec3 p,float n,float r,float tilt,float ph){float a=atan(p.z,p.x)+ph,k=6.2831853/n;a=(floor(a/k)+.5)*k-ph;return dot(p,normalize(vec3(cos(a),tilt,sin(a))))-r;}
float body(vec3 p,float o){
 float d=gem(p-vec3(0,.24,0),7.,.250-o,-.34,.0);                 // widening up
 d=max(d,gem(p-vec3(0,.24,0),7.,.262-o,.62,.4488));               // and closing in, turned half a face
 d=max(d,gem(p,14.,.300-o,0.,.1));
 return max(d,-p.y+o*1.9);}
float neck(vec3 p,float r){float d=gem(p,7.,r,0.,.2);return max(d,max(p.y-.86,.40-p.y));}
float outer(vec3 p){float lip=max(gem(p,7.,.118,.0,.2),abs(p.y-.84)-.024);lip=max(lip,gem(p-vec3(0,.84,0),7.,.112,.75,.2));lip=max(lip,gem(p-vec3(0,.84,0),7.,.112,-.75,.2));
 return min(min(body(p,0.),neck(p,.078)),lip);}
float inner(vec3 p){return min(body(p,.040),max(gem(p,7.,.050,0.,.2),max(p.y-.9,.35-p.y)));}
float stopper(vec3 p){p-=vec3(-.56,.098,.16);p.xy*=rot(1.25);p.xz*=rot(.4);float d=gem(p,7.,.100,.72,0.);d=max(d,gem(p,7.,.100,-.72,.4488));d=max(d,gem(p,7.,.118,.0,.2));
 float st=max(gem(p,7.,.044,-.06,.2),max(p.y,-p.y-.24));return min(d,st);}
float glass(vec3 p){return min(outer(p),stopper(p));}
vec3 nrm(vec3 p,int w){vec2 e=vec2(.0007,-.0007);
#define M(q) (w==0?glass(q):inner(q))
 return normalize(e.xyy*M(p+e.xyy)+e.yyx*M(p+e.yyx)+e.yxy*M(p+e.yxy)+e.xxx*M(p+e.xxx));}
vec4 film(vec3 ro,vec3 rd,sampler2D s){ // the light with wings, as the glass and the stone see it: a picture hanging at z=0
 float t=(0.-(bottle.z+ro.z*bs))/(rd.z*bs+1e-5); if(rd.z>-.02) return vec4(0); vec3 w=bottle+ro*bs+rd*bs*t; w.y+=0.; float k=PER/(PER-0.);
 vec2 u=vec2(((w.x-aspect*.5)*k)/aspect+.5,(w.y-.5)*k+.5); return u.x<0.||u.x>1.||u.y<0.||u.y>1.?vec4(0):texture(s,u);}
vec3 env(vec3 ro,vec3 rd){ // a dark room: two tall windows far off, and the light itself
 float a=atan(rd.x,-rd.z); vec3 c=vec3(.0015,.0022,.0042);
 float st=smoothstep(.05,.0,abs(a+1.9)-.10)*smoothstep(-.1,.25,rd.y)*smoothstep(1.,.5,rd.y); c+=st*vec3(.10,.17,.30)*1.6;
 st=smoothstep(.04,.0,abs(a-2.2)-.05)*smoothstep(-.1,.25,rd.y)*smoothstep(1.,.5,rd.y); c+=st*vec3(.30,.24,.18)*.9;
 c+=HONEY*pow(max(rd.y,0.),6.)*.9; c+=min(film(ro,rd,air).rgb,vec3(3.))*1.0; return c;}
vec3 liquid(vec3 p){ // light in a bottle: it turns, slowly, and gathers into threads
 vec3 q=p*3.3;q.xz*=rot(p.y*5.+time*.17);q.y-=time*.10;
 float w=fbm(q*.8+2.),f=fbm(q+2.6*w),g=fbm(q*1.7-3.2*w+4.); float a=max(1.-abs(f)*4.6,0.),b=max(1.-abs(g)*5.5,0.); float top=smoothstep(.12,.34,p.y);
 float sh=smoothstep(-.05,.42,w+.5*g);
 return EMBER*.10+HONEY*(.02+.62*sh*sh+.10*top)+vec3(1.,.56,.13)*(pow(a,9.)*16.+pow(b,12.)*11.)*(.25+1.2*sh);}
float level(vec3 p){return p.y-.335-.006*sin(p.x*17.+time*.6)-.004*sin(p.z*21.-time*.5);}
float march(vec3 ro,vec3 rd,int w,float sgn,float far){float t=.0015;for(int i=0;i<110;i++){float d=sgn*(w==0?glass(ro+rd*t):inner(ro+rd*t));if(d<.00025)return t;t+=max(d*.93,.0003);if(t>far)break;}return -1.;}
vec3 floorc(vec3 p,vec3 rd,float bounce);
vec3 inside(vec3 ro,vec3 rd,float seed){ // through glass, liquid and air, up to nine surfaces
 vec3 thr=vec3(1),c=vec3(0); vec3 n=nrm(ro,0); float fr=.04+.96*pow(1.-max(dot(-rd,n),0.),5.);
 vec3 rr=reflect(rd,n); c+=fr*env(ro,rr); thr*=1.-fr; rd=refract(rd,n,1./1.52); ro-=n*.002; int med=1; // 1 glass, 2 inside
 for(int b=0;b<9;b++){
  if(med==1){ float a=march(ro,rd,0,-1.,2.5), i=march(ro,rd,1,1.,2.5);
   if(i>0.&&(a<0.||i<a)){ro+=rd*i;thr*=exp(-i*vec3(.10,.25,.7));vec3 m=nrm(ro,1);float ior=level(ro)<0.?1.34:1.;vec3 r=refract(rd,m,1.52/ior);
     if(dot(r,r)<.01){rd=reflect(rd,m);ro+=m*.002;}else{rd=r;ro-=m*.002;med=2;}}
   else{ if(a<0.) break; ro+=rd*a;thr*=exp(-a*vec3(.10,.25,.7));vec3 m=nrm(ro,0);vec3 r=refract(rd,-m,1.52);
     if(dot(r,r)<.01){rd=reflect(rd,-m);ro-=m*.002;c+=thr*HONEY*.02;}
     else{ro+=m*.002; float t=(0.-ro.y)/rd.y; if(rd.y<-.01){c+=thr*floorc(ro+rd*t,rd,0.);} else c+=thr*env(ro,r); return c;}}}
  else{ float a=march(ro,rd,1,-1.,2.5); if(a<0.) a=.02; float ds=a/14.; vec3 e=vec3(0);float od=0.;
   for(int k=0;k<14;k++){vec3 p=ro+rd*(float(k)+seed)*ds; if(level(p)<0.){e+=liquid(p)*ds*exp(-od*vec3(.4,1.1,3.2));od+=ds;} else e+=HONEY*.30*ds*(1.+3.*max(gn(vec3(p.xz*22.,p.y*5.-time*.5)),0.));}
   // the surface of the liquid shines like a coin
   float l0=level(ro),l1=level(ro+rd*a); if(l0*l1<0.){float t=a*l0/(l0-l1);e+=mix(HONEY,PALE,.4)*.55*(.4+.6*pow(1.-abs(rd.y),3.));}
   c+=thr*e*.80;thr*=exp(-od*vec3(.4,1.1,3.2)); ro+=rd*a;vec3 m=nrm(ro,1);float ior=level(ro)<0.?1.34:1.;vec3 r=refract(rd,-m,ior/1.52);
   if(dot(r,r)<.01){rd=reflect(rd,-m);ro-=m*.002;}else{rd=r;ro+=m*.002;med=1;}}
 }
 return c+thr*env(ro,rd);}
float pool(vec2 p){ // light bent by the cut faces and laid on the stone
 float r=length(p),a=atan(p.y,p.x); vec3 q=vec3(a*2.2,r*2.6,time*.05); float w=fbm(q*1.2);
 float l=0.; for(int i=0;i<3;i++){float f=gn(vec3(cos(a)*3.+float(i)*4.,sin(a)*3.,r*(2.3+float(i))+w*2.2+time*.04)); l+=pow(max(1.-abs(f)*(7.+2.*float(i)),0.),4.);}
 float ray=pow(.5+.5*cos(a*7.+2.*w+.6),5.)+.6*pow(.5+.5*cos(a*7.-3.*w+3.4),9.);
 return (l*1.1+.35+1.5*ray)/(1.+5.*r*r)*exp(-r*.72)*smoothstep(.16,.42,r);}
vec3 floorc(vec3 p,vec3 rd,float bounce){ // wet black slate
 vec2 g=p.xz*3.; float n1=fbm(vec3(g*1.1,1.)),n2=fbm(vec3(g*vec2(7.,5.),2.)); float dry=smoothstep(-.12,.22,n1+n2*.35);
 vec3 n=normalize(vec3(n2*.050+.022*gn(vec3(g*31.,4.)),1.,.050*fbm(vec3(g*6.,8.))+.022*gn(vec3(g*31.,9.)))*vec3(mix(.35,1.,dry),1.,mix(.35,1.,dry)));
 float al=.030+.05*max(n2,0.)+.03*dry; vec3 c=al*pool(p.xz)*mix(HONEY,PALE,.15)*5.;
 float cs=max(dot(-rd,n),0.); float fr=(.05+.95*pow(1.-cs,5.))*mix(1.,.45,dry);
 return c+fr*.0;}
vec3 floorn(vec3 p,out float fr,vec3 rd){vec2 g=p.xz*3.;float n1=fbm(vec3(g*1.1,1.)),n2=fbm(vec3(g*vec2(7.,5.),2.)); float dry=smoothstep(-.12,.22,n1+n2*.35);
 vec3 n=normalize(vec3((n2*.05+.022*gn(vec3(g*31.,4.)))*mix(.30,1.,dry),1.,(.05*fbm(vec3(g*6.,8.))+.022*gn(vec3(g*31.,9.)))*mix(.30,1.,dry)));
 fr=(.05+.95*pow(1.-max(dot(-rd,n),0.),5.))*mix(1.05,.38,dry); return n;}
void main(){
 vec2 u=uv+jit*px; vec2 s=vec2(u.x*aspect-aspect*.5,u.y-.5);
 vec3 cam=vec3(aspect*.5,.5,PER), dir=normalize(vec3(s,-PER));
 vec3 ro=(cam-bottle)/bs, rd=dir; float seed=hash(gl_FragCoord.xy+jit*91.);
 // the room: ink, and a little smoke that only shows where there is light
 vec3 sm=vec3(u.x*aspect*1.5,u.y*1.9-time*.012,time*.02); float smoke=.5+.9*fbm(sm+1.6*fbm(sm*1.7+3.));
 vec3 c=mix(vec3(.0011,.0016,.0036),vec3(.0024,.0034,.0078),smoothstep(0.,1.,u.y))*(.6+.8*smoke);
 vec3 lit=texture(air,u).rgb; c+=lit*haze*smoothstep(.25,.95,smoke)*vec3(1.,.82,.62);
 float tf=(0.-ro.y)/rd.y; bool hitf=rd.y<0.;
 // bounding box around the bottle and its stopper
 vec3 bc=vec3(-.10,.45,0); float bb=dot(bc-ro,rd); float bd=length(ro+rd*bb-bc); float t=-1.;
 if(bd<.80) {t=max(bb-.85,0.); bool ok=false; for(int i=0;i<140;i++){float d=glass(ro+rd*t);if(d<.0003){ok=true;break;}t+=max(d*.95,.0003);if(t>bb+.85)break;} if(!ok)t=-1.;}
 if(t>0.&&(!hitf||t<tf)){c=inside(ro+rd*t,rd,seed);}
 else if(hitf){vec3 p=ro+rd*tf; float fr; vec3 n=floorn(p,fr,rd); vec3 f=floorc(p,rd,1.);
  vec3 r=reflect(rd,n); r.y=max(r.y,.004); vec3 rc=vec3(0);
  float b2=dot(bc-p,r),d2=length(p+r*b2-bc); float tt=-1.; if(d2<.8){tt=max(b2-.85,.004);bool ok=false;for(int i=0;i<90;i++){float d=glass(p+r*tt);if(d<.0006){ok=true;break;}tt+=max(d*.95,.0005);if(tt>b2+.85)break;}if(!ok)tt=-1.;}
  rc=tt>0.?inside(p+r*tt,r,seed):vec3(.0014,.002,.004)+film(p,r,fly).rgb*.55+film(p,r,air).rgb*.6;
  float fog=exp(-max(-p.z*bs,0.)*1.1); f+=fr*rc; c=mix(c,f,fog*smoothstep(0.,.02,-rd.y));
  // the shadow right under the glass
  }
 c+=texture(fly,u).rgb; o=vec4(c,1);}"""

ACC = "uniform sampler2D s;uniform float k;void main(){o=texture(s,uv)*k;}"
POSE = dict(at=(.90, .675, 0.), size=.52, yaw=-.25, pitch=.75, roll=.62, lift=(.35, .55, .20, .35))


def frame(w, h, time=0., n=60e6, spp=4, pose=None, bottle=(1.33, .085, .10), bs=.30, light=.055, expo=1., seed=0., first=0, tile=0, haze=.12, out=None):
    P = {**POSE, **(pose or {})}
    mouth = (bottle[0], bottle[1] + bs * .80, bottle[2])
    ph = post.pool(w, h, "ph32") if False else _tex(w, h, "ph")
    moth.photons(ph, int(n), time=time, bottle=mouth, ground=bottle[1], first=first, **P)
    sc = post.prog("acc", ACC)
    fly = _tex(w, h, "fly", True)
    draw(sc, fly, s=ph, k=light * w * h / n)
    air = post.bloom(fly)
    acc = _tex(w, h, "acc", False)
    sp = post.prog("scene", SCENE)
    rng = np.random.default_rng(5)
    jit = [((i % 4 + .5) / 4 - .5, (i // 4 + .5) / max(1, spp // 4) - .5) if spp >= 16 else tuple(rng.random(2) - .5) for i in range(spp)]
    one = _tex(w, h, "one", True)
    for i, j in enumerate(jit):
        draw(sp, one, tile=tile, fly=fly, air=air, time=time, aspect=w / h, px=1 / h, ground=bottle[1], bottle=bottle, bs=bs, jit=j, haze=haze)
        draw(sc, acc, add=True, clear=i == 0, s=one, k=1 / spp)
    out = out or _tex(w, h, "out", True)
    return post.finish(acc, post.bloom(acc), out, expo=expo, amount=.055, grain=.016, seed=seed, tint=(1, .93, .85))


_t = {}


def _tex(w, h, tag, half=False):
    if (w, h, tag) not in _t:
        _t[w, h, tag] = Tex(w, h, half=half)
    return _t[w, h, tag]


if __name__ == "__main__":
    import sys
    import time as T
    glab.start()
    w, h, path = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    kw = eval("dict(" + (sys.argv[4] if len(sys.argv) > 4 else "") + ")")
    t0 = T.time()
    post.save(frame(w, h, **kw), path)
    print(round(T.time() - t0, 1), "s")
