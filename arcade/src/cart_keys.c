// SPDX-License-Identifier: MIT
#include "cart_keys.h"
#include <SDL3/SDL.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

static const struct {
    const char *label, *key, *pad;
    int button;
} rows[CART_COUNT] = {
#define ROW(id, label, name, button) [CART_##id] = {label, "key.cart." name, "key.pad." name, button}
    ROW(SAVE,   "Quick save",   "save",   -1),
    ROW(LOAD,   "Quick load",   "load",   -1),
    ROW(FAST,   "Fast-forward", "fast",   CART_RT),
    ROW(MUTE,   "Mute",         "mute",   -1),
    ROW(PAUSE,  "Pause",        "pause",  SDL_GAMEPAD_BUTTON_NORTH),
    ROW(START,  "Start",        "start",  SDL_GAMEPAD_BUTTON_START),
    ROW(SELECT, "Select",       "select", SDL_GAMEPAD_BUTTON_BACK),
    ROW(L,      "L",            "l",      SDL_GAMEPAD_BUTTON_LEFT_SHOULDER),
    ROW(R,      "R",            "r",      SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER),
    ROW(A,      "A",            "a",      SDL_GAMEPAD_BUTTON_SOUTH),
    ROW(B,      "B",            "b",      SDL_GAMEPAD_BUTTON_EAST),
    ROW(UP,     "Up",           "up",     SDL_GAMEPAD_BUTTON_DPAD_UP),
    ROW(DOWN,   "Down",         "down",   SDL_GAMEPAD_BUTTON_DPAD_DOWN),
    ROW(LEFT,   "Left",         "left",   SDL_GAMEPAD_BUTTON_DPAD_LEFT),
    ROW(RIGHT,  "Right",        "right",  SDL_GAMEPAD_BUTTON_DPAD_RIGHT),
#undef ROW
};

const char *cart_field(bool pad, int action) {
    return pad ? rows[action].pad : rows[action].key;
}

const char *cart_label(int action) {
    return (unsigned)action < CART_COUNT ? rows[action].label : "";
}

static bool usable(bool pad, int code) {
    if (pad) return (unsigned)code < SDL_GAMEPAD_BUTTON_COUNT || (code >= CART_LT && code < CART_AXIS_END);
    if (code <= 0 || code == SDLK_ESCAPE || code == SDLK_F11) return false;
    if (code & SDLK_SCANCODE_MASK) return (unsigned)(code ^ SDLK_SCANCODE_MASK) < SDL_SCANCODE_COUNT
                                        && code != SDLK_SCANCODE_MASK;
    return code <= 0x10ffff && (code < 0xd800 || code > 0xdfff);
}

const char *cart_name(bool pad, int code) {
    if (!usable(pad, code)) return "Unbound";
    if (!pad) {
        switch (code) {
        case SDLK_RALT: return "Right Alt";
        case SDLK_RCTRL: return "Right Ctrl";
        case SDLK_LALT: return "Left Alt";
        case SDLK_LCTRL: return "Left Ctrl";
        case SDLK_RSHIFT: return "Right Shift";
        case SDLK_LSHIFT: return "Left Shift";
        case SDLK_RETURN: return "Enter";
        }
        const char *key = SDL_GetKeyName((SDL_Keycode)code);
        return key && *key ? key : "Unknown key";
    }
    switch (code) {
    case CART_LT: return "Left trigger";
    case CART_RT: return "Right trigger";
    case CART_STICK_UP: return "Stick up";
    case CART_STICK_DOWN: return "Stick down";
    case CART_STICK_LEFT: return "Stick left";
    case CART_STICK_RIGHT: return "Stick right";
    case SDL_GAMEPAD_BUTTON_SOUTH: return "South";
    case SDL_GAMEPAD_BUTTON_EAST: return "East";
    case SDL_GAMEPAD_BUTTON_WEST: return "West";
    case SDL_GAMEPAD_BUTTON_NORTH: return "North";
    case SDL_GAMEPAD_BUTTON_BACK: return "Back";
    case SDL_GAMEPAD_BUTTON_GUIDE: return "Guide";
    case SDL_GAMEPAD_BUTTON_START: return "Start";
    case SDL_GAMEPAD_BUTTON_LEFT_STICK: return "Left stick";
    case SDL_GAMEPAD_BUTTON_RIGHT_STICK: return "Right stick";
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER: return "Left shoulder";
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: return "Right shoulder";
    case SDL_GAMEPAD_BUTTON_DPAD_UP: return "D-pad up";
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: return "D-pad down";
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: return "D-pad left";
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: return "D-pad right";
    }
    const char *name = SDL_GetGamepadStringForButton((SDL_GamepadButton)code);
    return name && *name ? name : "Controller button";
}

