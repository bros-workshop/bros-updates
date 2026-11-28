// Grind: the snake, as a neon rainbow light-ribbon on smoked glass. SPDX-License-Identifier: MIT
#include "game.h"
#include "grind_logic.h"
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    Grind g;
    Fx fx;
    float wrap_flash[4];   // per edge (R, D, L, U) flash 1 → 0
    float wrap_pos[4];     // where along that edge (cells)
    float eat_pulse;       // 1 → 0
    float death_shock;
} GrindView;

static void *create(uint64_t seed, int mode) {
    GrindView *v = calloc(1, sizeof *v);
    grind_init(&v->g, seed, mode);
    fx_init(&v->fx, seed);
    return v;
}
static void destroy(void *p) { free(p); }

static void tick(void *p, const Input *in, Events *ev) {
    GrindView *v = p;
    int n0 = ev->n;
    grind_tick(&v->g, in, ev);
    fx_update(&v->fx, GR_DT);
    for (int k = 0; k < 4; k++) v->wrap_flash[k] = fmaxf(0, v->wrap_flash[k] - GR_DT * 2.2f);
    v->eat_pulse = fmaxf(0, v->eat_pulse - GR_DT * 3.0f);
    for (int i = n0; i < ev->n; i++) {
        Event *e = &ev->e[i];
        if (e->type == EV_WRAP) {
            int d = e->value & 3;
            v->wrap_flash[d] = 1;
            v->wrap_flash[dir_opposite(d)] = 1;
            float along = (d == DIR_LEFT || d == DIR_RIGHT) ? e->y : e->x;
            v->wrap_pos[d] = along;
            v->wrap_pos[dir_opposite(d)] = along;
        }
    }
}

static void autopilot(void *p, Input *in) {
    GrindView *v = p;
    in->turn = v->g.alive ? grind_autopilot(&v->g) : DIR_NONE;
}

static float body_radius(int i_from_head, int len) {
    float t = len > 1 ? (float)i_from_head / (float)(len - 1) : 0;
    return 0.27f - 0.10f * t;
}

typedef struct { float x, y; } V2;

