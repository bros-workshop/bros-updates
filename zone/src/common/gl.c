// gl.c - GLES3 helpers: programs, FBOs, the shared ring/keyframe GLSL, GPU timer queries, textures.
// SPDX-License-Identifier: MIT
#include "bro.h"

#include <GLES2/gl2ext.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

GLuint bro_gl_shader(GLenum type, const char *src, const char *what) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, 1, &src, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[4096];
        glGetShaderInfoLog(s, sizeof log, NULL, log);
        LOGE("shader %s (%s): %s", what, type == GL_VERTEX_SHADER ? "vs" : "fs", log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}

GLuint bro_gl_program(const char *vs, const char *fs, const char *what) {
    GLuint v = bro_gl_shader(GL_VERTEX_SHADER, vs, what), f = bro_gl_shader(GL_FRAGMENT_SHADER, fs, what);
    if (!v || !f) return 0;
    GLuint p = glCreateProgram();
    glAttachShader(p, v);
    glAttachShader(p, f);
    glLinkProgram(p);
    glDeleteShader(v);
    glDeleteShader(f);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[4096];
        glGetProgramInfoLog(p, sizeof log, NULL, log);
        LOGE("link %s: %s", what, log);
        glDeleteProgram(p);
        return 0;
    }
    return p;
}

GLuint bro_gl_program2(const char *vs, const char *fs_head, const char *fs_body, const char *what) {
    size_t n = strlen(fs_head) + strlen(fs_body) + 2;
    char *fs = malloc(n);
    snprintf(fs, n, "%s\n%s", fs_head, fs_body);
    GLuint p = bro_gl_program(vs, fs, what);
    free(fs);
    return p;
}

const char *bro_glsl_fullscreen_vs =
    "#version 300 es\n"
    "out vec2 uv;\n"
    "void main() {\n"
    "  vec2 P = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));\n"
    "  uv = vec2(P.x, 1. - P.y);\n"   // 0..1 across the screen, uv.y = 0 at the top
    "  gl_Position = vec4(P * 2. - 1., 0., 1.);\n"
    "}\n";

// The Drop In keyframe math (dropin/lib/ringart.py, dropin/entrance): pixel coords with y down, center
// of the output; hue 0 at 12 o'clock, clockwise.
const char *bro_glsl_ring =
    "uniform vec3 stops[8]; uniform int nstops; uniform vec3 bg;\n"
    "uniform float ring_r, ring_w, glow_sigma, bloom_sigma, key_bloom;\n"
    "const float PI = 3.14159265;\n"
    "vec3 rainbow(float t) {\n"
    "  t = fract(t) * float(nstops); int i = int(floor(t)); float f = fract(t);\n"
    "  f = f * f * (3. - 2. * f) * .35 + f * .65;\n"
    "  return mix(stops[i], stops[(i + 1) % nstops], f);\n"
    "}\n"
    "float hue_at(vec2 p) { return atan(p.x, -p.y) / (2. * PI); }\n"
    "float sstep(float a, float b, float x) { float t = clamp((x - a) / (b - a), 0., 1.); return t * t * (3. - 2. * t); }\n"
    "float io3(float x) { x = clamp(x, 0., 1.); return x < .5 ? 4. * x * x * x : 1. - pow(-2. * x + 2., 3.) / 2.; }\n"
    "vec4 over(vec4 top, vec4 bot) { return top + bot * (1. - top.a); }\n"
    "vec4 tube(vec2 p, float R, float w, float sg, float boost) {\n"
    "  float r = length(p), d = r - R;\n"
    "  vec3 hue = rainbow(hue_at(p));\n"
    "  float h = w * .5;\n"
    "  float core = clamp(h + .5 - abs(d), 0., 1.);\n"
    "  float hot = clamp(1. - pow(abs(d) / max(h, .5), 2.), 0., 1.);\n"
    "  vec3 cc = mix(hue, vec3(1.), .55 * hot);\n"
    "  float gl = clamp(boost * (.5 * exp(-d * d / (2. * sg * sg)) + .38 * exp(-d * d / (2. * pow(sg / 3.5, 2.)))), 0., 1.);\n"
    "  float a = core + (1. - core) * gl;\n"
    "  return vec4(core * cc + (1. - core) * gl * hue, a);\n"
    "}\n"
    "vec4 bloom(vec2 p, float R, float bs, float k) {\n"
    "  float r = length(p), d = r - R;\n"
    "  vec3 hue = rainbow(hue_at(p));\n"
    "  float a = .62 * exp(-d * d / (2. * bs * bs)) + .10 * pow(clamp(1. - r / R, 0., 1.), 1.5);\n"
    "  a = clamp(a, 0., 1.) * k;\n"
    "  return vec4((hue * .85 + .15) * a, a);\n"
    "}\n"
    // the resolved keyframe at strength k (0 = bare bg, 1 = exactly Drop In's keyframe)
    "vec4 keyframe(vec2 p, float S, float k) {\n"
    "  float R = ring_r * S, w = max(2., ring_w * S), sg = glow_sigma * S, bs = bloom_sigma * S;\n"
    "  vec4 c = vec4(bg, 1.);\n"
    "  c = over(bloom(p, R, bs, key_bloom * k), c);\n"
    "  vec4 t = tube(p, R, w, sg, 1.);\n"
    "  return over(t * k, c);\n"
    "}\n"
    "float hash12(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * .1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }\n"
    "vec2 hash22(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); p3 += dot(p3, p3.yzx + 33.33);\n"
    "  return fract((p3.xx + p3.yz) * p3.zy); }\n"
    "float vnoise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);\n"
    "  return mix(mix(hash12(i), hash12(i + vec2(1, 0)), f.x), mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), f.x), f.y); }\n"
    "float fbm(vec2 p) { float s = 0., a = .5; for (int i = 0; i < 5; i++) { s += a * vnoise(p); p = p * 2.03 + 17.1; a *= .5; } return s; }\n";

