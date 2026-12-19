// scene.c - background scenes: the registry (generated from shaders/scene_*.glsl), metadata, and the GL side
// (one program per scene, compiled on first use; reduced-resolution targets per output).
// A scene that fails to compile is marked failed and never retried: the caller shows the wallpaper.
// SPDX-License-Identifier: MIT
#include "scene.h"

#include "bouncer.h"

#include <GLES3/gl3.h>
#include <math.h>
#include <png.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct scene_src {
    const char *name;
    const char *src;
};
#include "prism_digits.h"
#include "scenes_gen.h"  // SCENE_PRELUDE, SCENE_SCANLINES, SCENE_SRCS[]

#define N_SRC ((int)(sizeof SCENE_SRCS / sizeof SCENE_SRCS[0]))
static struct scene_def defs[N_SRC];
static bool defs_ready;

static void parse_meta(struct scene_def *d, const char *name, const char *src) {
    memset(d, 0, sizeof *d);
    snprintf(d->name, sizeof d->name, "%s", name);
    snprintf(d->kind, sizeof d->kind, "hero");
    d->fps = 30;
    d->scale[0] = 0.5f;
    d->scale[1] = 0.6f;
    d->scale[2] = 1.0f;
    d->src = src;
    const char *p = src;
    while (*p) {
        const char *e = strchr(p, '\n');
        size_t len = e ? (size_t)(e - p) : strlen(p);
        if (len < 3 || p[0] != '/' || p[1] != '/') break;  // header = the leading comment lines
        char line[256];
        size_t body = len - 2;
        snprintf(line, sizeof line, "%.*s", (int)(body < 255 ? body : 255), p + 2);
        char *k = line;
        while (*k == ' ') k++;
        char *colon = strchr(k, ':');
        if (colon) {
            *colon = 0;
            char *v = colon + 1;
            while (*v == ' ') v++;
            if (!strcmp(k, "kind")) snprintf(d->kind, sizeof d->kind, "%s", v);
            else if (!strcmp(k, "feedback")) d->feedback = !strncmp(v, "yes", 3) || !strncmp(v, "true", 4);
            else if (!strcmp(k, "title")) snprintf(d->title, sizeof d->title, "%s", v);
            else if (!strcmp(k, "pairs")) snprintf(d->pairs, sizeof d->pairs, "%s", v);
            else if (!strcmp(k, "fps")) {
                int f = atoi(v);
                if (f >= 5 && f <= 60) d->fps = f;
            } else if (!strcmp(k, "scale")) {
                float a, b, c;
                if (sscanf(v, "%f %f %f", &a, &b, &c) == 3 && a > 0.1f && c <= 1.0f) {
                    d->scale[0] = a;
                    d->scale[1] = b;
                    d->scale[2] = c;
                }
            }
        }
        if (!e) break;
        p = e + 1;
    }
}

static void init_defs(void) {
    if (defs_ready) return;
    for (int i = 0; i < N_SRC; i++) parse_meta(&defs[i], SCENE_SRCS[i].name, SCENE_SRCS[i].src);
    defs_ready = true;
}

int scene_count(void) { return N_SRC; }
const struct scene_def *scene_at(int i) {
    init_defs();
    return i >= 0 && i < N_SRC ? &defs[i] : NULL;
}
const struct scene_def *scene_find(const char *name) {
    init_defs();
    if (!name) return NULL;
    for (int i = 0; i < N_SRC; i++)
        if (!strcmp(defs[i].name, name)) return &defs[i];
    return NULL;
}

// ------------------------------------------------------------------------------------------ GL
enum { U_RES, U_TIME, U_INTRO, U_PTR, U_PTRV, U_TRAIL, U_ENERGY, U_ALARM, U_QUALITY, U_RB, U_NRB, U_ACC, U_ACC2, U_BG, U_SEED, U_AMB,
       U_PREV, U_STATE, U_PASS, U_DT, U_FRAME, U_CUT, U_MESH_FACES, U_MESH, U_DIE_GLITCH, U_DIGITS, U_REFLECT, U_REFLECT_PASS, U_WALK, U_PROPS, U_NOISE, U_N };
