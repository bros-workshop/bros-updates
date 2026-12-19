// plasma.c - the cursor-fluid look (stable-fluids dye + vorticity, Pavel Dobryakov's WebGL fluid algorithm,
// MIT) drifting on its own: three invisible "brushes" glide on Lissajous paths painting deck-rainbow dye,
// with an occasional burst. Lock approach: the brushes slow, gather onto the ring and orbit it, painting
// it in the ring's own colors; the fluid drains away and the tube of Drop In's keyframe is what is left.
// One small simulation per output (sim grid 128, dye 512 at full-send; 96/320 in chill).
// SPDX-License-Identifier: MIT
#include "saver.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NBRUSH 5

struct pv {   // per view
    struct bro_fbo vel[2], dye[2], prs[2], div, curl;
    int sw, sh, dw, dh;
    int cur_v, cur_d, cur_p;
    double last_t;
    uint32_t rng;
    double burst_at;
    float prev[NBRUSH][2];
    bool have_prev;
};

struct pl {
    GLuint p_adv, p_div, p_curl, p_vort, p_prs, p_grad, p_splat, p_disp, p_tube, p_clear;
    int iters;
};

static const char *vs =
    "#version 300 es\n"
    "precision highp float;\n"
    "uniform vec2 texel;\n"
    "out vec2 uv; out vec2 vL; out vec2 vR; out vec2 vT; out vec2 vB;\n"
    "void main() {\n"
    "  vec2 P = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));\n"
    "  uv = P; vL = uv - vec2(texel.x, 0.); vR = uv + vec2(texel.x, 0.); vT = uv + vec2(0., texel.y); vB = uv - vec2(0., texel.y);\n"
    "  gl_Position = vec4(P * 2. - 1., 0., 1.);\n"
    "}\n";

#define FH "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nin vec2 uv; in vec2 vL; in vec2 vR; in vec2 vT; in vec2 vB;\nout vec4 frag;\n"

static const char *fs_adv = FH
    "uniform sampler2D uVel, uSrc; uniform vec2 texel; uniform float dt, diss;\n"
    "void main() { vec2 c = uv - dt * texture(uVel, uv).xy * texel; frag = diss * texture(uSrc, c); frag.a = 1.; }\n";
static const char *fs_div = FH
    "uniform sampler2D uVel;\n"
    "void main() {\n"
    "  float L = texture(uVel, vL).x, R = texture(uVel, vR).x, T = texture(uVel, vT).y, B = texture(uVel, vB).y;\n"
    "  vec2 C = texture(uVel, uv).xy;\n"
    "  if (vL.x < 0.) L = -C.x; if (vR.x > 1.) R = -C.x; if (vT.y > 1.) T = -C.y; if (vB.y < 0.) B = -C.y;\n"
    "  frag = vec4(.5 * (R - L + T - B), 0., 0., 1.);\n"
    "}\n";
static const char *fs_curl = FH
    "uniform sampler2D uVel;\n"
    "void main() { float L = texture(uVel, vL).y, R = texture(uVel, vR).y, T = texture(uVel, vT).x, B = texture(uVel, vB).x;\n"
    "  frag = vec4(.5 * (R - L - T + B), 0., 0., 1.); }\n";
static const char *fs_vort = FH
    "uniform sampler2D uVel, uCurl; uniform float curl, dt, swirl; uniform vec2 aspect;\n"
    "void main() {\n"
    "  float L = texture(uCurl, vL).x, R = texture(uCurl, vR).x, T = texture(uCurl, vT).x, B = texture(uCurl, vB).x, C = texture(uCurl, uv).x;\n"
    "  vec2 f = .5 * vec2(abs(T) - abs(B), abs(R) - abs(L)); f /= length(f) + 1e-4; f *= curl * C; f.y *= -1.;\n"
    // the lock approach: a gentle vortex around the center pulls everything into an orbit
    "  vec2 p = (uv - .5) * aspect; float r = length(p) + 1e-3;\n"
    "  vec2 tang = vec2(-p.y, p.x) / r; vec2 inward = -p / r;\n"
    "  f += swirl * (tang * 4. + inward * 1.2 * smoothstep(.08, .5, r)) * 30.;\n"
    "  frag = vec4(texture(uVel, uv).xy + f * dt, 0., 1.);\n"
    "}\n";
