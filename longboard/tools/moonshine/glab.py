"""A tiny off-screen GPU bench for Moonshine's pictures: EGL + OpenGL through ctypes, numpy in and out, nothing to install.

Big pictures are drawn tile by tile with a glFinish after each, so a render never holds the GPU of a desktop somebody is using."""
import ctypes as C
import re

import numpy as np

_egl = C.CDLL("libEGL.so.1")
_egl.eglGetProcAddress.restype = C.c_void_p
_egl.eglGetProcAddress.argtypes = [C.c_char_p]
_egl.eglGetPlatformDisplay.restype = C.c_void_p
_egl.eglGetPlatformDisplay.argtypes = [C.c_uint, C.c_void_p, C.c_void_p]
_egl.eglCreateContext.restype = C.c_void_p
_egl.eglCreateContext.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
_egl.eglInitialize.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
_egl.eglMakeCurrent.argtypes = [C.c_void_p] * 4

I, U, F, P, S = C.c_int, C.c_uint, C.c_float, C.c_void_p, C.c_char_p
_sig = dict(
    glCreateShader=(U, U), glShaderSource=(None, U, I, P, P), glCompileShader=(None, U), glGetShaderiv=(None, U, U, P),
    glGetShaderInfoLog=(None, U, I, P, P), glCreateProgram=(U,), glAttachShader=(None, U, U), glLinkProgram=(None, U),
    glGetProgramiv=(None, U, U, P), glGetProgramInfoLog=(None, U, I, P, P), glUseProgram=(None, U), glGetUniformLocation=(I, U, S),
    glUniform1f=(None, I, F), glUniform1i=(None, I, I), glUniform2f=(None, I, F, F), glUniform3f=(None, I, F, F, F),
    glUniform4f=(None, I, F, F, F, F), glUniform4fv=(None, I, I, P), glGenTextures=(None, I, P), glBindTexture=(None, U, U), glActiveTexture=(None, U),
    glTexStorage2D=(None, U, I, U, I, I), glTexSubImage2D=(None, U, I, I, I, I, I, U, U, P), glTexParameteri=(None, U, U, I),
    glGenerateMipmap=(None, U), glDeleteTextures=(None, I, P), glGenFramebuffers=(None, I, P), glBindFramebuffer=(None, U, U),
    glFramebufferTexture2D=(None, U, U, U, U, I), glDrawBuffers=(None, I, P), glCheckFramebufferStatus=(U, U),
    glViewport=(None, I, I, I, I), glScissor=(None, I, I, I, I), glEnable=(None, U), glDisable=(None, U), glBlendFunc=(None, U, U),
    glClearColor=(None, F, F, F, F), glClear=(None, U), glDrawArrays=(None, U, I, I), glDrawArraysInstanced=(None, U, I, I, I),
    glFinish=(None,), glReadPixels=(None, I, I, I, I, U, U, P), glGetError=(U,), glGenVertexArrays=(None, I, P),
    glBindVertexArray=(None, U), glPixelStorei=(None, U, I), glGetString=(S, U))


class _GL:
    pass


gl = _GL()


def start():
    d = _egl.eglGetPlatformDisplay(0x31DD, None, None)
    assert _egl.eglInitialize(d, None, None), "no EGL"
    _egl.eglBindAPI(0x30A2)
    att = (I * 7)(0x3098, 4, 0x30FB, 5, 0x30FD, 1, 0x3038)
    c = _egl.eglCreateContext(d, None, None, C.cast(att, P))
    assert c and _egl.eglMakeCurrent(d, None, None, c), "no OpenGL 4.5"
    for n, (r, *a) in _sig.items():
        setattr(gl, n, C.CFUNCTYPE(r, *a)(_egl.eglGetProcAddress(n.encode())))
    v = U()
    gl.glGenVertexArrays(1, C.byref(v))
    gl.glBindVertexArray(v)
    gl.glPixelStorei(0xCF5, 1)
    gl.glPixelStorei(0xD05, 1)
    return gl.glGetString(0x1F01).decode()


class Tex:
    """RGBA float texture. half=True keeps it at 16 bits a channel."""

    def __init__(self, w, h, data=None, half=False, linear=True, wrap=False, mips=False):
        self.w, self.h, self.fmt = w, h, 0x881A if half else 0x8814
        self.levels = int(np.log2(max(w, h))) + 1 if mips else 1
        t = U()
        gl.glGenTextures(1, C.byref(t))
        self.id = t.value
        gl.glBindTexture(0xDE1, self.id)
        gl.glTexStorage2D(0xDE1, self.levels, self.fmt, w, h)
        gl.glTexParameteri(0xDE1, 0x2801, (0x2703 if mips else 0x2601) if linear else 0x2600)
        gl.glTexParameteri(0xDE1, 0x2800, 0x2601 if linear else 0x2600)
        for k in (0x2802, 0x2803):
            gl.glTexParameteri(0xDE1, k, 0x2901 if wrap else 0x812F)
        if data is not None:
            self.put(data)

    def put(self, a):
        a = np.asarray(a, np.float32)
        if a.ndim == 2:
            a = np.stack([a] * 3 + [np.ones_like(a)], -1)
        if a.shape[2] < 4:
            a = np.concatenate([a, np.zeros(a.shape[:2] + (4 - a.shape[2],), np.float32)], 2)
        a = np.ascontiguousarray(a)
        gl.glBindTexture(0xDE1, self.id)
        gl.glTexSubImage2D(0xDE1, 0, 0, 0, self.w, self.h, 0x1908, 0x1406, a.ctypes.data)
        if self.levels > 1:
            gl.glGenerateMipmap(0xDE1)
        return self

    def mip(self):
        gl.glBindTexture(0xDE1, self.id)
        gl.glGenerateMipmap(0xDE1)

    def get(self):
        a = np.empty((self.h, self.w, 4), np.float32)
        _target([self])
        gl.glReadPixels(0, 0, self.w, self.h, 0x1908, 0x1406, a.ctypes.data)
        return a

    def free(self):
        gl.glDeleteTextures(1, C.byref(U(self.id)))


