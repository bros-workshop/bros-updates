// starfield.c - "flying through stars with a hint of the rainbow". Stars are instanced streak quads whose
// positions are a pure function of time (no state), so any frame can be rendered directly.
// The lock approach: the flight slows to a halt while every star glides along its own bearing onto the
// deck's ring, taking the ring's color at that angle; the stars dissolve into the tube and the frame
// settles exactly on Drop In's keyframe (bg + bloom + rainbow ring) - which is what the lock captures.
// SPDX-License-Identifier: MIT
#include "saver.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define APPROACH 9.0      // seconds before T where the slow-down + convergence starts
#define NEAR_Z 0.04
#define FAR_Z 1.0

struct sf {
    GLuint prog_bg, prog_star, prog_tube, vbo, vao;
    int n;
    double *dist_t;       // integrated distance table (per 1/120 s)
    int ndist;
};

static double speed(const struct saver_ctx *c, double t) {
    double cruise = c->level == BRO_CHILL ? 0.22 : 0.30;
    double v = 0.04 + (cruise - 0.04) * bro_smooth(0, 5.0, t);
    v *= 1.0 + 0.16 * sin(t * 2 * M_PI / 13.0) * bro_smooth(4, 8, t);
    double a0 = c->T - APPROACH;
    v *= 1.0 - bro_smooth(a0, a0 + APPROACH * 0.72, t) * 0.985;
    return v;
}

static double dist_at(struct sf *s, double t) {
    if (t <= 0) return 0;
    double fi = t * 120.0;
    int i = (int)fi;
    if (i >= s->ndist - 1) return s->dist_t[s->ndist - 1];
    double f = fi - i;
    return s->dist_t[i] * (1 - f) + s->dist_t[i + 1] * f;
}

static const char *bg_fs =
    "uniform vec2 res; uniform float t, fade, k, neb, seed, dist;\n"
    "uniform vec3 acc1, acc2;\n"
    "in vec2 uv; out vec4 frag;\n"
    // far dust: a tiny twinkling star per grid cell, drifting outward with the flight (parallax)
    "float fbm3(vec2 p) { float s = 0., a = .5; for (int i = 0; i < 3; i++) { s += a * vnoise(p); p = p * 2.03 + 17.1; a *= .5; } return s * 1.14; }\n"
    "float dust(vec2 q, float scale, float drift, float s) {\n"
    "  float r = length(q); vec2 dir = q / max(r, 1e-4);\n"
    "  vec2 qq = dir * (r * exp(-drift)) * scale;\n"
    "  vec2 cell = floor(qq), f = fract(qq);\n"
    "  vec2 h = hash22(cell + s);\n"
    "  float d = length(f - (.2 + .6 * h));\n"
    "  float on = step(.72, hash12(cell * 1.7 + s));\n"
    "  float tw = .65 + .35 * sin(t * (1.3 + 2.5 * h.x) + h.y * 40.);\n"
    "  return on * tw * exp(-d * d * scale * 45.);\n"
    "}\n"
    "void main() {\n"
    "  vec2 px = vec2(gl_FragCoord.x, res.y - gl_FragCoord.y);\n"
    "  float S = min(res.x, res.y); vec2 p = px - res * .5;\n"
    "  vec2 q = p / S;\n"
    // nebula: slow fbm clouds tinted by the accents with a faint rainbow drift
    "  float n1 = fbm3(q * 1.5 + vec2(t * .010, -t * .006) + seed);\n"
    "  float n2 = fbm3(q * 2.6 - vec2(t * .008, t * .011) + seed * 1.7);\n"
    "  float cloud = smoothstep(.42, .95, n1) * .8 + smoothstep(.55, 1., n2) * .5;\n"
    "  vec3 tint = mix(acc1, acc2, smoothstep(.2, .8, n2));\n"
    "  tint = mix(tint, rainbow(n1 * .8 + t * .004 + seed), .3);\n"
    "  float vig = 1. - .40 * (1. - k) * smoothstep(.3, 1.1, length(q));\n"
    "  vec3 col = bg * vig + tint * cloud * .15 * neb;\n"
    "  float ds = dust(q, 34., dist * .3, seed) * .9;\n"
    "  col += vec3(.85, .9, 1.) * ds * neb;\n"
    "  vec4 c = vec4(col, 1.);\n"
    "  float R = ring_r * S, bs = bloom_sigma * S;\n"
    "  c = over(bloom(p, R, bs, key_bloom * k), c);\n"
    "  frag = c * fade;\n"
    "}\n";

