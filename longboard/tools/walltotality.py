#!/usr/bin/env python3
"""Totality's three pictures: one sky around a loop, three acts of one eclipse.

    walltotality.py OUT_DIR [--size 3840x2160] [--only 1|2|3]

Panel 1 is the black sun. Panel 2 (to its right) is the sun coming back over a sea. Panel 3 (to its left) is the light
under a tree while the moon takes its first bite: every gap between the leaves throws a small picture of the sun.
All three are cut from the same plate. The crown's lines run on past the edge of panel 1 into both neighbors, so the
pictures meet at the corners of the cube, and 2 and 3 meet in plain night.

The crown is a real two-dimensional field: a few multipoles plus an outflow that opens the lines, traced from the limb.
Each line is a burin stroke. It swells with the light, and where the light runs out it breaks into dashes and then dots."""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from glow import *  # noqa: E402,F403

A = 16 / 9
CX, CY, R, TILT = 1.13, .485, .172, np.radians(-15)
GOLD, HOT, DEEP = np.array([1., .50, .035]), np.array([1., .80, .40]), np.array([.88, .24, .012])  # linear light
OUT = .92  # how hard the outflow pulls the lines open
MODES = [(1, 1.0, 0.0), (2, .10, .8), (3, .34, .25), (5, .13, 1.3), (8, .05, 2.2)]


def field(r, th):
    br, bt = np.zeros_like(r), np.zeros_like(r)
    for m, a, p in MODES:
        k = a * r ** (-m - 1.)
        br += m * k * np.cos(m * th + p)
        bt += m * k * np.sin(m * th + p)
    far = np.zeros_like(r)
    for m, a, p in MODES:
        far += m * a * 2.4 ** (-m - 1.) * np.cos(m * th + p)
    return br + np.tanh(far * 34) * OUT / r, bt


def corona(steps=640, seed=11, pitch=8.6):
    """Even hatching, the way an engraver keeps it: `pitch` (in 1/2160 of the height) apart everywhere. Lines start on the
    limb, and wherever they spread too far a new one begins between them with a tapered point. Tone is line width."""
    rng = np.random.default_rng(seed)
    LV, FINE = 9, 32  # sixteen pitches apart at first, then halved nine times; FINE lines per pitch on the limb
    lines = round(2 * np.pi * R * 2160 / pitch / 16) * 16 * FINE
    th = np.linspace(0, 2 * np.pi, lines, endpoint=False)
    r = np.full(lines, 1.001)
    way = np.sign(field(r, th)[0])
    a = np.arange(lines) / lines
    plume = sum(np.cos(2 * np.pi * (f * a + p)) * w for f, p, w in zip(rng.integers(7, 70, 24), rng.random(24), rng.random(24)))
    lum = np.exp(plume * .34 + rng.normal(0, .16, lines))
    R_, T_, live = [r.copy()], [th.copy()], []
    alive = np.ones(lines, bool)
    for _ in range(steps):
        ds = .010 * np.maximum(1, r * .6)

        def v(r, th):
            br, bt = field(r, th)
            n = np.hypot(br, bt) + 1e-7
            return way * br / n, way * bt / n
        a1, b1 = v(r, th)
        a2, b2 = v(r + a1 * ds / 2, th + b1 / r * ds / 2)
        live.append(alive.copy())
        r = np.where(alive, r + a2 * ds, r)
        th = np.where(alive, th + b2 / r * ds, th)
        alive &= (r > 1.) & (r < 18)
        R_.append(r.copy())
        T_.append(th.copy())
    R_, T_, live = np.array(R_, np.float32), np.array(T_, np.float32), np.array(live)
    x, y = CX + R * R_ * np.sin(T_ + TILT), CY - R * R_ * np.cos(T_ + TILT)
    dx, dy = np.gradient(x, axis=0), np.gradient(y, axis=0)
    n = np.hypot(dx, dy) + 1e-9
    nx, ny = -dy / n, dx / n

    def gap(j):  # how far the lines j places away have drifted, across the stroke
        lo = np.minimum(*(np.abs((np.roll(x, k, 1) - x) * nx + (np.roll(y, k, 1) - y) * ny) for k in (j, -j)))
        return lo * 2160
    idx, show = np.arange(lines), np.zeros_like(x)
    for lv in range(LV + 1):
        step = 1 << (LV - lv)
        mine = idx % (step * 2) == step if lv else idx % step == 0
        g = gap(step)[:, mine] if lv else np.full((len(x), mine.sum()), 99.)
        on = np.clip((g - pitch * .74) / (pitch * .5), 0, 1)
        show[:, mine] = on
    soft = np.cumsum(np.vstack([np.repeat(show[:1], 13, 0), show, np.repeat(show[-1:], 12, 0)]), 0)
    show = np.minimum((soft[25:] - soft[:-25]) / 25, np.clip(show * 2.5, 0, 1))  # a stroke starts and ends in a point
    s = np.vstack([np.zeros((1, lines)), np.cumsum(np.hypot(np.diff(x, axis=0), np.diff(y, axis=0)), 0)])
    side = np.abs(np.sin(T_))  # 1 along the wings, 0 over the poles
    b = R_ ** -(3.0 - 1.15 * side) * lum * 1.0
    b = b * show
    q = np.clip((R_ - 1) / 5., 0, 1)[..., None]
    k = np.clip(b * .95 - .5, 0, 1)[..., None] ** 1.3
    tint = np.where((rng.random(lines) < .3)[None, :, None], DEEP, GOLD)
    col = (HOT * k + GOLD * (1 - k)) * (1 - q) + tint * q
    ph = rng.random(lines) * 40
    w = np.clip(.62 + 2.1 * b, .62, pitch * .34) * np.clip(show * 1.25, 0, 1) ** .8
    light = np.clip(b, 0, 1.6) ** 1.25 * .50 + .004 * (b > 0)
    n = live & ((show[:-1] > .02) | (show[1:] > .02))
    A0 = np.stack([x[:-1][n], y[:-1][n], x[1:][n], y[1:][n]], 1)
    A1 = np.stack([w[:-1][n], w[1:][n], light[:-1][n], light[1:][n]], 1)
    A2 = np.concatenate([col[:-1][n], (s[:-1] + ph)[n][:, None]], 1)
    return A0, A1, A2