_fbo = None


def _target(texs):
    global _fbo
    if _fbo is None:
        f = U()
        gl.glGenFramebuffers(1, C.byref(f))
        _fbo = f.value
    gl.glBindFramebuffer(0x8D40, _fbo)
    for i in range(4):
        gl.glFramebufferTexture2D(0x8D40, 0x8CE0 + i, 0xDE1, texs[i].id if i < len(texs) else 0, 0)
    gl.glDrawBuffers(len(texs), (U * len(texs))(*[0x8CE0 + i for i in range(len(texs))]))
    s = gl.glCheckFramebufferStatus(0x8D40)
    assert s == 0x8CD5, hex(s)
    gl.glViewport(0, 0, texs[0].w, texs[0].h)


FULL = "#version 450\nout vec2 uv;void main(){vec2 p=vec2(gl_VertexID&1,gl_VertexID>>1)*2.;uv=p;gl_Position=vec4(p*2.-1.,0,1);}"


class Prog:
    def __init__(self, fs, vs=FULL):
        self.p = gl.glCreateProgram()
        for kind, src in ((0x8B31, vs), (0x8B30, fs)):
            if not src.startswith("#version"):
                src = "#version 450\nin vec2 uv;out vec4 o;\n" + src
            s = gl.glCreateShader(kind)
            b = C.c_char_p(src.encode())
            gl.glShaderSource(s, 1, C.byref(b), None)
            gl.glCompileShader(s)
            ok, buf = I(), C.create_string_buffer(8192)
            gl.glGetShaderiv(s, 0x8B81, C.byref(ok))
            if not ok.value:
                gl.glGetShaderInfoLog(s, 8192, None, buf)
                log = buf.value.decode()
                ln = [int(x) for x in re.findall(r"0:(\d+)", log)][:3]
                L = src.split("\n")
                raise SystemExit(log + "\n" + "\n".join(f"{n}: {L[n - 1]}" for n in ln))
            gl.glAttachShader(self.p, s)
        gl.glLinkProgram(self.p)
        ok, buf = I(), C.create_string_buffer(8192)
        gl.glGetProgramiv(self.p, 0x8B82, C.byref(ok))
        if not ok.value:
            gl.glGetProgramInfoLog(self.p, 8192, None, buf)
            raise SystemExit(buf.value.decode())
        self.loc = {}

    def use(self, u):
        gl.glUseProgram(self.p)
        unit = 0
        for k, v in u.items():
            if k not in self.loc:
                self.loc[k] = gl.glGetUniformLocation(self.p, k.encode())
            n = self.loc[k]
            if isinstance(v, Tex):
                gl.glActiveTexture(0x84C0 + unit)
                gl.glBindTexture(0xDE1, v.id)
                gl.glUniform1i(n, unit)
                unit += 1
            elif isinstance(v, (int, np.integer)):
                gl.glUniform1i(n, int(v))
            elif isinstance(v, (float, np.floating)):
                gl.glUniform1f(n, float(v))
            elif isinstance(v, np.ndarray) and v.ndim == 2:
                a = np.ascontiguousarray(v, np.float32)
                gl.glUniform4fv(n, len(a), a.ctypes.data)
            else:
                (gl.glUniform2f, gl.glUniform3f, gl.glUniform4f)[len(v) - 2](n, *[float(x) for x in v])


def draw(prog, to, tile=0, add=False, clear=False, **u):
    """Run a fragment program over the whole of `to` (a Tex or a list), `tile` pixels at a time when given."""
    to = to if isinstance(to, list) else [to]
    prog.use(u)
    _target(to)
    if clear:
        gl.glDisable(0xC11)
        gl.glClearColor(0, 0, 0, 0)
        gl.glClear(0x4000)
    (gl.glEnable if add else gl.glDisable)(0xBE2)
    gl.glBlendFunc(1, 1)
    w, h = to[0].w, to[0].h
    if not tile:
        gl.glDisable(0xC11)
        gl.glDrawArrays(4, 0, 3)
        return
    gl.glEnable(0xC11)
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            gl.glScissor(x, y, tile, tile)
            gl.glDrawArrays(4, 0, 3)
            gl.glFinish()
    gl.glDisable(0xC11)


def mesh(prog, to, verts, copies=1, clear=False, **u):
    """Add `verts` vertices of triangles (made in the vertex program from gl_VertexID) into `to`."""
    to = to if isinstance(to, list) else [to]
    prog.use(u)
    _target(to)
    gl.glDisable(0xC11)
    if clear:
        gl.glClearColor(0, 0, 0, 0)
        gl.glClear(0x4000)
    gl.glEnable(0xBE2)
    gl.glBlendFunc(1, 1)
    gl.glDrawArraysInstanced(4, 0, verts, copies)
    gl.glFinish()
