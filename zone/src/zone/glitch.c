// glitch.c - OPT-IN (charter rule 9: looks like breakage, never a default, never picked by "random").
// Captures the screen and glitches it in escalating waves: RGB splits, block shifts, tearing bands,
// datamosh smears (a feedback buffer: moshed blocks drag the previous frame along a block motion vector),
// color crush and channel swaps. The damage accumulates between waves until the picture breaks: slices
// slide apart, the signal turns to static and the desktop is gone (the capture is freed at that point and
// the feedback buffer is overwritten by noise). The hand-off still is pure static: illegible by design,
// and it is what the lock's CRT switch-off collapses.
// SPDX-License-Identifier: MIT
#include "saver.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct gv {
    struct bro_fbo fb[2];
    int cur;
    bool primed;
};

struct gl_ {
    GLuint prog, copy;
};

static const char *fs_body =
    "uniform sampler2D cap, prev; uniform bool cap_bgra, cap_yflip, has_cap, primed;\n"
    "uniform vec2 res; uniform float t, I, D, B, seed, capw;\n"
    "in vec2 uv; out vec4 frag;\n"
    "vec3 desk(vec2 u) {\n"   // u: y down
    "  if (!has_cap) return bg;\n"
    "  u = clamp(u, 0., 1.); if (cap_yflip) u.y = 1. - u.y;\n"
    "  vec4 c = texture(cap, u); return cap_bgra ? c.bgr : c.rgb;\n"
    "}\n"
    "vec3 prevc(vec2 fc) { return texture(prev, clamp(fc / res, 0., 1.)).rgb; }\n"
    "void main() {\n"
    "  vec2 fc = gl_FragCoord.xy;\n"           // y up (feedback space)
    "  float S = min(res.x, res.y);\n"
    "  float tq = floor(t * 11.) + seed;\n"     // glitch frames: jumpy, not smooth
    "  float tq2 = floor(t * 4.) + seed;\n"
    "  vec2 off = vec2(0.);\n"
    // tearing bands: thin horizontal slices thrown sideways
    "  float bh = 6. + 46. * hash12(vec2(tq, 3.)) * S / 1080.;\n"
    "  float band = floor(fc.y / bh);\n"
    "  float hb = hash12(vec2(band, tq));\n"
    "  if (hb < I * .32) off.x += (hash12(vec2(band, tq + 1.)) - .5) * I * .28 * res.x;\n"
    // wave tear: a slow sine shear through the whole frame while a wave is strong
    "  off.x += sin(fc.y * .021 + t * 9.) * 14. * smoothstep(.55, 1., I) * S / 1080.;\n"
    // block shifts
    "  vec2 bsz = vec2(64., 24.) * (.6 + .9 * hash12(vec2(tq2, 5.))) * S / 1080.;\n"
    "  vec2 blk = floor(fc / bsz);\n"
    "  float hk = hash12(blk + tq * 7.3);\n"
    "  if (hk < I * .22 + D * .04) off += (hash22(blk + tq) - .5) * vec2(.35, .06) * res * I;\n"
    // break: big slices slide off in alternating directions
    "  float slice = floor(fc.y / (res.y / 9.));\n"
    "  off.x += (mod(slice, 2.) * 2. - 1.) * pow(B, 1.6) * res.x * (.15 + .5 * hash12(vec2(slice, 1.)));\n"
    // RGB split
    "  float split = (2. + 26. * I + 12. * D) * S / 1080.;\n"
    "  vec2 p = fc + off;\n"
    "  vec2 ud = vec2(p.x / res.x, 1. - p.y / res.y);\n"
    "  vec3 c;\n"
    "  c.r = desk(ud + vec2(split, 0.) / res).r;\n"
    "  c.g = desk(ud).g;\n"
    "  c.b = desk(ud - vec2(split * .7, -split * .3) / res).b;\n"
    "  c = mix(bg, c, capw);\n"
    // datamosh: moshed blocks take the previous output dragged along a block motion vector
    "  vec2 mblk = floor(fc / (bsz * 1.6));\n"
    "  float mosh = step(hash12(mblk * 1.7 + floor(t * 2.5) + seed), D * .55 + I * .28) * (1. - step(.6, B));\n"
    "  vec2 mv = (hash22(mblk + floor(t * 1.5) + seed) - .5) * vec2(10., 4.) * (1. + 3. * I) * S / 1080.;\n"
    "  if (primed && mosh > .5) c = mix(c, prevc(fc - mv), .93);\n"
    // color crush + channel swap
    "  float lv = mix(64., 5., clamp(D * .6 + I * .5, 0., 1.));\n"
    "  c = mix(c, floor(c * lv + .5) / lv, smoothstep(.15, .6, D + I * .5));\n"
    "  if (hash12(blk * 2.3 + tq + 9.) < I * .07 + D * .02) c = c.gbr;\n"
    "  if (hash12(blk * 3.1 + tq + 4.) < I * .03) c = 1. - c;\n"
    // overdriven color bleed in the break
    "  c = mix(c, fract(c * (1. + 2.5 * B) + B * .3), smoothstep(.2, .7, B) * .6);\n"
    // static + scanlines
    "  float n = hash12(fc + vec2(fract(t * 43.) * 913., fract(t * 17.) * 377.));\n"
    "  float nz = .03 + .12 * D + .25 * I * I + smoothstep(.35, .95, B);\n"
    "  vec3 stat = vec3(n) * mix(vec3(1.), rainbow(hash12(vec2(floor(fc.y / 3.), tq))), .35);\n"
    "  c = mix(c, stat, clamp(nz, 0., 1.));\n"
    "  c *= 1. - (.10 + .25 * D) * step(1.5, mod(fc.y, 3.));\n"
    // a rolling bar once the signal is going
    "  float roll = fract(fc.y / res.y - t * .37);\n"
    "  c += vec3(.12) * smoothstep(.0, .06, roll) * (1. - smoothstep(.06, .16, roll)) * smoothstep(.3, .8, B);\n"
    "  frag = vec4(clamp(c, 0., 1.), 1.);\n"
    "}\n";