# strokes with a burin's dashes; the dots drift outward, and the whole crown breathes a little
VS = SEG_VS.replace("#ifndef JOIN", "#define JOIN .5\n#ifndef JOIN").replace("//HOOK", """uniform vec4 C; uniform float sway; uniform vec4 pulse; out float along;
vec2 breathe(vec2 p){ vec2 d=p-C.xy; float r=length(d)/C.z, a=atan(d.x,-d.y); float g=max(r-1.,0.); float k=sway*g*(sin(a*3.+t*.21)*.5+sin(a*7.-t*.13+r*.6)*.3+sin(a*2.-t*.09)*.4)*.012; float c=cos(k),s=sin(k); return C.xy+vec2(c*d.x-s*d.y,s*d.x+c*d.y); }
void bend(inout vec2 a, inout vec2 b, inout vec3 c, inout float k, float e){ float l=length(b-a); along=a2.w+l*e; a=breathe(a); b=breathe(b);
 float r=length(mix(a,b,e)-C.xy)/C.z; float hp=(r-pulse.x)/pulse.y; k*=1.+pulse.z*exp(-hp*hp)*(.7+.6*sin(a2.w*9.)); k*=1.+sway*.55*pow(max(0.,sin(along*2.2-t*.55+floor(a2.w)*2.4)),6.); }""")
FS = HEAD + """in vec2 q; in float len,w,L,along; in vec3 c; flat in float tag; uniform float t,sway; uniform vec2 res; out vec4 o;
void main(){ float g=exp(-q.y*q.y/(w*w)*1.4); float duty=clamp((L-.006)*30.,.0,1.25); const float P=.0088; float f=abs(fract((along-sway*t*.0016)/P)-.5)*2.; float aa=2.2/(P*res.y);
 float dash=duty>=1.?1.:smoothstep(duty+aa,duty-aa,f)*smoothstep(0.,.12,duty); float v=(L+.012)*dash*1.5; o=vec4(c*v*g,v*g); }"""

