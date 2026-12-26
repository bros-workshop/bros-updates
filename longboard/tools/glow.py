"""A small headless painter for wallpapers and film frames: EGL + GLES 3.2 through ctypes, HDR passes, soft strokes,
bloom and a film finish. No window, no display; frames come back as numpy arrays."""
import ctypes as C
import os

import numpy as np

for name in ("DISPLAY", "WAYLAND_DISPLAY"):
    os.environ.pop(name, None)
egl, gl = C.CDLL("libEGL.so.1"), C.CDLL("libGLESv2.so.2")
egl.eglGetProcAddress.restype = C.c_void_p
egl.eglGetDisplay.restype = egl.eglCreateContext.restype = C.c_void_p
gl.glGetString.restype = C.c_char_p
F, I, P = C.c_float, C.c_int, C.c_void_p
RGBA16F, RGBA, HALF, FLOAT, UB, TEX, FB = 0x881A, 0x1908, 0x140B, 0x1406, 0x1401, 0x0DE1, 0x8D40
HEAD = "#version 320 es\nprecision highp float; precision highp int; precision highp sampler2D;\n"
QUAD = HEAD + "out vec2 uv; void main(){ uv=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(uv*2.-1.,0,1); }"


def start():
    platform = C.CFUNCTYPE(P, C.c_uint, P, P)(egl.eglGetProcAddress(b"eglGetPlatformDisplayEXT"))
    dpy = P(platform(0x31DD, None, None))  # surfaceless
    if not egl.eglInitialize(dpy, None, None):
        raise SystemExit("glow: no headless GPU")
    egl.eglBindAPI(0x30A0)
    ctx = P(egl.eglCreateContext(dpy, None, None, (I * 5)(0x3098, 3, 0x30FB, 2, 0x3038)))
    egl.eglMakeCurrent(dpy, None, None, ctx)
    vao = C.c_uint()
    gl.glGenVertexArrays(1, C.byref(vao))
    gl.glBindVertexArray(vao)
    gl.glPixelStorei(0x0CF5, 1)
    gl.glPixelStorei(0x0D05, 1)


class Tex:
    """An HDR canvas, or a picture (H, W, 4 floats, row 0 on top) to sample."""

    def __init__(self, w=0, h=0, data=None, repeat=False, eight=False):
        if data is not None:
            h, w = data.shape[:2]
        self.w, self.h = w, h
        ids = C.c_uint()
        gl.glGenTextures(1, C.byref(ids))
        self.id, self.fb = ids.value, None
        gl.glBindTexture(TEX, self.id)
        buf = None if data is None else np.ascontiguousarray(data[::-1], np.float32)
        gl.glTexImage2D(TEX, 0, 0x8814 if data is not None and not eight else RGBA16F, w, h, 0, RGBA,
                        FLOAT if data is not None else HALF, None if buf is None else buf.ctypes.data_as(P))
        for k, v in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x2901 if repeat else 0x812F), (0x2803, 0x2901 if repeat else 0x812F)):
            gl.glTexParameteri(TEX, k, v)

    def bind(self):
        if self.fb is None:
            ids = C.c_uint()
            gl.glGenFramebuffers(1, C.byref(ids))
            self.fb = ids.value
            gl.glBindFramebuffer(FB, self.fb)
            gl.glFramebufferTexture2D(FB, 0x8CE0, TEX, self.id, 0)
            assert gl.glCheckFramebufferStatus(FB) == 0x8CD5
        gl.glBindFramebuffer(FB, self.fb)
        gl.glViewport(0, 0, self.w, self.h)
        return self

    def clear(self, *rgba):
        self.bind()
        gl.glClearColor(*map(F, rgba or (0, 0, 0, 0)))
        gl.glClear(0x4000)
        return self

    def read(self):
        self.bind()
        out = np.empty((self.h, self.w, 4), np.float32)
        gl.glReadPixels(0, 0, self.w, self.h, RGBA, FLOAT, out.ctypes.data_as(P))
        return out[::-1]

    def free(self):
        gl.glDeleteTextures(1, C.byref(C.c_uint(self.id)))
        if self.fb is not None:
            gl.glDeleteFramebuffers(1, C.byref(C.c_uint(self.fb)))


