#include "common.glsl"
// SPDX-License-Identifier: MIT
// The view from inside the hat: a cone of shot silk, the rim, and the rabbit with his wand under a follow spot.
uniform vec3 cA,cB;uniform float peek,tilt,wink,blink,spark;uniform float lookx,looky;
uniform vec4 at;      // where the rabbit is (x, y, z added), and how big (added to 1)
uniform float wandY;     // how much lower he holds the wand
uniform float pawR,pawL; // how far each paw is out of sight
uniform float matte; // -1: no dust in the air. 1: red where the rabbit shows, green where the opening is
float HIT=0.,OPN=0.;
uniform float shut; // 1: no eyes at all
#define look vec2(lookx,looky)
const float RIM=3.1;const vec3 LIME=vec3(1.0,.93,.70);const float NP=40.;
const vec3 LP=vec3(.98,1.75,8.5);                    // the follow spot
float el(vec3 p,vec3 r){float k0=length(p/r),k1=length(p/(r*r));return k0*(k0-1.)/k1;}
float leaf(vec3 p){float y=clamp(p.y/.86,0.,1.);float w=.128*pow(max(0.,sin(PI*pow(clamp(y*.93+.07,0.,1.),.80))),.62)+.004;float d=length(vec2(p.x/w,p.z/(.36*w+.012)));return max((d-1.)*w*.42,max(-p.y,p.y-.86));}
float ear(vec3 p,float s,float lean,float bend){p.x*=s;p-=vec3(.125,.24,.03);p.xy=rot(lean)*p.xy;float a=leaf(p);if(bend<.01)return a*.75;
  const float yh=.44;float lo=max(a,p.y-yh);vec3 q=p-vec3(0,yh,0);q.xy=rot(bend*1.0)*q.xy;q.yz=rot(bend*.55)*q.yz;q.y+=yh;float up=max(leaf(q),yh-q.y);
  float kn=el(p-vec3(0,yh,0),vec3(mix(.121,.108,smoothstep(.2,1.3,bend)),mix(.09,.05,smoothstep(.2,1.3,bend)),.05));return smin(smin(lo,kn,.03),up,.05)*.7;}
float rab(vec3 q,out float isEar){float h=el(q-vec3(0,.04,.02),vec3(.255,.275,.25));vec3 m=vec3(abs(q.x),q.yz);h=smin(h,el(m-vec3(.12,-.09,-.10),vec3(.165,.15,.16)),.12);
  h=smin(h,el(m-vec3(.045,-.115,-.235),vec3(.075,.06,.06)),.07);h=smin(h,el(q-vec3(0,-.62,.16),vec3(.40,.46,.34)),.20);
  float e=min(ear(q,1.,-.13+.05*sin(iTime*.8)*wink,0.),ear(q,-1.,-.24,wink));isEar=smoothstep(.03,-.01,e-h);return smin(h,e,.06);}
vec3 RP=vec3(-.02,-.60,RIM+.34);
vec3 toR(vec3 p){vec3 q=p-RP-at.xyz-vec3(0,(peek-1.)*1.5,0);q/=1.+at.w;q.xy=rot(tilt)*q.xy;q.yz=rot(-.22)*q.yz;return q;}
uniform float tap;
float cap(vec3 p,vec3 a,vec3 b,float r){vec3 pa=p-a,ba=b-a;float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.);return length(pa-ba*h)-r;}
vec3 PW(){return vec3(.385,-.74+wandY,RIM+.10);}
vec3 WD(){float a=1.02-.55*tap;return normalize(vec3(cos(a),sin(a),-.12));}
float wand(vec3 p,out float w){vec3 a=PW()-WD()*.15;w=dot(p-a,WD())/.89;vec3 q=p-a-WD()*clamp(dot(p-a,WD()),0.,.89);float t=dot(p-a,WD());float r=mix(.019,.0145,w);return max(length(p-a-WD()*t)-r,max(-t,t-.89));}
float rabw(vec3 p,out float e){float h=rab(toR(p),e)*(1.+at.w);vec3 pr=p+vec3(0,pawR,0);float pw=el(pr-PW(),vec3(.085,.075,.075));pw=smin(pw,cap(pr,PW()+vec3(-.01,-.03,.05),PW()+vec3(-.16,-.30,.16),.06),.06);
  pw=min(pw,el(p-vec3(-.36,-.905-pawL,RIM+.015),vec3(.085,.075,.075)));if(pw<h)e=0.;return min(h,pw);}
