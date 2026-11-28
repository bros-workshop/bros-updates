// BrOS Arcade: the shell (launcher, settings, scores, remap, pause, game over) + headless render mode.
// SPDX-License-Identifier: MIT
#include "game.h"
#include "store.h"
#include "sfx.h"
#include <SDL3/SDL.h>
#include <GLES3/gl3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
#include <ctype.h>
#include <dirent.h>
#include <strings.h>

#ifndef ARCADE_VERSION
#define ARCADE_VERSION "1.0"
#endif

Palette game_pal;
bool icon_render(Gfx *g, const char *which, int size, const char *out);

static const GameDef *GAMES[] = {
    &GAME_GRIND,
#ifndef ARCADE_NO_NIGHT
    &GAME_NIGHT,
#endif
#ifndef ARCADE_NO_SHATTER
    &GAME_SHATTER,
#endif
#ifndef ARCADE_NO_SKATE
    &GAME_SKATE,
#endif
};
#define NGAMES ((int)(sizeof GAMES / sizeof GAMES[0]))

enum { SCR_LAUNCH, SCR_PLAY, SCR_PAUSE, SCR_OVER, SCR_SETTINGS, SCR_KEYS, SCR_SCORES };

typedef struct {
    void *st;
    float since_over;
} Preview;

typedef struct {
    SDL_Window *win;
    SDL_GLContext gl;
    Gfx *g;
    Settings set;
    int level;              // LEVEL_*
    Palette pal;
    int scr, back_scr;      // back_scr: where settings return to
    double now, scr_t0, app_t0;
    double quit_t0;         // > 0: switching off
    double chan_t0;         // channel-change (CRT blink) start, < 0 none
    int chan_target;        // screen after the blink
    int sel;                // selected card
    float sel_anim;         // spring-followed selection position
    float sel_vel;
    int mode[8];            // chosen mode per game
    Preview pv[8];
    // play
    int cur;                // game index
    void *game;
    double acc;
    float shake, kick;
    int over_rank, over_best;
    bool over_saved;
    int menu_sel;
    // settings/keys/scores
    int keys_sel;
    bool keys_capture;
    int scores_game, scores_mode;
    // input
    int dirq[8], ndirq;
    int dirq2[8], ndirq2;   // player 2 (two-player games)
    SDL_Gamepad *pads[2];
    float padxy[2][2];
    int padlast[2];
    bool pressed[ACT_COUNT], held[ACT_COUNT];
    bool menu_up, menu_down, menu_left, menu_right, menu_ok, menu_back;
    float mouse_x, mouse_y;
    bool mouse_moved, click;
    bool focused, visible;
    bool running;
    bool reload;
    // headless
    bool headless;
    float density_override;

    bool bailed;            // `bro bail`: no bloom, no CRT, no shake (the game keeps going)
    bool greet;             // opened by "bro you got any games on your phone": wink back once
} App;

static volatile sig_atomic_t g_sigusr1;
static void on_usr1(int s) { (void)s; g_sigusr1 = 1; }

static float U(App *a) {
    return fminf(gfx_w(a->g) / 1600.0f, gfx_h(a->g) / 900.0f);
}

static void apply_palette(App *a) {
    deck_palette(&a->pal, a->set.follow_deck);
    game_pal = a->pal;
    gfx_set_palette(a->g, &a->pal);
}

static void reload_env(App *a) {
    if (!a->headless) {
        // settings may have changed under us (`bro arcade set …`); keep the window state we own
        bool fs = a->set.fullscreen;
        settings_load(&a->set);
        if (a->win && fs != a->set.fullscreen) SDL_SetWindowFullscreen(a->win, a->set.fullscreen);
        if (a->set.sound) sfx_open(a->set.volume);
        else sfx_close();
    }
    apply_palette(a);
    a->level = send_level();
    char p[1024];
    const char *st = getenv("HYPRBRO_STATE"), *xs = getenv("XDG_STATE_HOME"), *h = getenv("HOME");
    if (st && *st) snprintf(p, sizeof p, "%s/bailed", st);
    else if (xs && *xs) snprintf(p, sizeof p, "%s/hyprbro/bailed", xs);
    else snprintf(p, sizeof p, "%s/.local/state/hyprbro/bailed", h ? h : "");
    a->bailed = access(p, F_OK) == 0;
}

// ------------------------------------------------------------------------------------------- previews
static void preview_reset(App *a, int i) {
    if (a->pv[i].st) GAMES[i]->destroy(a->pv[i].st);
    a->pv[i].st = GAMES[i]->create((uint64_t)(1000 + i * 77 + (int)(a->now * 10)), a->mode[i]);
    a->pv[i].since_over = 0;
    // warm the demo up so the card shows a game in progress
    Events ev = {0};
    for (int k = 0; k < 120 * 16; k++) {
        Input in = {0};
        in.mouse_x = -1;
        GAMES[i]->autopilot(a->pv[i].st, &in);
        ev.n = 0;
        GAMES[i]->tick(a->pv[i].st, &in, &ev);
        if (GAMES[i]->over_now(a->pv[i].st)) break;
    }
}

static void previews_tick(App *a, int ticks) {
    for (int i = 0; i < NGAMES; i++) {
        if (!a->pv[i].st) preview_reset(a, i);
        for (int k = 0; k < ticks; k++) {
            Input in = {0};
            in.mouse_x = -1;
            GAMES[i]->autopilot(a->pv[i].st, &in);
            Events ev = {0};
            GAMES[i]->tick(a->pv[i].st, &in, &ev);
        }
        if (GAMES[i]->over_now(a->pv[i].st)) {
            a->pv[i].since_over += ticks / 120.0f;
            if (a->pv[i].since_over > 1.2f) preview_reset(a, i);
        }
    }
}

// ------------------------------------------------------------------------------------------- game control
static void start_game(App *a, int idx) {
    if (a->game) GAMES[a->cur]->destroy(a->game);
    a->cur = idx;
    a->game = GAMES[idx]->create((uint64_t)time(NULL) ^ (uint64_t)(idx * 7919), a->mode[idx]);
    a->acc = 0;
    a->over_saved = false;
    a->over_rank = -1;
    a->ndirq = 0;
    a->ndirq2 = 0;
    a->scr = SCR_PLAY;
    a->scr_t0 = a->now;
}

static void go(App *a, int scr) {
    a->scr = scr;
    a->scr_t0 = a->now;
    a->menu_sel = 0;
}

// a quick CRT blink between screens: switch off (0.16 s) → change → warm up
static void channel(App *a, int target) {
    if (a->chan_t0 >= 0) return;
    a->chan_t0 = a->now;
    a->chan_target = target;
}

static void sfx(App *a, int k) {
    if (a->set.sound) sfx_play(k);
}

// ------------------------------------------------------------------------------------------- drawing helpers
static Col fgc(App *a) { return a->pal.fg; }

// a chamfered smoked-glass panel with a neon edge (Peace Out / Bouncer geometry)
static void panel(App *a, float x, float y, float w, float h, float ch, float edge_k, bool conic, float glow) {
    Gfx *g = a->g;
    float d = gfx_density(g);
    Shape s = shape(SH_BOX, x + w / 2, y + h / 2, w / 2, h / 2);
    s.type = SH_BOX + 16 * (conic ? SF_CONIC : 0);
    s.p1 = ch;
    s.fill = col_a(col_mix(a->pal.bg, a->pal.surface, 0.7f), 0.90f);
    s.edge = conic ? col(1, 1, 1, edge_k) : col_a(col_mix(a->pal.muted, a->pal.accent, 0.35f), edge_k);
    s.ew = (conic ? 2.0f : 1.2f) * d;
    s.glow = glow;
    s.extra[0] = (float)a->now * 0.05f;
    gfx_push(g, &s);
}

// a selectable row pill
static void pill(App *a, float x, float y, float w, float h, bool on, float t_on) {
    Gfx *g = a->g;
    float d = gfx_density(g);
    if (!on) return;
    float k = smooth01(t_on / 0.18f);
    Shape s = shape(SH_BOX, x + w / 2, y + h / 2, w / 2 * (0.96f + 0.04f * k), h / 2);
    s.type = SH_BOX + 16 * SF_CONIC;
    s.p1 = h * 0.38f;
    s.fill = col_a(col_mix(a->pal.surface, a->pal.accent, 0.10f), 0.85f * k);
    s.edge = col(1, 1, 1, 1.0f * k);
    s.ew = 1.6f * d;
    s.glow = 6 * d * k;
    s.extra[0] = (float)a->now * 0.08f;
    gfx_push(g, &s);
}

static void wrap2(Gfx *g, int font, float px, const char *s, float maxw, char *l1, char *l2, size_t n) {
    snprintf(l1, n, "%s", s);
    l2[0] = 0;
    if (gfx_text_w(g, font, px, s, 0) <= maxw) return;
    size_t len = strlen(s);
    for (size_t i = len / 2, j = len / 2; i > 0 || j < len; i = i ? i - 1 : 0, j++) {
        size_t cut = (j < len && s[j] == ' ') ? j : (s[i] == ' ' ? i : 0);
        if (cut) {
            snprintf(l1, n, "%.*s", (int)cut, s);
            snprintf(l2, n, "%s", s + cut + 1);
            return;
        }
        if (i == 0 && j >= len) break;
    }
}

static const char *level_name(int lv) { return lv == LEVEL_CHILL ? "chill" : lv == LEVEL_LOCKED ? "locked-in" : "full-send"; }

static DrawCtx dctx(App *a, bool preview) {
    DrawCtx c = {0};
    c.t = a->now;
    c.detail = a->level == LEVEL_FULL ? 1.0f : 0.5f;
    c.preview = preview;
    c.reduce_motion = false;
    c.u = U(a);
    return c;
}

static Rect play_rect(App *a) {
    float u = U(a), W = (float)gfx_w(a->g), H = (float)gfx_h(a->g);
    return (Rect){40 * u, 96 * u, W - 80 * u, H - 96 * u - 46 * u};
}

// ------------------------------------------------------------------------------------------- launcher
static void card_geom(App *a, int i, float *x, float *y, float *w, float *h) {
    float u = U(a), W = (float)gfx_w(a->g), H = (float)gfx_h(a->g);
    float gap = (NGAMES > 3 ? 32 : 44) * u;
    float cw = fminf(430 * u, (W - 120 * u - gap * (NGAMES - 1)) / NGAMES), chh = 500 * u;
    float total = NGAMES * cw + (NGAMES - 1) * gap;
    *x = W / 2 - total / 2 + i * (cw + gap);
    *y = H / 2 - chh / 2 + 40 * u;
    *w = cw;
    *h = chh;
}