void bro_gl_ring_uniforms(GLuint prog, const struct bro_deck *d) {
    float st[BRO_MAX_STOPS * 3] = {0};
    for (int i = 0; i < d->nrainbow; i++) {
        st[i * 3] = d->rainbow[i].r;
        st[i * 3 + 1] = d->rainbow[i].g;
        st[i * 3 + 2] = d->rainbow[i].b;
    }
    glUniform3fv(glGetUniformLocation(prog, "stops"), BRO_MAX_STOPS, st);
    glUniform1i(glGetUniformLocation(prog, "nstops"), d->nrainbow);
    glUniform3f(glGetUniformLocation(prog, "bg"), d->bg.r, d->bg.g, d->bg.b);
    glUniform1f(glGetUniformLocation(prog, "ring_r"), 0.10f);
    glUniform1f(glGetUniformLocation(prog, "ring_w"), 0.0075f);
    glUniform1f(glGetUniformLocation(prog, "glow_sigma"), 0.016f);
    glUniform1f(glGetUniformLocation(prog, "bloom_sigma"), 0.045f);
    glUniform1f(glGetUniformLocation(prog, "key_bloom"), 0.35f);
}

bool bro_fbo_make(struct bro_fbo *f, int w, int h, GLenum ifmt, GLenum fmt, GLenum type, GLenum filter) {
    memset(f, 0, sizeof *f);
    f->w = w;
    f->h = h;
    glGenTextures(1, &f->tex);
    glBindTexture(GL_TEXTURE_2D, f->tex);
    glTexImage2D(GL_TEXTURE_2D, 0, (GLint)ifmt, w, h, 0, fmt, type, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, (GLint)filter);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, (GLint)filter);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glGenFramebuffers(1, &f->fb);
    glBindFramebuffer(GL_FRAMEBUFFER, f->fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, f->tex, 0);
    GLenum st = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    if (st != GL_FRAMEBUFFER_COMPLETE) {
        LOGE("fbo %dx%d incomplete (0x%x)", w, h, st);
        bro_fbo_free(f);
        return false;
    }
    glClearColor(0, 0, 0, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, f->fb);
    glClear(GL_COLOR_BUFFER_BIT);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    return true;
}

