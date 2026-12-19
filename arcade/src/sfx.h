// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stdint.h>
void sfx_handheld(const int16_t *stereo, int frames);
bool sfx_handheld_failed(void);
enum { SFX_EAT, SFX_BONUS, SFX_DIE, SFX_MOVE, SFX_SELECT, SFX_BACK, SFX_POWER, SFX_HIT, SFX_BREAK, SFX_FLIP, SFX_LEVEL, SFX_CAST, SFX_DASH, SFX_DAMAGE, SFX_GEM, SFX_STASH };
bool sfx_open(int volume);
void sfx_close(void);
void sfx_volume(int volume);
void sfx_play_game(int kind, bool survivors);
void sfx_music(int deck, int wave, int level);
