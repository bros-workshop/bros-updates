// gl.c - EGL/GLES3 backend: one context, one EGL window per lock surface (and per unlock overlay).
// Draws a `struct frame` computed by locker.c; no timing logic lives here.
// SPDX-License-Identifier: MIT
#include "locker.h"
#include "shaders.h"

#include "viewporter-client-protocol.h"

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wayland-egl.h>

enum { P_SPRITE = 0, P_SHIMMER, P_CRT_OFF, P_CRT_ON, P_FROST, P_CAPTURE, P_SOLID, P_KDOWN, P_KUP, P_GEM, P_SLIDER, P_SCENEBG, P_POST, P_BAND, P_CLOCK, P_EMBLEM, P_SLIDE_WORD, P_GLINT, P_COUNT };

struct prog {
    GLuint id;
    GLint rect, view, zoom, tex, tex2, alpha, time, amount, base, engrave, rb, nrb, t, px, glow, motif, bgra, yinv, k, color, half;
    GLint c, r, col, scale, flash, shape, fx, seed, dark;
    GLint box, ch, mode, knob, fill, headpx, bandpx, snap, spark, acc;
    GLint fxv, kick, glitch, flick, hum, humpos, field, field2;
    GLint geo, top, os, src_os;
};

struct gl_ctx {
    bool buffer_age;
    EGLDisplay dpy;
    EGLConfig cfg;
    EGLContext ctx;
    bool offscreen;
    PFNEGLSWAPBUFFERSWITHDAMAGEKHRPROC swap_damage;
    struct prog p[P_COUNT];
    GLuint vao, vbo;
    GLuint black_tex;
};

// ------------------------------------------------------------------------------------------ programs
static GLuint compile(GLenum type, const char *src) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, 1, &src, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetShaderInfoLog(s, sizeof log, NULL, log);
        LOGE("gl: shader compile failed: %s", log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}

static bool link(struct prog *p, GLuint vs, const char *fs_src) {
    GLuint fs = compile(GL_FRAGMENT_SHADER, fs_src);
    if (!fs) return false;
    p->id = glCreateProgram();
    glAttachShader(p->id, vs);
    glAttachShader(p->id, fs);
    glBindAttribLocation(p->id, 0, "a_pos");
    glLinkProgram(p->id);
    glDeleteShader(fs);
    GLint ok = 0;
    glGetProgramiv(p->id, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetProgramInfoLog(p->id, sizeof log, NULL, log);
        LOGE("gl: link failed: %s", log);
        return false;
    }
#define LOC(f, n) p->f = glGetUniformLocation(p->id, n)
    LOC(rect, "u_rect"); LOC(view, "u_view"); LOC(zoom, "u_zoom"); LOC(tex, "u_tex"); LOC(alpha, "u_alpha");
    LOC(time, "u_time"); LOC(amount, "u_amount"); LOC(base, "u_base"); LOC(engrave, "u_engrave"); LOC(rb, "u_rb");
    LOC(nrb, "u_nrb"); LOC(t, "u_t"); LOC(px, "u_px"); LOC(glow, "u_glow"); LOC(motif, "u_motif"); LOC(bgra, "u_bgra");
    LOC(yinv, "u_yinv"); LOC(k, "u_k"); LOC(color, "u_color"); LOC(tex2, "u_tex2"); LOC(half, "u_half");
    LOC(c, "u_c"); LOC(r, "u_r"); LOC(col, "u_col"); LOC(scale, "u_scale"); LOC(flash, "u_flash"); LOC(shape, "u_shape");
    LOC(fx, "u_fx"); LOC(seed, "u_seed"); LOC(dark, "u_dark"); LOC(os, "u_os"); LOC(src_os, "u_src_os");
    LOC(box, "u_box"); LOC(ch, "u_ch"); LOC(mode, "u_mode"); LOC(knob, "u_knob"); LOC(fill, "u_fill"); LOC(headpx, "u_headpx");
    LOC(bandpx, "u_bandpx"); LOC(snap, "u_snap"); LOC(spark, "u_spark"); LOC(acc, "u_acc");
    LOC(fxv, "u_fx"); LOC(kick, "u_kick"); LOC(glitch, "u_glitch"); LOC(flick, "u_flick"); LOC(hum, "u_hum"); LOC(humpos, "u_humpos");
    LOC(field, "u_field"); LOC(field2, "u_field2"); LOC(geo, "u_geo"); LOC(top, "u_top");
#undef LOC
    return true;
}

static bool init_gl_objects(struct gl_ctx *g) {
    GLuint vs = compile(GL_VERTEX_SHADER, VS_QUAD);
    if (!vs) return false;
    const char *fs[P_COUNT] = {FS_SPRITE, FS_SHIMMER, FS_CRT_OFF, FS_CRT_ON, FS_FROST, FS_CAPTURE, FS_SOLID, FS_KDOWN, FS_KUP, FS_GEM, FS_SLIDER, FS_SCENEBG, FS_POST, FS_BAND, FS_CLOCK, FS_EMBLEM, FS_SLIDE_WORD, FS_GLINT};
    for (int i = 0; i < P_COUNT; i++) {
        if (!link(&g->p[i], vs, fs[i])) {
            glDeleteShader(vs);
            return false;
        }
    }
    glDeleteShader(vs);
    static const float quad[] = {0, 0, 1, 0, 0, 1, 1, 1};
    glGenVertexArrays(1, &g->vao);
    glBindVertexArray(g->vao);
    glGenBuffers(1, &g->vbo);
    glBindBuffer(GL_ARRAY_BUFFER, g->vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof quad, quad, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, 0);
    uint32_t black = 0xff000000u;
    glGenTextures(1, &g->black_tex);
    glBindTexture(GL_TEXTURE_2D, g->black_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, &black);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    return true;
}

static struct gl_ctx *init_common(EGLDisplay dpy, EGLint surface_type, bool offscreen) {
    EGLint major, minor;
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, &major, &minor)) {
        LOGW("gl: no EGL display");
        return NULL;
    }
    if (!eglBindAPI(EGL_OPENGL_ES_API)) return NULL;
    const EGLint attrs[] = {EGL_SURFACE_TYPE, surface_type, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_RED_SIZE, 8,
                            EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE};
    EGLConfig cfg;
    EGLint n = 0;
    if (!eglChooseConfig(dpy, attrs, &cfg, 1, &n) || n < 1) {
        LOGW("gl: no RGBA8 ES3 config");
        eglTerminate(dpy);
        return NULL;
    }
    const EGLint cattrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 0, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, cattrs);
    if (ctx == EGL_NO_CONTEXT) {
        LOGW("gl: cannot create a GLES 3 context");
        eglTerminate(dpy);
        return NULL;
    }
    if (!eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) {
        LOGW("gl: surfaceless contexts unsupported");
        eglDestroyContext(dpy, ctx);
        eglTerminate(dpy);
        return NULL;
    }
    struct gl_ctx *g = calloc(1, sizeof *g);
    if (!g) return NULL;
    g->dpy = dpy;
    g->cfg = cfg;
    g->ctx = ctx;
    g->offscreen = offscreen;
    const char *ext = eglQueryString(dpy, EGL_EXTENSIONS);
    g->buffer_age = ext && strstr(ext, "EGL_EXT_buffer_age");
    if (ext && strstr(ext, "EGL_KHR_swap_buffers_with_damage")) g->swap_damage = (void *)eglGetProcAddress("eglSwapBuffersWithDamageKHR");
    else if (ext && strstr(ext, "EGL_EXT_swap_buffers_with_damage")) g->swap_damage = (void *)eglGetProcAddress("eglSwapBuffersWithDamageEXT");
    if (!init_gl_objects(g)) {
        gl_destroy(g);
        return NULL;
    }
    LOGD("gl: EGL %d.%d, %s", major, minor, (const char *)glGetString(GL_RENDERER));
    return g;
}

struct gl_ctx *gl_init(struct wl_display *display) {
    if (getenv("BOUNCER_NO_GL")) return NULL;
    PFNEGLGETPLATFORMDISPLAYEXTPROC gpd = (void *)eglGetProcAddress("eglGetPlatformDisplayEXT");
    EGLDisplay dpy = gpd ? gpd(EGL_PLATFORM_WAYLAND_KHR, display, NULL) : eglGetDisplay((EGLNativeDisplayType)display);
    return init_common(dpy, EGL_WINDOW_BIT, false);
}

