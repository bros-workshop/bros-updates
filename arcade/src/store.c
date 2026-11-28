// BrOS Arcade: deck palette, Send level, settings, high scores. SPDX-License-Identifier: MIT
#include "store.h"
#include <SDL3/SDL_keyboard.h>
#include <json-c/json.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <sys/stat.h>
#include <pwd.h>

static bool g_readonly;
void store_set_readonly(bool ro) { g_readonly = ro; }

static const char *home(void) {
    const char *h = getenv("HOME");
    if (h && *h) return h;
    struct passwd *pw = getpwuid(getuid());
    return pw ? pw->pw_dir : "/tmp";
}
static void xdg(char *out, size_t n, const char *var, const char *fallback, const char *rest) {
    const char *v = getenv(var);
    if (v && v[0] == '/') snprintf(out, n, "%s/%s", v, rest);
    else snprintf(out, n, "%s/%s/%s", home(), fallback, rest);
}
static void mkdirs(const char *path) {   // mkdir -p of the parent directory of path
    char tmp[1024];
    snprintf(tmp, sizeof tmp, "%s", path);
    char *slash = strrchr(tmp, '/');
    if (!slash) return;
    *slash = 0;
    for (char *p = tmp + 1; *p; p++)
        if (*p == '/') {
            *p = 0;
            mkdir(tmp, 0755);
            *p = '/';
        }
    mkdir(tmp, 0755);
}

const char *store_config_path(void) {
    static char p[1024];
    const char *o = getenv("ARCADE_CONFIG");
    if (o && *o) snprintf(p, sizeof p, "%s", o);
    else xdg(p, sizeof p, "XDG_CONFIG_HOME", ".config", "hyprbro/arcade.conf");
    return p;
}
const char *store_scores_path(void) {
    static char p[1024];
    const char *o = getenv("ARCADE_STATE");
    if (o && *o) snprintf(p, sizeof p, "%s/scores.tsv", o);
    else xdg(p, sizeof p, "XDG_STATE_HOME", ".local/state", "hyprbro/arcade/scores.tsv");
    return p;
}

// ------------------------------------------------------------------------------------------- palette
static bool parse_hex(const char *s, Col *c) {
    if (!s || s[0] != '#') return false;
    size_t n = strlen(s);
    if (n != 7 && n != 9) return false;
    for (size_t i = 1; i < n; i++)
        if (!strchr("0123456789abcdefABCDEF", s[i])) return false;
    unsigned v = (unsigned)strtoul(s + 1, NULL, 16);
    if (n == 9) v >>= 8;
    *c = col_hex(v);
    return true;
}

static void default_palette(Palette *p) {
    static const uint32_t rb[] = {0xff4545, 0xff922b, 0xffdf44, 0x45da72, 0x38d9de, 0x5185ff, 0xb669ff};
    memset(p, 0, sizeof *p);
    p->n = 7;
    for (int i = 0; i < 7; i++) p->rainbow[i] = col_hex(rb[i]);
    p->accent = col_hex(0x38d9de);
    p->accent2 = col_hex(0xb669ff);
    p->bg = col_hex(0x0b0d12);
    p->surface = col_hex(0x161a22);
    p->fg = col_hex(0xe8ecf4);
    p->muted = col_hex(0x8b93a7);
    p->good = col_hex(0x45da72);
    p->warn = col_hex(0xffdf44);
    p->bad = col_hex(0xff4545);
    snprintf(p->deck_title, sizeof p->deck_title, "BrOS classic");
}

static void deck_path(char *out, size_t n) {
    const char *d = getenv("HYPRBRO_DECK");
    if (d && *d) { snprintf(out, n, "%s", d); return; }
    const char *st = getenv("HYPRBRO_STATE");
    if (st && *st) { snprintf(out, n, "%s/deck.json", st); return; }
    xdg(out, n, "XDG_STATE_HOME", ".local/state", "hyprbro/deck.json");
}