SKY = """in vec2 uv; out vec4 o; uniform vec2 res; uniform vec4 C; uniform float t,off;
float h(vec2 p){ vec3 q=fract(vec3(p.xyx)*.1031); q+=dot(q,q.yzx+33.33); return fract((q.x+q.y)*q.z);}
void main(){ vec2 p=vec2(uv.x*res.x/res.y,1.-uv.y), d=p-C.xy; float r=length(d*vec2(.8,1.15));
 if(length(d)<C.z){ o=vec4(0,0,0,1); return; }
 vec3 c=vec3(.0006,.0010,.0042)+vec3(.0001,.0020,.0200)*exp(-r*r*2.0)+vec3(.0001,.0017,.021)*exp(-r*r*7.); c*=1.-.86*exp(-(length(d)/C.z-1.)*1.5);  // no blue behind the hottest gold, or it turns gray

 for(int L=0;L<2;L++){ float n=L==0?64.:170.; vec2 g=(p+vec2(off,0.))*n+float(L)*31.; vec2 id=floor(g); float q=h(id); if(q>(L==0?.989:.993)){ vec2 f=(fract(g)-.5-(vec2(h(id+3.),h(id+7.))-.5)*.7)/n*2160.; float m=pow(h(id+11.),5.);
   float tw=1.+.35*sin(t*(.4+h(id+5.)*.9)+h(id)*40.); float s=length(f); vec3 tint=mix(vec3(1.,.70,.34),vec3(.55,.70,1.),step(.72,h(id+17.)));
   c+=tint*tw*((.10+m*2.4)*exp(-s*s/(L==0?5.5:2.6))); } }
 o=vec4(c,1); }"""

# the moon, the bright thread around it, beads along its valleys, and the last point of sun
MOON = """in vec2 uv; out vec4 o; uniform vec2 res; uniform vec4 C; uniform float t,sun; uniform float at; uniform int what;
float h1(float x){ return fract(sin(x*127.1)*43758.5453); }
float n1(float x){ float i=floor(x),f=fract(x); f=f*f*(3.-2.*f); return mix(h1(i),h1(i+1.),f); }
void main(){ vec2 p=vec2(uv.x*res.x/res.y,1.-uv.y), d=p-C.xy; float r=length(d), px=.75/res.y, R=C.z, a=atan(d.x,-d.y); float in_=smoothstep(R+px,R-px,r);
 if(what==0){ o=vec4(0,0,0,in_); return; }
 float e=(r-R)/R; float near=.5+.5*cos(a-at); float valley=n1(a*19.+3.)*n1(a*47.)*1.6;
 float thread=exp(-abs(e)*190.)*(.5+1.3*pow(near,5.))+step(0.,e)*(exp(-e*26.)*.26+exp(-e*6.)*.085+exp(-e*2.2)*.016)*(.7+.6*near);
 vec3 c=mix(vec3(1.,.50,.07),vec3(1.,.82,.50),pow(near,4.))*thread;
 c+=vec3(1.,.02,.05)*exp(-abs(e-.004)*150.)*pow(n1(a*11.+8.),5.)*(1.-pow(near,8.))*1.2;
 vec3 dia=vec3(0); for(int i=0;i<7;i++){ float fi=float(i); float off=i==0?0.:(h1(fi*3.7)-.5)*.62; float s0=i==0?1.:.05+.16*h1(fi*9.1); s0*=i==0?1.:exp(-abs(off)*2.); s0*=1.+.12*sin(t*(.7+fi*.23)+fi*2.); vec2 q=d-vec2(sin(at+off),-cos(at+off))*R; float s=length(q)*2160.;
   dia+=vec3(1.,.86,.60)*s0*(exp(-s*s/(i==0?260.:26.))*22.+(i==0?exp(-s/46.)*.55:0.)); }
 o=vec4(c*(1.-in_)+dia*sun*mix(1.,.55,in_),in_); }"""


