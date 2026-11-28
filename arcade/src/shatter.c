// Shatter: smoked-glass bricks with neon edges, a white-hot ball, the deck rainbow paddle. SPDX-License-Identifier: MIT
#include "game.h"
#include "shatter_logic.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BTRAIL 14
typedef struct {
    Shatter s;
    Fx fx;
    float trail[SH_BALLS][BTRAIL][2];
    int ntrail[SH_BALLS];
    float paddle_flash;
    float lost_flash;
} ShatterView;

static void *create(uint64_t seed, int mode) {
    ShatterView *v = calloc(1, sizeof *v);
    shatter_init(&v->s, seed, mode == 1 ? 4 : 1);
    fx_init(&v->fx, seed);
    return v;
}
static void destroy(void *p) { free(p); }

static Col row_col(const Palette *P, int r) { return pal_rainbow(P, (float)r / (float)SH_ROWS * 0.92f); }

static void tick(void *p, const Input *in, Events *ev) {
    ShatterView *v = p;
    Shatter *s = &v->s;
    int n0 = ev->n;
    shatter_tick(s, in, ev);
    fx_update(&v->fx, SH_DT);
    v->paddle_flash = fmaxf(0, v->paddle_flash - SH_DT * 4);
    v->lost_flash = fmaxf(0, v->lost_flash - SH_DT * 1.5f);
    for (int i = 0; i < SH_BALLS; i++) {
        Ball *b = &s->ball[i];
        if (!b->live || b->stuck) { v->ntrail[i] = 0; continue; }
        memmove(v->trail[i][1], v->trail[i][0], sizeof(float) * 2 * (BTRAIL - 1));
        v->trail[i][0][0] = b->x;
        v->trail[i][0][1] = b->y;
        if (v->ntrail[i] < BTRAIL) v->ntrail[i]++;
    }
    const Palette *P = &game_pal;
    for (int i = n0; i < ev->n; i++) {
        Event *e = &ev->e[i];
        if (e->type == EV_BREAK) {
            int r = e->value >> 8;
            Col c = row_col(P, r);
            fx_shards(&v->fx, e->x, e->y, 9, c, 5.0f, 0.42f);
            fx_sparks(&v->fx, e->x, e->y, 8, c, 6.0f, 0.4f);
        } else if (e->type == EV_HIT && e->value == -1) {
            v->paddle_flash = 1;
            fx_sparks(&v->fx, e->x, e->y + SH_BR, 5, col(1, 1, 1, 1), 4.0f, 0.25f);
        } else if (e->type == EV_POWER) {
            fx_ring(&v->fx, e->x, e->y, pal_rainbow(P, s->time * 0.3f), 2.0f, 0.5f);
            static const char *names[] = {"", "WIDE", "SPLIT", "SLOW-MO"};
            fx_text(&v->fx, e->x, e->y - 0.8f, names[e->value & 3], col(1, 1, 1, 1));
        } else if (e->type == EV_DIE) {
            v->lost_flash = 1;
        } else if (e->type == EV_LEVEL) {
            for (int k = 0; k < 7; k++) fx_sparks(&v->fx, SH_FW * (k + 0.5f) / 7, 3.0f, 10, pal_stop(P, k), 8.0f, 0.9f);
        }
    }
}

static void autopilot(void *p, Input *in) {
    ShatterView *v = p;
    float tx;
    shatter_autopilot(&v->s, in, &tx);
}

static void geom(Rect r, float *u, float *ox, float *oy) {
    *u = fminf(r.w / (SH_FW + 0.6f), r.h / (SH_FH + 0.4f));
    *ox = r.x + (r.w - SH_FW * *u) / 2;
    *oy = r.y + (r.h - SH_FH * *u) / 2;
}