struct gl_ctx *gl_init_offscreen(void) {
    PFNEGLGETPLATFORMDISPLAYEXTPROC gpd = (void *)eglGetProcAddress("eglGetPlatformDisplayEXT");
    EGLDisplay dpy = gpd ? gpd(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL) : EGL_NO_DISPLAY;
    return init_common(dpy, EGL_PBUFFER_BIT, true);
}

void gl_destroy(struct gl_ctx *g) {
    if (!g) return;
    eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(g->dpy, g->ctx);
    eglTerminate(g->dpy);
    free(g);
}

void gl_delete_texture(struct gl_ctx *g, unsigned *tex) {
    if (!*tex) return;
    eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, g->ctx);
    GLuint t = *tex;
    glDeleteTextures(1, &t);
    *tex = 0;
}

// ------------------------------------------------------------------------------------------ textures
static GLuint upload_cairo(cairo_surface_t *s, GLuint tex) {
    cairo_surface_flush(s);
    int w = cairo_image_surface_get_width(s), h = cairo_image_surface_get_height(s);
    int stride = cairo_image_surface_get_stride(s);
    if (!tex) glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, stride / 4);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, cairo_image_surface_get_data(s));
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return tex;
}

void gl_upload_sprites(struct gl_ctx *g, struct output *o) {
    if (!o->spr) return;
    for (int i = 0; i < SPR_COUNT; i++) {
        struct sprite *s = &o->spr->s[i];
        if (!s->tex_stale) continue;
        if (s->surf) s->tex = upload_cairo(s->surf, s->tex);
        else if (s->tex) {
            GLuint t = s->tex;
            glDeleteTextures(1, &t);
            s->tex = 0;
        }
        s->tex_stale = false;
    }
}

bool gl_upload_background(struct gl_ctx *g, struct output *o) {
    if (o->bg_valid && o->bg_tex) return true;
    if (!o->bg_surf) return false;
    o->bg_tex = upload_cairo(o->bg_surf, o->bg_tex);
    o->bg_valid = true;
    return true;
}

// Dual-Kawase: 4 halvings down, 2 doublings back up -> a heavy, smooth blur at 1/4 size. Once per lock
// (glass style only); the textures are freed with the capture.
static GLuint new_target(int w, int h, GLuint *fb) {
    GLuint t;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glGenFramebuffers(1, fb);
    glBindFramebuffer(GL_FRAMEBUFFER, *fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, t, 0);
    return t;
}

unsigned gl_blur_capture(struct gl_ctx *g, struct output *o, int w, int h) {
    if (!o->cap_tex) return 0;
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glBindVertexArray(g->vao);
    glDisable(GL_BLEND);
    GLuint tex[5] = {0}, fb[5] = {0};
    int ws[5], hs[5];
    GLuint src = o->cap_tex;
    int sw = w, sh = h;
    for (int i = 0; i < 4; i++) {
        ws[i] = sw / 2 > 1 ? sw / 2 : 1;
        hs[i] = sh / 2 > 1 ? sh / 2 : 1;
        tex[i] = new_target(ws[i], hs[i], &fb[i]);
        struct prog *p = &g->p[P_KDOWN];
        glUseProgram(p->id);
        glViewport(0, 0, ws[i], hs[i]);
        glUniform2f(p->view, (float)ws[i], (float)hs[i]);
        glUniform3f(p->zoom, ws[i] / 2.f, hs[i] / 2.f, 1.f);
        glUniform1i(p->tex, 0);
        glUniform2f(p->half, 0.5f / sw, 0.5f / sh);
        glUniform1i(p->bgra, i == 0 ? (int)o->cap_format : 0);
        glUniform1i(p->yinv, i == 0 && o->cap_yinvert ? 1 : 0);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, src);
        glUniform4f(p->rect, 0, 0, (float)ws[i], (float)hs[i]);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        src = tex[i];
        sw = ws[i];
        sh = hs[i];
    }
    // up twice: 1/16 -> 1/8 -> 1/4 (reuse the level-2 and level-1 targets)
    for (int i = 2; i >= 1; i--) {
        struct prog *p = &g->p[P_KUP];
        glUseProgram(p->id);
        glBindFramebuffer(GL_FRAMEBUFFER, fb[i]);
        glViewport(0, 0, ws[i], hs[i]);
        glUniform2f(p->view, (float)ws[i], (float)hs[i]);
        glUniform3f(p->zoom, ws[i] / 2.f, hs[i] / 2.f, 1.f);
        glUniform1i(p->tex, 0);
        glUniform2f(p->half, 0.5f / sw, 0.5f / sh);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, src);
        glUniform4f(p->rect, 0, 0, (float)ws[i], (float)hs[i]);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        src = tex[i];
        sw = ws[i];
        sh = hs[i];
    }
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    for (int i = 0; i < 4; i++) {
        glDeleteFramebuffers(1, &fb[i]);
        if (tex[i] != tex[1]) glDeleteTextures(1, &tex[i]);
    }
    glEnable(GL_BLEND);
    return tex[1];
}

// Desktop capture -> texture. The shm copy is wiped and unmapped right after the upload.
unsigned gl_upload_capture(struct gl_ctx *g, struct output *o) {
    if (o->cap_state != CAP_READY || !o->cap.data) return 0;
    GLenum ifmt = GL_RGBA8, type = GL_UNSIGNED_BYTE;
    bool bgra;
    switch (o->cap_format) {
    case WL_SHM_FORMAT_ARGB8888:
    case WL_SHM_FORMAT_XRGB8888: bgra = true; break;
    case WL_SHM_FORMAT_ABGR8888:
    case WL_SHM_FORMAT_XBGR8888: bgra = false; break;
    case WL_SHM_FORMAT_ARGB2101010:
    case WL_SHM_FORMAT_XRGB2101010: bgra = true; ifmt = GL_RGB10_A2; type = GL_UNSIGNED_INT_2_10_10_10_REV; break;
    case WL_SHM_FORMAT_ABGR2101010:
    case WL_SHM_FORMAT_XBGR2101010: bgra = false; ifmt = GL_RGB10_A2; type = GL_UNSIGNED_INT_2_10_10_10_REV; break;
    default:
        LOGW("capture of %s: unsupported format 0x%x", o->name, o->cap_format);
        shm_buffer_destroy(&o->cap);
        o->cap_state = CAP_FAILED;
        return 0;
    }
    eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, g->ctx);
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, o->cap.stride / 4);
    glTexImage2D(GL_TEXTURE_2D, 0, ifmt, o->cap.w, o->cap.h, 0, GL_RGBA, type, o->cap.data);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    o->cap_tex = tex;
    o->cap_format = bgra ? 1u : 0u;  // from here on: 1 = swizzle needed
    int cw = o->cap.w, ch = o->cap.h;
    shm_buffer_destroy(&o->cap);
    if (o->L->cfg.style == STYLE_GLASS && o->L->cfg.send == SEND_FULL) o->cap_blur_tex = gl_blur_capture(g, o, cw, ch);
    return tex;
}

// ------------------------------------------------------------------------------------------ drawing
struct dctx {
    struct gl_ctx *g;
    float vw, vh;
    float zx, zy, zs;
    float ox, oy;   // CRT overscan: the frame is drawn at (ox, oy) in a target (vw + 2 ox) x (vh + 2 oy)
};

static void use(struct dctx *d, struct prog *p) {
    glUseProgram(p->id);
    if (p->view >= 0) glUniform2f(p->view, d->vw, d->vh);
    if (p->zoom >= 0) glUniform3f(p->zoom, d->zx, d->zy, d->zs);
    if (p->os >= 0) glUniform2f(p->os, d->ox, d->oy);
    if (p->tex >= 0) glUniform1i(p->tex, 0);
}

static void quad(struct prog *p, float x, float y, float w, float h) {
    glUniform4f(p->rect, x, y, w, h);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

static void draw_sprite(struct dctx *d, const struct sprite *s, float dx, float dy, float alpha) {
    if (!s->tex || alpha <= 0.002f) return;
    struct prog *p = &d->g->p[P_SPRITE];
    use(d, p);
    glUniform1f(p->alpha, alpha);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->tex);
    quad(p, s->x + dx, s->y + dy, (float)s->w, (float)s->h);
}

