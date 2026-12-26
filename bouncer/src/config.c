// config.c - options, in layers: compiled defaults < the deck ($HYPRBRO_DECK, keys under "bouncer") <
// ~/.config/hyprbro/bouncer.toml < environment (BOUNCER_*, tests) < command line (preview). A `preset` in a
// layer is applied first within that layer, then that layer's own keys. Every value is validated; a bad one
// is reported (config_problems, shown by `bouncer doctor` / `bro lock config`) and the previous layer's value
// stays. Nothing here can stop a lock: the worst case is the defaults.
// SPDX-License-Identifier: MIT
#include "bouncer.h"
#include "scene.h"
#include "toml.h"

#include <ctype.h>
#include <json-c/json.h>
#include <libgen.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

struct config_report config_problems;

static const char *DEFAULT_RAINBOW[] = {"#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"};

bool parse_color(const char *s, rgba *out) {
    if (!s) return false;
    while (isspace((unsigned char)*s)) s++;
    if (*s == '#') s++;
    size_t n = strlen(s);
    while (n && isspace((unsigned char)s[n - 1])) n--;
    if (n != 6 && n != 8) return false;
    unsigned v[4] = {0, 0, 0, 255};
    for (size_t i = 0; i < n / 2; i++) {
        char hex[3] = {s[i * 2], s[i * 2 + 1], 0};
        char *end;
        unsigned long x = strtoul(hex, &end, 16);
        if (*end) return false;
        v[i] = (unsigned)x;
    }
    out->r = v[0] / 255.f;
    out->g = v[1] / 255.f;
    out->b = v[2] / 255.f;
    out->a = v[3] / 255.f;
    return true;
}

const char *style_name(enum style s) { return s == STYLE_GLASS ? "glass" : s == STYLE_PLAIN ? "plain" : "crt"; }
const char *config_glint_name(enum notify_glint g) { return g == NG_URGENT ? "urgent" : g == NG_GLINT ? "glint" : "off"; }
const char *send_name(enum send_level s) { return s == SEND_CHILL ? "chill" : s == SEND_LOCKED_IN ? "locked-in" : "full-send"; }

static void problem(const char *origin, const char *fmt, ...) {
    if (config_problems.n >= CONFIG_MAX_PROBLEMS) return;
    char msg[160];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    snprintf(config_problems.msg[config_problems.n++], sizeof config_problems.msg[0], "%s: %s", origin, msg);
}

static bool file_exists(const char *p) {
    struct stat st;
    return p && p[0] && stat(p, &st) == 0 && S_ISREG(st.st_mode);
}

static bool utf8_valid(const char *s) {
    const unsigned char *p = (const unsigned char *)s;
    while (*p) {
        int n = *p < 0x80 ? 0 : (*p & 0xE0) == 0xC0 ? 1 : (*p & 0xF0) == 0xE0 ? 2 : (*p & 0xF8) == 0xF0 ? 3 : -1;
        if (n < 0) return false;
        p++;
        for (int i = 0; i < n; i++, p++)
            if ((*p & 0xC0) != 0x80) return false;
    }
    return true;
}

// ------------------------------------------------------------------------------------------ defaults
void config_defaults(struct config *c) {
    memset(c, 0, sizeof *c);
    snprintf(c->preset, sizeof c->preset, "neon");
    c->style = STYLE_CRT;
    c->send = SEND_FULL;
    c->others = OTHERS_CLOCK;
    c->motif = MOTIF_RING;
    c->clock = CLOCK_AUTO;
    c->clock_style = CLK_NEON;
    c->date = true;
    c->bands = BANDS_SCANLINES;
    c->emblem = EMBLEM_LOCK;
    c->media = true;
    c->media_pos = WP_CENTER;
    c->battery_pos = WP_TOP_RIGHT;
    c->notif_pos = WP_TOP;
    c->artwork = true;
    c->media_controls = true;
    c->battery = true;
    c->notifications = true;
    c->fetch_art = true;
    c->shimmer_seconds = 20;
    c->password_seconds = 30;
    snprintf(c->font, sizeof c->font, "Inter");
    snprintf(c->font_clock, sizeof c->font_clock, "Chakra Petch");
    snprintf(c->label, sizeof c->label, "slide to unlock");
    snprintf(c->pam_service, sizeof c->pam_service, "hyprbro-bouncer");
    c->bg = BG_AUTO;
    c->bg_blur = 1.f;
    c->bg_dim = 0.88f;
    c->bg_quality = -1;
    c->bg_fps = 30;
    c->amb = AMB_AUTO;
    c->crt = CRT_MEDIUM;
    c->crt_kicks = true;
    c->copy = 0;
    c->label_case = CASE_UPPER;
    struct palette *p = &c->pal;
    p->n_rainbow = 7;
    for (int i = 0; i < 7; i++) parse_color(DEFAULT_RAINBOW[i], &p->rainbow[i]);
    parse_color("#38d9de", &p->accent);
    parse_color("#b669ff", &p->accent2);
    parse_color("#0b0d12", &p->bg);
    parse_color("#161a22", &p->surface);
    parse_color("#e8ecf4", &p->fg);
    parse_color("#8b93a7", &p->muted);
    parse_color("#45da72", &p->good);
    parse_color("#ffdf44", &p->warn);
    parse_color("#ff4545", &p->bad);
}

// ------------------------------------------------------------------------------------------ values
// A value from either source (TOML or the deck's JSON) is turned into a tval; handlers check the type.
static const char *vstr(const struct tval *v, const char *origin, const char *key) {
    if (v->t == TV_STR) return v->s;
    problem(origin, "%s should be a string (in quotes), not %s", key, tval_type_name(v->t));
    return NULL;
}
static bool vbool(const struct tval *v, const char *origin, const char *key, bool *out) {
    if (v->t == TV_BOOL) {
        *out = v->b;
        return true;
    }
    problem(origin, "%s should be true or false, not %s", key, tval_type_name(v->t));
    return false;
}
static bool vnum(const struct tval *v, const char *origin, const char *key, double lo, double hi, double *out) {
    if (v->t != TV_INT && v->t != TV_FLOAT) {
        problem(origin, "%s should be a number, not %s", key, tval_type_name(v->t));
        return false;
    }
    if (!(v->d >= lo && v->d <= hi)) {
        problem(origin, "%s = %g is outside %g..%g", key, v->d, lo, hi);
        return false;
    }
    *out = v->d;
    return true;
}
static int vpick(const struct tval *v, const char *origin, const char *key, const char *const *names, const int *vals, int n) {
    const char *s = vstr(v, origin, key);
    if (!s) return -1;
    for (int i = 0; i < n; i++)
        if (!strcasecmp(s, names[i])) return vals[i];
    char list[200] = "";
    for (int i = 0; i < n; i++) {
        if (i && strlen(list) + 2 < sizeof list) strcat(list, ", ");
        if (strlen(list) + strlen(names[i]) + 1 < sizeof list) strcat(list, names[i]);
    }
    problem(origin, "%s = \"%s\" is not one of: %s", key, s, list);
    return -1;
}
#define PICK(field, ...)                                                                    \
    do {                                                                                    \
        static const char *const nm_[] = {__VA_ARGS__};                                     \
        int r_ = vpick(v, origin, key, nm_, vals_, (int)(sizeof nm_ / sizeof nm_[0]));       \
        if (r_ >= 0) field = r_;                                                            \
    } while (0)

static void expand_home(char *dst, size_t n, const char *path) {
    if (path[0] == '~' && path[1] == '/' && getenv("HOME")) snprintf(dst, n, "%s/%s", getenv("HOME"), path + 2);
    else snprintf(dst, n, "%s", path);
}

// Deck wallpaper: absolute, ~/..., or relative to the deck file's directory / the longboard decks dir.
static bool resolve_image(char *dst, size_t n, const char *val, const char *deck_path) {
    if (!val || !val[0]) return false;
    char buf[PATH_MAX];
    if (val[0] == '/' || (val[0] == '~' && val[1] == '/')) {
        expand_home(buf, sizeof buf, val);
        if (!file_exists(buf)) return false;
        snprintf(dst, n, "%s", buf);
        return true;
    }
    const char *bases[3] = {NULL, NULL, NULL};
    char d1[PATH_MAX], d2[PATH_MAX], d3[PATH_MAX];
    if (deck_path) {
        snprintf(d1, sizeof d1, "%s", deck_path);
        bases[0] = dirname(d1);
    }
    const char *root = getenv("HYPRBRO_ROOT");
    if (root) {
        snprintf(d2, sizeof d2, "%s/longboard/decks", root);
        snprintf(d3, sizeof d3, "%s/longboard", root);
        bases[1] = d2;
        bases[2] = d3;
    }
    for (int i = 0; i < 3; i++) {
        if (!bases[i]) continue;
        if (snprintf(buf, sizeof buf, "%s/%s", bases[i], val) >= (int)sizeof buf) continue;
        if (file_exists(buf)) {
            snprintf(dst, n, "%s", buf);
            return true;
        }
    }
    return false;
}

static void font_family(char *dst, size_t n, const char *spec) {
    // "Inter 11" -> "Inter"; "JetBrainsMono Nerd Font 11" -> "JetBrainsMono Nerd Font"
    snprintf(dst, n, "%s", spec);
    size_t len = strlen(dst);
    while (len && isspace((unsigned char)dst[len - 1])) dst[--len] = 0;
    size_t end = len;
    while (end && (isdigit((unsigned char)dst[end - 1]) || dst[end - 1] == '.')) end--;
    if (end < len && end && isspace((unsigned char)dst[end - 1])) {
        dst[end] = 0;
        while (end && isspace((unsigned char)dst[end - 1])) dst[--end] = 0;
    }
}

static const struct { const char *name, *text; } SLIDE_PRESETS[] = {
    {"slide", "slide to unlock"},     {"default", "slide to unlock"}, {"third-eye", "third eye to unlock"},
    {"third eye", "third eye to unlock"}, {"warrant", "get a warrant"},
};

