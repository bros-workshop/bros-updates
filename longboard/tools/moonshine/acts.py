"""Moonshine's other two pictures. acts.py shelf|moon WIDTH HEIGHT OUT.png ["key=value,..."]

The shelf is where the bottle came from: the others are still corked, each with something asleep in it, and a wet ring on
the slate shows whose place is empty. The moon is where the moth went."""
import numpy as np

import bottle as one
import glab
import moth
import post
from glab import Prog, draw

# ---------------------------------------------------------------------------------------------------- the shelf
SHELF = one.SCENE.replace("uniform vec3 bottle; uniform float bs;", """uniform vec4 bots[8], inks[8]; uniform int count; uniform vec3 gone; uniform float gbs;
uniform sampler2D sleeper; vec3 bottle, ink; float bs, fill, knot, turn;""").replace(
    "float stopper(vec3 p){p-=vec3(-.56,.098,.16);p.xy*=rot(1.25);p.xz*=rot(.4);", "float stopper(vec3 p){p-=vec3(0.,1.02,0.);p.xz*=rot(.7+turn);").replace(
    "float glass(vec3 p){", "float glass(vec3 p){p.xz*=rot(turn);").replace(
    "float level(vec3 p){return p.y-.335-", "float level(vec3 p){return p.y-fill-")
# what sleeps in it is a sheet of light standing in the middle of the glass
SHELF = SHELF.replace("// the surface of the liquid shines like a coin", """// and whoever is asleep in there
   {vec3 A=ro,Bv=rd;A.xz*=rot(.22*sin(turn*3.));Bv.xz*=rot(.22*sin(turn*3.)); float t=-A.z/(abs(Bv.z)<1e-4?1e-4:Bv.z); if(t>0.&&t<a){vec2 q=(A+Bv*t).xy; q.x*=sin(turn*7.)>0.?1.:-1.; vec2 k=(q-vec2(-.225,.035))/.45; if(k.x>0.&&k.x<1.&&k.y>0.&&k.y<1.) e+=texture(sleeper,k).rgb*knot*exp(-od*.5);}}
   // the surface of the liquid shines like a coin""")
# asleep: darker than the open one, and what is in there is wound up small
SHELF = SHELF.replace("""return EMBER*.10+HONEY*(.02+.62*sh*sh+.10*top)+vec3(1.,.56,.13)*(pow(a,9.)*16.+pow(b,12.)*11.)*(.25+1.2*sh);}""",
    """vec3 e=ink*(.018+.20*sh*sh+.05*top)+ink*(pow(a,9.)*5.+pow(b,12.)*4.)*(.15+.9*sh);
 vec3 c=(p-vec3(.01*sin(time*.4+turn*9.),fill*.56,0.))*vec3(1.15,.80,1.15); float r=length(c); vec3 k=c; k.xz*=rot(r*26.+turn*5.+time*.12); k.xy*=rot(r*17.-turn*3.);
 float w1=max(1.-abs(sin(atan(k.z,k.x)*3.+k.y*46.+gn(k*14.+turn)*2.2))*1.9,0.),w2=max(1.-abs(gn(k*21.+turn*3.))*5.,0.); float in_=smoothstep(.135,.03,r);
 e+=mix(ink,PALE,.35)*knot*in_*1.2*(pow(w1,6.)+pow(w2,6.)); e+=ink*knot*.10*exp(-r*r*40.); return e;}""")