// CRT curvature: the barrel shows the frame's point FS_POST(c) at screen point c, pulling things near the
// edges outward (a top-edge item could leave the glass). For the items that sit on the edge (the padlock,
// the status row), draw them where the barrel will bring them back to their flat place: the offset from c
// to the point the tube shows there. Zero without curvature (d->ox == 0: no overscanned target).
static void tube_shift(const struct locker *L, const struct dctx *d, float x, float y, float w, float h, float *dx, float *dy) {
    *dx = *dy = 0.f;
    float curv = L->cfg.crt_fx[CRT_CURVATURE];
    if ((d->ox <= 0.f && d->oy <= 0.f) || curv <= 0.f) return;
    float k = curv * 0.10f, asp = d->vw / d->vh;
    float cx = (x + w / 2) / d->vw - 0.5f, cy = (y + h / 2) / d->vh - 0.5f;
    float r2 = cx * cx * asp * asp + cy * cy, g = (1.f + k * r2) / (1.f + k * 0.45f);
    *dx = cx * (g - 1.f) * d->vw;
    *dy = cy * (g - 1.f) * d->vh;
}

static void draw_edge_sprite(const struct locker *L, struct dctx *d, const struct sprite *s, float alpha) {
    float dx, dy;
    tube_shift(L, d, s->x, s->y, (float)s->w, (float)s->h, &dx, &dy);
    draw_sprite(d, s, dx, dy, alpha);
}

static void glow_color(const struct config *cfg, float out[3]) {
    float base[3] = {0.62f, 0.80f, 1.0f};
    if (cfg->motif == MOTIF_FLAME) {
        base[0] = 1.0f;
        base[1] = 0.62f;
        base[2] = 0.30f;
    }
    out[0] = mixf(base[0], cfg->pal.accent.r, 0.25f);
    out[1] = mixf(base[1], cfg->pal.accent.g, 0.25f);
    out[2] = mixf(base[2], cfg->pal.accent.b, 0.25f);
}

static void set_rainbow(struct prog *p, const struct palette *pal) {
    float rb[24];
    for (int i = 0; i < 8; i++) {
        const rgba *c = &pal->rainbow[i < pal->n_rainbow ? i : 0];
        rb[i * 3] = c->r;
        rb[i * 3 + 1] = c->g;
        rb[i * 3 + 2] = c->b;
    }
    glUniform3fv(p->rb, 8, rb);
    glUniform1i(p->nrb, pal->n_rainbow > 0 ? pal->n_rainbow : 1);
}

// Neon glass slider / field (FS_SLIDER). mode 0 = slider with handle, 1 = the password field.
static void draw_neon(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, int mode, float alpha, float dx, float dy) {
    if (alpha <= 0.002f || !o->spr) return;
    const struct layout *ly = &o->spr->lay;
    float u = ly->u * ly->s;
    struct prog *p = &d->g->p[P_SLIDER];
    use(d, p);
    float bx = ly->track[0] + dx, by = ly->track[1] + dy, bw = ly->track[2], bh = ly->track[3];
    glUniform4f(p->box, bx, by, bw, bh);
    glUniform1f(p->ch, bh * 0.30f);
    glUniform1f(p->px, ly->s);
    glUniform1i(p->mode, mode);
    glUniform4f(p->knob, ly->knob[0] + f->knob_px, ly->knob[1], ly->knob[2], ly->knob[3]);
    glUniform1f(p->fill, f->fill);
    glUniform1f(p->headpx, mode == 0 ? f->head_px : -1e9f);
    glUniform1f(p->bandpx, f->band_px > 0 ? f->band_px : 1.f);
    glUniform1f(p->amount, f->shimmer_amount);
    glUniform1f(p->snap, mode == 0 ? f->snap : -1.f);
    glUniform1f(p->spark, f->spark);
    glUniform1f(p->time, (float)f->now);
    glUniform1f(p->alpha, alpha);
    glUniform3f(p->acc, L->cfg.pal.accent.r, L->cfg.pal.accent.g, L->cfg.pal.accent.b);
    set_rainbow(p, &L->cfg.pal);
    float m = 40 * u;  // room for the glow and sparks
    if (mode == 0 && f->snap >= 0) m = fmaxf(m, bh * 2.6f);  // ...and for the snap ring
    quad(p, bx - m, by - m, bw + 2 * m, bh + 2 * m);
}

// Success: a sweep of light along the password row, or the full track after a swipe. It leads into the unlock.
static void draw_success_sweep(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, const float box[4], float cy,
                               float alpha) {
    double t0 = L->ui.gems.fuse_t0;
    float k = t0 > 0 ? (float)((f->now - t0) / GEM_FUSE_LEN) : -1.f;
    if (k < 0 || k >= 1 || alpha <= 0.002f || L->cfg.send == SEND_LOCKED_IN) return;
    float u = o->spr->lay.u * o->spr->lay.s;
    const rgba *c = &L->cfg.pal.accent;
    struct prog *p = &d->g->p[P_GEM];
    use(d, p);
    glUniform3f(p->col, c->r, c->g, c->b);
    glUniform2f(p->c, box[0] + box[2] * (k * 1.15f - 0.05f), cy);
    glUniform1f(p->r, box[3] * 0.5f);
    glUniform1i(p->fx, 5);
    glUniform1i(p->dark, 0);
    glUniform1f(p->k, k);
    glUniform1f(p->alpha, alpha);
    quad(p, box[0] - 40 * u, box[1] - 30 * u, box[2] + 80 * u, box[3] + 60 * u);
}

// Password glyphs, live: ghosts (leaving) behind, then the row, then the success sweep. See gems.h.
static void draw_gems(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, float alpha) {
    struct ui *ui = &L->ui;
    const struct gemrow *r = &ui->gems;
    if ((!r->n && !r->ngh) || alpha <= 0.002f || !o->spr) return;
    const struct layout *ly = &o->spr->lay;
    const struct config *cfg = &L->cfg;
    float x0, step, rad;
    ui_gem_geometry(ly, cfg, &x0, &step, &rad);
    int shape = cfg->dots == DOTS_DOTS ? GEM_DOT : cfg->dots == DOTS_DIAMONDS ? GEM_DIAMOND : GEM_HEX;
    bool dark = cfg->dots == DOTS_DOTS && cfg->style != STYLE_GLASS && cfg->slider == SLIDER_CLASSIC;
    bool still = cfg->send == SEND_LOCKED_IN;  // no motion at all: glyphs simply appear
    float cy = ly->field[1] + ly->field[3] / 2 + f->pw_dy;
    float u = ly->u * ly->s;
    // hide glyphs under the caps-lock badge
    float xmax = ly->field[0] + ly->field[2] - 18 * u;
    double now = f->now;
    struct prog *p = &d->g->p[P_GEM];
    use(d, p);
    glUniform1f(p->r, rad);
    glUniform1i(p->shape, shape);
    glUniform1i(p->dark, dark ? 1 : 0);
    glUniform1f(p->alpha, alpha);
    const struct palette *pal = &cfg->pal;
    int nrb = pal->n_rainbow > 0 ? pal->n_rainbow : 1;
    float span = rad * 5.5f;
#define GEMQUAD(cx, cyy) quad(p, (cx) - span, (cyy) - span, span * 2, span * 2)
    for (int i = 0; i < r->ngh; i++) {
        const struct ghost *g = &r->gh[i];
        float k = (float)((now - g->t0) / gems_fx_len(g->fx));
        if (k < 0 || k >= 1 || still) continue;
        float cx = x0 + g->slot * step + f->shake_dx;
        if (cx > xmax) continue;
        const rgba *c = &pal->rainbow[g->color % nrb];
        glUniform3f(p->col, c->r, c->g, c->b);
        glUniform2f(p->c, cx, cy);
        glUniform1i(p->fx, g->fx);
        glUniform1f(p->k, k);
        glUniform1f(p->seed, g->seed);
        glUniform1f(p->scale, 1.f);
        glUniform1f(p->flash, 0.f);
        glUniform1f(p->glow, GEM_GLOW_REST);
        GEMQUAD(cx, cy);
    }
    float fk = r->fuse_t0 > 0 ? (float)((now - r->fuse_t0) / GEM_FUSE_LEN) : -1.f;
    for (int i = 0; i < r->n; i++) {
        float cx = x0 + i * step + f->shake_dx;
        if (cx > xmax) continue;
        float t = (float)(now - r->g[i].born);
        float scale = still ? 1.f : gems_spring(t);
        float flash = still || dark ? 0.f : expf(-t / GEM_FLASH_TAU);
        float glow = GEM_GLOW_REST + 0.85f * expf(-t / GEM_GLOW_TAU);
        if (ui->authenticating && !still) glow += 0.35f * (0.5f + 0.5f * sinf((float)(now - ui->msg_t0) * 6.5f - i * 0.7f));
        const rgba *c = &pal->rainbow[r->g[i].color % nrb];
        if (shape == GEM_DOT) glUniform3f(p->col, 1, 1, 1);  // classic dots stay white (glass) / dark (crt)
        else glUniform3f(p->col, c->r, c->g, c->b);
        glUniform2f(p->c, cx, cy);
        glUniform1f(p->scale, scale);
        glUniform1f(p->flash, flash);
        glUniform1f(p->glow, glow);
        glUniform1f(p->seed, (float)(i * 0.618));
        if (fk >= 0) {
            // the sweep reaches each gem in turn; it flares white and squashes into the light
            float pos = (cx - ly->field[0]) / ly->field[2];
            float kk = clampf((fk * 1.35f - pos * 0.6f) / 0.75f, 0, 1);
            glUniform1i(p->fx, kk > 0 ? GFX_FUSE : GFX_ALIVE);
            glUniform1f(p->k, kk);
            glUniform1f(p->flash, kk > 0 ? fmaxf(flash, 0.6f * (1 - kk)) : flash);
        } else {
            glUniform1i(p->fx, GFX_ALIVE);
            glUniform1f(p->k, 0.f);
        }
        GEMQUAD(cx, cy);
    }
    if (!dark && !still) draw_success_sweep(L, o, f, d, ly->field, cy, alpha);
#undef GEMQUAD
}