static const char *UNAMES[U_N] = {"u_res", "u_time", "u_intro", "u_pointer", "u_pointer_v", "u_trail", "u_energy", "u_alarm",
                                  "u_quality", "u_rb", "u_nrb", "u_accent", "u_accent2", "u_bg", "u_seed", "u_ambient",
                                  "u_prev", "u_state", "u_pass", "u_dt", "u_frame",
                                  "u_prism_cut", "u_prism_faces", "u_prism_mesh", "u_die_glitch", "u_prism_digits", "u_prism_reflection", "u_prism_reflection_pass",
                                  "u_market_walk", "u_market_props", "u_lattice"};
struct cached {
    GLuint prog;
    GLint loc[U_N];
    int state;               // 0 untried, 1 ok, -1 failed
    char log[1024];
};
static struct cached cache[N_SRC];
static GLuint empty_vao, digit_atlas;

// Match the prelude's pcg_u and lhash2. Pack all four corners of a cell
// into one unfiltered fetch, leaving interpolation in the shader.
static uint32_t pcg_u(uint32_t v) {
    uint32_t s = v * 747796405u + 2891336453u;
    uint32_t w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u;
    return (w >> 22u) ^ w;
}

// Oil Slick's five octaves drift around (0,0), (17,17), (24,65),
// (-22,149) and (-197,229). One shared table covers the common case.
static GLuint lattice;
static void load_lattice(void) {
    if (lattice) return;
    enum { W = 320, H = 320 };
    float (*cells)[W][4] = malloc(H * sizeof *cells);
    if (!cells) return;  // The shader can always compute the hashes directly.
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++)
            for (int k = 0; k < 4; k++) {
                uint32_t i = x - 256 + (k & 1), j = y - 48 + (k >> 1);
                cells[y][x][k] = (float)pcg_u(i * 1597334677u ^ pcg_u(j)) / 4294967295.f;
            }
    glGenTextures(1, &lattice);
    glBindTexture(GL_TEXTURE_2D, lattice);
    glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA32F, W, H);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, W, H, GL_RGBA, GL_FLOAT, cells);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    free(cells);
}

static bool load_digit_atlas(void) {
    if (digit_atlas) return true;
    png_image png = {.version = PNG_IMAGE_VERSION};
    if (!png_image_begin_read_from_memory(&png, prism_digits_png, sizeof prism_digits_png)) return false;
    png.format = PNG_FORMAT_GRAY;
    unsigned char pixels[320 * 48];
    if (png.width != 320 || png.height != 48 || !png_image_finish_read(&png, NULL, pixels, 0, NULL)) {
        png_image_free(&png);
        return false;
    }
    glGenTextures(1, &digit_atlas);
    glBindTexture(GL_TEXTURE_2D, digit_atlas);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, 320, 48, 0, GL_RED, GL_UNSIGNED_BYTE, pixels);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    png_image_free(&png);
    return true;
}

static const char *VS_FULL =
    "#version 300 es\n"
    "void main() {\n"
    "    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));\n"
    "    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);\n"
    "}\n";

static GLuint compile_one(GLenum type, const char **parts, int n, char *log, size_t logn) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, n, parts, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        glGetShaderInfoLog(s, (GLsizei)logn, NULL, log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}