def rays(at, seed=4):
    """The diamond's sparkle, engraved: hairlines of uneven length instead of a soft star."""
    rng = np.random.default_rng(seed)
    x, y = CX + R * np.sin(at), CY - R * np.cos(at)
    n = 96
    th = np.arange(n) * 2 * np.pi / n + rng.normal(0, .012, n) + .13
    main = np.where(np.arange(n) % 24 == 0, 1., 0)
    ln = .020 + .030 * rng.random(n) ** 2 + np.where(np.arange(n) % 12 == 0, .040, 0) + main * .075
    out = []
    m = 14
    for i in range(m):
        f0, f1 = i / m, (i + 1) / m
        c, s = np.cos(th), np.sin(th)
        l0, l1 = (1 - f0) ** 2, (1 - f1) ** 2
        out.append(np.stack([x + c * (ln * f0 + .006), y + s * (ln * f0 + .006), x + c * (ln * f1 + .006), y + s * (ln * f1 + .006),
                             1.2 + main * 1.6 * l0, 1.2 + main * 1.6 * l1, (.30 + main * 1.2) * l0, (.30 + main * 1.2) * l1,
                             np.ones(n), np.full(n, .66), np.full(n, .22), np.zeros(n)], 1))
    a = np.vstack(out)
    return a[:, :4], a[:, 4:8], a[:, 8:]


def flames(seed=9):
    """Prominences: small crimson arches standing on the limb, a few strokes each."""
    rng, out = np.random.default_rng(seed), []
    for at, wide, tall, n in ((.35, .10, .16, 15), (1.52, .07, .20, 13), (2.62, .12, .11, 16), (4.45, .05, .12, 9), (5.95, .04, .08, 8)):
        for i in range(n):
            f = (i + 1) / n
            m, u = 26, np.linspace(0, np.pi, 27)
            lean = .5 * np.sin(at * 5)
            a = at + wide * f * -np.cos(u) * (1 - .25 * np.sin(u)) + lean * wide * np.sin(u) ** 2 + rng.normal(0, .002)
            r = 1 + tall * f ** 1.3 * np.sin(u) ** .8 * (1 + rng.normal(0, .05))
            x, y = CX + R * r * np.sin(a), CY - R * r * np.cos(a)
            l = (.10 + .5 * rng.random() ** 2) * (.5 + .5 * np.sin(u))
            w = .7 + 1.5 * l
            c = np.tile([1., .035, .06, 0], (m, 1)) + np.outer(np.clip(l[:-1] - .35, 0, 1), [0, .5, .3, 0])
            out.append(np.concatenate([np.stack([x[:-1], y[:-1], x[1:], y[1:], w[:-1], w[1:], l[:-1], l[1:]], 1), c], 1))
    a = np.vstack(out)
    return a[:, :4], a[:, 4:8], a[:, 8:]


JOIN = """in vec2 uv; out vec4 o; uniform sampler2D sky,foil; void main(){ vec4 f=texture(foil,uv); o=vec4(texture(sky,uv).rgb*exp(-f.a*2.4)+f.rgb,1); }"""


class Scene:
    """The sky and the crown, looked at from world x = `off` on. off = 0 is panel 1."""

    def __init__(self, w, h, seed=11, at=np.radians(-47), off=0.):
        self.w, self.h, self.at, self.off = w, h, float(at), float(off)
        self.sky, self.foil, self.out = Tex(w, h), Tex(w, h), Tex(w, h)
        shift = np.array([off, 0, off, 0], np.float32)
        self.crown, self.rays, self.red = (Mesh(m[0] - shift, *m[1:]) for m in (corona(seed=seed), rays(at), flames()))
        self.pen, self.ray, self.psky, self.pmoon, self.join, self.lens = Prog(FS, VS), segments(), Prog(SKY), Prog(MOON), Prog(JOIN), Lens(w, h)

    def __call__(self, t=0., sway=0., sun=1., pulse=(0., 1., 0.), extra=None, **finish):
        C = (CX - self.off, CY, R, 0)
        self.psky.fill(self.sky, C=C, t=float(t), off=self.off)
        self.crown.draw(self.pen, self.foil.clear(), most=True, t=float(t), sway=float(sway), pulse=(*pulse, 0.), C=C)
        if not self.off:
            self.red.draw(self.ray, self.foil, t=float(t))
            self.foil.bind()
            self.pmoon.use(res=(self.w, self.h), C=C, t=float(t), sun=float(sun), at=self.at, what=0)
            gl.glEnable(0x0BE2)
            gl.glBlendFunc(0, 0x0303)
            gl.glDrawArrays(4, 0, 3)  # the moon takes the light behind it, not the sky's alpha
            gl.glBlendFunc(1, 1)
            self.pmoon.fill(self.foil, add=True, C=C, t=float(t), sun=float(sun), at=self.at, what=1)
            if sun > 0:
                self.rays.draw(self.ray, self.foil, t=float(t))
        if extra:
            extra(self)
        self.join.fill(self.out, sky=self.sky, foil=self.foil)
        return self.lens(self.out, **{**dict(hide=(C[0], CY, R, .93), bloom=.050, exposure=1.55, grain=.010, vig=.35, spread=1.05), **finish})