static const char *tube_fs =
    "uniform vec2 res; uniform float k;\n"
    "in vec2 uv; out vec4 frag;\n"
    "void main() {\n"
    "  vec2 px = vec2(gl_FragCoord.x, res.y - gl_FragCoord.y);\n"
    "  float S = min(res.x, res.y); vec2 p = px - res * .5;\n"
    "  frag = tube(p, ring_r * S, max(2., ring_w * S), glow_sigma * S, 1.) * k;\n"
    "}\n";

static const char *star_vs =
    "#version 300 es\n"
    "precision highp float;\n"
    "layout(location = 0) in vec4 a0;   // x, y (world), z0, hue\n"
    "layout(location = 1) in vec4 a1;   // size, tint, delay, kind\n"
    "uniform vec2 res; uniform float dist, v, w, fade, streak_k, S;\n"
    "uniform float ring_r;\n"
    "uniform vec3 stops[8]; uniform int nstops;\n"
    "out vec2 lp; out float seglen; out float hw; out vec3 col; out float bri;\n"
    "vec3 rainbow(float t) {\n"
    "  t = fract(t) * float(nstops); int i = int(floor(t)); float f = fract(t);\n"
    "  f = f * f * (3. - 2. * f) * .35 + f * .65;\n"
    "  return mix(stops[i], stops[(i + 1) % nstops], f);\n"
    "}\n"
    "float ease(float x) { x = clamp(x, 0., 1.); return x * x * (3. - 2. * x); }\n"
    "void main() {\n"
    "  float span = " "0.96" ";\n"
    "  float z = 0.04 + mod(a0.z - dist, span);\n"
    "  float zt = min(z + v * streak_k * (a1.w > .5 ? 2.2 : 1.), 1.0);\n"
    "  float f = .5 * length(res) * .62;\n"
    "  vec2 dir = normalize(a0.xy + 1e-6);\n"
    "  vec2 head = a0.xy / z * f, tail = a0.xy / zt * f;\n"
    "  vec2 target = dir * ring_r * S;\n"
    // convergence: about half the stars glide (on a slight spiral) along their own bearing onto the ring,
    // the others fade out of the way
    "  bool conv = a1.z < .5;\n"
    "  float wi = conv ? clamp((w - a1.z * .9) / .55, 0., 1.) : 0.;\n"
    "  float e = ease(wi), et = ease(max(wi - .05, 0.));\n"
    "  float sw = .55 * sin(3.14159 * e), swt = .55 * sin(3.14159 * et);\n"
    "  vec2 hm = mix(head, target, e), tm = mix(tail, target, et);\n"
    "  head = mat2(cos(sw), sin(sw), -sin(sw), cos(sw)) * hm;\n"
    "  tail = mat2(cos(swt), sin(swt), -sin(swt), cos(swt)) * tm;\n"
    "  float near_fade = smoothstep(0.04, 0.10, z);\n"
    "  float far_fade = 1. - smoothstep(0.72, 0.98, z);\n"
    "  float b = (0.10 + 0.90 * pow(1. - z, 1.6)) * near_fade * far_fade;\n"
    "  if (conv) b = mix(b, .55 + .35 * a1.y, e * smoothstep(0., .25, b + .2));\n"
    "  else b *= 1. - smoothstep(0., .55, w);\n"
    "  b *= 1. - smoothstep(.86, 1., wi);\n"
    "  float size = clamp(a1.x * S * .0011 / max(z, .14), .55, 3.2 * S / 1080.);\n"
    "  size = mix(size, max(1., .0042 * S), e);\n"
    "  vec3 hue = rainbow(a0.w);\n"
    "  vec3 c = mix(vec3(1.), hue, a1.y);\n"
    "  vec3 ringc = rainbow(atan(dir.x, -dir.y) / 6.2831853);\n"
    "  col = mix(c, mix(ringc, vec3(1.), .3), smoothstep(.1, .8, e));\n"
    "  bri = b * fade;\n"
    // quad around the segment tail->head
    "  vec2 d = head - tail; float L = length(d);\n"
    "  vec2 ax = L > .01 ? d / L : vec2(1., 0.); vec2 ay = vec2(-ax.y, ax.x);\n"
    "  hw = size * 3.;\n"
    "  int id = gl_VertexID;\n"
    "  float sx = (id == 1 || id == 3) ? 1. : 0.; float sy = (id >= 2) ? 1. : -1.;\n"
    "  vec2 pos = mix(tail - ax * hw, head + ax * hw, sx) + ay * hw * sy;\n"
    "  lp = vec2(mix(-hw, L + hw, sx), hw * sy);\n"
    "  seglen = L;\n"
    "  vec2 px = pos + res * .5;\n"
    "  gl_Position = vec4(px.x / res.x * 2. - 1., 1. - px.y / res.y * 2., 0., 1.);\n"
    "  gl_PointSize = 1.;\n"
    "}\n";

