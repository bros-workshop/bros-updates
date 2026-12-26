#!/usr/bin/env python3
"""The hare in Totality's black sun, for the living wallpaper (rain/scenes/totality.hpp).

    totality-hare.py OUT.png

The hare is a small sculpture (capsules melted together) that is never shown. It only tells the pen where each hair lies, which
way it grows and how much light reaches it. The picture is a recipe, not a look: red is when a hair is drawn, tail to nose,
green is how much light it gets. The living wallpaper gives it its colors."""
import os
import sys

import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from glow import *  # noqa: E402,F403

AT, SIZE, ROT = (1.085, .372), .50, float(np.radians(25))
MOON = (.835, .742, .222)
GOLD, HOT, DEEP, INK = np.array([1., .50, .035]), np.array([1., .80, .42]), np.array([.80, .17, .012]), np.array([.020, .11, 1.])
# (x, y, z, radius) to (x, y, z, radius), melt; heading right, y up, listed nose to tail so the coat lies that way
CAPS = [(.548, .120, 0, .024, .435, .172, 0, .066, .05), (.435, .172, 0, .068, .30, .095, 0, .080, .06), (.30, .095, 0, .080, .16, .03, 0, .122, .07),
        (.16, .03, 0, .122, -.10, .072, 0, .112, .09), (-.10, .072, 0, .112, -.32, .035, 0, .158, .10), (-.462, .115, 0, .030, -.525, .165, 0, .040, .02),
        (.18, -.03, .06, .074, .262, -.128, .075, .040, .04), (.262, -.128, .075, .038, .392, -.128, .07, .023, .015), (.392, -.128, .07, .023, .482, -.088, .07, .026, .012),
        (.16, -.04, -.06, .070, .192, -.165, -.07, .038, .04), (.192, -.165, -.07, .036, .318, -.200, -.07, .022, .015), (.318, -.200, -.07, .022, .408, -.182, -.07, .025, .012),
        (-.33, .01, .075, .140, -.435, -.120, .085, .072, .05), (-.435, -.120, .085, .066, -.655, -.140, .08, .028, .025), (-.655, -.140, .08, .028, -.900, -.262, .08, .027, .012),
        (-.32, -.01, -.075, .132, -.37, -.150, -.085, .068, .05), (-.37, -.150, -.085, .062, -.560, -.232, -.08, .027, .025), (-.560, -.232, -.08, .027, -.775, -.392, -.08, .026, .012)]
EARS = [(.400, .222, .032, .30, .385, .055, .120, .468, .045), (.375, .222, -.030, .235, .338, -.05, .045, .372, -.055)]