static const char *fs_prs = FH
    "uniform sampler2D uP, uDiv; uniform float scale;\n"
    "void main() { float L = texture(uP, vL).x, R = texture(uP, vR).x, T = texture(uP, vT).x, B = texture(uP, vB).x;\n"
    "  frag = vec4((scale * (L + R + B + T) - texture(uDiv, uv).x) * .25, 0., 0., 1.); }\n";
static const char *fs_grad = FH
    "uniform sampler2D uP, uVel;\n"
    "void main() { float L = texture(uP, vL).x, R = texture(uP, vR).x, T = texture(uP, vT).x, B = texture(uP, vB).x;\n"
    "  frag = vec4(texture(uVel, uv).xy - vec2(R - L, T - B), 0., 1.); }\n";
static const char *fs_splat = FH
    "uniform sampler2D uTarget; uniform float aspect, radius; uniform vec3 color; uniform vec2 point;\n"
    "void main() { vec2 p = uv - point; p.x *= aspect; vec3 s = exp(-dot(p, p) / radius) * color;\n"
    "  frag = vec4(texture(uTarget, uv).xyz + s, 1.); }\n";
static const char *fs_clear = FH
    "uniform sampler2D uT; uniform float v;\n"
    "void main() { frag = v * texture(uT, uv); }\n";

// display: dye over the deck background with cursor-fluid's shading, ring/bloom of the keyframe on top
static const char *fs_disp_body =
    "in vec2 uv; in vec2 vL; in vec2 vR; in vec2 vT; in vec2 vB;\n"
    "out vec4 frag;\n"
    "uniform sampler2D uDye; uniform vec2 texel, res; uniform float fade, k, gain;\n"
    "void main() {\n"
    "  vec3 C = texture(uDye, uv).rgb;\n"
    "  vec3 L = texture(uDye, vL).rgb, R = texture(uDye, vR).rgb, T = texture(uDye, vT).rgb, B = texture(uDye, vB).rgb;\n"
    "  float dx = length(R) - length(L), dy = length(T) - length(B);\n"
    "  vec3 n = normalize(vec3(dx, dy, length(texel)));\n"
    "  float diffuse = clamp(dot(n, vec3(0., 0., 1.)) + .7, .7, 1.);\n"
    "  C *= diffuse * gain;\n"
    // soft filmic shoulder so dense dye glows instead of clipping flat
    "  C = 1. - exp(-C * 1.35);\n"
    "  vec2 px = vec2(uv.x, 1. - uv.y) * res; float S = min(res.x, res.y); vec2 p = px - res * .5;\n"
    "  float vig = 1. - .35 * (1. - k) * smoothstep(.3, 1.1, length(p / S));\n"
    "  vec4 c = vec4(bg * vig + C, 1.);\n"
    "  c = over(bloom(p, ring_r * S, bloom_sigma * S, key_bloom * k), c);\n"
    "  c = over(tube(p, ring_r * S, max(2., ring_w * S), glow_sigma * S, 1.) * k, c);\n"
    "  frag = c * fade;\n"
    "}\n";

static void dbl(struct bro_fbo f[2], int w, int h, GLenum ifmt, GLenum fmt) {
    bro_fbo_make(&f[0], w, h, ifmt, fmt, GL_HALF_FLOAT, GL_LINEAR);
    bro_fbo_make(&f[1], w, h, ifmt, fmt, GL_HALF_FLOAT, GL_LINEAR);
}

