// Shatter - pure game logic. SPDX-License-Identifier: MIT
#include "shatter_logic.h"
#include <string.h>
#include <stdlib.h>

// original layouts: digits = hits to break, '*' = a 1-hit brick that always drops something, '.' = empty
static const struct { const char *name; const char *rows[SH_ROWS]; } LEVELS[] = {
    {"Warm-up", {".............", "1111111111111", "1111111111111", "1111111111111", "1111111111111", "1111*111*1111", ".............", "............."}},
    {"Chevron", {"2...........2", "12.........21", ".12.......21.", "..12.....21..", "...12...21...", "....12*21....", ".....121.....", "......1......"}},
    {"The Ring", {"....11111....", "..112222211..", ".12.......21.", ".12...*...21.", ".12.......21.", "..112222211..", "....11111....", "............."}},
    {"Honeycomb", {".2.2.2.2.2.2.", "1.1.1.1.1.1.1", ".2.2.2.2.2.2.", "1.1.1*1.1.1.1", ".2.2.2.2.2.2.", "1.1.1.1.1.1.1", ".............", "............."}},
    {"Stack", {"......3......", ".....222.....", "....11111....", "...2222222...", "..111*1*111..", ".22222222222.", "1111111111111", "............."}},
    {"Fortress", {"3333333333333", "3...........3", "3.111*1*111.3", "3.122222221.3", "3.111111111.3", "3...........3", "333.......333", "............."}},
};
#define NLEVELS ((int)(sizeof LEVELS / sizeof LEVELS[0]))

const char *shatter_level_name(int level) {
    if (level <= NLEVELS) return LEVELS[level - 1].name;
    return "Free skate";
}

float shatter_brick_x(int col) { return SH_FW / 2 + ((float)col - (SH_COLS - 1) / 2.0f) * (SH_BW + 0.12f); }
float shatter_brick_y(int row) { return 1.0f + (float)row * (SH_BH + 0.14f); }

void shatter_load(Shatter *s, int level) {
    s->level = level;
    memset(s->b, 0, sizeof s->b);
    s->left = 0;
    if (level <= NLEVELS) {
        for (int r = 0; r < SH_ROWS; r++)
            for (int c = 0; c < SH_COLS; c++) {
                char ch = LEVELS[level - 1].rows[r][c];
                Brick *b = &s->b[r][c];
                if (ch >= '1' && ch <= '3') b->hp = b->maxhp = (uint8_t)(ch - '0');
                else if (ch == '*') { b->hp = b->maxhp = 1; b->drop = 1; }
            }
    } else {
        // generated: mirrored, denser and tougher as you go
        Rng r;
        rng_seed(&r, 0x5A77ULL + (uint64_t)level * 977);
        int tough = level - NLEVELS;
        for (int row = 0; row < SH_ROWS - 1; row++)
            for (int c = 0; c <= SH_COLS / 2; c++) {
                if (rng_int(&r, 100) < 28) continue;
                int hp = 1 + (rng_int(&r, 100) < 18 + tough * 6) + (rng_int(&r, 100) < tough * 4);
                if (hp > 3) hp = 3;
                bool drop = rng_int(&r, 100) < 7;
                Brick b = {(uint8_t)hp, (uint8_t)hp, (uint8_t)drop, 0};
                s->b[row][c] = b;
                s->b[row][SH_COLS - 1 - c] = b;
            }
    }
    for (int r = 0; r < SH_ROWS; r++)
        for (int c = 0; c < SH_COLS; c++) s->left += s->b[r][c].hp > 0;
    if (!s->left) { s->b[0][SH_COLS / 2] = (Brick){1, 1, 0, 0}; s->left = 1; }
    memset(s->ball, 0, sizeof s->ball);
    memset(s->drop, 0, sizeof s->drop);
    s->ball[0] = (Ball){s->px, SH_PADDLE_Y - SH_PADDLE_H - SH_BR, 0, 0, true, true};
    s->speed = 7.0f + 0.35f * (float)(level - 1 < 8 ? level - 1 : 8);
    s->wide_t = s->slow_t = 0;
    s->chain = 0;
    s->broken = 0;
    s->phase = SP_READY;
    s->phase_t = 0;
    s->stuck_t = 0;
}

void shatter_init(Shatter *s, uint64_t seed, int level) {
    memset(s, 0, sizeof *s);
    rng_seed(&s->rng, seed);
    s->lives = 3;
    s->px = SH_FW / 2;
    s->pw = 1.1f;
    shatter_load(s, level < 1 ? 1 : level);
}