// The words of the password step ([text]). Copy presets fill every string the user didn't set.
// Bro and plain provide different prompts. Both show PAM errors, keyboard layout and
// authentication service failures verbatim.
const char *const TEXT_KEYS[TX_COUNT] = {"prompt", "subtext", "checking", "empty", "wrong", "tries", "cooldown", "caps", "success"};
static const struct { const char *name, *title; const char *s[TX_COUNT]; } COPY[] = {
    {"bro", "the house voice: a friend at the door of your own place",
     {"let yourself in",                         // prompt (in the field)
      "enter your password  ·  esc to go back",  // subtext (under the field)
      "one sec…",                           // checking
      "password first, then enter",              // empty (Enter with nothing typed)
      "not quite. try again.",                   // wrong
      "not quite. {tries} left before a timeout.",  // tries (one or two left)
      "too many tries. take a breather. {time}",  // cooldown (faillock)
      "caps lock is on. no cap.",                // caps
      "welcome home, bro"}},                     // success
    {"plain", "neutral words, nothing in character",
     {"Password", "Enter your password  ·  Esc to go back", "Checking…", "Type your password, then press Enter",
      "Wrong password. Try again.", "Wrong password. {tries} left before a timeout.", "Too many attempts. Try again in {time}.",
      "Caps Lock is on", ""}},
};
#define N_COPY ((int)(sizeof COPY / sizeof COPY[0]))
int config_copy_count(void) { return N_COPY; }
const char *config_copy_name(int i) { return i >= 0 && i < N_COPY ? COPY[i].name : NULL; }
const char *config_copy_text(int copy, int id) {
    if (copy < 0 || copy >= N_COPY || id < 0 || id >= TX_COUNT) return "";
    return COPY[copy].s[id];
}