class Prog:
    def __init__(self, fs, vs=QUAD):
        self.id, self.loc = gl.glCreateProgram(), {}
        for kind, src in ((0x8B31, vs), (0x8B30, fs)):
            src = src if src.startswith("#version") else HEAD + src
            s = gl.glCreateShader(kind)
            gl.glShaderSource(s, 1, C.byref(C.c_char_p(src.encode())), None)
            gl.glCompileShader(s)
            ok = I()
            gl.glGetShaderiv(s, 0x8B81, C.byref(ok))
            if not ok.value:
                log = C.create_string_buffer(4000)
                gl.glGetShaderInfoLog(s, 4000, None, log)
                raise SystemExit("glow: " + log.value.decode() + "\n" + "\n".join(f"{i+1}: {l}" for i, l in enumerate(src.split("\n")[:60])))
            gl.glAttachShader(self.id, s)
        gl.glLinkProgram(self.id)

    def use(self, **u):
        gl.glUseProgram(self.id)
        unit = 0
        for k, v in u.items():
            if k not in self.loc:
                self.loc[k] = gl.glGetUniformLocation(self.id, k.encode())
            at = self.loc[k]
            if isinstance(v, Tex):
                gl.glActiveTexture(0x84C0 + unit)
                gl.glBindTexture(TEX, v.id)
                gl.glUniform1i(at, unit)
                unit += 1
            elif isinstance(v, (int, np.integer)):
                gl.glUniform1i(at, int(v))
            elif isinstance(v, (float, np.floating)):
                gl.glUniform1f(at, F(v))
            else:
                a = np.asarray(v, np.float32).ravel()
                {2: gl.glUniform2fv, 3: gl.glUniform3fv, 4: gl.glUniform4fv}[len(a)](at, 1, a.ctypes.data_as(P))
        gl.glActiveTexture(0x84C0)
        return self

    def fill(self, to, tiles=1, add=False, **u):
        """Every pixel of a canvas. `tiles` cuts a heavy picture into short GPU jobs, so the desktop stays smooth."""
        to.bind()
        self.use(res=(to.w, to.h), **u)
        (gl.glEnable if add else gl.glDisable)(0x0BE2)
        gl.glBlendFunc(1, 1)
        gl.glEnable(0x0C11)
        for y in range(tiles):
            for x in range(tiles):
                x0, y0 = to.w * x // tiles, to.h * y // tiles
                gl.glScissor(x0, y0, to.w * (x + 1) // tiles - x0, to.h * (y + 1) // tiles - y0)
                gl.glDrawArrays(4, 0, 3)
                if tiles > 1:
                    gl.glFinish()
        gl.glDisable(0x0C11)
        return to


class Mesh:
    """Instances with vec4 attributes a0, a1, ... one row each."""

    def __init__(self, *arrays):
        self.n, self.buf = len(arrays[0]), []
        for a in arrays:
            a = np.ascontiguousarray(a, np.float32)
            ids = C.c_uint()
            gl.glGenBuffers(1, C.byref(ids))
            gl.glBindBuffer(0x8892, ids)
            gl.glBufferData(0x8892, C.c_ssize_t(a.nbytes), a.ctypes.data_as(P), 0x88E4)
            self.buf.append(ids.value)

    def draw(self, prog, to, add=True, most=False, verts=4, batch=400000, **u):
        to.bind()
        prog.use(res=(to.w, to.h), **u)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 1 if add else 0x0303)
        gl.glBlendEquation(0x8008 if most else 0x8006)  # `most`: crossing strokes keep the brighter one, joints do not double
        for first in range(0, self.n, batch):
            for i, b in enumerate(self.buf):
                gl.glBindBuffer(0x8892, b)
                gl.glEnableVertexAttribArray(i)
                gl.glVertexAttribPointer(i, 4, FLOAT, 0, 16, P(first * 16))
                gl.glVertexAttribDivisor(i, 1)
            gl.glDrawArraysInstanced(5, 0, verts, min(batch, self.n - first))
            gl.glFlush()
        for i in range(len(self.buf)):
            gl.glDisableVertexAttribArray(i)
        gl.glBlendEquation(0x8006)
        return to


# Short soft segments: a0 = x0 y0 x1 y1 (picture units: height 1, y down, x from the left), a1 = width0 width1 (in 1/2160) light0 light1, a2 = color + tag
SEG_VS = HEAD + """layout(location=0) in vec4 a0; layout(location=1) in vec4 a1; layout(location=2) in vec4 a2;
#ifndef JOIN
#define JOIN 0.
#endif
uniform vec2 res; uniform float t; out vec2 q; out float len, w, L; out vec3 c; flat out float tag;
//HOOK
void main(){ float e=float(gl_VertexID&1), s=float(gl_VertexID>>1)*2.-1.; vec2 a=a0.xy, b=a0.zw; float k=1.;
 vec3 col=a2.rgb; tag=a2.w; bend(a,b,col,k,e);
 vec2 A=a*res.y, B=b*res.y, d=B-A; len=length(d); d=len>0.?d/len:vec2(1,0); vec2 n=vec2(-d.y,d.x);
 w=max(mix(a1.x,a1.y,e)*res.y/2160.,.55); L=mix(a1.z,a1.w,e)*k*min(1.,mix(a1.x,a1.y,e)*res.y/2160./.55);
 float r=w*2.2+1.; vec2 p=mix(A,B,e)+n*s*r+d*(e*2.-1.)*JOIN; q=vec2(0.,s*r); c=col;
 gl_Position=vec4(p.x/res.x*2.-1.,1.-p.y/res.y*2.,0,1); }"""
