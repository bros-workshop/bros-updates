// Grind (snake genre) - pure game logic, fixed 120 Hz ticks, deterministic. SPDX-License-Identifier: MIT
#pragma once
#include "core.h"

#define GR_W 32
#define GR_H 18
#define GR_MAX (GR_W * GR_H)
#define GR_DT (1.0f / 120.0f)
#define GR_MULT_WINDOW 3.0f
#define GR_MULT_MAX 5
#define GR_BONUS_TIME 6.0f

enum { GRIND_WALLS = 0, GRIND_INFINITE = 1 };

typedef struct { int8_t x, y; } Cell;

typedef struct {
    int mode;
    Cell body[GR_MAX];     // ring buffer: body[(tail + i) % GR_MAX], i = 0..len-1, head = last
    int tail, len;
    int grow;              // segments still to add
    int dir;               // current heading
    int queue[2], nq;      // buffered turns
    float speed;           // steps per second
    float acc;             // 0..1 progress toward the next step
    Cell food;
    float food_age;        // seconds since spawn (pop-in)
    Cell bonus;
    float bonus_t;         // > 0 while the prism is out
    int eaten;
    int score;
    int mult;
    float mult_t;          // combo window left
    bool alive;
    float dead_t;          // seconds since death
    float time;
    Cell last_tail;        // where the tail was before the last step (for drawing)
    int last_wrap;         // 1 if the last step wrapped
    Rng rng;
} Grind;

void grind_init(Grind *g, uint64_t seed, int mode);
void grind_tick(Grind *g, const Input *in, Events *ev);
void grind_turn(Grind *g, int dir);                 // buffer a turn (ignored if reversing)
Cell grind_head(const Grind *g);
Cell grind_seg(const Grind *g, int i);              // i = 0 tail .. len-1 head
bool grind_blocked(const Grind *g, int x, int y);   // wall or chamfered corner (walls mode)
bool grind_occupied(const Grind *g, int x, int y);  // body
void grind_step(Grind *g, Events *ev);              // one grid step (exposed for tests)
int grind_autopilot(const Grind *g);                // a sensible direction (attract mode)