static bool pl_init(struct saver_ctx *c) {
    if (!bro_gl_has_ext("GL_EXT_color_buffer_half_float") && !bro_gl_has_ext("GL_EXT_color_buffer_float")) {
        LOGW("plasma: no renderable half-float textures");
        return false;
    }
    struct pl *s = calloc(1, sizeof *s);
    c->priv = s;
    s->p_adv = bro_gl_program(vs, fs_adv, "fluid-advect");
    s->p_div = bro_gl_program(vs, fs_div, "fluid-div");
    s->p_curl = bro_gl_program(vs, fs_curl, "fluid-curl");
    s->p_vort = bro_gl_program(vs, fs_vort, "fluid-vort");
    s->p_prs = bro_gl_program(vs, fs_prs, "fluid-pressure");
    s->p_grad = bro_gl_program(vs, fs_grad, "fluid-grad");
    s->p_splat = bro_gl_program(vs, fs_splat, "fluid-splat");
    s->p_clear = bro_gl_program(vs, fs_clear, "fluid-clear");
    char head[8192];
    snprintf(head, sizeof head, "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\n%s", bro_glsl_ring);
    s->p_disp = bro_gl_program2(vs, head, fs_disp_body, "fluid-display");
    s->iters = c->level == BRO_CHILL ? 12 : 20;
    return s->p_adv && s->p_div && s->p_curl && s->p_vort && s->p_prs && s->p_grad && s->p_splat && s->p_disp && s->p_clear;
}

static bool pl_view_init(struct saver_ctx *c, struct saver_view *v) {
    struct pv *p = calloc(1, sizeof *p);
    v->priv = p;
    int sim = c->level == BRO_CHILL ? 96 : 128, dye = c->level == BRO_CHILL ? 320 : 512;
    double ar = (double)v->w / v->h;
    if (ar >= 1) {
        p->sw = (int)(sim * ar); p->sh = sim;
        p->dw = (int)(dye * ar); p->dh = dye;
    } else {
        p->sw = sim; p->sh = (int)(sim / ar);
        p->dw = dye; p->dh = (int)(dye / ar);
    }
    dbl(p->vel, p->sw, p->sh, GL_RG16F, GL_RG);
    dbl(p->dye, p->dw, p->dh, GL_RGBA16F, GL_RGBA);
    dbl(p->prs, p->sw, p->sh, GL_R16F, GL_RED);
    bro_fbo_make(&p->div, p->sw, p->sh, GL_R16F, GL_RED, GL_HALF_FLOAT, GL_NEAREST);
    bro_fbo_make(&p->curl, p->sw, p->sh, GL_R16F, GL_RED, GL_HALF_FLOAT, GL_NEAREST);
    p->rng = c->seed * 2654435761u + (uint32_t)v->index * 97u + 1;
    p->burst_at = 3 + 3 * saver_hash(&p->rng);
    return p->vel[1].fb && p->dye[1].fb;
}

static void blit(struct bro_fbo *dst) {
    glBindFramebuffer(GL_FRAMEBUFFER, dst->fb);
    glViewport(0, 0, dst->w, dst->h);
    glDrawArrays(GL_TRIANGLES, 0, 3);
}
static void tex(GLuint prog, const char *name, int unit, GLuint t) {
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D, t);
    glUniform1i(glGetUniformLocation(prog, name), unit);
}