static void draw_launcher_scene(App *a) {
    Gfx *g = a->g;
    float u = U(a), d = gfx_density(g), W = (float)gfx_w(g);
    double t = a->now - a->scr_t0;
    float title_in = smooth01((float)(t - 0.05) / 0.5f);
    // title
    float ty = 70 * u + (1 - title_in) * 14 * u;
    gfx_glow(g, W / 2, ty + 40 * u, 260 * u, col_a(a->pal.accent2, 0.10f * title_in));
    gfx_text(g, FONT_DISPLAY, 66 * u, "BrOS Arcade", W / 2, ty, AL_CENTER, col_a(col_white_hot(a->pal.accent, 0.72f), title_in), 0.04f);
    // a rainbow rule under the title, like the lock screen's bands
    Shape r = shape(SH_CAPSULE, W / 2, ty + 96 * u, 170 * u * title_in, 1.3f * d);
    r.type = SH_CAPSULE + 16 * SF_GRAD;
    r.fill = col(1, 1, 1, 1);
    r.extra[0] = (float)a->now * 0.05f;
    r.extra[1] = 1.0f;
    r.edge = col(1, 1, 1, 0.8f);
    r.glow = 5 * d;
    gfx_push(g, &r);
    // cards
    for (int i = 0; i < NGAMES; i++) {
        float x, y, w, h;
        card_geom(a, i, &x, &y, &w, &h);
        float pop = spring_pop((float)t - 0.12f - i * 0.045f, 13, 0.55f);
        if (pop <= 0.001f) continue;
        float selk = clampf(1 - fabsf(a->sel_anim - i), 0, 1);
        float sc = (0.92f + 0.08f * pop) * (1 + 0.035f * selk);
        float cx = x + w / 2, cy = y + h / 2 + (1 - pop) * 30 * u;
        float ww = w * sc, hh = h * sc;
        float x0 = cx - ww / 2, y0 = cy - hh / 2;
        float ch = 26 * u;
        if (selk > 0.01f) gfx_glow(g, cx, cy + hh * 0.3f, ww * 0.7f, col_a(pal_rainbow(&a->pal, (float)a->now * 0.05f), 0.10f * selk));
        Shape s = shape(SH_BOX, cx, cy, ww / 2, hh / 2);
        s.type = SH_BOX + 16 * (selk > 0.5f ? SF_CONIC : 0);
        s.p1 = ch;
        s.fill = col_a(col_mix(a->pal.bg, a->pal.surface, 0.65f), 0.80f * fminf(pop, 1));
        s.edge = selk > 0.5f ? col(1, 1, 1, 0.65f + 0.5f * selk) : col_a(col_mix(a->pal.muted, a->pal.accent, 0.3f), 0.45f);
        s.ew = (1.2f + 1.0f * selk) * d;
        s.glow = (2 + 9 * selk) * d;
        s.extra[0] = (float)a->now * 0.06f;
        gfx_push(g, &s);
        // live preview window, chamfered inset
        float px = x0 + 18 * u * sc, py = y0 + 18 * u * sc, pw = ww - 36 * u * sc, ph = pw * 0.76f;
        Shape inset = shape(SH_BOX, px + pw / 2, py + ph / 2, pw / 2, ph / 2);
        inset.p1 = ch * 0.7f;
        inset.fill = col_a(a->pal.bg, 0.85f);
        inset.edge = col_a(a->pal.muted, 0.25f);
        inset.ew = 1.0f * d;
        gfx_push(g, &inset);
        if (a->pv[i].st) {
            gfx_outer_clip(g, px + 2, py + 2, pw - 4, ph - 4);
            DrawCtx dc = dctx(a, true);
            dc.u = u * 0.55f * sc;
            GAMES[i]->draw(a->pv[i].st, g, (Rect){px + 6 * u, py + 6 * u, pw - 12 * u, ph - 12 * u}, &dc);
            gfx_outer_clip(g, 0, 0, 0, 0);
        }
        // title (emissive: blooms a little)
        float tyy = py + ph + 26 * u * sc;
        Col tc = col_mix(a->pal.fg, col_white_hot(pal_rainbow(&a->pal, (float)i / NGAMES), 0.55f), selk);
        gfx_text(g, FONT_DISPLAY, 36 * u * sc, GAMES[i]->title, px, tyy, AL_LEFT, col_a(tc, fminf(pop, 1)), 0.02f);
    }
}

static void draw_launcher_hud(App *a) {
    Gfx *g = a->g;
    float u = U(a), W = (float)gfx_w(g), H = (float)gfx_h(g);
    double t = a->now - a->scr_t0;
    float title_in = smooth01((float)(t - 0.15) / 0.5f);
    const char *sub = "Free play, forever. Pick a game.";
    float sub_a = title_in;
    if (a->greet) {
        // "bro you got any games on your phone" → a one-time wink, then the usual line
        double tg = a->now - a->app_t0;
        if (tg < 3.2) { sub = "Yeah bro, I got games."; sub_a = title_in * (float)(1.0 - smooth01((float)(tg - 2.8) / 0.4f)); }
        else sub_a = title_in * smooth01((float)(tg - 3.2) / 0.4f);
    }
    gfx_text(g, FONT_UI, 17 * u, sub, W / 2, 70 * u + 108 * u, AL_CENTER, col_a(a->greet && a->now - a->app_t0 < 3.2 ? a->pal.fg : a->pal.muted, sub_a), 0);
    for (int i = 0; i < NGAMES; i++) {
        float x, y, w, h;
        card_geom(a, i, &x, &y, &w, &h);
        float pop = spring_pop((float)t - 0.12f - i * 0.045f, 13, 0.55f);
        if (pop <= 0.001f) continue;
        float selk = clampf(1 - fabsf(a->sel_anim - i), 0, 1);
        float sc = (0.92f + 0.08f * pop) * (1 + 0.035f * selk);
        float cx = x + w / 2, cy = y + h / 2 + (1 - pop) * 30 * u;
        float ww = w * sc, hh = h * sc;
        float x0 = cx - ww / 2, y0 = cy - hh / 2;
        float px = x0 + 18 * u * sc, py = y0 + 18 * u * sc, pw = ww - 36 * u * sc, ph = pw * 0.76f;
        float al = fminf(pop, 1);
        const GameDef *G = GAMES[i];
        float tyy = py + ph + 26 * u * sc;
        char gen[32];
        snprintf(gen, sizeof gen, "%s", G->genre);
        for (char *c = gen; *c; c++) *c = (char)toupper((unsigned char)*c);
        // the genre sits under the title (long titles + narrow cards never collide)
        gfx_text(g, FONT_UI_BOLD, 11 * u * sc, gen, px, tyy + 46 * u * sc, AL_LEFT, col_a(col_mix(a->pal.muted, pal_rainbow(&a->pal, (float)i / NGAMES), 0.6f), al), 0.2f);
        char l1[160], l2[160];
        wrap2(g, FONT_UI, 14 * u * sc, G->blurb, pw, l1, l2, sizeof l1);
        gfx_text(g, FONT_UI, 14 * u * sc, l1, px, tyy + 68 * u * sc, AL_LEFT, col_a(a->pal.muted, al), 0);
        gfx_text(g, FONT_UI, 14 * u * sc, l2, px, tyy + 87 * u * sc, AL_LEFT, col_a(a->pal.muted, al), 0);
        // footer of the card: best + mode
        float fy = y0 + hh - 44 * u * sc;
        char b[64];
        int best = scores_best(G->id, a->mode[i]);
        snprintf(b, sizeof b, "%d", best);
        gfx_text(g, FONT_UI_BOLD, 10 * u * sc, "BEST", px, fy - 2 * u, AL_LEFT, col_a(a->pal.muted, al), 0.2f);
        gfx_text(g, FONT_MONO_BOLD, 18 * u * sc, best ? b : "—", px, fy + 11 * u * sc, AL_LEFT, col_a(fgc(a), al), 0);
        if (G->nmodes > 1) {

            snprintf(b, sizeof b, selk > 0.5f ? "‹  %s  ›" : "%s", G->modes[a->mode[i]]);
            gfx_text(g, FONT_UI_BOLD, 14 * u * sc, b, px + pw, fy + 13 * u * sc, AL_RIGHT, col_a(selk > 0.5f ? fgc(a) : a->pal.muted, al), 0.04f);
        }
    }
    const char *hint = "←  →  pick      ↑  ↓  mode      Enter  play      S  settings      H  high scores      Esc  quit";
    gfx_text(g, FONT_UI, 13 * u, hint, W / 2, H - 62 * u, AL_CENTER, col_a(a->pal.muted, 0.85f), 0);
    char foot[160];
    snprintf(foot, sizeof foot, "BrOS  ·  %s  ·  %s", level_name(a->level), a->set.follow_deck ? a->pal.deck_title : "BrOS classic");
    gfx_text(g, FONT_UI, 13 * u, foot, W / 2, H - 38 * u, AL_CENTER, col_a(a->pal.fg, 0.75f), 0);
    // the selected game's mode help under the cards
    const GameDef *G = GAMES[a->sel];
    if (G->nmodes > 1)
        gfx_text(g, FONT_UI, 13 * u, G->mode_help[a->mode[a->sel]], W / 2, H - 92 * u, AL_CENTER, col_a(a->pal.muted, 0.9f), 0);
}

// ------------------------------------------------------------------------------------------- menus
typedef struct { const char *label; const char *value; const char *help; } Row;