static struct cached *program_for(const struct scene_def *d) {
    int idx = (int)(d - defs);
    if (idx < 0 || idx >= N_SRC) return NULL;
    struct cached *c = &cache[idx];
    if (c->state) return c->state > 0 ? c : NULL;
    c->state = -1;
    const char *vs_parts[1] = {VS_FULL};
    GLuint vs = compile_one(GL_VERTEX_SHADER, vs_parts, 1, c->log, sizeof c->log);
    if (!vs) {
        LOGE("scene %s: vertex shader: %s", d->name, c->log);
        return NULL;
    }
    bool use_lattice = !strcmp(d->name, "oilslick") || !strcmp(d->name, "prism") || !strcmp(d->name, "rainglass");
    if (use_lattice) load_lattice();
    // the scene's own source keeps its line numbers after a #line directive (errors point into the file)
    const char *fs_parts[6] = {d->feedback ? "#version 300 es\nprecision highp float;\nprecision highp int;\n#define SCENE_FEEDBACK 1\n"
                                           : "#version 300 es\nprecision highp float;\nprecision highp int;\n",
                               use_lattice && lattice ? "#define SCENE_LATTICE 1\n" : "",
                               SCENE_SCANLINES, SCENE_PRELUDE, "\n#line 1\n", d->src};
    GLuint fs = compile_one(GL_FRAGMENT_SHADER, fs_parts, 6, c->log, sizeof c->log);
    if (!fs) {
        glDeleteShader(vs);
        LOGE("scene %s: does not compile: %s", d->name, c->log);
        return NULL;
    }
    c->prog = glCreateProgram();
    glAttachShader(c->prog, vs);
    glAttachShader(c->prog, fs);
    glLinkProgram(c->prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    GLint ok = 0;
    glGetProgramiv(c->prog, GL_LINK_STATUS, &ok);
    if (!ok) {
        glGetProgramInfoLog(c->prog, sizeof c->log, NULL, c->log);
        LOGE("scene %s: does not link: %s", d->name, c->log);
        glDeleteProgram(c->prog);
        c->prog = 0;
        return NULL;
    }
    for (int i = 0; i < U_N; i++) c->loc[i] = glGetUniformLocation(c->prog, UNAMES[i]);
    if (c->loc[U_DIGITS] >= 0 && !load_digit_atlas()) {
        snprintf(c->log, sizeof c->log, "failed to load the embedded engraving texture");
        glDeleteProgram(c->prog);
        c->prog = 0;
        return NULL;
    }
    if (!empty_vao) glGenVertexArrays(1, &empty_vao);
    c->state = 1;
    c->log[0] = 0;
    return c;
}

int scene_check_all(void (*report)(const struct scene_def *d, bool ok, const char *log)) {
    init_defs();
    int bad = 0;
    for (int i = 0; i < N_SRC; i++) {
        struct cached *c = program_for(&defs[i]);
        if (!c) bad++;
        if (report) report(&defs[i], c != NULL, cache[i].log);
    }
    return bad;
}

float scene_intro(const struct scene_rt *rt, double now) {
    if (rt->intro_t0 <= 0) return 1.f;
    return clampf((float)((now - rt->intro_t0) / 2.5), 0, 1);
}

static bool half_float_ok(void) {
    static int ok = -1;
    if (ok < 0) {
        const char *ext = (const char *)glGetString(GL_EXTENSIONS);
        ok = ext && (strstr(ext, "GL_EXT_color_buffer_half_float") || strstr(ext, "GL_EXT_color_buffer_float")) ? 1 : 0;
    }
    return ok;
}

// the feedback state (same size as the display target); cleared to zero
static bool ensure_state(struct scene_rt *rt, int w, int h) {
    if (rt->st_fbo[0] && rt->w == w && rt->h == h) return true;
    bool hf = half_float_ok();
    for (int i = 0; i < 2; i++) {
        if (!rt->st_tex[i]) glGenTextures(1, &rt->st_tex[i]);
        glBindTexture(GL_TEXTURE_2D, rt->st_tex[i]);
        if (hf) glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA16F, w, h, 0, GL_RGBA, GL_HALF_FLOAT, NULL);
        else glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        if (!rt->st_fbo[i]) glGenFramebuffers(1, &rt->st_fbo[i]);
        glBindFramebuffer(GL_FRAMEBUFFER, rt->st_fbo[i]);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, rt->st_tex[i], 0);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
            LOGE("scene: state target %dx%d incomplete", w, h);
            return false;
        }
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
    }
    rt->frame = 0;
    rt->st_cur = 0;
    return true;
}