static void draw(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    GrindView *v = p;
    Grind *g = &v->g;
    const Palette *P = gfx_palette(G);
    float dens = gfx_density(G);
    float cell = fminf(r.w / (GR_W + 1.2f), r.h / (GR_H + 1.2f));
    float aw = GR_W * cell, ah = GR_H * cell;
    float ox = r.x + (r.w - aw) / 2, oy = r.y + (r.h - ah) / 2;
    float t = (float)dc->t;
    bool inf = g->mode == GRIND_INFINITE;

    // ---- arena: smoked glass with a chamfered neon frame
    float ch = inf ? 0.0f : 2.5f * cell;
    Shape a = shape(SH_BOX, ox + aw / 2, oy + ah / 2, aw / 2 + 0.06f * cell, ah / 2 + 0.06f * cell);
    a.type = SH_BOX + 16 * SF_CONIC;
    a.p1 = ch;
    a.fill = col_a(col_mix(P->bg, P->surface, 0.55f), 0.72f);
    a.edge = col(1, 1, 1, inf ? 0.45f : 1.05f);
    a.ew = (inf ? 1.4f : 2.2f) * dens;
    a.glow = (dc->preview ? 4.0f : 9.0f) * dens;
    a.extra[0] = t * 0.04f;
    gfx_push(G, &a);
    gfx_floor(G, ox, oy, aw, ah, cell, P->accent, inf ? 0.30f : 0.38f);

    if (inf) {
        // pass-through edges: chevrons pointing out, with a flash where the ribbon crossed
        for (int e = 0; e < 4; e++) {
            int n = (e == DIR_LEFT || e == DIR_RIGHT) ? GR_H : GR_W;
            for (int i = 1; i < n; i += 2) {
                float px, py, ang;
                if (e == DIR_RIGHT) { px = ox + aw + 0.35f * cell; py = oy + (i + 0.5f) * cell; ang = 0; }
                else if (e == DIR_LEFT) { px = ox - 0.35f * cell; py = oy + (i + 0.5f) * cell; ang = 3.14159f; }
                else if (e == DIR_DOWN) { px = ox + (i + 0.5f) * cell; py = oy + ah + 0.35f * cell; ang = 1.5708f; }
                else { px = ox + (i + 0.5f) * cell; py = oy - 0.35f * cell; ang = -1.5708f; }
                float along = (float)i + 0.5f;
                float fl = v->wrap_flash[e] * expf(-fabsf(along - v->wrap_pos[e]) * 0.35f);
                float wave = 0.5f + 0.5f * sinf(t * 2.0f - (float)i * 0.45f);
                Shape c = shape(SH_TRI, px, py, cell * (0.13f + 0.08f * fl), cell * 0.13f);
                c.rc = cosf(ang); c.rs = sinf(ang);
                Col cc = pal_rainbow(P, (float)i / (float)n * 0.6f + (float)e * 0.25f + t * 0.03f);
                c.fill = col_a(cc, 0.20f + 0.25f * wave + fl);
                c.edge = col_a(cc, 0.35f + 0.25f * wave + 1.2f * fl);
                c.ew = 1.0f * dens;
                c.glow = (2 + 6 * fl) * dens;
                gfx_push(G, &c);
            }
        }
    }

    // ---- the food gem
    if (g->food.x >= 0) {
        float pop = dc->reduce_motion ? 1 : spring_pop(g->food_age, 14, 0.45f);
        float bob = dc->reduce_motion ? 0 : sinf(t * 2.4f) * 0.05f;
        float fx = ox + (g->food.x + 0.5f) * cell, fy = oy + (g->food.y + 0.5f + bob) * cell;
        Col fc = pal_stop(P, g->eaten);
        gfx_glow(G, fx, fy, cell * 1.2f, col_a(fc, 0.45f));
        Shape s = shape(SH_GEM, fx, fy, cell * 0.40f * pop, cell * 0.40f * pop);
        float rot = dc->reduce_motion ? 0 : sinf(t * 1.3f) * 0.12f;
        s.rc = cosf(rot); s.rs = sinf(rot);
        s.fill = col_a(fc, 1);
        s.edge = col_a(col_white_hot(fc, 0.35f), 1.2f);
        s.ew = 1.3f * dens;
        s.glow = 4.0f * dens;
        gfx_push(G, &s);
    }
    // ---- the prism (timed bonus)
    if (g->bonus_t > 0) {
        float bx = ox + (g->bonus.x + 0.5f) * cell, by = oy + (g->bonus.y + 0.5f) * cell;
        float k = g->bonus_t / GR_BONUS_TIME;
        float blink = g->bonus_t < 1.5f ? (0.55f + 0.45f * cosf(g->bonus_t * 18.0f)) : 1.0f;
        Shape ring = shape(SH_RING, bx, by, cell * 0.75f, cell * 0.75f);
        ring.type = SH_RING + 16 * SF_CONIC;
        ring.p1 = cell * (0.42f + 0.22f * k);
        ring.ew = 1.4f * dens;
        ring.edge = col(1, 1, 1, 0.9f * blink);
        ring.glow = 4 * dens;
        ring.extra[0] = -t * 0.5f;
        gfx_push(G, &ring);
        Shape s = shape(SH_GEM, bx, by, cell * 0.46f, cell * 0.46f);
        s.type = SH_GEM + 16 * SF_CONIC;
        float rot = t * 1.2f;
        s.rc = cosf(rot); s.rs = sinf(rot);
        s.fill = col_a(col(0.95f, 0.95f, 1.0f, 1), blink);
        s.edge = col(1, 1, 1, 1.3f * blink);
        s.ew = 1.6f * dens;
        s.glow = 6 * dens;
        s.extra[0] = t * 0.3f;
        gfx_push(G, &s);
    }

    // ---- the ribbon: points from tail (interpolated) to head (interpolated)
    float prog = g->alive ? g->acc : 1.0f;
    int len = g->len;
    if (len > 0) {
        V2 *pts = malloc(sizeof(V2) * (size_t)(len + 2));
        int np = 0;
        Cell tl = grind_seg(g, 0);
        // tail end slides from last_tail toward tail when not growing
        Cell lt = g->last_tail;
        bool tail_moving = g->alive && (lt.x != tl.x || lt.y != tl.y) && abs(lt.x - tl.x) + abs(lt.y - tl.y) == 1;
        if (tail_moving) pts[np++] = (V2){lt.x + 0.5f + (tl.x - lt.x) * prog, lt.y + 0.5f + (tl.y - lt.y) * prog};
        for (int i = 0; i < len; i++) {
            Cell c = grind_seg(g, i);
            pts[np++] = (V2){c.x + 0.5f, c.y + 0.5f};
        }
        Cell h = grind_head(g);
        V2 head = {h.x + 0.5f, h.y + 0.5f};
        if (g->alive) {
            int d = g->dir;
            head.x += DIR_DX[d] * prog;
            head.y += DIR_DY[d] * prog;
            pts[np++] = head;
        }
        float death = g->alive ? 0 : clampf(g->dead_t / 0.9f, 0, 1);
        int lit = g->alive ? np : (int)((1 - death) * np);   // the ribbon burns out from the head
        float tscroll = dc->reduce_motion ? 0 : t * 0.30f;
        gfx_clip(G, ox, oy, aw, ah);
        for (int pass = 0; pass < 4; pass++) {
            for (int i = 0; i + 1 < np; i++) {
                int from_head = np - 1 - i;
                if (np - 1 - i > lit) { /* dark */ }
                V2 a0 = pts[i], a1 = pts[i + 1];
                float r0 = body_radius(from_head, np) * cell;
                Col c = pal_rainbow(P, from_head * 0.055f - tscroll);
                float on = (i + 1 >= np - lit) ? 1.0f : 0.0f;
                if (!g->alive) {
                    // segments beyond the burn front fade to ash
                    on = (from_head >= np - lit) ? 0.0f : 1.0f;
                    on = from_head < (int)(death * np) ? 0.0f : 1.0f;
                }
                if (on <= 0) continue;
                float dx = a1.x - a0.x, dy = a1.y - a0.y;
                int segs = 1;
                V2 s0[2], s1[2];
                if (fabsf(dx) > 1.5f || fabsf(dy) > 1.5f) {
                    // wrapped: draw out through one edge and in through the other
                    float sx = dx > 1.5f ? -1 : dx < -1.5f ? 1 : 0, sy = dy > 1.5f ? -1 : dy < -1.5f ? 1 : 0;
                    s0[0] = a0; s1[0] = (V2){a0.x + sx, a0.y + sy};
                    s0[1] = (V2){a1.x - sx, a1.y - sy}; s1[1] = a1;
                    segs = 2;
                } else { s0[0] = a0; s1[0] = a1; }
                float ca = from_head * 0.055f - tscroll, cb = (from_head - 1) * 0.055f - tscroll;
                for (int k = 0; k < segs; k++) {
                    float x0 = ox + s0[k].x * cell, y0 = oy + s0[k].y * cell, x1 = ox + s1[k].x * cell, y1 = oy + s1[k].y * cell;
                    float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));
                    float rr = pass == 1 ? r0 + 1.6f * dens : pass == 3 ? fmaxf(r0 * 0.22f, 0.7f * dens) : r0;
                    Shape s = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
                    if (L > 0) { s.rc = (x1 - x0) / L; s.rs = (y1 - y0) / L; }
                    // the deck gradient flows continuously along the capsule (caps included)
                    float span = (L + 2 * rr) / fmaxf(L, 1e-3f);
                    float t0 = ca - (cb - ca) * (span - 1) / 2, dt = (cb - ca) * span;
                    if (segs == 2) { t0 = k == 0 ? ca : ca + (cb - ca) * 0.5f; dt = (cb - ca) * 0.5f; }
                    s.extra[0] = t0; s.extra[1] = dt;
                    if (pass == 0) {
                        s.type = SH_CAPSULE + 16 * (SF_ADD | SF_GRAD | SF_HOLLOW);
                        s.edge = col_a(c, (dc->preview ? 0.30f : 0.42f) * dc->detail + 0.1f);
                        s.glow = r0 * 0.9f;
                        s.fill = col(1, 1, 1, 0);
                    } else if (pass == 1) {
                        s.fill = col_a(P->bg, 1);
                    } else if (pass == 2) {
                        s.type = SH_CAPSULE + 16 * SF_GRAD;
                        s.fill = col(1, 1, 1, 1);
                        s.extra[3] = 0.80f;
                    } else {
                        s.type = SH_CAPSULE + 16 * SF_GRAD;
                        s.fill = col(1, 1, 1, 0.85f);
                        s.extra[2] = 0.55f;
                    }
                    gfx_push(G, &s);
                }
            }
        }
        // the head: a white-hot kite pointing where it's going
        if (g->alive) {
            float hx = ox + head.x * cell, hy = oy + head.y * cell;
            float ang = g->dir * 1.5707963f;
            Shape k = shape(SH_KITE, hx, hy, cell * 0.56f, cell * 0.56f);
            k.type = SH_KITE + 16 * SF_CONIC;
            k.rc = cosf(ang); k.rs = sinf(ang);
            k.fill = col_a(col_white_hot(pal_rainbow(P, -tscroll), 0.75f), 1);
            k.edge = col(1, 1, 1, 1.15f);
            k.ew = 2.0f * dens;
            k.glow = 5 * dens;
            k.extra[0] = t * 0.2f;
            gfx_push(G, &k);
            // wrap: the head also shows on the other side while it crosses
            if (inf && (head.x > GR_W - 0.5f || head.x < 0.5f || head.y > GR_H - 0.5f || head.y < 0.5f)) {
                float wx = head.x, wy = head.y;
                if (head.x > GR_W - 0.5f) wx -= GR_W;
                else if (head.x < 0.5f) wx += GR_W;
                if (head.y > GR_H - 0.5f) wy -= GR_H;
                else if (head.y < 0.5f) wy += GR_H;
                k.cx = ox + wx * cell; k.cy = oy + wy * cell;
                gfx_push(G, &k);
            }
        }
        gfx_clip(G, 0, 0, 0, 0);
        free(pts);
    }
    fx_draw(&v->fx, G, ox, oy, cell, dc->u, dc->detail);
}

