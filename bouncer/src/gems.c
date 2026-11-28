// gems.c - state and curves of the password glyphs (see gems.h). No drawing here.
// SPDX-License-Identifier: MIT
#include "gems.h"

#include <math.h>
#include <string.h>

float gems_spring(float t) {
    if (t <= 0) return 0;
    const float w = GEM_SPRING_W, z = GEM_SPRING_Z;
    float wd = w * sqrtf(1 - z * z);
    return 1 - expf(-z * w * t) * (cosf(wd * t) + z / sqrtf(1 - z * z) * sinf(wd * t));
}

float gems_fx_len(int fx) {
    switch (fx) {
    case GFX_BURN: return GEM_BURN_LEN;
    case GFX_SCATTER: return GEM_SCATTER_LEN;
    case GFX_DROP: return GEM_DROP_LEN;
    case GFX_FUSE: return GEM_FUSE_LEN;
    default: return 0;
    }
}

static float rnd(struct gemrow *r) {
    r->seed = r->seed * 1664525u + 1013904223u;
    return (r->seed >> 8) / 16777216.0f;
}

static void ghost(struct gemrow *r, int slot, int color, int fx, double now) {
    if (r->ngh >= GHOST_MAX) {  // oldest makes room
        memmove(&r->gh[0], &r->gh[1], sizeof r->gh[0] * (GHOST_MAX - 1));
        r->ngh = GHOST_MAX - 1;
    }
    r->gh[r->ngh++] = (struct ghost){now, slot, color, fx, rnd(r)};
}

void gems_add(struct gemrow *r, int slots, int typed_after, double now) {
    int color = r->next_color++;
    if (typed_after > slots || r->n >= GEM_MAX || r->n >= slots) return;
    r->g[r->n++] = (struct gem){now, color};
}

void gems_backspace(struct gemrow *r, int slots, int typed_after, double now) {
    if (typed_after >= slots || r->n == 0) return;  // the removed character was beyond the visible slots
    r->n--;
    ghost(r, r->n, r->g[r->n].color, GFX_BURN, now);
}

void gems_clear(struct gemrow *r, double now, int fx) {
    for (int i = 0; i < r->n; i++) ghost(r, i, r->g[i].color, fx, now);
    r->n = 0;
    r->fuse_t0 = 0;
}

void gems_fuse(struct gemrow *r, double now) { r->fuse_t0 = now; }

void gems_reset(struct gemrow *r) {
    unsigned keep = r->seed;
    memset(r, 0, sizeof *r);
    r->seed = keep ? keep : 0x9e3779b9u;
}

bool gems_animating(const struct gemrow *r, double now, bool pending) {
    if (pending && r->n) return true;  // breathing while PAM checks
    if (r->fuse_t0 > 0 && now - r->fuse_t0 < GEM_FUSE_LEN + 0.05) return true;
    for (int i = 0; i < r->n; i++)
        if (now - r->g[i].born < GEM_SETTLE) return true;
    for (int i = 0; i < r->ngh; i++)
        if (now - r->gh[i].t0 < gems_fx_len(r->gh[i].fx)) return true;
    return false;
}

void gems_gc(struct gemrow *r, double now) {
    int j = 0;
    for (int i = 0; i < r->ngh; i++)
        if (now - r->gh[i].t0 < gems_fx_len(r->gh[i].fx)) r->gh[j++] = r->gh[i];
    r->ngh = j;
}

float gems_placeholder_alpha(const struct gemrow *r, double now) {
    float kmin = 1.f;
    for (int i = 0; i < r->ngh; i++) {
        float k = (float)((now - r->gh[i].t0) / gems_fx_len(r->gh[i].fx));
        if (k < kmin) kmin = k;
    }
    if (kmin >= 1.f) return 1.f;
    float t = (kmin - 0.6f) / 0.4f;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    return t * t * (3 - 2 * t);
}