void text_expand(const char *tmpl, char *out, size_t n, int tries_left, int seconds) {
    if (!n) return;
    size_t o = 0;
    out[0] = 0;
    for (const char *p = tmpl; *p && o + 1 < n;) {
        char rep[32];
        const char *r = NULL;
        size_t skip = 0;
        if (*p == '{') {
            if (!strncmp(p, "{n}", 3)) snprintf(rep, sizeof rep, "%d", tries_left), r = rep, skip = 3;
            else if (!strncmp(p, "{tries}", 7)) snprintf(rep, sizeof rep, "%d %s", tries_left, tries_left == 1 ? "try" : "tries"), r = rep, skip = 7;
            else if (!strncmp(p, "{time}", 6)) {
                if (seconds >= 3600) snprintf(rep, sizeof rep, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
                else snprintf(rep, sizeof rep, "%d:%02d", seconds < 0 ? 0 : seconds / 60, seconds < 0 ? 0 : seconds % 60);
                r = rep, skip = 6;
            }
        }
        if (r) {
            for (const char *q = r; *q && o + 1 < n; q++) out[o++] = *q;
            p += skip;
        } else out[o++] = *p++;
    }
    // never end inside a UTF-8 sequence (a cut one is dropped; a complete one stays)
    size_t k = o;
    while (k > 0 && ((unsigned char)out[k - 1] & 0xC0) == 0x80) k--;
    if (k > 0 && ((unsigned char)out[k - 1] & 0xC0) == 0xC0) {
        unsigned char lead = (unsigned char)out[k - 1];
        size_t need = lead >= 0xF0 ? 4 : lead >= 0xE0 ? 3 : 2;
        if (o - (k - 1) < need) o = k - 1;
    }
    out[o] = 0;
}

// clock + UI font pairings (fonts.pair); the two families can still be set one by one
static const struct { const char *name, *clock, *ui; } FONT_PAIRS[] = {
    {"chakra-petch", "Chakra Petch", "Inter"},
    {"orbitron", "Orbitron", "Inter"},
    {"michroma", "Michroma", "Inter"},
    {"share-tech-mono", "Share Tech Mono", "Share Tech Mono"},
};
#define N_PAIRS ((int)(sizeof FONT_PAIRS / sizeof FONT_PAIRS[0]))
int config_font_pair_count(void) { return N_PAIRS; }
const char *config_font_pair_name(int i) { return i >= 0 && i < N_PAIRS ? FONT_PAIRS[i].name : NULL; }

static bool text_ok(const char *s, const char *origin, const char *key, size_t max) {
    if (!utf8_valid(s)) {
        problem(origin, "%s is not valid UTF-8", key);
        return false;
    }
    for (const unsigned char *p = (const unsigned char *)s; *p; p++)
        if (*p < 0x20 || *p == 0x7f) {
            problem(origin, "%s: one line only (no tabs, newlines or control characters)", key);
            return false;
        }
    if (strlen(s) >= max) {
        problem(origin, "%s is longer than %zu bytes", key, max - 1);
        return false;
    }
    return true;
}

static bool scene_name_ok(const char *name, const char *origin, const char *key) {
    const struct scene_def *d = scene_find(name);
    if (d && strcmp(d->kind, "test")) return true;
    char list[160] = "";
    for (int i = 0; i < scene_count(); i++) {
        const struct scene_def *s = scene_at(i);
        if (!strcmp(s->kind, "test")) continue;
        if (strlen(list) + strlen(s->name) + 3 < sizeof list) {
            if (list[0]) strcat(list, ", ");
            strcat(list, s->name);
        }
    }
    problem(origin, "%s: there is no scene \"%s\" (scenes: %s)", key, name, list);
    return false;
}

static struct output_cfg *out_cfg(struct config *c, const char *name) {
    for (int i = 0; i < c->n_outs; i++)
        if (!strcmp(c->outs[i].name, name)) return &c->outs[i];
    if (c->n_outs >= MAX_OUTPUT_CFG) return NULL;
    struct output_cfg *o = &c->outs[c->n_outs++];
    memset(o, 0, sizeof *o);
    snprintf(o->name, sizeof o->name, "%s", name);
    return o;
}

// background value: auto | wallpaper | motif | <scene> | an image path
static bool parse_bg(const char *s, enum bgkind *k, char *scene, size_t sn, char *image, size_t in, const char *origin, const char *key,
                     const char *deck_path) {
    if (!strcasecmp(s, "auto")) *k = BG_AUTO;
    else if (!strcasecmp(s, "wallpaper")) *k = BG_WALLPAPER;
    else if (!strcasecmp(s, "motif")) *k = BG_MOTIF;
    else if (strchr(s, '/') || strchr(s, '.')) {
        if (!resolve_image(image, in, s, deck_path)) {
            problem(origin, "%s: image \"%s\" not found", key, s);
            return false;
        }
        *k = BG_IMAGE;
    } else {
        if (!scene_name_ok(s, origin, key)) return false;
        *k = BG_SCENE;
        snprintf(scene, sn, "%s", s);
    }
    return true;
}
static bool parse_amb(const char *s, enum ambkind *k, char *scene, size_t sn, const char *origin, const char *key) {
    if (!strcasecmp(s, "auto")) *k = AMB_AUTO;
    else if (!strcasecmp(s, "mirror")) *k = AMB_MIRROR;
    else if (!strcasecmp(s, "static")) *k = AMB_STATIC;
    else if (!strcasecmp(s, "off")) *k = AMB_OFF;
    else {
        if (!scene_name_ok(s, origin, key)) return false;
        *k = AMB_SCENE;
        snprintf(scene, sn, "%s", s);
    }
    return true;
}

static const char *const CRT_FX_NAMES[CRT_NFX] = {"aberration", "scanlines", "mask", "curvature", "vignette", "flicker", "humbar", "bloom"};

static bool apply_preset(struct config *c, const char *name, const char *origin);

// One canonical key (TOML path). Returns false if the key is unknown (reported by the caller).
static bool set_key(struct config *c, const char *key, const struct tval *v, const char *origin, const char *deck_path) {
    static int vals_[16] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15};
    const char *s;
    bool b;
    double d;
    if (!strcmp(key, "preset")) {
        if ((s = vstr(v, origin, key))) apply_preset(c, s, origin);
    } else if (!strcmp(key, "look.transition")) {
        int r = vpick(v, origin, key, (const char *const[]){"crt", "glass", "none", "plain"}, vals_, 4);
        if (r == 0) c->style = STYLE_CRT, c->no_anim = false;
        else if (r == 1) c->style = STYLE_GLASS, c->no_anim = false;
        else if (r == 2) c->no_anim = true;
        else if (r == 3) c->style = STYLE_PLAIN;
    } else if (!strcmp(key, "look.bands")) {
        PICK(c->bands, "scanlines", "glass", "classic", "none");
    } else if (!strcmp(key, "look.slider")) {
        PICK(c->slider, "neon", "classic");
    } else if (!strcmp(key, "look.gems")) {
        int r = vpick(v, origin, key, (const char *const[]){"gems", "dots", "diamonds", "hex"}, vals_, 4);
        if (r >= 0) c->dots = r == 3 ? DOTS_GEMS : (enum dots)r;
    } else if (!strcmp(key, "look.emblem")) {
        PICK(c->emblem, "lock", "key", "none");
    } else if (!strcmp(key, "clock.style")) {
        PICK(c->clock_style, "neon", "classic", "glitch");
    } else if (!strcmp(key, "clock.format")) {
        PICK(c->clock, "auto", "24h", "12h");
    } else if (!strcmp(key, "clock.seconds")) {
        if (vbool(v, origin, key, &b)) c->seconds = b;
    } else if (!strcmp(key, "clock.position")) {
        int r = vpick(v, origin, key, (const char *const[]){"top", "center"}, vals_, 2);
        if (r >= 0) c->clock_center = r > 0;
    } else if (!strcmp(key, "clock.date")) {
        if (vbool(v, origin, key, &b)) c->date = b;
    } else if (!strcmp(key, "text.slide_effect")) {
        int r = vpick(v, origin, key, (const char *const[]){"none", "zalgo"}, vals_, 2);
        if (r >= 0) c->slide_zalgo = r == 1;
    } else if (!strcmp(key, "text.slide")) {
        if ((s = vstr(v, origin, key))) {
            const char *t = s;
            for (size_t i = 0; i < sizeof SLIDE_PRESETS / sizeof SLIDE_PRESETS[0]; i++)
                if (!strcasecmp(s, SLIDE_PRESETS[i].name)) t = SLIDE_PRESETS[i].text;
            if (!t[0]) problem(origin, "%s is empty", key);
            else if (text_ok(t, origin, key, sizeof c->label)) snprintf(c->label, sizeof c->label, "%s", t);
        }
    } else if (!strcmp(key, "text.copy")) {
        if ((s = vstr(v, origin, key))) {
            int r = -1;
            for (int i = 0; i < N_COPY; i++)
                if (!strcasecmp(s, COPY[i].name)) r = i;
            if (!strcasecmp(s, "default")) r = 0;
            if (r >= 0) c->copy = r;
            else problem(origin, "%s = \"%s\": the copy presets are bro, plain", key, s);
        }
    } else if (!strncmp(key, "text.", 5)) {
        int id = -1;
        for (int i = 0; i < TX_COUNT; i++)
            if (!strcmp(key + 5, TEXT_KEYS[i])) id = i;
        if (id < 0) return false;
        if ((s = vstr(v, origin, key)) && text_ok(s, origin, key, TEXT_MAX)) {
            snprintf(c->text[id], TEXT_MAX, "%s", s);
            c->text_set[id] = true;
        }
    } else if (!strcmp(key, "fonts.label_case")) {
        int r = vpick(v, origin, key, (const char *const[]){"upper", "as-written"}, vals_, 2);
        if (r >= 0) c->label_case = (enum labelcase)r;
    } else if (!strcmp(key, "fonts.pair")) {
        if ((s = vstr(v, origin, key))) {
            int r = -1;
            for (int i = 0; i < N_PAIRS; i++)
                if (!strcasecmp(s, FONT_PAIRS[i].name)) r = i;
            if (r < 0) problem(origin, "%s = \"%s\": the pairs are chakra-petch, orbitron, michroma, share-tech-mono", key, s);
            else {
                snprintf(c->font_clock, sizeof c->font_clock, "%s", FONT_PAIRS[r].clock);
                snprintf(c->font, sizeof c->font, "%s", FONT_PAIRS[r].ui);
            }
        }
    } else if (!strcmp(key, "fonts.clock") || !strcmp(key, "fonts.ui")) {
        if ((s = vstr(v, origin, key))) {
            if (!s[0] || !utf8_valid(s)) problem(origin, "%s: not a font family name", key);
            else font_family(!strcmp(key, "fonts.ui") ? c->font : c->font_clock, sizeof c->font, s);
        }
    } else if (!strcmp(key, "widgets.media") || !strcmp(key, "widgets.battery") || !strcmp(key, "widgets.notifications")) {
        enum widgetpos *pos = key[8] == 'm' ? &c->media_pos : key[8] == 'b' ? &c->battery_pos : &c->notif_pos;
        bool *on = key[8] == 'm' ? &c->media : key[8] == 'b' ? &c->battery : &c->notifications;
        if (v->t == TV_BOOL) {
            *on = v->b;
            if (v->b && *pos == WP_OFF) *pos = key[8] == 'm' ? WP_CENTER : key[8] == 'b' ? WP_TOP_RIGHT : WP_TOP;
        } else {
            int r;
            if (key[8] == 'm') r = vpick(v, origin, key, (const char *const[]){"off", "center", "bottom"}, vals_, 3);
            else if (key[8] == 'b') r = vpick(v, origin, key, (const char *const[]){"off", "top-right", "top-left"}, (const int[]){0, WP_TOP_RIGHT, WP_TOP_LEFT}, 3);
            else r = vpick(v, origin, key, (const char *const[]){"off", "top", "top-left"}, (const int[]){0, WP_TOP, WP_TOP_LEFT}, 3);
            if (r >= 0) {
                *pos = (enum widgetpos)r;
                *on = r != WP_OFF;
            }
        }
    } else if (!strcmp(key, "widgets.notify_glint")) {
        if (v->t == TV_BOOL) c->notify_glint = v->b ? NG_GLINT : NG_OFF;
        else {
            int r = vpick(v, origin, key, (const char *const[]){"off", "glint", "urgent"}, (const int[]){NG_OFF, NG_GLINT, NG_URGENT}, 3);
            if (r >= 0) c->notify_glint = (enum notify_glint)r;
        }
    } else if (!strcmp(key, "widgets.artwork")) {
        if (vbool(v, origin, key, &b)) c->artwork = b;
    } else if (!strcmp(key, "widgets.media_controls")) {
        if (vbool(v, origin, key, &b)) c->media_controls = b;
    } else if (!strcmp(key, "widgets.fetch_art")) {
        if (vbool(v, origin, key, &b)) c->fetch_art = b;
    } else if (!strcmp(key, "background.scene")) {
        if ((s = vstr(v, origin, key))) {
            enum bgkind k = c->bg;
            if (parse_bg(s, &k, c->bg_scene, sizeof c->bg_scene, c->bg_image, sizeof c->bg_image, origin, key, deck_path)) c->bg = k;
        }
    } else if (!strcmp(key, "background.image")) {
        if ((s = vstr(v, origin, key))) {
            if (resolve_image(c->wallpaper, sizeof c->wallpaper, s, deck_path)) {
                if (c->bg == BG_AUTO || c->bg == BG_WALLPAPER) c->bg = BG_IMAGE;
            } else problem(origin, "%s: image \"%s\" not found", key, s);
        }
    } else if (!strcmp(key, "background.blur")) {
        if (vnum(v, origin, key, 0, 3, &d)) c->bg_blur = (float)d;
    } else if (!strcmp(key, "background.dim")) {
        if (vnum(v, origin, key, 0, 1, &d)) c->bg_dim = (float)d;
    } else if (!strcmp(key, "background.quality")) {
        int r = vpick(v, origin, key, (const char *const[]){"auto", "low", "medium", "high", "static"}, vals_, 5);
        if (r >= 0) c->bg_quality = r - 1;  // auto = -1
    } else if (!strcmp(key, "background.fps")) {
        if (vnum(v, origin, key, 5, 60, &d)) c->bg_fps = (int)d;
    } else if (!strcmp(key, "background.prism_shape")) {
        if ((s = vstr(v, origin, key))) {
            if (!strcmp(s, "crystal") || !strcmp(s, "d20") || !strcmp(s, "d6") || !strcmp(s, "d8")) {
                c->prism_cut = !strcmp(s, "d20") ? PRISM_D20 : !strcmp(s, "d6") ? PRISM_D6 :
                    !strcmp(s, "d8") ? PRISM_D8 : PRISM_CRYSTAL;
                c->prism_path[0] = 0;
            } else {
                char path[PATH_MAX];
                expand_home(path, sizeof path, s);
                if (path[0] != '/' || strlen(path) >= sizeof path - 1 || strpbrk(path, "\r\n\t") ||
                    !prism_mesh_load(path, &c->prism_mesh))
                    problem(origin, "%s: use crystal, d20, d6, d8, or an absolute path to a closed OBJ (4–48 triangles)", key);
                else {
                    c->prism_cut = PRISM_MESH;
                    snprintf(c->prism_path, sizeof c->prism_path, "%s", path);
                }
            }
        }
    } else if (!strcmp(key, "background.nightmarket_walk")) {
        if (vbool(v, origin, key, &b)) c->nightmarket_walk = b;
    } else if (!strcmp(key, "background.nightmarket_props")) {
        if (vbool(v, origin, key, &b)) c->nightmarket_props = b;
    } else if (!strcmp(key, "background.ambient")) {
        if ((s = vstr(v, origin, key))) {
            enum ambkind k = c->amb;
            if (parse_amb(s, &k, c->amb_scene, sizeof c->amb_scene, origin, key)) c->amb = k;
        }
    } else if (!strncmp(key, "outputs.", 8)) {
        const char *rest = key + 8, *dot = strrchr(rest, '.');
        if (!dot || dot == rest || (size_t)(dot - rest) >= sizeof c->outs[0].name) {
            problem(origin, "%s: use [outputs.NAME] with background = ... / ambient = ...", key);
            return true;
        }
        char name[32];
        snprintf(name, sizeof name, "%.*s", (int)(dot - rest), rest);
        struct output_cfg *o = out_cfg(c, name);
        if (!o) {
            problem(origin, "%s: more than %d outputs configured", key, MAX_OUTPUT_CFG);
            return true;
        }
        if (!strcmp(dot + 1, "background")) {
            if ((s = vstr(v, origin, key))) {
                enum bgkind k = o->bg;
                if (parse_bg(s, &k, o->scene, sizeof o->scene, o->image, sizeof o->image, origin, key, deck_path)) o->bg = k;
            }
        } else if (!strcmp(dot + 1, "ambient")) {
            if ((s = vstr(v, origin, key))) {
                enum ambkind k = o->amb;
                if (parse_amb(s, &k, o->amb_scene, sizeof o->amb_scene, origin, key)) o->amb = k;
            }
        } else return false;
    } else if (!strcmp(key, "crt.level")) {
        PICK(c->crt, "off", "subtle", "medium", "full");
    } else if (!strcmp(key, "crt.kicks")) {
        if (vbool(v, origin, key, &b)) c->crt_kicks = b;
    } else if (!strncmp(key, "crt.", 4)) {
        int fx = -1;
        for (int i = 0; i < CRT_NFX; i++)
            if (!strcmp(key + 4, CRT_FX_NAMES[i])) fx = i;
        if (fx < 0) return false;
        if (vnum(v, origin, key, 0, 1, &d)) {
            c->crt_fx[fx] = (float)d;
            c->crt_set[fx] = true;
        }
    } else if (!strncmp(key, "colors.", 7)) {
        const char *k = key + 7;
        rgba *dst = !strcmp(k, "accent") ? &c->pal.accent : !strcmp(k, "accent2") ? &c->pal.accent2 : !strcmp(k, "bg") ? &c->pal.bg : NULL;
        if (dst) {
            rgba col;
            if ((s = vstr(v, origin, key))) {
                if (parse_color(s, &col)) *dst = col;
                else problem(origin, "%s = \"%s\" is not a color like \"#5185ff\"", key, s);
            }
        } else if (!strcmp(k, "rainbow")) {
            if (v->t != TV_ARR || v->n < 2 || v->n > 8) problem(origin, "%s should be a list of 2 to 8 colors", key);
            else {
                rgba cols[8];
                int n = 0;
                for (int i = 0; i < v->n; i++) {
                    if (v->arr[i].t != TV_STR || !parse_color(v->arr[i].s, &cols[n])) {
                        problem(origin, "%s: entry %d is not a color like \"#5185ff\"", key, i + 1);
                        n = -1;
                        break;
                    }
                    n++;
                }
                if (n >= 2) {
                    memcpy(c->pal.rainbow, cols, sizeof cols[0] * n);
                    c->pal.n_rainbow = n;
                }
            }
        } else return false;
    } else if (!strcmp(key, "monitors.others")) {
        int r = vpick(v, origin, key, (const char *const[]){"clock", "full", "blank", "black"}, vals_, 4);
        if (r >= 0) c->others = r == 3 ? OTHERS_BLANK : (enum others)r;
    } else if (!strcmp(key, "monitors.main")) {
        if ((s = vstr(v, origin, key))) snprintf(c->main_output, sizeof c->main_output, "%s", s);
    } else if (!strcmp(key, "behavior.shimmer_seconds")) {
        if (vnum(v, origin, key, 0, 3600, &d)) c->shimmer_seconds = (int)d;
    } else if (!strcmp(key, "behavior.password_seconds")) {
        if (vnum(v, origin, key, 5, 3600, &d)) c->password_seconds = (int)d;
    } else if (!strcmp(key, "auth.pam_service")) {
        if ((s = vstr(v, origin, key))) {
            if (!s[0] || strchr(s, '/') || s[0] == '.') problem(origin, "%s: not a PAM service name", key);
            else snprintf(c->pam_service, sizeof c->pam_service, "%s", s);
        }
    } else return false;
    return true;
}