// ------------------------------------------------------------------------------------------ the neon HUD
static void draw_bands(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, float a) {
    const struct layout *ly = &o->spr->lay;
    const struct config *c = &L->cfg;
    if (!ly->hud || (c->bands != BANDS_SCANLINES && c->bands != BANDS_GLASS)) return;
    struct prog *p = &d->g->p[P_BAND];
    use(d, p);
    glUniform1i(p->mode, c->bands == BANDS_GLASS ? 1 : 0);
    glUniform1f(p->time, (float)fmod(f->now, 3600.0));
    glUniform1f(p->px, ly->s);
    glUniform1f(p->alpha, a);
    glUniform1f(p->amount, f->band_drift);
    glUniform3f(p->acc, c->pal.accent.r, c->pal.accent.g, c->pal.accent.b);
    set_rainbow(p, &c->pal);
    float m = 90 * ly->u * ly->s;  // room for the edge glow (it is below 1/255 there)
    float ox = d->ox, oy = d->oy;  // CRT overscan: the bands and their neon lines run on past the frame
    glUniform1f(p->top, 1.f);
    glUniform4f(p->geo, ly->top_hs, ly->top_ht, ly->top_x0, ly->top_x1);
    quad(p, -ox, -oy, d->vw + 2 * ox, ly->top_ht + m + oy);
    glUniform1f(p->top, 0.f);
    glUniform4f(p->geo, ly->bot_hs, ly->bot_ht, ly->bot_x0, ly->bot_x1);
    quad(p, -ox, d->vh - ly->bot_ht - m, d->vw + 2 * ox, ly->bot_ht + m + oy);
}

static void draw_emblem(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, float a) {
    struct output_sprites *sp = o->spr;
    const struct sprite *s = &sp->s[SPR_EMBLEM];
    if (!s->tex || a <= 0.002f) return;
    float dx, dy;   // the padlock sits on the top edge: keep it on the glass under curvature
    tube_shift(L, d, s->x, s->y, (float)s->w, (float)s->h, &dx, &dy);
    if (!sp->emblem_holo) {
        draw_sprite(d, s, dx, dy, a);
        return;
    }
    struct prog *p = &d->g->p[P_EMBLEM];
    use(d, p);
    glUniform1f(p->alpha, a);
    glUniform1f(p->time, (float)fmod(f->now, 3600.0));
    glUniform2f(p->c, f->emblem_phase[0], f->emblem_phase[1]);
    set_rainbow(p, &L->cfg.pal);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->tex);
    quad(p, s->x + dx, s->y + dy, (float)s->w, (float)s->h);
}

// The arrival glint's light over its facet (ui.c build_glint drew the facet itself): only while it runs.
static void draw_glint(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, float a) {
    const struct layout *ly = &o->spr->lay;
    if (f->glint_k < 0 || ly->glint[2] <= 0 || a <= 0.002f) return;
    const struct config *c = &L->cfg;
    float u = ly->u * ly->s;
    bool urgent = c->notify_glint == NG_URGENT && L->ui.glint.urgent;
    float second = urgent ? ly->glint[3] + 4 * u : 0.f;
    float gx, gy;   // beside the count on the top edge: follows it under curvature
    tube_shift(L, d, ly->glint[0], ly->glint[1], ly->glint[2] + second, ly->glint[2], &gx, &gy);
    struct prog *p = &d->g->p[P_GLINT];
    use(d, p);
    glUniform4f(p->geo, ly->glint[0] + gx, ly->glint[1] + gy, ly->glint[2], ly->glint[3]);
    glUniform1f(p->t, f->glint_k);
    glUniform1i(p->mode, f->glint_discrete ? 1 : 0);
    glUniform1f(p->px, ly->s);
    glUniform1f(p->alpha, a);
    glUniform3f(p->acc, c->pal.accent.r, c->pal.accent.g, c->pal.accent.b);
    glUniform1f(p->k, second);
    glUniform3f(p->col, c->pal.bad.r, c->pal.bad.g, c->pal.bad.b);
    float m = 9 * 4.5f * ly->s;   // room for the glow: 9 decay lengths (FS_GLINT), exp(-9) is far below 1/255
    quad(p, ly->glint[0] + gx - m, ly->glint[1] + gy - m, ly->glint[2] + ly->glint[3] + second + 2 * m, ly->glint[2] + 2 * m);
}

// The neon / glitch clock: the glyphs the locker picked for this frame, from the atlas, laid out by
// advance and centered in the clock box (AM/PM after them).
static void draw_slide_word(struct dctx *d, struct output_sprites *sp, const struct config *cfg, bool post,
                            float time, float alpha) {
    const struct sprite *clean = &sp->s[SPR_WORD_CLEAN];
    const struct sprite *w = sp->s[SPR_WORD_MARKED].tex ? &sp->s[SPR_WORD_MARKED] : clean;
    const struct palette *pal = &cfg->pal;
    struct prog *p = &d->g->p[P_SLIDE_WORD];
    use(d, p);
    glUniform1f(p->alpha, alpha);
    glUniform1f(p->time, time);
    glUniform4f(p->fx, post ? cfg->crt_fx[CRT_CURVATURE] : 0, post ? cfg->crt_fx[CRT_ABERRATION] : 0,
                post ? cfg->crt_fx[CRT_SCANLINES] : 0, post ? cfg->crt_fx[CRT_VIGNETTE] : 0);
    glUniform1f(p->px, sp->lay.s);
    glUniform1f(p->scale, sp->lay.u * sp->lay.s);
    glUniform3f(p->acc, pal->accent.r, pal->accent.g, pal->accent.b);
    glUniform3f(p->glow, pal->accent2.r, pal->accent2.g, pal->accent2.b);
    glUniform1i(p->tex2, 1);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, clean->tex);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, w->tex);
    quad(p, w->x, w->y, w->w, w->h);
}

