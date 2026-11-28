// BrOS Arcade: deck palette, Send level, settings and high scores (files under XDG dirs).
// SPDX-License-Identifier: MIT
#pragma once
#include "gfx.h"
#include "core.h"
#include <stdbool.h>

enum { CRT_OFF = 0, CRT_SUBTLE, CRT_MEDIUM, CRT_FULL };
enum { LEVEL_FULL = 0, LEVEL_CHILL, LEVEL_LOCKED };

#define KEYS_PER_ACT 2
typedef struct {
    bool follow_deck;     // deck colors (else BrOS classic rainbow)
    int crt;              // CRT_*
    bool sound;           // off by default
    int volume;           // 1..5, default 2 (quiet)
    bool shake;           // screen shake
    bool fullscreen;
    int grind_mode;       // 0 walls, 1 infinite
    int keys[ACT_COUNT][KEYS_PER_ACT];   // SDL keycodes (0 = none)
} Settings;

void settings_default(Settings *s);
void settings_load(Settings *s);
bool settings_save(const Settings *s);

void deck_palette(Palette *p, bool follow_deck);   // fills p from $HYPRBRO_DECK (or BrOS defaults)
int send_level(void);                              // LEVEL_* for "arcade" from send.json

#define SCORES_MAX 10
typedef struct { int score, level; long when; char who[16]; } ScoreRow;
typedef struct { ScoreRow rows[SCORES_MAX]; int n; } ScoreTable;
void scores_load(const char *game, int mode, ScoreTable *t);
int scores_best(const char *game, int mode);
int scores_add(const char *game, int mode, int score, int level);   // rank (0-based) or -1
void store_set_readonly(bool ro);    // render/test mode: never write
const char *store_config_path(void);
const char *store_scores_path(void);