static void set_str_key(struct config *c, const char *key, const char *val, const char *origin) {
    struct tval v = {.t = TV_STR, .s = (char *)val};
    if (!set_key(c, key, &v, origin, NULL)) problem(origin, "unknown option %s", key);
}

// ------------------------------------------------------------------------------------------ presets
// Bundles of options. A layer's preset is applied before that layer's own keys.
static const struct {
    const char *name, *title;
    const char *kv[24][2];
} PRESETS[] = {
    {"neon", "neon glass: scanline bands, neon clock, chamfered slider, live background, the CRT tube",
     {{"look.transition", "crt"}, {"look.bands", "scanlines"}, {"look.slider", "neon"}, {"look.gems", "gems"}, {"look.emblem", "lock"},
      {"clock.style", "neon"}, {"fonts.clock", "Chakra Petch"}, {"fonts.ui", "Inter"}, {"background.scene", "auto"}, {"crt.level", "medium"},
      {NULL, NULL}}},
    {"golden-era", "the iOS 6 homage: glossy bars, thin clock, the classic knob and dots, the wallpaper",
     {{"look.transition", "crt"}, {"look.bands", "classic"}, {"look.slider", "classic"}, {"look.gems", "dots"}, {"look.emblem", "lock"},
      {"clock.style", "classic"}, {"fonts.clock", "Inter"}, {"fonts.ui", "Inter"}, {"background.scene", "wallpaper"}, {"crt.level", "off"},
      {NULL, NULL}}},
    {"terminal", "phosphor terminal: monospace, scanline bands, dots, CRT full, dark smoke behind",
     {{"look.transition", "crt"}, {"look.bands", "scanlines"}, {"look.slider", "neon"}, {"look.gems", "dots"}, {"look.emblem", "none"},
      {"clock.style", "neon"}, {"fonts.clock", "JetBrains Mono"}, {"fonts.ui", "JetBrains Mono"}, {"background.scene", "shadows"},
      {"crt.level", "full"}, {"crt.flicker", "0"}, {"crt.humbar", "0.4"}, {NULL, NULL}}},
    {"minimal", "just the clock and the slider over the blurred wallpaper",
     {{"look.transition", "crt"}, {"look.bands", "none"}, {"look.slider", "neon"}, {"look.gems", "dots"}, {"look.emblem", "none"},
      {"clock.style", "neon"}, {"fonts.clock", "Chakra Petch"}, {"fonts.ui", "Inter"}, {"background.scene", "wallpaper"},
      {"widgets.media", "off"}, {"crt.level", "off"}, {NULL, NULL}}},
};
#define N_PRESETS ((int)(sizeof PRESETS / sizeof PRESETS[0]))
int config_preset_count(void) { return N_PRESETS; }
const char *config_preset_name(int i) { return i >= 0 && i < N_PRESETS ? PRESETS[i].name : NULL; }
const char *config_preset_title(int i) { return i >= 0 && i < N_PRESETS ? PRESETS[i].title : NULL; }

static bool apply_preset(struct config *c, const char *name, const char *origin) {
    for (int i = 0; i < N_PRESETS; i++) {
        if (strcasecmp(name, PRESETS[i].name)) continue;
        snprintf(c->preset, sizeof c->preset, "%s", PRESETS[i].name);
        char org[64];
        snprintf(org, sizeof org, "preset %s", PRESETS[i].name);
        for (int k = 0; k < 24 && PRESETS[i].kv[k][0]; k++) {
            const char *key = PRESETS[i].kv[k][0], *val = PRESETS[i].kv[k][1];
            if (!strncmp(key, "crt.", 4) && strcmp(key, "crt.level")) {  // numeric strengths
                struct tval v = {.t = TV_FLOAT, .d = atof(val)};
                set_key(c, key, &v, org, NULL);
            } else set_str_key(c, key, val, org);
        }
        return true;
    }
    char list[120] = "";
    for (int i = 0; i < N_PRESETS; i++) {
        if (i) strcat(list, ", ");
        strcat(list, PRESETS[i].name);
    }
    problem(origin, "preset \"%s\" does not exist (presets: %s)", name, list);
    return false;
}

// ------------------------------------------------------------------------------------------ the deck
// json -> tval (strings, numbers, bools, arrays of those)
static bool j2t(json_object *j, struct tval *v) {
    memset(v, 0, sizeof *v);
    if (!j) return false;
    switch (json_object_get_type(j)) {
    case json_type_string: v->t = TV_STR; v->s = strdup(json_object_get_string(j)); return v->s != NULL;
    case json_type_boolean: v->t = TV_BOOL; v->b = json_object_get_boolean(j); return true;
    case json_type_int: v->t = TV_INT; v->d = (double)json_object_get_int64(j); return true;
    case json_type_double: v->t = TV_FLOAT; v->d = json_object_get_double(j); return true;
    case json_type_array: {
        size_t n = json_object_array_length(j);
        if (n > 64) n = 64;
        v->t = TV_ARR;
        v->arr = calloc(n ? n : 1, sizeof *v->arr);
        if (!v->arr) return false;
        for (size_t i = 0; i < n; i++)
            if (j2t(json_object_array_get_idx(j, i), &v->arr[v->n])) v->n++;
        return true;
    }
    default: return false;
    }
}

// Validate an aggregate before committing it so one bad member cannot apply a partial update.
static bool set_object(struct config *c, const char *key, json_object *object, const char *origin) {
    struct config candidate = *c;
    if (!object || !json_object_is_type(object, json_type_object)) {
        problem(origin, "%s expects a JSON object", key);
        return false;
    }
    int before = config_problems.n;
    bool ok = true;
    json_object_object_foreach(object, member, value) {
        if (!strcmp(key, "text")) {
            bool line = false;
            for (int i = 0; i < TX_COUNT; i++) line |= !strcmp(member, TEXT_KEYS[i]);
            if (!line) {
                problem(origin, "unknown text line: %s", member);
                ok = false;
                continue;
            }
        }
        char field[128];
        int len = snprintf(field, sizeof field, "%s.%s", key, member);
        struct tval v;
        if (len < 0 || len >= (int)sizeof field || !j2t(value, &v)) {
            problem(origin, "invalid %s member: %s", key, member);
            ok = false;
            continue;
        }
        if (!set_key(&candidate, field, &v, origin, NULL)) {
            problem(origin, "unknown %s member: %s", key, member);
            ok = false;
        }
        tval_free(&v);
    }
    if (!ok || config_problems.n != before) return false;
    *c = candidate;
    return true;
}

