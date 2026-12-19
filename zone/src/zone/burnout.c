// burnout.c - the desktop slowly smoulders into embers (a sibling of Drip's window burn): a ragged burn
// front spreads from a few ignition points across the captured screen - scorching ahead of it, a flickering
// ember edge, ash and drifting sparks behind. When everything has burnt, a fuse spark runs once around
// the ring and lights it: the frame settles on Drop In's keyframe, which the lock captures.
// Pure function of t (no state). Fire colors follow the deck's drip.fire (inferno/spirit/hellfire/palette).
// SPDX-License-Identifier: MIT
#include "saver.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct bo {
    GLuint prog, bake;
    int fire;   // 0 inferno 1 spirit 2 hellfire 3 palette
};

struct bov {   // per view: the ignition map, baked once (it never changes during a run)
    struct bro_fbo map;
    bool baked;
};

static const char *fs_body =
    "uniform sampler2D cap; uniform bool cap_bgra, cap_yflip, has_cap;\n"
    "uniform vec2 res; uniform float t, F, ashk, fuse, k, seed; uniform int fire;\n"
    "uniform vec2 seeds[5];\n"
    "uniform sampler2D ignmap; uniform int mode;\n"   // mode 0: draw (map baked), 1: bake the map, 2: draw computing it
    "in vec2 uv; out vec4 frag;\n"
    "vec3 desk(vec2 u) {\n"
    "  if (!has_cap) return bg;\n"
    "  if (cap_yflip) u.y = 1. - u.y;\n"
    "  vec4 c = textureLod(cap, u, 0.); return cap_bgra ? c.bgr : c.rgb;\n"
    "}\n"
    "vec3 ramp(float x) {\n"   // emission color, x = heat 0..1
    "  x = clamp(x, 0., 1.);\n"
    "  if (fire == 3) return mix(rainbow(seed + x * .15) * x * 1.4, vec3(1.), smoothstep(.75, 1., x));\n"
    "  vec3 a, b, c, d;\n"
    "  if (fire == 1) { a = vec3(.0, .02, .12); b = vec3(.05, .25, .9); c = vec3(.35, .75, 1.); d = vec3(.92, .97, 1.); }\n"
    "  else if (fire == 2) { a = vec3(.0, .08, .0); b = vec3(.08, .6, .06); c = vec3(.55, 1., .25); d = vec3(.95, 1., .85); }\n"
    "  else { a = vec3(.10, .0, .0); b = vec3(.75, .08, .0); c = vec3(1., .5, .06); d = vec3(1., .93, .7); }\n"
    "  return x < .33 ? mix(a, b, x / .33) : x < .7 ? mix(b, c, (x - .33) / .37) : mix(c, d, (x - .7) / .3);\n"
    "}\n"
    "float ignite(vec2 q) {\n"   // when (0..~1.1) the burn front reaches q
    "  float d = 9.;\n"
    "  for (int i = 0; i < 5; i++) d = min(d, length(q - seeds[i]) * (1. + .25 * float(i)));\n"
    "  return d * .62 + (fbm(q * 3.1 + seed) - .3) * .42 + fbm(q * 11. - seed) * .07;\n"
    "}\n"
    "float ign(vec2 q) { if (mode == 2) return ignite(q); vec2 m = q * min(res.x, res.y) / res; return textureLod(ignmap, vec2(m.x, 1. - m.y), 0.).r; }\n"
    "void main() {\n"
    "  vec2 px = vec2(gl_FragCoord.x, res.y - gl_FragCoord.y);\n"
    "  vec2 u = px / res;\n"
    "  float S = min(res.x, res.y); vec2 p = px - res * .5;\n"
    "  vec2 q = px / S;\n"
    "  if (mode == 1) { frag = vec4(ignite(vec2(gl_FragCoord.x, res.y - gl_FragCoord.y) / min(res.x, res.y)), 0., 0., 1.); return; }\n"
    "  float s = F - ign(q);\n"            // > 0 burnt, < 0 not yet
    // The burn mask is a step. Only one side contributes at each pixel.
    "  vec3 col = bg;\n"
    "  if (ashk < 1.) {\n"
    "    if (s < 0.) {\n"
    // heat shimmer ahead of the front
    "      float heat = smoothstep(-.16, 0., s);\n"
    "      vec2 wob = vec2(vnoise(q * 40. + vec2(0., t * 6.)), vnoise(q * 40. + vec2(t * 5., 9.))) - .5;\n"
    "      vec3 d = desk(u + wob * heat * 3.5 / res);\n"
    // scorch: browning + darkening as the front approaches
    "      float sc = smoothstep(-.11, -.005, s);\n"
    "      col = mix(d, d * vec3(.62, .42, .26) * .8 + vec3(.04, .02, 0.), sc * .85);\n"
    "      col *= 1. - .55 * smoothstep(-.03, 0., s);\n"
    "    } else {\n"
    // behind the front: char -> ash -> the deck background
    "      float smoke = fbm(q * 5. + vec2(t * .02, -t * .05) + seed);\n"
    "      vec3 ash = mix(vec3(.15, .13, .12) * (.7 + .6 * smoke), bg * (.75 + .5 * smoke), smoothstep(.0, .12, s));\n"
    "      ash += (vnoise(q * 90.) - .5) * .035 * (1. - smoothstep(.05, .2, s));\n"
    "      col = ash;\n"
    "    }\n"
    "    col = mix(col, bg, ashk);\n"
    "  }\n"
    // the ember edge (with flicker), plus a thin white-hot core
    "  float edge = exp(-pow(s / .016, 2.));\n"
    "  float core = exp(-pow((s - .004) / .004, 2.));\n"
    "  vec3 em = vec3(0.);\n"
    "  if (s >= 0. || edge > 0. || core > 0.) {\n"
    "    float fl = .65 + .7 * fbm(q * 18. + vec2(0., -t * 2.2) + seed);\n"
    "    edge *= fl;\n"
    "    core *= fl;\n"
    "    em = ramp(.55 + .45 * edge) * edge * 1.25 + vec3(1., .95, .85) * core * .55 * float(fire != 1 && fire != 2) + ramp(1.) * core * .3;\n"
    // glowing specks in the fresh char
    "    float sp = smoothstep(.80, .97, vnoise(q * 70. + seed * 3.)) * exp(-max(s, 0.) / .022) * step(0., s);\n"
    "    em += ramp(.6 + .3 * fl) * sp * 1.4 * fl;\n"
    "  }\n"
    "  if (s >= .03 && ashk < 1.) {\n"
    // lingering embers that slowly die
    "    float lin = smoothstep(.9, .99, vnoise(q * 45. + seed * 7.)) * exp(-s / .35) * (1. - ashk);\n"
    "    em += ramp(.5) * lin * (.5 + .5 * sin(t * 3. + hash12(floor(q * 45.)) * 40.));\n"
    "  }\n"
    // rising sparks over recently burnt ground
    "  for (int L = 0; L < 2; L++) {\n"
    "    float sz = L == 0 ? 26. : 41.;\n"
    "    vec2 g = q * sz + vec2(0., t * (L == 0 ? 2.2 : 3.1)) + float(L) * 17.;\n"
    "    vec2 cell = floor(g); vec2 h = hash22(cell + seed);\n"
    "    if (h.y < .55 || ashk == 1.) continue;\n"
    "    vec2 c = cell + .5 + (h - .5) * .7 + vec2(.25 * sin(t * 1.7 + h.x * 30.), 0.);\n"
    "    float dd = length(g - c);\n"
    "    vec2 qc = (c - vec2(0., t * (L == 0 ? 2.2 : 3.1)) - float(L) * 17.) / sz;\n"
    "    float sb = F - ign(qc);\n"
    "    float alive = smoothstep(0., .02, sb) * (1. - smoothstep(.06, .16, sb)) * (1. - ashk);\n"
    "    em += ramp(.8) * exp(-dd * dd * 26.) * alive * 1.2;\n"
    "  }\n"
    "  col += em;\n"
    // the fuse: a spark runs clockwise around the ring and lights it
    "  float R = ring_r * S, w = max(2., ring_w * S), sg = glow_sigma * S;\n"
    "  vec4 c4 = vec4(col, 1.);\n"
    "  c4 = over(bloom(p, R, bloom_sigma * S, key_bloom * k), c4);\n"
    "  float a = fract(hue_at(p));\n"
    "  float lit = max(smoothstep(a - .004, a + .004, fuse), k);\n"
    "  c4 = over(tube(p, R, w, sg, 1. + 1.5 * (1. - k) * step(.001, fuse)) * lit, c4);\n"
    "  if (fuse > 0. && fuse < 1.) {\n"
    "    vec2 hp = R * vec2(sin(fuse * 6.2831853), -cos(fuse * 6.2831853));\n"
    "    float hd = length(p - hp);\n"
    "    float head = exp(-hd * hd / (2. * pow(.006 * S, 2.))) + .35 * exp(-hd * hd / (2. * pow(.022 * S, 2.)));\n"
    "    c4.rgb += mix(ramp(1.), vec3(1.), .5) * head;\n"
    "  }\n"
    "  frag = vec4(c4.rgb, 1.);\n"
    "}\n";