static void draw_menu_x(App *a, const char *title, const char *sub, const Row *rows, int n, int sel, float cx, float cy, float w, const char *const *foot, int nfoot);
static void draw_menu(App *a, const char *title, const char *sub, const Row *rows, int n, int sel, float cx, float cy, float w) {
    draw_menu_x(a, title, sub, rows, n, sel, cx, cy, w, NULL, 0);
}
static void draw_menu_x(App *a, const char *title, const char *sub, const Row *rows, int n, int sel, float cx, float cy, float w, const char *const *foot, int nfoot) {
    Gfx *g = a->g;
    float u = U(a);
    float rh = 46 * u, head = sub ? 104 * u : 80 * u;
    float extra = nfoot ? 24 * u + nfoot * 21 * u : 0;
    float h = head + n * rh + 54 * u + extra;
    float x = cx - w / 2, y = cy - h / 2;
    double t = a->now - a->scr_t0;
    float in = spring_pop((float)t, 16, 0.6f);
    panel(a, x, y + (1 - in) * 16 * u, w, h, 22 * u, 0.9f, true, 8 * gfx_density(g));
    gfx_flush(g);
    y += (1 - in) * 16 * u;
    gfx_text(g, FONT_DISPLAY, 34 * u, title, cx, y + 26 * u, AL_CENTER, col_white_hot(a->pal.accent, 0.7f), 0.03f);
    if (sub) gfx_text(g, FONT_UI, 14 * u, sub, cx, y + 72 * u, AL_CENTER, a->pal.muted, 0);
    float ry = y + head;
    for (int i = 0; i < n; i++) {
        bool on = i == sel;
        pill(a, x + 22 * u, ry + i * rh, w - 44 * u, rh - 8 * u, on, (float)(a->now - a->scr_t0));
        gfx_flush(g);
        float ty = ry + i * rh + (rh - 8 * u) / 2 - 10 * u;
        gfx_text(g, FONT_UI_BOLD, 16 * u, rows[i].label, x + 46 * u, ty, AL_LEFT, on ? a->pal.fg : col_a(a->pal.fg, 0.8f), 0);
        if (rows[i].value) {
            char b[96];
            snprintf(b, sizeof b, on ? "‹  %s  ›" : "%s", rows[i].value);
            gfx_text(g, FONT_UI_BOLD, 16 * u, b, x + w - 46 * u, ty, AL_RIGHT, on ? col_white_hot(a->pal.accent, 0.5f) : a->pal.muted, 0);
        }
    }
    if (sel >= 0 && sel < n && rows[sel].help)
        gfx_text(g, FONT_UI, 13 * u, rows[sel].help, cx, y + head + n * rh + 8 * u, AL_CENTER, a->pal.muted, 0);
    if (nfoot) {
        float fy = y + head + n * rh + 40 * u;
        Shape rule = shape(SH_CAPSULE, cx, fy, w / 2 - 50 * u, 0.6f * gfx_density(g));
        rule.fill = col_a(a->pal.muted, 0.35f);
        gfx_push(g, &rule);
        gfx_flush(g);
        for (int i = 0; i < nfoot && foot[i]; i++)
            gfx_text(g, FONT_UI, 13 * u, foot[i], cx, fy + 14 * u + i * 21 * u, AL_CENTER, col_a(a->pal.fg, 0.72f), 0);
    }
}

static int row_at(App *a, int n, float cx, float cy, float w, bool sub) {
    float u = U(a);
    float rh = 46 * u, head = sub ? 104 * u : 80 * u;
    float h = head + n * rh + 54 * u;
    float x = cx - w / 2, y = cy - h / 2 + head;
    if (a->mouse_x < x || a->mouse_x > x + w) return -1;
    int i = (int)floorf((a->mouse_y - y) / rh);
    return (i >= 0 && i < n) ? i : -1;
}

#define NSET 8
static void settings_rows(App *a, Row *r) {
    static const char *crt[] = {"Off", "Subtle", "Medium", "Full"};
    static char vol[16];
    snprintf(vol, sizeof vol, "%s", "");
    for (int i = 0; i < 5; i++) strcat(vol, i < a->set.volume ? "▮" : "▯");
    r[0] = (Row){"Colors", a->set.follow_deck ? "Ride the deck" : "BrOS classic", "Follow your deck's palette, or the classic BrOS rainbow."};
    r[1] = (Row){"CRT", crt[a->set.crt], a->level != LEVEL_FULL && a->set.crt > CRT_SUBTLE ? "Scanlines + glow on the bright stuff. On battery the arcade keeps it subtle." : "Scanlines + glow on the bright stuff. Text always stays sharp."};
    r[2] = (Row){"Sound", a->set.sound ? "On" : "Off", "Off by default. Little synth blips, kept quiet."};
    r[3] = (Row){"Volume", vol, "Five steps, all of them polite."};
    r[4] = (Row){"Screen shake", a->set.shake ? "On" : "Off", "A small jolt when you bail. Off if it bugs you."};
    r[5] = (Row){"Fullscreen", a->set.fullscreen ? "On" : "Off", "F11 toggles it anywhere."};
    r[6] = (Row){"Controls", "Remap", "Pick your keys. Gamepads just work."};
    r[7] = (Row){"Done", NULL, "Esc works too."};
}

static void settings_change(App *a, int row, int delta) {
    Settings *s = &a->set;
    switch (row) {
    case 0: s->follow_deck = !s->follow_deck; apply_palette(a); break;
    case 1: s->crt = (s->crt + delta + 4) % 4; break;
    case 2:
        s->sound = !s->sound;
        if (s->sound && !a->headless) sfx_open(s->volume);
        else if (!s->sound) sfx_close();
        break;
    case 3: s->volume = s->volume + delta < 1 ? 1 : s->volume + delta > 5 ? 5 : s->volume + delta; sfx_volume(s->volume); break;
    case 4: s->shake = !s->shake; break;
    case 5: s->fullscreen = !s->fullscreen; if (a->win) SDL_SetWindowFullscreen(a->win, s->fullscreen); break;
    default: return;
    }
    settings_save(s);
    sfx(a, SFX_SELECT);
}

static const char *ACT_LABEL[ACT_COUNT] = {"Up", "Down", "Left", "Right", "Go / Send it", "Back", "Pause"};

static void key_name(int k, char *out, size_t n) {
    if (!k) { snprintf(out, n, "—"); return; }
    const char *s = SDL_GetKeyName((SDL_Keycode)k);
    if (!strcmp(s, "Up")) s = "↑";
    else if (!strcmp(s, "Down")) s = "↓";
    else if (!strcmp(s, "Left")) s = "←";
    else if (!strcmp(s, "Right")) s = "→";
    snprintf(out, n, "%s", s);
}

// ------------------------------------------------------------------------------------------- screens: scene + hud
// a gallery of the shape vocabulary, big (render-mode scene "lab", for looking at the shaders)
static void draw_lab(App *a) {
    Gfx *g = a->g;
    float u = U(a), d = gfx_density(g);
    const Palette *P = &a->pal;
    int types[] = {SH_BOX, SH_CIRCLE, SH_CAPSULE, SH_HEX, SH_GEM, SH_KITE, SH_RING, SH_TRI, SH_DIAMOND, SH_OCT};
    for (int i = 0; i < 10; i++) {
        float x = 140 * u + (i % 5) * 300 * u, y = 220 * u + (i / 5) * 380 * u;
        Col c = pal_stop(P, i);
        Shape s = shape(types[i], x, y, 90 * u, 60 * u);
        if (types[i] == SH_CIRCLE || types[i] == SH_HEX || types[i] == SH_GEM || types[i] == SH_KITE || types[i] == SH_TRI || types[i] == SH_OCT) s.hy = 90 * u;
        s.p1 = types[i] == SH_RING ? 70 * u : 22 * u;
        s.fill = col_a(types[i] == SH_GEM ? c : col_k(c, 0.25f), types[i] == SH_GEM ? 1.0f : 0.6f);
        s.edge = col_a(c, 1.1f);
        s.ew = 2.2f * d;
        s.glow = 8 * d;
        gfx_push(g, &s);
        Shape t = s;
        t.cx += 0; t.cy += 170 * u; t.hx *= 0.25f; t.hy *= 0.25f; t.p1 *= 0.25f; t.ew = 1.3f * d; t.glow = 4 * d;
        gfx_push(g, &t);
    }
}

static void draw_scene(App *a) {
    Gfx *g = a->g;
    if (a->scr == 99) { gfx_background(g, 1.0f, false); draw_lab(a); return; }
    bool launcherish = a->scr == SCR_LAUNCH || ((a->scr == SCR_SETTINGS || a->scr == SCR_KEYS || a->scr == SCR_SCORES) && a->back_scr == SCR_LAUNCH);
    gfx_background(g, 1.0f, a->level == LEVEL_FULL && launcherish);
    if (launcherish) {
        if (a->scr == SCR_LAUNCH) draw_launcher_scene(a);
        return;
    }
    if (a->game) {
        DrawCtx dc = dctx(a, false);
        GAMES[a->cur]->draw(a->game, g, play_rect(a), &dc);
    }
}

static void draw_scores(App *a) {
    Gfx *g = a->g;
    float u = U(a), W = (float)gfx_w(g), H = (float)gfx_h(g);
    const GameDef *G = GAMES[a->scores_game];
    float w = 760 * u, h = 600 * u, x = W / 2 - w / 2, y = H / 2 - h / 2;
    double t = a->now - a->scr_t0;
    float in = spring_pop((float)t, 16, 0.6f);
    y += (1 - in) * 16 * u;
    panel(a, x, y, w, h, 24 * u, 0.9f, true, 8 * gfx_density(g));
    gfx_flush(g);
    gfx_text(g, FONT_DISPLAY, 34 * u, "High scores", W / 2, y + 24 * u, AL_CENTER, col_white_hot(a->pal.accent, 0.7f), 0.03f);
    char b[128];
    snprintf(b, sizeof b, "‹   %s%s%s   ›", G->title, G->nmodes > 1 ? "  ·  " : "", G->nmodes > 1 ? G->modes[a->scores_mode] : "");
    gfx_text(g, FONT_UI_BOLD, 17 * u, b, W / 2, y + 76 * u, AL_CENTER, fgc(a), 0.02f);
    ScoreTable st;
    scores_load(G->id, a->scores_mode, &st);
    float ry = y + 130 * u;
    gfx_text(g, FONT_UI_BOLD, 11 * u, "#", x + 60 * u, ry, AL_LEFT, a->pal.muted, 0.2f);
    gfx_text(g, FONT_UI_BOLD, 11 * u, "SCORE", x + 250 * u, ry, AL_RIGHT, a->pal.muted, 0.2f);
    gfx_text(g, FONT_UI_BOLD, 11 * u, strcmp(G->id, "grind") ? "LEVEL" : "GEMS", x + 360 * u, ry, AL_RIGHT, a->pal.muted, 0.2f);
    gfx_text(g, FONT_UI_BOLD, 11 * u, "WHEN", x + 410 * u, ry, AL_LEFT, a->pal.muted, 0.2f);
    gfx_text(g, FONT_UI_BOLD, 11 * u, "WHO", x + w - 60 * u, ry, AL_RIGHT, a->pal.muted, 0.2f);
    ry += 26 * u;
    if (!st.n) gfx_text(g, FONT_UI, 16 * u, "Nothing yet. Go set the bar.", W / 2, ry + 120 * u, AL_CENTER, a->pal.muted, 0);
    for (int i = 0; i < st.n; i++) {
        Col c = i == 0 ? col_white_hot(pal_stop(&a->pal, 2), 0.3f) : fgc(a);
        snprintf(b, sizeof b, "%d", i + 1);
        gfx_text(g, FONT_MONO_BOLD, 16 * u, b, x + 60 * u, ry + i * 38 * u, AL_LEFT, i == 0 ? c : a->pal.muted, 0);
        snprintf(b, sizeof b, "%d", st.rows[i].score);
        gfx_text(g, FONT_MONO_BOLD, 18 * u, b, x + 250 * u, ry + i * 38 * u - 1 * u, AL_RIGHT, c, 0);
        snprintf(b, sizeof b, "%d", st.rows[i].level);
        gfx_text(g, FONT_MONO, 16 * u, b, x + 360 * u, ry + i * 38 * u, AL_RIGHT, a->pal.muted, 0);
        time_t wt = (time_t)st.rows[i].when;
        struct tm tm;
        localtime_r(&wt, &tm);
        strftime(b, sizeof b, "%b %e, %H:%M", &tm);
        gfx_text(g, FONT_UI, 15 * u, b, x + 410 * u, ry + i * 38 * u, AL_LEFT, a->pal.muted, 0);
        gfx_text(g, FONT_UI, 15 * u, st.rows[i].who, x + w - 60 * u, ry + i * 38 * u, AL_RIGHT, a->pal.muted, 0);
    }
    gfx_text(g, FONT_UI, 13 * u, "←  →  game      ↑  ↓  mode      Esc  back", W / 2, y + h - 40 * u, AL_CENTER, a->pal.muted, 0);
}