# ---------------------------------------------------------------------------------------------- the light under a tree
SPOT_VS = HEAD + """layout(location=0) in vec4 a0; layout(location=1) in vec4 a1; uniform vec2 res; out vec2 q; flat out vec4 s, k;
void main(){ vec2 e=vec2(float(gl_VertexID&1),float(gl_VertexID>>1))*2.-1.; q=e*1.6; s=a0; k=a1; vec2 p=(a0.xy+e*a0.z*1.6)*res.y; gl_Position=vec4(p.x/res.x*2.-1.,1.-p.y/res.y*2.,0,1); }"""
# s = place, radius, softness; k = light, how much of the sun is left, color, seed. The moon is cut away and the rest is
# hatched along the crescent, the strokes swelling with the light.
SPOT_FS = HEAD + """in vec2 q; flat in vec4 s,k; uniform vec2 res; uniform float turn; out vec4 o;
void main(){ float c=cos(turn),n=sin(turn); vec2 p=vec2(c*q.x-n*q.y,n*q.x+c*q.y); float r=length(p), m=length(p-vec2(k.y,0.)); float soft=s.w+.8/(s.z*res.y);
 float a=smoothstep(1.+soft,1.-soft,r)*smoothstep(.98-soft,.98+soft,m); if(a<.002) discard;
 float pitch=8.6/2160./s.z, f=abs(fract((m-.98)/pitch+k.w)-.5)*2.; float deep=clamp((m-.98)/max(k.y,.05),0.,1.); float fine=1.6/(pitch*s.z*res.y); float duty=.30+.62*sqrt(deep);
 float cut=mix(smoothstep(duty+fine,duty-fine,f),1.,smoothstep(.05,.26,s.w)*.85); float edge=smoothstep(3.2/(s.z*res.y),0.,abs(r-1.))*(1.-smoothstep(.02,.10,s.w));
 float l=k.x*a*(cut*(.45+.75*deep)+edge*.9); vec3 g=mix(vec3(.88,.24,.012),vec3(1.,.50,.035),smoothstep(0.,.55,k.z)); g=mix(g,vec3(1.,.80,.40),smoothstep(.6,1.,k.z)*(.35+.65*deep)); o=vec4(g*l,l); }"""
