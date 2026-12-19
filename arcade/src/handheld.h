// SPDX-License-Identifier: MIT
#pragma once
#include "player.h"
#include "store.h"
#include <SDL3/SDL.h>

enum { HH_SPEED = 3 };

typedef struct {
    unsigned fast; // Independent keyboard and gamepad holds.
    unsigned keyboard[SDL_SCANCODE_COUNT];
    unsigned buttons[2], sticks[2];
    unsigned pad[2][SDL_GAMEPAD_BUTTON_COUNT + CART_AXIS_END - CART_LT];
    unsigned taps; // Retain a press and release that both arrived between emulated frames.
} HandheldInput;

typedef struct {
    Player *player;
    HandheldInput input;
    char title[80];
    const char *notice;
    double until;
    bool warned;
} Handheld;

void handheld_key(HandheldInput *input, const SDL_KeyboardEvent *ev, int action);
void handheld_button(HandheldInput *input, int slot, int button, bool down, int action);
// Returns one-shot commands on a rising trigger or stick edge. Holds update input directly.
int handheld_axis(HandheldInput *input, int slot, int axis, float value, const Settings *settings);
void handheld_after_load(HandheldInput *input);
void handheld_unplug(HandheldInput *input, int slot);
unsigned handheld_keys(const HandheldInput *input);