static bool resize_color_target(GLuint *fbo, GLuint *tex, int w, int h) {
    if (!*tex) glGenTextures(1, tex);
    glBindTexture(GL_TEXTURE_2D, *tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    if (!*fbo) glGenFramebuffers(1, fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, *fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, *tex, 0);
    return glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
}

static bool ensure_target(struct scene_rt *rt, int w, int h) {
    if (rt->fbo && rt->w == w && rt->h == h) return true;
    if (!resize_color_target(&rt->fbo, &rt->tex, w, h)) {
        LOGE("scene: render target %dx%d incomplete", w, h);
        return false;
    }
    rt->w = w;
    rt->h = h;
    rt->have_frame = false;
    return true;
}

static bool ensure_reflection(struct scene_rt *rt, int w, int h) {
    if (rt->reflection_fbo && rt->reflection_w == w && rt->reflection_h == h) return true;
    if (!resize_color_target(&rt->reflection_fbo, &rt->reflection_tex, w, h)) return false;
    rt->reflection_w = w;
    rt->reflection_h = h;
    return true;
}

bool scene_render(struct scene_rt *rt, int out_w, int out_h, double now, const struct scene_inputs *in, const struct config *cfg) {
    if (!rt->def || rt->failed) return false;
    struct cached *c = program_for(rt->def);
    if (!c) {
        rt->failed = true;
        return false;
    }
    int mx, my;   // CRT curvature: render past the frame so the curved picture still covers the glass (gl.c)
    crt_overscan(cfg, out_w, out_h, &mx, &my);
    out_w += 2 * mx;
    out_h += 2 * my;
    int q = rt->quality < 0 ? 0 : rt->quality > 2 ? 2 : rt->quality;
    float s = rt->def->scale[q];
    int w = (int)lroundf(out_w * s), h = (int)lroundf(out_h * s);
    if (w < 16) w = 16;
    if (h < 16) h = 16;
    GLint prev_fb = 0, prev_vp[4];
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glGetIntegerv(GL_VIEWPORT, prev_vp);
    GLboolean scissor = glIsEnabled(GL_SCISSOR_TEST), blend = glIsEnabled(GL_BLEND);
    bool ok = (!rt->def->feedback || ensure_state(rt, w, h)) && ensure_target(rt, w, h);
    bool reflection = c->loc[U_REFLECT] >= 0;
    int rw = (w + 1) / 2, rh = (h + 1) / 2;
    if (ok && reflection && !ensure_reflection(rt, rw, rh)) {
        LOGE("scene: Prism reflection target %dx%d incomplete", rw, rh);
        ok = false;
    }
    if (ok) {
        glViewport(0, 0, w, h);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_BLEND);
        glUseProgram(c->prog);
        if (rt->t0 <= 0) rt->t0 = now;
        glUniform2f(c->loc[U_RES], (float)w, (float)h);
        glUniform1f(c->loc[U_TIME], (float)(now - rt->t0));
        glUniform1f(c->loc[U_INTRO], scene_intro(rt, now));
        glUniform2f(c->loc[U_PTR], in ? in->pointer[0] : 0, in ? in->pointer[1] : 0);
        glUniform2f(c->loc[U_PTRV], in ? in->pointer_v[0] : 0, in ? in->pointer_v[1] : 0);
        float trail[SCENE_TRAIL][4];
        for (int i = 0; i < SCENE_TRAIL; i++) {
            if (in) memcpy(trail[i], in->trail[i], sizeof trail[i]);
            else trail[i][0] = trail[i][1] = trail[i][3] = 0, trail[i][2] = -1;
        }
        glUniform4fv(c->loc[U_TRAIL], SCENE_TRAIL, &trail[0][0]);
        glUniform1f(c->loc[U_ENERGY], in ? in->energy : 0);
        glUniform1f(c->loc[U_ALARM], in ? in->alarm : 0);
        glUniform1i(c->loc[U_QUALITY], q);
        if (c->loc[U_CUT] >= 0) {
            glUniform1i(c->loc[U_CUT], cfg->prism_cut);
            glUniform1i(c->loc[U_DIE_GLITCH], cfg->clock_style == CLK_GLITCH && !cfg->less_motion && !rt->frozen);
            if (cfg->prism_cut == PRISM_MESH) {
                glUniform1i(c->loc[U_MESH_FACES], cfg->prism_mesh.faces);
                glUniform4fv(c->loc[U_MESH], cfg->prism_mesh.faces * 3, &cfg->prism_mesh.vertices[0][0]);
            }
        }
        glUniform1i(c->loc[U_WALK], cfg->nightmarket_walk && !cfg->less_motion && !rt->frozen);
        glUniform1i(c->loc[U_PROPS], cfg->nightmarket_props);
        const struct palette *pal = &cfg->pal;
        float rb[24];
        int n = pal->n_rainbow > 0 ? pal->n_rainbow : 1;
        for (int i = 0; i < 8; i++) {
            const rgba *col = &pal->rainbow[i < n ? i : 0];
            rb[i * 3] = col->r;
            rb[i * 3 + 1] = col->g;
            rb[i * 3 + 2] = col->b;
        }
        glUniform3fv(c->loc[U_RB], 8, rb);
        glUniform1i(c->loc[U_NRB], n);
        glUniform3f(c->loc[U_ACC], pal->accent.r, pal->accent.g, pal->accent.b);
        glUniform3f(c->loc[U_ACC2], pal->accent2.r, pal->accent2.g, pal->accent2.b);
        glUniform3f(c->loc[U_BG], pal->bg.r, pal->bg.g, pal->bg.b);
        glUniform1f(c->loc[U_SEED], in ? in->seed : 0);
        glUniform1i(c->loc[U_AMB], rt->ambient ? 1 : 0);
        glBindVertexArray(empty_vao);
        if (rt->def->feedback) {
            // state pass: read the previous state (unit 1), write the next one; then the display pass reads it
            float dt = rt->last > 0 ? (float)(now - rt->last) : 1.f / 30;
            if (dt <= 0 || dt > 0.1f) dt = dt <= 0 ? 1.f / 60 : 0.1f;
            int nxt = rt->st_cur ^ 1;
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(GL_TEXTURE_2D, rt->st_tex[rt->st_cur]);
            glUniform1i(c->loc[U_PREV], 1);
            glUniform1i(c->loc[U_STATE], 1);
            glUniform1f(c->loc[U_DT], dt);
            glUniform1i(c->loc[U_FRAME], (int)rt->frame);
            glUniform1i(c->loc[U_PASS], 0);
            glBindFramebuffer(GL_FRAMEBUFFER, rt->st_fbo[nxt]);
            glDrawArrays(GL_TRIANGLES, 0, 3);
            rt->st_cur = nxt;
            rt->frame++;
            glBindTexture(GL_TEXTURE_2D, rt->st_tex[rt->st_cur]);
            glUniform1i(c->loc[U_PASS], 1);
            glActiveTexture(GL_TEXTURE0);
        }
        if (c->loc[U_NOISE] >= 0) {
            glActiveTexture(GL_TEXTURE3);
            glBindTexture(GL_TEXTURE_2D, lattice);
            glUniform1i(c->loc[U_NOISE], 3);
            glActiveTexture(GL_TEXTURE0);
        }
        if (reflection) {
            glActiveTexture(GL_TEXTURE2);
            glBindTexture(GL_TEXTURE_2D, digit_atlas);
            glUniform1i(c->loc[U_DIGITS], 2);
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, 0);
            glUniform1i(c->loc[U_REFLECT], 0);
            glUniform1i(c->loc[U_REFLECT_PASS], 1);
            glUniform2f(c->loc[U_RES], (float)rw, (float)rh);
            glViewport(0, 0, rw, rh);
            glBindFramebuffer(GL_FRAMEBUFFER, rt->reflection_fbo);
            glDrawArrays(GL_TRIANGLES, 0, 3);
            glUniform1i(c->loc[U_REFLECT_PASS], 0);
            glUniform2f(c->loc[U_RES], (float)w, (float)h);
            glViewport(0, 0, w, h);
            glBindTexture(GL_TEXTURE_2D, rt->reflection_tex);
        }
        glBindFramebuffer(GL_FRAMEBUFFER, rt->fbo);
        glDrawArrays(GL_TRIANGLES, 0, 3);
        rt->have_frame = true;
        rt->last = now;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    glViewport(prev_vp[0], prev_vp[1], prev_vp[2], prev_vp[3]);
    if (scissor) glEnable(GL_SCISSOR_TEST);
    if (blend) glEnable(GL_BLEND);
    return ok;
}

void scene_release(struct scene_rt *rt) {
    if (rt->reflection_fbo) glDeleteFramebuffers(1, &rt->reflection_fbo);
    if (rt->reflection_tex) glDeleteTextures(1, &rt->reflection_tex);
    rt->reflection_fbo = rt->reflection_tex = 0;
    rt->reflection_w = rt->reflection_h = 0;
    if (rt->fbo) glDeleteFramebuffers(1, &rt->fbo);
    if (rt->tex) glDeleteTextures(1, &rt->tex);
    for (int i = 0; i < 2; i++) {
        if (rt->st_fbo[i]) glDeleteFramebuffers(1, &rt->st_fbo[i]);
        if (rt->st_tex[i]) glDeleteTextures(1, &rt->st_tex[i]);
        rt->st_fbo[i] = rt->st_tex[i] = 0;
    }
    rt->fbo = rt->tex = 0;
    rt->w = rt->h = 0;
    rt->have_frame = false;
}