LEAF_VS = HEAD + """layout(location=0) in vec4 a0; layout(location=1) in vec4 a1; uniform vec2 res; out vec2 q; flat out vec4 k; flat out vec2 ax;
void main(){ vec2 e=vec2(float(gl_VertexID&1),float(gl_VertexID>>1)*2.-1.); float L=a0.w; ax=vec2(cos(a0.z),sin(a0.z)); q=vec2(mix(-.06,1.06,e.x),e.y*.42)*L; k=vec4(L,a1.xyz); vec2 p=(a0.xy+ax*q.x+vec2(-ax.y,ax.x)*q.y)*res.y; gl_Position=vec4(p.x/res.x*2.-1.,1.-p.y/res.y*2.,0,1); }"""
# A leaf in ink: its spine, its veins and the edge the light catches are hairlines of gold.
LEAF_FS = HEAD + """in vec2 q; flat in vec4 k; flat in vec2 ax; uniform vec2 res; out vec4 o;
void main(){ float L=k.x, u=q.x/L, H=res.y; float bow=.05*k.y*sin(u*3.1416), v=q.y/L-bow; float half_=k.z*pow(max(sin(3.1416*pow(clamp(u,0.,1.),.78)),0.),.85)*(1.-.35*u); float d=(abs(v)-half_)*L*H; float in_=smoothstep(.7,-.7,d)*step(0.,u)*step(u,1.);
 float px=H/2160.; float light=.5+.5*dot(normalize(vec2(-ax.y,ax.x)*sign(v)+1e-5),vec2(.86,-.5));
 float rim=exp(-pow(abs(d+.6*px)/(1.25*px),2.))*mix(.10,1.,light*light); float spine=exp(-pow(v*L*H/(mix(1.7,.6,u)*px),2.));
 float vn=abs(fract(u*9.+abs(v)*-5.5+k.w)-.5)*2.; float vein=smoothstep(1.-.05,1.,vn)*smoothstep(half_,half_*.55,abs(v))*.5;
 float hatch=smoothstep(.45,.0,abs(fract((q.x*.5+q.y)*2160./8.6)-.5)*2.)*smoothstep(half_*.15,half_,abs(v))*light*.30;
 float l=(rim*.85+spine*.55*(1.-u*.5)+vein*.30+hatch*.35)*k.w*step(0.,u)*step(u,1.); o=vec4(vec3(1.,.50,.05)*l*in_, in_); }"""


def tree(scene):
    """Panel 3: a bough across the top corner, and on the ground below it a hundred suns with a bite taken out."""
    rng = np.random.default_rng(29)
    spots = []
    clumps = [(.42, .62, .22, .75), (.86, .74, .24, .75), (.26, .89, .20, .5), (1.16, .55, .17, .42), (.62, .93, .22, .45), (1.24, .87, .20, .42), (.16, .50, .12, .25), (.80, .52, .5, .55)]
    for x, y, wide, much in clumps:
        for _ in range(int(40 * much)):
            px, py = x + rng.normal(0, wide * .62), y + rng.normal(0, wide * .46)
            near = np.exp(-(((px - x) / wide) ** 2 + ((py - y) / wide) ** 2) * .8)
            size = (.009 + .040 * rng.random() ** 2.4 + .010 * near) * (.75 + .55 * np.clip(py, 0, 1))
            keep = np.clip(px / .16, 0, 1) * np.clip((A - .14 - px) / .32, 0, 1)
            if py < .36 or py > 1.03 or rng.random() > keep * 1.1:
                continue
            soft = .012 + .34 * rng.random() ** 2.2
            spots.append((px, py, size, soft, (.07 + .85 * near * rng.random() ** 1.7) * keep * (1 - 1.5 * soft), .52, rng.random() * .75 + .25 * near, rng.random()))
    spots.sort(key=lambda s: s[4])
    s = np.array(spots, np.float32)
    lens = Prog(SPOT_FS, SPOT_VS)
    Mesh(s[:, :4], s[:, 4:8]).draw(lens, scene.foil, most=True, turn=float(np.radians(38)))
    # the bough
    leaves, twig = [], []

    def grow(p, a, n, step, level):
        for i in range(n):
            f = i / n
            q = p + np.array([np.cos(a), np.sin(a)]) * step
            w = (2.8 - 1.9 * f) * (1.6 if level == 0 else .8)
            twig.append((*p, *q, w * 1.4, w * 1.25, .30, .26, 1., .42, .04, 0))
            p, a = q, a + rng.normal(0, .07) + (.030 if level == 0 else .05 * np.sin(i))
            fade = float(np.clip((A - .30 - p[0]) / .35, 0, 1))
            for side in (-1, 1):
                if rng.random() < (.60 if level else .42) and fade > .05:
                    leaves.append((*p, a + side * rng.uniform(.45, 1.15), rng.uniform(.060, .112) * (1 - .25 * f), side * rng.uniform(.3, 1.4), rng.uniform(.15, .21), .35 + .65 * rng.random(), 0))
            if level == 0 and i > 1 and i % 3 == 0:
                grow(p.copy(), a + (1 if i % 2 else -1) * rng.uniform(.5, .95), int(rng.integers(5, 9)), step * .72, 1)
        leaves.append((*p, a, .085, .4, .18, .9, 0))
    grow(np.array([-.03, .060]), .16, 24, .050, 0)
    grow(np.array([-.03, .235]), -.03, 12, .042, 1)
    grow(np.array([.30, -.03]), .55, 9, .042, 1)
    t = np.array(twig, np.float32)
    k = np.clip((A - .30 - t[:, 0]) / .35, 0, 1)
    k *= np.clip((t[:, 0] + .02) / .10, .25, 1)
    t[:, 6] *= k
    t[:, 7] *= k
    Mesh(t[:, :4], t[:, 4:8], t[:, 8:]).draw(scene.ray, scene.foil, most=True, t=0.)
    lf = np.array(leaves, np.float32)
    Mesh(lf[:, :4], lf[:, 4:8]).draw(Prog(LEAF_FS, LEAF_VS), scene.foil, add=False)