float solid(vec3 p,out float e){float w,h=rabw(p,e),k=wand(p,w);if(k<h)e=0.;return min(h,k);}
float foldr(float th,float z,out float f){float t=th*NP/(2.*PI)+.22*vn(vec2(th*3.,z*1.4))+.5*(vn1(th*4.+9.)-.5)+.03*sin(iTime*.25+th*3.);f=fract(t);float a=1.-pow(abs(f*2.-1.),2.4);float dp=RIM-z;float g=exp(-pow((dp-.30)/.30,2.));float t2=t*3.+.8*vn(vec2(th*9.,z*5.));a+=g*.20*sin(6.2832*t2)+.10*(vn(vec2(th*22.,z*2.2))-.5);return .05*a;}
const vec3 WARM=vec3(1.0,.235,.015),SKY=vec3(.0,.12,.52); // the stage keeps its colors when the silk flips
vec3 lamp(vec3 d,vec3 o){vec3 p=o+d*((LP.z-o.z)/d.z);float r=length(p.xy-LP.xy);float an=atan(p.y-LP.y,p.x-LP.x);
  float ray=.75+.25*vn1(an*9.+3.)*vn1(an*23.);vec3 c=LIME*(30.*smoothstep(.20,.15,r)+2.6*exp(-r*2.5))+mix(LIME,SKY*1.6,smoothstep(.2,2.4,r))*.42*exp(-r*1.15)*ray+SKY*.035*exp(-r*.3);
  // the rest of the rig, far off and dark
  for(int i=0;i<5;i++){vec2 q=vec2(-2.9+.62*float(i),2.6-.35*float(i));float b=length(p.xy-q);c+=mix(WARM,LIME,.5)*(1.2*smoothstep(.085,.06,b)+.05*exp(-b*4.));}
  return c;}