static const char *star_fs =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 lp; in float seglen; in float hw; in vec3 col; in float bri;\n"
    "out vec4 frag;\n"
    "void main() {\n"
    "  float s = clamp(lp.x, 0., seglen);\n"
    "  float d = length(vec2(lp.x - s, lp.y));\n"
    "  float sg = hw / 3. * .62;\n"
    "  float core = exp(-d * d / (2. * sg * sg));\n"
    "  float glow = .22 * exp(-d * d / (2. * pow(sg * 2.6, 2.)));\n"
    "  float along = seglen > .5 ? mix(.18, 1., pow(s / seglen, 1.4)) : 1.;\n"
    "  float i = (core + glow) * along * bri;\n"
    "  vec3 c = mix(col, vec3(1.), core * .35) * i;\n"
    "  frag = vec4(c, clamp(i, 0., 1.));\n"
    "}\n";

static bool sf_init(struct saver_ctx *c) {
    struct sf *s = calloc(1, sizeof *s);
    c->priv = s;
    char head[8192];
    snprintf(head, sizeof head, "#version 300 es\nprecision highp float;\n%s", bro_glsl_ring);
    s->prog_bg = bro_gl_program2(bro_glsl_fullscreen_vs, head, bg_fs, "starfield-bg");
    s->prog_tube = bro_gl_program2(bro_glsl_fullscreen_vs, head, tube_fs, "starfield-tube");
    s->prog_star = bro_gl_program(star_vs, star_fs, "starfield-star");
    if (!s->prog_bg || !s->prog_tube || !s->prog_star) return false;

    s->n = c->level == BRO_CHILL ? 900 : 1700;
    float *data = malloc(sizeof(float) * 8 * (size_t)s->n);
    uint32_t st = c->seed ? c->seed : 0x5eed1234u;
    for (int i = 0; i < s->n; i++) {
        float *d = data + i * 8;
        // uniform over a box that covers the screen at the far plane (and more, for the convergence)
        double x, y;
        do {
            x = (saver_hash(&st) * 2 - 1) * 1.15;
            y = (saver_hash(&st) * 2 - 1) * 1.15;
        } while (x * x + y * y < 0.0004);
        d[0] = (float)x;
        d[1] = (float)y;
        d[2] = (float)saver_hash(&st);
        d[3] = (float)saver_hash(&st);                      // hue position along the deck rainbow
        bool comet = saver_hash(&st) < 0.035;
        d[4] = (float)(0.6 + 0.9 * saver_hash(&st)) * (comet ? 1.5f : 1.f);
        d[5] = comet ? 0.85f : (float)(0.12 + 0.38 * pow(saver_hash(&st), 1.5));   // "a hint of the rainbow"
        d[6] = (float)saver_hash(&st);                      // convergence delay
        d[7] = comet ? 1.f : 0.f;
    }
    glGenVertexArrays(1, &s->vao);
    glBindVertexArray(s->vao);
    glGenBuffers(1, &s->vbo);
    glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof(float) * 8 * (size_t)s->n, data, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 32, (void *)0);
    glVertexAttribDivisor(0, 1);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, 32, (void *)16);
    glVertexAttribDivisor(1, 1);
    glBindVertexArray(0);
    free(data);

    // integrate the speed profile once (deterministic, any t can be rendered directly)
    double tmax = c->T + 30;
    s->ndist = (int)(tmax * 120) + 2;
    s->dist_t = malloc(sizeof(double) * (size_t)s->ndist);
    double acc = 0;
    for (int i = 0; i < s->ndist; i++) {
        s->dist_t[i] = acc;
        acc += speed(c, i / 120.0) / 120.0;
    }
    return true;
}