static void splat(struct pl *s, struct pv *p, float x, float y, float dx, float dy, bro_rgb col, float radius, float aspect) {
    glUseProgram(s->p_splat);
    glUniform1f(glGetUniformLocation(s->p_splat, "aspect"), aspect);
    glUniform1f(glGetUniformLocation(s->p_splat, "radius"), radius);
    glUniform2f(glGetUniformLocation(s->p_splat, "point"), x, y);
    glUniform2f(glGetUniformLocation(s->p_splat, "texel"), 1.f / p->sw, 1.f / p->sh);
    tex(s->p_splat, "uTarget", 0, p->vel[p->cur_v].tex);
    glUniform3f(glGetUniformLocation(s->p_splat, "color"), dx, dy, 0);
    blit(&p->vel[p->cur_v ^ 1]);
    p->cur_v ^= 1;

    // Leave velocity on its original path. For dye, keep the same filtered
    // sample and half-float rounding, but update only the brush rectangle.
    // Beyond it even the brightest dye adds at most exp(-100), too small
    // to change any half-float value.
    float r = 10.f * sqrtf(radius);
    int left = fmaxf(0, floorf((x - r / aspect) * p->dw)), bottom = fmaxf(0, floorf((y - r) * p->dh));
    int right = fminf(p->dw, ceilf((x + r / aspect) * p->dw)), top = fminf(p->dh, ceilf((y + r) * p->dh));
    glEnable(GL_SCISSOR_TEST);
    glScissor(left, bottom, right - left, top - bottom);
    glUniform2f(glGetUniformLocation(s->p_splat, "texel"), 1.f / p->dw, 1.f / p->dh);
    tex(s->p_splat, "uTarget", 0, p->dye[p->cur_d].tex);
    glUniform3f(glGetUniformLocation(s->p_splat, "color"), col.r, col.g, col.b);
    blit(&p->dye[p->cur_d ^ 1]);
    glDisable(GL_SCISSOR_TEST);
    // tex() left the current dye texture bound. Copy back from the scratch FBO.
    glCopyTexSubImage2D(GL_TEXTURE_2D, 0, left, bottom, left, bottom, right - left, top - bottom);
}

static bro_rgb deck_rainbow(const struct bro_deck *d, double t) {
    t = t - floor(t);
    double x = t * d->nrainbow;
    int i = (int)x;
    double f = x - i;
    f = f * f * (3 - 2 * f) * .35 + f * .65;
    bro_rgb a = d->rainbow[i % d->nrainbow], b = d->rainbow[(i + 1) % d->nrainbow];
    return (bro_rgb){(float)(a.r + (b.r - a.r) * f), (float)(a.g + (b.g - a.g) * f), (float)(a.b + (b.b - a.b) * f)};
}

