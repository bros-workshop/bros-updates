// S.K.A.T.E.: two light-ribbons, one arena, five letters. SPDX-License-Identifier: MIT
#include "game.h"
#include "skate_logic.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *LETTERS = "SKATE";

typedef struct {
    Skate s;
    Fx fx;
    float flash[2];
    char over[64];
} SkateView;

static void *create(uint64_t seed, int mode) {
    SkateView *v = calloc(1, sizeof *v);
    skate_init(&v->s, seed, mode);
    fx_init(&v->fx, seed);
    return v;
}
static void destroy(void *p) { free(p); }

// each rider rides its own half of the deck rainbow: warm (player 1) and cool (player 2)
static float hue0(int who) { return who == 0 ? 0.0f : 0.55f; }
static Col rider_col(const Palette *P, int who, float t) { return pal_rainbow(P, hue0(who) + 0.12f + 0.08f * sinf(t)); }

static void tick(void *p, const Input *in, Events *ev) {
    SkateView *v = p;
    int n0 = ev->n;
    Input loc;
    if (in) {
        loc = *in;
        if (v->s.mode == SK_VS_CPU && v->s.phase == SKP_PLAY) loc.turn2 = 1 + skate_autopilot(&v->s, 1, rng_int(&v->s.rng, 100) < SK_CPU_NERVES);
        in = &loc;
    }
    skate_tick(&v->s, in, ev);
    fx_update(&v->fx, GR_DT);
    for (int k = 0; k < 2; k++) v->flash[k] = fmaxf(0, v->flash[k] - GR_DT * 2);
    const Palette *P = &game_pal;
    for (int i = n0; i < ev->n; i++) {
        Event *e = &ev->e[i];
        if (e->type == EV_EAT) {
            Col c = rider_col(P, e->value, v->s.time);
            fx_sparks(&v->fx, e->x, e->y, 16, c, 8.0f, 0.5f);
            fx_ring(&v->fx, e->x, e->y, c, 1.5f, 0.4f);
        } else if (e->type == EV_DIE) {
            const Rider *r = &v->s.r[e->value];
            v->flash[e->value] = 1;
            for (int k = 0; k < r->len; k++) {
                Cell c = skate_seg(r, k);
                fx_sparks(&v->fx, c.x + 0.5f, c.y + 0.5f, k == r->len - 1 ? 28 : 4, pal_rainbow(P, hue0(e->value) + k * 0.02f), 5.0f, 0.9f);
            }
            fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 3.0f, 0.7f);
        }
    }
}

static void autopilot(void *p, Input *in) {
    SkateView *v = p;
    if (v->s.phase != SKP_PLAY) return;
    in->turn = skate_autopilot(&v->s, 0, rng_int(&v->s.rng, 100) < SK_CPU_NERVES);
    in->turn2 = 1 + skate_autopilot(&v->s, 1, rng_int(&v->s.rng, 100) < SK_CPU_NERVES);
}

static void geom(Rect r, float *cell, float *ox, float *oy) {
    *cell = fminf(r.w / (GR_W + 1.2f), r.h / (GR_H + 1.2f));
    *ox = r.x + (r.w - GR_W * *cell) / 2;
    *oy = r.y + (r.h - GR_H * *cell) / 2;
}

