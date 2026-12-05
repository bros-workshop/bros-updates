// show.c - "show only" (show.h): the scene engine and the lock screen's settings, without the lock.
// Not part of the bouncer binary: Zone links it, with scene.c, config.c and what those need.
// SPDX-License-Identifier: MIT
#include "show.h"

#include "bouncer.h"
#include "scene.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

// the scene clock's origin: scene_render treats a time <= 0 as "not started"
#define ORIGIN 1000.0
// the moment a still frame shows, as the lock screen's (stage.c)
#define SETTLED 7.0

struct bouncer_show {
    struct config cfg;
    const struct scene_def *def;
};

struct bouncer_show_view {
    struct bouncer_show *show;
    struct scene_rt rt;
    struct scene_inputs in;
    int out_w, out_h;
};

bool is_test_build(void) { return false; }   // util.c asks; there is no password here in any build

struct bouncer_show *bouncer_show_open(const char *scene) {
    const struct scene_def *d = scene_find(scene);
    if (!d || !strcmp(d->kind, "test")) return NULL;
    struct bouncer_show *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->def = d;
    config_defaults(&s->cfg);
    config_load(&s->cfg);
    // the CRT post stack belongs to the lock: without it there is no curvature to render past the edges for
    s->cfg.crt = CRT_OFF;
    memset(s->cfg.crt_fx, 0, sizeof s->cfg.crt_fx);
    return s;
}

void bouncer_show_close(struct bouncer_show *s) { free(s); }

static int clamp_quality(int q) { return q < 0 ? 0 : q > 2 ? 2 : q; }

float bouncer_show_scale(const struct bouncer_show *s, int quality) { return s->def->scale[clamp_quality(quality)]; }

struct bouncer_show_view *bouncer_show_view_new(struct bouncer_show *s, int quality, float seed) {
    struct bouncer_show_view *v = calloc(1, sizeof *v);
    if (!v) return NULL;
    v->show = s;
    v->rt.def = s->def;
    v->rt.quality = clamp_quality(quality);
    v->rt.frozen = s->cfg.less_motion;
    v->in.seed = seed;
    for (int i = 0; i < SCENE_TRAIL; i++) v->in.trail[i][2] = -1;
    return v;
}

unsigned bouncer_show_view_render(struct bouncer_show_view *v, int out_w, int out_h, double t) {
    struct scene_rt *rt = &v->rt;
    if (rt->failed) return 0;
    if (rt->frozen && rt->have_frame && out_w == v->out_w && out_h == v->out_h) return rt->tex;
    v->out_w = out_w;
    v->out_h = out_h;
    double now = ORIGIN + (rt->frozen ? 0 : t);
    rt->t0 = rt->frozen ? ORIGIN - SETTLED : ORIGIN;
    rt->intro_t0 = rt->frozen ? 0 : ORIGIN;   // live: the signs ignite over the first seconds
    // a feedback scene's frame needs its history: 5 s of steps before a still
    if (rt->frozen && rt->def->feedback)
        for (int i = 0; i < 150 && !rt->failed; i++) scene_render(rt, out_w, out_h, now - 5.0 + i / 30.0, &v->in, &v->show->cfg);
    return scene_render(rt, out_w, out_h, now, &v->in, &v->show->cfg) ? rt->tex : 0;
}

void bouncer_show_view_free(struct bouncer_show_view *v) {
    if (!v) return;
    scene_release(&v->rt);
    free(v);
}
