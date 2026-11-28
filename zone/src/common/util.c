// util.c - logging, paths, files, deck + send state (json-c).
// SPDX-License-Identifier: MIT
#include "bro.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static char g_prog[32] = "bro";
static int g_level = 1;

double bro_now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

void bro_log_init(const char *prog) {
    snprintf(g_prog, sizeof g_prog, "%s", prog);
    const char *l = getenv("BRO_LOG");
    if (l) {
        if (!strcmp(l, "debug")) g_level = 0;
        else if (!strcmp(l, "warn")) g_level = 2;
        else if (!strcmp(l, "error")) g_level = 3;
    }
}

void bro_logf(int level, const char *fmt, ...) {
    if (level < g_level) return;
    static const char *tag[] = {"debug", "info", "warn", "error"};
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    struct tm tm;
    localtime_r(&ts.tv_sec, &tm);
    char msg[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    fprintf(stderr, "%02d:%02d:%02d.%03ld %s[%d] %s: %s\n", tm.tm_hour, tm.tm_min, tm.tm_sec, ts.tv_nsec / 1000000,
            g_prog, (int)getpid(), tag[level < 0 ? 0 : level > 3 ? 3 : level], msg);
}

static const char *home(void) {
    const char *h = getenv("HOME");
    return h && *h ? h : "/";
}

const char *bro_state_dir(void) {
    static char p[1024];
    if (p[0]) return p;
    const char *s = getenv("HYPRBRO_STATE"), *x = getenv("XDG_STATE_HOME");
    if (s && *s == '/') snprintf(p, sizeof p, "%s", s);
    else if (x && *x == '/') snprintf(p, sizeof p, "%s/hyprbro", x);
    else snprintf(p, sizeof p, "%s/.local/state/hyprbro", home());
    return p;
}

const char *bro_config_dir(void) {
    static char p[1024];
    if (p[0]) return p;
    const char *s = getenv("HYPRBRO_CONFIG"), *x = getenv("XDG_CONFIG_HOME");
    if (s && *s == '/') snprintf(p, sizeof p, "%s", s);
    else if (x && *x == '/') snprintf(p, sizeof p, "%s/hyprbro", x);
    else snprintf(p, sizeof p, "%s/.config/hyprbro", home());
    return p;
}

const char *bro_runtime_dir(void) {
    static char p[1024];
    if (p[0]) return p;
    const char *o = getenv("HYPRBRO_RUNTIME"), *r = getenv("XDG_RUNTIME_DIR");
    if (o && *o == '/') snprintf(p, sizeof p, "%s", o);   // tests: never the live session's sockets
    else if (r && *r == '/') snprintf(p, sizeof p, "%s/hyprbro", r);
    else snprintf(p, sizeof p, "/tmp/hyprbro-%d", (int)getuid());
    mkdir(p, 0700);
    return p;
}

char *bro_read_file(const char *path, size_t *len) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NULL;
    size_t cap = 4096, n = 0;
    char *buf = malloc(cap + 1);
    for (;;) {
        if (n == cap) {
            if (cap > (64u << 20)) break;
            cap *= 2;
            buf = realloc(buf, cap + 1);
        }
        ssize_t r = read(fd, buf + n, cap - n);
        if (r < 0) {
            if (errno == EINTR) continue;
            free(buf);
            close(fd);
            return NULL;
        }
        if (r == 0) break;
        n += (size_t)r;
    }
    close(fd);
    buf[n] = 0;
    if (len) *len = n;
    return buf;
}

bool bro_write_file_atomic(const char *path, const char *data, size_t len) {
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp.%d", path, (int)getpid());
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return false;
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, data + off, len - off);
        if (w <= 0) {
            close(fd);
            unlink(tmp);
            return false;
        }
        off += (size_t)w;
    }
    close(fd);
    return rename(tmp, path) == 0;
}

float bro_clampf(float x, float a, float b) { return x < a ? a : x > b ? b : x; }
double bro_smooth(double e0, double e1, double x) {
    double t = (x - e0) / (e1 - e0);
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    return t * t * (3 - 2 * t);
}
double bro_ease_io3(double x) {
    x = x < 0 ? 0 : x > 1 ? 1 : x;
    return x < 0.5 ? 4 * x * x * x : 1 - pow(-2 * x + 2, 3) / 2;
}

// ------------------------------------------------------------------------------------------ deck
bool bro_parse_hex(const char *s, bro_rgb *out) {
    if (!s) return false;
    while (*s == ' ' || *s == '"') s++;
    if (*s != '#') return false;
    s++;
    size_t n = strspn(s, "0123456789abcdefABCDEF");
    if (n != 6 && n != 8) return false;
    unsigned v;
    if (sscanf(s, "%6x", &v) != 1) return false;
    out->r = ((v >> 16) & 255) / 255.f;
    out->g = ((v >> 8) & 255) / 255.f;
    out->b = (v & 255) / 255.f;
    return true;
}

