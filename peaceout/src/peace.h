// peace.h - HyprBro Peace Out: the power menu + the send-off.
// SPDX-License-Identifier: MIT
#pragma once
#include "bro.h"

#include <sys/types.h>

#define PEACE_VERSION "0.1.0"
#define PEACE_NS "hyprbro-peace"
#define PEACE_NS_SENDOFF "hyprbro-peace-sendoff"

enum act { A_SHUTDOWN, A_REBOOT, A_SOFT, A_WINDOWS, A_BOOTMENU, A_FIRMWARE, A_LOGOUT, A_LOCK, A_SLEEP, A_N };

struct item {
    enum act act;
    const char *id;          // shutdown reboot soft windows bootmenu firmware logout lock sleep
    const char *bro;         // "Peace out"
    const char *plain;       // "Shut down"
    const char *msg;         // the send-off line under the ring (matches Plymouth's)
    char key;                // keyboard shortcut (lowercase)
    int glyph;               // cell in assets/glyphs.png
    bool destructive;        // hold / countdown to confirm, send-off animation
    bool available;
    bool disabled;           // visible so the menu can explain why it cannot run
    char can[24];            // logind CanX answer (yes/challenge/inhibited/no/na) or "yes"
    char entry[128];         // windows: boot loader entry id or "bootnext:XXXX"
    char warn[256];          // inhibitor note ("T3 Code blocks sleep: Agents are working")
};

struct items {
    struct item it[A_N];
    int order[A_N];          // available items, clockwise from 12 o'clock
    int n;
};

// act.c
void items_init(struct items *I);
void items_detect(struct items *I);
struct item *items_find(struct items *I, const char *id);
bool item_held(const struct item *it);                  // an app blocks it: ask once, then go ahead anyway
void item_recheck(struct items *I, enum act a);         // does one still?
bool peace_test_mode(void);
extern bool peace_show_only;                            // a picture in Studio: nothing below reaches the machine
int hypr_request(const char *req, char *out, size_t n);
int hypr_windows(char *who, size_t n);                  // number of mapped client windows (+ first titles)
int hypr_close_all(void);                               // graceful close request to every window
void peace_lock_now(void);
int peace_run_action(const struct item *it, bool force); // the real thing (or the test stub); 0 = requested
pid_t watchdog_start(const struct item *it, double deadline_s, int *write_fd);
void watchdog_done(int write_fd);                        // the action ran: watchdog stands down
char *peace_state_line(char *buf, size_t n);             // "full-send · Golden Era"

// ui.c
extern int peace_lock_fd;      // single-instance lock (closed in the watchdog child)
void peace_freeze(bool on);
bool peace_fresh_next(void);
void peace_start_fresh(bool on);
bool peace_hover_fancy(void);   // round-3 dial hover (false: `hover = "simple"` / PEACEOUT_HOVER=simple)
struct peace_opts {
    const char *only_action;  // `do ACTION`: skip the menu
    bool no_anim, force, plain, check_only;
    double hold_s, countdown_s, close_timeout;
    bool close_apps;
};
int peace_menu_main(struct peace_opts *o);   // with peace_show_only set: the menu in Studio's page
int peace_render_main(int argc, char **argv);
