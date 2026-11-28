// Night Session (maze-chase genre, original) - pure game logic, fixed 120 Hz ticks. SPDX-License-Identifier: MIT
//
// You skate a two-sided skatepark at night, seen from above: ledges, boxes, long diagonal rails, bowls. Grab
// every spark on both sides. Four drones patrol the park, two launching from charging docks on each side, each
// with its own habit. Gems charge your Send meter; when it's full, *you* choose the moment to send it: the
// drones spook and you can bust them. Flip pads kickflip you to the park's other side (like the desktop cube);
// drones lose you for a moment and have to come through a pad after you. Kickers launch you for a moment.
#pragma once
#include "core.h"

#define NS_W 27
#define NS_H 15
#define NS_DT (1.0f / 120.0f)
#define NS_DRONES 4
#define NS_TRAIL 48
#define NS_PADS 8

enum { T_PATH = 0, T_WALL = 1 };
enum { I_NONE = 0, I_SPARK = 1, I_CELL = 2, I_PAD = 3, I_KICK = 4 };
enum { D_HALLPASS = 0, D_TAILGATE = 1, D_CUTBACK = 2, D_WOBBLES = 3 };
enum { DS_DOCK, DS_ACTIVE, DS_GONE };
enum { NP_READY, NP_PLAY, NP_FLIP, NP_DYING, NP_CLEAR, NP_OVER };

typedef struct {
    int x, y;       // tile being left
    int dir;        // heading (DIR_*)
    float t;        // 0..1 toward the next tile
    int face;       // 0 = A side, 1 = B side
    bool moving;
} Mover;

typedef struct {
    Mover m;
    int kind;            // D_*
    int state;           // DS_*
    float timer;         // charging at the dock / respawn
    float charge_len;    // the dock's full charge time (for the charge ring)
    int wp;              // Hallpass: waypoint index
    float chase;         // Hallpass: seconds of pursuit left after spotting you
    bool spooked;        // overdrive: fleeing, can be busted
    int pad_lock;        // tile index of the pad just used (no instant flip back)
    int tx, ty;          // current target tile (for tests and the debug overlay)
    Rng rng;
} Drone;

typedef struct {
    uint8_t tile[2][NS_H][NS_W];
    uint8_t item[2][NS_H][NS_W];
    uint8_t bowl[2][NS_H][NS_W];   // bowl floor (drawn as a sunken bowl with coping)
    int start_x, start_y;
    int docks[NS_DRONES][3];       // x, y, face for drone i
    int pads[NS_PADS][2], npads;
    int corners[2][4][2];          // per face: the open cell nearest each corner (patrol waypoints)
    int sparks_total;
} NightMaze;

typedef struct {
    int level, score, lives, next_life;
    int phase;
    float phase_t;
    NightMaze mz;
    int sparks_left;      // both faces
    int sparks_eaten;     // this level
    Mover p;
    int want;             // buffered direction
    bool on_pad;          // standing on the pad we arrived by (no re-flip until we leave)
    Drone d[NS_DRONES];
    int meter;            // 0..4 cells
    float od_t;           // overdrive left (s)
    int bust_chain;
    float flip_t;         // 0..1 progress of the face flip
    int flip_to;
    int last_pad[3];      // x, y, face of the pad the player last used
    int trail[NS_TRAIL][3];
    int ntrail;
    float boost_t;        // kicker boost left (s)
    float sticker_t;      // bonus sticker visible while > 0
    bool sticker_done;
    float time;
    bool demo_pads;       // autopilot heads for flip pads first (render-mode evidence)
    Rng rng;
} Night;

void night_init(Night *n, uint64_t seed, int level);
void night_load_level(Night *n, int level);    // keeps score/lives
void night_tick(Night *n, const Input *in, Events *ev);
bool night_open(const Night *n, int face, int x, int y, bool drone);   // walkable?
int night_open_dirs(const Night *n, int face, int x, int y, bool drone);
void night_pos(const Mover *m, float *x, float *y);                    // continuous center (tiles)
int night_autopilot(Night *n, bool *send);
void night_gen(uint64_t seed, char out[2][NS_H][NS_W + 1]);           // generated levels (3+)
bool night_maze_valid(const char g[NS_H][NS_W + 1], bool front);       // closed border, connected, no dead ends
float night_od_len(int level);
void night_drone_target(Night *n, Drone *d, int *tx, int *ty);         // exposed for tests
int night_drone_choose(Night *n, Drone *d);                            // the drone's next heading at a center