_a, _b = SHELF.index("float pool(vec2 p){"), SHELF.index("void main(){")
SHELF = SHELF[:_a] + SHELF[_a:_b].replace("float al=.030+.05*max(n2,0.)+.03*dry; vec3 c=al*pool(p.xz)*mix(HONEY,PALE,.15)*5.;", """float al=.030+.05*max(n2,0.)+.03*dry; vec3 W=bottle+p*bs; vec3 c=vec3(0);
 for(int i=0;i<count;i++){vec2 q=(W-bots[i].xyz).xz/bots[i].w; q*=rot(inks[i].w); c+=al*pool(q)*mix(HONEY,PALE,.10)*4.2*inks[i].y;}
 // the place that is empty: a ring the wet glass left, still a little warm
 vec2 q=(W-gone).xz/gbs; float r=length(q),a=atan(q.y,q.x); float ring=exp(-pow((r-.262-.012*gn(vec3(cos(a)*2.,sin(a)*2.,4.)))/.011,2.))*(.45+.55*smoothstep(-.3,.5,gn(vec3(cos(a)*1.7,sin(a)*1.7,9.)))); c+=ring*mix(HONEY,PALE,.3)*.55*(.6+.6*dry)+HONEY*.012*exp(-r*r*5.);""") + """
bool hitb(vec3 cam,vec3 dir,int i,out vec3 ro,out float t){ bottle=bots[i].xyz; bs=bots[i].w; fill=inks[i].x; knot=inks[i].z; turn=inks[i].w; ink=mix(HONEY,vec3(1.,.30,.035),clamp(-inks[i].y+1.2,0.,.5)); ro=(cam-bottle)/bs;
 vec3 bc=vec3(0,.52,0); float bb=dot(bc-ro,dir); float bd=length(ro+dir*bb-bc); t=-1.; if(bd>.80||bb<0.) return false; t=max(bb-.85,.004); for(int k=0;k<140;k++){float d=glass(ro+dir*t);if(d<.0003)return true;t+=max(d*.95,.0003);if(t>bb+.85)break;} return false;}
vec3 bottles(vec3 cam,vec3 dir,float far,float seed,inout bool any){ float best=far; int w=-1; for(int i=0;i<count;i++){vec3 ro;float t;if(hitb(cam,dir,i,ro,t)&&t*bs<best){best=t*bs;w=i;}}
 if(w<0){any=false;return vec3(0);} any=true; vec3 ro;float t; hitb(cam,dir,w,ro,t); vec3 c=inside(ro+dir*t,dir,seed)*(.35+.65*clamp(inks[w].y,0.,1.)); return c*exp(min(bots[w].z,0.)*.55);}
void main(){
 vec2 u=uv+jit*px; vec2 s=vec2(u.x*aspect-aspect*.5,u.y-.5); vec3 cam=vec3(aspect*.5,.5,PER), dir=normalize(vec3(s,-PER)); float seed=hash(gl_FragCoord.xy+jit*91.);
 vec3 sm=vec3(u.x*aspect*1.5,u.y*1.9-time*.012,time*.02+5.); float smoke=.5+.9*fbm(sm+1.6*fbm(sm*1.7+3.));
 vec3 c=mix(vec3(.0011,.0016,.0036),vec3(.0024,.0034,.0078),smoothstep(0.,1.,u.y))*(.6+.8*smoke);
 float tf=(ground-cam.y)/dir.y; bool hitf=dir.y<0.; bool any; vec3 b=bottles(cam,dir,hitf?tf:99.,seed,any);
 if(any) c=b;
 else if(hitf){ vec3 P=cam+dir*tf; bottle=vec3(0.,ground,0.); bs=gbs; float fr; vec3 p=(P-bottle)/bs; vec3 n=floorn(p,fr,dir); vec3 f=floorc(p,dir,1.); vec3 r=reflect(dir,n); r.y=max(r.y,.004);
  vec3 rc=bottles(P+vec3(0,.0005,0),r,99.,seed,any); if(!any) rc=vec3(.0014,.002,.004); float fog=exp(-max(-P.z,0.)*.62); f+=fr*rc; c=mix(c,f,fog*smoothstep(0.,.02,-dir.y)); }
 c+=texture(fly,u).rgb; o=vec4(c,1);}"""

BOTS = [  # where it stands, how big; how full, how bright, how awake, which way it is turned
    ((1.400, .105, .14, .455), (.330, 1.20, 1.90, .35)),
    ((.480, .105, -1.05, .440), (.390, .95, 1.35, 2.10)),
    ((.000, .105, -1.95, .440), (.340, .82, 1.00, 4.00)),
    ((-.60, .105, -3.00, .440), (.300, .70, .90, 1.20)),
    ((-1.40, .105, -4.30, .440), (.370, .60, 1.00, 5.10)),
]
GONE = (.965, .105, -.42)