SCULPT = """in vec2 uv; out vec4 o; uniform vec2 res,AT; uniform int what; uniform float SC,ROT; float D,Ws; vec3 V;
void put(float d,float k,vec3 v){ float w=exp(-max(d,-.03)*70.); V+=v*w; Ws+=w; float h=max(k-abs(D-d),0.)/k; D=min(D,d)-h*h*k*.25; }
void cap(vec3 p,vec4 a,vec4 b,float k){ vec3 pa=p-a.xyz,ba=b.xyz-a.xyz; float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.); put(length(pa-ba*h)-mix(a.w,b.w,h),k,normalize(ba)); }
void ear(vec3 p,vec3 a,vec3 b,vec3 c){ float best=9.; vec3 bv=vec3(0); for(int i=0;i<10;i++){ float t0=float(i)/10.,t1=float(i+1)/10.; vec3 A=mix(mix(a,b,t0),mix(b,c,t0),t0),B=mix(mix(a,b,t1),mix(b,c,t1),t1);
  vec3 pa=p-A,ba=B-A; float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.),t=mix(t0,t1,h),w=.011+.037*pow(sin(3.1416*pow(t,.75)*.985),.9); vec3 q=pa-ba*h; q.z*=1.7; float d=length(q)-w; d+=.012*smoothstep(.020,.0,length(q.xy))*step(0.,q.z)*sin(3.1416*t); if(d<best){best=d;bv=normalize(ba);} } put(best,.016,bv); }
float map(vec3 p){ D=9.; V=vec3(0); Ws=0.; BODY return D; }
void main(){ vec2 q=(vec2(uv.x*res.x/res.y,1.-uv.y)-AT)/SC; q.y=-q.y; float c=cos(ROT),s=sin(ROT); q=vec2(c*q.x+s*q.y,-s*q.x+c*q.y); vec3 p=vec3(q,.6); float d; bool hit=false;
 for(int i=0;i<80;i++){ d=map(p); if(d<.0006){hit=true;break;} p.z-=d*.85; if(p.z<-.4) break; } if(!hit){ o=vec4(0); return; }
 vec3 v=normalize(V/Ws); vec2 e=vec2(.0015,0); vec3 n=normalize(vec3(map(p+e.xyy)-map(p-e.xyy),map(p+e.yxy)-map(p-e.yxy),map(p+e.yyx)-map(p-e.yyx)));
 float ao=1.; for(int i=1;i<5;i++){ float h=.022*float(i); ao-=(h-map(p+n*h))*1.7/float(i); }
 n.xy=vec2(c*n.x-s*n.y,s*n.x+c*n.y); v.xy=vec2(c*v.x-s*v.y,s*v.x+c*v.y); if(what==0) o=vec4(n,1.); else { v=normalize(v-n*dot(v,n)); o=vec4(v.x,-v.y,clamp(ao,0.,1.),p.z+1.); } }"""
BODY = "".join("cap(p,vec4(%s,%s,%s,%s),vec4(%s,%s,%s,%s),%s);" % tuple(map(float, c)) for c in CAPS) + "".join("ear(p,vec3(%s,%s,%s),vec3(%s,%s,%s),vec3(%s,%s,%s));" % tuple(map(float, e)) for e in EARS)


def coat(count=120000, seed=5, H=2160):
    W = H * 16 // 9
    rng = np.random.default_rng(seed)
    p, u = Prog(SCULPT.replace("BODY", BODY)), dict(SC=SIZE, AT=AT, ROT=ROT)
    c = Tex(W, H)
    nrm = p.fill(c, tiles=6, what=0, **u).read().copy()
    flow = p.fill(c, tiles=6, what=1, **u).read().copy()
    c.free()

    def at(a, x, y):
        return a[np.clip(y.astype(int), 0, H - 1), np.clip(x.astype(int), 0, W - 1)]
    ys, xs = np.nonzero(nrm[..., 3] > .5)
    i = rng.integers(0, len(ys), count)
    x, y = xs[i] + rng.random(count), ys[i] + rng.random(count)
    n, f = at(nrm, x, y)[:, :3], at(flow, x, y)
    P = np.stack([x / H, y / H], 1)
    to = np.stack([MOON[0] + .02 - P[:, 0], P[:, 1] - MOON[1] - .10, np.full(count, .13)], 1)
    dist = np.linalg.norm(to, axis=1)
    to /= dist[:, None]
    key = np.clip((n * to).sum(1), 0, 1) ** 1.6 * np.clip(.42 / dist, .3, 1.25)
    edge = 1 - np.clip(n[:, 2], 0, 1)
    rim = edge ** 2.4 * np.clip(n @ np.array([-.10, .97, .05]), 0, 1) ** .8
    fill = edge ** 1.6 * .10 + .02
    ear = np.clip((n[:, 0] * 0 + (.30 - P[:, 1])) / .06, 0, 1) * np.clip((1.27 - P[:, 0]) / .05, 0, 1)
    lum = (key * .50 * (1 - .35 * ear) + rim * 1.15 * (1 - .62 * ear) + fill) * (.12 + .88 * f[:, 2] ** 1.4) * np.exp(rng.normal(0, .72, count))
    # the coat is drawn as it leaves the hat: hind feet are still only dots
    cs, sn = np.cos(ROT), np.sin(ROT)
    bx = (cs * (P[:, 0] - AT[0]) - sn * (P[:, 1] - AT[1])) / SIZE
    born = np.clip((bx + .80) / .46, 0, 1)
    keep = rng.random(count) < np.maximum(born ** 2.2, .012) * np.clip(lum * 9, .12, 1)
    x, y, lum, born = x[keep], y[keep], lum[keep], born[keep]
    m, steps = len(x), 9
    d = at(flow, x, y)[:, :2]
    curl, ln = rng.normal(0, .20, m), (.0019 + .0021 * rng.random(m)) * H * (.45 + .55 * born)
    A0, A1, A2 = [], [], []
    q = np.clip(lum, 0, 1.6)
    k = np.clip(q * 1.15 - .35, 0, 1)[:, None]
    cold = np.clip((.075 - lum) / .06, 0, 1)[:, None]
    col = (HOT * k + GOLD * (1 - k)) * (1 - cold) + INK * cold * 1.6
    tag = bx[keep]
    for i in range(steps):
        g = at(flow, x, y)
        dn = np.where((g[:, 3] > 0)[:, None], g[:, :2], d)
        d = dn
        a = np.arctan2(dn[:, 1], dn[:, 0]) + curl * (.2 + 1.2 * i / steps)
        s = np.maximum(np.hypot(dn[:, 0], dn[:, 1]), .28) * ln
        x2, y2 = x + np.cos(a) * s, y + np.sin(a) * s
        e0, e1 = np.sin(np.pi * ((i + .1) / (steps + .1)) ** .8), np.sin(np.pi * (min(i + 1.1, steps + .1) / (steps + .1)) ** .8)
        w = .60 + 1.75 * np.clip(q, 0, 1)
        A0.append(np.stack([x / H, y / H, x2 / H, y2 / H], 1))
        A1.append(np.stack([w * e0, w * e1, (q * .62 + .015) * e0, (q * .62 + .015) * e1], 1))
        A2.append(np.hstack([col, tag[:, None]]))
        x, y = x2, y2
    return (np.vstack(A0), np.vstack(A1), np.vstack(A2)), nrm[..., 3]