static void draw_clock(struct locker *L, struct output *o, const struct frame *f, struct dctx *d, float a) {
    struct output_sprites *sp = o->spr;
    const struct clock_atlas *at = &sp->atlas;
    const struct sprite *tex = &sp->s[SPR_ATLAS];
    if (!at->ok || !tex->tex || f->clk_n <= 0 || a <= 0.002f) return;
    const struct layout *ly = &sp->lay;
    float total = 0;
    for (int i = 0; i < f->clk_n; i++) total += f->clk_idx[i] >= 0 ? at->adv[(int)f->clk_idx[i]] : at->adv[0] * 0.5f;
    const struct sprite *ap = &sp->s[SPR_AMPM];
    float extra = ap->tex ? ap->w * 0.9f : 0;
    float x = ly->clock[0] + ly->clock[2] / 2 - (total + extra) / 2;
    float ytop = ly->clock[1] + ly->clock[3] / 2 - at->cell_h / 2;
    struct prog *p = &d->g->p[P_CLOCK];
    use(d, p);
    glUniform1f(p->alpha, a);
    glUniform1f(p->time, (float)fmod(f->now, 3600.0));
    glUniform1f(p->px, ly->s);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex->tex);
    const struct palette *pal = &L->cfg.pal;
    int nrb = pal->n_rainbow > 0 ? pal->n_rainbow : 1;
    for (int i = 0; i < f->clk_n; i++) {
        int gi = f->clk_idx[i];
        if (gi < 0) {
            x += at->adv[0] * 0.5f;
            continue;
        }
        // the glow walks through the deck colors across the clock
        float hue = (f->clk_n > 1 ? (float)i / (f->clk_n - 1) : 0.5f) * (nrb - 1);
        int k = (int)floorf(hue);
        float fr = hue - k;
        const rgba *c0 = &pal->rainbow[k < nrb ? k : nrb - 1], *c1 = &pal->rainbow[k + 1 < nrb ? k + 1 : nrb - 1];
        glUniform3f(p->col, mixf(c0->r, c1->r, fr), mixf(c0->g, c1->g, fr), mixf(c0->b, c1->b, fr));
        glUniform4f(p->box, at->u0[gi], 0, at->u1[gi], 1);
        glUniform1f(p->glitch, f->clk_glitch[i]);
        glUniform1f(p->flash, f->clk_flash[i]);
        glUniform1f(p->seed, f->clk_seed + i * 0.37f);
        quad(p, x - at->pad, ytop, at->cell_w[gi], at->cell_h);
        x += at->adv[gi];
    }
    if (ap->tex) draw_sprite(d, ap, roundf(x + ap->w * 0.1f) - ap->x, roundf(ly->clock[1] + ly->clock[3] * 0.62f) - ap->y, a);
}

static void draw_scene(struct locker *L, struct output *o, const struct frame *f, struct dctx *d) {
    struct output_sprites *sp = o->spr;
    float a = f->scene_alpha;
    if (a <= 0.002f || !sp || (!o->main && L->cfg.others == OTHERS_BLANK)) return;
    d->zs = f->scene_zoom > 0 ? f->scene_zoom : 1.f;
    if (o->scn.def && o->scn.have_frame && !o->scn.failed) {
        // a live (or frozen) background scene, upscaled with grain at output resolution
        struct prog *p = &d->g->p[P_SCENEBG];
        use(d, p);
        glUniform1f(p->alpha, a);
        int mx, my;   // the scene was rendered with the CRT overscan margin (scene_render)
        crt_overscan(&L->cfg, o->pw, o->ph, &mx, &my);
        float sc = o->scn.w > 0 ? (float)o->scn.w / (o->pw + 2 * mx) : 1.f;
        glUniform1f(p->k, (1.6f + 5.0f * fmaxf(0.f, 1.f - sc)) / 255.f);
        glUniform1f(p->seed, o->scn.frozen ? 0.f : (float)fmod(f->now * 61.0, 997.0));
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, o->scn.tex);
        quad(p, (float)-mx, (float)-my, d->vw + 2 * mx, d->vh + 2 * my);
    } else if (o->bg_tex) {
        struct prog *p = &d->g->p[P_SPRITE];
        use(d, p);
        glUniform1f(p->alpha, a);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, o->bg_tex);
        quad(p, (float)-o->bg_mx, (float)-o->bg_my, d->vw + 2 * o->bg_mx, d->vh + 2 * o->bg_my);
    }
    struct sprite *s = sp->s;
    if (!sp->clock_only) {
        draw_sprite(d, &s[SPR_TOP_BAND], 0, 0, a);
        draw_sprite(d, &s[SPR_BOT_BAND], 0, 0, a);
        draw_bands(L, o, f, d, a);
    }
    if (!sp->clock_only && !f->plate) {
        draw_emblem(L, o, f, d, a);
        draw_edge_sprite(L, d, &s[SPR_STATUS_L], a);
        draw_edge_sprite(L, d, &s[SPR_STATUS_C], a);
        draw_edge_sprite(L, d, &s[SPR_STATUS_R], a);
        draw_edge_sprite(L, d, &s[SPR_NOTIF], a);
        draw_edge_sprite(L, d, &s[SPR_GLINT], a);
        draw_glint(L, o, f, d, a);
        float ma = a * f->media_alpha;
        draw_sprite(d, &s[SPR_ART], 0, 0, ma);
        draw_sprite(d, &s[SPR_TITLE], 0, 0, ma);
        draw_sprite(d, &s[SPR_ARTIST], 0, 0, ma);
        if (f->btn_glow_i >= 0 && f->btn_glow_i < 3 && s[SPR_BTN_HALO].tex && f->btn_glow > 0.01f) {   // white-hot hover / press
            const float *b = o->spr->lay.btn[f->btn_glow_i];
            struct sprite *h = &s[SPR_BTN_HALO];
            draw_sprite(d, h, b[0] + b[2] / 2 - h->w / 2.f - h->x, b[1] + b[3] / 2 - h->h / 2.f - h->y, ma * f->btn_glow);
        }
        for (int i = 0; i < 3; i++) draw_sprite(d, &s[SPR_BTN_PREV + i], 0, 0, ma * f->btn_alpha[i]);
    }
    if (!f->plate) {
        draw_sprite(d, &s[SPR_CLOCK], 0, 0, a);
        draw_clock(L, o, f, d, a);
        draw_sprite(d, &s[SPR_DATE], 0, 0, a);
    }
    if (!sp->clock_only) {
        float sa = a * f->slider_alpha;
        bool word = f->word_time >= 0 && s[SPR_WORD_CLEAN].tex;
        bool neon = L->cfg.slider == SLIDER_NEON;
        if (sa > 0.002f && neon) {
            draw_neon(L, o, f, d, 0, sa, 0, 0);
            if (word && !f->defer_word) draw_slide_word(d, sp, &L->cfg, false, f->word_time, sa * f->slider_text_alpha);
            const struct sprite *t = &s[word ? SPR_SLIDE_SUFFIX : SPR_SLIDER_TEXT];
            float ta = sa * f->slider_text_alpha;
            if (t->tex && ta > 0.002f) {
                struct prog *p = &d->g->p[P_SHIMMER];
                use(d, p);
                glUniform1f(p->alpha, ta);
                glUniform1f(p->time, f->shimmer_time);
                glUniform1f(p->amount, f->shimmer_amount);
                glUniform4f(p->rect, t->x, t->y, (float)t->w, (float)t->h);
                glUniform4f(p->base, 1, 1, 1, 0.66f);
                glUniform1f(p->engrave, 0.f);
                glUniform1f(p->headpx, f->head_px);
                glUniform1f(p->bandpx, f->band_px > 0 ? f->band_px * 0.8f : 1.f);
                set_rainbow(p, &L->cfg.pal);
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, t->tex);
                quad(p, t->x, t->y, (float)t->w, (float)t->h);
            }
        } else if (sa > 0.002f) {
            draw_sprite(d, &s[SPR_TRACK], 0, 0, sa);
            if (word && !f->defer_word) draw_slide_word(d, sp, &L->cfg, false, f->word_time, sa * f->slider_text_alpha);
            const struct sprite *t = &s[word ? SPR_SLIDE_SUFFIX : SPR_SLIDER_TEXT];
            float ta = sa * f->slider_text_alpha;
            if (t->tex && ta > 0.002f) {
                struct prog *p = &d->g->p[P_SHIMMER];
                use(d, p);
                glUniform1f(p->alpha, ta);
                glUniform1f(p->time, f->shimmer_time);
                glUniform1f(p->amount, f->shimmer_amount);
                glUniform4f(p->rect, t->x, t->y, (float)t->w, (float)t->h);
                bool glass = L->cfg.style == STYLE_GLASS;
                if (glass) glUniform4f(p->base, 1, 1, 1, 0.62f);
                else glUniform4f(p->base, 0.62f, 0.63f, 0.66f, 0.92f);
                glUniform1f(p->engrave, glass ? 0.f : 1.6f * sp->lay.u * sp->lay.s / (float)t->h);
                glUniform1f(p->headpx, -1e9f);
                float rb[24];
                const struct palette *pal = &L->cfg.pal;
                for (int i = 0; i < 8; i++) {
                    const rgba *c = &pal->rainbow[i < pal->n_rainbow ? i : 0];
                    rb[i * 3] = c->r;
                    rb[i * 3 + 1] = c->g;
                    rb[i * 3 + 2] = c->b;
                }
                glUniform3fv(p->rb, 8, rb);
                glUniform1i(p->nrb, pal->n_rainbow > 0 ? pal->n_rainbow : 1);
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, t->tex);
                quad(p, t->x, t->y, (float)t->w, (float)t->h);
            }
            draw_sprite(d, &s[SPR_KNOB], f->knob_px, 0, sa);
        }
        if (L->ui.mode == UM_SLIDE && !f->plate)
            draw_success_sweep(L, o, f, d, sp->lay.track, sp->lay.track[1] + sp->lay.track[3] / 2, sa);
        float pa = a * f->pw_alpha;
        if (pa > 0.002f) {
            if (neon) draw_neon(L, o, f, d, 1, pa, f->shake_dx, f->pw_dy);
            else draw_sprite(d, &s[SPR_FIELD], f->shake_dx, f->pw_dy, pa);
        }
        if (pa > 0.002f && !f->plate) {
            draw_sprite(d, &s[SPR_DOTS], f->shake_dx, f->pw_dy, pa * f->dots_alpha);
            draw_gems(L, o, f, d, pa);
            draw_sprite(d, &s[SPR_LAYOUT], 0, f->pw_dy, pa);
            if (f->caps_line) draw_sprite(d, &s[SPR_CAPS], 0, f->pw_dy, pa);
            else draw_sprite(d, &s[SPR_HINT], 0, f->pw_dy, pa);
        }
        if (!f->plate) draw_sprite(d, &s[SPR_MESSAGE], 0, 0, a * f->msg_alpha);
    }
    draw_sprite(d, &s[SPR_BANNER], 0, 0, a);
    d->zs = 1.f;
}

