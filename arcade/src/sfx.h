// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
enum { SFX_EAT, SFX_BONUS, SFX_DIE, SFX_MOVE, SFX_SELECT, SFX_BACK, SFX_POWER, SFX_HIT, SFX_BREAK, SFX_FLIP, SFX_LEVEL };
bool sfx_open(int volume);
void sfx_close(void);
void sfx_volume(int volume);
void sfx_play(int kind);
