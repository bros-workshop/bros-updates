// BrOS Arcade: the shell (launcher, settings, scores, remap, pause, game over) + headless render mode.
// SPDX-License-Identifier: MIT
#include "game.h"
#include "shelf.h"
#include "pages.h"
#include "handheld.h"
#include "store.h"
#include "sfx.h"
#include "survivors_art.h"
#include <SDL3/SDL.h>
#include <GLES3/gl3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
#include "../../showoff/tools/film_frame.h"
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <strings.h>
#include <fcntl.h>
#include <poll.h>
#include <json-c/json.h>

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
    &GAME_SURVIVORS,
};
#define NGAMES ((int)(sizeof GAMES / sizeof GAMES[0]))

enum { SCR_LAUNCH, SCR_PLAY, SCR_PAUSE, SCR_OVER, SCR_SETTINGS, SCR_KEYS, SCR_SCORES, SCR_CREDITS, SCR_CARTRIDGES,
       SCR_HANDHELD, SCR_HANDHELD_PAUSE };

typedef struct {
    void *st;
    float since_over;
} Preview;

typedef struct {
    SDL_Window *win;
    SDL_GLContext gl;
    Gfx *g;
    Shelf shelf;
    Handheld hh;
    Settings set;
    int discoveries;
    SvBudget budget;
    int level;              // LEVEL_*
    Palette pal;
    double credits_time;
    int scr, back_scr;      // back_scr: where settings return to
    double now, scr_t0, app_t0;
    double quit_t0;         // > 0: switching off
    double chan_t0;         // channel-change (CRT blink) start, < 0 none
    int chan_target;        // screen after the blink
    Pages pages;
    int ready_games;
    bool counted, counting, saved_game;
    double preview_until;
    SDL_FingerID fingers[2];
    float finger_x[2];
    int nfingers;
    int sel;                // selected game on the first page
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
    bool keys_capture, controls_pad, reset_pending, audio_unsaved;
    bool swap_pending, controls_error;
    int controls_slot, swap_code;
    char controls_note[128];
    SDL_Keycode quick_tap;
    bool cart_down[SDL_SCANCODE_COUNT];
    int scores_game, scores_mode;
    // input
    int dirq[8], ndirq;
    int dirq2[8], ndirq2;   // player 2 (two-player games)
    SDL_Gamepad *pads[2];
    float padxy[2][2];
    int padlast[2];
    int pad_played;         // 1 + the controller that steered last, 0 for the keyboard
    bool pressed[ACT_COUNT], held[ACT_COUNT];
    bool menu_up, menu_down, menu_left, menu_right, menu_ok, menu_back;
    float mouse_x, mouse_y;
    bool mouse_moved, click;
    bool focused, visible;
    bool attract;
    uint64_t attract_seed;
    bool follow;            // Studio hosts this window and says which setting to show
    char show[32], value[16];
    bool running;
    bool reload;
    // headless
    bool headless;
    float density_override;

    bool audio_on;
    bool reduced;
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

static void handheld_notice(App *a, const char *message);
static const char save_fault[] = "Couldn’t save. Check free space and try again.";
static const char audio_fault[] = "Audio unavailable. Open Settings to try again.";

static bool cartridge_sound(const App *a) {
    return a->set.cartridges_sound && a->set.cartridges_volume > 0;
}

// Apply the game's default without turning an unrelated save into a mute.
static void game_audio(App *a, bool survivors) {
    if (a->attract) return;
    bool cartridge = a->hh.player != NULL;
    a->audio_on = cartridge ? cartridge_sound(a) :
                  survivors ? a->set.survivors_sound : a->set.sound;
    if (a->headless) return;
    if (a->audio_on)
        a->audio_on = sfx_open(cartridge ? a->set.cartridges_volume : a->set.volume);
    if (!a->audio_on) sfx_close();
    if (cartridge && a->hh.notice == audio_fault && (a->audio_on || !cartridge_sound(a)))
        a->hh.notice = NULL;
}

// What Studio asked for, over the saved settings.
static void follow_settings(App *a) {
    static const char *crt[] = {"off", "subtle", "medium", "full"};
    const char *v = a->value;
    bool on = strcmp(v, "off") && strcmp(v, "false");
    if (!strcmp(a->show, "arcade.colors")) a->set.follow_deck = strcmp(v, "classic") != 0;
    else if (!strcmp(a->show, "arcade.shake")) a->set.shake = on;
    else if (!strcmp(a->show, "arcade.numbers")) a->set.numbers = on;
    else if (!strcmp(a->show, "arcade.grind.mode")) a->set.grind_mode = !strcmp(v, "infinite");
    else if (!strcmp(a->show, "arcade.crt"))
        for (int i = 0; i < 4; i++) if (!strcmp(v, crt[i])) a->set.crt = i;
}

static void reload_env(App *a) {
    if (a->swap_pending) {
        a->swap_pending = false;
        a->controls_note[0] = 0;
    }
    if (!a->headless) {
        // settings may have changed under us (`bro arcade set …`); keep the window state we own
        bool fs = a->set.fullscreen;
        settings_load(&a->set);
        if (a->attract) a->set.fullscreen = false;
        if (a->follow) follow_settings(a);
        if (a->win && fs != a->set.fullscreen) SDL_SetWindowFullscreen(a->win, a->set.fullscreen);
        bool launcher=a->scr==SCR_LAUNCH ||
            ((a->scr==SCR_SETTINGS || a->scr==SCR_KEYS || a->scr==SCR_SCORES) && a->back_scr==SCR_LAUNCH);
        a->quick_tap = 0;
        a->audio_unsaved = false;
        game_audio(a,!launcher && a->game && GAMES[a->cur]==&GAME_SURVIVORS);
        if (a->hh.player && cartridge_sound(a) && !a->audio_on &&
            !a->hh.warned && (a->hh.notice != save_fault || a->now >= a->hh.until))
            handheld_notice(a, audio_fault);
    }
    apply_palette(a);
    a->reduced = survivors_reduced();
    gfx_set_pet_style(a->g, survivors_material());
    for (int i = 0; i < NGAMES; i++) {
        if (GAMES[i] == &GAME_SURVIVORS && a->pv[i].st) {
            GAMES[i]->destroy(a->pv[i].st);
            a->pv[i].st = NULL;
        }
    }
    a->level = a->follow ? LEVEL_FULL : send_level();
    char p[1024];
    const char *st = getenv("HYPRBRO_STATE"), *xs = getenv("XDG_STATE_HOME"), *h = getenv("HOME");
    if (st && *st) snprintf(p, sizeof p, "%s/bailed", st);
    else if (xs && *xs) snprintf(p, sizeof p, "%s/hyprbro/bailed", xs);
    else snprintf(p, sizeof p, "%s/.local/state/hyprbro/bailed", h ? h : "");
    a->bailed = access(p, F_OK) == 0;
}

// ------------------------------------------------------------------------------------------- previews
// The launcher card opens 16 s into a run. An exhibit opens in the fourth wave,
// with a full swarm, a guardian and the pilot still at full health.
#define ATTRACT_WARM 86
static void warm_preview(int i, void *game, int seconds) {
    Events ev = {0};
    for (int k = 0; k < 120 * seconds; k++) {
        Input in = {0};
        in.mouse_x = -1;
        GAMES[i]->autopilot(game, &in);
        ev.n = 0;
        GAMES[i]->tick(game, &in, &ev);
        if (GAMES[i]->over_now(game)) break;
    }
}

static void preview_reset(App *a, int i) {
    if (a->pv[i].st) GAMES[i]->destroy(a->pv[i].st);
    a->pv[i].st = GAMES[i]->create((uint64_t)(1000 + i * 77 + (int)(a->now * 10)), a->mode[i]);
    a->pv[i].since_over = 0;
    warm_preview(i, a->pv[i].st, 16);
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
    game_audio(a,GAMES[idx]==&GAME_SURVIVORS);
    if (GAMES[idx] == &GAME_SURVIVORS) {
        gfx_set_pet_style(a->g, survivors_material());
        memset(a->pressed, 0, sizeof a->pressed);
        a->click = false;
    }
    uint64_t seed = a->attract ? a->attract_seed : (uint64_t)time(NULL) ^ (uint64_t)(idx * 7919);
    a->game = GAMES[idx]->create(seed, a->mode[idx]);
    if (a->follow) a->attract_seed++;     // another run every time
    if (a->attract) warm_preview(idx, a->game, GAMES[idx] == &GAME_SURVIVORS ? ATTRACT_WARM : 16);
    a->acc = 0;
    a->over_saved = false;
    a->over_rank = -1;
    a->ndirq = 0;
    a->ndirq2 = 0;
    a->scr = SCR_PLAY;
    a->scr_t0 = a->now;
}

static void go(App *a, int scr) {
    a->swap_pending = false;
    a->quick_tap = 0;
    memset(a->cart_down, 0, sizeof a->cart_down);
    a->keys_capture = a->reset_pending = false;
    a->controls_note[0] = 0;
    a->controls_slot = 0;
    if (a->scr==SCR_LAUNCH && scr!=SCR_LAUNCH) {
        a->nfingers=0;
        a->pages=(Pages){.target=a->pages.target,.position=a->pages.target};
        if (a->counting && scr!=SCR_CARTRIDGES) {
            cartridge_close(&a->shelf);
            a->counting=a->counted=false;
        }
    }
    if (scr==SCR_LAUNCH) game_audio(a,false);
    a->scr = scr;
    a->scr_t0 = a->now;
    if (scr == SCR_HANDHELD_PAUSE) a->scr_t0 -= 1; // Static menu sleeps after its first draw.
    a->menu_sel = 0;
}

// a quick CRT blink between screens: switch off (0.16 s) → change → warm up
static void channel(App *a, int target) {
    if (a->chan_t0 >= 0) return;
    a->chan_t0 = a->now;
    a->chan_target = target;
}

static void sfx(App *a, int k) {
    if (a->audio_on) sfx_play_game(k,a->game && GAMES[a->cur]==&GAME_SURVIVORS &&
        (a->scr==SCR_PLAY || a->scr==SCR_OVER));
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
    if(!preview && GAMES[a->cur]==&GAME_SURVIVORS && a->budget.lean) c.detail=.5f;
    c.preview = preview;
    c.exhibit = a->attract && !preview;
    c.covered = a->scr != SCR_PLAY;
    c.numbers = a->set.numbers;
    c.reduce_motion = a->reduced || a->bailed || !a->set.shake;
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
    float offset = pages_offset(&a->pages, a->reduced);
    *x = (i == NGAMES ? (W-cw)/2 + W : (W-total)/2 + i*(cw+gap)) - offset*W;
    *y = H / 2 - chh / 2 + 40 * u;
    *w = cw;
    *h = chh;
}

static const GameDef CARTRIDGES = {
    .title = "Cartridges", .genre = "Handheld", .blurb = "Handheld classics, ready to play."
};

// Keep both the bright scene and its crisp text on the same moving card.
typedef struct {
    float cx, cy, w, h, scale, selected, pop;
    Rect inset;
} Card;

static bool launcher_card(App *a, int i, Card *c) {
    float x,y,w,h,u=U(a);
    card_geom(a,i,&x,&y,&w,&h);
    if (x+w+24*u<0 || x-24*u>gfx_w(a->g)) return false;
    float pop = a->reduced || i==NGAMES ? 1 :
        spring_pop((float)(a->now-a->scr_t0)-.12f-i*.045f,13,.55f);
    if (pop <= .001f) return false;
    float k = i==NGAMES ? 1 : clampf(1-fabsf(a->sel_anim-i),0,1);
    float scale = (.92f+.08f*pop)*(1+.035f*k);
    float cx=x+w/2, cy=y+h/2+(1-pop)*30*u, pw=(w-36*u)*scale;
    *c=(Card){cx,cy,w*scale,h*scale,scale,k,fminf(pop,1),
        {cx-pw/2,cy-(h/2-18*u)*scale,pw,fminf(pw*.76f,240*u*scale)}};
    return true;
}

static void preview_card(App *a, int i, const Card *c) {
    Gfx *g=a->g;
    float u=U(a), d=gfx_density(g);
    Rect r=c->inset;
    float cut=18*u;
    gfx_box(g,r.x,r.y,r.w,r.h,cut,col_a(a->pal.bg,.85f),col_a(a->pal.muted,.25f),d,0);
    if (i==NGAMES) {
        float t=a->reduced?1:clampf((a->now-a->pages.changed)/1.65,0,1);
        float wave=sinf(t*6.283185f)*(1-t);
        float cx=r.x+r.w/2, cy=r.y+r.h/2;
        gfx_glow(g,cx,cy,r.h*.62f,col_a(a->pal.accent,.10f+.06f*wave));
        for (int j=0;j<10;j++) {
            float x=cx+(j%2?1:-1)*r.w*(.31f+.065f*(j%3));
            float y=cy+r.h*((j/2-2)*.135f+.055f*wave*(j%2?1:-1));
            Col color=col_a(pal_rainbow(&a->pal,j*.1f),.58f+.3f*wave);
            gfx_line(g,x,y,x+u,y,1.6f*u,color,3*u);
        }
        shelf_glyph(g,cx,cy-wave*13*u,r.h*.99f);
        return;
    }
    if (!a->pv[i].st) return;
    DrawCtx dc=dctx(a,true);
    dc.u=u*.55f*c->scale;
    if (GAMES[i] == &GAME_SURVIVORS) {
        // Its floor fills the entire viewport. Mask the finished image to the frame's bevel.
        int w=(int)fmaxf(1,roundf(r.w-4*u)), h=(int)fmaxf(1,roundf(r.h-4*u));
        gfx_layer_begin(g,w,h);
        GAMES[i]->draw(a->pv[i].st,g,(Rect){0,0,w,h},&dc);
        gfx_layer_end(g);
        gfx_layer_draw(g,r.x+r.w/2,r.y+r.h/2,w,h,0,1,cut);
    } else {
        gfx_outer_clip(g,r.x+2*u,r.y+2*u,r.w-4*u,r.h-4*u);
        GAMES[i]->draw(a->pv[i].st,g,(Rect){r.x+6*u,r.y+6*u,r.w-12*u,r.h-12*u},&dc);
        gfx_outer_clip(g,0,0,0,0);
    }
}

static float dots_y(App *a) { return gfx_h(a->g)/2.f+324*U(a); }

static void page_controls(App *a) {
    Gfx *g=a->g;
    float u=U(a), w=gfx_w(g), y=gfx_h(g)/2.f+40*u;
    float offset=pages_offset(&a->pages,a->reduced);
    for (int i=0; i<2; i++) {
        float k=1-fabsf(i-offset);
        Col color=col_mix(a->pal.muted,a->pal.accent,k);
        float x=w/2+(i?17:-17)*u, half=6*k*u;
        gfx_line(g,x-half,dots_y(a),x+half+.01f*u,dots_y(a),5*u,color,(2+3*k)*u);
    }
    float dir=offset<.5f?1:-1, x=dir>0?w-29*u:29*u;
    float visible=1-smooth01(fminf(offset,1-offset)*16);
    if (visible>0) {
        Col color=col_a(a->pal.accent,visible);
        gfx_line(g,x-dir*7*u,y-15*u,x+dir*7*u,y,2.4f*u,color,4*u);
        gfx_line(g,x+dir*7*u,y,x-dir*7*u,y+15*u,2.4f*u,color,4*u);
    }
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
    page_controls(a);
    for (int i=0; i<=NGAMES; i++) {
        Card card;
        if (!launcher_card(a,i,&card)) continue;
        float cx=card.cx, cy=card.cy, ww=card.w, hh=card.h;
        float selk=card.selected, pop=card.pop, sc=card.scale;
        float ch=26*u;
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
        preview_card(a,i,&card);
        const char *title = i==NGAMES ? CARTRIDGES.title : GAMES[i]->title;
        float px=card.inset.x, pw=card.inset.w;
        float tyy=card.inset.y+card.inset.h+26*u*sc;
        Col tc = col_mix(a->pal.fg, col_white_hot(pal_rainbow(&a->pal, (float)i / NGAMES), 0.55f), selk);
        float title_px = 36 * u * sc;
        float tw = gfx_text_w(g, FONT_DISPLAY, title_px, title, 0.02f);
        if (tw > pw) title_px *= (pw - u * 2) / tw;
        gfx_text(g, FONT_DISPLAY, title_px, title, px, tyy, AL_LEFT, col_a(tc, fminf(pop, 1)), 0.02f);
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
    for (int i=0; i<=NGAMES; i++) {
        Card card;
        if (!launcher_card(a,i,&card)) continue;
        float sc=card.scale, selk=card.selected;
        float px=card.inset.x, pw=card.inset.w;
        float tyy=card.inset.y+card.inset.h+26*u*sc;
        float al=card.pop;
        const GameDef *G=i==NGAMES ? &CARTRIDGES : GAMES[i];
        char gen[32];
        snprintf(gen, sizeof gen, "%s", G->genre);
        for (char *c = gen; *c; c++) *c = (char)toupper((unsigned char)*c);
        // the genre sits under the title (long titles + narrow cards never collide)
        gfx_text(g, FONT_UI_BOLD, 11 * u * sc, gen, px, tyy + 46 * u * sc, AL_LEFT, col_a(col_mix(a->pal.muted, pal_rainbow(&a->pal, (float)i / NGAMES), 0.6f), al), 0.2f);
        char l1[160], l2[160];
        const char *blurb = i==NGAMES && a->saved_game ? "Pick up where you left off." : G->blurb;
        wrap2(g, FONT_UI, 14 * u * sc, blurb, pw, l1, l2, sizeof l1);
        float body = 14 * u * sc;
        float span = fmaxf(gfx_text_w(g, FONT_UI, body, l1, 0), gfx_text_w(g, FONT_UI, body, l2, 0));
        if (span > pw) body *= (pw - 2 * u) / span;
        gfx_text(g, FONT_UI, body, l1, px, tyy + 68 * u * sc, AL_LEFT, col_a(a->pal.muted, al), 0);
        gfx_text(g, FONT_UI, body, l2, px, tyy + 87 * u * sc, AL_LEFT, col_a(a->pal.muted, al), 0);
        // footer of the card: best + mode
        float fy = card.cy+card.h/2-44*u*sc;
        char b[64];
        if (i==NGAMES) {
            if (a->counted && a->ready_games>=0)
                snprintf(b,sizeof b,"%d %s",a->ready_games,a->ready_games==1?"game":"games");
            else SDL_strlcpy(b,a->counting?"Checking games…":"Open shelf",sizeof b);
            gfx_text(g,FONT_MONO_BOLD,16*u*sc,b,px,fy+4*u*sc,AL_LEFT,fgc(a),0);
            gfx_text(g,FONT_MONO_BOLD,16*u*sc,"C",px+pw,fy+4*u*sc,AL_RIGHT,a->pal.accent,0);
            continue;
        }
        int best = scores_best(G->id, a->mode[i]);
        snprintf(b, sizeof b, "%d", best);
        gfx_text(g, FONT_UI_BOLD, 10 * u * sc, "BEST", px, fy - 2 * u, AL_LEFT, col_a(a->pal.muted, al), 0.2f);
        gfx_text(g, FONT_MONO_BOLD, 18 * u * sc, best ? b : "—", px, fy + 11 * u * sc, AL_LEFT, col_a(fgc(a), al), 0);
        if (G->nmodes > 1) {
            snprintf(b, sizeof b, selk > 0.5f ? "‹  %s  ›" : "%s", G->modes[a->mode[i]]);
            gfx_text(g, FONT_UI_BOLD, 14 * u * sc, b, px + pw, fy + 13 * u * sc, AL_RIGHT, col_a(selk > 0.5f ? fgc(a) : a->pal.muted, al), 0.04f);
        }
    }
    const char *hint = a->pages.target
        ? "←  games      Enter  open shelf      S  settings      H  high scores      Esc  quit"
        : "←  →  pick      ↑  ↓  mode      Enter  play      S  settings      H  high scores      Esc  quit";
    gfx_text(g, FONT_UI, 13 * u, hint, W / 2, H - 62 * u, AL_CENTER, col_a(a->pal.muted, 0.85f), 0);
    char foot[160];
    snprintf(foot, sizeof foot, "BrOS  ·  %s  ·  %s", level_name(a->level), a->set.follow_deck ? a->pal.deck_title : "BrOS classic");
    gfx_text(g, FONT_UI, 13 * u, foot, W / 2, H - 38 * u, AL_CENTER, col_a(a->pal.fg, 0.75f), 0);
    // the selected game's mode help under the cards
    const GameDef *G = GAMES[a->sel];
    if (!a->pages.target && G->nmodes > 1)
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

#define NSET 11
#define SURVIVORS_SOUND_ROW 8
enum { CART_SOUND_ROW = 2, CART_VOLUME_ROW = 3, CART_FULLSCREEN_ROW = 4, CART_NSET = 7 };

static int settings_count(const App *a) {
    return a->hh.player ? CART_NSET : NSET;
}

static bool cartridge_audio_error(const App *a) {
    return a->hh.player && cartridge_sound(a) && !a->audio_on;
}

static void settings_rows(App *a, Row *r) {
    static const char *crt[] = {"Off", "Subtle", "Medium", "Full"};
    static char vol[40], music[16];
    snprintf(music,sizeof music,"%d / 5",a->set.music);
    int level = a->hh.player ? a->set.cartridges_volume : a->set.volume;
    snprintf(vol, sizeof vol, "%d of 5", level);
    r[0] = (Row){"Colors", a->set.follow_deck ? "Ride the deck" : "BrOS classic", "Follow your deck's palette, or the classic BrOS rainbow."};
    r[1] = (Row){"CRT", crt[a->set.crt], a->level != LEVEL_FULL && a->set.crt > CRT_SUBTLE ? "Scanlines + glow on the bright stuff. On battery the arcade keeps it subtle." : "Scanlines + glow on the bright stuff. Text always stays sharp."};
    Row fullscreen = {"Fullscreen", a->set.fullscreen ? "On" : "Off", "F11 toggles it anywhere."};
    if (a->hh.player) {
        bool failed = cartridge_audio_error(a);
        r[CART_SOUND_ROW] = (Row){"Cartridge sound", failed ? "Try again" : cartridge_sound(a) ? "On" : "Off",
            failed ? "Audio unavailable. Select this row to try again." :
            "Music and effects for all cartridges. Fast-forward is silent."};
        r[CART_VOLUME_ROW] = (Row){"Cartridge volume", vol, "Left and right adjust the volume. 5 plays at full volume."};
        r[CART_FULLSCREEN_ROW] = fullscreen;
        r[CART_NSET-2] = (Row){"Controls", "Remap", "Change keys and controller buttons for all cartridges."};
        r[CART_NSET-1] = (Row){"Back to pause", NULL, "Esc works too."};
        return;
    }
    r[2] = (Row){"Arcade sound", a->set.sound ? "On" : "Off", "Changing this sets sound for all games, including Cartridges."};
    r[3] = (Row){"Effects", vol, "Set Arcade effects. Cartridges have their own volume."};
    r[4] = (Row){"Survivors music", music, "Each Deck plays in a different key. Zero turns music off."};
    r[5] = (Row){"Screen shake", a->set.shake ? "On" : "Off", "A small jolt when you bail. Off if it bugs you."};
    r[6] = fullscreen;
    r[7] = (Row){"Damage numbers", a->set.numbers ? "On" : "Off", "Show hits in Bruddy Survivors."};
    r[SURVIVORS_SOUND_ROW] = (Row){"Survivors sound", a->set.survivors_sound ? "On" : "Off", "Press M during a run to mute just Bruddy Survivors."};
    r[NSET-2] = (Row){"Controls", "Remap", "Pick your keys. Gamepads just work."};
    r[NSET-1] = (Row){"Done", NULL, "Esc works too."};
}

static void settings_change(App *a, int row, int delta) {
    Settings *s = &a->set;
    if (a->hh.player) {
        if (row == CART_SOUND_ROW || row == CART_VOLUME_ROW) {
            if (row == CART_SOUND_ROW) {
                if (!cartridge_audio_error(a)) s->cartridges_sound = !cartridge_sound(a);
                if (s->cartridges_sound && !s->cartridges_volume) s->cartridges_volume = 3;
            } else {
                s->cartridges_volume = (int)clampf(s->cartridges_volume + delta, 0, 5);
                if (delta > 0) s->cartridges_sound = true;
            }
            a->audio_unsaved = !settings_save_audio(s);
            game_audio(a, false);
            return;
        }
        if (row == CART_FULLSCREEN_ROW) row = 6;
        else if (row != 0 && row != 1) return;
    }
    switch (row) {
    case 0: s->follow_deck = !s->follow_deck; apply_palette(a); break;
    case 1: s->crt = (s->crt + delta + 4) % 4; break;
    case 2:
    case SURVIVORS_SOUND_ROW:
        if (row==2) s->cartridges_sound=s->survivors_sound=s->sound=!s->sound;
        else s->survivors_sound=!s->survivors_sound;
        game_audio(a,a->game && GAMES[a->cur]==&GAME_SURVIVORS &&
                   (a->scr==SCR_PLAY || a->back_scr==SCR_PAUSE));
        break;
    case 3: s->volume = s->volume + delta < 0 ? 0 : s->volume + delta > 5 ? 5 : s->volume + delta; sfx_volume(s->volume); break;
    case 4: s->music = (int)clampf(s->music+delta,0,5); break;
    case 5: s->shake = !s->shake; break;
    case 7: s->numbers = !s->numbers; break;
    case 6: s->fullscreen = !s->fullscreen; if (a->win) SDL_SetWindowFullscreen(a->win, s->fullscreen); break;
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

static bool circuit_won(const App *a) {
    return a->game && GAMES[a->cur]==&GAME_SURVIVORS && ((Survivors *)a->game)->outcome>0;
}

static void credits(App *a) {
    a->credits_time=0;
    go(a,SCR_CREDITS);
}

static void skip_credits(App *a) {
    a->back_scr=SCR_LAUNCH;
    memset(a->pressed,0,sizeof a->pressed);
    a->click=false;
    go(a,SCR_LAUNCH);
}

// Cartridge bindings are local to the player. Keep both slots and all actions
// visible, with the same hit regions for the pointer and keyboard focus.
enum { CT_RESET = CART_COUNT, CT_DONE, CT_DEVICE, CT_ROWS };
enum { CT_W = 932, CT_H = 836, CT_FIRST = 202, CT_STEP = 35, CT_LEFT = 344, CT_COL = 270 };

static void controls_feedback(App *a, const char *message) {
    SDL_strlcpy(a->controls_note, message, sizeof a->controls_note);
}

static void controls_choose(App *a, int row, int slot) {
    if (a->menu_sel != row || a->controls_slot != slot) {
        a->reset_pending = a->swap_pending = false;
        a->controls_note[0] = 0;
    }
    a->menu_sel = row;
    a->controls_slot = slot;
}

static void controls_device(App *a, bool pad) {
    a->swap_pending = false;
    a->controls_pad = pad;
    a->keys_capture = a->reset_pending = false;
    a->controls_note[0] = 0;
    controls_choose(a, 0, 0);
}

static void controls_bind(App *a, int code) {
    bool pad = a->controls_pad;
    a->keys_capture = false;
    a->swap_pending = false;
    if (a->menu_sel >= CART_COUNT) return;
    a->controls_error = !cart_bind(&a->set, pad, a->menu_sel, a->controls_slot, code);
    if (!a->controls_error) {
        controls_feedback(a, code < 0 ? "Binding cleared." : "Saved for all cartridges.");
    } else if (errno == EEXIST) {
        int current = cart_action(&a->set, pad, code);
        if (current >= 0 && (cart_binding(&a->set,pad,current,0)==code ||
                             cart_binding(&a->set,pad,current,1)==code)) {
            a->swap_pending = true;
            a->swap_code = code;
            snprintf(a->controls_note, sizeof a->controls_note, "%s is %s. %s swaps. Esc cancels.",
                     cart_name(pad, code), cart_label(current), pad ? "South" : "Enter");
        } else controls_feedback(a,"X also controls A. Change A first to free X.");
    } else if (errno == EINVAL) {
        controls_feedback(a, "Choose another input. Esc and F11 are reserved.");
    } else controls_feedback(a, "Couldn’t save controls. Check free space and try again.");
}

static void controls_act(App *a, int action) {
    if (a->swap_pending && (action == ACT_A || action == ACT_B)) {
        a->swap_pending = false;
        a->controls_note[0] = 0;
        if (action == ACT_A) {
            a->controls_error = !cart_swap(&a->set, a->controls_pad, a->menu_sel, a->controls_slot, a->swap_code);
            controls_feedback(a, !a->controls_error ? "Controls swapped for all cartridges." :
                errno == ESTALE ? "Controls changed. Choose the input again." : "Couldn’t save the swap. Try again.");
        }
        return;
    }
    if (a->keys_capture || a->reset_pending) {
        if (action == ACT_B) {
            a->keys_capture = a->reset_pending = false;
            a->controls_note[0] = 0;
            return;
        }
        if (a->keys_capture) return;
    }
    int row = a->menu_sel;
    if (action == ACT_B || (row == CT_DONE && action == ACT_A)) {
        go(a, SCR_SETTINGS);
        a->menu_sel = CART_NSET-2;
    } else if (action == ACT_UP || action == ACT_DOWN) {
        controls_choose(a, (row + (action == ACT_DOWN ? 1 : CT_ROWS-1)) % CT_ROWS, a->controls_slot);
    } else if (row == CT_DEVICE && (action == ACT_A || action == ACT_LEFT || action == ACT_RIGHT)) {
        controls_device(a, action == ACT_A ? !a->controls_pad : action == ACT_RIGHT);
    } else if (row < CART_COUNT && (action == ACT_LEFT || action == ACT_RIGHT)) {
        controls_choose(a, row, action == ACT_RIGHT);
    } else if (row == CT_RESET && action == ACT_A) {
        if (a->reset_pending) {
            a->controls_error = !cart_reset(&a->set, a->controls_pad);
            controls_feedback(a, !a->controls_error ?
                              "Defaults restored for this device." : "Couldn’t save the defaults. Try again.");
        }
        a->reset_pending = !a->reset_pending;
    } else if (action == ACT_A && row < CART_COUNT) {
        a->controls_note[0] = 0;
        a->keys_capture = true;
    }
}

static void controls_draw(App *a) {
    Gfx *g = a->g;
    float u = U(a), cx = gfx_w(g)/2.f, x = cx - CT_W*u/2, y = (gfx_h(g) - CT_H*u)/2;
    Col ink = a->pal.fg, accent = col_white_hot(a->pal.accent,.45f), muted = a->pal.muted;
    bool pad = a->controls_pad;
    int sel = a->menu_sel;
    panel(a, x, y, CT_W*u, CT_H*u, 24*u, .9f, true, 7*gfx_density(g));
    for (int i = 0; i < 2; i++) {
        float bx = x+(44+i*430)*u;
        panel(a, bx, y+93*u, 414*u, 49*u, 13*u, i == pad ? .9f : .3f, false, 0);
        pill(a, bx, y+93*u, 414*u, 49*u, i == pad, 1);
        pill(a, bx, y+744*u, 414*u, 46*u, sel == CT_RESET+i, 1);
    }
    for (int r=0;r<CART_COUNT;r++) {
        float top = y+(CT_FIRST+r*CT_STEP)*u;
        if (r == CART_START || r == CART_UP) {
            Shape line = shape(SH_BOX, cx, top-1*u, (CT_W/2-46)*u, .55f*gfx_density(g));
            line.fill = col_a(muted,.5f);
            gfx_push(g,&line);
        }
        if (r == sel)
            pill(a,x+(CT_LEFT+a->controls_slot*CT_COL)*u,top+u,(CT_COL-10)*u,32*u,true,1);
    }
    gfx_flush(g);
    gfx_text(g,FONT_DISPLAY,33*u,"Cartridge controls",cx,y+20*u,AL_CENTER,ink,.02f);
    gfx_text(g,FONT_UI,17*u,"For all cartridges   ·   Tab switches devices   ·   Esc goes back",cx,y+63*u,AL_CENTER,muted,0);
    for (int i=0;i<2;i++) {
        float mid=x+(251+430*i)*u;
        gfx_text(g,FONT_UI_BOLD,20*u,i?"Controller":"Keyboard",mid,y+104*u,AL_CENTER,i==pad?accent:muted,0);
        gfx_text(g,FONT_UI_BOLD,19*u,i?"Done":a->reset_pending?"Confirm reset":pad?"Reset controller":"Reset keyboard",
                 mid,y+755*u,AL_CENTER,sel == CT_RESET+i?accent:ink,0);
    }
    gfx_text(g,FONT_UI_BOLD,16*u,sel==CT_DEVICE?"‹  Switch device  ›":"Action",x+60*u,y+164*u,AL_LEFT,sel==CT_DEVICE?accent:muted,0);
    for (int i=0;i<CART_SLOTS;i++) {
        float mid=x+(CT_LEFT+i*CT_COL+(CT_COL-10)/2)*u;
        gfx_text(g,FONT_UI_BOLD,16*u,i?"Alternate":"Primary",mid,y+164*u,AL_CENTER,muted,0);
    }
    for (int r=0;r<CART_COUNT;r++) {
        float ty = y+(CT_FIRST+r*CT_STEP+5)*u;
        gfx_text(g,FONT_UI_BOLD,19*u,cart_label(r),x+60*u,ty,AL_LEFT,r==sel?accent:ink,0);
        for (int i=0;i<CART_SLOTS;i++) {
            int code=cart_binding(&a->set,pad,r,i);
            bool focus=r==sel && i==a->controls_slot;
            const char *name=focus && a->keys_capture ? (pad?"Press a button…":"Press a key…") :
                             code<0 ? "—" : cart_name(pad,code);
            float mid=x+(CT_LEFT+i*CT_COL+(CT_COL-10)/2)*u;
            float px=19*u, width=gfx_text_w(g,FONT_UI_BOLD,px,name,0);
            if (width>236*u) px*=236*u/width;
            gfx_text(g,FONT_UI_BOLD,px,name,mid,ty,AL_CENTER,focus?accent:code<0?muted:ink,0);
        }
    }
    const char *hint = a->keys_capture ? "Esc or click to cancel. Your old control stays until you choose." :
        a->reset_pending ? "Confirm to reset this device only. Esc cancels." :
        a->controls_note[0] ? a->controls_note :
        sel == CT_DEVICE ? "Left for keyboard   ·   Right for controller" :
        sel == CART_A && cart_binding(&a->set,pad,CART_A,2) == SDLK_X ?
            "X also works until you change A. Enter changes a slot. Delete clears it." :
        pad ? "Select a slot, then press a button or move the left stick. Back clears a slot." :
        cart_action(&a->set,false,SDLK_RALT)==CART_SAVE && cart_action(&a->set,false,SDLK_RCTRL)==CART_LOAD ?
        "Enter changes   ·   Delete clears   ·   Tap Right Alt or Right Ctrl alone" :
        "Enter or click to change   ·   Delete to clear   ·   Tap modifier keys alone";
    gfx_text(g,FONT_UI,17*u,hint,cx,y+799*u,AL_CENTER,
             a->controls_note[0] ? (a->controls_error ? col(1,.68f,.35f,1) : accent) : ink,0);
}

static void controls_pointer(App *a, float x, float y, bool click) {
    float u=U(a);
    x=(x-gfx_w(a->g)/2.f)/u+CT_W/2.f;
    y=(y-gfx_h(a->g)/2.f)/u+CT_H/2.f;
    if (a->keys_capture) { if (click) controls_act(a,ACT_B); return; }
    if (x<44 || x>CT_W-44) return;
    if (y>=93 && y<142) {
        if (click) controls_device(a,x>CT_W/2);
        return;
    }
    if (y>=CT_FIRST && y<CT_FIRST+CART_COUNT*CT_STEP) {
        controls_choose(a,(int)((y-CT_FIRST)/CT_STEP),x>=CT_LEFT+CT_COL);
    } else if (y>=744 && y<790) {
        controls_choose(a,x>CT_W/2?CT_DONE:CT_RESET,0);
    } else return;
    if (click) controls_act(a,ACT_A);
}

static int key_action(App *a, SDL_Keycode k);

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
        if (G==&GAME_SURVIVORS && key_action(a,SDLK_M)<0)
            snprintf(b,sizeof b,"%s   ·   M  %s",G->title,a->set.survivors_sound?"Mute":"Unmute");
        gfx_text(g, FONT_UI, 13 * u, b, W / 2, H - 36 * u, AL_CENTER, col_a(a->pal.muted, 0.8f), 0);
    }
    if (a->scr == SCR_PAUSE) {
        const GameDef *G = GAMES[a->cur];
        Row rows[4] = {{"Resume", NULL, NULL}, {"Run it back", NULL, "Restart from zero."}, {"Settings", NULL, NULL}, {"Back to the arcade", NULL, NULL}};
        int nh = 0;
        while (nh < 4 && G->how[nh]) nh++;
        draw_menu_x(a, "Paused", "Take five. Nothing moves until you say so.", rows, 4, a->menu_sel, W / 2-(G==&GAME_SURVIVORS?205*u:0), H / 2, 720 * u, G->how, nh);
        if(G==&GAME_SURVIVORS) sv_gallery(g,W/2+370*u,H/2,u,a->discoveries);
    } else if (a->scr == SCR_OVER) {
        const GameDef *G = GAMES[a->cur];
        double t = a->now - a->scr_t0;
        bool tour = G == &GAME_SURVIVORS;
        float extra = tour ? 70*u : 0;
        float w = 560 * u, h = 420 * u + extra, x = W / 2 - w / 2, y = H / 2 - h / 2;
        float in = spring_pop((float)t, 14, 0.55f);
        y += (1 - in) * 20 * u;
        panel(a, x, y, w, h, 24 * u, 1.0f, true, 9 * gfx_density(g));
        gfx_flush(g);
        gfx_text(g, FONT_DISPLAY, 60 * u, G->over_text ? G->over_text(a->game) : G->over, W / 2, y + 26 * u, AL_CENTER, col_white_hot(pal_rainbow(&a->pal, (float)a->now * 0.05f), 0.55f), 0.02f);
        if (tour) {
            const Survivors *run = a->game;
            bool won = run->outcome > 0;
            gfx_text(g, FONT_UI_BOLD, (won ? 26 : 21)*u,
                     won ? "No Bruddy." : "Bruddy's still missing. So are you, now.",
                     W/2, y+106*u, AL_CENTER, fgc(a), 0);
            if (won && t >= .85)
                gfx_text(g, FONT_UI, 18*u, "He was giving somebody a tour.",
                         W/2, y+144*u, AL_CENTER, a->pal.muted, 0);
        }
        char b[64];
        int sc = G->score(a->game);
        float k = smooth01((float)(t - 0.15) / 0.6f);
        snprintf(b, sizeof b, "%d", (int)(sc * k));
        gfx_text(g, FONT_MONO_BOLD, 52 * u, b, W / 2, y + extra + 116 * u, AL_CENTER, fgc(a), 0);
        if (a->over_rank == 0 && sc > 0) {
            float pulse = 0.75f + 0.25f * sinf((float)a->now * 5);
            gfx_text(g, FONT_UI_BOLD, 14 * u, "NEW BEST", W / 2, y + extra + 186 * u, AL_CENTER, col_a(col_white_hot(pal_stop(&a->pal, 2), 0.3f), pulse), 0.3f);
        } else {
            snprintf(b, sizeof b, "Best  %d", a->over_best);
            gfx_text(g, FONT_UI_BOLD, 14 * u, b, W / 2, y + extra + 186 * u, AL_CENTER, a->pal.muted, 0.1f);
        }
        if (circuit_won(a)) {
            gfx_text(g, FONT_UI_BOLD, 18*u, "Eight Decks cleared", W/2, y+314*u, AL_CENTER, fgc(a), 0);
            gfx_text(g, FONT_UI, 15*u, "Enter  /  South   Credits", W/2, y+405*u, AL_CENTER, a->pal.muted, 0);
            return;
        }
        const char *rl[2] = {"Run it back", "Back to the arcade"};
        for (int i = 0; i < 2; i++) {
            float ry = y + extra + 240 * u + i * 52 * u;
            pill(a, x + 70 * u, ry, w - 140 * u, 42 * u, a->menu_sel == i, (float)t);
            gfx_flush(g);
            gfx_text(g, FONT_UI_BOLD, 17 * u, rl[i], W / 2, ry + 10 * u, AL_CENTER, a->menu_sel == i ? fgc(a) : a->pal.muted, 0);
        }
        gfx_text(g, FONT_UI, 13 * u, "Enter  pick      Esc  arcade", W / 2, y + h - (tour ? 57 : 34) * u, AL_CENTER, a->pal.muted, 0);
    } else if (a->scr == SCR_SETTINGS) {
        Row rows[NSET];
        settings_rows(a, rows);
        const char *sub = !a->hh.player ? "Saved as you go." :
            cartridge_audio_error(a) ? "Audio unavailable. Select Cartridge sound to try again." :
            a->audio_unsaved ? "Sound changed for now. Couldn’t save the setting." :
            !a->set.cartridges_sound ? "Sound is off for all cartridges." :
            !a->set.cartridges_volume ? "Raise Cartridge volume to hear this game." : "Sound and volume apply to all cartridges.";
        draw_menu(a, a->hh.player ? "Cartridge settings" : "Settings", sub, rows,
                  settings_count(a), a->menu_sel, W / 2, H / 2, 640 * u);
        float rise = (1 - spring_pop((float)(a->now-a->scr_t0),16,.6f))*16;
        float base = H/2 + (rise - (104+46*settings_count(a)+54)*.5f + 104+46*CART_VOLUME_ROW+29)*u;
        int level = a->hh.player ? a->set.cartridges_volume : a->set.volume;
        for (int i=0; i<5; i++) {
            float half = (4+i*1.5f)*u;
            Shape bar = shape(SH_BOX,W/2+(84+18*i)*u,base-half,6*u,half);
            bar.fill = i<level ? a->pal.accent : col_a(a->pal.muted,.36f);
            gfx_push(g,&bar);
        }
        gfx_flush(g);
    } else if (a->scr == SCR_KEYS && a->hh.player) {
        controls_draw(a);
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
    if (a->scr==SCR_LAUNCH) {
        float x=pages_offset(&a->pages,a->reduced);
        p.edge_fade=74*U(a)*smooth01(24*fminf(x,1-x));
    }
    p.scan = T[crt][0];
    p.mask = T[crt][1];
    p.curve = T[crt][2];
    p.vignette = T[crt][3];
    p.aberr = T[crt][4];
    p.bloom = a->level == LEVEL_FULL ? 0.95f : 0.80f;
    p.bloom_levels = a->level == LEVEL_FULL ? 4 : 2;
    const Survivors *tour = a->game && GAMES[a->cur] == &GAME_SURVIVORS && a->scr != SCR_LAUNCH ? a->game : NULL;
    bool business = tour && (tour->world == SV_MULLET || tour->head == SV_MULLET);
    if (tour) p.bloom *= .43f;
    if (business) { p.bloom = 0; p.bloom_levels = 0; }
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
    bool calm = tour && (business || a->reduced || !a->set.shake);
    if (a->shake > 0 && a->set.shake && !a->bailed && !calm) {
        float s = a->shake * a->shake * 7 * u;
        p.shake_x = s * sinf((float)a->now * 91.0f);
        p.shake_y = s * cosf((float)a->now * 73.0f);
    }
    p.kick = a->bailed || calm ? 0 : a->kick;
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
    bool tour=GAMES[a->cur]==&GAME_SURVIVORS;
    for (int i = 0; i < ev->n; i++) {
        switch (ev->e[i].type) {
        case EV_EAT: sfx(a, tour?SFX_GEM:SFX_EAT); break;
        case EV_BONUS: sfx(a, SFX_BONUS); a->kick = fmaxf(a->kick, 0.25f); break;
        case EV_DIE: sfx(a, SFX_DIE); a->shake = 1; a->kick = 1; break;
        case EV_POWER: sfx(a, SFX_POWER); a->kick = fmaxf(a->kick, 0.6f); break;
        case EV_STASH: sfx(a,SFX_STASH+ev->e[i].value); break;
        case EV_CAST: sfx(a,SFX_CAST); break;
        case EV_TURN: if (GAMES[a->cur]==&GAME_SURVIVORS) sfx(a,SFX_MOVE); break;
        case EV_HIT: sfx(a, SFX_HIT); break;
        case EV_BREAK: sfx(a, tour?SFX_DAMAGE:SFX_BREAK); a->shake = fmaxf(a->shake, 0.25f); break;
        case EV_FLIP: sfx(a, tour?SFX_DASH:SFX_FLIP); break;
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
            // Only a crash shows what the shake does: a moment of play, then straight on into a wall.
            if (strcmp(a->show, "arcade.shake") || a->now - a->scr_t0 < .8) GAMES[a->cur]->autopilot(a->game, &in);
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
            if (GAMES[a->cur] == &GAME_SURVIVORS) {
                for (int j = 0; j < 2; j++) {
                    float x = a->padxy[j][0], y = a->padxy[j][1];
                    if (x*x + y*y > .35f*.35f) {
                        in.stick_x = x;
                        in.stick_y = y;
                    }
                }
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
        if(!demo && !a->headless && GAMES[a->cur]==&GAME_SURVIVORS) {
            int mask=((Survivors*)a->game)->fused;
            if(mask&~a->discoveries) {
                a->discoveries|=mask;
                store_discover(a->discoveries);
            }
        }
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

static const char *shelf_worker = "cartridges/session.py";

static void start_finder(App *a) {
    const char *worker = shelf_worker;
    char *path = NULL;
    if (worker[0] != '/') {
        const char *base = SDL_GetBasePath();
        if (!base || SDL_asprintf(&path, "%s%s", base, worker) < 0) {
            a->shelf.stage = CART_ERROR;
            return;
        }
        worker = path;
    }
    cartridge_open(&a->shelf, worker);
    SDL_free(path);
}

// Page two needs the same verified count as Play now. Retire the finder once
// the first pass finishes, or hand it directly to the shelf if opened sooner.
static void update_count(App *a) {
    if (a->headless) return;
    Shelf *s=&a->shelf;
    if (!a->pages.target) {
        if (s->worker) cartridge_close(s);
        a->counting = a->counted = false;
        return;
    }
    if (!a->counting && !a->counted) {
        start_finder(a);
        cartridge_count(s);
        a->counting = true;
    }
    if (!a->counting) return;
    cartridge_poll(s);
    if (s->listed) {
        a->ready_games=s->count;
        a->saved_game=s->saved;
        a->counted=true;
    }
    if (s->counted || s->stage==CART_ERROR) {
        if (!s->listed) a->ready_games=-1;
        a->counted=true;
        a->counting=false;
        cartridge_close(s);
    }
}

static void open_shelf(App *a) {
    if (a->game) { GAMES[a->cur]->destroy(a->game); a->game = NULL; }
    a->back_scr=SCR_LAUNCH;
    a->pages=(Pages){.target=1,.position=1,.changed=a->now};
    a->nfingers=0;
    a->counting=false;
    go(a,SCR_CARTRIDGES);
    if (!a->shelf.worker) {
        start_finder(a);
        cartridge_count(&a->shelf);
    }
}

enum { HH_RESUME, HH_SAVE, HH_LOAD, HH_SETTINGS, HH_SHELF, HH_ROWS };

static void handheld_notice(App *a, const char *message) {
    a->hh.notice = message;
    a->hh.until = a->now + 2;
}

static bool handheld_flush(App *a) {
    if (player_flush(a->hh.player)) { a->hh.warned = false; return true; }
    handheld_notice(a, save_fault);
    return false;
}

static void handheld_pause(App *a) {
    if (a->scr != SCR_HANDHELD) return;
    a->hh.input = (HandheldInput){0};
    a->hh.notice = NULL;
    sfx_handheld(NULL, 0);
    go(a, SCR_HANDHELD_PAUSE);
    handheld_flush(a);
}

static void handheld_quick(App *a, bool load) {
    if (load) {
        if (player_quick_load(a->hh.player)) {
            sfx_handheld(NULL, 0);
            handheld_after_load(&a->hh.input);
            handheld_notice(a, "Quick save loaded");
        } else handheld_notice(a, "No matching quick save. Choose Quick save in the pause menu.");
    } else {
        handheld_notice(a, player_quick_save(a->hh.player) ? "Quick save ready" :
                        save_fault);
    }
}

static void handheld_menu(App *a, int action) {
    if (action == ACT_UP) a->menu_sel = (a->menu_sel + HH_ROWS - 1) % HH_ROWS;
    else if (action == ACT_DOWN) a->menu_sel = (a->menu_sel + 1) % HH_ROWS;
    else if (action == ACT_PAUSE || action == ACT_B || (action == ACT_A && a->menu_sel == HH_RESUME)) {
        if (handheld_flush(a)) {
            if (cartridge_audio_error(a)) game_audio(a, false);
            go(a, SCR_HANDHELD);
            if (cartridge_audio_error(a)) handheld_notice(a, audio_fault);
        }
    } else if (action == ACT_A) {
        switch (a->menu_sel) {
        case HH_SAVE: handheld_quick(a, false); break;
        case HH_LOAD: handheld_quick(a, true); break;
        case HH_SETTINGS:
            a->back_scr = SCR_HANDHELD_PAUSE;
            go(a, SCR_SETTINGS);
            a->menu_sel = CART_SOUND_ROW;
            break;
        case HH_SHELF:
            if (!handheld_flush(a)) break;
            player_close(a->hh.player);
            a->hh = (Handheld){0};
            game_audio(a, false);
            open_shelf(a);
            break;
        }
    }
}

static void handheld_start(App *a) {
    Shelf *s = &a->shelf;
    a->hh.player = player_open(s->game, s->hash, s->save, &s->error);
    if (!a->hh.player) { s->stage = CART_ERROR; return; }
    SDL_strlcpy(a->hh.title, s->items[s->selected].title, sizeof a->hh.title);
    cartridge_close(s);
    memset(a->held, 0, sizeof a->held);
    memset(a->pressed, 0, sizeof a->pressed);
    memset(a->padxy, 0, sizeof a->padxy);
    memset(a->padlast, 0, sizeof a->padlast);
    a->shake = a->kick = 0;
    game_audio(a, false);
    go(a, SCR_HANDHELD);
    handheld_notice(a, cartridge_audio_error(a) ? audio_fault :
                    !a->set.cartridges_sound || !a->set.cartridges_volume ?
                    "Sound off. Press Esc for cartridge settings." : "Esc for the pause menu and controls");
}

static void shortcut_text(const App *a, int action, bool pad, char *buf, size_t size) {
    buf[0]=0;
    for (int i=0;i<CART_SLOTS;i++) {
        int code=cart_binding(&a->set,pad,action,i);
        if (code<0) continue;
        if (*buf) SDL_strlcat(buf," / ",size);
        SDL_strlcat(buf,cart_name(pad,code),size);
    }
    if (!*buf && pad && (action==CART_SAVE || action==CART_LOAD)) {
        shortcut_text(a, action, false, buf, size);
        return;
    }
    if (!*buf) SDL_strlcpy(buf,"Unbound",size);
}

static void handheld_draw(App *a) {
    Gfx *g = a->g;
    float u = U(a), cx = gfx_w(g) / 2.0f, cy = gfx_h(g) / 2.0f;
    Post post = make_post(a);
    bool paused = a->scr == SCR_HANDHELD_PAUSE;
    if (paused) post.dim = .64f;
    const PlayerFrame *f = player_frame(a->hh.player);
    gfx_handheld(g, f->pixels, f->width, f->height, PLAYER_STRIDE, post);
    if (paused) {
        char save[80], load[80], speed[80], pause[80], hint[256];
        shortcut_text(a,CART_SAVE,a->controls_pad,save,sizeof save);
        shortcut_text(a,CART_LOAD,a->controls_pad,load,sizeof load);
        shortcut_text(a,CART_FAST,a->controls_pad,speed,sizeof speed);
        shortcut_text(a,CART_PAUSE,a->controls_pad,pause,sizeof pause);
        const Row rows[HH_ROWS] = {
            {"Resume", NULL, "Esc resumes. Change shortcuts in Settings."},
            {"Quick save", save, "Keep this moment. Your in-game save stays separate."},
            {"Quick load", load, "Return to your last quick save for this version."},
            {"Settings", cartridge_audio_error(a) ? "Audio unavailable" :
                         !a->set.cartridges_sound || !a->set.cartridges_volume ? "Sound off" : NULL,
                         "Sound, volume, display and cartridge controls"},
            {"Back to Cartridges", NULL, "Save in the game or use Quick save before leaving."}
        };
        snprintf(hint,sizeof hint,"%s    ·    %s pauses    ·    %s fast-forwards",
                 a->controls_pad?"Controller":"Keyboard",pause,speed);
        const char *foot[] = {hint, "Settings  →  Controls    ·    Change keys and controller buttons"};
        draw_menu_x(a, a->hh.title, a->hh.notice ? a->hh.notice : "Paused", rows,
                    HH_ROWS, a->menu_sel, cx, cy, 720*u, foot, 2);
    } else if (a->hh.input.fast) {
        panel(a, 2*cx-110*u, 20*u, 86*u, 46*u, 12*u, .7f, false, 0);
        gfx_text(g, FONT_MONO_BOLD, 22*u, "3×", 2*cx-67*u, 30*u, AL_CENTER, a->pal.accent, 0);
    } else if (a->hh.notice && a->now < a->hh.until) {
        float w = gfx_text_w(g, FONT_UI_BOLD, 18*u, a->hh.notice, 0) + 56*u;
        panel(a, cx-w/2, 2*cy-64*u, w, 44*u, 12*u, .7f, false, 0);
        gfx_text(g, FONT_UI_BOLD, 18*u, a->hh.notice, cx, 2*cy-54*u, AL_CENTER, a->pal.fg, 0);
    }
    gfx_flush(g);
}

static void update(App *a, double dt, bool demo) {
    if (a->scr == SCR_CARTRIDGES) {
        cartridge_poll(&a->shelf);
        if (a->shelf.stage == CART_LAUNCH) handheld_start(a);
        return;
    }
    if (a->scr == SCR_HANDHELD) {
        Handheld *hh = &a->hh;
        bool fast = hh->input.fast != 0;
        if (fast) sfx_handheld(NULL, 0);
        // Run all emulated frames. Only the last one needs to reach the display.
        for (int i = 0; i < (fast ? HH_SPEED : 1); i++) {
            unsigned keys = handheld_keys(&hh->input);
            if (dt >= player_until_frame(hh->player)) hh->input.taps = 0;
            if (!player_advance(hh->player, dt, keys, !fast && a->audio_on ? sfx_handheld : NULL)) {
                handheld_pause(a);
                break;
            }
            if (a->audio_on && sfx_handheld_failed()) {
                a->audio_on = false;
                sfx_close();
                handheld_notice(a, audio_fault);
            }
        }
        return;
    }
    if (a->scr == SCR_HANDHELD_PAUSE) return;
    if (a->scr==SCR_CREDITS) {
        a->credits_time+=dt;
        if (a->credits_time>=SV_CREDITS_SECONDS) skip_credits(a);
        return;
    }
    if (a->scr==SCR_OVER && circuit_won(a) && a->now-a->scr_t0>=3.8) {
        credits(a);
        return;
    }
    a->shake = fmaxf(0, a->shake - (float)dt * 2.8f);
    a->kick = fmaxf(0, a->kick - (float)dt * 3.0f);
    // selection spring (Peace Out's k 230 / damping 22 feel, scaled)
    float target = (float)a->sel;
    if (a->reduced) { a->sel_anim=target; a->sel_vel=0; }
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
    if (a->scr == SCR_LAUNCH) {
        pages_tick(&a->pages, dt, a->now, a->reduced);
        update_count(a);
        if (pages_offset(&a->pages,a->reduced)<1) previews_tick(a, a->reduced?0:ticks);
    }
    if (a->scr == SCR_PLAY && a->game) {
        game_ticks(a, ticks, demo || a->attract);
        if (GAMES[a->cur]->over_now(a->game)) {
            if (a->attract) { start_game(a, a->cur); return; }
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
    if (scr == SCR_HANDHELD) { if (action == ACT_B || action == ACT_PAUSE) handheld_pause(a); return; }
    if (scr == SCR_HANDHELD_PAUSE) { handheld_menu(a, action); return; }
    if (scr == SCR_CARTRIDGES) {
        Shelf *s=&a->shelf;
        if (s->stage==CART_ERROR && s->retry && action==ACT_A) {
            cartridge_play(s);
        } else if (action==ACT_B) {
            if (s->stage==CART_ERROR && s->retry) {
                s->stage=CART_BROWSE;
                s->retry=false;
                s->requested[0]=0;
                return;
            }
            bool busy = s->stage != CART_BROWSE && s->stage != CART_ERROR;
            a->ready_games=s->count;
            a->saved_game=s->saved;
            a->counted=s->listed;
            cartridge_close(s);
            if (busy) { open_shelf(a); return; }
            a->pages.changed=a->now;
            go(a,SCR_LAUNCH);
        } else if (s->stage==CART_BROWSE && s->count) {
            if (action==ACT_A) cartridge_play(s);
            int delta=action==ACT_LEFT?-1:action==ACT_RIGHT?1:action==ACT_UP?-3:action==ACT_DOWN?3:0;
            s->selected=(int)clampf(s->selected+delta,0,s->count-1);
        }
        return;
    }
    if (scr == SCR_LAUNCH) {
        a->preview_until=a->now+1;
        if (a->pages.target) {
            if (action==ACT_LEFT) {
                a->sel=NGAMES-1;
                pages_select(&a->pages,0,a->now);
                sfx(a,SFX_MOVE);
            } else if (action==ACT_A) {
                sfx(a,SFX_SELECT);
                open_shelf(a);
            } else if (action==ACT_B) a->quit_t0=a->now;
            return;
        }
        if (action==ACT_RIGHT && a->sel==NGAMES-1) {
            pages_select(&a->pages,1,a->now);
            sfx(a,SFX_MOVE);
        }
        else if (action == ACT_LEFT && a->sel > 0) { a->sel--; sfx(a, SFX_MOVE); }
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
        if (GAMES[a->cur] == &GAME_SURVIVORS) {
            memset(a->pressed, 0, sizeof a->pressed);
            a->click = false;
        }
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
        if (circuit_won(a)) {
            if (action==ACT_A || action==ACT_B) credits(a);
            return;
        }
        if (action == ACT_UP || action == ACT_DOWN) { a->menu_sel ^= 1; sfx(a, SFX_MOVE); }
        else if (action == ACT_A) { sfx(a, SFX_SELECT); channel(a, a->menu_sel == 0 ? 100 + a->cur : SCR_LAUNCH); }
        else if (action == ACT_B) channel(a, SCR_LAUNCH);
        return;
    }
    if (scr == SCR_SETTINGS) {
        int count = settings_count(a);
        if (action == ACT_UP) { a->menu_sel = (a->menu_sel + count - 1) % count; sfx(a, SFX_MOVE); }
        else if (action == ACT_DOWN) { a->menu_sel = (a->menu_sel + 1) % count; sfx(a, SFX_MOVE); }
        else if (action == ACT_LEFT || action == ACT_RIGHT) settings_change(a, a->menu_sel, action == ACT_LEFT ? -1 : 1);
        else if (action == ACT_A) {
            if (a->menu_sel == count-2) { go(a, SCR_KEYS); }
            else if (a->menu_sel == count-1) go(a, a->back_scr);
            else settings_change(a, a->menu_sel, 1);
        } else if (action == ACT_B) { go(a, a->back_scr); sfx(a, SFX_BACK); }
        return;
    }
    if (scr == SCR_KEYS && a->hh.player) { controls_act(a, action); return; }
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
            } else { go(a, SCR_SETTINGS); a->menu_sel = settings_count(a)-2; }
        } else if (action == ACT_B) { go(a, SCR_SETTINGS); a->menu_sel = settings_count(a)-2; }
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

static void cartridge_command(App *a, int binding) {
    switch (binding) {
    case CART_SAVE: case CART_LOAD: handheld_quick(a,binding==CART_LOAD); break;
    case CART_PAUSE: act(a,ACT_PAUSE); break;
    case CART_MUTE:
        settings_change(a,CART_SOUND_ROW,1);
        handheld_notice(a, cartridge_audio_error(a) ? audio_fault :
                        a->audio_unsaved ? "Sound changed for now. Couldn’t save the setting." :
                        a->audio_on ? "Cartridge sound on" : "Cartridge sound off");
        break;
    }
}

// A modifier is also a shortcut prefix. Wait for a lone release so typing
// AltGr characters or using a Ctrl combination cannot replace a save or load one.
static SDL_Keymod modifier_for(SDL_Keycode k) {
    switch (k) {
    case SDLK_RALT: return SDL_KMOD_RALT | SDL_KMOD_MODE;
    case SDLK_LALT: return SDL_KMOD_LALT;
    case SDLK_RCTRL: return SDL_KMOD_RCTRL;
    case SDLK_LCTRL: return SDL_KMOD_LCTRL;
    case SDLK_RSHIFT: return SDL_KMOD_RSHIFT;
    case SDLK_LSHIFT: return SDL_KMOD_LSHIFT;
    case SDLK_RGUI: return SDL_KMOD_RGUI;
    case SDLK_LGUI: return SDL_KMOD_LGUI;
    default: return 0;
    }
}

static bool cartridge_key(App *a, SDL_KeyboardEvent *e, SDL_Keycode k, int menu_action) {
    if (e->repeat || !a->focused) return true;
    bool playing = a->scr == SCR_HANDHELD;
    int code = cart_action(&a->set,false,k);
    bool alone = true;
    if (e->down) {
        for (int i=0;i<SDL_SCANCODE_COUNT;i++) if (a->cart_down[i]) { alone=false; break; }
        a->controls_pad=false;
    }
    if ((unsigned)e->scancode<SDL_SCANCODE_COUNT) a->cart_down[e->scancode]=e->down;
    // Keep menu navigation available even if the player assigned Enter or an arrow.
    if (!playing && (k==SDLK_ESCAPE || k==SDLK_RETURN || k==SDLK_KP_ENTER ||
                     k==SDLK_UP || k==SDLK_DOWN || k==SDLK_LEFT || k==SDLK_RIGHT ||
                     (menu_action>=0 && menu_action!=ACT_PAUSE))) return false;
    if (code == CART_SAVE || code == CART_LOAD || code == CART_MUTE || code == CART_PAUSE) {
        SDL_Keymod self=modifier_for(k);
        SDL_Keymod mods=e->mod & (SDL_KMOD_ALT|SDL_KMOD_CTRL|SDL_KMOD_SHIFT|SDL_KMOD_GUI|SDL_KMOD_MODE);
        if (code == CART_PAUSE && k == SDLK_ESCAPE) {
            if (e->down) cartridge_command(a,code);
        } else if (self) {
            if (e->down && alone && !(mods & ~self)) a->quick_tap=k;
            if (!e->down && a->quick_tap==k) {
                a->quick_tap=0;
                if (!(mods & ~self)) cartridge_command(a,code);
            }
        } else if (e->down && !mods) cartridge_command(a,code);
        return true;
    }
    if (playing) handheld_key(&a->hh.input,e,code);
    return playing;
}

static void on_key(App *a, SDL_KeyboardEvent *e) {
    if (e->down) a->pad_played = 0;
    if (a->scr==SCR_CREDITS) {
        if (e->down && !e->repeat) skip_credits(a);
        return;
    }
    SDL_Keycode k = e->key;
    if (a->hh.player) {
        if (e->scancode==SDL_SCANCODE_RALT) k=SDLK_RALT;
        if (e->scancode==SDL_SCANCODE_RCTRL) k=SDLK_RCTRL;
        if (e->down && k!=a->quick_tap) a->quick_tap=0;
        if (a->scr==SCR_KEYS) {
            if (e->repeat || !e->down || !a->focused) return;
            if (a->keys_capture) {
                if (k==SDLK_ESCAPE) controls_act(a,ACT_B);
                else if (!a->controls_pad) controls_bind(a,(int)k);
                return;
            }
            if (k==SDLK_TAB) { controls_device(a,!a->controls_pad); return; }
            if (k==SDLK_DELETE && a->menu_sel<CART_COUNT) { controls_bind(a,-1); return; }
        }
    }
    if (e->down && !e->repeat && k == SDLK_F11) {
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
    if ((a->scr == SCR_HANDHELD || a->scr == SCR_HANDHELD_PAUSE) && cartridge_key(a,e,k,action)) return;
    if (e->repeat && a->scr == SCR_PLAY) return;
    bool menu = a->scr != SCR_PLAY ||
        (a->game && GAMES[a->cur] == &GAME_SURVIVORS && GAME_SURVIVORS.paused_by_game(a->game));
    if (a->scr==SCR_PLAY && a->game && GAMES[a->cur]==&GAME_SURVIVORS &&
        action<0 && k==SDLK_M && e->down) {
        settings_change(a,SURVIVORS_SOUND_ROW,1);
        return;
    }
    if (menu && (action < 0 || a->hh.player)) {   // cartridge menus keep a fixed way out
        if (k == SDLK_UP) action = ACT_UP;
        else if (k == SDLK_DOWN) action = ACT_DOWN;
        else if (k == SDLK_LEFT) action = ACT_LEFT;
        else if (k == SDLK_RIGHT) action = ACT_RIGHT;
        else if (k == SDLK_RETURN || k == SDLK_KP_ENTER) action = ACT_A;
        else if (k == SDLK_ESCAPE) action = ACT_B;
    }
    if (a->scr == SCR_PLAY && action < 0 && k == SDLK_ESCAPE) action = ACT_PAUSE;
    if (e->down && a->scr==SCR_CARTRIDGES && a->shelf.stage==CART_BROWSE) {
        // Holding Enter to open the shelf must never authorize a download.
        if (action==ACT_A && e->repeat) return;
        if (k==SDLK_R) { if (!e->repeat) cartridge_scan(&a->shelf); return; }
        if (k==SDLK_PAGEDOWN || k==SDLK_PAGEUP) {
            int page=a->shelf.selected/6 + (k==SDLK_PAGEDOWN ? 1 : -1);
            if (page>=0 && page*6<a->shelf.count) a->shelf.selected=page*6;
            return;
        }
    }
    if (e->down && a->scr == SCR_LAUNCH) {
        if (k==SDLK_C) { open_shelf(a); return; }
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
    if (a->hh.player && !a->focused) return;
    if (down) { a->quick_tap=0; a->pad_played=slot+1; }
    if (a->hh.player && a->scr==SCR_KEYS) {
        if (a->keys_capture) {
            if (down && a->controls_pad) controls_bind(a,button);
            else if (down && button==SDL_GAMEPAD_BUTTON_EAST) controls_act(a,ACT_B);
            return;
        }
        if (down && (button==SDL_GAMEPAD_BUTTON_LEFT_SHOULDER || button==SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER)) {
            controls_device(a,button==SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER);
            return;
        }
        if (down && button==SDL_GAMEPAD_BUTTON_BACK && a->menu_sel<CART_COUNT) { controls_bind(a,-1); return; }
    }
    if (a->scr == SCR_HANDHELD) {
        int code=cart_action(&a->set,true,button);
        if (down) a->controls_pad=true;
        handheld_button(&a->hh.input, slot, button, down, code);
        if (down) cartridge_command(a,code);
        return;
    }
    if (a->scr == SCR_HANDHELD_PAUSE && button==SDL_GAMEPAD_BUTTON_NORTH) {
        if (down) act(a,ACT_PAUSE);
        return;
    }
    if (a->scr==SCR_CREDITS) { if (down) skip_credits(a); return; }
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
    case SDL_GAMEPAD_BUTTON_NORTH:
        if (down && a->scr==SCR_LAUNCH) open_shelf(a);
        return;
    case SDL_GAMEPAD_BUTTON_BACK:
        if (down && a->scr == SCR_LAUNCH) { a->back_scr = SCR_LAUNCH; go(a, SCR_SETTINGS); }
        return;
    }
    if (a->scr == SCR_LAUNCH && action == ACT_PAUSE) action = ACT_A;
    if (action < 0) return;
    pad_dir(a, slot, action, down);
}

static void on_pad_axis(App *a, int slot, int axis, float v) {
    if (a->hh.player && !a->focused) return;
    if (a->scr==SCR_KEYS && a->hh.player && a->keys_capture) {
        int code=cart_axis_code(axis,v);
        if (a->controls_pad && code>=0) controls_bind(a,code);
        return;
    }
    if (a->scr == SCR_HANDHELD) {
        int action=handheld_axis(&a->hh.input,slot,axis,v,&a->set);
        if (cart_axis_code(axis,v)>=0) { a->controls_pad=true; a->quick_tap=0; }
        cartridge_command(a,action);
        return;
    }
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
        if (d >= 0) { a->pad_played = slot+1; pad_dir(a, slot, d, true); }
        a->padlast[slot] = d + 1;
    }
}

static int pad_slot(App *a, SDL_JoystickID id) {
    for (int i = 0; i < 2; i++)
        if (a->pads[i] && SDL_GetGamepadID(a->pads[i]) == id) return i;
    return 0;
}

static void on_mouse(App *a, float x, float y, bool click) {
    if (a->scr==SCR_CREDITS) { if (click) skip_credits(a); return; }
    a->mouse_x = x;
    a->mouse_y = y;
    a->mouse_moved = true;
    if (click) { a->click = true; a->quick_tap = 0; }
    float u = U(a), W = (float)gfx_w(a->g), H = (float)gfx_h(a->g);
    if (a->scr == SCR_HANDHELD) { if (click) handheld_pause(a); return; }
    if (a->scr == SCR_HANDHELD_PAUSE) {
        int r = row_at(a, HH_ROWS, W/2, H/2-33*u, 720*u, true);
        if (r >= 0) { a->menu_sel = r; if (click) act(a, ACT_A); }
        return;
    }
    if (a->scr==SCR_CARTRIDGES) {
        int idx=shelf_hit(&a->shelf,x/u,y/u);
        if(idx>=0) {
            a->shelf.selected=idx;
            if(click)cartridge_play(&a->shelf);
        } else if(click && a->shelf.stage==CART_BROWSE && a->shelf.count>6 &&
                  x>=1190*u && x<=1500*u && y>=140*u && y<=198*u) {
            int pages=(a->shelf.count+5)/6;
            a->shelf.selected=((a->shelf.selected/6+1)%pages)*6;
        } else if(click && x>=1250*u && x<=1500*u && y>=48*u && y<=98*u) cartridge_scan(&a->shelf);
        return;
    }
    if (a->scr == SCR_LAUNCH) {
        if (click && fabsf(y-dots_y(a))<=19*u && fabsf(x-W/2)<=38*u) {
            pages_select(&a->pages,x>W/2,a->now);
            return;
        }
        if (click && fabsf(y-H/2-40*u)<=54*u &&
            (a->pages.target ? x<55*u : x>W-55*u)) {
            pages_select(&a->pages,!a->pages.target,a->now);
            return;
        }
        if (a->pages.target) {
            float cx,cy,cw,ch;
            card_geom(a,NGAMES,&cx,&cy,&cw,&ch);
            if (click && x>=cx && x<=cx+cw && y>=cy && y<=cy+ch) act(a,ACT_A);
            return;
        }
        if (a->pages.position>0 && !click) return;
        for (int i = 0; i < NGAMES; i++) {
            float cx, cy, cw, ch;
            card_geom(a, i, &cx, &cy, &cw, &ch);
            if (x >= cx && x <= cx + cw && y >= cy && y <= cy + ch) {
                if (a->sel != i) { a->sel = i; a->preview_until=a->now+1; sfx(a, SFX_MOVE); }
                if (click) act(a, ACT_A);
            }
        }
    } else if (a->scr == SCR_SETTINGS) {
        int r = row_at(a, settings_count(a), W / 2, H / 2, 640 * u, true);
        if (click && a->hh.player && r == CART_VOLUME_ROW) {
            a->menu_sel = r;
            settings_change(a,r,x<W/2+140*u?-1:1);
            return;
        }
        if (r >= 0) { a->menu_sel = r; if (click) act(a, ACT_A); }
    } else if (a->scr == SCR_KEYS && a->hh.player) {
        controls_pointer(a, x, y, click);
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
        if (circuit_won(a)) { if (click && a->now-a->scr_t0>=.35) credits(a); return; }
        float extra = GAMES[a->cur] == &GAME_SURVIVORS ? 70*u : 0;
        float w = 560 * u, h = 420 * u + extra, oy = H / 2 - h / 2;
        for (int i = 0; i < 2; i++) {
            float ry = oy + extra + 240 * u + i * 52 * u;
            if (y >= ry && y <= ry + 42 * u && x >= W / 2 - w / 2 + 70 * u && x <= W / 2 + w / 2 - 70 * u) {
                a->menu_sel = i;
                if (click) act(a, ACT_A);
            }
        }
    }
}

// A press belongs to the launcher until release. Dragging across a card must
// never start it. Native touch uses the centroid, mouse drags use the pointer.
static void launcher_touch(App *a, const SDL_TouchFingerEvent *e) {
    Pages *p=&a->pages;
    double t=e->timestamp/1e9;
    int index=0;
    while (index<a->nfingers && a->fingers[index]!=e->fingerID) index++;
    if (e->type==SDL_EVENT_FINGER_DOWN) {
        if (a->nfingers==2 || index!=a->nfingers) return;
        a->fingers[index]=e->fingerID;
        a->finger_x[index]=e->x;
        a->nfingers++;
        if (index==0) pages_begin(p,e->x,t);
        else {
            p->anchor=(a->finger_x[0]+a->finger_x[1])*.5f;
            p->dragged=true;
        }
    } else if (index<a->nfingers) {
        if (e->type==SDL_EVENT_FINGER_MOTION) {
            a->finger_x[index]=e->x;
            float x=a->nfingers==2 ? (a->finger_x[0]+a->finger_x[1])*.5f : e->x;
            pages_drag(p,x,t);
        } else if (e->type==SDL_EVENT_FINGER_CANCELED) {
            a->nfingers=0;
            pages_select(p,p->target,t);
        } else {
            bool click=pages_release(p,t,a->reduced);
            a->nfingers=0;
            if (click) on_mouse(a,e->x*gfx_w(a->g),e->y*gfx_h(a->g),true);
        }
    }
}

static void pointer_event(App *a, const SDL_Event *e) {
    bool motion=e->type==SDL_EVENT_MOUSE_MOTION, down=e->type==SDL_EVENT_MOUSE_BUTTON_DOWN;
    float scale=SDL_GetWindowPixelDensity(a->win);
    float x=(motion?e->motion.x:e->button.x)*scale, y=(motion?e->motion.y:e->button.y)*scale;
    if (!motion && e->button.button!=SDL_BUTTON_LEFT) {
        if (down && e->button.button==SDL_BUTTON_RIGHT) {
            press(a,ACT_B,true);
            press(a,ACT_B,false);
        }
        return;
    }
    if (a->scr!=SCR_LAUNCH) {
        if (down || motion) on_mouse(a,x,y,down);
        return;
    }
    if ((motion?e->motion.which:e->button.which)==SDL_TOUCH_MOUSEID || a->nfingers) return;
    Pages *p=&a->pages;
    double now=e->common.timestamp/1e9;
    float norm=x/fmaxf(1,gfx_w(a->g));
    if (down) pages_begin(p,norm,now);
    else if (motion && p->held && !p->wheel) pages_drag(p,norm,now);
    else if (motion && !p->held) on_mouse(a,x,y,false);
    else if (!motion && !p->wheel && p->held) {
        if (norm!=p->anchor) pages_drag(p,norm,now);
        if (pages_release(p,now,a->reduced)) on_mouse(a,x,y,true);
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
    bool calm=a->game && GAMES[a->cur]==&GAME_SURVIVORS && a->scr!=SCR_LAUNCH &&
              (a->reduced || a->bailed || !a->set.shake);
    gfx_begin(a->g, pw, ph, dens, calm ? 0 : a->now);
    if (a->scr == SCR_HANDHELD || a->scr == SCR_HANDHELD_PAUSE) { handheld_draw(a); return; }
    if (a->scr==SCR_CARTRIDGES) {
        shelf_draw(a->g,&a->shelf,make_post(a));
        return;
    }
    if (a->scr==SCR_CREDITS) {
        sv_credits(a->g,(float)a->credits_time,calm);
        gfx_finish(a->g,&(Post){.open=1, .vignette=.24f});
        return;
    }
    draw_scene(a);
    Post p = make_post(a);
    gfx_finish(a->g, &p);
    if (p.close < 0.3f && p.open > 0.6f) {
        draw_hud(a);
        if (a->scr==SCR_LAUNCH && a->reduced) {
            float fade=pages_fade(&a->pages,true);
            if (fade>0) gfx_box(a->g,0,0,pw,ph,0,col_a(a->pal.bg,fade),col(0,0,0,0),0,0);
        }
        gfx_flush(a->g);
    }
}

// ------------------------------------------------------------------------------------------- main
static void usage(void) {
    printf("BrOS Arcade %s\n\n"
           "  hyprbro-arcade                 the launcher\n"
           "  hyprbro-arcade GAME [--mode M]  straight into a game (grind | night | shatter | skate | survivors)\n"
           "  hyprbro-arcade --list           the games and their modes\n"
           "  hyprbro-arcade --cartridges     open the handheld shelf\n"
           "  hyprbro-arcade survivors --attract [--seed N]  silent, self-playing window (Esc closes)\n"
           "  hyprbro-arcade --follow                        Studio's Arcade page: the setting named on stdin, played\n"
           "  hyprbro-arcade --fullscreen\n"
           "  hyprbro-arcade --greet          open with a hello (\"bro you got any games on your phone\")\n"
           "  hyprbro-arcade --icon NAME SIZE OUT.png   render an app glyph (arcade grind night shatter skate survivors cartridges)\n"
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
    if (!SDL_Init(SDL_INIT_VIDEO | (headless || a->attract ? 0 : SDL_INIT_GAMEPAD))) {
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

// Studio's Arcade page (studio/ui/Guest.qml) writes {"show": KEY, "value": VALUE} lines on stdin. The newest counts, and
// the end of them is the end of the page. The game that shows the setting best plays itself with it.
static bool follow(App *a) {
    static char in[2048];
    static size_t len;
    ssize_t n = read(STDIN_FILENO, in + len, sizeof in - 1 - len);
    if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) return false;
    if (n < 0) return true;
    len += (size_t)n;
    in[len] = 0;
    char *line = in, *end, was[sizeof a->show];
    bool heard = false;
    SDL_strlcpy(was, a->show, sizeof was);
    for (; (end = strchr(line, '\n')); line = end + 1) {
        *end = 0;
        json_object *said = json_tokener_parse(line), *k, *v;
        if (said && json_object_object_get_ex(said, "show", &k) && json_object_object_get_ex(said, "value", &v)) {
            SDL_strlcpy(a->show, json_object_get_string(k), sizeof a->show);
            SDL_strlcpy(a->value, v ? json_object_get_string(v) : "", sizeof a->value);
            heard = true;
        }
        json_object_put(said);
    }
    len = strlen(line);
    memmove(in, line, len + 1);
    if (len == sizeof in - 1) len = 0;
    if (!heard) return true;
    reload_env(a);
    bool grind = !strcmp(a->show, "arcade.grind.mode") || !strcmp(a->show, "arcade.shake");
    int game = find_game(grind ? "grind" : !strcmp(a->show, "arcade.numbers") ? "survivors" : "shatter");
    int mode = grind && !strcmp(a->show, "arcade.grind.mode") ? a->set.grind_mode : 0;
    if (!a->game || a->cur != game || a->mode[game] != mode || (grind && strcmp(was, a->show))) {
        a->mode[game] = mode;
        a->shake = a->kick = 0;
        start_game(a, game);
    }
    return true;
}

// One real window iteration, also used by the offscreen playback test.
static bool app_frame(App *a, double *last, bool demo, bool stats) {
    SDL_Event e;
    // SDL holds off the screensaver, the lock and sleep from its first window on. Only a game being played should.
    if (a->focused && a->visible && (a->scr == SCR_PLAY || a->scr == SCR_HANDHELD)) SDL_DisableScreenSaver();
    else SDL_EnableScreenSaver();
    bool idle = (!a->focused && !a->attract) || !a->visible;
    bool got;
    bool settled = a->scr==SCR_LAUNCH && a->chan_t0<0 && a->quit_t0<=0 &&
        !a->pages.held && a->pages.position==a->pages.target &&
        a->now-a->scr_t0>(a->reduced?.7:2.5) && a->now>=a->preview_until &&
        a->now-a->pages.changed>(a->reduced?.16:1.7) && (!a->greet || a->now-a->app_t0>3.8);
    bool sleeping = a->scr == SCR_HANDHELD_PAUSE || settled ||
        (a->hh.player && (a->scr == SCR_KEYS || a->scr == SCR_SETTINGS) && a->now-a->scr_t0>.6);
    if (idle) got = SDL_WaitEvent(&e);
    else if (sleeping) {
        // A settings reload can arrive by signal. Sleep through idle time without redrawing.
        got = SDL_WaitEventTimeout(&e, a->counting?80:500);
        if (!got && !g_sigusr1) {
            if (!a->counting) return false;
            int count=a->ready_games;
            bool known=a->counted;
            update_count(a);
            if (count==a->ready_games && known==a->counted) return false;
        }
        a->now=SDL_GetTicksNS()/1e9;
    } else if (a->scr == SCR_HANDHELD) {
        double delay = player_until_frame(a->hh.player) - (SDL_GetTicksNS() / 1e9 - *last);
        got = delay > 0 ? SDL_WaitEventTimeout(&e, (int)ceil(delay * 1000)) : SDL_PollEvent(&e);
    } else got = SDL_PollEvent(&e);
    while (got) {
        // An exhibit can be watched alongside another focused app.
        if (a->attract && e.type != SDL_EVENT_QUIT &&
            (e.type < SDL_EVENT_WINDOW_FIRST || e.type > SDL_EVENT_WINDOW_LAST)) {
            if (e.type == SDL_EVENT_KEY_DOWN && e.key.key == SDLK_ESCAPE) {
                a->running = false;
                return false;
            }
            got = SDL_PollEvent(&e);
            continue;
        }
        switch (e.type) {
        case SDL_EVENT_DROP_FILE:
            if (a->scr==SCR_CARTRIDGES) cartridge_drop(&a->shelf,e.drop.data);
            break;
        case SDL_EVENT_QUIT:
            if (a->hh.player && !a->hh.warned && !handheld_flush(a)) {
                handheld_pause(a);
                go(a, SCR_HANDHELD_PAUSE);
                handheld_notice(a, "Couldn’t save. Free some space, or close again to quit without saving.");
                a->hh.warned = true;
                break;
            }
            a->running = false;
            return false;
        case SDL_EVENT_KEY_DOWN:
        case SDL_EVENT_KEY_UP: on_key(a, &e.key); break;
        case SDL_EVENT_MOUSE_MOTION:
        case SDL_EVENT_MOUSE_BUTTON_DOWN:
        case SDL_EVENT_MOUSE_BUTTON_UP:
            pointer_event(a,&e);
            break;
        case SDL_EVENT_MOUSE_WHEEL:
            if (a->scr==SCR_LAUNCH && fabsf(e.wheel.x)>fabsf(e.wheel.y) && !a->nfingers &&
                (!a->pages.held || a->pages.wheel)) {
                // Desktop touchpads deliver fractional horizontal scroll steps.
                int width=0;
                SDL_GetWindowSize(a->win,&width,NULL);
                float x=e.wheel.direction==SDL_MOUSEWHEEL_FLIPPED ? -e.wheel.x : e.wheel.x;
                pages_scroll(&a->pages,x*40/fmaxf(width,1),e.wheel.timestamp/1e9);
            }
            break;
        case SDL_EVENT_FINGER_DOWN:
        case SDL_EVENT_FINGER_MOTION:
        case SDL_EVENT_FINGER_UP:
        case SDL_EVENT_FINGER_CANCELED:
            if (a->scr==SCR_LAUNCH && e.tfinger.touchID!=SDL_MOUSE_TOUCHID)
                launcher_touch(a,&e.tfinger);
            break;
        case SDL_EVENT_WINDOW_FOCUS_LOST:
            a->swap_pending = false;
            a->controls_note[0] = 0;
            a->nfingers=0;
            pages_select(&a->pages,a->pages.target,a->now);
            a->focused = false;
            a->quick_tap = 0;
            a->keys_capture = a->reset_pending = false;
            memset(a->cart_down,0,sizeof a->cart_down);
            memset(a->padxy, 0, sizeof a->padxy);
            memset(a->padlast, 0, sizeof a->padlast);
            if (a->scr == SCR_PLAY && !a->attract) go(a, SCR_PAUSE);
            handheld_pause(a);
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
            a->swap_pending = false;
            a->controls_note[0] = 0;
            a->visible = false;
            a->quick_tap = 0;
            a->keys_capture = a->reset_pending = false;
            if (a->scr == SCR_PLAY && !a->attract) go(a, SCR_PAUSE);
            handheld_pause(a);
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
                if (a->pads[i] && SDL_GetGamepadID(a->pads[i]) == e.gdevice.which) { SDL_CloseGamepad(a->pads[i]); a->pads[i] = NULL;
                    a->padxy[i][0] = a->padxy[i][1] = 0;
                    handheld_unplug(&a->hh.input,i);
                    a->keys_capture=false;
                    a->swap_pending=false;
                    a->controls_note[0]=0;
                    handheld_pause(a);
                    if (a->padlast[i]) pad_dir(a, i, a->padlast[i]-1, false);
                    a->padlast[i] = 0;
                    // A dead battery must not cost the run it was steering.
                    if (a->scr == SCR_PLAY && !a->attract && (a->pad_played == i+1 || pad2_active(a))) go(a, SCR_PAUSE); }
            break;
        case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
        case SDL_EVENT_GAMEPAD_BUTTON_UP: on_pad_button(a, pad_slot(a, e.gbutton.which), e.gbutton.button, e.gbutton.down); break;
        case SDL_EVENT_GAMEPAD_AXIS_MOTION: on_pad_axis(a, pad_slot(a, e.gaxis.which), e.gaxis.axis, e.gaxis.value / 32767.0f); break;
        default: break;
        }
        got = SDL_PollEvent(&e);
    }
    if (g_sigusr1) { g_sigusr1 = 0; reload_env(a); }
    double now = SDL_GetTicksNS() / 1e9;
    double dt = now - *last;
    *last = now;
    if (sleeping || idle) dt = 0;
    if (dt > 0.1) dt = 0.1;
    const Survivors *playing=a->focused && a->visible && a->audio_on &&
        a->scr==SCR_PLAY && GAMES[a->cur]==&GAME_SURVIVORS ? a->game : NULL;
    sfx_music(playing?(int)playing->world:-1,playing?playing->wave:0,a->set.music);
    if ((!a->focused && !a->attract) || !a->visible) {
        // nothing moves while you're away: no ticks, no frames
        if (a->quit_t0 <= 0) { a->now = now; return false; }
    }
    a->now = now;
    if (a->scr == SCR_PLAY && GAMES[a->cur] == &GAME_SURVIVORS) sv_budget(&a->budget, dt);
    else a->budget = (SvBudget){0};
    update(a, dt, demo);
    render(a);
    Uint64 drawn = SDL_GetTicksNS();
    SDL_GL_SwapWindow(a->win);
    // A page at rest takes no pictures. Look again now and then, or when it asks for something.
    if (a->follow && SDL_GetTicksNS() - drawn > 45 * SDL_NS_PER_MS)
        poll(&(struct pollfd){STDIN_FILENO, POLLIN, 0}, 1, 600);
    return true;
}

static void app_close(App *a) {
    cartridge_close(&a->shelf);
    player_close(a->hh.player);
    for (int i = 0; i < NGAMES; i++)
        if (a->pv[i].st) GAMES[i]->destroy(a->pv[i].st);
    if (a->game) GAMES[a->cur]->destroy(a->game);
    sfx_close();
    gfx_destroy(a->g);
    SDL_GL_DestroyContext(a->gl);
    SDL_DestroyWindow(a->win);
    SDL_Quit();
}

int main(int argc, char **argv) {
    App A = {0}, *a = &A;
    a->chan_t0 = -1;
    a->chan_target = -1;
    const char *render_dir = NULL, *scene = NULL, *direct = NULL, *mode_s = NULL;
    int frames = 60, rw = 1600, rh = 900;
    float fps = 30, warm = 3.0f;
    uint64_t seed = 7;
    bool fullscreen = false, greet = false;
    bool cartridges = false;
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
                   "\"volume\":%d,\"music\":%d,\"survivors\":{\"sound\":%s},\"cartridges\":{\"sound\":%s,\"volume\":%d},"
                   "\"numbers\":%s,\"shake\":\"%s\",\"fullscreen\":\"%s\",\"grind\":{\"mode\":\"%s\"}}}\n",
                   prefs.follow_deck ? "deck" : "classic", crt[prefs.crt],
                   prefs.sound ? "true" : "false", prefs.volume, prefs.music, prefs.survivors_sound ? "true" : "false",
                   prefs.cartridges_sound ? "true" : "false", prefs.cartridges_volume, prefs.numbers ? "true" : "false", prefs.shake ? "on" : "off",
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
        else if (!strcmp(s, "--attract")) a->attract = true;
        else if (!strcmp(s, "--follow")) a->follow = true;
        else if (!strcmp(s, "--cartridges")) cartridges = true;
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
    if (!scene) scene = direct_idx >= 0 ? GAMES[direct_idx]->id : "launcher";
    if (bench > 0 && !render_dir) render_dir = "/dev/null";
    a->headless = render_dir != NULL || icon_name != NULL;
    a->greet = greet;
    // `--render DIR` with `--attract` draws the exhibit offscreen, as a film still or a test sees it.
    if (a->attract && (direct_idx < 0 || GAMES[direct_idx] != &GAME_SURVIVORS ||
                       icon_name || fullscreen || cartridges)) {
        fprintf(stderr, "arcade: try hyprbro-arcade survivors --attract [--seed N]\n");
        return 2;
    }
    if (a->follow) {
        fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
        a->attract = true;
        if (direct_idx < 0) direct_idx = find_game("shatter");
    }
    a->attract_seed = seed;
    if (a->headless || a->attract) store_set_readonly(true);
    settings_load(&a->set);
    if (a->attract) a->set.fullscreen = false;
    a->discoveries=store_fusions();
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

    signal(SIGUSR1, on_usr1);
    a->focused = a->visible = true;
    a->back_scr = SCR_LAUNCH;

    if (icon_name) {
        bool ok = icon_size >= 16 && icon_size <= 1024 && icon_render(a->g, icon_name, icon_size, icon_out);
        if (!ok) fprintf(stderr, "arcade: icon %s failed (names: arcade grind night shatter skate survivors cartridges)\n", icon_name);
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
        if (!strcmp(sc,"upgrade")) what="survivors";
        else if (!strcmp(sc, "pause") || !strcmp(sc, "over")) what = arg ? arg : "grind";
        else if (arg && find_game(sc) >= 0) { gi = find_game(sc); int m = find_mode(gi, arg); if (m >= 0) a->mode[gi] = m; }
        if (!strcmp(sc,"launcher") && arg && !strcmp(arg,"cartridges")) {
            a->pages=(Pages){.target=1,.position=1,.changed=a->scr_t0};
            a->counted=true;
        } else if (!strcmp(sc, "lab")) a->scr = 99;
        else if (!strcmp(sc, "cartridges") && !arg) a->scr = SCR_CARTRIDGES;
        else if (strcmp(what, "launcher") && strcmp(what, "settings") && strcmp(what, "scores") && strcmp(what, "keys")) {
            gi = find_game(what);
            if (gi < 0) { fprintf(stderr, "arcade: unknown scene %s\n", scene); return 2; }
            start_game(a, gi);
            srand((unsigned)seed);
            if (!a->attract) {
                GAMES[gi]->destroy(a->game);
                a->game = GAMES[gi]->create(seed, a->mode[gi]);
            }
            if (GAMES[gi] == &GAME_SURVIVORS) {
                fprintf(stderr, "survivors material=%d\n", gfx_pet_style(a->g));
                fprintf(stderr, "survivors head=%s reduced=%d\n", sv_ids[((Survivors *)a->game)->head], dctx(a, false).reduce_motion);
            }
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
        if (!strcmp(sc,"upgrade")) {
            // Let the pilot earn a real level, then release the controls.
            for (int k=0;k<SV_DURATION && !((Survivors *)a->game)->picking;k++) {
                a->now+=1.0/120;
                update(a,1.0/120,true);
            }
            demo=false;
        }
        if (!strcmp(sc, "pause")) { a->scr = SCR_PAUSE; a->scr_t0 = a->now - 2; }
        if (!strcmp(sc, "over") && a->scr != SCR_OVER && GAMES[gi]->two_player && a->mode[gi] == 0) {
            a->mode[gi] = 1;   // nobody steering in a 2-player match only ever draws: let the CPU take player 2
            GAMES[gi]->destroy(a->game);
            a->game = GAMES[gi]->create(seed, a->mode[gi]);
        }
        if (!strcmp(sc, "over") && a->scr != SCR_OVER && a->scr != SCR_CREDITS) {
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
        if (!strcmp(render_dir, ":film:")) {
            struct film_frame film = {0};
            // The tube starts closed, hiding the HUD and its first shader
            // compile. Prime it before the cue without advancing game state.
            if (a->scr == SCR_LAUNCH) {
                double start = a->now;
                previews_tick(a, 0);
                a->now = start + 1.5;
                render(a);
                a->now = start;
            }
            if (!film_open(&film, rw, rh)) return 1;
            double film_seconds;
            int tick = 0;
            while (film_time(&film_seconds)) {
                while (tick < (int)(film_seconds * 60)) {
                    a->now += 1./60;
                    update(a, 1./60, demo);
                    if (a->scr == SCR_OVER && strcmp(sc, "over")) start_game(a, gi);
                    tick++;
                }
                render(a);
                glBindFramebuffer(GL_FRAMEBUFFER, 0);
                film_publish(&film, NULL);
            }
            gfx_destroy(a->g);
            SDL_Quit();
            return 0;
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
    else if (cartridges) open_shelf(a);
    double last = a->now;
    bool demo = getenv("ARCADE_DEMO") != NULL;            // tests: the autopilot plays the windowed game
    if (demo) store_set_readonly(true);
    bool stats = getenv("ARCADE_STATS") != NULL;          // tests: fps / GPU ms / size every 5 s on stderr
    double st_t0 = a->now, gpu_acc = 0;
    int st_frames = 0, gpu_n = 0;
    while (a->running) {
        if (a->follow && !follow(a)) break;
        if (!app_frame(a, &last, demo, stats)) continue;
        double now = a->now;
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
    app_close(a);
    return 0;
}
