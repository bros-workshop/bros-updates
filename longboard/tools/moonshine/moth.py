"""Light with wings: photons through pleated wing sheets, added one by one like the light that gathers on a table under a glass."""
import numpy as np

import glab
from glab import Prog, Tex, mesh

NOISE = """
vec3 h3(vec3 p){p=vec3(dot(p,vec3(127.1,311.7,74.7)),dot(p,vec3(269.5,183.3,246.1)),dot(p,vec3(113.5,271.9,124.6)));return -1.+2.*fract(sin(p)*43758.5453);}
float gn(vec3 p){vec3 i=floor(p),f=fract(p),u=f*f*f*(f*(f*6.-15.)+10.);
 return mix(mix(mix(dot(h3(i),f),dot(h3(i+vec3(1,0,0)),f-vec3(1,0,0)),u.x),mix(dot(h3(i+vec3(0,1,0)),f-vec3(0,1,0)),dot(h3(i+vec3(1,1,0)),f-vec3(1,1,0)),u.x),u.y),
 mix(mix(dot(h3(i+vec3(0,0,1)),f-vec3(0,0,1)),dot(h3(i+vec3(1,0,1)),f-vec3(1,0,1)),u.x),mix(dot(h3(i+vec3(0,1,1)),f-vec3(0,1,1)),dot(h3(i+vec3(1,1,1)),f-vec3(1,1,1)),u.x),u.y),u.z);}
"""