def shelf(w, h, time=0., spp=4, tile=0, seed=0., bots=BOTS, gone=GONE, dust=2e6, nap=12e6):
    blank = one._tex(w, h, "fly", True)
    ph = one._tex(w, h, "ph")
    moth.photons(ph, int(dust), time=time, at=(1.05, .62, -.2), size=.0001, bottle=(9., 9., 0.), ground=.105, only=.985)
    sc = post.prog("acc", one.ACC)
    draw(sc, blank, s=ph, k=.055 * w * h / 60e6 * 2)
    side = 1024
    small, sleeper = one._tex(side, side, "sm"), one._tex(side, side, "sleeper", True)
    moth.photons(small, int(nap), time=time * .3, at=(.44, .50, 0.), size=.62, yaw=.95, pitch=-.10, roll=.10, lift=(1.20, .98, 1.10, .92), bottle=(9., 9., 0.), ground=-9., most=.845)
    draw(sc, sleeper, s=small, k=.11 * side * side / nap)
    acc, sp = one._tex(w, h, "acc"), post.prog("shelf", SHELF)
    rng = np.random.default_rng(5)
    half = one._tex(w, h, "one", True)
    u = {f"bots[{i}]": b for i, (b, _) in enumerate(bots)} | {f"inks[{i}]": k for i, (_, k) in enumerate(bots)}
    for i in range(spp):
        draw(sp, half, tile=tile, fly=blank, refl=blank, air=blank, sleeper=sleeper, time=time, aspect=w / h, px=1 / h, ground=.105, count=len(bots), gone=gone, gbs=.44, haze=.12, jit=tuple(rng.random(2) - .5), **u)
        draw(sc, acc, add=True, clear=i == 0, s=half, k=1 / spp)
    return post.finish(acc, post.bloom(acc), one._tex(w, h, "out", True), expo=1., amount=.055, grain=.016, seed=seed, tint=(1, .93, .85))


# ---------------------------------------------------------------------------------------------------- the moon
MOON = """#version 450
uniform int base; uniform float aspect,time,mirror,ground,persp; uniform vec3 moon; out vec3 col;
""" + moth.NOISE + """
float hgt(vec3 p){float a=1.75*gn(p*1.15+3.);a+=.42*gn(p*2.7+a*.6+7.);a+=.085*gn(p*6.1+a);return a;}
void main(){uint n=uint(gl_VertexID+base); vec4 q=vec4(uvec4(n)*uvec4(3859688307u,3468523225u,3117001275u,2801104767u))*2.3283064365386963e-10; float la=q.z-.5;
 float r=sqrt(q.x),a=6.2831853*q.y; vec2 d=r*vec2(cos(a),sin(a)); vec3 N=vec3(d,sqrt(max(1.-r*r,0.)));
 // a sea of light seen on a ball: it folds, and the folds are its seas and rays
 float e=.004; vec3 T=normalize(cross(N,vec3(.2,1.,.1))),B=cross(N,T); float f=.17*(1.+.10*la);
 vec2 g=vec2(hgt(N+T*e)-hgt(N-T*e),hgt(N+B*e)-hgt(N-B*e))/(2.*e); vec3 M=normalize(N+(T*g.x+B*g.y)*f*.62);
 vec3 P=vec3(moon.xy+M.xy*moon.z,0.); P.y=mix(P.y,2.*ground-P.y,mirror);
 gl_Position=vec4((P.xy-vec2(aspect*.5,.5))*2./vec2(aspect,1.),0,1); gl_PointSize=1.;
 vec3 L=normalize(vec3(-.42,.55,.72)); float lit=.10+.90*smoothstep(-.25,.95,dot(M,L)); if(M.z<0.)lit=0.;
 vec3 lo=vec3(1.,.17,.010),mi=vec3(1.,.44,.050),hi=vec3(.80,.72,.44); vec3 c=la<0.?mix(mi,lo,-la*2.):mix(mi,hi,la*2.);
 float low=smoothstep(.35,-.95,M.y); c=mix(c,c*vec3(1.,.50,.30),low*.75); col=c*lit;}"""