static void hex(bro_rgb *c, const char *h) { bro_parse_hex(h, c); }

void bro_deck_defaults(struct bro_deck *d) {
    memset(d, 0, sizeof *d);
    snprintf(d->name, sizeof d->name, "golden-era");
    snprintf(d->title, sizeof d->title, "Golden Era");
    static const char *rb[] = {"#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"};
    for (int i = 0; i < 7; i++) hex(&d->rainbow[i], rb[i]);
    d->nrainbow = 7;
    hex(&d->bg, "#0b0d12");
    hex(&d->surface, "#161a22");
    hex(&d->fg, "#e8ecf4");
    hex(&d->muted, "#8b93a7");
    hex(&d->accent, "#38d9de");
    hex(&d->accent2, "#b669ff");
    hex(&d->good, "#45da72");
    hex(&d->warn, "#ffdf44");
    hex(&d->bad, "#ff4545");
    snprintf(d->motif, sizeof d->motif, "ring");
    snprintf(d->saver, sizeof d->saver, "starfield");
    snprintf(d->sendoff, sizeof d->sendoff, "crt");
    snprintf(d->font, sizeof d->font, "Inter");
    snprintf(d->fire, sizeof d->fire, "inferno");
    d->rounding = 14;
    d->rounding_power = 4;
}

static struct json_object *jget(struct json_object *o, const char *path) {
    // dotted path lookup
    char buf[128];
    snprintf(buf, sizeof buf, "%s", path);
    struct json_object *cur = o;
    for (char *save = NULL, *tok = strtok_r(buf, ".", &save); tok; tok = strtok_r(NULL, ".", &save)) {
        if (!cur || !json_object_is_type(cur, json_type_object)) return NULL;
        if (!json_object_object_get_ex(cur, tok, &cur)) return NULL;
    }
    return cur;
}

static void jstr(struct json_object *root, const char *path, char *dst, size_t n, const char *allowed_chars) {
    struct json_object *v = jget(root, path);
    if (!v || !json_object_is_type(v, json_type_string)) return;
    const char *s = json_object_get_string(v);
    if (!s || !*s || strlen(s) >= n) return;
    if (allowed_chars && strspn(s, allowed_chars) != strlen(s)) return;   // decks are untrusted data
    snprintf(dst, n, "%s", s);
}

static void jcol(struct json_object *root, const char *path, bro_rgb *dst) {
    struct json_object *v = jget(root, path);
    if (v && json_object_is_type(v, json_type_string)) bro_parse_hex(json_object_get_string(v), dst);
}

static void jnum(struct json_object *root, const char *path, float *dst, float lo, float hi) {
    struct json_object *v = jget(root, path);
    if (!v || !(json_object_is_type(v, json_type_double) || json_object_is_type(v, json_type_int))) return;
    double x = json_object_get_double(v);
    if (isfinite(x) && x >= lo && x <= hi) *dst = (float)x;
}

const char *bro_deck_default_path(void) {
    static char p[1100];
    const char *e = getenv("HYPRBRO_DECK");
    if (e && *e == '/') return e;
    snprintf(p, sizeof p, "%s/deck.json", bro_state_dir());
    return p;
}

bool bro_deck_load(struct bro_deck *d, const char *path) {
    bro_deck_defaults(d);
    if (!path) path = bro_deck_default_path();
    struct json_object *root = json_object_from_file(path);
    if (!root) return false;
    static const char *ident = "abcdefghijklmnopqrstuvwxyz0123456789-_";
    jstr(root, "name", d->name, sizeof d->name, ident);
    jstr(root, "title", d->title, sizeof d->title,
         "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_.'!&");
    struct json_object *rb = jget(root, "palette.rainbow");
    if (rb && json_object_is_type(rb, json_type_array)) {
        int n = 0;
        size_t len = json_object_array_length(rb);
        for (size_t i = 0; i < len && n < BRO_MAX_STOPS; i++) {
            struct json_object *c = json_object_array_get_idx(rb, i);
            if (c && json_object_is_type(c, json_type_string) && bro_parse_hex(json_object_get_string(c), &d->rainbow[n]))
                n++;
        }
        if (n >= 1) d->nrainbow = n;
    }
    jcol(root, "palette.bg", &d->bg);
    jcol(root, "palette.surface", &d->surface);
    jcol(root, "palette.fg", &d->fg);
    jcol(root, "palette.muted", &d->muted);
    jcol(root, "palette.accent", &d->accent);
    jcol(root, "palette.accent2", &d->accent2);
    jcol(root, "palette.good", &d->good);
    jcol(root, "palette.warn", &d->warn);
    jcol(root, "palette.bad", &d->bad);
    jstr(root, "motif", d->motif, sizeof d->motif, ident);
    jstr(root, "zone.saver", d->saver, sizeof d->saver, ident);
    jstr(root, "peaceout.sendoff", d->sendoff, sizeof d->sendoff, ident);
    jstr(root, "drip.fire", d->fire, sizeof d->fire, ident);
    char font[96] = "";
    jstr(root, "fit.font_ui", font, sizeof font,
         "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_.");
    if (font[0]) {
        // "Inter 11" -> "Inter" (drop a trailing size)
        char *sp = strrchr(font, ' ');
        if (sp && strspn(sp + 1, "0123456789.") == strlen(sp + 1)) *sp = 0;
        if (font[0]) snprintf(d->font, sizeof d->font, "%s", font);
    }
    jnum(root, "window.rounding", &d->rounding, 0, 64);
    jnum(root, "window.rounding_power", &d->rounding_power, 1, 10);
    struct json_object *w = jget(root, "wallpaper");
    if (w && json_object_is_type(w, json_type_string)) {
        const char *s = json_object_get_string(w);
        if (s && *s == '/' && strlen(s) < sizeof d->wallpaper) snprintf(d->wallpaper, sizeof d->wallpaper, "%s", s);
    }
    json_object_put(root);
    return true;
}