static void step(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct pl *s = c->priv;
    struct pv *p = v->priv;
    float aspect = (float)v->w / v->h;
    double a0 = c->T - 10.0;
    double conv = bro_smooth(a0, a0 + 4.5, t);            // brushes gather onto the ring
    double drain = bro_smooth(c->T - 3.0, c->T - 0.3, t);  // fluid drains away
    double swirl = 0.45 * bro_smooth(a0 + 2, c->T - 2.0, t) * (1 - drain);
    // 30 fps: cursor-fluid's per-frame dissipations at 60 fps, squared
    float dye_diss = (float)(pow(0.992, dt * 60) * (1 - 0.045 * drain * dt * 60));
    float vel_diss = (float)pow(0.981, dt * 60);
    glBindVertexArray(saver_empty_vao());
    glDisable(GL_BLEND);

    // brushes (invisible cursors)
    double S = v->w < v->h ? v->w : v->h;
    double ringr = 0.10 * S;
    for (int b = 0; b < NBRUSH; b++) {
        double ph = b * 1.37 + v->index * 0.7 + (c->seed % 13) * 0.3;
        double sp = c->level == BRO_CHILL ? 0.8 : 1.0;
        double lx = 0.5 + 0.36 * sin(t * 0.37 * sp + ph) * cos(t * 0.11 * sp + ph * 0.5);
        double ly = 0.5 + 0.34 * sin(t * 0.29 * sp + ph * 1.7 + 1.0);
        // ring orbit: angle advances clockwise from where the brush is
        double th = atan2(lx - 0.5, -(1 - ly - 0.5)) + t * 0.9 + b * (2 * M_PI / NBRUSH);
        double rx = 0.5 + ringr * sin(th) / v->w;
        double ry = 1 - (0.5 * v->h - ringr * cos(th)) / v->h;
        double e = conv * conv * (3 - 2 * conv);
        float x = (float)(lx + (rx - lx) * e), y = (float)(ly + (ry - ly) * e);
        if (p->have_prev) {
            float dx = (x - p->prev[b][0]) / (float)dt, dy = (y - p->prev[b][1]) / (float)dt;
            float force = 900.f * (float)(1 - 0.5 * drain);
            bro_rgb col = e > 0.5 ? deck_rainbow(&c->deck, th / (2 * M_PI)) : deck_rainbow(&c->deck, t * 0.035 + b / 3.0);
            float inten = 0.20f * (float)(1 - drain) * (c->level == BRO_CHILL ? 0.8f : 1.f);
            if (t < c->T) splat(s, p, x, y, dx * force * (float)dt, dy * force * (float)dt,
                                (bro_rgb){col.r * inten, col.g * inten, col.b * inten}, 0.0016f * (float)(1 - 0.5 * e), aspect);
        }
        p->prev[b][0] = x;
        p->prev[b][1] = y;
    }
    p->have_prev = true;
    if (t > p->burst_at && conv < 0.05 && t < c->T) {   // a burst now and then
        float x = 0.2f + 0.6f * (float)saver_hash(&p->rng), y = 0.2f + 0.6f * (float)saver_hash(&p->rng);
        float ang = (float)(saver_hash(&p->rng) * 2 * M_PI);
        bro_rgb col = deck_rainbow(&c->deck, saver_hash(&p->rng));
        splat(s, p, x, y, 2200 * cosf(ang) * 0.03f, 2200 * sinf(ang) * 0.03f,
              (bro_rgb){col.r * .8f, col.g * .8f, col.b * .8f}, 0.004f, aspect);
        p->burst_at = t + 1.8 + 2.4 * saver_hash(&p->rng);
    }

    float tx = 1.f / p->sw, ty = 1.f / p->sh;
    // curl + vorticity
    glUseProgram(s->p_curl);
    glUniform2f(glGetUniformLocation(s->p_curl, "texel"), tx, ty);
    tex(s->p_curl, "uVel", 0, p->vel[p->cur_v].tex);
    blit(&p->curl);
    glUseProgram(s->p_vort);
    glUniform2f(glGetUniformLocation(s->p_vort, "texel"), tx, ty);
    glUniform1f(glGetUniformLocation(s->p_vort, "curl"), 50.f);
    glUniform1f(glGetUniformLocation(s->p_vort, "dt"), (float)dt);
    glUniform1f(glGetUniformLocation(s->p_vort, "swirl"), (float)swirl);
    glUniform2f(glGetUniformLocation(s->p_vort, "aspect"), aspect > 1 ? aspect : 1, aspect > 1 ? 1 : 1 / aspect);
    tex(s->p_vort, "uVel", 0, p->vel[p->cur_v].tex);
    tex(s->p_vort, "uCurl", 1, p->curl.tex);
    blit(&p->vel[p->cur_v ^ 1]);
    p->cur_v ^= 1;
    // divergence + pressure (Jacobi) + gradient subtract
    glUseProgram(s->p_div);
    glUniform2f(glGetUniformLocation(s->p_div, "texel"), tx, ty);
    tex(s->p_div, "uVel", 0, p->vel[p->cur_v].tex);
    blit(&p->div);
    glUseProgram(s->p_prs);
    glUniform2f(glGetUniformLocation(s->p_prs, "texel"), tx, ty);
    tex(s->p_prs, "uDiv", 1, p->div.tex);
    for (int i = 0; i < s->iters; i++) {
        glUniform1f(glGetUniformLocation(s->p_prs, "scale"), i == 0 ? 0.79f : 1.f);
        tex(s->p_prs, "uP", 0, p->prs[p->cur_p].tex);
        blit(&p->prs[p->cur_p ^ 1]);
        p->cur_p ^= 1;
    }
    glUseProgram(s->p_grad);
    glUniform2f(glGetUniformLocation(s->p_grad, "texel"), tx, ty);
    tex(s->p_grad, "uP", 0, p->prs[p->cur_p].tex);
    tex(s->p_grad, "uVel", 1, p->vel[p->cur_v].tex);
    blit(&p->vel[p->cur_v ^ 1]);
    p->cur_v ^= 1;
    // advect velocity, then dye
    glUseProgram(s->p_adv);
    glUniform2f(glGetUniformLocation(s->p_adv, "texel"), tx, ty);
    glUniform1f(glGetUniformLocation(s->p_adv, "dt"), (float)dt);
    glUniform1f(glGetUniformLocation(s->p_adv, "diss"), vel_diss);
    tex(s->p_adv, "uVel", 0, p->vel[p->cur_v].tex);
    tex(s->p_adv, "uSrc", 1, p->vel[p->cur_v].tex);
    blit(&p->vel[p->cur_v ^ 1]);
    p->cur_v ^= 1;
    glUniform1f(glGetUniformLocation(s->p_adv, "diss"), dye_diss);
    tex(s->p_adv, "uVel", 0, p->vel[p->cur_v].tex);
    tex(s->p_adv, "uSrc", 1, p->dye[p->cur_d].tex);
    blit(&p->dye[p->cur_d ^ 1]);
    p->cur_d ^= 1;
}