# ---------------------------------------------------------------------------------------------- the sun comes back
SUN = """in vec2 uv; out vec4 o; uniform vec2 res; uniform vec4 S; uniform vec2 bite; uniform int what; uniform float sea;
void main(){ vec2 p=vec2(uv.x*res.x/res.y,1.-uv.y), d=p-S.xy; float r=length(d)/S.z, m=length(d-bite*S.z)/S.z, px=.75/(S.z*res.y);
 float in_=smoothstep(1.+px,1.-px,r); if(what==0){ o=vec4(0,0,0,in_); return; }
 float lit=in_*smoothstep(1.02-px,1.02+px,m); float deep=clamp((m-1.02)/length(bite),0.,1.);
 float pitch=8.6/2160./S.z, f=abs(fract((m-1.02)/pitch)-.5)*2., duty=.40+.62*sqrt(deep), fine=1.6/(pitch*S.z*res.y);
 float cut=smoothstep(duty+fine,duty-fine,f);
 vec3 c=mix(vec3(1.,.50,.06),vec3(1.,.84,.52),deep)*lit*(cut*(1.1+3.2*deep)+.35);
 float e=max(r-1.,0.), way=max(.5+.5*dot(normalize(d+1e-5),normalize(-bite)),0.); // the light spills from the side that is back
 c+=(1.-in_)*mix(vec3(1.,.42,.03),vec3(1.,.70,.28),exp(-e*5.))*(exp(-e*7.)*.55+exp(-e*2.0)*.085)*pow(way,2.2);
 c+=vec3(1.,.55,.10)*exp(-abs(r-1.)*170.)*(.25+.9*way);
 o=vec4(c,in_); }"""
DAWN = """in vec2 uv; out vec4 o; uniform vec2 res; uniform vec4 S; uniform float sea;
void main(){ vec2 p=vec2(uv.x*res.x/res.y,1.-uv.y); float W=res.x/res.y; float side=smoothstep(.02,.62,p.x)*smoothstep(W-.02,W-.62,p.x); float up=sea-p.y; float x=(p.x-S.x);
 float glow=exp(-max(up,0.)*mix(17.,9.,exp(-x*x*5.)))*exp(-x*x*1.7); vec3 c=mix(vec3(.62,.10,.012),vec3(1.,.42,.05),glow*glow)*glow*.30; c+=vec3(.10,.012,.030)*exp(-max(up,0.)*4.2)*exp(-x*x*.9)*.55;
 float below=step(up,0.); c*=mix(1.,.10*exp(up*9.),below); o=vec4(c*side,0.); }"""


