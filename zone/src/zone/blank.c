// blank.c - Lift's baseline for the zone.* scenarios: the same overlay surfaces, one opaque frame of the deck
// background, then no more frames (static). B - A = what the animation itself costs. Not offered to users.
// SPDX-License-Identifier: MIT
#include "saver.h"

static bool bl_init(struct saver_ctx *c) { return true; }
static void bl_draw(struct saver_ctx *c, struct saver_view *v, double t, double dt) {
    saver_bind_target(v);
    glClearColor(c->deck.bg.r, c->deck.bg.g, c->deck.bg.b, 1);
    glClear(GL_COLOR_BUFFER_BIT);
}
static void bl_fini(struct saver_ctx *c) {}

const struct saver_ops saver_blank = {
    .name = "blank",
    .title = "Blank (Lift baseline)",
    .opt_in = true,
    .static_frame = true,
    .scale_full = 0.25f,
    .scale_chill = 0.25f,
    .init = bl_init,
    .draw = bl_draw,
    .fini = bl_fini,
};
