// SPDX-License-Identifier: MIT
#include "handheld.h"
#include <math.h>
#include <string.h>

// Keep each physical source independent until release. The last two flags are
// never sent to the emulated device.
enum { SPEED = 1u << 10, EDGE = 1u << 11 };

static unsigned held_bit(int action) {
    static const unsigned bits[CART_COUNT] = {
        [CART_A] = PAD_A, [CART_B] = PAD_B, [CART_SELECT] = PAD_SELECT, [CART_START] = PAD_START,
        [CART_L] = PAD_L, [CART_R] = PAD_R, [CART_UP] = PAD_UP, [CART_DOWN] = PAD_DOWN,
        [CART_LEFT] = PAD_LEFT, [CART_RIGHT] = PAD_RIGHT, [CART_FAST] = SPEED,
    };
    return (unsigned)action < CART_COUNT ? bits[action] : 0;
}

void handheld_key(HandheldInput *input, const SDL_KeyboardEvent *ev, int action) {
    if ((unsigned)ev->scancode >= SDL_SCANCODE_COUNT) return;
    unsigned *source = &input->keyboard[ev->scancode];
    unsigned previous = *source;
    *source = ev->down ? held_bit(action) : 0;
    if (*source == SPEED) input->fast |= 1u;
    else if (previous == SPEED) {
        input->fast &= ~1u;
        for (int i = 0; i < SDL_SCANCODE_COUNT; ++i)
            if (input->keyboard[i] == SPEED) { input->fast |= 1u; break; }
    }
    if (ev->down && !ev->repeat) input->taps |= *source & ~SPEED;
}

static void pad_source(HandheldInput *input, int slot, int index, unsigned bit) {
    input->pad[slot][index] = bit;
    unsigned buttons = 0, sticks = 0;
    int i = 0;
    for (; i < SDL_GAMEPAD_BUTTON_COUNT + CART_STICK_UP - CART_LT; ++i) buttons |= input->pad[slot][i];
    for (; i < SDL_GAMEPAD_BUTTON_COUNT + CART_AXIS_END - CART_LT; ++i) sticks |= input->pad[slot][i];
    input->buttons[slot] = buttons & ~(SPEED | EDGE);
    input->sticks[slot] = sticks & ~(SPEED | EDGE);
    input->taps |= bit & ~(SPEED | EDGE);
    if ((buttons | sticks) & SPEED) input->fast |= 2u << slot;
    else input->fast &= ~(2u << slot);
}

void handheld_button(HandheldInput *input, int slot, int button, bool down, int action) {
    if ((unsigned)slot >= 2 || (unsigned)button >= SDL_GAMEPAD_BUTTON_COUNT) return;
    pad_source(input, slot, button, down ? held_bit(action) : 0);
}

int handheld_axis(HandheldInput *input, int slot, int axis, float value, const Settings *settings) {
    if ((unsigned)slot >= 2 || !isfinite(value)) return -1;
    // A stick can cross straight from one extreme to the other without a neutral event.
    // Release its opposite side first. Hysteresis keeps one-shot commands from repeating.
    int negative = cart_axis_code(axis, -1.f);
    int positive = cart_axis_code(axis, 1.f);
    if (positive < 0) return -1;
    int base = SDL_GAMEPAD_BUTTON_COUNT - CART_LT;
    if (negative >= 0 && value >= -.35f && input->pad[slot][base + negative])
        pad_source(input, slot, base + negative, 0);
    if (value <= .35f && input->pad[slot][base + positive])
        pad_source(input, slot, base + positive, 0);
    int code = cart_axis_code(axis, value);
    if (code < 0 || input->pad[slot][base + code]) return -1;
    int action = cart_action(settings, true, code);
    unsigned bit = held_bit(action);
    pad_source(input, slot, base + code, bit ? bit : EDGE);
    return bit ? -1 : action;
}

void handheld_after_load(HandheldInput *input) {
    // Drop held movement and taps. A held command stays latched until the
    // physical axis returns to neutral, even if this load came from a key.
    HandheldInput reset = {0};
    for (int slot = 0; slot < 2; ++slot)
        for (int i = SDL_GAMEPAD_BUTTON_COUNT; i < SDL_GAMEPAD_BUTTON_COUNT + CART_AXIS_END - CART_LT; ++i)
            reset.pad[slot][i] = input->pad[slot][i] & EDGE;
    *input = reset;
}

void handheld_unplug(HandheldInput *input, int slot) {
    if ((unsigned)slot >= 2) return;
    memset(input->pad[slot], 0, sizeof input->pad[slot]);
    input->buttons[slot] = input->sticks[slot] = 0;
    input->fast &= ~(2u << slot);
}

unsigned handheld_keys(const HandheldInput *input) {
    unsigned keys = input->taps | input->buttons[0] | input->buttons[1] | input->sticks[0] | input->sticks[1];
    for (int i = 0; i < SDL_SCANCODE_COUNT; i++) keys |= input->keyboard[i];
    return keys & ~(SPEED | EDGE);
}