// deck key (under "bouncer") -> canonical key
// deck names (flat, under "bouncer") of the canonical keys; the first one for a key is what `bro lock set` writes
static const struct { const char *deck, *canon; } DECK_MAP[] = {
    {"style", "look.transition"}, {"gems", "look.gems"},
    {"preset", "preset"}, {"transition", "look.transition"}, {"style", "look.transition"}, {"bands", "look.bands"},
    {"slider", "look.slider"}, {"dots", "look.gems"}, {"gems", "look.gems"}, {"emblem", "look.emblem"},
    {"clock_style", "clock.style"}, {"clock_format", "clock.format"}, {"seconds", "clock.seconds"},
    {"clock_position", "clock.position"}, {"date", "clock.date"}, {"slide_effect", "text.slide_effect"}, {"slide_text", "text.slide"}, {"label", "text.slide"},
    {"font_clock", "fonts.clock"}, {"font_ui", "fonts.ui"}, {"font", "fonts.ui"}, {"media", "widgets.media"},
    {"artwork", "widgets.artwork"}, {"colors", "colors"}, {"text", "text"},
    {"media_controls", "widgets.media_controls"}, {"fetch_art", "widgets.fetch_art"}, {"battery", "widgets.battery"},
    {"notifications", "widgets.notifications"}, {"notify_glint", "widgets.notify_glint"}, {"background", "background.scene"}, {"wallpaper", "background.image"},
    {"background_blur", "background.blur"}, {"background_dim", "background.dim"}, {"background_quality", "background.quality"},
    {"prism_shape", "background.prism_shape"}, {"nightmarket_walk", "background.nightmarket_walk"},
    {"nightmarket_props", "background.nightmarket_props"},
    {"background_fps", "background.fps"}, {"ambient", "background.ambient"}, {"crt", "crt.level"}, {"crt_kicks", "crt.kicks"},
    {"others", "monitors.others"}, {"main_output", "monitors.main"}, {"shimmer_seconds", "behavior.shimmer_seconds"},
    {"password_seconds", "behavior.password_seconds"}, {"pam_service", "auth.pam_service"},
    {"copy", "text.copy"}, {"label_case", "fonts.label_case"}, {"fonts", "fonts.pair"}, {"font_pair", "fonts.pair"},
};

static const char *deck_key(const char *k, const struct tval *v) {
    if (!strcmp(k, "clock")) {  // `clock` was the 12/24h format before round 2; now the style
        if (v->t == TV_STR && (!strcasecmp(v->s, "24h") || !strcasecmp(v->s, "12h") || !strcasecmp(v->s, "auto"))) return "clock.format";
        return "clock.style";
    }
    if (!strncmp(k, "crt_", 4) || !strncmp(k, "text_", 5)) {   // crt_bloom -> crt.bloom, text_prompt -> text.prompt
        static char buf[48];
        snprintf(buf, sizeof buf, "%.*s.%s", k[0] == 'c' ? 3 : 4, k, k + (k[0] == 'c' ? 4 : 5));
        return buf;
    }
    for (size_t i = 0; i < sizeof DECK_MAP / sizeof DECK_MAP[0]; i++)
        if (!strcmp(k, DECK_MAP[i].deck)) return DECK_MAP[i].canon;
    return NULL;
}

// canonical key -> its deck name (crt.bloom -> crt_bloom, text.prompt -> text_prompt, outputs.X.Y as is)
const char *config_deck_name(const char *canon) {
    static char buf[128];
    if (!canon) return NULL;
    for (size_t i = 0; i < sizeof DECK_MAP / sizeof DECK_MAP[0]; i++)
        if (!strcmp(canon, DECK_MAP[i].canon)) return DECK_MAP[i].deck;
    if (!strncmp(canon, "crt.", 4) || !strncmp(canon, "text.", 5)) {
        snprintf(buf, sizeof buf, "%s", canon);
        *strchr(buf, '.') = '_';
        return buf;
    }
    if (!strncmp(canon, "outputs.", 8) || strchr(canon, '.') == NULL) return canon;
    return NULL;
}

static json_object *jget(json_object *o, const char *key) {
    json_object *v = NULL;
    if (o && json_object_is_type(o, json_type_object) && json_object_object_get_ex(o, key, &v)) return v;
    return NULL;
}
static const char *jstr(json_object *o, const char *key) {
    json_object *v = jget(o, key);
    return v && json_object_is_type(v, json_type_string) ? json_object_get_string(v) : NULL;
}
static void jcolor(json_object *o, const char *key, rgba *out) {
    rgba c;
    if (parse_color(jstr(o, key), &c)) *out = c;
}

static json_object *read_settings(const char *path) {
    char *text = read_file(path, 1 << 20, NULL);
    if (!text) return NULL;
    json_object *obj = json_tokener_parse(text);
    free(text);
    return obj;
}

static bool less_motion(void) {
    const char *motion = getenv("HYPRBRO_MOTION");
    if (motion && (!strcmp(motion, "full") || !strcmp(motion, "less"))) return !strcmp(motion, "less");
    char path[PATH_MAX];
    snprintf(path, sizeof path, "%s/welcome/state.json", bro_state_dir());
    const char *paths[] = {path, "/var/lib/bros-install/welcome-preferences.json"};
    for (int i = 0; i < 2; i++) {
        json_object *prefs = read_settings(paths[i]);
        motion = jstr(prefs, "motion");
        int value = !motion ? -1 : !strcmp(motion, "less") ? 1 : !strcmp(motion, "full") ? 0 : -1;
        json_object_put(prefs);
        if (value >= 0) return value;
    }
    return false;
}

static bool permits_slide_effect(json_object *root) {
    json_object *flag = jget(root, "opt_in");
    if (flag && json_object_is_type(flag, json_type_string) && !strcmp(json_object_get_string(flag), "glitch")) return true;
    if (flag && json_object_is_type(flag, json_type_array))
        for (size_t i = 0; i < json_object_array_length(flag); i++) {
            json_object *v = json_object_array_get_idx(flag, i);
            if (json_object_is_type(v, json_type_string) && !strcmp(json_object_get_string(v), "glitch")) return true;
        }
    // bro lock set writes a personal LongBoard override. Check the actual user file.
    char path[PATH_MAX];
    const char *base = getenv("HYPRBRO_CONFIG"), *xdg = getenv("XDG_CONFIG_HOME");
    if (base && *base) snprintf(path, sizeof path, "%s/deck-overrides.json", base);
    else if (xdg && *xdg) snprintf(path, sizeof path, "%s/hyprbro/deck-overrides.json", xdg);
    else snprintf(path, sizeof path, "%s/.config/hyprbro/deck-overrides.json", getenv("HOME") ?: "");
    json_object *ov = read_settings(path);
    const char *name = jstr(root, "name");
    json_object *deck = name ? jget(jget(ov, "decks"), name) : NULL;
    const char *pick = jstr(jget(deck, "bouncer"), "slide_effect");
    if (!pick) pick = jstr(jget(jget(ov, "all"), "bouncer"), "slide_effect");
    bool allowed = pick && !strcasecmp(pick, "zalgo");
    json_object_put(ov);
    return allowed;
}

void config_motif(struct config *c, const char *name) {
    static const char *const M[] = {"ring", "star", "flame", "grid", "blossom", "eclipse", "moth"};
    for (size_t i = 0; name && i < sizeof M / sizeof M[0]; i++)
        if (!strcasecmp(name, M[i])) c->motif = (enum motif)i;
}

static void load_deck(struct config *c) {
    const char *path = getenv("HYPRBRO_DECK");
    char def[PATH_MAX];
    if (!path || !path[0]) {
        snprintf(def, sizeof def, "%s/deck.json", bro_state_dir());
        path = def;
    }
    size_t len;
    char *txt = read_file(path, 4 << 20, &len);
    if (!txt) return;
    json_object *root = json_tokener_parse(txt);
    free(txt);
    if (!root) {
        problem("deck", "%s is not valid JSON (deck options ignored)", path);
        return;
    }
    if (json_object_get_boolean(jget(jget(root, "_resolved"), "less_motion"))) c->less_motion = true;
    json_object *pal = jget(root, "palette");
    if (pal) {
        json_object *rb = jget(pal, "rainbow");
        if (rb && json_object_is_type(rb, json_type_array)) {
            int n = 0;
            for (size_t i = 0; i < json_object_array_length(rb) && n < 8; i++) {
                json_object *e = json_object_array_get_idx(rb, i);
                rgba col;
                if (e && json_object_is_type(e, json_type_string) && parse_color(json_object_get_string(e), &col)) c->pal.rainbow[n++] = col;
            }
            if (n >= 2) c->pal.n_rainbow = n;
        }
        jcolor(pal, "accent", &c->pal.accent);
        jcolor(pal, "accent2", &c->pal.accent2);
        jcolor(pal, "bg", &c->pal.bg);
        jcolor(pal, "surface", &c->pal.surface);
        jcolor(pal, "fg", &c->pal.fg);
        jcolor(pal, "muted", &c->pal.muted);
        jcolor(pal, "good", &c->pal.good);
        jcolor(pal, "warn", &c->pal.warn);
        jcolor(pal, "bad", &c->pal.bad);
    }
    config_motif(c, jstr(root, "motif"));
    json_object *fit = jget(root, "fit");
    if (jstr(fit, "font_ui")) font_family(c->font, sizeof c->font, jstr(fit, "font_ui"));
    resolve_image(c->wallpaper, sizeof c->wallpaper, jstr(root, "wallpaper"), path);
    json_object *b = jget(root, "bouncer");
    if (b && json_object_is_type(b, json_type_object)) {
        // the deck's preset first, then its keys
        struct tval pv;
        if (j2t(jget(b, "preset"), &pv)) {
            if (pv.t == TV_STR) apply_preset(c, pv.s, "deck");
            tval_free(&pv);
        }
        for (int i = 0; i < 2; i++) {
            const char *key = i == 0 ? "colors" : "text";
            json_object *object = jget(b, key);
            if (object) set_object(c, key, object, "deck");
        }
        json_object_object_foreach(b, k, jv) {
            if (!strcmp(k, "colors") || !strcmp(k, "text")) continue;
            if (!strcmp(k, "preset")) continue;
            if (!strcmp(k, "outputs") && json_object_is_type(jv, json_type_object)) {   // per monitor
                json_object_object_foreach(jv, on, oj) {
                    if (!json_object_is_type(oj, json_type_object)) continue;
                    json_object_object_foreach(oj, ok, ov) {
                        struct tval v;
                        if (!j2t(ov, &v)) continue;
                        char canon[96], origin[120];
                        snprintf(canon, sizeof canon, "outputs.%s.%s", on, ok);
                        snprintf(origin, sizeof origin, "deck bouncer.outputs.%s.%s", on, ok);
                        if (!set_key(c, canon, &v, origin, path)) problem("deck", "unknown option bouncer.outputs.%s.%s", on, ok);
                        tval_free(&v);
                    }
                }
                continue;
            }
            struct tval v;
            if (!j2t(jv, &v)) continue;
            const char *canon = deck_key(k, &v);
            if (canon && !strcmp(canon, "text.slide_effect") && v.t == TV_STR &&
                !strcasecmp(v.s, "zalgo") && !permits_slide_effect(root)) {
                tval_free(&v);
                continue;
            }
            char origin[80];
            snprintf(origin, sizeof origin, "deck bouncer.%s", k);
            if (!canon || !set_key(c, canon, &v, origin, path)) problem("deck", "unknown option bouncer.%s", k);
            tval_free(&v);
        }
    }
    json_object_put(root);
}