static void draw_hud(App *a) {
    Gfx *g = a->g;
    float u = U(a), W = (float)gfx_w(g), H = (float)gfx_h(g);
    bool launcherish = a->back_scr == SCR_LAUNCH;
    if (a->scr == 99) return;
    if (a->scr == SCR_LAUNCH) { draw_launcher_hud(a); return; }
    if (a->game && (a->scr == SCR_PLAY || a->scr == SCR_PAUSE || a->scr == SCR_OVER || !launcherish)) {
        DrawCtx dc = dctx(a, false);
        GAMES[a->cur]->hud(a->game, g, play_rect(a), &dc);
        gfx_flush(g);
        const GameDef *G = GAMES[a->cur];
        char b[96];
        snprintf(b, sizeof b, "%s%s%s", G->title, G->nmodes > 1 ? "  ·  " : "", G->nmodes > 1 ? G->modes[a->mode[a->cur]] : "");
        gfx_text(g, FONT_UI, 13 * u, b, W / 2, H - 36 * u, AL_CENTER, col_a(a->pal.muted, 0.8f), 0);
    }
    if (a->scr == SCR_PAUSE) {
        const GameDef *G = GAMES[a->cur];
        Row rows[4] = {{"Resume", NULL, NULL}, {"Run it back", NULL, "Restart from zero."}, {"Settings", NULL, NULL}, {"Back to the arcade", NULL, NULL}};
        int nh = 0;
        while (nh < 4 && G->how[nh]) nh++;
        draw_menu_x(a, "Paused", "Take five. Nothing moves until you say so.", rows, 4, a->menu_sel, W / 2, H / 2, 720 * u, G->how, nh);
    } else if (a->scr == SCR_OVER) {
        const GameDef *G = GAMES[a->cur];
        double t = a->now - a->scr_t0;
        float w = 560 * u, h = 420 * u, x = W / 2 - w / 2, y = H / 2 - h / 2;
        float in = spring_pop((float)t, 14, 0.55f);
        y += (1 - in) * 20 * u;
        panel(a, x, y, w, h, 24 * u, 1.0f, true, 9 * gfx_density(g));
        gfx_flush(g);
        gfx_text(g, FONT_DISPLAY, 60 * u, G->over_text ? G->over_text(a->game) : G->over, W / 2, y + 26 * u, AL_CENTER, col_white_hot(pal_rainbow(&a->pal, (float)a->now * 0.05f), 0.55f), 0.02f);
        char b[64];
        int sc = G->score(a->game);
        float k = smooth01((float)(t - 0.15) / 0.6f);
        snprintf(b, sizeof b, "%d", (int)(sc * k));
        gfx_text(g, FONT_MONO_BOLD, 52 * u, b, W / 2, y + 116 * u, AL_CENTER, fgc(a), 0);
        if (a->over_rank == 0 && sc > 0) {
            float pulse = 0.75f + 0.25f * sinf((float)a->now * 5);
            gfx_text(g, FONT_UI_BOLD, 14 * u, "NEW BEST", W / 2, y + 186 * u, AL_CENTER, col_a(col_white_hot(pal_stop(&a->pal, 2), 0.3f), pulse), 0.3f);
        } else {
            snprintf(b, sizeof b, "Best  %d", a->over_best);
            gfx_text(g, FONT_UI_BOLD, 14 * u, b, W / 2, y + 186 * u, AL_CENTER, a->pal.muted, 0.1f);
        }
        const char *rl[2] = {"Run it back", "Back to the arcade"};
        for (int i = 0; i < 2; i++) {
            float ry = y + 240 * u + i * 52 * u;
            pill(a, x + 70 * u, ry, w - 140 * u, 42 * u, a->menu_sel == i, (float)t);
            gfx_flush(g);
            gfx_text(g, FONT_UI_BOLD, 17 * u, rl[i], W / 2, ry + 10 * u, AL_CENTER, a->menu_sel == i ? fgc(a) : a->pal.muted, 0);
        }
        gfx_text(g, FONT_UI, 13 * u, "Enter  pick      Esc  arcade", W / 2, y + h - 34 * u, AL_CENTER, a->pal.muted, 0);
    } else if (a->scr == SCR_SETTINGS) {
        Row rows[NSET];
        settings_rows(a, rows);
        draw_menu(a, "Settings", "Saved as you go.", rows, NSET, a->menu_sel, W / 2, H / 2, 640 * u);
    } else if (a->scr == SCR_KEYS) {
        Row rows[ACT_COUNT + 2];
        static char vals[ACT_COUNT][64];
        for (int i = 0; i < ACT_COUNT; i++) {
            char k1[24], k2[24];
            key_name(a->set.keys[i][0], k1, sizeof k1);
            key_name(a->set.keys[i][1], k2, sizeof k2);
            if (a->keys_capture && i == a->menu_sel) snprintf(vals[i], sizeof vals[i], "press a key…");
            else if (a->set.keys[i][1]) snprintf(vals[i], sizeof vals[i], "%s  ·  %s", k1, k2);
            else snprintf(vals[i], sizeof vals[i], "%s", k1);
            rows[i] = (Row){ACT_LABEL[i], vals[i], a->keys_capture ? "Press the new key. Esc cancels." : "Enter, then press a key. The old one stays as a backup."};
        }
        rows[ACT_COUNT] = (Row){"Reset to defaults", NULL, "Arrows + WASD, Space/Enter, Esc, P."};
        rows[ACT_COUNT + 1] = (Row){"Done", NULL, "Menus always take arrows, Enter and Esc too."};
        draw_menu(a, "Controls", "Your keys, your rules.", rows, ACT_COUNT + 2, a->menu_sel, W / 2, H / 2, 640 * u);
    } else if (a->scr == SCR_SCORES) {
        draw_scores(a);
    }
}

// ------------------------------------------------------------------------------------------- post
static Post make_post(App *a) {
    Post p = {0};
    int crt = a->set.crt;
    if (a->level != LEVEL_FULL && crt > CRT_SUBTLE) crt = CRT_SUBTLE;   // chill: lighter post
    static const float T[4][5] = {
        // scan, mask, curve, vignette, aberr   (Bouncer's CRT table)
        {0.00f, 0.00f, 0.00f, 0.20f, 0.00f},
        {0.30f, 0.10f, 0.00f, 0.30f, 0.35f},
        {0.46f, 0.20f, 0.00f, 0.45f, 0.62f},
        {0.60f, 0.35f, 0.45f, 0.55f, 0.70f},
    };
    p.scan = T[crt][0];
    p.mask = T[crt][1];
    p.curve = T[crt][2];
    p.vignette = T[crt][3];
    p.aberr = T[crt][4];
    p.bloom = a->level == LEVEL_FULL ? 0.95f : 0.80f;
    p.bloom_levels = a->level == LEVEL_FULL ? 4 : 2;
    if (a->level != LEVEL_FULL) { p.aberr = 0; p.mask = 0; }   // chill: no channel split, no mask
    p.open = 1;
    p.close = 0;
    if (a->bailed) {
        p.scan = p.mask = p.curve = p.aberr = 0;
        p.vignette = 0;
        p.bloom = 0;
        p.bloom_levels = 0;
    }
    double ta = a->now - a->app_t0;
    if (ta < 0.6) p.open = (float)(ta / 0.6);
    if (a->quit_t0 > 0) p.close = (float)((a->now - a->quit_t0) / 0.42);
    if (a->chan_t0 >= 0) {
        double tc = a->now - a->chan_t0;
        if (tc < 0.16) p.close = (float)(tc / 0.16) * 0.62f;
        else p.open = (float)fmin((tc - 0.16) / 0.34, 1.0);
    }
    float u = U(a);
    if (a->shake > 0 && a->set.shake && !a->bailed) {
        float s = a->shake * a->shake * 7 * u;
        p.shake_x = s * sinf((float)a->now * 91.0f);
        p.shake_y = s * cosf((float)a->now * 73.0f);
    }
    p.kick = a->bailed ? 0 : a->kick;
    if (a->scr == SCR_PAUSE || a->scr == SCR_SETTINGS || a->scr == SCR_KEYS || a->scr == SCR_SCORES) {
        float k = smooth01((float)(a->now - a->scr_t0) / 0.2f);
        if (a->back_scr != SCR_LAUNCH || a->scr == SCR_PAUSE) { p.dim = 0.45f * k; p.desat = 0.5f * k; }
        else { p.dim = 0.25f * k; }
    }
    if (a->scr == SCR_OVER) {
        float k = smooth01((float)(a->now - a->scr_t0) / 0.4f);
        p.dim = 0.4f * k;
        p.desat = 0.35f * k;
    }
    return p;
}