SEG_FS = HEAD + "in vec2 q; in float len,w,L; in vec3 c; flat in float tag; out vec4 o; void main(){ float g=exp(-q.y*q.y/(w*w)*1.4); o=vec4(c*L*g,L*g); }"


def segments(hook="void bend(inout vec2 a, inout vec2 b, inout vec3 c, inout float k, float e){}"):
    return Prog(SEG_FS, SEG_VS.replace("//HOOK", hook))


DOWN = "in vec2 uv; uniform sampler2D s; uniform vec2 res; out vec4 o; void main(){ vec2 p=.5/res; o=texture(s,uv)*4.+texture(s,uv-p)+texture(s,uv+p)+texture(s,uv+vec2(p.x,-p.y))+texture(s,uv-vec2(p.x,-p.y)); o/=8.; o=min(o,vec4(200.)); }"
UP = """in vec2 uv; uniform sampler2D s; uniform vec2 res; uniform float k; out vec4 o; void main(){ vec2 p=1./res; o=vec4(0);
 for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++) o+=texture(s,uv+vec2(x,y)*p)*float((2-abs(x))*(2-abs(y)))/16.; o*=k; }"""
FINISH = """in vec2 uv; uniform sampler2D s,b; uniform vec2 res; uniform float bloom,exposure,grain,seed,vig; uniform vec3 lift; uniform vec4 hide; uniform vec3 warm; uniform float rich; out vec4 o;
float h(vec3 p){ p=fract(p*vec3(.1031,.1030,.0973)); p+=dot(p,p.yxz+33.33); return fract((p.x+p.y)*p.z); }
vec3 film(vec3 x){ // a filmic shoulder that keeps the hue of bright gold instead of washing it out
 float m=max(x.r,max(x.g,x.b))+1e-5; float n=m*(2.51*m+.03)/(m*(2.43*m+.59)+.14); vec3 y=x*(clamp(n,0.,1.)/m);
 return mix(y,vec3(1),smoothstep(1.6,9.,m)*.85); }
void main(){ vec3 g0=texture(b,uv).rgb*bloom*warm; if(hide.w>0.){ vec2 d=vec2(uv.x*res.x/res.y,1.-uv.y)-hide.xy; g0*=1.-hide.w*smoothstep(hide.z,hide.z-.75/res.y,length(d)); } vec3 c=texture(s,uv).rgb+g0; vec2 q=(uv-.5)*vec2(1.0,.9); c*=1.-vig*smoothstep(.22,.78,length(q)); c=film(c*exposure)+lift; c=max(mix(vec3(dot(c,vec3(.25,.65,.10))),c,rich),0.);
 c=pow(max(c,0.),vec3(1./2.2)); vec2 p=gl_FragCoord.xy; float g=h(vec3(p,seed))+h(vec3(p+17.3,seed+3.))-1.; c+=g*grain*(.55+.9*(1.-c)); o=vec4(c,1); }"""


class Lens:
    def __init__(self, w, h, levels=8):
        self.down, self.up, self.fin, self.levels = Prog(DOWN), Prog(UP), Prog(FINISH), []
        self.out = Tex(w, h)
        while levels and h > 8:
            w, h = max(1, w // 2), max(1, h // 2)
            self.levels.append((Tex(w, h), Tex(w, h)))
            levels -= 1

    def __call__(self, src, bloom=.08, exposure=1., grain=.012, seed=1., vig=.5, spread=1., lift=(0., 0., 0.), hide=(0., 0., 0., 0.), warm=(1.15, .82, .5), rich=1.2):
        at = src
        for d, _ in self.levels:
            at = self.down.fill(d, s=at)
        for (d, u), (_, below) in reversed(list(zip(self.levels, self.levels[1:] + [(None, None)]))):
            self.up.fill(u, s=d, k=1.) if below is None else (self.up.fill(u, s=below, k=float(spread)), self.up.fill(u, add=True, s=d, k=1.))
        return self.fin.fill(self.out, s=src, b=self.levels[0][1], bloom=float(bloom), exposure=float(exposure), grain=float(grain), seed=float(seed), vig=float(vig), lift=lift, hide=hide, warm=warm, rich=float(rich))


def picture(canvas):
    return (np.clip(canvas.read()[..., :3], 0, 1) * 255 + .5).astype(np.uint8)
