// gems.h - the password glyphs ("gems"): one per typed character (up to what fits, exactly what dots
// would show), each with its own birth time so fast typing overlaps springs. Purely cosmetic: input is
// accepted before any of this runs, and nothing animates once the last spring and glow have settled.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>

#define GEM_MAX 48
#define GHOST_MAX 64

enum gem_shape { GEM_DOT = 0, GEM_HEX = 1, GEM_DIAMOND = 2 };
enum gem_fx { GFX_ALIVE = 0, GFX_BURN = 1, GFX_SCATTER = 2, GFX_DROP = 3, GFX_FUSE = 4 };

struct gem {
    double born;
    int color;               // index into the deck rainbow
};

struct ghost {               // a gem that is leaving (backspace, clear, wrong password)
    double t0;
    int slot, color, fx;
    float seed;
};

struct gemrow {
    struct gem g[GEM_MAX];
    int n;                   // gems on screen (= min(typed, slots))
    struct ghost gh[GHOST_MAX];
    int ngh;
    int next_color;          // every keystroke takes the next rainbow color
    double fuse_t0;          // success: the row fuses into a sweep of light (0 = not yet)
    unsigned seed;
};

// Timings and spring constants (also documented in README "Password gems" for the greeter to mirror).
#define GEM_SPRING_W 30.0f     // rad/s
#define GEM_SPRING_Z 0.42f     // damping ratio: ~23 % overshoot, settled (2 %) in ~0.32 s
#define GEM_FLASH_TAU 0.07f    // s, birth flash decay
#define GEM_GLOW_TAU 0.30f     // s, glow decay after landing
#define GEM_GLOW_REST 0.22f    // resting glow
#define GEM_BURN_LEN 0.38f     // s, backspace: the last gem shatters and burns off
#define GEM_SCATTER_LEN 0.42f  // s, clear-all
#define GEM_DROP_LEN 0.55f     // s, wrong password: drop + desaturate
#define GEM_FUSE_LEN 0.30f     // s, success: fuse into a sweep of light
#define GEM_SETTLE 0.9f        // s after the newest birth: everything is static again

void gems_add(struct gemrow *r, int slots, int typed_after, double now);
void gems_backspace(struct gemrow *r, int slots, int typed_after, double now);
void gems_clear(struct gemrow *r, double now, int fx);
void gems_fuse(struct gemrow *r, double now);
void gems_reset(struct gemrow *r);
bool gems_animating(const struct gemrow *r, double now, bool pending);
void gems_gc(struct gemrow *r, double now);
float gems_spring(float t);    // 0 -> overshoot -> 1
float gems_fx_len(int fx);
float gems_placeholder_alpha(const struct gemrow *r, double now);  // fades in as leaving glyphs finish