float vis(vec3 p,vec3 l){vec3 d=l-p;float k=(RIM-p.z)/d.z;vec2 q=(p+d*k).xy;float v=smoothstep(.985,.955,length(q));if(v<=0.)return 0.;vec3 dn=normalize(d);float t=max(0.,(RIM-.5-p.z)/dn.z),e;for(int i=0;i<18;i++){float h=solid(p+dn*t,e);if(h<.006)return v*e*.16;t+=max(h,.02);if(p.z+dn.z*t>4.6)break;}return v;}
void main(){seed(gl_FragCoord.xy);vec2 uv=(gl_FragCoord.xy+rnd2()-.5-.5*iRes)/iRes.y;
  vec3 o=vec3(.34,.30,0.);vec3 f=normalize(vec3(-.92,-.52,RIM)-o);vec3 r=normalize(cross(vec3(0,1,0),f)),u=cross(f,r);vec3 d=normalize(f*1.22+uv.x*r+uv.y*u);
  vec3 L1=LP+.12*vec3(rnd2()-.5,0.);
  float a=dot(d.xy,d.xy),b=dot(o.xy,d.xy),c=dot(o.xy,o.xy)-1.;float t=(-b+sqrt(b*b-a*c))/a;vec3 p=o+d*t;vec3 col=vec3(0);float tm=t;float tR=(RIM-o.z)/d.z;
  if(d.z>0.&&tR<t){
    tm=tR;col=lamp(d,o);float tt=tR-.6,e;bool hit=false;float fz=.018*rnd()*rnd();   // fur: each sample meets a shell a little further out
    for(int i=0;i<80;i++){vec3 q=o+d*tt;vec3 k=toR(q);float st=vn3(k*vec3(150.,46.,150.));float h=rabw(q,e)-fz*smoothstep(.35,.75,st)*(1.-.6*e);if(h<.0012){hit=true;break;}tt+=h*.8;if(q.z>4.8)break;}
    OPN=1.;HIT=hit?1.:0.;
    if(hit){vec3 q=o+d*tt;vec2 ee=vec2(.003,0);float x;vec3 n=normalize(vec3(rabw(q+ee.xyy,x)-rabw(q-ee.xyy,x),rabw(q+ee.yxy,x)-rabw(q-ee.yxy,x),rabw(q+ee.yyx,x)-rabw(q-ee.yyx,x)));
      float rm=pow(1.-abs(dot(n,d)),4.2);vec3 l=normalize(L1-q);float side=max(0.,.12+dot(n.xy,normalize(l.xy)));vec3 k=toR(q);float hair=.6+.8*vn3(k*vec3(130.,40.,130.));
      col=vec3(.0025,.0025,.004)*hair+WARM*.010*max(0.,-n.z)*max(0.,.4-n.y)*hair;col+=LIME*rm*side*4.2*hair+SKY*rm*.35*max(0.,-dot(n.xy,normalize(l.xy)))*hair;
      rabw(q,e);float vein=smoothstep(.05,.0,abs(vn(k.xy*vec2(9.,3.)+4.)+.35*vn(k.xy*vec2(24.,8.))-.66));col+=vec3(1.,.20,.07)*.42*e*(1.-rm*.5)*(1.-.13*vein)*smoothstep(.15,.5,k.y);
      float bl=max(.06,1.-blink);for(float s=-1.;s<2.;s+=2.){vec2 ey=k.xy-vec2(.098*s+look.x,.045+look.y);ey.y/=bl;float ed=length(ey-vec2(0,clamp(ey.y,-.028,.028)));float on=smoothstep(.033,.029,ed)*step(k.z,0.)*(1.-shut);col=mix(col,vec3(3.4,3.35,3.1),on);}}
    // the wand: black lacquer, white tips, the tip alight
    float tw=tR-.6,w;bool hw=false;for(int i=0;i<60;i++){float h=wand(o+d*tw,w);if(h<.0008){hw=true;break;}tw+=h;if(tw>tR+1.5)break;}
    if(hw&&(!hit||tw<tt)){HIT=0.;vec3 q=o+d*tw;vec3 ax=WD();vec3 n=q-(PW()-ax*.15);n=normalize(n-ax*dot(n,ax));vec3 l=normalize(L1-q);float tip=smoothstep(.835,.84,w);
      float sp=pow(max(0.,dot(n,normalize(l-d))),40.);float rm=pow(1.-abs(dot(n,d)),2.);col=mix(vec3(.006)+LIME*(sp*2.2+rm*.35),vec3(.55,.54,.50)*(.35+1.4*max(0.,dot(n,l)))+LIME*rm*.4,tip);col+=vec3(1.,.97,.88)*smoothstep(.84,.90,w)*spark*5.;}
  }else{
    float th=atan(p.y,p.x),fr,x;float e=.003;float h0=foldr(th,p.z,fr);float dh=(foldr(th+e,p.z,x)-foldr(th-e,p.z,x))/(2.*e);
    vec3 rad=vec3(cos(th),sin(th),0),tan=vec3(-sin(th),cos(th),0);float wv=vn(vec2(th*900.,p.z*40.))-.5+.6*(vn(vec2(th*260.,p.z*9.))-.5);vec3 n=normalize(-rad-tan*(dh*1.2+wv*.10));vec3 v=-d;
    float shot=smoothstep(-.45,.45,dot(n,tan)+.25*dot(v,tan));vec3 base=mix(cA,cB,shot);float dep=RIM-p.z;vec3 c0=vec3(0);
    for(int i=0;i<4;i++){float a1=6.2832*rnd();vec3 lp=vec3(sqrt(rnd())*.9*vec2(cos(a1),sin(a1))+vec2(.15,.2),RIM+.03);vec3 l=lp-p;float r2=dot(l,l);l/=sqrt(r2);float nl=max(0.,dot(n,l));vec3 hh=normalize(l+v);
      float sp=pow(max(0.,dot(n,hh)),22.);c0+=(base*nl*nl*.7+mix(base,LIME,.30)*sp*1.7)*max(0.,l.z)/(r2*(1.+7.*dep*dep*dep)+.05);}
    float occ=mix(.03,1.,smoothstep(.0,.045,h0));col=c0/4.*1.9*occ;
    vec3 l=normalize(L1-p);float vs=vis(p,L1)*exp(-dep*1.25);col+=vs*(base*max(0.,dot(n,l))*4.6+LIME*pow(max(0.,dot(n,normalize(l+v))),70.)*2.4)*occ;
    float bz=smoothstep(.30,.295,dep);vec3 band=vec3(.005,.005,.008);float st=smoothstep(.016,.010,abs(dep-.262))*step(.4,fract(th*30.));
    vec3 bc=band*(.9/(dep+.12))*.35*(.7+.6*fbm(vec2(th*60.,dep*30.)))+mix(LIME,cA,.4)*st*.22*exp(-dep*2.)+vs*(band*2.5+st*LIME*.5)+LIME*.16*exp(-pow((dep-.12)/.03,2.))*(.4+.6*max(0.,cos(th+2.2)));col=mix(col,bc,bz);
    col+=LIME*exp(-dep*70.)*.9*(.35+.65*max(0.,cos(th+2.2)));
  }
  #ifdef FILM
  const int N=16;
#else
  const int N=30;
#endif
  float dt=tm/float(N),tt=dt*rnd();float s=0.;for(int i=0;i<N;i++,tt+=dt){vec3 q=o+d*tt;if(q.z<.02)continue;float dens=.35+1.3*fbm3(q*vec3(2.2,2.2,1.3)+vec3(0,0,iTime*.05));s+=vis(q,L1)*dens*dt*exp(-(RIM-q.z)*.35);}
  col+=s*mix(LIME,SKY*2.,.35)*.016;
#ifndef FILM
  {float mt=0.;for(int i=0;i<70;i++){float a=float(i)*1.7+.3;vec3 m=vec3(h11(a),h11(a+3.1),h11(a+7.7));float sp=.010+.022*m.z;
      m=vec3(-1.05+2.*fract(m.x+iTime*sp*.7+.02*sin(iTime*.4+a)),-1.05+2.1*fract(m.y-iTime*sp),1.0+2.6*m.z*m.z+.25);if(i%3==0)m.xy=mix(m.xy,vec2(.35,.45),.45);
      vec3 q=m-o;float z=dot(q,f);if(z<.3)continue;vec2 s=vec2(dot(q,r),dot(q,u))/z*1.22;float g=length(uv-s);float rad=.0010+.0011*h11(a+1.)+.0030*smoothstep(1.9,1.,z);if(g>rad*4.)continue;
      float lit=smoothstep(1.02,.7,length(m.xy))*(.35+.65*smoothstep(-.9,.9,dot(m.xy,normalize(vec2(.98,1.75)))));mt+=lit*(.45+.55*sin(iTime*(.5+h11(a+9.))+a*3.))*smoothstep(rad,rad*.55,g)*min(1.,.0000022/(rad*rad))*1.5;}
    if(matte>-.5)col+=LIME*max(0.,mt);}
#endif
  {vec3 tp=PW()+WD()*.735;vec3 c=tp-o;float z=dot(c,f);vec2 sp=vec2(dot(c,r),dot(c,u))/z*1.22;vec2 q=uv-sp;float g=length(q);col+=spark*LIME*(.0010/(g*g+.0012)*.55+.0000060/((abs(q.x)+.0006)*(abs(q.x)*.02+abs(q.y)+.0008))*exp(-abs(q.x)*16.)+.0000060/((abs(q.y)+.0006)*(abs(q.y)*.02+abs(q.x)+.0008))*exp(-abs(q.y)*20.));}
  fragColor=vec4(matte>.5?vec3(HIT,OPN,0.):col,1);}
