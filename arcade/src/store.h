// BrOS Arcade: deck palette, Send level, settings and high scores (files under XDG dirs).
// SPDX-License-Identifier: MIT
#pragma once
#include "gfx.h"
#include "core.h"
#include "survivors_logic.h"
SvHead survivors_head(void);  // attack and route
int survivors_material(void);  // appearance only
bool survivors_reduced(void);
#include <stdbool.h>

enum { CRT_OFF = 0, CRT_SUBTLE, CRT_MEDIUM, CRT_FULL };
enum { LEVEL_FULL = 0, LEVEL_CHILL, LEVEL_LOCKED };

#define KEYS_PER_ACT 2
enum {
    CART_SAVE, CART_LOAD, CART_FAST, CART_MUTE, CART_PAUSE, CART_START, CART_SELECT,
    CART_L, CART_R, CART_A, CART_B, CART_UP, CART_DOWN, CART_LEFT, CART_RIGHT, CART_COUNT
};
enum {
    CART_LT = 0x4000, CART_RT, CART_STICK_UP, CART_STICK_DOWN, CART_STICK_LEFT, CART_STICK_RIGHT,
    CART_AXIS_END
};
#define CART_SLOTS 2

typedef struct {
    unsigned custom; // A bit per explicitly edited row, including intentionally empty rows.
    int code[CART_COUNT][CART_SLOTS];
    bool malformed; // A known row was invalid or appeared more than once.
} CartBindings;

typedef struct {
    bool follow_deck;     // deck colors (else BrOS classic rainbow)
    int crt;              // CRT_*
    bool sound, survivors_sound; // Older files always wrote sound=off.
    bool cartridges_sound;
    int cartridges_volume;
    int volume, music;    // 0..5, default 2 (quiet)
    bool numbers;
    bool shake;           // screen shake
    bool fullscreen;
    int grind_mode;       // 0 walls, 1 infinite
    int keys[ACT_COUNT][KEYS_PER_ACT];   // SDL keycodes (0 = none)
    CartBindings cart[2]; // keyboard, gamepad
    // Only locally edited options may replace newer Studio values on disk.
    int saved_values[12], saved_keys[ACT_COUNT][KEYS_PER_ACT];
} Settings;

void settings_default(Settings *s);
void settings_load(Settings *s);
bool settings_save(Settings *s);
bool settings_save_audio(Settings *s);  // merge cartridge audio edits only

// SDL keycodes or gamepad buttons, triggers and stick directions. -1 means unbound.
// Unedited keyboard rows can have a third inherited alias in slot 2.
int cart_binding(const Settings *s, bool pad, int action, int slot);
int cart_action(const Settings *s, bool pad, int code);
int cart_axis_code(int axis, float value); // Normalized SDL gamepad axis, -1 below capture threshold.
const char *cart_label(int action);
const char *cart_name(bool pad, int code);
// A binding conflict returns false with errno=EEXIST. Reloaded settings are published on success.
bool cart_bind(Settings *s, bool pad, int action, int slot, int code);
// Exchange a visible conflict with the selected slot. ESTALE means either row changed.
bool cart_swap(Settings *s, bool pad, int action, int slot, int code);
bool cart_reset(Settings *s, bool pad);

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
int store_fusions(void);
void store_discover(int bits);
const char *store_scores_path(void);
