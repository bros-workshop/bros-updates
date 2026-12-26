// sign.h - the listening sign: a neon text cursor on smoked glass. Drawing only, so a picture of it needs no desktop.
// SPDX-License-Identifier: MIT
#pragma once
#include <cairo.h>
#include <stdbool.h>

enum {
    SIGN_W = 540, SIGN_H = 100,     // the surface; the glass is drawn inside it
    SIGN_ROW = 38, SIGN_ASK = 72,   // the glass, with one row and with the two answers
    SIGN_PAD = 10,                  // room for the glow
    SIGN_TRAIL = 64,                // steps of your voice kept as light along the lower edge
};

enum sign_state { SIGN_READY, SIGN_OPEN, SIGN_WORKING, SIGN_DONE, SIGN_ASKING, SIGN_SORRY };

struct sign_color { double r, g, b; };
struct sign_theme { struct sign_color accent, accent2, bg, fg, muted, warn, bad; };

struct sign {
    enum sign_state state;
    const char *words;      // what was heard, or NULL
    const char *say;        // a line of ours, when there are no words
    const char *here, *toss, *why;  // the two answers and what happened, while asking
    const char *here_key, *toss_key;
    double shown;           // 0..1, coming and going
    double lit;             // 0..1, the tube
    double level;           // 0..1, the voice now
    double trail[SIGN_TRAIL];
    double wide, tall;      // the glass now
    double left;            // where the glass starts on the surface
    bool above;             // the glass hangs above the text instead of below
    double sweep;           // 0..1, the light on its way around the edge
    int hover;              // 1 here, 2 toss
    double here_x[2], toss_x[2], keys_y[2];  // written while drawing: where the answers can be clicked
};

void sign_theme_read(struct sign_theme *t, const char *path);
double sign_width(const struct sign *s);    // what the glass wants to be
void sign_draw(cairo_t *cr, struct sign *s, const struct sign_theme *t);