static float ball_speed(const Shatter *s) { return s->slow_t > 0 ? s->speed * 0.72f : s->speed; }

static void launch(Shatter *s, Ball *b, Events *ev) {
    float a = -1.5707963f + (rng_f(&s->rng) - 0.5f) * 0.6f + s->pvx * 0.02f;
    b->vx = cosf(a) * ball_speed(s);
    b->vy = sinf(a) * ball_speed(s);
    b->stuck = false;
    ev_push(ev, EV_HIT, b->x, b->y, 0);
}

static void spawn_drop(Shatter *s, float x, float y) {
    for (int i = 0; i < SH_DROPS; i++)
        if (!s->drop[i].live) {
            int k = 1 + rng_int(&s->rng, 3);
            s->drop[i] = (Drop){x, y, k, true};
            return;
        }
}

static void hit_brick(Shatter *s, int r, int c, Events *ev) {
    Brick *b = &s->b[r][c];
    b->hp--;
    b->flash = 1;
    float x = shatter_brick_x(c), y = shatter_brick_y(r);
    if (b->hp == 0) {
        s->left--;
        s->broken++;
        s->chain++;
        float mult = 1.0f + 0.25f * (float)(s->chain - 1);
        if (mult > 3) mult = 3;
        int pts = (int)((40 + 20 * b->maxhp) * mult);
        s->score += pts;
        ev_push(ev, EV_BREAK, x, y, (r << 8) | c);
        if (b->drop || rng_int(&s->rng, 100) < 9) spawn_drop(s, x, y);
        if (s->broken % 10 == 0 && s->speed < 12.5f) s->speed += 0.25f;
    } else {
        s->score += 10;
        ev_push(ev, EV_HIT, x, y, (r << 8) | c);
    }
}

// circle vs the brick grid: resolve the deepest overlap, reflect on its axis
static bool collide_bricks(Shatter *s, Ball *bl, Events *ev) {
    int best_r = -1, best_c = -1;
    float best_pen = 0, nx = 0, ny = 0;
    for (int r = 0; r < SH_ROWS; r++) {
        float by = shatter_brick_y(r);
        if (fabsf(bl->y - by) > SH_BH / 2 + SH_BR) continue;
        for (int c = 0; c < SH_COLS; c++) {
            if (!s->b[r][c].hp) continue;
            float bx = shatter_brick_x(c);
            float qx = clampf(bl->x, bx - SH_BW / 2, bx + SH_BW / 2), qy = clampf(bl->y, by - SH_BH / 2, by + SH_BH / 2);
            float dx = bl->x - qx, dy = bl->y - qy, d2 = dx * dx + dy * dy;
            if (d2 >= SH_BR * SH_BR) continue;
            float d = sqrtf(d2), pen = SH_BR - d;
            float ax, ay;
            if (d > 1e-5f) { ax = dx / d; ay = dy / d; }
            else {   // center inside: push out along the smallest side
                float ox = SH_BW / 2 - fabsf(bl->x - bx), oy = SH_BH / 2 - fabsf(bl->y - by);
                if (ox < oy) { ax = bl->x < bx ? -1 : 1; ay = 0; pen = ox + SH_BR; }
                else { ax = 0; ay = bl->y < by ? -1 : 1; pen = oy + SH_BR; }
            }
            if (pen > best_pen) { best_pen = pen; best_r = r; best_c = c; nx = ax; ny = ay; }
        }
    }
    if (best_r < 0) return false;
    // reflect along the dominant axis of the contact normal (keeps the game crisp and predictable)
    if (fabsf(nx) > fabsf(ny)) { bl->vx = fabsf(bl->vx) * (nx > 0 ? 1 : -1); bl->x += nx * best_pen; }
    else { bl->vy = fabsf(bl->vy) * (ny > 0 ? 1 : -1); bl->y += ny * best_pen; }
    hit_brick(s, best_r, best_c, ev);
    return true;
}

static void normalize_speed(const Shatter *s, Ball *b) {
    float v = sqrtf(b->vx * b->vx + b->vy * b->vy), want = ball_speed(s);
    if (v < 1e-4f) { b->vy = -want; return; }
    b->vx *= want / v;
    b->vy *= want / v;
    // never let it lock into a straight vertical loop
    if (fabsf(b->vx) < want * 0.10f) {
        b->vx = (b->vx < 0 ? -1 : 1) * want * 0.10f;
        b->vy = (b->vy < 0 ? -1 : 1) * sqrtf(want * want - b->vx * b->vx);
    }
    // never let it go nearly horizontal
    if (fabsf(b->vy) < want * 0.28f) {
        b->vy = (b->vy < 0 ? -1 : 1) * want * 0.28f;
        b->vx = (b->vx < 0 ? -1 : 1) * sqrtf(want * want - b->vy * b->vy);
    }
}