// ------------------------------------------------------------------------------------------ the user file
const char *config_user_path(void) {
    static char p[PATH_MAX];
    const char *e = getenv("BOUNCER_CONFIG");
    if (e && *e) return e;
    const char *cfg = getenv("HYPRBRO_CONFIG");
    if (cfg && cfg[0]) snprintf(p, sizeof p, "%s/bouncer.toml", cfg);
    else {
        const char *x = getenv("XDG_CONFIG_HOME");
        if (x && x[0] == '/') snprintf(p, sizeof p, "%s/hyprbro/bouncer.toml", x);
        else snprintf(p, sizeof p, "%s/.config/hyprbro/bouncer.toml", getenv("HOME") ? getenv("HOME") : "");
    }
    return p;
}

static void load_user_file(struct config *c) {
    const char *path = config_user_path();
    snprintf(config_problems.file, sizeof config_problems.file, "%s", path);
    size_t len = 0;
    char *txt = read_file(path, 256 * 1024 + 1, &len);
    if (!txt) return;
    config_problems.file_read = true;
    struct tdoc doc;
    if (!toml_parse(txt, len, &doc)) {
        char org[PATH_MAX + 16];
        snprintf(org, sizeof org, "%s:%d", path, doc.err_line);
        problem(org, "%s - the whole file is ignored until this is fixed", doc.err);
        toml_free(&doc);
        free(txt);
        return;
    }
    free(txt);
    const char *base = strrchr(path, '/') ? strrchr(path, '/') + 1 : path;
    for (int i = 0; i < doc.n; i++)  // preset first
        if (!strcmp(doc.kv[i].key, "preset")) {
            char org[96];
            snprintf(org, sizeof org, "%s:%d", base, doc.kv[i].line);
            set_key(c, "preset", &doc.kv[i].v, org, NULL);
        }
    for (int i = 0; i < doc.n; i++) {
        if (!strcmp(doc.kv[i].key, "preset")) continue;
        char org[96];
        snprintf(org, sizeof org, "%s:%d", base, doc.kv[i].line);
        if (!set_key(c, doc.kv[i].key, &doc.kv[i].v, org, NULL)) problem(org, "unknown option %s", doc.kv[i].key);
    }
    toml_free(&doc);
}

// ------------------------------------------------------------------------------------------ layers
static void load_send_and_bail(struct config *c) {
    const char *s = getenv("HYPRBRO_SEND");
    char sbuf[64] = "";
    if (!s || !s[0]) {
        char p[PATH_MAX];
        snprintf(p, sizeof p, "%s/send", bro_state_dir());
        char *t = read_file(p, 63, NULL);
        if (t) {
            snprintf(sbuf, sizeof sbuf, "%s", t);
            free(t);
            s = sbuf;
        }
    }
    if (s) {
        while (isspace((unsigned char)*s)) s++;
        if (!strncasecmp(s, "full", 4)) c->send = SEND_FULL;
        else if (!strncasecmp(s, "chill", 5)) c->send = SEND_CHILL;
        else if (!strncasecmp(s, "locked", 6)) c->send = SEND_LOCKED_IN;
    }
    char bp[PATH_MAX];
    snprintf(bp, sizeof bp, "%s/bailed", bro_state_dir());
    struct stat st;
    c->bailed = stat(bp, &st) == 0;
}

// BOUNCER_* environment overrides (tests, one-off runs)
static void load_env(struct config *c) {
    static const struct { const char *env, *key; } E[] = {
        {"BOUNCER_PRESET", "preset"}, {"BOUNCER_STYLE", "look.transition"}, {"BOUNCER_BANDS", "look.bands"}, {"BOUNCER_SLIDER", "look.slider"},
        {"BOUNCER_DOTS", "look.gems"}, {"BOUNCER_EMBLEM", "look.emblem"}, {"BOUNCER_CLOCK", "clock.style"}, {"BOUNCER_CLOCK_FORMAT", "clock.format"},
        {"BOUNCER_LABEL", "text.slide"}, {"BOUNCER_FONT", "fonts.ui"}, {"BOUNCER_FONT_CLOCK", "fonts.clock"},
        {"BOUNCER_BACKGROUND", "background.scene"}, {"BOUNCER_AMBIENT", "background.ambient"}, {"BOUNCER_QUALITY", "background.quality"},
        {"BOUNCER_CRT", "crt.level"}, {"BOUNCER_OTHERS", "monitors.others"}, {"BOUNCER_PAM_SERVICE", "auth.pam_service"},
        {"BOUNCER_MAIN_OUTPUT", "monitors.main"}, {"BOUNCER_COPY", "text.copy"}, {"BOUNCER_LABEL_CASE", "fonts.label_case"},
        {"BOUNCER_FONT_PAIR", "fonts.pair"},
    };
    for (size_t i = 0; i < sizeof E / sizeof E[0]; i++) {
        const char *v = getenv(E[i].env);
        if (v && v[0]) set_str_key(c, E[i].key, v, E[i].env);
    }
    // tests: stands in for the deck's wallpaper (does not change what the background is)
    if (getenv("BOUNCER_WALLPAPER") && !resolve_image(c->wallpaper, sizeof c->wallpaper, getenv("BOUNCER_WALLPAPER"), NULL))
        problem("BOUNCER_WALLPAPER", "image not found");
    if (getenv("BOUNCER_SECONDS")) c->seconds = atoi(getenv("BOUNCER_SECONDS")) != 0;
    if (getenv("BOUNCER_NO_MEDIA")) c->media = false;
    if (getenv("BOUNCER_SHIMMER_SECONDS")) c->shimmer_seconds = atoi(getenv("BOUNCER_SHIMMER_SECONDS"));
}

// CRT strengths per level (anything set explicitly wins). Subtle: no flicker, no hum bar (house style 9:
// nothing that could look broken by default).
static void resolve_crt(struct config *c) {
    static const float LV[4][CRT_NFX] = {
        //  aberr scan  mask  curve vign  flick hum   bloom
        {0, 0, 0, 0, 0, 0, 0, 0},
        {0.35f, 0.30f, 0.10f, 0.0f, 0.30f, 0.0f, 0.0f, 0.30f},     // subtle
        {0.62f, 0.46f, 0.20f, 0.0f, 0.45f, 0.15f, 0.0f, 0.46f},    // medium (the default): edges you notice, a rare flicker
        {0.70f, 0.60f, 0.35f, 0.45f, 0.55f, 0.35f, 0.50f, 0.55f},  // full
    };
    for (int i = 0; i < CRT_NFX; i++)
        if (!c->crt_set[i]) c->crt_fx[i] = LV[c->crt][i];
}

static void resolve_text(struct config *c) {
    for (int i = 0; i < TX_COUNT; i++)
        if (!c->text_set[i]) snprintf(c->text[i], TEXT_MAX, "%s", COPY[c->copy >= 0 && c->copy < N_COPY ? c->copy : 0].s[i]);
}

void config_finish(struct config *c) {
    if (c->bailed) c->style = STYLE_PLAIN;
    resolve_text(c);
    if (c->send == SEND_LOCKED_IN) c->no_anim = true;
    if (!c->media) c->media_pos = WP_OFF;
    if (!c->battery) c->battery_pos = WP_OFF;
    if (!c->notifications) c->notif_pos = WP_OFF;
    resolve_crt(c);
}

void config_load(struct config *c) {
#ifdef BOUNCER_TEST_BUILD
    // nested test `configcrash`: a config that kills the locker must still end in a lock (safe-mode retry)
    if (getenv("BOUNCER_TEST_CRASH_CONFIG") && getenv("BOUNCER_TEST_ALLOW")) abort();
#endif
    memset(&config_problems, 0, sizeof config_problems);
    c->less_motion = less_motion();
    load_deck(c);
    load_user_file(c);
    load_send_and_bail(c);
    load_env(c);
    config_finish(c);
    for (int i = 0; i < config_problems.n; i++) LOGW("config: %s", config_problems.msg[i]);
}

void config_load_safe(struct config *c) {
    memset(&config_problems, 0, sizeof config_problems);
    load_send_and_bail(c);
    c->safe = true;
    c->bg = BG_WALLPAPER;
    c->crt = CRT_OFF;
    const char *w = getenv("BOUNCER_WALLPAPER");  // tests only
    if (w) resolve_image(c->wallpaper, sizeof c->wallpaper, w, NULL);
    config_finish(c);
}

// JSON only if the whole text is one JSON value ("12h" is text, not 12 and garbage)
static json_object *json_whole(const char *txt) {
    json_tokener *tok = json_tokener_new();
    if (!tok) return NULL;
    size_t n = strlen(txt);
    json_object *j = json_tokener_parse_ex(tok, txt, (int)n + 1);   // (with the NUL: "0.6" and "false" end there)
    if (json_tokener_get_error(tok) != json_tokener_success || (size_t)tok->char_offset < n) {
        if (j) json_object_put(j);
        j = NULL;
    }
    json_tokener_free(tok);
    if (j && json_object_is_type(j, json_type_double) && !isfinite(json_object_get_double(j))) {
        json_object_put(j);
        j = NULL;
    }
    return j;
}