// An inherited A row can be Space, Enter and X. Editing it retires the extra shortcut.
enum { INHERITED = CART_SLOTS + 1 };
typedef struct { int code[CART_COUNT][INHERITED]; } Map;

static int owner(const Map *m, int code) {
    if (code < 0) return -1;
    for (int a = 0; a < CART_COUNT; ++a)
        for (int i = 0; i < INHERITED; ++i)
            if (m->code[a][i] == code) return a;
    return -1;
}

static void fallback(Map *m, unsigned custom, int action, int code) {
    if ((custom & (1u << action)) || !usable(false, code) || owner(m, code) >= 0) return;
    for (int i = 0; i < INHERITED; ++i)
        if (m->code[action][i] < 0) { m->code[action][i] = code; return; }
}

static Map resolve(const Settings *s, bool pad) {
    const CartBindings *b = &s->cart[pad];
    Map m;
    memset(&m, -1, sizeof m);
    for (int a = 0; a < CART_COUNT; ++a)
        if (b->custom & (1u << a))
            for (int i = 0; i < CART_SLOTS; ++i) {
                int code = b->code[a][i];
                if (usable(pad, code) && owner(&m, code) < 0) m.code[a][i] = code;
            }
    if (pad) {
        for (int a = 0; a < CART_COUNT; ++a) {
            if (b->custom & (1u << a)) continue;
            if (owner(&m, rows[a].button) < 0) m.code[a][0] = rows[a].button;
            if (a >= CART_UP && a <= CART_RIGHT) {
                int stick = CART_STICK_UP + a - CART_UP;
                if (owner(&m, stick) < 0) m.code[a][1] = stick;
            }
        }
        return m;
    }
    fallback(&m, b->custom, CART_SAVE, SDLK_RALT);
    fallback(&m, b->custom, CART_SAVE, SDLK_F5);
    fallback(&m, b->custom, CART_LOAD, SDLK_RCTRL);
    fallback(&m, b->custom, CART_LOAD, SDLK_F9);
    static const int inherited[ACT_COUNT] = {
        CART_UP, CART_DOWN, CART_LEFT, CART_RIGHT, CART_A, CART_B, CART_PAUSE
    };
    for (int a = 0; a < ACT_COUNT; ++a)
        for (int i = 0; i < KEYS_PER_ACT; ++i)
            fallback(&m, b->custom, inherited[a], s->keys[a][i]);
    fallback(&m, b->custom, CART_A, SDLK_X);
    fallback(&m, b->custom, CART_B, SDLK_Z);
    fallback(&m, b->custom, CART_L, SDLK_Q);
    fallback(&m, b->custom, CART_R, SDLK_E);
    fallback(&m, b->custom, CART_START, SDLK_TAB);
    fallback(&m, b->custom, CART_SELECT, SDLK_RSHIFT);
    fallback(&m, b->custom, CART_FAST, SDLK_LSHIFT);
    fallback(&m, b->custom, CART_MUTE, SDLK_M);
    return m;
}

int cart_axis_code(int axis, float value) {
    if (!isfinite(value) || fabsf(value) < .55f) return -1;
    switch (axis) {
    case SDL_GAMEPAD_AXIS_LEFT_TRIGGER: return value > 0 ? CART_LT : -1;
    case SDL_GAMEPAD_AXIS_RIGHT_TRIGGER: return value > 0 ? CART_RT : -1;
    case SDL_GAMEPAD_AXIS_LEFTX: return value > 0 ? CART_STICK_RIGHT : CART_STICK_LEFT;
    case SDL_GAMEPAD_AXIS_LEFTY: return value > 0 ? CART_STICK_DOWN : CART_STICK_UP;
    default: return -1;
    }
}

int cart_binding(const Settings *s, bool pad, int action, int slot) {
    if ((unsigned)action >= CART_COUNT || (unsigned)slot >= INHERITED) return -1;
    return resolve(s, pad).code[action][slot];
}

