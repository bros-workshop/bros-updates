// zconf.h - Zone's user config (~/.config/hyprbro/zone.toml), all keys optional.
// SPDX-License-Identifier: MIT
#pragma once
#include "bro.h"

struct zprofile {
    double idle;         // s of no input before the saver (0 = never)
    double saver;        // s of saver before the lock (0 = straight to the lock)
    double screen_off;   // s of no input while locked before the screens go off (0 = never)
    double suspend;      // s of no input before suspend (0 = never)
};

struct zconf {
    struct zprofile ac, battery;
    char saver[24];      // --saver override only (default "deck"); zone.toml's [zone] saver is retired, the deck key zone.saver is the store
    char lock_cmd[512];
    char chill[16];      // half | skip  (what Send's chill level does to the saver)
    char power_key[16];  // menu (the power key opens Peace Out; logind ignores it while we run) | logind
    bool tap_to_sleep;   // the power key on a locked screen puts the computer to sleep
    bool caffeine_at_sign_in;   // the shelf's Caffeine tile starts each session switched on
};

void zconf_defaults(struct zconf *z);
bool zconf_load(struct zconf *z, const char *path);
const char *zconf_path(void);