VS = """#version 450
uniform vec4 wing[40];      // five sheets of eight: outer edge xy, bend xy
uniform vec2 root[5]; 
uniform int base; uniform float only, most, aspect, time, disp, focus, size, persp, ground, mirror;
uniform vec4 dih;           // lift of the fore and hind wings, right and left
uniform vec3 at, bottle, ax, ay, az;
out vec3 col;
#define TAU 6.2831853
""" + NOISE + """
vec4 crom(int w,float t){t*=7.;int i=int(clamp(floor(t),0.,6.));float f=t-float(i);
 vec4 a=wing[w*8+max(i-1,0)],b=wing[w*8+i],c=wing[w*8+i+1],d=wing[w*8+min(i+2,7)];
 return .5*(2.*b+(c-a)*f+(2.*a-5.*b+4.*c-d)*f*f+(3.*b-a-3.*c+d)*f*f*f);}
void main(){
 uint n=uint(gl_VertexID+base);
 vec4 q=vec4(uvec4(n)*uvec4(3859688307u,3468523225u,3117001275u,2801104767u))*2.3283064365386963e-10;
 float pick=mix(only,most,float(n*2517223199u)*2.3283064365386963e-10);
 int w=pick<.27?0:pick<.54?1:pick<.68?2:pick<.82?3:pick<.845?4:pick<.92?5:6;
 float side=(w==1||w==3||w==6)?-1.:1.; int s=w<2?0:w<4?1:w==4?2:3;
 float lam=float(n*2262111973u)*2.3283064365386963e-10, la=(lam-.5)*disp;
 float th=q.x, r=sqrt(q.y);
 float pl=s==0?9.:7.;
 vec3 np=vec3(th*3.2+float(w)*7.3,r*2.2,time*.11+float(w)*3.);
 // the pleats: past one they fold over, and a fold in a sheet of light is a bright line
 float a=mix(.35,1.42,smoothstep(.05,.62,r))*mix(1.,.80,smoothstep(.75,1.,r))*focus*(1.+la);
 a*=1.+.22*sin(th*TAU*2.3+float(w)*1.7+time*.23);
 float ph=.6*gn(np*vec3(.7,1.4,1.));
 float t2=th+a*sin(TAU*(pl*th+ph))/(TAU*pl);
 // slow water in the membrane
 float e=.004;
 vec3 nq=vec3(t2*7.,r*5.,time*.16+float(w)*5.1);
 vec2 g=vec2(gn(nq+vec3(e,0,0))-gn(nq-vec3(e,0,0)),gn(nq+vec3(0,e,0))-gn(nq-vec3(0,e,0)))/(2.*e);
 vec3 nr=nq*2.3+9.;
 g+=.42*vec2(gn(nr+vec3(e,0,0))-gn(nr-vec3(e,0,0)),gn(nr+vec3(0,e,0))-gn(nr-vec3(0,e,0)))/(2.*e);
 float damp=smoothstep(.02,.3,r);
 t2+=g.x*.0125*focus*(1.+2.*la)*damp;
 float r2=r+g.y*.017*focus*(1.+2.*la)*damp;
 r2=1.-pow(max(1.-r2,0.),1.55);                       // piles up at the margin
 r2+=.052*sin(TAU*(r2*3.1+.12*sin(t2*TAU*pl)))*smoothstep(.45,.8,r2)*(1.-smoothstep(.93,1.,r2))*(1.+la);
 // an eye in each wing: the light is pushed out of a small disc and gathers on its rim
 vec2 ec=s==0?vec2(.40,.60):vec2(.34,.62); vec2 el=(vec2(t2,r2)-ec)*vec2(s==0?1.05:.9,1.25); float ed=length(el);
 float er=s==0?.105:.12; if(s<2&&ed<er*2.2){float k=ed/er; float nk=k<1.?mix(.80,1.,pow(k,.5)):k; el*=nk/max(k,1e-3); vec2 z=el/vec2(s==0?1.05:.9,1.25)+ec; t2=z.x; r2=z.y;}
 t2=clamp(t2,0.,1.);
 float scal=1.+.010*cos(TAU*pl*t2)*smoothstep(.6,1.,r2);
 vec4 o=crom(s,t2); vec2 R=root[s];
 float b=clamp(r2,0.,1.03)*scal; vec2 p2=mix(mix(R,o.zw,b),mix(o.zw,o.xy,b),b);
 float bright=1.;
 vec3 p,P;
 if(s==3){ // the ribbons: from the open bottle to the tails, light that has not finished becoming a wing
   float u=q.y, v=q.x*2.-1.;
   vec4 o7=crom(1,.72); float d=(side>0.?dih.z:dih.w); float c=cos(d),sn=sin(d);
   vec2 e0=mix(root[1],o7.xy,.46), e1=mix(root[1],o7.xy,.80); 
   vec3 h0=at+size*(side*e0.x*c*ax+e0.y*ay+e0.x*sn*az), h1=at+size*(side*e1.x*c*ax+e1.y*ay+e1.x*sn*az);
   vec3 B=bottle, B1=bottle+vec3(-.03+side*.03,.24,side*.06), H1=h1+(h1-h0)*.35+vec3(0,-.04,0);
   float t=u; vec3 A=mix(B,B1,t),E=mix(B1,H1,t),G=mix(H1,h0,t); vec3 c0=mix(mix(A,E,t),mix(E,G,t),t);
   vec3 tg=normalize(mix(E-A,G-E,t)+1e-5);
   float tw=time*.13+side*1.1+u*4.2+.8*gn(vec3(u*2.1,time*.09,side*3.));
   vec3 nn=normalize(cross(tg,vec3(sin(tw)*.4,.15,cos(tw)))), bn=cross(tg,nn); vec3 wd=cos(tw)*nn+sin(tw)*bn;
   float pv=v+.60*focus*(1.+la)*sin(TAU*(1.6*v+.5*gn(vec3(v*1.1,u*2.4,time*.12+side))+u*.35))/(TAU*1.6)*1.9;
   pv+=.05*gn(vec3(v*6.,u*9.,time*.2+side*4.));
   float wdt=(.006+.085*smoothstep(.02,.75,u))*(1.-.30*smoothstep(.75,1.,u));
   P=c0+wd*pv*wdt+vec3(.018*gn(vec3(u*3.,time*.14,1.)),0,0);
   P+=.010*vec3(gn(vec3(v*2.,u*6.,time*.2)),gn(vec3(v*2.,u*6.,time*.2+7.)),0.)*smoothstep(.0,.3,u);
   bright=(.42+.5*exp(-u*7.))*(1.-smoothstep(.78,1.,u))*size/.5;
 }else{
 if(s==2){ // the body: a furred spindle, and two feathered antennae
   if(q.z<.62){ // fur: every hair a thread of light, standing up on the shoulders and lying flat toward the tail
     float hid=floor(q.x*900.); vec3 hh=.5+.5*h3(vec3(hid,3.1,7.7)); float v=1.-2.*pow(hh.x,.85); float th2=TAU*fract(hh.y*7.13+hh.z); float fat=exp(-pow((v-.42)*2.6,2.)); float hu=q.y;
     float rad=.026*pow(max(1.-v*v,0.),.55)*(1.+1.05*fat)*(1.+.10*sin(v*31.)*(1.-fat)); float ln=(.012+.050*fat)*(.45+.55*hh.z);
     vec3 rdir=vec3(cos(th2),0,sin(th2)); p=vec3(0,v*.25-.02,0)+rdir*(rad+ln*.55*hu*(1.-.35*hu))+vec3(0,-ln*(.35+.9*hu)*hu,0); p+=.006*hu*hu*h3(vec3(hid,1.,2.)); bright=1.05*(1.-.75*hu);}
   else{float sd=q.x<.5?-1.:1.; float u=fract(q.x*2.); float v=q.y; vec2 c=vec2(sd*(.018+.23*u+.05*u*u),.215+.23*u-.10*u*u);
     vec2 dr=normalize(vec2(sd*(.23+.1*u),.23-.20*u)); vec2 nn=vec2(-dr.y,dr.x)*(q.z<.775?1.:-1.); float cu=(floor(u*30.)+.5)/30.; float ln=.052*pow(sin(3.14*pow(cu,.62)),.8);
     if(v>.16){float k=(v-.16)/.84; vec2 cc=vec2(sd*(.018+.23*cu+.05*cu*cu),.215+.23*cu-.10*cu*cu); c=cc+(nn*.86+dr*.5)*ln*k; } p=vec3(c,.03*u); bright=1.1;}
 }else{
   float d=(s==0?(side>0.?dih.x:dih.y):(side>0.?dih.z:dih.w));
   float curl=.42*r2*r2*(s==0?1.:.6);                  // wings bend, they are not boards
   float x=p2.x, c=cos(d+curl*sign(d)), sn=sin(d+curl*sign(d));
   p=vec3(side*x*c,p2.y,x*sn);
   if(s==1) bright*=1.-smoothstep(.46,.72,r2)*smoothstep(.50,.62,t2)*(1.-smoothstep(.84,.95,t2));
 }
 P=at+size*(p.x*ax+p.y*ay+p.z*az);
 }
 if(pick>.985){ // dust off the wings, falling very slowly and lighting up where it turns to face us
   float id=floor(q.x*260.); vec3 a=.5+.5*h3(vec3(id,1.7,4.1)),b=.5+.5*h3(vec3(id,8.3,2.9)); float ph=fract(a.y-time*(.006+.010*b.x));
   P=at+vec3((a.x-.5)*1.5+.05*sin(time*.21+b.z*20.),(ph-.72)*1.05,(a.z-.35)*1.1); float ang=TAU*fract(q.y*61.7); float rr=(.0007+.0022*pow(b.y,5.)+.0035*max(P.z,0.)*b.z)*sqrt(-2.*log(max(q.z,1e-4)))*.8;
   P+=vec3(cos(ang),sin(ang),0.)*rr; float tw=pow(.5+.5*sin(time*(.35+.6*b.z)+a.x*40.),6.); bright=(.05+.95*tw)*(.25+1.1*b.y*b.y)*smoothstep(0.,.12,ph)*(1.-smoothstep(.85,1.,ph))*smoothstep(1.15,.25,length((P-at).xy))*.62; s=9; }
 P.y=mix(P.y,2.*ground-P.y,mirror);
 float k=persp/(persp-P.z);
 vec2 sc=vec2((P.x-aspect*.5)*k/aspect*2.,((P.y-.5)*k)*2.);
 gl_Position=vec4(sc,0,1); gl_PointSize=1.;
 vec3 lo=vec3(1.,.20,.012),mi=vec3(1.,.50,.055),hi=vec3(.80,.74,.42);
 col=(lam<.5?mix(lo,mi,lam*2.):mix(mi,hi,lam*2.-1.))*bright*k*k;
}"""
FS = "#version 450\nin vec3 col;out vec4 o;void main(){o=vec4(col,1);}"