static const int *g_scissor;  // set by gl_draw_scissored for the duration of one gl_draw
static int g_os[2];           // set by gl_draw_final: draw into an overscanned target (CRT curvature)

void gl_draw_scissored(struct locker *L, struct output *o, const struct frame *f, int fbw, int fbh, const int sc[4]) {
    g_scissor = sc;
    gl_draw(L, o, f, fbw, fbh);
    g_scissor = NULL;
    glDisable(GL_SCISSOR_TEST);
}

// Just the background scene, composited at output size into the bound framebuffer (render-test, previews).
void gl_draw_scene_only(struct locker *L, struct output *o, double now, int fbw, int fbh) {
    struct gl_ctx *g = L->gl;
    struct dctx d = {g, (float)fbw, (float)fbh, fbw / 2.f, fbh / 2.f, 1.f, 0.f, 0.f};
    glViewport(0, 0, fbw, fbh);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_BLEND);
    glBindVertexArray(g->vao);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    if (!o->scn.have_frame) return;
    struct prog *p = &g->p[P_SCENEBG];
    use(&d, p);
    glUniform1f(p->alpha, 1.f);
    int mx, my;
    crt_overscan(&L->cfg, o->pw, o->ph, &mx, &my);
    float sc = o->scn.w > 0 ? (float)o->scn.w / (fbw + 2 * mx) : 1.f;
    glUniform1f(p->k, (1.6f + 5.0f * fmaxf(0.f, 1.f - sc)) / 255.f);
    glUniform1f(p->seed, (float)fmod(now * 61.0, 997.0));
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, o->scn.tex);
    quad(p, (float)-mx, (float)-my, d.vw + 2 * mx, d.vh + 2 * my);
}

void gl_draw(struct locker *L, struct output *o, const struct frame *f, int fbw, int fbh) {
    struct gl_ctx *g = L->gl;
    struct dctx d = {g, (float)fbw, (float)fbh, fbw / 2.f, fbh / 2.f, 1.f, (float)g_os[0], (float)g_os[1]};
    glViewport(0, 0, fbw + 2 * g_os[0], fbh + 2 * g_os[1]);
    if (g_scissor) {
        glEnable(GL_SCISSOR_TEST);
        glScissor(g_scissor[0] + g_os[0], fbh + g_os[1] - g_scissor[1] - g_scissor[3], g_scissor[2], g_scissor[3]);  // GL: bottom-left origin
    } else glDisable(GL_SCISSOR_TEST);
    glBindVertexArray(g->vao);
    bool overlay = f->kind == FK_CRT_ON || f->kind == FK_GLASS_OUT;
    glClearColor(0, 0, 0, overlay && f->kind == FK_GLASS_OUT ? 0 : 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    float glow[3];
    glow_color(&L->cfg, glow);
    float pxs = (float)(o->scale > 0 ? o->scale : 1.0);
    GLuint cap = o->cap_tex ? o->cap_tex : g->black_tex;
    int bgra = o->cap_tex ? (int)o->cap_format : 0;
    int yinv = o->cap_tex && o->cap_yinvert ? 1 : 0;
    switch (f->kind) {
    case FK_CRT_OFF: {
        struct prog *p = &g->p[P_CRT_OFF];
        use(&d, p);
        glUniform1f(p->t, f->t);
        glUniform1f(p->px, pxs);
        glUniform3f(p->glow, glow[0], glow[1], glow[2]);
        glUniform1i(p->motif, (int)L->cfg.motif);
        glUniform1i(p->bgra, bgra);
        glUniform1i(p->yinv, yinv);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, cap);
        glDisable(GL_BLEND);
        quad(p, 0, 0, d.vw, d.vh);
        glEnable(GL_BLEND);
        break;
    }
    case FK_FROST:
    case FK_XFADE: {
        if (!o->cap_tex) break;
        struct prog *p = &g->p[f->kind == FK_FROST ? P_FROST : P_CAPTURE];
        use(&d, p);
        if (f->kind == FK_FROST) {
            glUniform1f(p->k, f->k);
            glUniform1i(p->tex2, 1);
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(GL_TEXTURE_2D, o->cap_blur_tex ? o->cap_blur_tex : cap);
        } else glUniform1f(p->alpha, 1.f);
        glUniform1i(p->bgra, bgra);
        glUniform1i(p->yinv, yinv);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, cap);
        glDisable(GL_BLEND);
        quad(p, 0, 0, d.vw, d.vh);
        glEnable(GL_BLEND);
        break;
    }
    case FK_CRT_ON: {
        struct prog *p = &g->p[P_CRT_ON];
        use(&d, p);
        glUniform1f(p->t, f->t);
        glUniform1f(p->px, pxs);
        glUniform3f(p->glow, glow[0], glow[1], glow[2]);
        glDisable(GL_BLEND);
        quad(p, 0, 0, d.vw, d.vh);
        glEnable(GL_BLEND);
        break;
    }
    default:
        break;
    }
    if (f->kind != FK_CRT_ON && f->kind != FK_BLACK) draw_scene(L, o, f, &d);
    if (f->lockout_notice && !f->plate && o->spr)
        draw_sprite(&d, &o->spr->s[SPR_MESSAGE], 0, 0, 1);
    if (f->success_alpha > 0.002f && o->spr && o->spr->s[SPR_SUCCESS].tex) {   // [text] success, over the warm-up
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        draw_sprite(&d, &o->spr->s[SPR_SUCCESS], 0, 0, f->success_alpha);
    }
}

// Render a frame offscreen and read it back into an shm buffer (premultiplied ARGB8888, top-down). Used
// for the unlock overlay's first frame: the compositor latches shm buffers at once, even on a surface it is
// not drawing yet, while a fresh GPU buffer is only picked up once it is shown.
bool gl_render_to_shm(struct locker *L, struct output *o, const struct frame *f, struct shm_buffer *dst) {
    struct gl_ctx *g = L->gl;
    if (!dst->data || dst->w < 1 || dst->h < 1) return false;
    if (!eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, g->ctx)) return false;
    gl_upload_sprites(g, o);
    gl_upload_background(g, o);
    GLuint tex, fb;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, dst->w, dst->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    bool ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    if (ok) {
        gl_draw(L, o, f, dst->w, dst->h);
        uint8_t *px = malloc((size_t)dst->w * dst->h * 4);
        ok = px != NULL;
        if (px) {
            glReadPixels(0, 0, dst->w, dst->h, GL_RGBA, GL_UNSIGNED_BYTE, px);
            for (int y = 0; y < dst->h; y++) {
                const uint8_t *in = px + (size_t)(dst->h - 1 - y) * dst->w * 4;
                uint32_t *row = (uint32_t *)((uint8_t *)dst->data + (size_t)y * dst->stride);
                for (int x = 0; x < dst->w; x++) {
                    const uint8_t *p = in + x * 4;
                    row[x] = (uint32_t)p[3] << 24 | (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
                }
            }
            free(px);
        }
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fb);
    glDeleteTextures(1, &tex);
    return ok;
}

