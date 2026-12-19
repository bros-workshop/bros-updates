// BrOS Arcade: shared types for the shell and the games (no GL here).
// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <math.h>

// ---- deterministic RNG (xorshift64*) ----
typedef struct { uint64_t s; } Rng;
static inline void rng_seed(Rng *r, uint64_t seed) { r->s = seed ? seed * 0x9E3779B97F4A7C15ULL : 0x1234567ULL; }
static inline uint64_t rng_u64(Rng *r) {
    uint64_t x = r->s;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    r->s = x;
    return x * 0x2545F4914F6CDD1DULL;
}
static inline int rng_int(Rng *r, int n) { return n > 0 ? (int)(rng_u64(r) % (uint64_t)n) : 0; }
static inline float rng_f(Rng *r) { return (float)((rng_u64(r) >> 40) / (double)(1ULL << 24)); }
static inline float rng_range(Rng *r, float a, float b) { return a + (b - a) * rng_f(r); }

// ---- input: what a game sees each tick ----
enum { DIR_NONE = -1, DIR_RIGHT = 0, DIR_DOWN = 1, DIR_LEFT = 2, DIR_UP = 3 };
static const int DIR_DX[4] = {1, 0, -1, 0};
static const int DIR_DY[4] = {0, 1, 0, -1};
static inline int dir_opposite(int d) { return d < 0 ? d : (d + 2) & 3; }

enum {
    ACT_UP, ACT_DOWN, ACT_LEFT, ACT_RIGHT,
    ACT_A,       // primary: confirm / launch / "send it"
    ACT_B,       // back
    ACT_PAUSE,
    ACT_COUNT
};
typedef struct {
    bool held[ACT_COUNT];
    bool pressed[ACT_COUNT];   // edge this tick
    int turn;                  // most recent direction pressed this tick (DIR_*), for grid games
    int turn2;                 // player 2's direction + 1 (0 = none; zero-initialized inputs stay "none")
    float mouse_x;             // pointer x in game-normalized units (0..1 of the play area), <0 = none
    bool mouse_moved;
    bool click;
    float stick_x, stick_y;   // continuous movement, independent of menu direction
} Input;

// ---- game events → shell (sound, shake, popups) ----
enum { EV_NONE, EV_EAT, EV_BONUS, EV_DIE, EV_LEVEL, EV_POWER, EV_HIT, EV_BREAK, EV_TURN, EV_WRAP, EV_FLIP, EV_BUST, EV_LIFE, EV_OVER, EV_CAST, EV_STASH };
typedef struct { int type; float x, y; int value; } Event;
#define EV_MAX 32
typedef struct { Event e[EV_MAX]; int n; } Events;
static inline void ev_push(Events *q, int type, float x, float y, int value) {
    if (q->n < EV_MAX) q->e[q->n++] = (Event){type, x, y, value};
}

static inline float clampf(float v, float a, float b) { return v < a ? a : v > b ? b : v; }
static inline float lerpf(float a, float b, float t) { return a + (b - a) * t; }
static inline float smooth01(float t) { t = clampf(t, 0, 1); return t * t * (3 - 2 * t); }
// damped spring pop 0→1 with overshoot (Peace Out's entrance feel)
static inline float spring_pop(float t, float k, float zeta) {
    if (t <= 0) return 0;
    float w = k, z = zeta;
    float wd = w * sqrtf(fmaxf(1 - z * z, 1e-4f));
    return 1 - expf(-z * w * t) * (cosf(wd * t) + z * w / wd * sinf(wd * t));
}