static void ribbon(Gfx *G, const Palette *P, const Rider *r, int who, float prog, bool alive, float ox, float oy, float cell, float t, const DrawCtx *dc) {
    float dens = gfx_density(G);
    int len = r->len;
    float pts[GR_MAX + 2][2];
    int np = 0;
    Cell tl = skate_seg(r, 0), lt = r->last_tail;
    if (alive && (lt.x != tl.x || lt.y != tl.y) && abs(lt.x - tl.x) + abs(lt.y - tl.y) == 1) {
        pts[np][0] = lt.x + 0.5f + (tl.x - lt.x) * prog;
        pts[np][1] = lt.y + 0.5f + (tl.y - lt.y) * prog;
        np++;
    }
    for (int i = 0; i < len; i++) {
        Cell c = skate_seg(r, i);
        pts[np][0] = c.x + 0.5f;
        pts[np][1] = c.y + 0.5f;
        np++;
    }
    if (alive) {
        Cell h = skate_head(r);
        pts[np][0] = h.x + 0.5f + DIR_DX[r->dir] * prog;
        pts[np][1] = h.y + 0.5f + DIR_DY[r->dir] * prog;
        np++;
    }
    float scroll = dc->reduce_motion ? 0 : t * 0.25f;
    for (int pass = 0; pass < 4; pass++)
        for (int i = 0; i + 1 < np; i++) {
            int fh = np - 1 - i;
            float r0 = (0.27f - 0.10f * (float)fh / (float)(np > 1 ? np - 1 : 1)) * cell;
            float x0 = ox + pts[i][0] * cell, y0 = oy + pts[i][1] * cell, x1 = ox + pts[i + 1][0] * cell, y1 = oy + pts[i + 1][1] * cell;
            float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));
            float rr = pass == 1 ? r0 + 1.6f * dens : pass == 3 ? fmaxf(r0 * 0.22f, 0.7f * dens) : r0;
            Shape s = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
            if (L > 0) { s.rc = (x1 - x0) / L; s.rs = (y1 - y0) / L; }
            // a 30%-wide slice of the deck gradient per rider, flowing along the body
            float ca = hue0(who) + 0.30f * (0.5f + 0.5f * sinf(fh * 0.25f - scroll * 6)), cb = hue0(who) + 0.30f * (0.5f + 0.5f * sinf((fh - 1) * 0.25f - scroll * 6));
            s.extra[0] = ca; s.extra[1] = cb - ca;
            Col c = pal_rainbow(P, ca);
            if (pass == 0) {
                s.type = SH_CAPSULE + 16 * (SF_ADD | SF_GRAD | SF_HOLLOW);
                s.edge = col_a(c, (alive ? 0.42f : 0.15f) * dc->detail + 0.1f);
                s.glow = r0 * 0.9f;
                s.fill = col(1, 1, 1, 0);
            } else if (pass == 1) {
                s.fill = col_a(P->bg, 1);
            } else if (pass == 2) {
                s.type = SH_CAPSULE + 16 * SF_GRAD;
                s.fill = col(1, 1, 1, alive ? 1.0f : 0.45f);
                s.extra[3] = alive ? 0.8f : 0.35f;
            } else {
                if (!alive) continue;
                s.type = SH_CAPSULE + 16 * SF_GRAD;
                s.fill = col(1, 1, 1, 0.85f);
                s.extra[2] = 0.55f;
            }
            gfx_push(G, &s);
        }
    if (alive) {
        float hx = ox + pts[np - 1][0] * cell, hy = oy + pts[np - 1][1] * cell, ang = r->dir * 1.5707963f;
        Shape k = shape(SH_KITE, hx, hy, cell * 0.56f, cell * 0.56f);
        k.rc = cosf(ang); k.rs = sinf(ang);
        k.fill = col_a(col_white_hot(rider_col(P, who, t), 0.7f), 1);
        k.edge = col_a(rider_col(P, who, t), 1.2f);
        k.ew = 2.0f * dens;
        k.glow = 5 * dens;
        gfx_push(G, &k);
    }
}

