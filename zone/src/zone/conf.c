// conf.c - ~/.config/hyprbro/zone.toml (a small TOML subset: [section], key = number | "string" | bool).
// SPDX-License-Identifier: MIT
#include "zconf.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void zconf_defaults(struct zconf *z) {
    memset(z, 0, sizeof *z);
    z->ac = (struct zprofile){.idle = 300, .saver = 60, .screen_off = 15, .suspend = 0};
    z->battery = (struct zprofile){.idle = 180, .saver = 0, .screen_off = 10, .suspend = 900};
    snprintf(z->saver, sizeof z->saver, "deck");
    snprintf(z->lock_cmd, sizeof z->lock_cmd, "bro lock -d || loginctl lock-session");
    snprintf(z->chill, sizeof z->chill, "half");
    snprintf(z->power_key, sizeof z->power_key, "menu");
    z->tap_to_sleep = true;
}

static char *trim(char *s) {
    while (isspace((unsigned char)*s)) s++;
    char *e = s + strlen(s);
    while (e > s && isspace((unsigned char)e[-1])) *--e = 0;
    return s;
}

static void set_num(double *dst, const char *v, double lo, double hi) {
    char *end;
    double x = strtod(v, &end);
    if (end != v && x >= lo && x <= hi) *dst = x;
}

static void set_str(char *dst, size_t n, const char *v) {
    if (*v == '"') {
        v++;
        const char *q = strrchr(v, '"');
        size_t len = q ? (size_t)(q - v) : strlen(v);
        if (len < n) {
            memcpy(dst, v, len);
            dst[len] = 0;
        }
    }
}

bool zconf_load(struct zconf *z, const char *path) {
    zconf_defaults(z);
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[600], sect[32] = "";
    while (fgets(line, sizeof line, f)) {
        char *s = trim(line);
        if (!*s || *s == '#') continue;
        if (*s == '[') {
            char *e = strchr(s, ']');
            if (e) {
                *e = 0;
                snprintf(sect, sizeof sect, "%s", trim(s + 1));
            }
            continue;
        }
        char *eq = strchr(s, '=');
        if (!eq) continue;
        *eq = 0;
        char *k = trim(s), *v = trim(eq + 1);
        // strip a trailing comment outside quotes
        bool inq = false;
        for (char *p = v; *p; p++) {
            if (*p == '"') inq = !inq;
            if (*p == '#' && !inq) {
                *p = 0;
                v = trim(v);
                break;
            }
        }
        struct zprofile *p = !strcmp(sect, "ac") ? &z->ac : !strcmp(sect, "battery") ? &z->battery : NULL;
        if (p) {
            if (!strcmp(k, "idle")) set_num(&p->idle, v, 0, 86400);
            else if (!strcmp(k, "saver")) set_num(&p->saver, v, 0, 3600);
            else if (!strcmp(k, "screen_off")) set_num(&p->screen_off, v, 0, 86400);
            else if (!strcmp(k, "suspend")) set_num(&p->suspend, v, 0, 86400 * 7);
        } else if (!strcmp(sect, "zone") || !sect[0]) {
            // "saver" is recognized and ignored: the screensaver is the deck key zone.saver (Studio's Screensaver page,
            // `bro set screensaver ...`); this line was retired on 2026-12-13 because it silently overrode them.
            if (!strcmp(k, "saver")) continue;
            else if (!strcmp(k, "lock")) set_str(z->lock_cmd, sizeof z->lock_cmd, v);
            else if (!strcmp(k, "chill")) set_str(z->chill, sizeof z->chill, v);
            else if (!strcmp(k, "power_key")) set_str(z->power_key, sizeof z->power_key, v);
            else if (!strcmp(k, "tap_to_sleep")) z->tap_to_sleep = strcmp(v, "false") != 0;
            else if (!strcmp(k, "caffeine_at_sign_in")) z->caffeine_at_sign_in = !strcmp(v, "true");
        }
    }
    fclose(f);
    return true;
}

const char *zconf_path(void) {
    static char p[1100];
    const char *e = getenv("ZONE_CONFIG");
    if (e && *e) return e;
    snprintf(p, sizeof p, "%s/zone.toml", bro_config_dir());
    return p;
}
