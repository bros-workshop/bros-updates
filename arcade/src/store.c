// BrOS Arcade: deck palette, Send level, settings, high scores. SPDX-License-Identifier: MIT
#include "store.h"
#include "cart_keys.h"
#include <fcntl.h>
#include <sys/file.h>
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
    const char *o = getenv("ARCADE_CONFIG"), *dir = getenv("HYPRBRO_CONFIG");
    if (o && *o) snprintf(p, sizeof p, "%s", o);
    else if (dir && *dir)
        snprintf(p, sizeof p, "%s/arcade.conf", dir);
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
// Keep discoveries separate from settings and the existing score file.
static void fusion_path(char *path,size_t size) {
    const char *dir=getenv("ARCADE_STATE");
    if(dir && *dir) snprintf(path,size,"%s/survivors.fusions",dir);
    else xdg(path,size,"XDG_STATE_HOME",".local/state","hyprbro/arcade/survivors.fusions");
}
int store_fusions(void) {
    char path[1024];
    fusion_path(path,sizeof path);
    FILE *f=fopen(path,"r");
    if(!f) return 0;
    unsigned bits;
    if(fscanf(f,"%x",&bits)!=1) bits=0;
    fclose(f);
    return bits&((1u<<SV_FUSIONS)-1);
}
void store_discover(int bits) {
    if(g_readonly) return;
    char path[1024],tmp[1100];
    fusion_path(path,sizeof path);
    mkdirs(path);
    snprintf(tmp,sizeof tmp,"%s.tmpXXXXXX",path);
    int fd=mkstemp(tmp);
    if(fd<0) return;
    int written=dprintf(fd,"%x\n",(unsigned)(bits|store_fusions()));
    if(close(fd) || written<=0 || rename(tmp,path)) unlink(tmp);
}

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

enum {
    OPT_COLORS, OPT_CRT, OPT_SURVIVORS, OPT_CART_SOUND, OPT_CART_VOLUME, OPT_SOUND, OPT_VOLUME,
    OPT_MUSIC, OPT_NUMBERS, OPT_SHAKE, OPT_FULLSCREEN, OPT_GRIND, OPT_COUNT
};

static void current_values(const Settings *s, int *out) {
    const int values[] = {
        s->follow_deck, s->crt, s->survivors_sound, s->cartridges_sound, s->cartridges_volume,
        s->sound, s->volume, s->music, s->numbers, s->shake, s->fullscreen, s->grind_mode
    };
    _Static_assert(sizeof values == sizeof s->saved_values && sizeof values / sizeof values[0] == OPT_COUNT,
                   "saved settings size");
    memcpy(out, values, sizeof values);
}

static void remember_settings(Settings *s) {
    current_values(s, s->saved_values);
    memcpy(s->saved_keys, s->keys, sizeof s->keys);
}

void settings_default(Settings *s) {
    memset(s, 0, sizeof *s);
    s->follow_deck = true;
    s->crt = CRT_SUBTLE;
    s->sound = false;
    s->survivors_sound = true;
    // A legacy save emitted "sound = off" even on unrelated changes.
    s->cartridges_sound = true;
    s->cartridges_volume = 3;
    s->volume = s->music = 2;
    s->numbers = true;
    s->shake = true;
    s->fullscreen = false;
    s->grind_mode = 0;
    int def[ACT_COUNT][KEYS_PER_ACT] = {
        {SDLK_UP, SDLK_W}, {SDLK_DOWN, SDLK_S}, {SDLK_LEFT, SDLK_A}, {SDLK_RIGHT, SDLK_D},
        {SDLK_SPACE, SDLK_RETURN}, {SDLK_ESCAPE, SDLK_BACKSPACE}, {SDLK_P, 0},
    };
    memcpy(s->keys, def, sizeof def);
    remember_settings(s);
}

