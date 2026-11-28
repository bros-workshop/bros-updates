// S.K.A.T.E. (two-player snake) - pure game logic, fixed 120 Hz ticks, deterministic. SPDX-License-Identifier: MIT
//
// Two light-ribbons share Grind's arena. Crash into a wall, a ribbon (yours or theirs) and you take a letter;
// heads meeting is a draw and the round runs back. Spell S-K-A-T-E and you lose. Gems grow you, a little;
// after 30 s it's overtime: both ribbons grow every step (light-cycle rules) until somebody bails.
#pragma once
#include "core.h"
#include "grind_logic.h"   // GR_W, GR_H, GR_MAX, GR_DT, Cell

#define SK_LETTERS 5
#define SK_OVERTIME 30.0f   // seconds into a round: the ribbons stop shrinking at the tail
enum { SK_TWO_PLAYERS = 0, SK_VS_CPU = 1 };
enum { SKP_READY, SKP_PLAY, SKP_ROUND, SKP_MATCH };

typedef struct {
    Cell body[GR_MAX];
    int tail, len, grow, dir;
    int queue[2], nq;
    bool alive;
    Cell last_tail;
} Rider;

typedef struct {
    int mode;
    Rider r[2];
    Cell gem[2];
    int letters[2];          // 0..5 earned (5 = spelled it, lost)
    int round, rounds_won[2], gems[2];
    int phase;
    float phase_t;
    int crashed;             // last round: 0 / 1 = that rider crashed, 2 = both (draw), -1 = none
    int winner;              // match: 0 / 1
    float speed, acc, time;
    Rng rng;
} Skate;

void skate_init(Skate *s, uint64_t seed, int mode);
void skate_new_round(Skate *s);
void skate_tick(Skate *s, const Input *in, Events *ev);   // in->turn = rider 0, in->turn2 = rider 1 (+1)
void skate_step(Skate *s, Events *ev);                    // one grid step for both (tests)
void skate_turn(Skate *s, int who, int dir);
Cell skate_seg(const Rider *r, int i);
Cell skate_head(const Rider *r);
bool skate_occupied(const Skate *s, int x, int y);
// careless: go for the gem without checking there's room after it (the CPU's nerves; callers roll it)
int skate_autopilot(const Skate *s, int who, bool careless);
#define SK_CPU_NERVES 10   // percent of decisions made carelessly