static void draw(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    ShatterView *v = p;
    Shatter *s = &v->s;
    const Palette *P = gfx_palette(G);
    float dens = gfx_density(G), t = (float)dc->t;
    float k, ox, oy;
    geom(r, &k, &ox, &oy);
    float fw = SH_FW * k, fh = SH_FH * k;
    // the field: smoked glass, open at the bottom (a dim red drop line)
    Shape f = shape(SH_BOX, ox + fw / 2, oy + fh / 2, fw / 2 + 0.1f * k, fh / 2 + 0.1f * k);
    f.type = SH_BOX + 16 * SF_CONIC;
    f.p1 = 0.7f * k;
    f.fill = col_a(col_mix(P->bg, P->surface, 0.5f), 0.70f);
    f.edge = col(1, 1, 1, 0.75f);
    f.ew = 2.0f * dens;
    f.glow = (dc->preview ? 3 : 7) * dens;
    f.extra[0] = t * 0.03f;
    gfx_push(G, &f);
    gfx_floor(G, ox, oy, fw, fh, k * 0.5f, P->accent2, 0.14f);
    Shape drop = shape(SH_CAPSULE, ox + fw / 2, oy + fh + 0.02f * k, fw / 2 - 0.6f * k, 1.2f * dens);
    drop.fill = col_a(P->bad, 0.35f + 0.6f * v->lost_flash);
    drop.edge = col_a(P->bad, 0.6f + v->lost_flash);
    drop.glow = (3 + 10 * v->lost_flash) * dens;
    gfx_push(G, &drop);
    // bricks
    for (int row = 0; row < SH_ROWS; row++)
        for (int c = 0; c < SH_COLS; c++) {
            Brick *b = &s->b[row][c];
            if (!b->hp) continue;
            Col bc = row_col(P, row);
            float bx = ox + shatter_brick_x(c) * k, by = oy + shatter_brick_y(row) * k;
            float fl = b->flash;
            Shape q = shape(SH_BOX, bx, by, SH_BW / 2 * k, SH_BH / 2 * k);
            q.p1 = 0.11f * k;
            float tough = (float)(b->maxhp - 1) / 2.0f;
            q.fill = col_a(col_mix(col_mix(P->bg, bc, 0.26f + 0.10f * b->hp), col(1, 1, 1, 1), fl * 0.6f), 0.88f);
            q.edge = col_a(col_white_hot(bc, 0.15f + 0.25f * tough + 0.5f * fl), 1.0f + 0.2f * tough);
            q.ew = (1.4f + 0.6f * tough) * dens;
            q.glow = (2.5f + 4 * fl) * dens;
            if (b->drop) { q.type = SH_BOX + 16 * SF_SCAN; }
            gfx_push(G, &q);
            if (b->hp >= 2) {   // tough glass: an inner pane per extra hit
                for (int h = 1; h < b->hp; h++) {
                    Shape in = q;
                    in.type = SH_BOX + 16 * SF_HOLLOW;
                    in.hx -= (0.09f * h) * k;
                    in.hy -= (0.09f * h) * k;
                    in.p1 = fmaxf(0.02f * k, q.p1 - 0.06f * h * k);
                    in.edge = col_a(col_white_hot(bc, 0.35f), 0.55f);
                    in.ew = 1.0f * dens;
                    in.glow = 0;
                    gfx_push(G, &in);
                }
            }
            if (b->maxhp > b->hp) {   // a crack: two bright slashes
                Shape cr = shape(SH_CAPSULE, bx - 0.12f * k, by, 0.20f * k, 0.6f * dens);
                cr.rc = cosf(0.9f); cr.rs = sinf(0.9f);
                cr.fill = col_a(col(1, 1, 1, 1), 0.7f);
                gfx_push(G, &cr);
                cr.cx = bx + 0.10f * k; cr.rc = cosf(-0.6f); cr.rs = sinf(-0.6f);
                gfx_push(G, &cr);
            }
        }
    // drops
    for (int i = 0; i < SH_DROPS; i++) {
        Drop *d = &s->drop[i];
        if (!d->live) continue;
        float dx = ox + d->x * k, dy = oy + d->y * k;
        Shape c = shape(SH_HEX, dx, dy, 0.30f * k / 0.866f, 0.30f * k);
        c.type = SH_HEX + 16 * SF_CONIC;
        c.fill = col_a(col_mix(P->bg, P->fg, 0.1f), 0.85f);
        c.edge = col(1, 1, 1, 1.0f);
        c.ew = 1.6f * dens;
        c.glow = 5 * dens;
        c.extra[0] = t * 0.5f;
        gfx_push(G, &c);
        Col gc = col(1, 1, 1, 1);
        if (d->kind == PW_WIDE) {
            for (int s2 = -1; s2 <= 1; s2 += 2) {
                Shape a = shape(SH_TRI, dx + s2 * 0.10f * k, dy, 0.09f * k, 0.09f * k);
                a.rc = (float)s2; a.rs = 0;
                a.fill = gc;
                gfx_push(G, &a);
            }
        } else if (d->kind == PW_SPLIT) {
            for (int s2 = -1; s2 <= 1; s2++) {
                Shape a = shape(SH_CIRCLE, dx + s2 * 0.11f * k, dy, 0.045f * k, 0.045f * k);
                a.fill = gc;
                gfx_push(G, &a);
            }
        } else {
            Shape a = shape(SH_RING, dx, dy, 0.14f * k, 0.14f * k);
            a.p1 = 0.10f * k;
            a.ew = 1.4f * dens;
            a.edge = gc;
            gfx_push(G, &a);
        }
    }
    // paddle: a chamfered bar, deck rainbow along it, white-hot core
    float pw = s->pw * k, ph = SH_PADDLE_H * k;
    float px = ox + s->px * k, py = oy + SH_PADDLE_Y * k;
    gfx_glow(G, px, py, pw * 1.1f, col_a(pal_rainbow(P, t * 0.05f), 0.20f + 0.3f * v->paddle_flash));
    Shape pd = shape(SH_BOX, px, py, pw, ph / 2);
    pd.type = SH_BOX + 16 * (SF_GRAD | SF_CONIC);
    pd.p1 = ph * 0.48f;
    pd.fill = col(1, 1, 1, 1);
    pd.extra[0] = t * 0.06f;
    pd.extra[1] = 0.9f;
    pd.extra[2] = 0.15f + 0.4f * v->paddle_flash;
    pd.extra[3] = 0.85f;
    pd.edge = col(1, 1, 1, 1.1f);
    pd.ew = 1.6f * dens;
    pd.glow = 6 * dens;
    gfx_push(G, &pd);
    Shape core = shape(SH_CAPSULE, px, py, pw - ph * 0.6f, 0.9f * dens);
    core.fill = col_a(col(1, 1, 1, 1), 0.85f);
    gfx_push(G, &core);
    // balls + trails
    for (int i = 0; i < SH_BALLS; i++) {
        Ball *b = &s->ball[i];
        if (!b->live) continue;
        int nt = v->ntrail[i];
        for (int j = nt - 1; j > 0; j--) {
            float f2 = 1.0f - (float)j / (float)BTRAIL;
            float x0 = ox + v->trail[i][j][0] * k, y0 = oy + v->trail[i][j][1] * k;
            float x1 = ox + v->trail[i][j - 1][0] * k, y1 = oy + v->trail[i][j - 1][1] * k;
            float rr = SH_BR * k * 0.75f * f2;
            Col c = pal_rainbow(P, j * 0.06f - t * 0.5f);
            float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));
            Shape tr = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
            if (L > 0) { tr.rc = (x1 - x0) / L; tr.rs = (y1 - y0) / L; }
            tr.type = SH_CAPSULE + 16 * SF_ADD;
            tr.fill = col_a(col_k(c, 0.9f * f2), f2);
            tr.edge = col_a(c, 0.5f * f2);
            tr.glow = rr + 1;
            gfx_push(G, &tr);
        }
        float bx = ox + b->x * k, by = oy + b->y * k;
        gfx_glow(G, bx, by, SH_BR * k * 5, col_a(col(1, 1, 1, 1), 0.30f));
        Shape ball = shape(SH_CIRCLE, bx, by, SH_BR * k, SH_BR * k);
        ball.type = SH_CIRCLE + 16 * SF_CONIC;
        ball.fill = col(1, 1, 1, 1);
        ball.edge = col(1, 1, 1, 1.0f);
        ball.ew = 1.4f * dens;
        ball.glow = 4 * dens;
        ball.extra[0] = t;
        gfx_push(G, &ball);
    }
    fx_draw(&v->fx, G, ox, oy, k, dc->u, dc->detail);
}