static void pl_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct pl *s = c->priv;
    struct pv *p = v->priv;
    if (dt <= 0 || dt > 0.2) dt = 1.0 / (c->fps > 0 ? c->fps : 30);
    if (t < c->T + 0.5) step(c, v, t, dt);
    float fade = saver_fade(c, t);
    float k = (float)bro_smooth(c->T - 2.6, c->T - 0.2, t);
    if (t >= c->T) fade = 1, k = 1;
    saver_bind_target(v);
    glUseProgram(s->p_disp);
    bro_gl_ring_uniforms(s->p_disp, &c->deck);
    glUniform2f(glGetUniformLocation(s->p_disp, "texel"), 1.f / p->dw, 1.f / p->dh);
    glUniform2f(glGetUniformLocation(s->p_disp, "res"), (float)v->w, (float)v->h);
    glUniform1f(glGetUniformLocation(s->p_disp, "fade"), fade);
    glUniform1f(glGetUniformLocation(s->p_disp, "k"), k);
    // at the hand-off the dye is gone: show exactly the keyframe
    glUniform1f(glGetUniformLocation(s->p_disp, "gain"), t >= c->T ? 0.f : 1.25f);
    tex(s->p_disp, "uDye", 0, p->dye[p->cur_d].tex);
    glDrawArrays(GL_TRIANGLES, 0, 3);
}

static void pl_view_fini(struct saver_ctx *c, struct saver_view *v) {
    struct pv *p = v->priv;
    if (!p) return;
    for (int i = 0; i < 2; i++) bro_fbo_free(&p->vel[i]), bro_fbo_free(&p->dye[i]), bro_fbo_free(&p->prs[i]);
    bro_fbo_free(&p->div);
    bro_fbo_free(&p->curl);
    free(p);
    v->priv = NULL;
}

static void pl_fini(struct saver_ctx *c) {
    struct pl *s = c->priv;
    if (!s) return;
    GLuint progs[] = {s->p_adv, s->p_div, s->p_curl, s->p_vort, s->p_prs, s->p_grad, s->p_splat, s->p_disp, s->p_clear};
    for (size_t i = 0; i < sizeof progs / sizeof *progs; i++) glDeleteProgram(progs[i]);
    free(s);
    c->priv = NULL;
}

const struct saver_ops saver_plasma = {
    .name = "plasma",
    .title = "Plasma",
    .scale_full = 0.6f,
    .scale_chill = 0.45f,
    .init = pl_init,
    .view_init = pl_view_init,
    .draw = pl_draw,
    .view_fini = pl_view_fini,
    .fini = pl_fini,
};
