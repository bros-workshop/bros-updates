// show.h - "show only": the lock screen's background scenes for a program that is not locking anything
// (Zone's Night Market screensaver). The caller owns the surfaces, the input and the timing. There is no
// session lock, password, HUD or CRT post stack here. Compiled into the caller, not into the bouncer binary.
// SPDX-License-Identifier: MIT
#pragma once

struct bouncer_show;
struct bouncer_show_view;   // one per output

// Reads the lock screen's own settings (the riding deck, bouncer.toml), so the scene has the same colors and
// options as behind the lock. Writes nothing. NULL: there is no scene of that name.
struct bouncer_show *bouncer_show_open(const char *scene);
void bouncer_show_close(struct bouncer_show *s);

// seed: 0..1, small variations between runs. quality: 0 low, 1 medium, 2 high (the scene's render scales).
struct bouncer_show_view *bouncer_show_view_new(struct bouncer_show *s, int quality, float seed);
// A GL ES 3 context must be current. Draws the scene as it is t seconds in, for an output of out_w x out_h
// pixels (rendered at the quality's scale of that), and returns the texture holding it (origin bottom left),
// or 0 if the scene's shader failed. With less motion asked for, one settled frame is drawn and kept, as the
// lock screen does. Restores the framebuffer and viewport; leaves its program, VAO and texture bindings.
unsigned bouncer_show_view_render(struct bouncer_show_view *v, int out_w, int out_h, double t);
void bouncer_show_view_free(struct bouncer_show_view *v);   // context current
// The render scale of a quality: internal pixels = output pixels * scale.
float bouncer_show_scale(const struct bouncer_show *s, int quality);