static void hud(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    GrindView *v = p;
    Grind *g = &v->g;
    const Palette *P = gfx_palette(G);
    float u = dc->u;
    float cell = fminf(r.w / (GR_W + 1.2f), r.h / (GR_H + 1.2f));
    float aw = GR_W * cell, ah = GR_H * cell;
    float ox = r.x + (r.w - aw) / 2, oy = r.y + (r.h - ah) / 2;
    (void)ah;
    float y = oy - 52 * u;
    char buf[64];
    snprintf(buf, sizeof buf, "%d", g->score);
    gfx_text(G, FONT_UI_BOLD, 11 * u, "SCORE", ox, y, AL_LEFT, P->muted, 0.14f);
    gfx_text(G, FONT_MONO_BOLD, 26 * u, buf, ox, y + 14 * u, AL_LEFT, P->fg, 0);
    // combo meter
    float mw = 150 * u, mx = ox + aw / 2 - mw / 2;
    snprintf(buf, sizeof buf, "COMBO  x%d", g->mult);
    gfx_text(G, FONT_UI_BOLD, 11 * u, buf, ox + aw / 2, y, AL_CENTER, g->mult > 1 ? P->fg : P->muted, 0.14f);
    float fill = g->mult > 1 ? ((float)(g->mult - 1) + g->mult_t / GR_MULT_WINDOW) / (GR_MULT_MAX - 1 + 1.0f) : g->mult_t / GR_MULT_WINDOW * 0.2f;
    hud_meter(G, mx, y + 22 * u, mw, 9 * u, GR_MULT_MAX, clampf(fill, 0, 1), u, g->mult >= GR_MULT_MAX);
    gfx_flush(G);
    snprintf(buf, sizeof buf, "%.1f/s", g->speed);
    gfx_text(G, FONT_UI_BOLD, 11 * u, "SPEED", ox + aw, y, AL_RIGHT, P->muted, 0.14f);
    gfx_text(G, FONT_MONO_BOLD, 26 * u, buf, ox + aw, y + 14 * u, AL_RIGHT, P->fg, 0);
}