def sea(scene):
    """Panel 2: a thick crescent of sun low over a sea cut in the same strokes."""
    rng = np.random.default_rng(5)
    S, level = np.array([1.02, .405, .098]), .655
    bite = np.array([-.42, -.36])
    sun = Prog(SUN)
    scene.foil.bind()
    sun.use(res=(scene.w, scene.h), S=(*S, 0), bite=bite, what=0, sea=level)
    gl.glEnable(0x0BE2)
    gl.glBlendFunc(0, 0x0303)
    gl.glDrawArrays(4, 0, 3)
    sun.fill(scene.foil, add=True, S=(*S, 0), bite=bite, what=1, sea=level)
    # the crown's last lines stop at the horizon; the swell is drawn nearest last
    dark = Prog("in vec2 uv; out vec4 o; uniform float sea; uniform vec2 res; void main(){ float y=1.-uv.y; float W=res.x/res.y,x=uv.x*W; o=vec4(0,0,0,smoothstep(sea-.0004,sea+.0004,y)*smoothstep(.0,.55,x)*smoothstep(W,W-.55,x)); }")
    gl.glBlendFunc(0, 0x0303)
    for layer in (scene.foil, scene.sky):
        layer.bind()
        dark.use(res=(scene.w, scene.h), sea=level)
        gl.glDrawArrays(4, 0, 3)
    gl.glBlendFunc(1, 1)
    Prog(DAWN).fill(scene.sky, add=True, S=(*S, 0), sea=level)
    rows, m = 74, 1100
    x = np.linspace(-.02, A + .02, m)
    waves = [(rng.uniform(5, 38), rng.uniform(0, 6.3), rng.uniform(3, 11), rng.uniform(.4, 1.)) for _ in range(9)]
    out = []
    for j in range(rows):
        d = (j + .35) / rows
        y0 = level + (1.02 - level) * d ** 1.45
        big = .0010 + .0165 * d ** 1.2
        lean = np.zeros(m)
        y = np.zeros(m)
        for f, p, across, a in waves:
            k = f / (.35 + .9 * d)
            ph = k * (x - A / 2) + p + across * 6. * d ** .6
            y += a * np.sin(ph) * (9. / (f + 6))
            lean += a * np.cos(ph) * (9. / (f + 6))
        y = y0 + big * y * .42
        wide = .030 + .30 * d
        path = np.exp(-((x - S[0] - .02 * np.sin(j * 1.7)) / wide) ** 2)
        chop = np.clip(np.interp(x, np.linspace(-.02, A + .02, int(26 + 150 * (1 - d))), rng.random(int(26 + 150 * (1 - d)))) * 1.9 - .62, 0, 1)
        side = np.clip(x / .75, 0, 1) ** 1.5 * np.clip((A - x) / .70, 0, 1) ** 1.5
        slope = np.clip(.5 + .42 * lean, 0, 1)
        tone = (.055 + .20 * slope ** 2 * np.exp(-((x - S[0]) / .75) ** 2) + 1.30 * path * chop * (.45 + .75 * slope)) * side
        tone *= 1 - .45 * d * (1 - path)
        w = np.clip(.65 + 5.2 * tone * (.45 + .85 * d), .6, 7.5) * np.clip(side * 3, 0, 1)
        light = np.clip(tone, 0, 1.5)
        hot = np.clip(light - .55, 0, 1)[:, None]
        col = GOLD * (1 - hot) + HOT * hot if j % 3 else DEEP * (1 - hot) + HOT * hot
        out.append(np.concatenate([np.stack([x[:-1], y[:-1], x[1:], y[1:], w[:-1], w[1:], light[:-1], light[1:]], 1), col[:-1], (rng.random() * 40 + x[:-1])[:, None]], 1))
    a = np.vstack(out).astype(np.float32)
    a = a[(a[:, 6] > .004) | (a[:, 7] > .004)]
    Mesh(a[:, :4], a[:, 4:8], a[:, 8:]).draw(scene.pen, scene.foil, most=True, t=0., sway=0., pulse=(0., 1., 0., 0.), C=(-9., 0., 1., 0.))


ACTS = {1: (0., None), 2: (A, sea), 3: (-A, tree)}


def paint(which, w, h):
    off, extra = ACTS[which]
    scene = Scene(w, h, off=off)
    return picture(scene(extra=extra))


def main():
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--size", default="3840x2160")
    ap.add_argument("--only", type=int, choices=(1, 2, 3))
    ap.add_argument("--quality", type=int, default=92)
    a = ap.parse_args()
    w, h = map(int, a.size.split("x"))
    start()
    for k in [a.only] if a.only else (1, 2, 3):
        name = os.path.join(a.out, "wallpaper.jpg" if k == 1 else f"wallpaper-{k}.jpg")
        Image.fromarray(paint(k, w, h)).save(name, quality=a.quality, subsampling=0, optimize=True, progressive=True)
        print(name)


if __name__ == "__main__":
    main()