// ------------------------------------------------------------------------------------------- update
static void handle_events_from_game(App *a, Events *ev) {
    for (int i = 0; i < ev->n; i++) {
        switch (ev->e[i].type) {
        case EV_EAT: sfx(a, SFX_EAT); break;
        case EV_BONUS: sfx(a, SFX_BONUS); a->kick = fmaxf(a->kick, 0.25f); break;
        case EV_DIE: sfx(a, SFX_DIE); a->shake = 1; a->kick = 1; break;
        case EV_POWER: sfx(a, SFX_POWER); a->kick = fmaxf(a->kick, 0.6f); break;
        case EV_HIT: sfx(a, SFX_HIT); break;
        case EV_BREAK: sfx(a, SFX_BREAK); a->shake = fmaxf(a->shake, 0.25f); break;
        case EV_FLIP: sfx(a, SFX_FLIP); break;
        case EV_BUST: sfx(a, SFX_BONUS); a->shake = fmaxf(a->shake, 0.35f); break;
        case EV_LEVEL: sfx(a, SFX_LEVEL); a->kick = fmaxf(a->kick, 0.4f); break;
        case EV_LIFE: sfx(a, SFX_BONUS); break;
        default: break;
        }
    }
}

static void game_ticks(App *a, int n, bool demo) {
    for (int k = 0; k < n; k++) {
        Input in = {0};
        in.turn = DIR_NONE;
        in.mouse_x = -1;
        if (demo) {
            GAMES[a->cur]->autopilot(a->game, &in);
        } else {
            for (int i = 0; i < ACT_COUNT; i++) {
                in.held[i] = a->held[i];
                in.pressed[i] = a->pressed[i];
            }
            if (a->ndirq) {
                in.turn = a->dirq[0];
                memmove(a->dirq, a->dirq + 1, sizeof(int) * (size_t)(--a->ndirq));
            }
            if (a->ndirq2) {
                in.turn2 = 1 + a->dirq2[0];
                memmove(a->dirq2, a->dirq2 + 1, sizeof(int) * (size_t)(--a->ndirq2));
            }
            Rect r = play_rect(a);
            if (a->mouse_moved) {
                in.mouse_x = (a->mouse_x - r.x) / r.w;
                in.mouse_moved = true;
            }
            in.click = a->click;
            memset(a->pressed, 0, sizeof a->pressed);
            a->mouse_moved = false;
            a->click = false;
        }
        Events ev = {0};
        GAMES[a->cur]->tick(a->game, &in, &ev);
        handle_events_from_game(a, &ev);
    }
}

static void finish_game(App *a) {
    const GameDef *G = GAMES[a->cur];
    if (a->over_saved) return;
    a->over_saved = true;
    int sc = G->score(a->game);
    int prev = scores_best(G->id, a->mode[a->cur]);
    a->over_rank = scores_add(G->id, a->mode[a->cur], sc, G->level(a->game));
    a->over_best = sc > prev ? sc : prev;
    if (sc <= prev) a->over_rank = a->over_rank == 0 ? 1 : a->over_rank;
}

static void update(App *a, double dt, bool demo) {
    a->shake = fmaxf(0, a->shake - (float)dt * 2.8f);
    a->kick = fmaxf(0, a->kick - (float)dt * 3.0f);
    // selection spring (Peace Out's k 230 / damping 22 feel, scaled)
    float target = (float)a->sel;
    for (double s = 0; s < dt; s += 0.004) {
        float h = 0.004f;
        float acc = (target - a->sel_anim) * 230.0f - a->sel_vel * 26.0f;
        a->sel_vel += acc * h;
        a->sel_anim += a->sel_vel * h;
    }
    if (a->chan_t0 >= 0 && a->now - a->chan_t0 >= 0.16 && a->chan_target >= 0) {
        int tgt = a->chan_target;
        a->chan_target = -1;
        if (tgt >= 100) start_game(a, tgt - 100);
        else { go(a, tgt); a->back_scr = SCR_LAUNCH; }
    }
    if (a->chan_t0 >= 0 && a->now - a->chan_t0 >= 0.5) a->chan_t0 = -1;
    int ticks;
    a->acc += dt;
    ticks = (int)(a->acc * 120.0);
    if (ticks > 12) ticks = 12;
    a->acc -= ticks / 120.0;
    if (a->acc > 0.1) a->acc = 0;
    if (a->scr == SCR_LAUNCH) previews_tick(a, ticks);
    if (a->scr == SCR_PLAY && a->game) {
        game_ticks(a, ticks, demo);
        if (GAMES[a->cur]->over_now(a->game)) {
            finish_game(a);
            go(a, SCR_OVER);
        }
    } else if (a->scr == SCR_OVER && a->game) {
        // the world keeps settling behind the card (particles)
        Input in = {0};
        in.turn = DIR_NONE;
        in.mouse_x = -1;
        for (int k = 0; k < ticks; k++) {
            Events ev = {0};
            GAMES[a->cur]->tick(a->game, &in, &ev);
        }
    }
}

// ------------------------------------------------------------------------------------------- input → actions
static void act(App *a, int action) {
    int scr = a->scr;
    if (a->chan_t0 >= 0 || a->quit_t0 > 0) return;
    if (scr == SCR_LAUNCH) {
        if (action == ACT_LEFT && a->sel > 0) { a->sel--; sfx(a, SFX_MOVE); }
        else if (action == ACT_RIGHT && a->sel < NGAMES - 1) { a->sel++; sfx(a, SFX_MOVE); }
        else if ((action == ACT_UP || action == ACT_DOWN) && GAMES[a->sel]->nmodes > 1) {
            int n = GAMES[a->sel]->nmodes;
            a->mode[a->sel] = (a->mode[a->sel] + (action == ACT_UP ? n - 1 : 1)) % n;
            if (!strcmp(GAMES[a->sel]->id, "grind")) { a->set.grind_mode = a->mode[a->sel]; settings_save(&a->set); }
            preview_reset(a, a->sel);
            sfx(a, SFX_MOVE);
        } else if (action == ACT_A) { sfx(a, SFX_SELECT); channel(a, 100 + a->sel); }
        else if (action == ACT_B) a->quit_t0 = a->now;
        return;
    }
    if (scr == SCR_PLAY) {
        if (action == ACT_PAUSE || action == ACT_B) { go(a, SCR_PAUSE); sfx(a, SFX_BACK); }
        return;
    }
    if (scr == SCR_PAUSE) {
        if (action == ACT_UP) a->menu_sel = (a->menu_sel + 3) % 4;
        else if (action == ACT_DOWN) a->menu_sel = (a->menu_sel + 1) % 4;
        else if (action == ACT_B || action == ACT_PAUSE) { a->scr = SCR_PLAY; }
        else if (action == ACT_A) {
            sfx(a, SFX_SELECT);
            if (a->menu_sel == 0) a->scr = SCR_PLAY;
            else if (a->menu_sel == 1) channel(a, 100 + a->cur);
            else if (a->menu_sel == 2) { a->back_scr = SCR_PAUSE; go(a, SCR_SETTINGS); }
            else channel(a, SCR_LAUNCH);
        }
        if (action == ACT_UP || action == ACT_DOWN) sfx(a, SFX_MOVE);
        return;
    }
    if (scr == SCR_OVER) {
        if (a->now - a->scr_t0 < 0.35) return;
        if (action == ACT_UP || action == ACT_DOWN) { a->menu_sel ^= 1; sfx(a, SFX_MOVE); }
        else if (action == ACT_A) { sfx(a, SFX_SELECT); channel(a, a->menu_sel == 0 ? 100 + a->cur : SCR_LAUNCH); }
        else if (action == ACT_B) channel(a, SCR_LAUNCH);
        return;
    }
    if (scr == SCR_SETTINGS) {
        if (action == ACT_UP) { a->menu_sel = (a->menu_sel + NSET - 1) % NSET; sfx(a, SFX_MOVE); }
        else if (action == ACT_DOWN) { a->menu_sel = (a->menu_sel + 1) % NSET; sfx(a, SFX_MOVE); }
        else if (action == ACT_LEFT || action == ACT_RIGHT) settings_change(a, a->menu_sel, action == ACT_LEFT ? -1 : 1);
        else if (action == ACT_A) {
            if (a->menu_sel == 6) { go(a, SCR_KEYS); }
            else if (a->menu_sel == 7) go(a, a->back_scr);
            else settings_change(a, a->menu_sel, 1);
        } else if (action == ACT_B) { go(a, a->back_scr); sfx(a, SFX_BACK); }
        return;
    }
    if (scr == SCR_KEYS) {
        int n = ACT_COUNT + 2;
        if (action == ACT_UP) a->menu_sel = (a->menu_sel + n - 1) % n;
        else if (action == ACT_DOWN) a->menu_sel = (a->menu_sel + 1) % n;
        else if (action == ACT_A) {
            if (a->menu_sel < ACT_COUNT) a->keys_capture = true;
            else if (a->menu_sel == ACT_COUNT) {
                Settings d;
                settings_default(&d);
                memcpy(a->set.keys, d.keys, sizeof d.keys);
                settings_save(&a->set);
            } else { go(a, SCR_SETTINGS); a->menu_sel = 6; }
        } else if (action == ACT_B) { go(a, SCR_SETTINGS); a->menu_sel = 6; }
        return;
    }
    if (scr == SCR_SCORES) {
        if (action == ACT_LEFT) { a->scores_game = (a->scores_game + NGAMES - 1) % NGAMES; a->scores_mode = 0; }
        else if (action == ACT_RIGHT) { a->scores_game = (a->scores_game + 1) % NGAMES; a->scores_mode = 0; }
        else if (action == ACT_UP || action == ACT_DOWN) {
            int n = GAMES[a->scores_game]->nmodes;
            a->scores_mode = (a->scores_mode + 1) % (n ? n : 1);
        } else if (action == ACT_B || action == ACT_A) go(a, a->back_scr);
        return;
    }
}

static int key_action(App *a, SDL_Keycode k) {
    for (int i = 0; i < ACT_COUNT; i++)
        for (int j = 0; j < KEYS_PER_ACT; j++)
            if (a->set.keys[i][j] && a->set.keys[i][j] == (int)k) return i;
    return -1;
}

static int dir_of_act(int act_) {
    switch (act_) {
    case ACT_UP: return DIR_UP;
    case ACT_DOWN: return DIR_DOWN;
    case ACT_LEFT: return DIR_LEFT;
    case ACT_RIGHT: return DIR_RIGHT;
    default: return DIR_NONE;
    }
}

static void press(App *a, int action, bool down) {
    if (action < 0) return;
    a->held[action] = down;
    if (!down) return;
    a->pressed[action] = true;
    int d = dir_of_act(action);
    if (a->scr == SCR_PLAY) {
        if (d >= 0 && a->ndirq < 8) a->dirq[a->ndirq++] = d;
        if (action == ACT_PAUSE || action == ACT_B) act(a, action);
        return;
    }
    act(a, action);
}