static const char *copy_fs =
    "#version 300 es\nprecision highp float;\nuniform sampler2D src; in vec2 uv; out vec4 frag;\n"
    "void main() { frag = vec4(texture(src, vec2(uv.x, 1. - uv.y)).rgb, 1.); }\n";

static bool gl_init(struct saver_ctx *c) {
    struct gl_ *s = calloc(1, sizeof *s);
    c->priv = s;
    char head[8192];
    snprintf(head, sizeof head, "#version 300 es\nprecision highp float;\n%s", bro_glsl_ring);
    s->prog = bro_gl_program2(bro_glsl_fullscreen_vs, head, fs_body, "glitch");
    s->copy = bro_gl_program(bro_glsl_fullscreen_vs, copy_fs, "glitch-copy");
    return s->prog && s->copy;
}

static bool gl_view_init(struct saver_ctx *c, struct saver_view *v) {
    struct gv *g = calloc(1, sizeof *g);
    v->priv = g;
    return bro_fbo_make(&g->fb[0], v->w, v->h, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR) &&
           bro_fbo_make(&g->fb[1], v->w, v->h, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR);
}

// wave envelope: escalating bursts, each leaving more damage behind
static double intensity(const struct saver_ctx *c, double t) {
    double span = c->T - 12.0, I = 0;
    int nw = 6;
    for (int k = 0; k < nw; k++) {
        double t0 = 2.5 + k * span / nw;
        double amp = 0.28 + 0.72 * k / (nw - 1.0);
        double hold = 0.6 + 0.35 * k;
        double e = bro_smooth(t0, t0 + 0.25, t) * (1 - bro_smooth(t0 + 0.25 + hold, t0 + 1.6 + hold, t));
        // flutter inside a wave
        e *= 0.75 + 0.25 * sin(t * 23.0 + k);
        if (amp * e > I) I = amp * e;
    }
    double D = bro_smooth(2.0, c->T - 8.0, t);
    if (0.12 * D > I) I = 0.12 * D;
    double B = bro_smooth(c->T - 8.0, c->T - 1.0, t);
    return I + B * 0.9;
}