void deck_palette(Palette *p, bool follow_deck) {
    default_palette(p);
    if (!follow_deck) return;
    char path[1024];
    deck_path(path, sizeof path);
    json_object *root = json_object_from_file(path);
    if (!root) return;
    json_object *pal, *v;
    if (json_object_object_get_ex(root, "title", &v) && json_object_is_type(v, json_type_string))
        snprintf(p->deck_title, sizeof p->deck_title, "%s", json_object_get_string(v));
    if (json_object_object_get_ex(root, "palette", &pal) && json_object_is_type(pal, json_type_object)) {
        if (json_object_object_get_ex(pal, "rainbow", &v) && json_object_is_type(v, json_type_array)) {
            int n = (int)json_object_array_length(v), k = 0;
            Col tmp[PAL_MAX];
            for (int i = 0; i < n && k < PAL_MAX; i++)
                if (parse_hex(json_object_get_string(json_object_array_get_idx(v, i)), &tmp[k])) k++;
            if (k > 0) {
                p->n = k;
                memcpy(p->rainbow, tmp, sizeof(Col) * k);
            }
        }
        struct { const char *k; Col *c; } keys[] = {
            {"accent", &p->accent}, {"accent2", &p->accent2}, {"bg", &p->bg}, {"surface", &p->surface},
            {"fg", &p->fg}, {"muted", &p->muted}, {"good", &p->good}, {"warn", &p->warn}, {"bad", &p->bad},
        };
        for (size_t i = 0; i < sizeof keys / sizeof keys[0]; i++)
            if (json_object_object_get_ex(pal, keys[i].k, &v)) parse_hex(json_object_get_string(v), keys[i].c);
    }
    json_object_put(root);
}

int send_level(void) {
    const char *lv = NULL;
    char path[1024];
    const char *st = getenv("HYPRBRO_STATE");
    if (st && *st) snprintf(path, sizeof path, "%s/send.json", st);
    else xdg(path, sizeof path, "XDG_STATE_HOME", ".local/state", "hyprbro/send.json");
    json_object *root = json_object_from_file(path), *c, *v;
    char buf[32] = "";
    if (root) {
        if (json_object_object_get_ex(root, "components", &c) && json_object_object_get_ex(c, "arcade", &v))
            snprintf(buf, sizeof buf, "%s", json_object_get_string(v));
        else if (json_object_object_get_ex(root, "level", &v))
            snprintf(buf, sizeof buf, "%s", json_object_get_string(v));
        json_object_put(root);
        lv = buf;
    }
    if ((!lv || !*lv) && getenv("HYPRBRO_SEND")) lv = getenv("HYPRBRO_SEND");
    const char *force = getenv("ARCADE_SEND");
    if (force && *force) lv = force;
    if (lv && !strcmp(lv, "chill")) return LEVEL_CHILL;
    if (lv && !strcmp(lv, "locked-in")) return LEVEL_LOCKED;
    return LEVEL_FULL;
}

// ------------------------------------------------------------------------------------------- settings
static const char *ACT_NAMES[ACT_COUNT] = {"up", "down", "left", "right", "a", "b", "pause"};

void settings_default(Settings *s) {
    memset(s, 0, sizeof *s);
    s->follow_deck = true;
    s->crt = CRT_SUBTLE;
    s->sound = false;
    s->volume = 2;
    s->shake = true;
    s->fullscreen = false;
    s->grind_mode = 0;
    int def[ACT_COUNT][KEYS_PER_ACT] = {
        {SDLK_UP, SDLK_W}, {SDLK_DOWN, SDLK_S}, {SDLK_LEFT, SDLK_A}, {SDLK_RIGHT, SDLK_D},
        {SDLK_SPACE, SDLK_RETURN}, {SDLK_ESCAPE, SDLK_BACKSPACE}, {SDLK_P, 0},
    };
    memcpy(s->keys, def, sizeof def);
}