// A name from the command line, the deck or the customizer -> the canonical key. Accepts CLI flags
// (--font-clock), deck names (font_clock, crt_bloom, text_prompt) and canonical keys (fonts.clock).
const char *config_canonical_key(const char *key) {
    static const struct { const char *flag, *key; } F[] = {
        {"preset", "preset"}, {"style", "look.transition"}, {"transition", "look.transition"}, {"bands", "look.bands"},
        {"slider", "look.slider"}, {"gems", "look.gems"}, {"emblem", "look.emblem"}, {"clock", "clock.style"},
        {"clock-format", "clock.format"}, {"seconds", "clock.seconds"}, {"slide-text", "text.slide"}, {"font-clock", "fonts.clock"},
        {"font-ui", "fonts.ui"}, {"background", "background.scene"}, {"ambient", "background.ambient"}, {"quality", "background.quality"},
        {"crt", "crt.level"}, {"image", "background.image"}, {"copy", "text.copy"}, {"fonts", "fonts.pair"}, {"font-pair", "fonts.pair"},
        {"label-case", "fonts.label_case"},
    };
    static char buf[128];
    if (!key || !key[0] || strlen(key) >= sizeof buf) return NULL;
    for (size_t i = 0; i < sizeof F / sizeof F[0]; i++)
        if (!strcmp(key, F[i].flag)) return F[i].key;
    if (strchr(key, '.')) return key;                       // already canonical (checked when set)
    char norm[128];
    snprintf(norm, sizeof norm, "%s", key);
    for (char *q = norm; *q; q++)
        if (*q == '-') *q = '_';
    struct tval sv = {.t = TV_STR, .s = (char *)""};
    const char *k = deck_key(norm, &sv);
    if (!k) return NULL;
    snprintf(buf, sizeof buf, "%s", k);
    return buf;
}

// "--bands glass" style overrides (preview, render-test, `bro lock set` checks). The value may be JSON
// (true, 0.6, "neon", ["#ff0000", ...]) or plain text; returns false (and reports) if it was not applied.
bool config_apply_cli(struct config *c, const char *key, const char *value) {
    const char *canon = config_canonical_key(key);
    char ck[128];
    if (!canon) {
        problem("command line", "unknown option %s", key);
        return false;
    }
    snprintf(ck, sizeof ck, "%s", canon);
    int before = config_problems.n;
    struct tval tv = {0};
    json_object *j = value[0] ? json_whole(value) : NULL;
    if (!strcmp(ck, "colors") || !strcmp(ck, "text")) {
        // The text editor can submit a JSON-encoded string containing the object.
        json_object *object = j && json_object_is_type(j, json_type_string) ? json_whole(json_object_get_string(j)) : json_object_get(j);
        bool ok = set_object(c, ck, object, "command line");
        json_object_put(object);
        json_object_put(j);
        return ok;
    }
    bool typed = j && !json_object_is_type(j, json_type_object) && j2t(j, &tv);
    if (j) json_object_put(j);
    if (!strcmp(ck, "clock.seconds") && !typed) {  // --seconds on|off|1|0
        tv.t = TV_BOOL;
        tv.b = strcmp(value, "0") && strcasecmp(value, "false") && strcasecmp(value, "off") && strcasecmp(value, "no");
        typed = true;
    }
    bool known;
    if (typed) {
        known = set_key(c, ck, &tv, "command line", NULL);
        tval_free(&tv);
        if (known && config_problems.n > before) {   // e.g. a slide text "2": try it as text
            static struct config_report first;
            first = config_problems;
            config_problems.n = before;
            struct tval sv = {.t = TV_STR, .s = (char *)value};
            known = set_key(c, ck, &sv, "command line", NULL);
            if (config_problems.n > before) config_problems = first;   // the typed attempt says more ("outside 0..1")
        }
    } else {
        struct tval sv = {.t = TV_STR, .s = (char *)value};
        known = set_key(c, ck, &sv, "command line", NULL);
    }
    if (!known) problem("command line", "unknown option %s", key);
    return known && config_problems.n == before;
}

// ------------------------------------------------------------------------------------------ dump + template
static const char *E3(int v, const char *a, const char *b, const char *c3) { return v == 0 ? a : v == 1 ? b : c3; }
static const char *wpname(enum widgetpos p) {
    return p == WP_OFF ? "off" : p == WP_CENTER ? "center" : p == WP_BOTTOM ? "bottom" : p == WP_TOP ? "top" : p == WP_TOP_LEFT ? "top-left" : "top-right";
}
static const char *bgname(enum bgkind k, const char *scene) {
    return k == BG_AUTO ? "auto" : k == BG_WALLPAPER ? "wallpaper" : k == BG_IMAGE ? "(image)" : k == BG_MOTIF ? "motif" : scene;
}

const char *config_background(const struct config *c) {
    return c->bg == BG_IMAGE && c->bg_image[0] ? c->bg_image : bgname(c->bg, c->bg_scene);
}

int config_check_scene(const char *value) {
    struct config c;
    config_defaults(&c);
    load_deck(&c);
    if (!config_apply_cli(&c, "background", value)) return 2;
    char scene[PATH_MAX];
    snprintf(scene, sizeof scene, "%s", config_background(&c));
    load_user_file(&c);
    if (strcmp(scene, config_background(&c))) {
        fprintf(stderr, "The lock scene is set in your Bouncer settings file (%s). Edit that setting to change the scene.\n", config_user_path());
        return 2;
    }
    load_env(&c);
    if (strcmp(scene, config_background(&c))) {
        fprintf(stderr, "A BOUNCER environment setting overrides the lock scene. Clear it before keeping a deck scene.\n");
        return 2;
    }
    puts(scene);
    return 0;
}

const char *config_scene_notice(const struct config *c) {
    if (c->bailed) return "Bouncer is bailed and uses a plain lock screen. Run bro unbail to restore scenes.";
    if (c->style == STYLE_PLAIN) return "The Plain lock style uses the wallpaper. Choose CRT or Glass to see scenes.";
    if (c->send == SEND_LOCKED_IN) return "Locked-in pauses lock scenes. Your choice will show when this power level ends.";
    for (int i = 0; i < c->n_outs; ++i)
        if (c->outs[i].bg != BG_AUTO) return "A per-display scene takes precedence on the displays it names.";
    return "";
}
static const char *ambname(enum ambkind k, const char *scene) {
    return k == AMB_AUTO ? "auto" : k == AMB_MIRROR ? "mirror" : k == AMB_STATIC ? "static" : k == AMB_OFF ? "off" : scene;
}
static void hexc(char *b, const rgba *c) {
    snprintf(b, 8, "#%02x%02x%02x", (int)lroundf(c->r * 255), (int)lroundf(c->g * 255), (int)lroundf(c->b * 255));
}

// a TOML basic string (quotes and backslashes escaped; the values never hold control characters)
static void toml_quote(FILE *f, const char *v) {
    fputc('"', f);
    for (const char *p = v; *p; p++) {
        if (*p == '"' || *p == '\\') fputc('\\', f);
        fputc(*p, f);
    }
    fputc('"', f);
}

static void tq(FILE *f, const char *k, const char *v) {
    fprintf(f, "%s = ", k);
    toml_quote(f, v);
    fputc('\n', f);
}

void config_dump(const struct config *c, FILE *f) {
    fprintf(f, "# effective lock screen options (preset %s; send %s%s%s)\n", c->preset, send_name(c->send), c->bailed ? ", bailed" : "",
            c->safe ? ", SAFE MODE" : "");
    fprintf(f, "preset = \"%s\"\n\n[look]\ntransition = \"%s\"\nbands = \"%s\"\nslider = \"%s\"\ngems = \"%s\"\nemblem = \"%s\"\n", c->preset,
            c->no_anim ? "none" : style_name(c->style), (const char *[]){"scanlines", "glass", "classic", "none"}[c->bands],
            c->slider == SLIDER_CLASSIC ? "classic" : "neon", E3(c->dots, "gems", "dots", "diamonds"), E3(c->emblem, "lock", "key", "none"));
    fprintf(f, "\n[clock]\nstyle = \"%s\"\nformat = \"%s\"\nseconds = %s\nposition = \"%s\"\ndate = %s\n", E3(c->clock_style, "neon", "classic", "glitch"),
            E3(c->clock, "auto", "24h", "12h"), c->seconds ? "true" : "false", c->clock_center ? "center" : "top", c->date ? "true" : "false");
    fprintf(f, "\n[text]\n");
    tq(f, "slide", c->label);
    tq(f, "slide_effect", c->slide_zalgo ? "zalgo" : "none");
    tq(f, "copy", config_copy_name(c->copy));
    for (int i = 0; i < TX_COUNT; i++) tq(f, TEXT_KEYS[i], c->text[i]);
    fprintf(f, "\n[fonts]\n");
    tq(f, "clock", c->font_clock);
    tq(f, "ui", c->font);
    tq(f, "label_case", c->label_case == CASE_UPPER ? "upper" : "as-written");
    fprintf(f, "\n[widgets]\nmedia = \"%s\"\nartwork = %s\nmedia_controls = %s\nfetch_art = %s\nbattery = \"%s\"\nnotifications = \"%s\"\nnotify_glint = \"%s\"\n", wpname(c->media_pos),
            c->artwork ? "true" : "false", c->media_controls ? "true" : "false", c->fetch_art ? "true" : "false", wpname(c->battery_pos), wpname(c->notif_pos),
            config_glint_name(c->notify_glint));
    fprintf(f, "\n[background]\n");
    tq(f, "scene", config_background(c));
    if (c->wallpaper[0]) fprintf(f, "image = \"%s\"\n", c->wallpaper);
    fprintf(f, "blur = %.2f\ndim = %.2f\nquality = \"%s\"\nfps = %d\nambient = \"%s\"\n", c->bg_blur, c->bg_dim,
            c->bg_quality < 0 ? "auto" : (const char *[]){"low", "medium", "high", "static"}[c->bg_quality], c->bg_fps, ambname(c->amb, c->amb_scene));
    tq(f, "prism_shape", c->prism_cut == PRISM_MESH ? c->prism_path : c->prism_cut == PRISM_D20 ? "d20" :
        c->prism_cut == PRISM_D6 ? "d6" : c->prism_cut == PRISM_D8 ? "d8" : "crystal");
    fprintf(f, "nightmarket_walk = %s\nnightmarket_props = %s\n",
            c->nightmarket_walk ? "true" : "false", c->nightmarket_props ? "true" : "false");
    for (int i = 0; i < c->n_outs; i++) {
        const struct output_cfg *o = &c->outs[i];
        fputs("\n[outputs.", f);
        toml_quote(f, o->name);
        fputs("]\n", f);
        if (o->bg != BG_AUTO) tq(f, "background", o->bg == BG_IMAGE ? o->image : bgname(o->bg, o->scene));
        if (o->amb != AMB_AUTO) tq(f, "ambient", ambname(o->amb, o->amb_scene));
    }
    fprintf(f, "\n[crt]\nlevel = \"%s\"\nkicks = %s\n", (const char *[]){"off", "subtle", "medium", "full"}[c->crt], c->crt_kicks ? "true" : "false");
    for (int i = 0; i < CRT_NFX; i++) fprintf(f, "%s = %.2f\n", CRT_FX_NAMES[i], c->crt_fx[i]);
    char h[8];
    fprintf(f, "\n[colors]\n");
    hexc(h, &c->pal.accent);
    fprintf(f, "accent = \"%s\"\n", h);
    hexc(h, &c->pal.accent2);
    fprintf(f, "accent2 = \"%s\"\nrainbow = [", h);
    for (int i = 0; i < c->pal.n_rainbow; i++) {
        hexc(h, &c->pal.rainbow[i]);
        fprintf(f, "%s\"%s\"", i ? ", " : "", h);
    }
    hexc(h, &c->pal.bg);
    fprintf(f, "]\nbg = \"%s\"\n", h);
    fprintf(f, "\n[monitors]\nothers = \"%s\"\nmain = \"%s\"\n", E3(c->others, "clock", "full", "blank"), c->main_output);
    fprintf(f, "\n[behavior]\nshimmer_seconds = %d\npassword_seconds = %d\n\n[auth]\npam_service = \"%s\"\n", c->shimmer_seconds, c->password_seconds,
            c->pam_service);
}