static void gl_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct gl_ *s = c->priv;
    struct gv *g = v->priv;
    double tt = t >= c->T ? c->T : t;
    double D = pow(bro_smooth(2.0, c->T - 8.0, tt), 1.3);
    double B = bro_smooth(c->T - 8.0, c->T - 1.0, tt);
    double I = intensity(c, tt);
    double capw = 1 - bro_smooth(0.3, 0.6, B);
    struct bro_fbo *dst = &g->fb[g->cur ^ 1], *src = &g->fb[g->cur];
    glBindFramebuffer(GL_FRAMEBUFFER, dst->fb);
    glViewport(0, 0, v->w, v->h);
    glDisable(GL_BLEND);
    glUseProgram(s->prog);
    bro_gl_ring_uniforms(s->prog, &c->deck);
    glUniform2f(glGetUniformLocation(s->prog, "res"), (float)v->w, (float)v->h);
    glUniform1f(glGetUniformLocation(s->prog, "t"), (float)tt);
    glUniform1f(glGetUniformLocation(s->prog, "I"), (float)I);
    glUniform1f(glGetUniformLocation(s->prog, "D"), (float)D);
    glUniform1f(glGetUniformLocation(s->prog, "B"), (float)B);
    glUniform1f(glGetUniformLocation(s->prog, "capw"), (float)capw);
    glUniform1f(glGetUniformLocation(s->prog, "seed"), (float)((c->seed % 1000) * 0.731 + v->index * 13.0));
    bool cap = v->cap_tex && capw > 0;
    glUniform1i(glGetUniformLocation(s->prog, "has_cap"), cap);
    glUniform1i(glGetUniformLocation(s->prog, "cap_bgra"), v->cap_bgra);
    glUniform1i(glGetUniformLocation(s->prog, "cap_yflip"), v->cap_yflip);
    glUniform1i(glGetUniformLocation(s->prog, "primed"), g->primed);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, cap ? v->cap_tex : 0);
    glUniform1i(glGetUniformLocation(s->prog, "cap"), 0);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, src->tex);
    glUniform1i(glGetUniformLocation(s->prog, "prev"), 1);
    glBindVertexArray(saver_empty_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);
    g->primed = true;
    g->cur ^= 1;
    // present
    saver_bind_target(v);
    glUseProgram(s->copy);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, dst->tex);
    glUniform1i(glGetUniformLocation(s->copy, "src"), 0);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glActiveTexture(GL_TEXTURE0);
}

static bool gl_capture_done(struct saver_ctx *c, double t) { return bro_smooth(c->T - 8.0, c->T - 1.0, t) >= 0.6; }

static void gl_view_fini(struct saver_ctx *c, struct saver_view *v) {
    struct gv *g = v->priv;
    if (!g) return;
    bro_fbo_free(&g->fb[0]);
    bro_fbo_free(&g->fb[1]);
    free(g);
    v->priv = NULL;
}

static void gl_fini(struct saver_ctx *c) {
    struct gl_ *s = c->priv;
    if (!s) return;
    glDeleteProgram(s->prog);
    glDeleteProgram(s->copy);
    free(s);
    c->priv = NULL;
}

const struct saver_ops saver_glitch = {
    .name = "glitch",
    .title = "Glitch (opt-in)",
    .needs_capture = true,
    .opt_in = true,
    .scale_full = 0.75f,
    .scale_chill = 0.5f,
    .init = gl_init,
    .view_init = gl_view_init,
    .draw = gl_draw,
    .capture_done = gl_capture_done,
    .view_fini = gl_view_fini,
    .fini = gl_fini,
};