def main():
    from PIL import Image
    start()
    H = 2160
    (a0, a1, a2), _ = coat(count=52000, H=1080)
    middle, k, lean = np.array([1.075, .385]), .285, -.10
    rot = np.array([[np.cos(lean), -np.sin(lean)], [np.sin(lean), np.cos(lean)]])
    w, h = 600, 420
    at = ((a0.reshape(-1, 2) - middle) @ rot.T * k + [w / 2 / H, h / 2 / H]).reshape(-1, 4) * (H / h)
    when = np.clip((a2[:, 3] + .95) / 1.55, 0, 1)
    ink = np.stack([when, np.ones(len(when)), np.zeros(len(when)), np.zeros(len(when))], 1)
    canvas = Tex(w * 2, h * 2)
    wide = a1 * [2.9, 2.9, 1.15, 1.15]
    Mesh(at.astype(np.float32), wide.astype(np.float32), ink.astype(np.float32)).draw(segments(), canvas.clear())
    px = canvas.read()
    light = px[..., 1]
    first = np.where(light > 1e-4, px[..., 0] / np.maximum(light, 1e-4), 0)
    near = np.arange(w * 2) / (w * 2)  # empty spots carry their neighborhood's turn, so scaling does not smear the front
    fill = np.array([np.average(first[:, i], weights=light[:, i]) if light[:, i].sum() > 1e-3 else np.nan for i in range(w * 2)])
    fill = np.interp(near, near[~np.isnan(fill)], fill[~np.isnan(fill)])
    first = np.where(light > .004, first, fill[None, :])
    out = np.dstack([first, np.clip(1 - np.exp(-light * .62), 0, 1), np.zeros_like(light)])
    im = Image.fromarray((np.clip(out, 0, 1) * 255 + .5).astype(np.uint8)).resize((w, h), Image.BOX)
    im.save(sys.argv[1], optimize=True)


if __name__ == "__main__":
    main()