static void draw(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    SkateView *v = p;
    Skate *s = &v->s;
    const Palette *P = gfx_palette(G);
    float dens = gfx_density(G), t = (float)dc->t;
    float cell, ox, oy;
    geom(r, &cell, &ox, &oy);
    float aw = GR_W * cell, ah = GR_H * cell;
    // the arena: Grind's chamfered glass, the frame split warm / cool down the middle
    Shape a = shape(SH_BOX, ox + aw / 2, oy + ah / 2, aw / 2 + 0.06f * cell, ah / 2 + 0.06f * cell);
    a.type = SH_BOX + 16 * SF_CONIC;
    a.p1 = 2.5f * cell;
    a.fill = col_a(col_mix(P->bg, P->surface, 0.55f), 0.72f);
    a.edge = col(1, 1, 1, 1.0f);
    a.ew = 2.2f * dens;
    a.glow = (dc->preview ? 4.0f : 9.0f) * dens;
    a.extra[0] = t * 0.04f;
    gfx_push(G, &a);
    gfx_floor(G, ox, oy, aw, ah, cell, P->accent2, 0.30f);
    // a faint center line (the "half-pipe" split)
    Shape mid = shape(SH_CAPSULE, ox + aw / 2, oy + ah / 2, ah / 2 - cell, 0.6f * dens);
    mid.rc = 0; mid.rs = 1;
    mid.fill = col_a(P->muted, 0.18f);
    gfx_push(G, &mid);
    for (int g = 0; g < 2; g++) {
        if (s->gem[g].x < 0) continue;
        float gx = ox + (s->gem[g].x + 0.5f) * cell, gy = oy + (s->gem[g].y + 0.5f + sinf(t * 2.4f + g) * 0.05f) * cell;
        Col gc = pal_rainbow(P, 0.35f + 0.1f * g);
        gfx_glow(G, gx, gy, cell * 1.1f, col_a(gc, 0.4f));
        Shape gm = shape(SH_GEM, gx, gy, cell * 0.40f, cell * 0.40f);
        gm.fill = col_a(gc, 1);
        gm.edge = col_a(col_white_hot(gc, 0.35f), 1.2f);
        gm.ew = 1.3f * dens;
        gm.glow = 4 * dens;
        gfx_push(G, &gm);
    }
    float prog = s->phase == SKP_PLAY ? s->acc : 0;
    gfx_clip(G, ox, oy, aw, ah);
    for (int k = 0; k < 2; k++) ribbon(G, P, &s->r[k], k, prog, s->r[k].alive, ox, oy, cell, t, dc);
    gfx_clip(G, 0, 0, 0, 0);
    fx_draw(&v->fx, G, ox, oy, cell, dc->u, dc->detail);
}

static void letters(Gfx *G, const Palette *P, float x, float y, int earned, int who, float u, int align, float flash) {
    float w = 26 * u, total = SK_LETTERS * w;
    float x0 = align == AL_RIGHT ? x - total : x;
    for (int i = 0; i < SK_LETTERS; i++) {
        char b[2] = {LETTERS[i], 0};
        bool got = i < earned;
        Col c = got ? col_white_hot(pal_rainbow(P, hue0(who) + 0.15f), 0.2f + 0.6f * flash * (i == earned - 1)) : col_a(P->muted, 0.35f);
        gfx_text(G, FONT_DISPLAY, 24 * u, b, x0 + i * w + w / 2, y, AL_CENTER, c, 0);
    }
}