# apex, down the outer margin, to the inner corner; the bend is where each vein leaves the straight line
FORE = [(1.08, .60, .46, .70), (1.03, .50, .47, .57), (.90, .42, .43, .45), (.82, .32, .39, .35), (.76, .21, .34, .27), (.67, .11, .28, .20),
        (.54, .02, .22, .14), (.36, -.04, .14, .09)]
HIND = [(.56, .04, .30, .10), (.66, -.07, .33, .03), (.68, -.21, .31, -.04), (.62, -.35, .28, -.11), (.50, -.50, .25, -.18), (.60, -1.10, .22, -.52),
        (.31, -.55, .16, -.24), (.13, -.36, .08, -.18)]
ROOTS = [(.03, .12), (.03, .02), (0, 0), (0, 0), (0, 0)]


def basis(yaw, pitch, roll):
    cy, sy, cp, sp, cr, sr = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    Rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
    return Rz @ Rx @ Ry


_prog = None


def photons(tex, count, time=0., at=(1.12, .56, .1), size=.42, yaw=.45, pitch=-.5, roll=.35, lift=(.55, .55, .35, .35), bottle=(1.2, .16, .25),
            mirror=0., ground=.13, focus=1., disp=.10, first=0, chunk=2_000_000, only=0., most=1.):
    global _prog
    _prog = _prog or Prog(FS, VS)
    M = basis(yaw, pitch, roll)
    wing = np.zeros((40, 4), np.float32)
    wing[:8], wing[8:16] = FORE, HIND
    u = dict(wing=wing, only=float(only), most=float(most), aspect=tex.w / tex.h, time=time, disp=disp, focus=focus, size=size, ground=ground, mirror=mirror, persp=2.6, dih=lift, at=at, bottle=bottle,
             ax=M[:, 0], ay=M[:, 1], az=M[:, 2])
    for i, r in enumerate(ROOTS):
        u[f"root[{i}]"] = r
    glab.gl.glEnable(0x8642)
    done = 0
    while done < count:
        n = min(chunk, count - done)
        points(_prog, tex, n, clear=done == 0, base=first + done, **u)
        done += n


def points(prog, to, n, clear, **u):
    prog.use(u)
    glab._target(to if isinstance(to, list) else [to])
    gl = glab.gl
    gl.glDisable(0xC11)
    if clear:
        gl.glClearColor(0, 0, 0, 0)
        gl.glClear(0x4000)
    gl.glEnable(0xBE2)
    gl.glBlendFunc(1, 1)
    gl.glDrawArrays(0, 0, n)
    gl.glFinish()
