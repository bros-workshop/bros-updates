"""Bloom, filmic tone, grain: the finish every BrOS wallpaper gets."""
import io

import numpy as np
from PIL import Image

import glab
from glab import Prog, Tex, draw

DOWN = "uniform sampler2D s;uniform vec2 px;void main(){vec4 c=vec4(0);for(int i=-1;i<=2;i++)for(int j=-1;j<=2;j++){vec2 w=vec2(i==0||i==1?3.:1.,j==0||j==1?3.:1.);c+=texture(s,uv+(vec2(i,j)-.5)*px)*w.x*w.y;}o=c/64.;}"
UP = "uniform sampler2D s,b;uniform vec2 px;uniform float k;void main(){vec4 c=vec4(0);for(int i=-1;i<=1;i++)for(int j=-1;j<=1;j++)c+=texture(s,uv+vec2(i,j)*px)*float((2-abs(i))*(2-abs(j)));o=texture(b,uv)+k*c/16.;}"
_p = {}


def prog(n, src):
    if n not in _p:
        _p[n] = Prog(src)
    return _p[n]


_pool = {}


def pool(w, h, tag):
    k = (w, h, tag)
    if k not in _pool:
        _pool[k] = Tex(w, h, half=True)
    return _pool[k]


def bloom(src, levels=8, k=.9):
    """The picture's light spread over every scale; returns a half-size texture (sum over levels, about even energy each)."""
    d, up = prog("d", DOWN), prog("u", UP)
    chain, t = [], src
    for i in range(levels):
        n = pool(max(2, t.w // 2), max(2, t.h // 2), f"d{i}")
        draw(d, n, s=t, px=(1 / t.w, 1 / t.h))
        chain.append(n)
        t = n
    acc = chain[-1]
    for i in range(levels - 2, -1, -1):
        n = pool(chain[i].w, chain[i].h, f"u{i}")
        draw(up, n, s=acc, b=chain[i], px=(1 / acc.w, 1 / acc.h), k=k)
        acc = n
    return acc


def save(tex_or_arr, path, flip=True):
    a = tex_or_arr.get()[..., :3] if isinstance(tex_or_arr, Tex) else tex_or_arr
    if flip:
        a = a[::-1]
    im = Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8))
    jpeg(im, path) if str(path).endswith("jpg") else im.save(path)
    return im


def jpeg(im, path, quality=92):
    """A JPEG whose glows stay smooth. The usual YCbCr kind rounds color to whole steps, and a wide amber glow on black
    comes out in rings; this one keeps red, green and blue as they are and doesn't round the slow changes at all."""
    probe = io.BytesIO()
    Image.new("RGB", (8, 8)).save(probe, "jpeg", quality=quality, subsampling=0)
    table = Image.open(probe).quantization[0]
    table = [1 if i // 8 + i % 8 <= 3 else step for i, step in enumerate(table)]
    im.convert("RGB").save(path, "jpeg", qtables={0: table}, subsampling=0, optimize=True, progressive=True, keep_rgb=True)


FINISH = """uniform sampler2D s,b;uniform float expo,bl,grain,vig,seed,aspect;uniform vec3 tint;
float h(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33+seed);return fract((q.x+q.y)*q.z);}
vec3 film(vec3 x){return clamp((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14),0.,1.);}
void main(){vec3 c=texture(s,uv).rgb+bl*texture(b,uv).rgb*tint;c*=expo;
 vec2 d=(uv-.5)*vec2(1.,1.);c*=1.-vig*smoothstep(.3,.95,length(d)*1.35);
 float m=max(c.r,max(c.g,c.b));c=mix(c,vec3(dot(c,vec3(.3,.55,.15))),smoothstep(2.,14.,m)*.45); // the hottest light goes white
 c=film(c);c=mix(c*12.92,1.055*pow(max(c,1e-6),vec3(1./2.4))-.055,step(.0031308,c));
 float g=(h(gl_FragCoord.xy)+h(gl_FragCoord.xy+71.7)-1.);c+=g*grain*(.6+.8*c)+(h(gl_FragCoord.xy+17.)-.5)/255.;o=vec4(c,1);}"""


def finish(src, bl, out, expo=1., amount=.06, grain=.018, vig=.35, tint=(1, 1, 1), seed=0.):
    draw(prog("f", FINISH), out, s=src, b=bl, expo=expo, bl=amount, grain=grain, vig=vig, seed=seed, aspect=src.w / src.h, tint=tint)
    return out
