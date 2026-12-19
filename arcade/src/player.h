// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stdint.h>

// GB and GBA key bits are identical. The Game Boy ignores the two shoulders.
enum { PAD_A=1, PAD_B=2, PAD_SELECT=4, PAD_START=8, PAD_RIGHT=16, PAD_LEFT=32,
       PAD_UP=64, PAD_DOWN=128, PAD_R=256, PAD_L=512 };
enum { PLAYER_STRIDE=256, PLAYER_HEIGHT=224, PLAYER_RATE=48000 };
typedef struct Player Player;
typedef void (*PlayerAudio)(const int16_t *stereo, int frames);
typedef struct {
    unsigned width, height;
    uint32_t pixels[PLAYER_STRIDE * PLAYER_HEIGHT];
} PlayerFrame;

Player *player_open(const char *game, const char *expected, const char *save, const char **error);
const PlayerFrame *player_frame(const Player *p);
double player_until_frame(const Player *p);
bool player_advance(Player *p, double dt, unsigned keys, PlayerAudio audio);
bool player_quick_save(Player *p);
bool player_quick_load(Player *p);
bool player_flush(Player *p);
void player_close(Player *p);