static bool read_settings(FILE *f, Settings *s) {
    char *line = NULL;
    size_t capacity = 0;
    while (getline(&line, &capacity, f) >= 0) {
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
        else if (!strcmp(k, "survivors.sound")) s->survivors_sound = strcmp(v, "off") != 0;
        else if (!strcmp(k, "cartridges.sound")) s->cartridges_sound = !strcmp(v, "on");
        else if (!strcmp(k, "cartridges.volume") && v[0] >= '0' && v[0] <= '5' && !v[1])
            s->cartridges_volume = v[0] - '0';
        else if (!strcmp(k, "volume")) { int x = atoi(v); if (x >= 0 && x <= 5) s->volume = x; }
        else if (!strcmp(k, "music")) { int x = atoi(v); if (x >= 0 && x <= 5) s->music = x; }
        else if (!strcmp(k, "numbers")) s->numbers = strcmp(v, "off") != 0;
        else if (!strcmp(k, "shake")) s->shake = strcmp(v, "off") != 0;
        else if (!strcmp(k, "fullscreen")) s->fullscreen = !strcmp(v, "on");
        else if (!strcmp(k, "grind.mode")) s->grind_mode = !strcmp(v, "infinite");
        else if (!strncmp(k, "key.cart.", 9) || !strncmp(k, "key.pad.", 8)) cart_parse(s, k, v);
        else if (!strncmp(k, "key.", 4)) {
            for (int a = 0; a < ACT_COUNT; a++)
                if (!strcmp(k + 4, ACT_NAMES[a])) {
                    char *comma = strchr(v, ',');
                    if (comma) *comma = 0;
                    SDL_Keycode k1 = SDL_GetKeyFromName(v), k2 = comma ? SDL_GetKeyFromName(comma + 1) : 0;
                    if (k1 || (!*v && (k2 || !comma))) {
                        s->keys[a][0] = (int)k1;
                        s->keys[a][1] = (int)k2;
                    }
                }
        }
    }
    bool ok = !ferror(f) && feof(f);
    free(line);
    remember_settings(s);
    return ok;
}

void settings_load(Settings *s) {
    settings_default(s);
    FILE *f = fopen(store_config_path(), "r");
    if (!f) return;
    if (!read_settings(f, s)) settings_default(s);
    fclose(f);
}

typedef struct { char name[32], value[160]; bool remove; } Edit;
typedef struct { Edit lines[OPT_COUNT + ACT_COUNT]; int n; } Edits;
_Static_assert(OPT_COUNT + ACT_COUNT >= CART_COUNT, "a reset edits every cartridge row");

static void option_edits(const Settings *s, bool audio_only, Edits *edits) {
    static const char *const names[] = {
        "colors", "crt", "survivors.sound", "cartridges.sound", "cartridges.volume",
        "sound", "volume", "music", "numbers", "shake", "fullscreen", "grind.mode"
    };
    static const char *const crt[] = {"off", "subtle", "medium", "full"};
    _Static_assert(sizeof names / sizeof names[0] == OPT_COUNT, "setting names");
    int values[OPT_COUNT];
    current_values(s, values);
    for (int i = 0; i < OPT_COUNT; ++i) {
        if (audio_only && i != OPT_CART_SOUND && i != OPT_CART_VOLUME) continue;
        if (values[i] == s->saved_values[i]) continue;
        Edit *e = &edits->lines[edits->n++];
        snprintf(e->name, sizeof e->name, "%s", names[i]);
        const char *text;
        switch (i) {
        case OPT_COLORS: text = values[i] ? "deck" : "classic"; break;
        case OPT_CRT: text = crt[values[i] & 3]; break;
        case OPT_CART_VOLUME: case OPT_VOLUME: case OPT_MUSIC:
            snprintf(e->value, sizeof e->value, "%d", values[i]);
            continue;
        case OPT_GRIND: text = values[i] ? "infinite" : "walls"; break;
        default: text = values[i] ? "on" : "off";
        }
        snprintf(e->value, sizeof e->value, "%s", text);
    }
    if (audio_only) return;
    for (int a = 0; a < ACT_COUNT; ++a) {
        if (!memcmp(s->saved_keys[a], s->keys[a], sizeof s->keys[a])) continue;
        Edit *e = &edits->lines[edits->n++];
        snprintf(e->name, sizeof e->name, "key.%s", ACT_NAMES[a]);
        if (s->keys[a][0]) snprintf(e->value, sizeof e->value, "%s", SDL_GetKeyName((SDL_Keycode)s->keys[a][0]));
        size_t n = strlen(e->value);
        if (s->keys[a][1]) snprintf(e->value + n, sizeof e->value - n, ",%s", SDL_GetKeyName((SDL_Keycode)s->keys[a][1]));
    }
}

static bool replaced(const Edits *edits, const char *line) {
    const char *start = line + strspn(line, " \t");
    const char *end = strchr(start, '=');
    if (!end) return false;
    while (end > start && (end[-1] == ' ' || end[-1] == '\t')) --end;
    for (int i = 0; i < edits->n; ++i) {
        const char *name = edits->lines[i].name;
        if ((size_t)(end - start) == strlen(name) && !strncmp(start, name, end - start)) return true;
    }
    return false;
}