// ------------------------------------------------------------------------------------------ surfaces
static bool ensure_window(struct gl_ctx *g, struct wl_surface *surf, struct wl_egl_window **win, void **esurf, int pw, int ph) {
    if (!*win) {
        *win = wl_egl_window_create(surf, pw, ph);
        if (!*win) return false;
        *esurf = eglCreateWindowSurface(g->dpy, g->cfg, (EGLNativeWindowType)*win, NULL);
        if (*esurf == EGL_NO_SURFACE) {
            LOGE("gl: eglCreateWindowSurface failed (0x%x)", eglGetError());
            wl_egl_window_destroy(*win);
            *win = NULL;
            return false;
        }
    } else {
        int cw, ch;
        wl_egl_window_get_attached_size(*win, &cw, &ch);
        if (cw != pw || ch != ph) wl_egl_window_resize(*win, pw, ph, 0, 0);
    }
    return true;
}

bool gl_output_surface(struct gl_ctx *g, struct output *o) {
    if (!o->surface || !o->configured) return false;
    o->pw = (int)lround(o->lw * o->scale);
    o->ph = (int)lround(o->lh * o->scale);
    if (o->pw < 1 || o->ph < 1) return false;
    return ensure_window(g, o->surface, &o->egl_window, &o->egl_surface, o->pw, o->ph);
}

bool gl_overlay_surface(struct gl_ctx *g, struct output *o) {
    if (!o->ov_surface || !o->ov_configured) return false;
    double s = o->scale > 0 ? o->scale : 1;
    int pw = (int)lround(o->ov_lw * s), ph = (int)lround(o->ov_lh * s);
    if (pw < 1 || ph < 1) return false;
    return ensure_window(g, o->ov_surface, &o->ov_egl_window, &o->ov_egl_surface, pw, ph);
}

void gl_output_release(struct gl_ctx *g, struct output *o) {
    if (o->egl_surface) {
        eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, g->ctx);
        eglDestroySurface(g->dpy, o->egl_surface);
    }
    if (o->egl_window) wl_egl_window_destroy(o->egl_window);
    o->egl_surface = NULL;
    o->egl_window = NULL;
}

void gl_overlay_release(struct gl_ctx *g, struct output *o) {
    if (o->ov_egl_surface) {
        eglMakeCurrent(g->dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, g->ctx);
        eglDestroySurface(g->dpy, o->ov_egl_surface);
    }
    if (o->ov_egl_window) wl_egl_window_destroy(o->ov_egl_window);
    o->ov_egl_surface = NULL;
    o->ov_egl_window = NULL;
}

// ------------------------------------------------------------------------------------------ CRT post stack
// the CRT post stack runs on the hero output only (the one with the full lock screen); companions are plain
static bool post_active(const struct locker *L, const struct output *o, const struct frame *f) {
    const struct config *c = &L->cfg;
    return c->crt != CRT_OFF && f->kind == FK_SCENE && c->style != STYLE_PLAIN && c->send != SEND_LOCKED_IN && !c->bailed && !c->safe &&
           o->main && (!L->hero_hint || L->hero_hint == o || L->preview);
}

static bool ensure_post(struct output *o, int pw, int ph) {
    if (o->post_fbo && o->post_w == pw && o->post_h == ph) return true;
    if (!o->post_tex) glGenTextures(1, &o->post_tex);
    glBindTexture(GL_TEXTURE_2D, o->post_tex);
    int levels = 1;
    for (int m = pw > ph ? pw : ph; m > 1; m >>= 1) levels++;
    if (levels > 7) levels = 7;  // bloom reads levels 4-6
    if (o->post_fbo) {   // immutable storage: a new size needs a new texture
        GLuint t = o->post_tex;
        glDeleteTextures(1, &t);
        glGenTextures(1, &o->post_tex);
        glBindTexture(GL_TEXTURE_2D, o->post_tex);
    }
    glTexStorage2D(GL_TEXTURE_2D, levels, GL_RGBA8, pw, ph);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, levels - 1);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    if (!o->post_fbo) glGenFramebuffers(1, &o->post_fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, o->post_fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, o->post_tex, 0);
    bool ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    if (!ok) {
        LOGW("crt post: render target %dx%d incomplete; post stack off", pw, ph);
        glDeleteFramebuffers(1, &o->post_fbo);
        glDeleteTextures(1, &o->post_tex);
        o->post_fbo = o->post_tex = 0;
        return false;
    }
    o->post_w = pw;
    o->post_h = ph;
    return true;
}

// the post target for this output: the frame plus the CRT overscan margin on every side
static bool ensure_post_os(const struct locker *L, struct output *o) {
    int mx, my;
    crt_overscan(&L->cfg, o->pw, o->ph, &mx, &my);
    return ensure_post(o, o->pw + 2 * mx, o->ph + 2 * my);
}

// a rare event: within every `slot` seconds one event of `len` seconds at a seeded random offset
static double event_start(double t, double slot, double len, float seed) {
    double k = floor(t / slot);
    return k * slot + fmod(fabs(sin((k + 1.0) * 12.9898 + seed * 78.233)) * 43758.5453, 1.0) * (slot - len);
}

double gl_crt_preview_time(const struct locker *L, double now, bool hum) {
    if (hum) return event_start(now + 19.0, 83.0, 4.5, L->scene_seed + 0.37f) + 2.25 - 19.0;
    return event_start(now, 47.0, 0.45, L->scene_seed) + 0.225;
}

static float rare_event(double t, double slot, double len, float seed, float *phase) {
    double dt = t - event_start(t, slot, len, seed);
    if (dt < 0 || dt > len) return 0.f;
    *phase = (float)(dt / len);
    return (float)sin(M_PI * dt / len);
}

void gl_draw_post(struct locker *L, struct output *o, const struct frame *f, unsigned tex, int fbw, int fbh) {
    struct gl_ctx *g = L->gl;
    struct dctx d = {g, (float)fbw, (float)fbh, fbw / 2.f, fbh / 2.f, 1.f, 0.f, 0.f};
    const struct config *c = &L->cfg;
    glViewport(0, 0, fbw, fbh);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_BLEND);
    glBindVertexArray(g->vao);
    struct prog *p = &g->p[P_POST];
    use(&d, p);
    glUniform1fv(p->fxv, CRT_NFX, c->crt_fx);
    double now = f->now;
    glUniform1f(p->time, (float)fmod(now, 3600.0));
    float kick = c->crt_kicks ? L->post_kick * (float)exp(-(now - L->post_kick_t) / 0.25) : 0.f;
    float glitch = c->crt_kicks && L->alarm_t > 0 ? (float)exp(-(now - L->alarm_t) / 0.35) * L->scene_in.alarm : 0.f;
    glUniform1f(p->kick, kick);
    glUniform1f(p->glitch, glitch > 0.01f ? glitch : 0.f);
    float ph = 0, hp = 0;
    float flick = c->crt_fx[CRT_FLICKER] > 0 ? rare_event(now, 47.0, 0.45, L->scene_seed, &ph) : 0.f;
    float hum = c->crt_fx[CRT_HUMBAR] > 0 ? rare_event(now + 19.0, 83.0, 4.5, L->scene_seed + 0.37f, &hp) : 0.f;
    glUniform1f(p->flick, flick);
    glUniform1f(p->hum, hum);
    glUniform1f(p->humpos, 1.15f - hp * 1.3f);
    // text stays clean: no aberration (and lighter scanlines) over the password field with its message and
    // subtext, or over the status row (battery, notifications)
    const struct layout *ly = o->spr ? &o->spr->lay : NULL;
    if (ly && f->lockout_notice) {
        const struct sprite *m = &o->spr->s[SPR_MESSAGE];
        glUniform4f(p->field, m->x, m->y, m->w, m->h);
    } else if (ly && f->pw_alpha > 0.05f) {
        float u = ly->u * ly->s, x0 = fminf(ly->field[0], ly->pw * 0.5f - 300 * u), x1 = fmaxf(ly->field[0] + ly->field[2], ly->pw * 0.5f + 300 * u);
        float y0 = ly->message[1] - 4 * u, y1 = ly->hint[1] + ly->hint[3];
        glUniform4f(p->field, x0 + f->shake_dx, y0 + f->pw_dy, x1 - x0, y1 - y0);
    } else glUniform4f(p->field, 0, 0, 0, 0);
    if (ly) {   // the status row, as far down as the curvature shift moves it (tube_shift; its corners most)
        struct dctx od = d;
        int mx, my;
        crt_overscan(c, o->pw, o->ph, &mx, &my);
        od.ox = (float)mx;
        od.oy = (float)my;
        float sx, sy;
        tube_shift(L, &od, 0, 0, 0, ly->status[3], &sx, &sy);
        glUniform4f(p->field2, 0, 0, (float)ly->pw, ly->status[3] + fabsf(sy));
    }
    else glUniform4f(p->field2, 0, 0, 0, 0);
    glUniform1f(p->px, (float)(o->scale > 0 ? o->scale : 1.0));
    int mx, my;
    crt_overscan(c, o->pw, o->ph, &mx, &my);
    glUniform2f(p->src_os, (float)mx, (float)my);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    quad(p, 0, 0, d.vw, d.vh);
}

