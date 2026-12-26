// desk.h - what the desktop says about the window in front, and what kind of place its text goes.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>

struct window {
    char at[32];            // the compositor's address for it, empty without a window
    char class[128];
    int pid;
    bool x11;
    double x, y, w, h;      // on its screen
    double screen_w, screen_h, scale;
};

bool desk_window(struct window *w);          // the window in front, or false when the desktop doesn't answer
bool desk_locked(void);                      // also true when it doesn't answer
int desk_box(void);                          // 1 the app reports a box in focus, 0 it reports none, -1 it can't tell or we can't ask
bool desk_terminal(const struct window *w);  // a shell can be behind this window
bool desk_silent(const struct window *w);    // an app that says nothing when a password box is in focus
void desk_gone(void);                        // tell the shortcuts that Escape belongs to the apps again
int desk_events(void);                       // a stream of what the desktop does, or -1
void desk_watch(int events, const struct window *w, bool *moved); // read it: is another window in front now