static bool write_edits(FILE *old, FILE *out, const Edits *edits) {
    bool newline = true;
    if (old) {
        if (fseek(old, 0, SEEK_SET)) return false;
        char *line = NULL;
        size_t capacity = 0;
        ssize_t len;
        while ((len = getline(&line, &capacity, old)) >= 0) {
            if (replaced(edits, line)) continue;
            if (fwrite(line, 1, (size_t)len, out) != (size_t)len) { free(line); return false; }
            newline = line[len - 1] == '\n';
        }
        free(line);
        if (ferror(old) || !feof(old)) return false;
    }
    if (!newline && fputc('\n', out) == EOF) return false;
    for (int i = 0; i < edits->n; ++i) {
        const Edit *e = &edits->lines[i];
        if (*e->name && !e->remove && fprintf(out, "%s = %s\n", e->name, e->value) < 0) return false;
    }
    return fflush(out) == 0 && fsync(fileno(out)) == 0;
}

static bool commit_edits(int dir, const char *name, FILE *source, const Edits *edits, Settings *result) {
    char tmp[64];
    int fd = -1;
    for (int i = 0; i < 32; ++i) {
        snprintf(tmp, sizeof tmp, ".arcade-%ld-%d.tmp", (long)getpid(), i);
        fd = openat(dir, tmp, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        if (fd >= 0) break;
        if (errno != EEXIST) return false;
    }
    if (fd < 0) return false;
    FILE *out = fdopen(fd, "w+");
    bool ok = out && write_edits(source, out, edits) && fseek(out, 0, SEEK_SET) == 0;
    if (ok) { settings_default(result); ok = read_settings(out, result); }
    if (out) { if (fclose(out)) ok = false; }
    else close(fd);
    if (!ok || renameat(dir, tmp, dir, name)) {
        int error = errno;
        unlinkat(dir, tmp, 0);
        errno = error;
        return false;
    }
    return fsync(dir) == 0;
}

enum UpdateKind { OPTIONS, CART_AUDIO, BIND, SWAP, RESET };

static void binding_edit(Edits *edits, const Settings *s, bool pad, int action) {
    Edit *e = &edits->lines[edits->n++];
    const int *keys = s->cart[pad].code[action];
    snprintf(e->name, sizeof e->name, "%s", cart_field(pad, action));
    snprintf(e->value, sizeof e->value, "%d,%d", keys[0], keys[1]);
}

static bool update_locked(int dir, const char *name, Settings *s, enum UpdateKind kind,
                          bool pad, int action, int slot, int code) {
    Settings fresh;
    settings_default(&fresh);
    FILE *old = NULL;
    int fd = openat(dir, name, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    if (fd >= 0) {
        struct stat st;
        if (fstat(fd, &st) || !S_ISREG(st.st_mode) || !(old = fdopen(fd, "r"))) {
            close(fd);
            return false;
        }
        if (!read_settings(old, &fresh)) { fclose(old); return false; }
    } else if (errno != ENOENT) return false;

    Edits edits = {0};
    bool ok = true;
    if (kind == RESET) {
        for (int a = 0; a < CART_COUNT; ++a) {
            snprintf(edits.lines[edits.n++].name, sizeof edits.lines[0].name, "%s", cart_field(pad, a));
            edits.lines[edits.n - 1].remove = true;
        }
    } else if (kind == BIND) {
        ok = cart_assign(&fresh, pad, action, slot, code);
        if (ok && (fresh.cart[pad].custom & (1u << action))) binding_edit(&edits, &fresh, pad, action);
    } else if (kind == SWAP) {
        int other = cart_exchange(&fresh, s, pad, action, slot, code);
        ok = other >= 0;
        if (ok) {
            binding_edit(&edits, &fresh, pad, action);
            if (action != other) binding_edit(&edits, &fresh, pad, other);
        }
    } else option_edits(s, kind == CART_AUDIO, &edits);
    if (ok && edits.n) ok = commit_edits(dir, name, old, &edits, &fresh);
    int error = errno;
    if (old) fclose(old);
    if (ok) *s = fresh;
    else errno = error;
    return ok;
}

// bro-arcade locks the directory, because replacing the file changes its inode.
// Read the winning version under that same lock, edit narrowly, then sync both
// the new file and the directory entry before reporting success.
static bool update_settings(Settings *s, enum UpdateKind kind, bool pad, int action, int slot, int code) {
    if (g_readonly) {
        if (kind == BIND) return cart_assign(s, pad, action, slot, code);
        if (kind == SWAP) return cart_exchange(s, s, pad, action, slot, code) >= 0;
        if (kind == RESET) s->cart[pad] = (CartBindings){0};
        return true;
    }
    const char *path = store_config_path();
    if (strlen(path) >= 1023) { errno = ENAMETOOLONG; return false; }
    char parent[1024];
    strcpy(parent, path);
    char *slash = strrchr(parent, '/');
    const char *name = slash ? slash + 1 : path;
    if (!*name) { errno = EINVAL; return false; }
    if (slash) *slash = 0;
    mkdirs(path);
    int dir = open(slash ? (*parent ? parent : "/") : ".", O_RDONLY | O_CLOEXEC | O_DIRECTORY);
    if (dir < 0) return false;
    int locked;
    do locked = flock(dir, LOCK_EX); while (locked && errno == EINTR);
    bool ok = !locked && update_locked(dir, name, s, kind, pad, action, slot, code);
    int error = errno;
    close(dir);
    errno = error;
    return ok;
}

bool settings_save(Settings *s) { return update_settings(s, OPTIONS, false, 0, 0, 0); }
bool settings_save_audio(Settings *s) { return update_settings(s, CART_AUDIO, false, 0, 0, 0); }

bool cart_bind(Settings *s, bool pad, int action, int slot, int code) {
    return update_settings(s, BIND, pad, action, slot, code);
}

bool cart_swap(Settings *s, bool pad, int action, int slot, int code) {
    if (!s) { errno = EINVAL; return false; }
    return update_settings(s, SWAP, pad, action, slot, code);
}

bool cart_reset(Settings *s, bool pad) {
    return update_settings(s, RESET, pad, 0, 0, 0);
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
typedef struct { const char *key, *style; } Outfit;
#include "outfits.inc"

static const char *field(json_object *o, const char *key) {
    json_object *v;
    return json_object_object_get_ex(o, key, &v) && json_object_is_type(v, json_type_string)
        ? json_object_get_string(v) : "";
}

static const char *lookup(const Outfit *table, const char *key) {
    for (; table->key; table++) if (!strcmp(key, table->key)) return table->style;
    return NULL;
}

// Same precedence as bruddy/src/actor.py outfit(), even with Arcade colors set to classic.
SvHead survivors_head(void) {
    char path[1024];
    deck_path(path, sizeof path);
    json_object *deck = json_object_from_file(path);
    const char *style = lookup(decks, field(deck, "name"));
    if (!style) style = lookup(by_motif, field(deck, "motif"));
    json_object_put(deck);
    static const char *const styles[SV_HEADS] = {
        "glass_ring", "fx_fire", "fx_fog", "fx_code", "adhd_sun", "cat_headset", "mullet", "zalgo_prism"
    };
    // The Plasma, Sakura and silk heads keep their Decks' Survivors worlds until Survivors draws them. Moonshine's takes the ring.
    if (style && !strcmp(style, "fx_plasma")) return SV_RING;
    if (style && !strcmp(style, "fx_sakura")) return SV_CATS;
    if (style && !strcmp(style, "fx_silk")) return SV_FOG;
    if (style) for (int i = 0; i < SV_HEADS; i++) if (!strcmp(style, styles[i])) return i;
    return SV_RING;
}

static int motion_file(const char *path, const char *less) {
    json_object *o = json_object_from_file(path);
    const char *v = field(o, "motion");
    int result = !strcmp(v, less) ? 1 : !strcmp(v, "full") ? 0 : -1;
    json_object_put(o);
    return result;
}

struct PetStyle { const char *name; int material; };
#include "styles.inc"

static void pet_path(char *path, size_t n) {
    const char *config = getenv("HYPRBRO_CONFIG");
    if (config && *config) snprintf(path, n, "%s/bruddy.json", config);
    else xdg(path, n, "XDG_CONFIG_HOME", ".config", "hyprbro/bruddy.json");
}

int survivors_material(void) {
    char path[1024];
    pet_path(path, sizeof path);
    json_object *settings = json_object_from_file(path);
    const char *key = field(settings, "head");
    const struct PetStyle *table = pet_styles;
    if (!strcmp(key, "match")) {
        json_object_put(settings);
        deck_path(path, sizeof path);
        settings = json_object_from_file(path);
        key = field(settings, "name");
        table = deck_styles;
    }
    while (table->name && strcmp(table->name, key)) table++;
    json_object_put(settings);
    return table->name ? table->material : HOUSE_FIRE;
}

bool survivors_reduced(void) {
    char path[1024];
    pet_path(path, sizeof path);
    if (motion_file(path, "reduced") == 1) return true;
    // LongBoard optin.less_motion() order.
    const char *motion = getenv("HYPRBRO_MOTION"), *state = getenv("HYPRBRO_STATE");
    if (motion && (!strcmp(motion, "less") || !strcmp(motion, "full"))) return !strcmp(motion, "less");
    const char *files[] = {"preferences.json", "state.json"};
    for (int i = 0; i < 2; i++) {
        char base[1024];
        if (state && *state) snprintf(base, sizeof base, "%s", state);
        else xdg(base, sizeof base, "XDG_STATE_HOME", ".local/state", "hyprbro");
        char pref[1100];
        snprintf(pref, sizeof pref, "%s/welcome/%s", base, files[i]);
        int result = motion_file(pref, "less");
        if (result >= 0) return result;
    }
    return motion_file("/var/lib/bros-install/welcome-preferences.json", "less") == 1;
}