int cart_action(const Settings *s, bool pad, int code) {
    if (!pad && code == SDLK_ESCAPE) return CART_PAUSE;
    if (!usable(pad, code)) return -1;
    Map map = resolve(s, pad);
    return owner(&map, code);
}

bool cart_assign(Settings *s, bool pad, int action, int slot, int code) {
    if ((unsigned)action >= CART_COUNT || (unsigned)slot >= CART_SLOTS ||
        (code != -1 && !usable(pad, code))) {
        errno = EINVAL;
        return false;
    }
    Map map = resolve(s, pad);
    int other = owner(&map, code);
    // Moving the extra inherited alias into either editable slot is safe.
    if (other >= 0 && (other != action || map.code[action][1 - slot] == code)) {
        errno = EEXIST;
        return false;
    }
    if (map.code[action][slot] == code) return true;
    CartBindings *b = &s->cart[pad];
    b->custom |= 1u << action;
    memcpy(b->code[action], map.code[action], sizeof b->code[action]);
    b->code[action][slot] = code;
    return true;
}

// Resolution can hide malformed or duplicate entries in a hand-edited file.
// Never promote a hidden duplicate by moving the visible binding away.
static bool unambiguous(const CartBindings *b, const Map *m) {
    if (b->malformed || (b->custom >> CART_COUNT)) return false;
    for (int a = 0; a < CART_COUNT; ++a)
        if ((b->custom & (1u << a)) && memcmp(b->code[a], m->code[a], sizeof b->code[a])) return false;
    return true;
}

int cart_exchange(Settings *fresh, const Settings *shown, bool pad, int action, int slot, int code) {
    if ((unsigned)action >= CART_COUNT || (unsigned)slot >= CART_SLOTS || !usable(pad, code)) {
        errno = EINVAL;
        return -1;
    }
    Map view = resolve(shown, pad), current = resolve(fresh, pad);
    CartBindings *b = &fresh->cart[pad];
    int other = owner(&view, code);
    if (other < 0 || view.code[action][slot] == code || view.code[other][CART_SLOTS] == code ||
        !unambiguous(&shown->cart[pad], &view) || !unambiguous(b, &current)) {
        errno = EINVAL;
        return -1;
    }
    // Compare both complete rows including alternates and inherited aliases. A
    // change to another setting, such as volume, does not invalidate this swap.
    unsigned rows_changed = (1u << action) | (1u << other);
    if (((shown->cart[pad].custom ^ b->custom) & rows_changed) ||
        memcmp(view.code[action], current.code[action], sizeof view.code[action]) ||
        memcmp(view.code[other], current.code[other], sizeof view.code[other])) {
        errno = ESTALE;
        return -1;
    }
    int other_slot = view.code[other][0] == code ? 0 : 1;
    b->custom |= rows_changed;
    memcpy(b->code[action], view.code[action], sizeof b->code[action]);
    memcpy(b->code[other], view.code[other], sizeof b->code[other]);
    b->code[action][slot] = code;
    b->code[other][other_slot] = view.code[action][slot];
    return other;
}

// Persist numeric SDL keycodes. Printable comma, '#', '=' and localized names
// must not be confused with delimiters or comments in the existing settings file.
void cart_parse(Settings *s, const char *field, const char *value) {
    bool pad = strncmp(field, "key.pad.", 8) == 0;
    for (int a = 0; a < CART_COUNT; ++a) {
        if (strcmp(field, cart_field(pad, a))) continue;
        CartBindings *b = &s->cart[pad];
        bool invalid = b->malformed || (b->custom & (1u << a));
        b->malformed = true; // Keep this flag on any early parse failure.
        int codes[CART_SLOTS];
        const char *p = value;
        for (int i = 0; i < CART_SLOTS; ++i) {
            char *end = NULL;
            errno = 0;
            long code = strtol(p, &end, 10);
            if (errno || end == p || code < -1 || code > INT_MAX ||
                (code != -1 && !usable(pad, (int)code)) ||
                *end != (i + 1 < CART_SLOTS ? ',' : '\0')) return;
            codes[i] = (int)code;
            p = end + 1;
        }
        if (codes[0] != -1 && codes[0] == codes[1]) return;
        b->malformed = invalid;
        b->custom |= 1u << a;
        memcpy(b->code[a], codes, sizeof codes);
        return;
    }
}