static void sf_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct sf *s = c->priv;
    saver_bind_target(v);
    float fade = saver_fade(c, t);
    double a0 = c->T - APPROACH;
    float w = (float)bro_smooth(a0 + 1.0, c->T - 0.6, t);        // convergence progress
    float k = (float)bro_smooth(c->T - 2.8, c->T - 0.25, t);       // ring + bloom strength
    float neb = 1.f - (float)bro_smooth(a0, c->T - 1.5, t);
    if (t >= c->T) {
        w = 1;
        k = 1;
        neb = 0;
        fade = 1;
    }
    float S = (float)(v->w < v->h ? v->w : v->h);
    glDisable(GL_BLEND);
    glUseProgram(s->prog_bg);
    bro_gl_ring_uniforms(s->prog_bg, &c->deck);
    glUniform2f(glGetUniformLocation(s->prog_bg, "res"), (float)v->w, (float)v->h);
    glUniform1f(glGetUniformLocation(s->prog_bg, "t"), (float)t);
    glUniform1f(glGetUniformLocation(s->prog_bg, "fade"), fade);
    glUniform1f(glGetUniformLocation(s->prog_bg, "k"), k);
    glUniform1f(glGetUniformLocation(s->prog_bg, "neb"), neb);
    glUniform1f(glGetUniformLocation(s->prog_bg, "dist"), (float)dist_at(s, t));
    glUniform1f(glGetUniformLocation(s->prog_bg, "seed"), (float)(v->index * 3.7 + (c->seed % 97) * 0.13));
    glUniform3f(glGetUniformLocation(s->prog_bg, "acc1"), c->deck.accent.r, c->deck.accent.g, c->deck.accent.b);
    glUniform3f(glGetUniformLocation(s->prog_bg, "acc2"), c->deck.accent2.r, c->deck.accent2.g, c->deck.accent2.b);
    glBindVertexArray(saver_empty_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);

    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    if (w < 0.999f) {
        glUseProgram(s->prog_star);
        bro_gl_ring_uniforms(s->prog_star, &c->deck);
        glUniform2f(glGetUniformLocation(s->prog_star, "res"), (float)v->w, (float)v->h);
        glUniform1f(glGetUniformLocation(s->prog_star, "dist"), (float)dist_at(s, t));
        glUniform1f(glGetUniformLocation(s->prog_star, "v"), (float)speed(c, t));
        glUniform1f(glGetUniformLocation(s->prog_star, "w"), w);
        glUniform1f(glGetUniformLocation(s->prog_star, "fade"), fade);
        glUniform1f(glGetUniformLocation(s->prog_star, "streak_k"), 0.11f);
        glUniform1f(glGetUniformLocation(s->prog_star, "S"), S);
        glBindVertexArray(s->vao);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, s->n);
    }
    if (k > 0) {
        glUseProgram(s->prog_tube);
        bro_gl_ring_uniforms(s->prog_tube, &c->deck);
        glUniform2f(glGetUniformLocation(s->prog_tube, "res"), (float)v->w, (float)v->h);
        glUniform1f(glGetUniformLocation(s->prog_tube, "k"), k);
        glBindVertexArray(saver_empty_vao());
        glDrawArrays(GL_TRIANGLES, 0, 3);
    }
    glDisable(GL_BLEND);
    glBindVertexArray(0);
}

static void sf_fini(struct saver_ctx *c) {
    struct sf *s = c->priv;
    if (!s) return;
    glDeleteProgram(s->prog_bg);
    glDeleteProgram(s->prog_star);
    glDeleteProgram(s->prog_tube);
    glDeleteBuffers(1, &s->vbo);
    glDeleteVertexArrays(1, &s->vao);
    free(s->dist_t);
    free(s);
    c->priv = NULL;
}

const struct saver_ops saver_starfield = {
    .name = "starfield",
    .title = "Starfield",
    .scale_full = 0.6f,
    .scale_chill = 0.4f,
    .init = sf_init,
    .draw = sf_draw,
    .fini = sf_fini,
};