void bro_fbo_free(struct bro_fbo *f) {
    if (f->fb) glDeleteFramebuffers(1, &f->fb);
    if (f->tex) glDeleteTextures(1, &f->tex);
    memset(f, 0, sizeof *f);
}

bool bro_gl_has_ext(const char *name) {
    const char *e = (const char *)glGetString(GL_EXTENSIONS);
    if (!e) return false;
    size_t n = strlen(name);
    for (const char *p = e; (p = strstr(p, name)); p += n)
        if ((p == e || p[-1] == ' ') && (p[n] == ' ' || p[n] == 0)) return true;
    return false;
}

// ------------------------------------------------------------------------------------------ GPU timer
#define NQ 6
static struct {
    bool ok, active;
    PFNGLGENQUERIESEXTPROC gen;
    PFNGLBEGINQUERYEXTPROC begin;
    PFNGLENDQUERYEXTPROC end;
    PFNGLGETQUERYOBJECTIVEXTPROC getiv;
    PFNGLGETQUERYOBJECTUI64VEXTPROC getu64;
    GLuint q[NQ];
    bool pending[NQ];
    int head;
    double last, sum;
    int count;
} T;

void bro_gpu_timer_init(void) {
    if (T.ok) return;
    if (!bro_gl_has_ext("GL_EXT_disjoint_timer_query")) return;
    T.gen = (PFNGLGENQUERIESEXTPROC)eglGetProcAddress("glGenQueriesEXT");
    T.begin = (PFNGLBEGINQUERYEXTPROC)eglGetProcAddress("glBeginQueryEXT");
    T.end = (PFNGLENDQUERYEXTPROC)eglGetProcAddress("glEndQueryEXT");
    T.getiv = (PFNGLGETQUERYOBJECTIVEXTPROC)eglGetProcAddress("glGetQueryObjectivEXT");
    T.getu64 = (PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
    if (!T.gen || !T.begin || !T.end || !T.getiv || !T.getu64) return;
    T.gen(NQ, T.q);
    T.ok = true;
    T.last = -1;
}

bool bro_gpu_timer_ok(void) { return T.ok; }

static void collect(void) {
    for (int i = 0; i < NQ; i++) {
        if (!T.pending[i]) continue;
        GLint avail = 0;
        T.getiv(T.q[i], GL_QUERY_RESULT_AVAILABLE_EXT, &avail);
        if (!avail) continue;
        GLint disjoint = 0;
        glGetIntegerv(GL_GPU_DISJOINT_EXT, &disjoint);
        GLuint64 ns = 0;
        T.getu64(T.q[i], GL_QUERY_RESULT_EXT, &ns);
        T.pending[i] = false;
        if (disjoint) continue;
        T.last = ns / 1e6;
        T.sum += T.last;
        T.count++;
    }
}

void bro_gpu_timer_begin(void) {
    if (!T.ok || T.active) return;
    collect();
    if (T.pending[T.head]) return;   // all slots busy: skip this frame
    T.begin(GL_TIME_ELAPSED_EXT, T.q[T.head]);
    T.active = true;
}

void bro_gpu_timer_end(void) {
    if (!T.ok || !T.active) return;
    T.end(GL_TIME_ELAPSED_EXT);
    T.pending[T.head] = true;
    T.head = (T.head + 1) % NQ;
    T.active = false;
}

double bro_gpu_timer_last_ms(void) {
    if (T.ok) collect();
    return T.ok ? T.last : -1;
}
double bro_gpu_timer_avg_ms(void) {
    if (T.ok) collect();
    return T.count ? T.sum / T.count : -1;
}
int bro_gpu_timer_count(void) { return T.count; }
void bro_gpu_timer_reset(void) {
    if (T.ok) collect();
    T.sum = 0, T.count = 0, T.last = -1;
}

GLuint bro_tex_rgba(const uint8_t *rgba, int w, int h, bool mipmap) {
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    if (mipmap) glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, mipmap ? GL_LINEAR_MIPMAP_LINEAR : GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return tex;
}