static void on_key(App *a, SDL_KeyboardEvent *e) {
    SDL_Keycode k = e->key;
    if (e->down && k == SDLK_F11) {
        a->set.fullscreen = !a->set.fullscreen;
        SDL_SetWindowFullscreen(a->win, a->set.fullscreen);
        settings_save(&a->set);
        return;
    }
    if (a->scr == SCR_KEYS && a->keys_capture && e->down && !e->repeat) {
        a->keys_capture = false;
        if (k == SDLK_ESCAPE) return;
        int i = a->menu_sel;
        for (int o = 0; o < ACT_COUNT; o++)
            for (int j = 0; j < KEYS_PER_ACT; j++)
                if (a->set.keys[o][j] == (int)k) a->set.keys[o][j] = 0;
        if (a->set.keys[i][0] != (int)k) a->set.keys[i][1] = a->set.keys[i][0];
        a->set.keys[i][0] = (int)k;
        settings_save(&a->set);
        sfx(a, SFX_SELECT);
        return;
    }
    if (a->scr == SCR_PLAY && a->game && GAMES[a->cur]->two_player && a->mode[a->cur] == 0 && e->down && !e->repeat) {
        // two players on one keyboard: WASD = player 1, arrows = player 2 (fixed, so neither can steal the other's keys)
        int d1 = k == SDLK_W ? DIR_UP : k == SDLK_S ? DIR_DOWN : k == SDLK_A ? DIR_LEFT : k == SDLK_D ? DIR_RIGHT : DIR_NONE;
        int d2 = k == SDLK_UP ? DIR_UP : k == SDLK_DOWN ? DIR_DOWN : k == SDLK_LEFT ? DIR_LEFT : k == SDLK_RIGHT ? DIR_RIGHT : DIR_NONE;
        if (d1 >= 0) { if (a->ndirq < 8) a->dirq[a->ndirq++] = d1; return; }
        if (d2 >= 0) { if (a->ndirq2 < 8) a->dirq2[a->ndirq2++] = d2; return; }
    }
    int action = key_action(a, k);
    if (e->repeat && a->scr == SCR_PLAY) return;
    bool menu = a->scr != SCR_PLAY;
    if (menu && action < 0) {   // menus always take arrows / Enter / Esc
        if (k == SDLK_UP) action = ACT_UP;
        else if (k == SDLK_DOWN) action = ACT_DOWN;
        else if (k == SDLK_LEFT) action = ACT_LEFT;
        else if (k == SDLK_RIGHT) action = ACT_RIGHT;
        else if (k == SDLK_RETURN || k == SDLK_KP_ENTER) action = ACT_A;
        else if (k == SDLK_ESCAPE) action = ACT_B;
    }
    if (a->scr == SCR_PLAY && action < 0 && k == SDLK_ESCAPE) action = ACT_PAUSE;
    if (e->down && a->scr == SCR_LAUNCH) {
        if (k == SDLK_S) { a->back_scr = SCR_LAUNCH; go(a, SCR_SETTINGS); return; }
        if (k == SDLK_H) { a->back_scr = SCR_LAUNCH; a->scores_game = a->sel; a->scores_mode = a->mode[a->sel]; go(a, SCR_SCORES); return; }
        if (k == SDLK_Q) { a->quit_t0 = a->now; return; }
    }
    press(a, action, e->down);
}

static bool pad2_active(App *a) {
    return a->scr == SCR_PLAY && a->game && GAMES[a->cur]->two_player && a->mode[a->cur] == 0;
}

static void pad_dir(App *a, int slot, int action, bool down) {
    if (slot == 1 && pad2_active(a)) {   // the second gamepad steers player 2
        int d = dir_of_act(action);
        if (down && d >= 0 && a->ndirq2 < 8) a->dirq2[a->ndirq2++] = d;
        if (d >= 0) return;
    }
    press(a, action, down);
}

static void on_pad_button(App *a, int slot, int button, bool down) {
    int action = -1;
    switch (button) {
    case SDL_GAMEPAD_BUTTON_DPAD_UP: action = ACT_UP; break;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: action = ACT_DOWN; break;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: action = ACT_LEFT; break;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: action = ACT_RIGHT; break;
    case SDL_GAMEPAD_BUTTON_SOUTH: action = ACT_A; break;
    case SDL_GAMEPAD_BUTTON_EAST: action = ACT_B; break;
    case SDL_GAMEPAD_BUTTON_START: action = ACT_PAUSE; break;
    case SDL_GAMEPAD_BUTTON_WEST: action = ACT_A; break;
    case SDL_GAMEPAD_BUTTON_BACK:
        if (down && a->scr == SCR_LAUNCH) { a->back_scr = SCR_LAUNCH; go(a, SCR_SETTINGS); }
        return;
    }
    if (a->scr == SCR_LAUNCH && action == ACT_PAUSE) action = ACT_A;
    if (action < 0) return;
    pad_dir(a, slot, action, down);
}

static void on_pad_axis(App *a, int slot, int axis, float v) {
    // left stick as a d-pad with hysteresis
    if (axis == SDL_GAMEPAD_AXIS_LEFTX) a->padxy[slot][0] = v;
    else if (axis == SDL_GAMEPAD_AXIS_LEFTY) a->padxy[slot][1] = v;
    else return;
    float px = a->padxy[slot][0], py = a->padxy[slot][1];
    int d = -1;
    if (fabsf(px) > 0.55f || fabsf(py) > 0.55f)
        d = fabsf(px) > fabsf(py) ? (px > 0 ? ACT_RIGHT : ACT_LEFT) : (py > 0 ? ACT_DOWN : ACT_UP);
    else if (fabsf(px) > 0.35f || fabsf(py) > 0.35f) return;
    int last = a->padlast[slot] - 1;
    if (d != last) {
        if (last >= 0) pad_dir(a, slot, last, false);
        if (d >= 0) pad_dir(a, slot, d, true);
        a->padlast[slot] = d + 1;
    }
}

static int pad_slot(App *a, SDL_JoystickID id) {
    for (int i = 0; i < 2; i++)
        if (a->pads[i] && SDL_GetGamepadID(a->pads[i]) == id) return i;
    return 0;
}

static void on_mouse(App *a, float x, float y, bool click) {
    a->mouse_x = x;
    a->mouse_y = y;
    a->mouse_moved = true;
    if (click) a->click = true;
    float u = U(a), W = (float)gfx_w(a->g), H = (float)gfx_h(a->g);
    if (a->scr == SCR_LAUNCH) {
        for (int i = 0; i < NGAMES; i++) {
            float cx, cy, cw, ch;
            card_geom(a, i, &cx, &cy, &cw, &ch);
            if (x >= cx && x <= cx + cw && y >= cy && y <= cy + ch) {
                if (a->sel != i) { a->sel = i; sfx(a, SFX_MOVE); }
                if (click) act(a, ACT_A);
            }
        }
    } else if (a->scr == SCR_SETTINGS) {
        int r = row_at(a, NSET, W / 2, H / 2, 640 * u, true);
        if (r >= 0) { a->menu_sel = r; if (click) act(a, ACT_A); }
    } else if (a->scr == SCR_KEYS && !a->keys_capture) {
        int r = row_at(a, ACT_COUNT + 2, W / 2, H / 2, 640 * u, true);
        if (r >= 0) { a->menu_sel = r; if (click) act(a, ACT_A); }
    } else if (a->scr == SCR_PAUSE) {
        int nh = 0;
        while (nh < 4 && GAMES[a->cur]->how[nh]) nh++;
        float rh = 46 * u, head = 104 * u, hh = head + 4 * rh + 54 * u + 24 * u + nh * 21 * u;
        float top = H / 2 - hh / 2 + head;
        int r = (x >= W / 2 - 360 * u && x <= W / 2 + 360 * u && y >= top) ? (int)floorf((y - top) / rh) : -1;
        if (r > 3) r = -1;
        if (r >= 0) { a->menu_sel = r; if (click) act(a, ACT_A); }
    } else if (a->scr == SCR_OVER) {
        float w = 560 * u, h = 420 * u, oy = H / 2 - h / 2;
        for (int i = 0; i < 2; i++) {
            float ry = oy + 240 * u + i * 52 * u;
            if (y >= ry && y <= ry + 42 * u && x >= W / 2 - w / 2 + 70 * u && x <= W / 2 + w / 2 - 70 * u) {
                a->menu_sel = i;
                if (click) act(a, ACT_A);
            }
        }
    }
}

// ------------------------------------------------------------------------------------------- frame
static void render(App *a) {
    int pw = 0, ph = 0;
    float dens = 1;
    if (a->win) {
        SDL_GetWindowSizeInPixels(a->win, &pw, &ph);
        dens = SDL_GetWindowPixelDensity(a->win);
    }
    if (a->density_override > 0) dens = a->density_override;
    gfx_begin(a->g, pw, ph, dens, a->now);
    draw_scene(a);
    Post p = make_post(a);
    gfx_finish(a->g, &p);
    if (p.close < 0.3f && p.open > 0.6f) {
        draw_hud(a);
        gfx_flush(a->g);
    }
}

// ------------------------------------------------------------------------------------------- main
static void usage(void) {
    printf("BrOS Arcade %s\n\n"
           "  hyprbro-arcade                 the launcher\n"
           "  hyprbro-arcade GAME [--mode M]  straight into a game (grind | night | shatter | skate)\n"
           "  hyprbro-arcade --list           the games and their modes\n"
           "  hyprbro-arcade --fullscreen\n"
           "  hyprbro-arcade --greet          open with a hello (\"bro you got any games on your phone\")\n"
           "  hyprbro-arcade --icon NAME SIZE OUT.png   render an app glyph (arcade grind night shatter)\n"
           "  hyprbro-arcade --render DIR [--scene S] [--frames N] [--fps F] [--size WxH] [--density D] [--warm SEC] [--seed N]\n"
           "                                  headless (SDL offscreen + EGL): dump PNG frames to DIR\n"
           "  hyprbro-arcade --version\n", ARCADE_VERSION);
}

static long long drm_busy_ns(void) {
    long long total = 0;
    char seen[64][32];
    int nseen = 0;
    DIR *d = opendir("/proc/self/fdinfo");
    if (!d) return 0;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char p[300], line[256], id[32] = "";
        snprintf(p, sizeof p, "/proc/self/fdinfo/%s", e->d_name);
        FILE *f = fopen(p, "r");
        if (!f) continue;
        long long ns = -1;
        while (fgets(line, sizeof line, f)) {
            if (!strncmp(line, "drm-client-id:", 14)) sscanf(line + 14, "%31s", id);
            else if (!strncmp(line, "drm-engine-render:", 18)) ns = atoll(line + 18);
        }
        fclose(f);
        if (ns < 0 || !id[0]) continue;
        bool dup = false;
        for (int i = 0; i < nseen; i++) dup |= !strcmp(seen[i], id);
        if (dup || nseen >= 64) continue;
        snprintf(seen[nseen++], 32, "%s", id);
        total += ns;
    }
    closedir(d);
    return total;
}