MOONFS = "#version 450\nin vec3 col;out vec4 o;void main(){o=vec4(col,1);}"
SKY = one.SCENE[:one.SCENE.index("void main(){")] + """
uniform vec3 moon;
void main(){
 vec2 u=uv+jit*px; vec2 s=vec2(u.x*aspect-aspect*.5,u.y-.5); vec3 cam=vec3(aspect*.5,.5,PER), dir=normalize(vec3(s,-PER));
 vec3 sm=vec3(u.x*aspect*1.5,u.y*1.9-time*.012,time*.02+9.); float smoke=.5+.9*fbm(sm+1.6*fbm(sm*1.7+3.)); vec3 lit=texture(air,u).rgb;
 vec3 c=mix(vec3(.0011,.0016,.0036),vec3(.0024,.0034,.0078),smoothstep(0.,1.,u.y))*(.6+.8*smoke)+lit*haze*smoothstep(.25,.95,smoke)*vec3(1.,.82,.62);
 // the moon keeps the sky behind it off, and has a cold edge on the side away from its own light
 vec2 d=(vec2(u.x*aspect,u.y)-moon.xy)/moon.z; float r=length(d); c+=vec3(.20,.30,.62)*.16*smoothstep(.93,.995,r)*smoothstep(1.008,.998,r)*smoothstep(-.1,.9,dot(normalize(d+1e-4),normalize(vec2(.62,-.45))));
 // still water: it leans the light down towards us in long broken strokes
 if(u.y<ground){ float dep=1./(ground-u.y+.012); vec2 w=vec2(u.x*aspect*7.,dep*1.15); float n1=gn(vec3(w.x*.55,w.y*1.0,time*.25)),n2=gn(vec3(w.x*1.7,w.y*2.7+3.,time*.35)); float amp=.010+.115*(ground-u.y);
  vec2 v=vec2(u.x+(n1+.6*n2)*amp*.20,u.y+(n1*.8+n2)*amp*.55); float near=(ground-u.y)/ground; vec3 f=texture(refl,v).rgb,fa=texture(air,vec2(v.x,2.*ground-v.y)).rgb; float gl=smoothstep(-.35,.55,n1+.7*n2);
  float X=u.x*aspect-moon.x,W=.085+.30*near; float st=gn(vec3(u.x*aspect*9.+n1*.8,dep*2.6,time*.3)),st2=gn(vec3(u.x*aspect*23.,dep*6.5+n2,time*.5)); float path=exp(-X*X/(W*W))*(pow(max(st*1.6,0.),1.6)+.55*pow(max(st2*1.7,0.),2.2))*(.35+.65*smoothstep(0.,.10,near));
  c+=mix(vec3(1.,.40,.045),vec3(1.,.72,.30),smoothstep(.3,.9,st))*path*.80;
  c=c*.45+f*(.16+.34*gl)*(1.-.55*near)+fa*.05*(1.-near)+vec3(.010,.013,.022)*smoothstep(.35,.8,n2)*.25; }
 else { c*=1.; }
 c+=vec3(.012,.012,.016)*exp(-pow((u.y-ground)/.0035,2.))*.35; c+=texture(fly,u).rgb; o=vec4(c,1);}"""
AWAY = dict(at=(.66, .700, 0.), size=.30, yaw=.30, pitch=.60, roll=-.42, lift=(.62, .40, .40, .25))


def moon(w, h, time=0., n=60e6, spp=4, tile=0, seed=0., pose=None, disc=(1.16, .60, .345), ground=.150, first=0):
    P = {**AWAY, **(pose or {})}
    prog = post._p.setdefault("moon", None) or Prog(MOONFS, MOON)
    post._p["moon"] = prog
    sc = post.prog("acc", one.ACC)
    ph = one._tex(w, h, "ph")
    pics = []
    for m, tag in ((0., "fly"), (1., "refl")):
        t = one._tex(w, h, tag, True)
        k = int(n if m == 0 else n / 3)
        done = 0
        while done < k:
            c = min(2_000_000, k - done)
            moth.points(prog, ph, c, clear=done == 0, base=first + done, aspect=w / h, time=time, moon=disc, mirror=m, ground=ground, persp=2.6)
            done += c
        draw(sc, t, s=ph, k=.17 * 3.1416 * disc[2] ** 2 * h * h / k)
        moth.photons(ph, k, time=time, bottle=(P["at"][0] + .16, P["at"][1] - .60, -.2), ground=ground, first=first, mirror=m, **P)
        draw(sc, t, add=True, s=ph, k=.024 * w * h / k)
        pics.append(t)
    fly, refl = pics
    air = post.bloom(fly)
    acc, half, sp = one._tex(w, h, "acc"), one._tex(w, h, "one", True), post.prog("sky", SKY)
    rng = np.random.default_rng(5)
    for i in range(spp):
        draw(sp, half, tile=tile, fly=fly, refl=refl, air=air, time=time, aspect=w / h, px=1 / h, ground=ground, moon=disc, haze=.10, jit=tuple(rng.random(2) - .5))
        draw(sc, acc, add=True, clear=i == 0, s=half, k=1 / spp)
    return post.finish(acc, post.bloom(acc), one._tex(w, h, "out", True), expo=1., amount=.055, grain=.016, seed=seed, tint=(1, .93, .85))


if __name__ == "__main__":
    import sys
    glab.start()
    what, w, h, path = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    post.save({"shelf": shelf, "moon": moon, "bottle": one.frame}[what](w, h, **eval("dict(" + (sys.argv[5] if len(sys.argv) > 5 else "") + ")")), path)
