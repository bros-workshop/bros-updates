// BrOS Arcade: the interface every game implements, plus shared visual helpers. SPDX-License-Identifier: MIT
#pragma once
#include "core.h"
#include "gfx.h"

typedef struct { float x, y, w, h; } Rect;

typedef struct {
    double t;          // seconds (wall clock of the shell)
    float detail;      // 1 = full-send, 0.5 = chill (fewer particles, cheaper glow)
    bool preview;      // drawn small on a launcher card
    bool exhibit;      // a self-playing window: frame the action, not the whole arena
    bool covered;      // a shell menu is on top
    bool reduce_motion, numbers;
    float u;           // UI unit (px per logical unit at 1600x900)
} DrawCtx;

typedef struct GameDef {
    const char *id;        // "grind"
    const char *title;     // "Grind"
    const char *genre;     // "Snake"
    const char *blurb;     // one plain line
    const char *over;      // the game-over word ("Bailed.")
    int nmodes;
    const char *modes[3];
    const char *mode_help[3];
    const char *how[4];    // controls cheat lines (shown on pause)
    void *(*create)(uint64_t seed, int mode);
    void (*destroy)(void *);
    void (*tick)(void *, const Input *, Events *);   // fixed 1/120 s
    void (*autopilot)(void *, Input *);              // fill a demo input (attract mode)
    void (*draw)(void *, Gfx *, Rect, const DrawCtx *);       // scene (glows, blooms)
    void (*hud)(void *, Gfx *, Rect, const DrawCtx *);        // crisp layer on top of the CRT pass
    int (*score)(void *);
    int (*level)(void *);
    bool (*over_now)(void *);    // true once the game-over screen may show
    bool (*paused_by_game)(void *); // e.g. a flip animation (ignore input)
    const char *(*over_text)(void *); // optional: the game-over title (who won), else `over`
    bool two_player;                  // WASD = player 1, arrows = player 2 (in its 2-player mode, mode 0)
} GameDef;

extern const GameDef GAME_SKATE, GAME_SURVIVORS;

extern const GameDef GAME_GRIND, GAME_NIGHT, GAME_SHATTER;

// the palette games use for particles spawned during ticks (the shell keeps it current)
extern Palette game_pal;

// ---- particles (visual only; in game units, drawn with an origin + scale) ----
enum { PK_SPARK, PK_SHARD, PK_RING, PK_TEXT, PK_DOT };
typedef struct {
    float x, y, vx, vy, life, max, size, rot, vr, drag;
    Col c;
    int kind;
    char text[16];
} Particle;
#define FX_MAX 900
typedef struct { Particle p[FX_MAX]; int n; Rng rng; } Fx;

void fx_init(Fx *f, uint64_t seed);
void fx_update(Fx *f, float dt);
void fx_sparks(Fx *f, float x, float y, int n, Col c, float speed, float life);
void fx_shards(Fx *f, float x, float y, int n, Col c, float speed, float size);
void fx_ring(Fx *f, float x, float y, Col c, float r1, float life);
void fx_text(Fx *f, float x, float y, const char *s, Col c);
void fx_draw(Fx *f, Gfx *g, float ox, float oy, float scale, float u, float detail);

// ---- shared HUD bits ----
// score block: label over a number, aligned
void hud_number(Gfx *g, float x, float y, const char *label, int value, int align, float u, Col c);
// segmented neon meter (n segments, fill 0..1), deck gradient
void hud_meter(Gfx *g, float x, float y, float w, float h, int n, float fill, float u, bool hot);