static bool bo_init(struct saver_ctx *c) {
    struct bo *s = calloc(1, sizeof *s);
    c->priv = s;
    char head[8192];
    snprintf(head, sizeof head, "#version 300 es\nprecision highp float;\n%s", bro_glsl_ring);
    s->prog = bro_gl_program2(bro_glsl_fullscreen_vs, head, fs_body, "burnout");
    const char *f = c->deck.fire;
    s->fire = !strcmp(f, "spirit") ? 1 : !strcmp(f, "hellfire") ? 2 : !strcmp(f, "palette") ? 3 : 0;
    return s->prog != 0;
}

static void bo_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct bo *s = c->priv;
    saver_bind_target(v);
    double tb = c->T - 11.0;                               // everything has burnt by here
    double x = (t - 1.0) / (tb - 1.0);
    double F = x <= 0 ? 0 : x >= 1 ? 0.7 + (t - tb) * 0.05 : 0.7 * pow(x, 0.9);   // a steady front
    double ashk = bro_smooth(c->T - 9.0, c->T - 3.5, t);  // ash settles into the deck background
    double fuse = bro_smooth(c->T - 3.6, c->T - 1.1, t);
    double k = bro_smooth(c->T - 1.3, c->T - 0.15, t);
    if (t >= c->T) ashk = 1, fuse = 1, k = 1;
    glDisable(GL_BLEND);
    glUseProgram(s->prog);
    bro_gl_ring_uniforms(s->prog, &c->deck);
    glUniform2f(glGetUniformLocation(s->prog, "res"), (float)v->w, (float)v->h);
    glUniform1f(glGetUniformLocation(s->prog, "t"), (float)t);
    glUniform1f(glGetUniformLocation(s->prog, "F"), (float)F);
    glUniform1f(glGetUniformLocation(s->prog, "ashk"), (float)ashk);
    glUniform1f(glGetUniformLocation(s->prog, "fuse"), (float)fuse);
    glUniform1f(glGetUniformLocation(s->prog, "k"), (float)k);
    glUniform1f(glGetUniformLocation(s->prog, "seed"), (float)((c->seed % 1000) * 0.0137 + v->index * 1.3));
    glUniform1i(glGetUniformLocation(s->prog, "fire"), s->fire);
    // ignition points (in units of the short side): spread out, varying per output and run
    float aspect = (float)v->w / v->h, ax = aspect > 1 ? aspect : 1, ay = aspect > 1 ? 1 : 1 / aspect;
    uint32_t r = c->seed * 747796405u + (uint32_t)v->index * 2891336453u + 1;
    float sd[10];
    for (int i = 0; i < 5; i++) {
        sd[i * 2] = (float)(0.1 + 0.8 * saver_hash(&r)) * ax;
        sd[i * 2 + 1] = (float)(0.1 + 0.8 * saver_hash(&r)) * ay;
    }
    glUniform2fv(glGetUniformLocation(s->prog, "seeds"), 5, sd);
    struct bov *bv = v->priv;
    int mode = 2;
    if (bv && bv->map.fb) {
        if (!bv->baked) {   // ignition time per pixel: y-down rows, sampled with q * S / res
            glBindFramebuffer(GL_FRAMEBUFFER, bv->map.fb);
            glViewport(0, 0, v->w, v->h);
            glUniform1i(glGetUniformLocation(s->prog, "mode"), 1);
            glBindVertexArray(saver_empty_vao());
            glDrawArrays(GL_TRIANGLES, 0, 3);
            bv->baked = true;
            saver_bind_target(v);
        }
        mode = 0;
        glActiveTexture(GL_TEXTURE1);
        glBindTexture(GL_TEXTURE_2D, bv->map.tex);
        glUniform1i(glGetUniformLocation(s->prog, "ignmap"), 1);
    }
    glUniform1i(glGetUniformLocation(s->prog, "mode"), mode);
    bool cap = v->cap_tex && ashk < 1;
    glUniform1i(glGetUniformLocation(s->prog, "has_cap"), cap);
    glUniform1i(glGetUniformLocation(s->prog, "cap_bgra"), v->cap_bgra);
    glUniform1i(glGetUniformLocation(s->prog, "cap_yflip"), v->cap_yflip);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, cap ? v->cap_tex : 0);
    glUniform1i(glGetUniformLocation(s->prog, "cap"), 0);
    glBindVertexArray(saver_empty_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);
}