static int find_game(const char *id) {
    for (int i = 0; i < NGAMES; i++)
        if (!strcmp(GAMES[i]->id, id) || !strcasecmp(GAMES[i]->title, id) || !strcasecmp(GAMES[i]->genre, id)) return i;
    if (!strcmp(id, "snake")) return find_game("grind");
    if (!strcmp(id, "maze") || !strcmp(id, "chase") || !strcmp(id, "night-session")) return find_game("night");
    if (!strcmp(id, "breakout") || !strcmp(id, "bricks") || !strcmp(id, "brick-breaker")) return find_game("shatter");
    if (!strcmp(id, "versus") || !strcmp(id, "2p") || !strcmp(id, "duel") || !strcasecmp(id, "s.k.a.t.e.")) return find_game("skate");
    return -1;
}

static bool same_words(const char *a, const char *b) {   // "late night" = "late-night" = "LateNight"
    while (*a || *b) {
        while (*a == ' ' || *a == '-' || *a == '_') a++;
        while (*b == ' ' || *b == '-' || *b == '_') b++;
        if (tolower((unsigned char)*a) != tolower((unsigned char)*b)) return false;
        if (*a) a++;
        if (*b) b++;
    }
    return true;
}

static int find_mode(int gi, const char *m) {
    for (int i = 0; i < GAMES[gi]->nmodes; i++)
        if (same_words(GAMES[gi]->modes[i], m)) return i;
    if (!strcasecmp(m, "late") || !strcasecmp(m, "deep") || !strcasecmp(m, "hard") || !strcasecmp(m, "cpu") || !strcasecmp(m, "solo")) return GAMES[gi]->nmodes > 1 ? 1 : -1;
    if (!strcasecmp(m, "2p") || !strcasecmp(m, "two") || !strcasecmp(m, "versus")) return 0;
    if (!strcasecmp(m, "wrap") || !strcasecmp(m, "endless")) return find_mode(gi, "infinite");
    return -1;
}

static bool init_gl_window(App *a, int w, int h, bool headless) {
    SDL_SetHint(SDL_HINT_APP_ID, "hyprbro-arcade");
    SDL_SetHint(SDL_HINT_VIDEO_DRIVER, headless ? "offscreen" : "wayland,x11");
    if (!SDL_Init(SDL_INIT_VIDEO | (headless ? 0 : SDL_INIT_GAMEPAD))) {
        fprintf(stderr, "arcade: SDL_Init: %s\n", SDL_GetError());
        return false;
    }
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);
    SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 0);
    SDL_GL_SetAttribute(SDL_GL_STENCIL_SIZE, 0);
    SDL_WindowFlags fl = SDL_WINDOW_OPENGL | SDL_WINDOW_HIGH_PIXEL_DENSITY | (headless ? 0 : SDL_WINDOW_RESIZABLE);
    if (a->set.fullscreen && !headless) fl |= SDL_WINDOW_FULLSCREEN;
    a->win = SDL_CreateWindow("BrOS Arcade", w, h, fl);
    if (!a->win) { fprintf(stderr, "arcade: window: %s\n", SDL_GetError()); return false; }
    // no SDL_SetWindowMinimumSize: with it, SDL 3.4 on Hyprland ignores the tile's configure size and the
    // window is drawn at its requested size and cropped (probed in test/nested.sh, 2026-11-25)
    a->gl = SDL_GL_CreateContext(a->win);
    if (!a->gl) { fprintf(stderr, "arcade: GL context: %s\n", SDL_GetError()); return false; }
    SDL_GL_MakeCurrent(a->win, a->gl);
    SDL_GL_SetSwapInterval(1);
    return true;
}

static const char *font_dir(char *buf, size_t n) {
    const char *e = getenv("ARCADE_FONTS");
    if (e && *e) return e;
    // next to the binary (installed: $HYPRBRO_LIB/arcade/fonts; checkout: arcade/build/../fonts)
    char exe[1024];
    ssize_t k = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (k > 0) {
        exe[k] = 0;
        char *s = strrchr(exe, '/');
        if (s) *s = 0;
        snprintf(buf, n, "%s/fonts", exe);
        struct stat st;
        if (stat(buf, &st) == 0) return buf;
        snprintf(buf, n, "%s/../fonts", exe);
        if (stat(buf, &st) == 0) return buf;
    }
    return NULL;
}