static void step_ball(Shatter *s, Ball *b, float dt, Events *ev) {
    b->x += b->vx * dt;
    b->y += b->vy * dt;
    if (b->x < SH_BR) { b->x = SH_BR; b->vx = fabsf(b->vx); ev_push(ev, EV_TURN, b->x, b->y, 0); }
    if (b->x > SH_FW - SH_BR) { b->x = SH_FW - SH_BR; b->vx = -fabsf(b->vx); ev_push(ev, EV_TURN, b->x, b->y, 0); }
    if (b->y < SH_BR) { b->y = SH_BR; b->vy = fabsf(b->vy); ev_push(ev, EV_TURN, b->x, b->y, 0); }
    // paddle
    if (b->vy > 0 && b->y + SH_BR >= SH_PADDLE_Y - SH_PADDLE_H / 2 && b->y < SH_PADDLE_Y + SH_PADDLE_H / 2 &&
        fabsf(b->x - s->px) <= s->pw + SH_BR) {
        float off = clampf((b->x - s->px) / (s->pw + SH_BR), -1, 1);
        float a = -1.5707963f + off * 1.05f;   // up to ~60 degrees off vertical
        float v = ball_speed(s);
        b->vx = cosf(a) * v;
        b->vy = sinf(a) * v;
        b->y = SH_PADDLE_Y - SH_PADDLE_H / 2 - SH_BR;
        s->chain = 0;
        ev_push(ev, EV_HIT, b->x, b->y, -1);
    }
    collide_bricks(s, b, ev);
    normalize_speed(s, b);
    if (b->y > SH_FH + 0.6f) b->live = false;
}

