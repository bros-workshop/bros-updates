// Bruddy Survivors. Fixed 120 Hz, no graphics or file access. SPDX-License-Identifier: MIT
#pragma once
#include "core.h"

typedef enum {
    SV_RING, SV_FIRE, SV_FOG, SV_CODE, SV_SUN, SV_CATS, SV_MULLET, SV_PRISM, SV_HEADS
} SvHead;
extern const char *const sv_ids[SV_HEADS];

enum { SV_HZ = 120, SV_FOES = 420, SV_SHOTS = 160, SV_DROPS = 240, SV_FLASHES = 156 };
typedef struct { float x, y; } SvPoint;
static inline SvPoint sv_add(SvPoint a, SvPoint b) { return (SvPoint){a.x+b.x,a.y+b.y}; }
static inline SvPoint sv_sub(SvPoint a, SvPoint b) { return (SvPoint){a.x-b.x,a.y-b.y}; }
static inline SvPoint sv_mul(SvPoint a, float k) { return (SvPoint){a.x*k,a.y*k}; }
static inline float sv_sq(SvPoint a) { return a.x*a.x+a.y*a.y; }
static inline SvPoint sv_unit(SvPoint a) {
    float n = sqrtf(sv_sq(a));
    return n > 1e-5f ? sv_mul(a,1/n) : (SvPoint){0,0};
}
static inline SvPoint sv_axis(float a) { return (SvPoint){cosf(a),sinf(a)}; }

typedef enum { SV_MITE, SV_DART, SV_TANK, SV_NOTE, SV_BOSS, SV_ORBIT, SV_WEAVER, SV_MINI } SvKind;
typedef struct {
    SvPoint pos, aim, kick;
    SvKind kind;
    float hp, maxhp, radius;
    int age, hurt, slow, action, serial, frost, hold, mark;
    int wave[2], beam, pass;
    // Stride is measured in arena units, independent of frame rate.
    float travel;
    int brood, birth, recovery;
} SvFoe;

typedef enum { SV_BOLT, SV_ZONE, SV_WAVE, SV_HOSTILE, SV_PLANE, SV_BALL } SvPattern;
typedef struct {
    SvPoint pos, vel;
    float radius, damage;
    int life, age, pierce, last;
    SvPattern kind;
    SvHead head;
} SvShot;

typedef struct {
    SvPoint pos;
    int value;
    bool pulled;
} SvDrop;

typedef enum { SV_SPARK, SV_LINK, SV_POP, SV_HEAL, SV_HIT, SV_FAN, SV_LADDER, SV_SHARD, SV_CALL, SV_GLINT, SV_ARRIVAL, SV_COMBINED } SvFlashKind;
typedef struct {
    SvPoint a,b;
    SvFlashKind kind;
    SvHead head;
    int age, duration;
    float radius;
    int species;
} SvFlash;

enum { SV_HEAD, SV_SHOES, SV_SACK, SV_UMBRELLA, SV_DUCK, SV_PLANE_CARD, SV_LADDER_CARD,
       SV_GRIP, SV_MALLOW, SV_WIND, SV_CHAIR, SV_POLE, SV_PENCIL, SV_MUG, SV_REGEN, SV_SOUL, SV_CARDS=SV_SOUL+SV_HEADS };
typedef struct { const char *title, *effect, *aside; int cap; } SvCard;
enum { SV_TETHER=SV_HEADS, SV_FUSIONS, SV_MERGE=520, SV_FINALE=662 };
typedef struct { int first,second; const char *name,*line; } SvRecipe;
extern const SvRecipe sv_recipes[SV_FUSIONS];
bool sv_weapon(int card);
extern const SvCard sv_cards[SV_CARDS];
extern const char *const sv_moves[SV_HEADS], *const sv_words[];
enum { SV_ENTRY=150, SV_WINDUP=132, SV_SLAM_RADIUS=150 };
enum { SV_DASH_RANGE=290, SV_DASH=46, SV_SAFE=60, SV_NUMBERS=32 };
enum { SV_SUPPLIES=8 };
enum { SV_LEFT_LATCH=58, SV_RIGHT_LATCH=95, SV_BURST=132 };
static inline int sv_land(int count,int i) { return 238+(count-1)*44+134*i; }
typedef enum { SV_MAGNET, SV_HEART, SV_SEND, SV_RUSH, SV_FREEZE, SV_POWERS } SvPower;
typedef struct { SvPoint pos; SvPower type; bool prop; int age; } SvSupply;
typedef struct { SvPoint pos; float total; int serial, age; } SvNumber;
enum { SV_DURATION = 105 * SV_HZ, SV_MEMORY = 128, SV_SEARCH = 216, SV_DOORS = SV_SEARCH + 12 };
typedef struct {
    Rng spawn, draw, loot, taste, lucky;
    SvHead head, route[SV_HEADS], world;
    int stage, transition, stage_kills, gates, gate_choice, lucky_count;
    SvPoint pos, velocity, face, aim, board, duck, path[SV_MEMORY];
    SvFoe foe[SV_FOES];
    SvShot shot[SV_SHOTS];
    SvDrop drop[SV_DROPS];
    SvSupply supply[SV_SUPPLIES];
    int supplies, supply_cycle, supply_wait, rush, freeze, notice;
    SvPower last_power;
    SvPoint chest;
    bool treasure;
    int fused, reveal, options, option[2], option_sel, tether_rank, fusion_age, last_hit;
    SvPoint from,focus,erase;
    int opening, prizes, prize[3], prize_rank[3];
    SvFlash flash[SV_FLASHES];
    int foes, shots, drops, flashes, next_serial;
    int clock, wave, formation, spawn_wait, spawned, kills, score, xp, level;
    SvNumber number[SV_NUMBERS];
    int next_number, safe, regen;
    double dealt, elite;
    int taken;
    int hp, maxhp, immune, cooldown, hop, still, shield, decoy, sticky;
    int reload, volley, cast, swipe, chord, letters, word, plane, sack, ladder, lure;
    int rank[SV_CARDS], offer[4], choices, select, favorite, picking, nudge, reaction;
    int outcome, ending, sound_wait, chime, next_fan, return_ring;
    int pole, pencil, rescue, paw, office, double_cast, silk;
    SvPoint trail, pad[2], slam;
    bool slamming;
    int window, charge[2], boon, reward;
    float step;
    bool surprise, boss, sitting;
} Survivors;

bool sv_ready(const Survivors *s,int id);
int sv_match(const Survivors *s,int card,bool *ready);
// Wall time belongs to the renderer. Never feed this back into the simulation.
typedef struct { double debt; bool lean; } SvBudget;
static inline void sv_budget(SvBudget *b,double dt) {
    if(dt<=0) return;
    // Hysteresis keeps a single stall or occasional missed refresh invisible.
    if(dt>.023) b->debt+=dt;
    else if(dt<.020) b->debt-=dt*(b->lean?.45:2);
    if(b->debt>=1) { b->debt=1; b->lean=true; }
    if(b->debt<=0) { b->debt=0; b->lean=false; }
}
int sv_partner(SvHead head);
const char *sv_pair(const Survivors *s,int card);
void sv_init(Survivors *s, uint64_t seed, SvHead head);
void sv_tick(Survivors *s, const Input *in, Events *ev);
void sv_pilot(const Survivors *s, Input *in);
int sv_need(const Survivors *s);
int sv_cooldown(const Survivors *s);
int sv_boss(const Survivors *s);
int sv_wave(int clock);
const char *sv_effect(SvHead head, int rank);
