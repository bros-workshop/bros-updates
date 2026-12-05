// saver_common.c - registry + helpers for savers.
// SPDX-License-Identifier: MIT
#include "saver.h"

#include <string.h>

static const struct saver_ops *all[] = {&saver_starfield, &saver_plasma, &saver_burnout, &saver_nightmarket, &saver_glitch, &saver_blank};

const struct saver_ops *saver_find(const char *name) {
    if (!name) return NULL;
    if (!strcmp(name, "night market")) name = "nightmarket";   // zone.toml and `preview "night market"`
    for (size_t i = 0; i < sizeof all / sizeof *all; i++)
        if (!strcmp(all[i]->name, name)) return all[i];
    return NULL;
}

const char *saver_list(void) { return "starfield plasma burnout nightmarket glitch"; }

void saver_bind_target(struct saver_view *v) {
    glBindFramebuffer(GL_FRAMEBUFFER, v->fb);
    glViewport(0, 0, v->w, v->h);
}

GLuint saver_empty_vao(void) {
    static GLuint vao;
    if (!vao) glGenVertexArrays(1, &vao);
    return vao;
}

float saver_fade(const struct saver_ctx *c, double t) {
    if (c->fade_in <= 0) return 1;
    return (float)bro_smooth(0, c->fade_in, t);
}

double saver_hash(uint32_t *s) {
    uint32_t x = *s ? *s : 0x9e3779b9u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *s = x;
    return (x >> 8) / 16777216.0;
}