void shatter_tick(Shatter *s, const Input *in, Events *ev) {
    s->time += SH_DT;
    s->phase_t += SH_DT;
    for (int r = 0; r < SH_ROWS; r++)
        for (int c = 0; c < SH_COLS; c++) s->b[r][c].flash = fmaxf(0, s->b[r][c].flash - SH_DT * 5);
    if (s->phase == SP_OVER) return;
    if (s->phase == SP_CLEAR) {
        if (s->phase_t > 2.0f) shatter_load(s, s->level + 1);
        return;
    }
    if (s->phase == SP_LOST) {
        if (s->phase_t > 1.2f) {
            if (s->lives <= 0) { s->phase = SP_OVER; s->phase_t = 0; ev_push(ev, EV_OVER, 0, 0, s->score); return; }
            s->ball[0] = (Ball){s->px, SH_PADDLE_Y - SH_PADDLE_H - SH_BR, 0, 0, true, true};
            s->phase = SP_READY;
            s->phase_t = 0;
            s->stuck_t = 0;
        }
        return;
    }
    // paddle: keys accelerate, the pointer leads
    float target_w = s->wide_t > 0 ? 1.65f : 1.1f;
    s->pw += (target_w - s->pw) * fminf(1, SH_DT * 8);
    float acc = 0;
    if (in) {
        if (in->held[ACT_LEFT]) acc -= 1;
        if (in->held[ACT_RIGHT]) acc += 1;
    }
    float prev = s->px;
    if (in && in->mouse_x >= 0 && in->mouse_moved) {
        float tx = clampf(in->mouse_x * SH_FW, s->pw, SH_FW - s->pw);
        s->px += (tx - s->px) * fminf(1, SH_DT * 25);
    } else if (acc != 0) {
        s->pvx += acc * 120.0f * SH_DT;
        s->pvx = clampf(s->pvx, -15, 15);
        s->px += s->pvx * SH_DT;
    } else {
        s->pvx *= expf(-SH_DT * 25);
        s->px += s->pvx * SH_DT;
    }
    s->px = clampf(s->px, s->pw, SH_FW - s->pw);
    if (s->px == s->pw || s->px == SH_FW - s->pw) s->pvx = 0;
    float pdx = (s->px - prev) / SH_DT;
    if (in && in->mouse_moved) s->pvx = pdx;
    if (s->wide_t > 0) s->wide_t -= SH_DT;
    if (s->slow_t > 0) s->slow_t -= SH_DT;
    bool any_stuck = false;
    for (int i = 0; i < SH_BALLS; i++) {
        Ball *b = &s->ball[i];
        if (!b->live || !b->stuck) continue;
        any_stuck = true;
        b->x = s->px;
        b->y = SH_PADDLE_Y - SH_PADDLE_H / 2 - SH_BR;
        if (in && (in->pressed[ACT_A] || in->click || in->pressed[ACT_UP])) launch(s, b, ev);
    }
    if (any_stuck) {
        s->stuck_t += SH_DT;
        if (s->phase == SP_READY && s->phase_t > 1.0f) s->phase = SP_PLAY;
        return;
    }
    s->phase = SP_PLAY;
    int live = 0;
    for (int i = 0; i < SH_BALLS; i++) {
        Ball *b = &s->ball[i];
        if (!b->live) continue;
        for (int k = 0; k < 4 && b->live; k++) step_ball(s, b, SH_DT / 4, ev);
        live += b->live;
    }
    for (int i = 0; i < SH_DROPS; i++) {
        Drop *d = &s->drop[i];
        if (!d->live) continue;
        d->y += 3.0f * SH_DT;
        if (d->y > SH_PADDLE_Y - 0.3f && d->y < SH_PADDLE_Y + 0.3f && fabsf(d->x - s->px) < s->pw + 0.3f) {
            d->live = false;
            s->score += 100;
            ev_push(ev, EV_POWER, d->x, d->y, d->kind);
            if (d->kind == PW_WIDE) s->wide_t = 12.0f;
            else if (d->kind == PW_SLOW) s->slow_t = 10.0f;
            else {
                // split: every live ball becomes three (up to the cap)
                Ball src[SH_BALLS];
                memcpy(src, s->ball, sizeof src);
                for (int j = 0; j < SH_BALLS; j++) {
                    if (!src[j].live || src[j].stuck) continue;
                    for (int k = -1; k <= 1; k += 2) {
                        for (int m = 0; m < SH_BALLS; m++)
                            if (!s->ball[m].live) {
                                float a = atan2f(src[j].vy, src[j].vx) + 0.45f * k;
                                s->ball[m] = (Ball){src[j].x, src[j].y, cosf(a) * ball_speed(s), sinf(a) * ball_speed(s), true, false};
                                break;
                            }
                    }
                }
            }
        }
        if (d->y > SH_FH + 0.5f) d->live = false;
    }
    if (s->left <= 0) {
        s->phase = SP_CLEAR;
        s->phase_t = 0;
        int bonus = 300 * s->level;
        s->score += bonus;
        ev_push(ev, EV_LEVEL, SH_FW / 2, SH_FH / 2, bonus);
        return;
    }
    if (!live) {
        s->lives--;
        s->phase = SP_LOST;
        s->phase_t = 0;
        s->wide_t = s->slow_t = 0;
        memset(s->drop, 0, sizeof s->drop);
        ev_push(ev, EV_DIE, s->px, SH_FH, s->lives);
    }
}

// predict where the lowest falling ball meets the paddle line (side walls folded), aim a little off-center
void shatter_autopilot(const Shatter *s, Input *in, float *target_x) {
    const Ball *best = NULL;
    for (int i = 0; i < SH_BALLS; i++) {
        const Ball *b = &s->ball[i];
        if (!b->live) continue;
        if (b->stuck) { in->pressed[ACT_A] = s->stuck_t > 0.8f; *target_x = s->px; return; }
        if (b->vy > 0 && (!best || b->y > best->y)) best = b;
    }
    float tx = SH_FW / 2;
    if (best) {
        float t = (SH_PADDLE_Y - SH_PADDLE_H / 2 - SH_BR - best->y) / best->vy;
        float x = best->x + best->vx * t;
        float w = SH_FW - 2 * SH_BR;
        x -= SH_BR;
        x = fmodf(x, 2 * w);
        if (x < 0) x += 2 * w;
        if (x > w) x = 2 * w - x;
        tx = x + SH_BR;
        // aim: hit with the side that sends the ball toward the bricks' center of mass
        float cx = 0;
        int n = 0;
        for (int r = 0; r < SH_ROWS; r++)
            for (int c = 0; c < SH_COLS; c++)
                if (s->b[r][c].hp) { cx += shatter_brick_x(c); n++; }
        if (n) cx /= (float)n;
        tx += clampf((tx - cx) * 0.12f, -0.6f, 0.6f) + ((s->broken & 1) ? 0.3f : -0.3f);
    } else {
        for (int i = 0; i < SH_DROPS; i++)
            if (s->drop[i].live) { tx = s->drop[i].x; break; }
    }
    *target_x = tx;
    in->mouse_x = tx / SH_FW;   // the demo steers like a pointer: smooth, no overshoot
    in->mouse_moved = true;
}