static void hud(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    SkateView *v = p;
    Skate *s = &v->s;
    const Palette *P = gfx_palette(G);
    float u = dc->u, dens = gfx_density(G);
    float cell, ox, oy;
    geom(r, &cell, &ox, &oy);
    float aw = GR_W * cell, ah = GR_H * cell, y = oy - 54 * u;
    const char *p1 = "PLAYER 1", *p2 = s->mode == SK_VS_CPU ? "CPU" : "PLAYER 2";
    gfx_text(G, FONT_UI_BOLD, 11 * u, p1, ox, y, AL_LEFT, col_white_hot(rider_col(P, 0, 0), 0.3f), 0.14f);
    letters(G, P, ox, y + 14 * u, s->letters[0], 0, u, AL_LEFT, v->flash[0]);
    gfx_text(G, FONT_UI_BOLD, 11 * u, p2, ox + aw, y, AL_RIGHT, col_white_hot(rider_col(P, 1, 0), 0.3f), 0.14f);
    letters(G, P, ox + aw, y + 14 * u, s->letters[1], 1, u, AL_RIGHT, v->flash[1]);
    char b[64];
    snprintf(b, sizeof b, s->phase == SKP_PLAY && s->phase_t >= SK_OVERTIME ? "ROUND %d  ·  OVERTIME" : "ROUND %d", s->round);
    gfx_text(G, FONT_UI_BOLD, 11 * u, b, ox + aw / 2, y, AL_CENTER, P->muted, 0.14f);
    snprintf(b, sizeof b, "%d  :  %d", s->rounds_won[0], s->rounds_won[1]);
    gfx_text(G, FONT_MONO_BOLD, 22 * u, b, ox + aw / 2, y + 14 * u, AL_CENTER, P->fg, 0);
    if (dc->preview) return;
    const char *big = NULL;
    char sb[96] = "";
    if (s->phase == SKP_READY) {
        static const char *cd[] = {"3", "2", "1"};
        int k = (int)(s->phase_t / 0.5f);
        big = k < 3 ? cd[k] : "Go";
        snprintf(sb, sizeof sb, s->mode == SK_VS_CPU ? "you: WASD or arrows" : "player 1: WASD  ·  player 2: arrows");
    } else if (s->phase == SKP_ROUND) {
        if (s->crashed == 2) { big = "Draw."; snprintf(sb, sizeof sb, "Heads met. Run it back."); }
        else {
            big = s->crashed == 0 ? (s->mode == SK_VS_CPU ? "You bailed." : "P1 bailed.") : (s->mode == SK_VS_CPU ? "CPU bailed." : "P2 bailed.");
            snprintf(sb, sizeof sb, "%s takes a %c", s->crashed == 0 ? (s->mode == SK_VS_CPU ? "you" : "P1") : (s->mode == SK_VS_CPU ? "CPU" : "P2"), LETTERS[s->letters[s->crashed] - 1]);
        }
    }
    if (big) {
        float a = smooth01(s->phase_t / 0.15f);
        Shape bx = shape(SH_BOX, ox + aw / 2, oy + ah / 2, 210 * u, 50 * u);
        bx.type = SH_BOX + 16 * SF_CONIC;
        bx.p1 = 20 * u;
        bx.fill = col_a(col_mix(P->bg, P->surface, 0.6f), 0.86f * a);
        bx.edge = col(1, 1, 1, 0.9f * a);
        bx.ew = 1.8f * dens;
        bx.glow = 6 * dens * a;
        bx.extra[0] = (float)dc->t * 0.06f;
        gfx_push(G, &bx);
        gfx_flush(G);
        gfx_text(G, FONT_DISPLAY, 38 * u, big, ox + aw / 2, oy + ah / 2 - 36 * u, AL_CENTER, col_a(col_white_hot(P->accent, 0.65f), a), 0.02f);
        gfx_text(G, FONT_UI_BOLD, 14 * u, sb, ox + aw / 2, oy + ah / 2 + 14 * u, AL_CENTER, col_a(P->muted, a), 0.04f);
    }
}

static int score(void *p) { SkateView *v = p; return v->s.rounds_won[0] * 100 + v->s.gems[0] * 10; }
static int level(void *p) { return ((SkateView *)p)->s.round; }
static bool over_now(void *p) { SkateView *v = p; return v->s.phase == SKP_MATCH && v->s.phase_t > 1.4f; }
static bool paused_by_game(void *p) { (void)p; return false; }
static const char *over_text(void *p) {
    SkateView *v = p;
    if (v->s.mode == SK_VS_CPU) snprintf(v->over, sizeof v->over, v->s.winner == 0 ? "You win." : "CPU wins.");
    else snprintf(v->over, sizeof v->over, "Player %d wins.", v->s.winner + 1);
    return v->over;
}

const GameDef GAME_SKATE = {
    .id = "skate",
    .title = "S.K.A.T.E.",
    .genre = "Two-player snake",
    .blurb = "Two ribbons, one arena. Crash and you take a letter; spell SKATE and you lose.",
    .over = "Game.",
    .nmodes = 2,
    .modes = {"2 players", "vs CPU"},
    .mode_help = {"Player 1: WASD (or the first gamepad). Player 2: arrows (or the second).", "You against the CPU: WASD or arrows."},
    .how = {"Player 1: WASD  ·  player 2: arrows  ·  gamepads work too", "Hit a wall or a ribbon (yours or theirs): you take a letter", "Heads meet head-on: a draw, run it back", "Gems grow you by two; after 30 s it's overtime: you never stop growing"},
    .create = create,
    .destroy = destroy,
    .tick = tick,
    .autopilot = autopilot,
    .draw = draw,
    .hud = hud,
    .score = score,
    .level = level,
    .over_now = over_now,
    .paused_by_game = paused_by_game,
    .over_text = over_text,
    .two_player = true,
};
