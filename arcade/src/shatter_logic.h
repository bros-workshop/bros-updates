// Shatter (brick-breaker genre, original levels) - pure game logic, fixed 120 Hz. SPDX-License-Identifier: MIT
#pragma once
#include "core.h"

#define SH_FW 16.0f          // field width (units)
#define SH_FH 10.0f          // field height
#define SH_COLS 13
#define SH_ROWS 8
#define SH_BALLS 5
#define SH_DROPS 8
#define SH_DT (1.0f / 120.0f)
#define SH_BR 0.15f          // ball radius
#define SH_PADDLE_Y 9.3f
#define SH_PADDLE_H 0.20f

enum { PW_NONE = 0, PW_WIDE, PW_SPLIT, PW_SLOW };
enum { SP_READY, SP_PLAY, SP_LOST, SP_CLEAR, SP_OVER };

typedef struct { float x, y, vx, vy; bool live, stuck; } Ball;
typedef struct { float x, y; int kind; bool live; } Drop;
typedef struct { uint8_t hp, maxhp, drop; float flash; } Brick;

typedef struct {
    int level, score, lives, phase;
    float phase_t;
    Brick b[SH_ROWS][SH_COLS];
    int left;                 // breakable bricks left
    Ball ball[SH_BALLS];
    Drop drop[SH_DROPS];
    float px, pvx;            // paddle center + velocity
    float pw;                 // paddle half width (current, eased)
    float wide_t, slow_t;
    float speed;              // ball speed (units/s)
    int chain;                // breaks since the paddle last touched a ball
    int broken;               // this level
    float time;
    float stuck_t;            // time the ball has been sitting on the paddle
    Rng rng;
} Shatter;

void shatter_init(Shatter *s, uint64_t seed, int level);
void shatter_load(Shatter *s, int level);
void shatter_tick(Shatter *s, const Input *in, Events *ev);
float shatter_brick_x(int col);        // brick center
float shatter_brick_y(int row);
#define SH_BW 1.06f
#define SH_BH 0.40f
void shatter_autopilot(const Shatter *s, Input *in, float *target_x);
const char *shatter_level_name(int level);