void settings_load(Settings *s) {
    settings_default(s);
    FILE *f = fopen(store_config_path(), "r");
    if (!f) return;
    char line[256];
    while (fgets(line, sizeof line, f)) {
        char *h = strchr(line, '#');
        if (h) *h = 0;
        char *eq = strchr(line, '=');
        if (!eq) continue;
        *eq = 0;
        char *k = line, *v = eq + 1;
        while (*k == ' ' || *k == '\t') k++;
        char *e = k + strlen(k);
        while (e > k && (e[-1] == ' ' || e[-1] == '\t')) *--e = 0;
        while (*v == ' ' || *v == '\t') v++;
        e = v + strlen(v);
        while (e > v && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\n' || e[-1] == '\r')) *--e = 0;
        if (!strcmp(k, "colors")) s->follow_deck = strcmp(v, "classic") != 0;
        else if (!strcmp(k, "crt")) {
            if (!strcmp(v, "off")) s->crt = CRT_OFF;
            else if (!strcmp(v, "subtle")) s->crt = CRT_SUBTLE;
            else if (!strcmp(v, "medium")) s->crt = CRT_MEDIUM;
            else if (!strcmp(v, "full")) s->crt = CRT_FULL;
        } else if (!strcmp(k, "sound")) s->sound = !strcmp(v, "on");
        else if (!strcmp(k, "volume")) { int x = atoi(v); if (x >= 1 && x <= 5) s->volume = x; }
        else if (!strcmp(k, "shake")) s->shake = strcmp(v, "off") != 0;
        else if (!strcmp(k, "fullscreen")) s->fullscreen = !strcmp(v, "on");
        else if (!strcmp(k, "grind.mode")) s->grind_mode = !strcmp(v, "infinite");
        else if (!strncmp(k, "key.", 4)) {
            for (int a = 0; a < ACT_COUNT; a++)
                if (!strcmp(k + 4, ACT_NAMES[a])) {
                    char *comma = strchr(v, ',');
                    if (comma) *comma = 0;
                    SDL_Keycode k1 = SDL_GetKeyFromName(v), k2 = comma ? SDL_GetKeyFromName(comma + 1) : 0;
                    if (k1) { s->keys[a][0] = (int)k1; s->keys[a][1] = (int)k2; }
                }
        }
    }
    fclose(f);
}

bool settings_save(const Settings *s) {
    if (g_readonly) return true;
    const char *path = store_config_path();
    mkdirs(path);
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp%d", path, (int)getpid());
    FILE *f = fopen(tmp, "w");
    if (!f) return false;
    static const char *crt[] = {"off", "subtle", "medium", "full"};
    fprintf(f, "# BrOS Arcade settings (written by the arcade; edit freely while it is closed)\n");
    fprintf(f, "colors = %s\n", s->follow_deck ? "deck" : "classic");
    fprintf(f, "crt = %s\n", crt[s->crt & 3]);
    fprintf(f, "sound = %s\n", s->sound ? "on" : "off");
    fprintf(f, "volume = %d\n", s->volume);
    fprintf(f, "shake = %s\n", s->shake ? "on" : "off");
    fprintf(f, "fullscreen = %s\n", s->fullscreen ? "on" : "off");
    fprintf(f, "grind.mode = %s\n", s->grind_mode ? "infinite" : "walls");
    for (int a = 0; a < ACT_COUNT; a++) {
        char k1[64], k2[64] = "";
        snprintf(k1, sizeof k1, "%s", s->keys[a][0] ? SDL_GetKeyName((SDL_Keycode)s->keys[a][0]) : "");
        if (s->keys[a][1]) snprintf(k2, sizeof k2, ",%s", SDL_GetKeyName((SDL_Keycode)s->keys[a][1]));
        fprintf(f, "key.%s = %s%s\n", ACT_NAMES[a], k1, k2);
    }
    bool ok = fclose(f) == 0;
    if (ok) ok = rename(tmp, path) == 0;
    else unlink(tmp);
    return ok;
}

// ------------------------------------------------------------------------------------------- scores
typedef struct { char game[24]; int mode; ScoreRow r; } Line;

static int read_all(Line **out) {
    FILE *f = fopen(store_scores_path(), "r");
    *out = NULL;
    if (!f) return 0;
    int n = 0, cap = 0;
    char line[256];
    while (fgets(line, sizeof line, f)) {
        Line L = {0};
        char who[64] = "";
        if (sscanf(line, "%23[^\t]\t%d\t%d\t%d\t%ld\t%63[^\t\n]", L.game, &L.mode, &L.r.score, &L.r.level, &L.r.when, who) < 5) continue;
        snprintf(L.r.who, sizeof L.r.who, "%s", who);
        if (n == cap) {
            cap = cap ? cap * 2 : 64;
            *out = realloc(*out, cap * sizeof(Line));
        }
        (*out)[n++] = L;
    }
    fclose(f);
    return n;
}

void scores_load(const char *game, int mode, ScoreTable *t) {
    memset(t, 0, sizeof *t);
    Line *all;
    int n = read_all(&all);
    for (int i = 0; i < n; i++) {
        if (strcmp(all[i].game, game) || all[i].mode != mode) continue;
        ScoreRow r = all[i].r;
        int pos = t->n;
        while (pos > 0 && t->rows[pos - 1].score < r.score) pos--;
        if (pos >= SCORES_MAX) continue;
        int last = t->n < SCORES_MAX ? t->n : SCORES_MAX - 1;
        for (int k = last; k > pos; k--) t->rows[k] = t->rows[k - 1];
        t->rows[pos] = r;
        if (t->n < SCORES_MAX) t->n++;
    }
    free(all);
}

int scores_best(const char *game, int mode) {
    ScoreTable t;
    scores_load(game, mode, &t);
    return t.n ? t.rows[0].score : 0;
}

int scores_add(const char *game, int mode, int score, int level) {
    if (score <= 0) return -1;
    ScoreTable t;
    scores_load(game, mode, &t);
    int rank = 0;
    while (rank < t.n && t.rows[rank].score >= score) rank++;
    if (rank >= SCORES_MAX) return -1;
    if (g_readonly) return rank;
    const char *path = store_scores_path();
    mkdirs(path);
    // rewrite: keep the top SCORES_MAX of every (game, mode)
    Line *all;
    int n = read_all(&all);
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp%d", path, (int)getpid());
    FILE *f = fopen(tmp, "w");
    if (!f) { free(all); return -1; }
    const char *user = getenv("USER");
    if (!user || !*user) { struct passwd *pw = getpwuid(getuid()); user = pw ? pw->pw_name : "you"; }
    for (int i = 0; i < n; i++) {
        if (!strcmp(all[i].game, game) && all[i].mode == mode) continue;
        fprintf(f, "%s\t%d\t%d\t%d\t%ld\t%s\n", all[i].game, all[i].mode, all[i].r.score, all[i].r.level, all[i].r.when, all[i].r.who);
    }
    ScoreRow nr = {score, level, (long)time(NULL), ""};
    snprintf(nr.who, sizeof nr.who, "%s", user);
    int written = 0;
    for (int i = 0; i <= t.n && written < SCORES_MAX; i++) {
        const ScoreRow *r;
        if (i == rank) {
            r = &nr;
            fprintf(f, "%s\t%d\t%d\t%d\t%ld\t%s\n", game, mode, r->score, r->level, r->when, r->who);
            written++;
            if (written >= SCORES_MAX) break;
        }
        if (i < t.n) {
            r = &t.rows[i];
            fprintf(f, "%s\t%d\t%d\t%d\t%ld\t%s\n", game, mode, r->score, r->level, r->when, r->who);
            written++;
        }
    }
    free(all);
    if (fclose(f) != 0 || rename(tmp, path) != 0) { unlink(tmp); return -1; }
    return rank;
}