static bool bo_view_init(struct saver_ctx *c, struct saver_view *v) {
    struct bov *bv = calloc(1, sizeof *bv);
    v->priv = bv;
    if (bro_gl_has_ext("GL_EXT_color_buffer_half_float") || bro_gl_has_ext("GL_EXT_color_buffer_float"))
        bro_fbo_make(&bv->map, v->w, v->h, GL_R16F, GL_RED, GL_HALF_FLOAT, GL_LINEAR);
    return true;   // without a renderable float target the shader computes the map per pixel (mode 2)
}

static void bo_view_fini(struct saver_ctx *c, struct saver_view *v) {
    struct bov *bv = v->priv;
    if (!bv) return;
    bro_fbo_free(&bv->map);
    free(bv);
    v->priv = NULL;
}

// the desktop is fully burnt (and the ash has started settling) well before the lock
static bool bo_capture_done(struct saver_ctx *c, double t) { return t > c->T - 9.0; }

static void bo_fini(struct saver_ctx *c) {
    struct bo *s = c->priv;
    if (!s) return;
    glDeleteProgram(s->prog);
    free(s);
    c->priv = NULL;
}

const struct saver_ops saver_burnout = {
    .name = "burnout",
    .title = "Burnout",
    .needs_capture = true,
    .scale_full = 0.75f,
    .scale_chill = 0.5f,
    .init = bo_init,
    .view_init = bo_view_init,
    .view_fini = bo_view_fini,
    .draw = bo_draw,
    .capture_done = bo_capture_done,
    .fini = bo_fini,
};