int main(int argc, char **argv) {
    App A = {0}, *a = &A;
    a->chan_t0 = -1;
    a->chan_target = -1;
    const char *render_dir = NULL, *scene = "launcher", *direct = NULL, *mode_s = NULL;
    int frames = 60, rw = 1600, rh = 900;
    float fps = 30, warm = 3.0f;
    uint64_t seed = 7;
    bool fullscreen = false, greet = false;
    int bench = 0;
    const char *icon_name = NULL, *icon_out = NULL;
    int icon_size = 256;
    for (int i = 1; i < argc; i++) {
        const char *s = argv[i];
        if (!strcmp(s, "--version")) { printf("hyprbro-arcade %s\n", ARCADE_VERSION); return 0; }
        else if (!strcmp(s, "--help") || !strcmp(s, "-h")) { usage(); return 0; }
        else if (!strcmp(s, "--settings-json")) {
            Settings prefs;
            settings_load(&prefs);
            static const char *crt[] = {"off", "subtle", "medium", "full"};
            printf("{\"arcade\":{\"colors\":\"%s\",\"crt\":\"%s\",\"sound\":%s,"
                   "\"volume\":%d,\"shake\":\"%s\",\"fullscreen\":\"%s\",\"grind\":{\"mode\":\"%s\"}}}\n",
                   prefs.follow_deck ? "deck" : "classic", crt[prefs.crt],
                   prefs.sound ? "true" : "false", prefs.volume, prefs.shake ? "on" : "off",
                   prefs.fullscreen ? "on" : "off", prefs.grind_mode ? "infinite" : "walls");
            return 0;
        } else if (!strcmp(s, "--list")) {
            for (int g = 0; g < NGAMES; g++) {
                printf("%s\t%s\t%s\t", GAMES[g]->id, GAMES[g]->title, GAMES[g]->genre);
                for (int m = 0; m < GAMES[g]->nmodes; m++) printf("%s%s", m ? "," : "", GAMES[g]->modes[m]);
                printf("\t%s\n", GAMES[g]->blurb);
            }
            return 0;
        } else if (!strcmp(s, "--render") && i + 1 < argc) render_dir = argv[++i];
        else if (!strcmp(s, "--scene") && i + 1 < argc) scene = argv[++i];
        else if (!strcmp(s, "--frames") && i + 1 < argc) frames = atoi(argv[++i]);
        else if (!strcmp(s, "--fps") && i + 1 < argc) fps = (float)atof(argv[++i]);
        else if (!strcmp(s, "--warm") && i + 1 < argc) warm = (float)atof(argv[++i]);
        else if (!strcmp(s, "--seed") && i + 1 < argc) seed = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(s, "--density") && i + 1 < argc) a->density_override = (float)atof(argv[++i]);
        else if (!strcmp(s, "--size") && i + 1 < argc) sscanf(argv[++i], "%dx%d", &rw, &rh);
        else if (!strcmp(s, "--mode") && i + 1 < argc) mode_s = argv[++i];
        else if (!strcmp(s, "--fullscreen")) fullscreen = true;
        else if (!strcmp(s, "--bench") && i + 1 < argc) bench = atoi(argv[++i]);
        else if (!strcmp(s, "--greet")) greet = true;
        else if (!strcmp(s, "--icon") && i + 3 < argc) { icon_name = argv[++i]; icon_size = atoi(argv[++i]); icon_out = argv[++i]; }
        else if (s[0] != '-') direct = s;
        else { fprintf(stderr, "arcade: unknown option %s (try --help)\n", s); return 2; }
    }
    int direct_idx = -1;
    if (direct) {
        direct_idx = find_game(direct);
        if (direct_idx < 0) { fprintf(stderr, "arcade: no game called '%s' (try --list)\n", direct); return 2; }
    }
    if (bench > 0 && !render_dir) render_dir = "/dev/null";
    a->headless = render_dir != NULL || icon_name != NULL;
    a->greet = greet;
    if (a->headless) store_set_readonly(true);
    settings_load(&a->set);
    if (fullscreen) a->set.fullscreen = true;
    for (int i = 0; i < NGAMES; i++)
        if (!strcmp(GAMES[i]->id, "grind")) a->mode[i] = a->set.grind_mode;
    if (direct_idx >= 0 && mode_s) {
        int m = find_mode(direct_idx, mode_s);
        if (m < 0) { fprintf(stderr, "arcade: %s has no mode '%s'\n", GAMES[direct_idx]->id, mode_s); return 2; }
        a->mode[direct_idx] = m;
    }
    if (!init_gl_window(a, a->headless ? rw : 1440, a->headless ? rh : 860, a->headless)) return 1;
    char fb[1100];
    a->g = gfx_create(font_dir(fb, sizeof fb));
    reload_env(a);
    if (a->set.sound && !a->headless) sfx_open(a->set.volume);
    signal(SIGUSR1, on_usr1);
    a->focused = a->visible = true;
    a->back_scr = SCR_LAUNCH;

    if (icon_name) {
        bool ok = icon_size >= 16 && icon_size <= 1024 && icon_render(a->g, icon_name, icon_size, icon_out);
        if (!ok) fprintf(stderr, "arcade: icon %s failed (names: arcade grind night shatter)\n", icon_name);
        gfx_destroy(a->g);
        SDL_Quit();
        return ok ? 0 : 1;
    }
    if (a->headless) {
        // scenes: launcher | settings | scores | GAME[:mode] | pause:GAME | over:GAME
        if (a->density_override <= 0) a->density_override = 1.0f;
        char sc[64];
        snprintf(sc, sizeof sc, "%s", scene);
        char *colon = strchr(sc, ':');
        char *arg = colon ? colon + 1 : NULL;
        if (colon) *colon = 0;
        double t = 10.0;
        a->now = t;
        a->app_t0 = t - (getenv("ARCADE_RENDER_BOOT") ? 0 : 5);
        int gi = -1;
        bool demo = true;
        const char *what = sc;
        if (!strcmp(sc, "pause") || !strcmp(sc, "over")) what = arg ? arg : "grind";
        else if (arg && find_game(sc) >= 0) { gi = find_game(sc); int m = find_mode(gi, arg); if (m >= 0) a->mode[gi] = m; }
        if (!strcmp(sc, "lab")) a->scr = 99;
        else if (strcmp(what, "launcher") && strcmp(what, "settings") && strcmp(what, "scores") && strcmp(what, "keys")) {
            gi = find_game(what);
            if (gi < 0) { fprintf(stderr, "arcade: unknown scene %s\n", scene); return 2; }
            start_game(a, gi);
            srand((unsigned)seed);
            GAMES[gi]->destroy(a->game);
            a->game = GAMES[gi]->create(seed, a->mode[gi]);
        }
        a->scr_t0 = t - (getenv("ARCADE_RENDER_ENTER") ? 0 : 5);
        if (!strcmp(sc, "settings")) { a->back_scr = SCR_LAUNCH; a->scr = SCR_SETTINGS; a->menu_sel = 1; }
        if (!strcmp(sc, "keys")) { a->back_scr = SCR_LAUNCH; a->scr = SCR_KEYS; }
        if (!strcmp(sc, "scores")) { a->back_scr = SCR_LAUNCH; a->scr = SCR_SCORES; }
        // warm the simulation up (no rendering)
        int wt = (int)(warm * 120);
        for (int k = 0; k < wt; k++) {
            a->now += 1.0 / 120;
            update(a, 1.0 / 120, demo);
            if (a->scr == SCR_OVER && strcmp(sc, "over")) { start_game(a, gi); }
        }
        if (!strcmp(sc, "pause")) { a->scr = SCR_PAUSE; a->scr_t0 = a->now - 2; }
        if (!strcmp(sc, "over") && a->scr != SCR_OVER && GAMES[gi]->two_player && a->mode[gi] == 0) {
            a->mode[gi] = 1;   // nobody steering in a 2-player match only ever draws: let the CPU take player 2
            GAMES[gi]->destroy(a->game);
            a->game = GAMES[gi]->create(seed, a->mode[gi]);
        }
        if (!strcmp(sc, "over") && a->scr != SCR_OVER) {
            // lose on purpose: no steering, launch and park the paddle in a corner (the demo pilot is too good)
            for (int k = 0; k < 120 * 240 && a->scr != SCR_OVER; k++) {
                a->now += 1.0 / 120;
                a->pressed[ACT_A] = (k % 240) == 0;
                a->mouse_x = 0;
                a->mouse_moved = true;
                update(a, 1.0 / 120, false);
            }
            a->scr_t0 = a->now - 2;
        }
        if (bench > 0) {
            // GPU busy per frame from this process's own DRM fdinfo (each client counted once)
            // the queue stays full (no per-frame glFinish) so the GPU runs at its busy clocks
            for (int f = 0; f < 30; f++) { render(a); a->now += 1.0 / 60; update(a, 1.0 / 60, demo); }
            glFinish();
            long long b0 = drm_busy_ns();
            Uint64 w0 = SDL_GetTicksNS();
            for (int f = 0; f < bench; f++) {
                render(a);
                a->now += 1.0 / 60;
                update(a, 1.0 / 60, demo);
                if (a->scr == SCR_OVER) start_game(a, gi);
            }
            glFinish();
            Uint64 w1 = SDL_GetTicksNS();
            long long b1 = drm_busy_ns();
            printf("bench %-9s %dx%d @%.2f: GPU busy %.3f ms/frame, wall %.3f ms/frame (%d frames)\n", scene, rw, rh,
                   a->density_override, (b1 - b0) / 1e6 / bench, (w1 - w0) / 1e6 / bench, bench);
            gfx_destroy(a->g);
            SDL_Quit();
            return 0;
        }
        if (getenv("ARCADE_RENDER_IMPACT")) {
            Events impact = {0};
            ev_push(&impact, EV_DIE, 0, 0, 0);
            handle_events_from_game(a, &impact);
        }
        mkdir(render_dir, 0755);
        double gpu_sum = 0;
        int gpu_n = 0;
        for (int f = 0; f < frames; f++) {
            render(a);
            char path[1200];
            snprintf(path, sizeof path, "%s/%04d.png", render_dir, f);
            if (!gfx_save_png(a->g, path)) { fprintf(stderr, "arcade: could not write %s\n", path); return 1; }
            if (gfx_gpu_ms(a->g) > 0) { gpu_sum += gfx_gpu_ms(a->g); gpu_n++; }
            double step = 1.0 / fps;
            a->now += step;
            update(a, step, demo);
            if (a->scr == SCR_OVER && strcmp(sc, "over")) start_game(a, gi);
        }
        if (gpu_n) printf("gpu_ms_avg %.3f over %d frames (%dx%d)\n", gpu_sum / gpu_n, gpu_n, rw, rh);
        gfx_destroy(a->g);
        SDL_Quit();
        return 0;
    }

    a->running = true;
    a->now = SDL_GetTicks() / 1000.0;
    a->app_t0 = a->now;
    a->scr_t0 = a->now;
    if (direct_idx >= 0) { a->sel = direct_idx; a->sel_anim = (float)direct_idx; start_game(a, direct_idx); }
    double last = a->now;
    bool demo = getenv("ARCADE_DEMO") != NULL;            // tests: the autopilot plays the windowed game
    bool stats = getenv("ARCADE_STATS") != NULL;          // tests: fps / GPU ms / size every 5 s on stderr
    double st_t0 = a->now, gpu_acc = 0;
    int st_frames = 0, gpu_n = 0;
    while (a->running) {
        SDL_Event e;
        bool idle = !a->focused || !a->visible;
        bool got = idle ? SDL_WaitEvent(&e) : SDL_PollEvent(&e);
        while (got) {
            switch (e.type) {
            case SDL_EVENT_QUIT: a->running = false; break;
            case SDL_EVENT_KEY_DOWN:
            case SDL_EVENT_KEY_UP: on_key(a, &e.key); break;
            case SDL_EVENT_MOUSE_MOTION: on_mouse(a, e.motion.x * SDL_GetWindowPixelDensity(a->win), e.motion.y * SDL_GetWindowPixelDensity(a->win), false); break;
            case SDL_EVENT_MOUSE_BUTTON_DOWN:
                if (e.button.button == SDL_BUTTON_LEFT) on_mouse(a, e.button.x * SDL_GetWindowPixelDensity(a->win), e.button.y * SDL_GetWindowPixelDensity(a->win), true);
                else if (e.button.button == SDL_BUTTON_RIGHT) press(a, ACT_B, true), press(a, ACT_B, false);
                break;
            case SDL_EVENT_WINDOW_FOCUS_LOST:
                a->focused = false;
                if (a->scr == SCR_PLAY) go(a, SCR_PAUSE);
                memset(a->held, 0, sizeof a->held);
                break;
            case SDL_EVENT_WINDOW_RESIZED:
            case SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED:
                if (stats) fprintf(stderr, "arcade-event %s %dx%d\n", e.type == SDL_EVENT_WINDOW_RESIZED ? "resized" : "pixels", e.window.data1, e.window.data2);
                break;
            case SDL_EVENT_WINDOW_FOCUS_GAINED: a->focused = true; reload_env(a); break;
            case SDL_EVENT_WINDOW_OCCLUDED:
            case SDL_EVENT_WINDOW_MINIMIZED:
            case SDL_EVENT_WINDOW_HIDDEN:
                a->visible = false;
                if (a->scr == SCR_PLAY) go(a, SCR_PAUSE);
                break;
            case SDL_EVENT_WINDOW_EXPOSED:
            case SDL_EVENT_WINDOW_RESTORED:
            case SDL_EVENT_WINDOW_SHOWN: a->visible = true; break;
            case SDL_EVENT_GAMEPAD_ADDED:
                for (int i = 0; i < 2; i++)
                    if (!a->pads[i]) { a->pads[i] = SDL_OpenGamepad(e.gdevice.which); break; }
                break;
            case SDL_EVENT_GAMEPAD_REMOVED:
                for (int i = 0; i < 2; i++)
                    if (a->pads[i] && SDL_GetGamepadID(a->pads[i]) == e.gdevice.which) { SDL_CloseGamepad(a->pads[i]); a->pads[i] = NULL; }
                break;
            case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
            case SDL_EVENT_GAMEPAD_BUTTON_UP: on_pad_button(a, pad_slot(a, e.gbutton.which), e.gbutton.button, e.gbutton.down); break;
            case SDL_EVENT_GAMEPAD_AXIS_MOTION: on_pad_axis(a, pad_slot(a, e.gaxis.which), e.gaxis.axis, e.gaxis.value / 32767.0f); break;
            default: break;
            }
            got = SDL_PollEvent(&e);
        }
        if (g_sigusr1) { g_sigusr1 = 0; reload_env(a); }
        double now = SDL_GetTicks() / 1000.0;
        double dt = now - last;
        last = now;
        if (dt > 0.1) dt = 0.1;
        if (!a->focused || !a->visible) {
            // nothing moves while you're away: no ticks, no frames
            if (a->quit_t0 <= 0) { a->now = now; continue; }
        }
        a->now = now;
        update(a, dt, demo);
        render(a);
        SDL_GL_SwapWindow(a->win);
        if (stats) {
            st_frames++;
            if (gfx_gpu_ms(a->g) > 0) { gpu_acc += gfx_gpu_ms(a->g); gpu_n++; }
            if (now - st_t0 >= 5.0) {
                int lw = 0, lh = 0;
                SDL_GetWindowSize(a->win, &lw, &lh);
                fprintf(stderr, "arcade-stats fps=%.1f gpu_ms=%.3f px=%dx%d logical=%dx%d density=%.2f screen=%d level=%s\n",
                        st_frames / (now - st_t0), gpu_n ? gpu_acc / gpu_n : -1.0, gfx_w(a->g), gfx_h(a->g), lw, lh,
                        gfx_density(a->g), a->scr, level_name(a->level));
                st_t0 = now; st_frames = 0; gpu_acc = 0; gpu_n = 0;
            }
        }
        if (a->quit_t0 > 0 && a->now - a->quit_t0 > 0.45) a->running = false;
    }
    for (int i = 0; i < NGAMES; i++)
        if (a->pv[i].st) GAMES[i]->destroy(a->pv[i].st);
    if (a->game) GAMES[a->cur]->destroy(a->game);
    sfx_close();
    gfx_destroy(a->g);
    SDL_GL_DestroyContext(a->gl);
    SDL_DestroyWindow(a->win);
    SDL_Quit();
    return 0;
}