const char *config_template(void) {
    return
        "# ~/.config/hyprbro/bouncer.toml - your lock screen (HyprBro Bouncer). Every line is optional.\n"
        "# Order of strength: built-in defaults < the deck (bro deck ride) < this file. Try options without\n"
        "# locking: `bro lock preview` (it reloads this file when you save). Check it: `bro lock config`.\n"
        "# A mistake never stops the lock screen: a bad value is skipped (and listed by `bro lock config`).\n"
        "\n"
        "# preset = \"neon\"          # neon | golden-era (the iOS 6 homage) | terminal | minimal\n"
        "\n"
        "[look]\n"
        "# transition = \"crt\"       # crt (switch-off / warm-up) | glass | none\n"
        "# bands = \"scanlines\"      # scanlines | glass | classic (iOS 6) | none\n"
        "# slider = \"neon\"          # neon | classic\n"
        "# gems = \"gems\"            # gems | diamonds | dots   (what each typed character shows)\n"
        "# emblem = \"lock\"          # lock | key (holographic bone key) | none\n"
        "\n"
        "[clock]\n"
        "# style = \"neon\"           # neon | classic | glitch (opt-in: live seconds that glitch on every tick)\n"
        "# format = \"auto\"          # auto | 24h | 12h\n"
        "# seconds = false\n"
        "# position = \"top\"         # top | center\n"
        "# date = true\n"
        "\n"
        "[text]                    # the words. One line each; {tries} = \"2 tries\", {n} = 2, {time} = 0:30\n"
        "# slide = \"slide to unlock\" # anything, or a preset: \"third-eye\" (third eye to unlock), \"warrant\" (get a warrant)\n"
        "# slide_effect = \"none\"  # none | zalgo (glitches on purpose)\n"
        "# copy = \"bro\"             # bro (the house voice) | plain (neutral words); fills every line below you don't set\n"
        "# prompt = \"let yourself in\"                  # in the password field\n"
        "# subtext = \"enter your password  \u00b7  esc to go back\"  # under it\n"
        "# checking = \"one sec\u2026\"                     # while the password is checked\n"
        "# empty = \"password first, then enter\"        # Enter with nothing typed\n"
        "# wrong = \"not quite. try again.\"\n"
        "# tries = \"not quite. {tries} left before a timeout.\"\n"
        "# cooldown = \"too many tries. take a breather. {time}\"   # locked out for a while (faillock)\n"
        "# caps = \"caps lock is on. no cap.\"\n"
        "# success = \"welcome home, bro\"              # as the desktop comes back (\"\" = nothing)\n"
        "\n"
        "[fonts]                   # any installed family; Bouncer ships Chakra Petch, Orbitron, Michroma, Share Tech Mono\n"
        "# pair = \"chakra-petch\"    # chakra-petch | orbitron | michroma | share-tech-mono (sets clock + ui)\n"
        "# clock = \"Chakra Petch\"\n"
        "# ui = \"Inter\"\n"
        "# label_case = \"upper\"     # upper (spaced caps, like the date) | as-written\n"
        "\n"
        "[widgets]\n"
        "# media = \"center\"         # center | bottom | off   (now playing)\n"
        "# artwork = true           # show album artwork in the media card\n"
        "# media_controls = true    # play/pause/skip work while locked\n"
        "# fetch_art = true\n"
        "# battery = \"top-right\"    # top-right | top-left | off\n"
        "# notifications = \"top\"    # top | top-left | off   (a count, never the contents)\n"
        "# notify_glint = \"off\"     # off | glint | urgent   (a light beside the count as one arrives; urgent adds a\n"
        "#                          #  red facet for critical ones until you unlock; never the contents)\n"
        "\n"
        "[background]\n"
        "# scene = \"auto\"           # auto | wallpaper | motif | an image path | a scene: monolith, plasma, rainglass, ...\n"
        "# image = \"~/Pictures/lock.png\"\n"
        "# blur = 1.0               # 0 (sharp) .. 3\n"
        "# dim = 0.88               # 0 (black) .. 1\n"
        "# quality = \"auto\"         # auto (from the rig) | low | medium | high | static (one frame)\n"
        "# prism_shape = \"crystal\" # crystal | d20 | d6 | d8 | an absolute OBJ path\n"
        "# nightmarket_walk = false # a slow camera dolly down the alley\n"
        "# nightmarket_props = false # procedural crates, lanterns and bollards\n"
        "# fps = 30\n"
        "# ambient = \"auto\"         # the other monitors: auto | mirror | static | off | a scene (shadows, bokeh, lavalamp, ...)\n"
        "\n"
        "# [outputs.DP-1]          # per monitor\n"
        "# background = \"rainglass\"\n"
        "# ambient = \"bokeh\"\n"
        "\n"
        "[crt]\n"
        "# level = \"medium\"         # off | subtle | medium | full\n"
        "# kicks = true             # a brief aberration kick on key presses, a glitch on a wrong password\n"
        "# aberration = 0.62        # each 0..1, overrides the level\n"
        "# scanlines = 0.46\n"
        "# mask = 0.20\n"
        "# curvature = 0.0\n"
        "# vignette = 0.45\n"
        "# flicker = 0.15\n"
        "# humbar = 0.0\n"
        "# bloom = 0.46\n"
        "\n"
        "[colors]                  # override the deck's palette for the lock screen only\n"
        "# accent = \"#38d9de\"\n"
        "# rainbow = [\"#ff4545\", \"#ffdf44\", \"#45da72\", \"#5185ff\", \"#b669ff\"]\n"
        "\n"
        "[monitors]\n"
        "# others = \"clock\"         # clock | full | blank   (what the other monitors show on top)\n"
        "# main = \"\"                # the monitor that gets the full lock screen (default: the focused one)\n"
        "\n"
        "[behavior]\n"
        "# shimmer_seconds = 20     # how long the idle animation runs after the last input\n"
        "# password_seconds = 30\n";
}

// PAM service: the configured one if its file exists (/etc/pam.d or /usr/lib/pam.d), else "login".
// A missing service file would make PAM fall back to /etc/pam.d/other = deny everything = locked out,
// so we never hand PAM a name without a file behind it.
const char *pam_service_resolve(const char *wanted, char *buf, size_t n) {
    const char *cands[2] = {wanted, "login"};
    for (int i = 0; i < 2; i++) {
        const char *s = cands[i];
        if (!s || !s[0] || strchr(s, '/') || s[0] == '.') continue;
        char p[PATH_MAX];
        snprintf(p, sizeof p, "/etc/pam.d/%s", s);
        if (file_exists(p)) {
            snprintf(buf, n, "%s", s);
            return buf;
        }
        snprintf(p, sizeof p, "/usr/lib/pam.d/%s", s);
        if (file_exists(p)) {
            snprintf(buf, n, "%s", s);
            return buf;
        }
    }
    return NULL;
}

void crt_overscan(const struct config *c, int pw, int ph, int *mx, int *my) {
    *mx = *my = 0;
    float curv = c->crt != CRT_OFF ? c->crt_fx[CRT_CURVATURE] : 0.f;
    if (curv <= 0.f || pw < 1 || ph < 1) return;
    double k = curv * 0.10, asp = (double)pw / ph, rc = 0.25 * asp * asp + 0.25;
    double f = (1.0 + k * rc) / (1.0 + k * 0.45);   // FS_POST: how far past the edge the corner reads
    double pad = 18.0 + 0.008 * pw;                   // the aberration budget at its largest (kick + jolt), any scale
    *mx = (int)ceil((f - 1.0) * pw * 0.5 + 0.0115 * pw + pad);   // + the wrong-password slice jolt
    *my = (int)ceil((f - 1.0) * ph * 0.5 + pad);
}