// The finished frame into `target`: through the CRT post stack when it is on (then always whole).
// Returns true if the post stack drew it.
bool gl_draw_final(struct locker *L, struct output *o, const struct frame *f, unsigned target, int fbw, int fbh) {
    int mx, my;
    crt_overscan(&L->cfg, o->pw, o->ph, &mx, &my);
    if (post_active(L, o, f) && ensure_post_os(L, o)) {
        glBindFramebuffer(GL_FRAMEBUFFER, o->post_fbo);
        struct frame hud = *f;
        hud.defer_word = f->word_time >= 0 && f->kind == FK_SCENE && f->slider_alpha > .002f &&
                         f->slider_text_alpha > .002f && o->spr && o->spr->s[SPR_WORD_CLEAN].tex;
        g_os[0] = mx;
        g_os[1] = my;
        gl_draw(L, o, &hud, o->pw, o->ph);
        g_os[0] = g_os[1] = 0;
        if (L->cfg.crt_fx[CRT_BLOOM] > 0) {
            glBindTexture(GL_TEXTURE_2D, o->post_tex);
            glGenerateMipmap(GL_TEXTURE_2D);
        }
        glBindFramebuffer(GL_FRAMEBUFFER, target);
        gl_draw_post(L, o, f, o->post_tex, fbw, fbh);
        if (hud.defer_word) {
            struct dctx d = {L->gl, fbw, fbh, fbw / 2.f, fbh / 2.f, f->scene_zoom, 0.f, 0.f};
            glEnable(GL_BLEND);
            glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
            draw_slide_word(&d, o->spr, &L->cfg, true, f->word_time,
                            f->scene_alpha * f->slider_alpha * f->slider_text_alpha);
        }
        return true;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, target);
    gl_draw(L, o, f, fbw, fbh);
    return false;
}

bool gl_render_output(struct locker *L, struct output *o, const struct frame *f) {
    struct gl_ctx *g = L->gl;
    if (!gl_output_surface(g, o)) return false;
    if (!eglMakeCurrent(g->dpy, o->egl_surface, o->egl_surface, g->ctx)) return false;
    eglSwapInterval(g->dpy, 0);
    gl_upload_sprites(g, o);
    gl_upload_background(g, o);
    stage_render(L, o, f->now, f->scene_alpha);  // the background scene's frame, if one is due
    if (post_active(L, o, f) && ensure_post_os(L, o)) {
        // the CRT post stack: the frame is drawn offscreen (always whole), then through the tube
        gl_draw_final(L, o, f, 0, o->pw, o->ph);
        memmove(&o->dmg[1], &o->dmg[0], sizeof o->dmg[0] * 3);
        o->dmg[0].full = true;
        if (o->viewport) wp_viewport_set_destination(o->viewport, o->lw, o->lh);
        else wl_surface_set_buffer_scale(o->surface, (int)ceil(o->scale));
        wl_request_frame(o);
        if (!eglSwapBuffers(g->dpy, o->egl_surface)) {
            LOGE("gl: swap failed on %s (0x%x)", o->name, eglGetError());
            return false;
        }
        o->committed = true;
        return true;
    }
    // Partial redraw: only when the back buffer is known to hold a recent frame (EGL buffer age) and every
    // frame since then damaged no more than this same kind of rect.
    int sc[4] = {0, 0, 0, 0};
    bool partial = false;
    if (f->partial && g->buffer_age && g->swap_damage) {
        EGLint age = 0;
        eglQuerySurface(g->dpy, o->egl_surface, EGL_BUFFER_AGE_EXT, &age);
        if (age >= 1 && age <= 4) {
            int x0 = f->px, y0 = f->py, x1 = f->px + f->pw, y1 = f->py + f->ph;
            partial = true;
            for (int i = 0; i < age - 1; i++) {
                if (o->dmg[i].full) { partial = false; break; }
                if (o->dmg[i].x < x0) x0 = o->dmg[i].x;
                if (o->dmg[i].y < y0) y0 = o->dmg[i].y;
                if (o->dmg[i].x + o->dmg[i].w > x1) x1 = o->dmg[i].x + o->dmg[i].w;
                if (o->dmg[i].y + o->dmg[i].h > y1) y1 = o->dmg[i].y + o->dmg[i].h;
            }
            sc[0] = x0 < 0 ? 0 : x0;
            sc[1] = y0 < 0 ? 0 : y0;
            sc[2] = (x1 > o->pw ? o->pw : x1) - sc[0];
            sc[3] = (y1 > o->ph ? o->ph : y1) - sc[1];
            if (sc[2] <= 0 || sc[3] <= 0) partial = false;
        }
    }
    if (log_verbose && f->partial) {
        static int n_partial, n_full;
        static double t_last;
        if (partial) n_partial++;
        else n_full++;
        if (now_s() - t_last > 2.0) {
            EGLint age = -1;
            eglQuerySurface(g->dpy, o->egl_surface, EGL_BUFFER_AGE_EXT, &age);
            LOGD("shimmer frames: %d partial, %d full (age ext %d, damage ext %d, age now %d)", n_partial, n_full, g->buffer_age,
                 g->swap_damage != NULL, age);
            n_partial = n_full = 0;
            t_last = now_s();
        }
    }
    if (partial) gl_draw_scissored(L, o, f, o->pw, o->ph, sc);
    else gl_draw(L, o, f, o->pw, o->ph);
    // history of what CHANGED per frame (not what was redrawn): a shimmer frame changes only its rect even
    // when it had to be redrawn in full
    memmove(&o->dmg[1], &o->dmg[0], sizeof o->dmg[0] * 3);
    o->dmg[0].full = !f->partial;
    o->dmg[0].x = f->px;
    o->dmg[0].y = f->py;
    o->dmg[0].w = f->pw;
    o->dmg[0].h = f->ph;
    if (o->viewport) wp_viewport_set_destination(o->viewport, o->lw, o->lh);
    else wl_surface_set_buffer_scale(o->surface, (int)ceil(o->scale));
    wl_request_frame(o);
    bool ok;
    if (f->partial && g->swap_damage) {
        EGLint rect[4] = {f->px, o->ph - f->py - f->ph, f->pw, f->ph};  // EGL damage: bottom-left origin
        ok = g->swap_damage(g->dpy, o->egl_surface, rect, 1);
    } else ok = eglSwapBuffers(g->dpy, o->egl_surface);
    if (!ok) {
        LOGE("gl: swap failed on %s (0x%x)", o->name, eglGetError());
        return false;
    }
    o->committed = true;
    return true;
}

bool gl_render_overlay(struct locker *L, struct output *o, const struct frame *f) {
    struct gl_ctx *g = L->gl;
    if (!gl_overlay_surface(g, o)) return false;
    if (!eglMakeCurrent(g->dpy, o->ov_egl_surface, o->ov_egl_surface, g->ctx)) return false;
    eglSwapInterval(g->dpy, 0);
    gl_upload_sprites(g, o);
    gl_upload_background(g, o);
    int cw, ch;
    wl_egl_window_get_attached_size(o->ov_egl_window, &cw, &ch);
    gl_draw(L, o, f, cw, ch);
    if (o->ov_viewport) wp_viewport_set_destination(o->ov_viewport, o->ov_lw, o->ov_lh);
    if (!o->ov_live) {
        // the overlay now carries real content with transparency: drop the opaque region
        wl_surface_set_opaque_region(o->ov_surface, NULL);
        o->ov_live = true;
    }
    wl_request_ov_frame(o);
    if (!eglSwapBuffers(g->dpy, o->ov_egl_surface)) {
        LOGE("gl: overlay swap failed on %s (0x%x)", o->name, eglGetError());
        return false;
    }
    return true;
}