static void hud(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    ShatterView *v = p;
    Shatter *s = &v->s;
    const Palette *P = gfx_palette(G);
    float u = dc->u, dens = gfx_density(G);
    float k, ox, oy;
    geom(r, &k, &ox, &oy);
    float fw = SH_FW * k, fh = SH_FH * k;
    float y = oy - 54 * u;
    char b[96];
    snprintf(b, sizeof b, "%d", s->score);
    gfx_text(G, FONT_UI_BOLD, 11 * u, "SCORE", ox, y, AL_LEFT, P->muted, 0.14f);
    gfx_text(G, FONT_MONO_BOLD, 26 * u, b, ox, y + 14 * u, AL_LEFT, P->fg, 0);
    snprintf(b, sizeof b, "LEVEL %d  ·  %s", s->level, shatter_level_name(s->level));
    for (char *c = b; *c; c++) if (*c >= 'a' && *c <= 'z') *c = (char)(*c - 32);
    gfx_text(G, FONT_UI_BOLD, 11 * u, b, ox + fw / 2, y, AL_CENTER, P->muted, 0.14f);
    // active power-ups as small timers
    float tx = ox + fw / 2;
    char pw[64] = "";
    if (s->wide_t > 0) snprintf(pw + strlen(pw), sizeof pw - strlen(pw), "WIDE %.0f   ", ceilf(s->wide_t));
    if (s->slow_t > 0) snprintf(pw + strlen(pw), sizeof pw - strlen(pw), "SLOW-MO %.0f", ceilf(s->slow_t));
    if (s->chain > 1) snprintf(pw + strlen(pw), sizeof pw - strlen(pw), "%sCHAIN x%.2f", pw[0] ? "   " : "", fminf(3.0f, 1.0f + 0.25f * (float)(s->chain - 1)));
    if (pw[0]) gfx_text(G, FONT_MONO_BOLD, 14 * u, pw, tx, y + 18 * u, AL_CENTER, col_white_hot(pal_rainbow(P, (float)dc->t * 0.2f), 0.4f), 0);
    gfx_text(G, FONT_UI_BOLD, 11 * u, "BALLS", ox + fw, y, AL_RIGHT, P->muted, 0.14f);
    for (int i = 0; i < s->lives && i < 6; i++) {
        Shape c = shape(SH_CIRCLE, ox + fw - 8 * u - i * 22 * u, y + 30 * u, 6 * u, 6 * u);
        c.fill = col(1, 1, 1, 1);
        c.edge = col_a(P->accent, 1);
        c.ew = 1.2f * dens;
        c.glow = 3 * dens;
        gfx_push(G, &c);
    }
    gfx_flush(G);
    const char *big = NULL, *small = NULL;
    char sb[64];
    bool stuck = false;
    for (int i = 0; i < SH_BALLS; i++) stuck |= s->ball[i].live && s->ball[i].stuck;
    if (s->phase == SP_READY || (stuck && s->phase == SP_PLAY)) {
        if (s->phase_t < 1.6f && s->phase == SP_READY) {
            snprintf(sb, sizeof sb, "Level %d", s->level);
            big = shatter_level_name(s->level);
            small = sb;
        } else if (!dc->preview) {
            gfx_text(G, FONT_UI_BOLD, 14 * u, "Space to launch  ·  ← → or the mouse to move", ox + fw / 2, oy + fh * 0.72f, AL_CENTER, col_a(P->muted, 0.9f), 0.04f);
        }
    } else if (s->phase == SP_CLEAR) {
        big = "Smashed it.";
        snprintf(sb, sizeof sb, "+%d", 300 * s->level);
        small = sb;
    } else if (s->phase == SP_LOST && s->lives > 0) {
        big = "Dropped one.";
    }
    if (big && !dc->preview) {
        float a = smooth01(s->phase_t / 0.2f);
        Shape bx = shape(SH_BOX, ox + fw / 2, oy + fh * 0.62f, 220 * u, 50 * u);
        bx.type = SH_BOX + 16 * SF_CONIC;
        bx.p1 = 20 * u;
        bx.fill = col_a(col_mix(P->bg, P->surface, 0.6f), 0.86f * a);
        bx.edge = col(1, 1, 1, 0.9f * a);
        bx.ew = 1.8f * dens;
        bx.glow = 6 * dens * a;
        bx.extra[0] = (float)dc->t * 0.06f;
        gfx_push(G, &bx);
        gfx_flush(G);
        gfx_text(G, FONT_DISPLAY, 36 * u, big, ox + fw / 2, oy + fh * 0.62f - 34 * u, AL_CENTER, col_a(col_white_hot(P->accent, 0.65f), a), 0.02f);
        if (small) gfx_text(G, FONT_UI_BOLD, 14 * u, small, ox + fw / 2, oy + fh * 0.62f + 14 * u, AL_CENTER, col_a(P->muted, a), 0.06f);
    }
}

static int score(void *p) { return ((ShatterView *)p)->s.score; }
static int level(void *p) { return ((ShatterView *)p)->s.level; }
static bool over_now(void *p) { ShatterView *v = p; return v->s.phase == SP_OVER && v->s.phase_t > 0.5f; }
static bool paused_by_game(void *p) { (void)p; return false; }

const GameDef GAME_SHATTER = {
    .id = "shatter",
    .title = "Shatter",
    .genre = "Brick breaker",
    .blurb = "Keep the ball alive and smash every pane of glass.",
    .over = "Dropped it.",
    .nmodes = 2,
    .modes = {"Warm-up", "Deep end"},
    .mode_help = {"Start at level 1.", "Start at level 4: tougher glass, faster ball."},
    .how = {"← → or the mouse  move", "Space / click  launch", "Hexes drop power-ups: wide, split, slow-mo", "Break bricks without touching the paddle for a chain bonus"},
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
};