// ------------------------------------------------------------------------------------------ send
const char *bro_level_name(enum bro_level l) {
    return l == BRO_CHILL ? "chill" : l == BRO_LOCKEDIN ? "locked-in" : "full-send";
}

enum bro_level bro_level_parse(const char *s, enum bro_level def) {
    if (!s) return def;
    if (!strncmp(s, "full-send", 9)) return BRO_FULL;
    if (!strncmp(s, "chill", 5)) return BRO_CHILL;
    if (!strncmp(s, "locked-in", 9)) return BRO_LOCKEDIN;
    return def;
}

static struct json_object *send_json(void) {
    char p[1100];
    snprintf(p, sizeof p, "%s/send.json", bro_state_dir());
    return json_object_from_file(p);
}

enum bro_level bro_send_level(const char *component) {
    const char *env = getenv("BRO_SEND_LEVEL");   // tests / explicit override
    if (env && *env) return bro_level_parse(env, BRO_FULL);
    struct json_object *j = send_json();
    if (j) {
        char path[96];
        snprintf(path, sizeof path, "components.%s", component);
        struct json_object *v = jget(j, path);
        if (!v) v = jget(j, "level");
        enum bro_level l = BRO_FULL;
        bool ok = v && json_object_is_type(v, json_type_string);
        if (ok) l = bro_level_parse(json_object_get_string(v), BRO_FULL);
        json_object_put(j);
        if (ok) return l;
    }
    char p[1100];
    snprintf(p, sizeof p, "%s/send", bro_state_dir());
    char *s = bro_read_file(p, NULL);
    enum bro_level l = bro_level_parse(s, BRO_FULL);
    free(s);
    return l;
}

static int sysfs_on_ac(void) {
    DIR *d = opendir("/sys/class/power_supply");
    if (!d) return -1;
    int mains = -1, battery_discharging = 0;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char p[512], *s;
        snprintf(p, sizeof p, "/sys/class/power_supply/%s/type", e->d_name);
        s = bro_read_file(p, NULL);
        if (!s) continue;
        bool is_mains = !strncmp(s, "Mains", 5) || !strncmp(s, "USB", 3);
        bool is_bat = !strncmp(s, "Battery", 7);
        free(s);
        if (is_mains) {
            snprintf(p, sizeof p, "/sys/class/power_supply/%s/scope", e->d_name);
            s = bro_read_file(p, NULL);
            bool device = s && !strncmp(s, "Device", 6);
            free(s);
            if (device) continue;
            snprintf(p, sizeof p, "/sys/class/power_supply/%s/online", e->d_name);
            s = bro_read_file(p, NULL);
            if (s) {
                if (atoi(s) == 1) mains = 1;
                else if (mains < 0) mains = 0;
                free(s);
            }
        } else if (is_bat) {
            snprintf(p, sizeof p, "/sys/class/power_supply/%s/status", e->d_name);
            s = bro_read_file(p, NULL);
            if (s && !strncmp(s, "Discharging", 11)) battery_discharging = 1;
            free(s);
        }
    }
    closedir(d);
    if (mains >= 0) return mains;
    return battery_discharging ? 0 : 1;   // no supply info at all = desktop = AC
}

int bro_on_ac(void) {
    const char *env = getenv("BRO_ON_AC");   // tests
    if (env && *env) return atoi(env) ? 1 : 0;
    struct json_object *j = send_json();
    if (j) {
        struct json_object *v = jget(j, "inputs.on_ac");
        int r = -1;
        if (v && json_object_is_type(v, json_type_boolean)) r = json_object_get_boolean(v) ? 1 : 0;
        json_object_put(j);
        if (r >= 0) return r;
    }
    return sysfs_on_ac();
}

bool bro_bailed(void) {
    char p[1100];
    snprintf(p, sizeof p, "%s/bailed", bro_state_dir());
    return access(p, F_OK) == 0;
}
