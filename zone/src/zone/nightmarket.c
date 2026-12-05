// nightmarket.c - the lock screen's Night Market as a screensaver. The street is drawn by Bouncer's own
// scene engine and shader (bouncer/src/show.h, "show only": no lock, no password), with the lock screen's
// colors, camera move, props and less-motion setting; this file only fades it in over the desktop and puts
// it on Zone's surfaces. At the hand-off the last frame holds, and the lock captures it.
// SPDX-License-Identifier: MIT
#include "saver.h"

#include "show.h"

#include <math.h>
#include <stdlib.h>

// the scene's own render scales (the shader's header), as surface scales: the compositor upscales
#define SCALE_FULL 0.52f
#define SCALE_CHILL 0.38f

struct nm {
    struct bouncer_show *show;
    GLuint prog;
    GLint res, fade;   // the blit samples texture unit 0
};

static int quality(const struct saver_ctx *c) { return c->level == BRO_CHILL ? 0 : 1; }

static const char *blit_fs =
    "#version 300 es\n"
    "precision highp float;\n"
    "uniform sampler2D scene; uniform vec2 res; uniform float fade;\n"
    "out vec4 frag;\n"
    "void main() { frag = vec4(texture(scene, gl_FragCoord.xy / res).rgb * fade, fade); }\n";

static void nm_fini(struct saver_ctx *c) {
    struct nm *s = c->priv;
    if (!s) return;
    if (s->prog) glDeleteProgram(s->prog);
    bouncer_show_close(s->show);
    free(s);
    c->priv = NULL;
}

static bool nm_init(struct saver_ctx *c) {
    struct nm *s = calloc(1, sizeof *s);
    if (!s) return false;
    c->priv = s;
    s->show = bouncer_show_open("nightmarket");
    s->prog = bro_gl_program(bro_glsl_fullscreen_vs, blit_fs, "nightmarket");
    if (!s->show || !s->prog) {
        nm_fini(c);
        return false;
    }
    s->res = glGetUniformLocation(s->prog, "res");
    s->fade = glGetUniformLocation(s->prog, "fade");
    glUseProgram(s->prog);
    glUniform1i(glGetUniformLocation(s->prog, "scene"), 0);
    // a shader that will not compile must fail here, so the watcher locks without a saver
    struct bouncer_show_view *probe = bouncer_show_view_new(s->show, quality(c), 0);
    bool ok = probe && bouncer_show_view_render(probe, 64, 64, 0) != 0;
    bouncer_show_view_free(probe);
    if (!ok) nm_fini(c);
    return ok;
}

static bool nm_view_init(struct saver_ctx *c, struct saver_view *v) {
    struct nm *s = c->priv;
    // each monitor its own moment of the street: signs flicker and rain drops fall independently
    float seed = (float)((c->seed + (uint32_t)v->index * 271u) % 1000u) / 1000.f;
    v->priv = bouncer_show_view_new(s->show, quality(c), seed);
    return v->priv != NULL;
}

static void nm_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    struct nm *s = c->priv;
    if (!v->priv && !nm_view_init(c, v)) return;
    // v->w is the surface at the scene's scale, except for the hand-off still, which is drawn at full size
    float k = t >= c->T ? 1.f : bouncer_show_scale(s->show, quality(c));
    unsigned tex = bouncer_show_view_render(v->priv, (int)lroundf(v->w / k), (int)lroundf(v->h / k), t < c->T ? t : c->T);
    float fade = t >= c->T ? 1.f : saver_fade(c, t);
    saver_bind_target(v);
    if (!tex) {
        glClearColor(c->deck.bg.r * fade, c->deck.bg.g * fade, c->deck.bg.b * fade, fade);
        glClear(GL_COLOR_BUFFER_BIT);
        return;
    }
    glDisable(GL_BLEND);
    glUseProgram(s->prog);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform2f(s->res, (float)v->w, (float)v->h);
    glUniform1f(s->fade, fade);
    glBindVertexArray(saver_empty_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glBindTexture(GL_TEXTURE_2D, 0);
    glBindVertexArray(0);
}

static void nm_view_fini(struct saver_ctx *c, struct saver_view *v) {
    bouncer_show_view_free(v->priv);
    v->priv = NULL;
}

const struct saver_ops saver_nightmarket = {
    .name = "nightmarket",
    .title = "Night Market",
    .scale_full = SCALE_FULL,
    .scale_chill = SCALE_CHILL,
    .init = nm_init,
    .view_init = nm_view_init,
    .draw = nm_draw,
    .view_fini = nm_view_fini,
    .fini = nm_fini,
};