static int score(void *p) { return ((GrindView *)p)->g.score; }
static int level(void *p) { return ((GrindView *)p)->g.eaten; }
static bool over_now(void *p) { GrindView *v = p; return !v->g.alive && v->g.dead_t > 1.1f; }
static bool paused_by_game(void *p) { (void)p; return false; }

// particle reactions live in the tick wrapper; colors from the shell's palette (game_pal)
#define g_pal game_pal

static void tick_fx(void *p, const Input *in, Events *ev) {
    GrindView *v = p;
    int n0 = ev->n;
    tick(p, in, ev);
    for (int i = n0; i < ev->n; i++) {
        Event *e = &ev->e[i];
        if (e->type == EV_EAT) {
            Col c = pal_stop(&g_pal, v->g.eaten - 1);
            fx_sparks(&v->fx, e->x, e->y, 22, c, 9.0f, 0.55f);
            fx_ring(&v->fx, e->x, e->y, c, 1.6f, 0.45f);
            char b[16];
            snprintf(b, sizeof b, "+%d", e->value);
            fx_text(&v->fx, e->x, e->y - 0.6f, b, c);
        } else if (e->type == EV_BONUS) {
            for (int k = 0; k < 6; k++) fx_sparks(&v->fx, e->x, e->y, 8, pal_stop(&g_pal, k), 12.0f, 0.7f);
            fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 2.6f, 0.6f);
            char b[16];
            snprintf(b, sizeof b, "+%d", e->value);
            fx_text(&v->fx, e->x, e->y - 0.6f, b, col(1, 1, 1, 1));
        } else if (e->type == EV_DIE) {
            // the ribbon bursts segment by segment (staged: sparks now from every segment, brighter at the head)
            for (int k = 0; k < v->g.len; k++) {
                Cell c = grind_seg(&v->g, k);
                int fh = v->g.len - 1 - k;
                Col cc = pal_rainbow(&g_pal, fh * 0.035f - v->g.time * 0.30f);
                fx_sparks(&v->fx, c.x + 0.5f, c.y + 0.5f, k == v->g.len - 1 ? 30 : 5, cc, 5.0f + (fh < 3 ? 6 : 0), 0.9f);
            }
            fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 3.0f, 0.7f);
        }
    }
}

const GameDef GAME_GRIND = {
    .id = "grind",
    .title = "Grind",
    .genre = "Snake",
    .blurb = "Eat the gems, grow the line, don't bite your own tail.",
    .over = "Bailed.",
    .nmodes = 2,
    .modes = {"Walls", "Infinite"},
    .mode_help = {"Classic: the frame is solid.", "No walls: leave one edge, come back on the other."},
    .how = {"Arrows / WASD  steer", "Chain gems inside 3 s for a combo (up to x5)", "Rainbow prism: +50, it won't wait", NULL},
    .create = create,
    .destroy = destroy,
    .tick = tick_fx,
    .autopilot = autopilot,
    .draw = draw,
    .hud = hud,
    .score = score,
    .level = level,
    .over_now = over_now,
    .paused_by_game = paused_by_game,
};
