// Grind (snake genre) - pure game logic. SPDX-License-Identifier: MIT
#include "grind_logic.h"
#include <string.h>

#define BASE_SPEED 7.0f
#define MAX_SPEED 17.0f

Cell grind_seg(const Grind *g, int i) { return g->body[(g->tail + i) % GR_MAX]; }
Cell grind_head(const Grind *g) { return grind_seg(g, g->len - 1); }

bool grind_blocked(const Grind *g, int x, int y) {
    if (x < 0 || y < 0 || x >= GR_W || y >= GR_H) return true;
    if (g->mode == GRIND_INFINITE) return false;
    // the arena's chamfered corners (the frame is cut 2.5 cells along each axis)
    int cx = x < GR_W / 2 ? x : GR_W - 1 - x;
    int cy = y < GR_H / 2 ? y : GR_H - 1 - y;
    return cx + cy < 2;
}

bool grind_occupied(const Grind *g, int x, int y) {
    for (int i = 0; i < g->len; i++) {
        Cell c = grind_seg(g, i);
        if (c.x == x && c.y == y) return true;
    }
    return false;
}

static bool free_cell(const Grind *g, int x, int y) {
    if (grind_blocked(g, x, y) || grind_occupied(g, x, y)) return false;
    if (g->food.x == x && g->food.y == y) return false;
    if (g->bonus_t > 0 && g->bonus.x == x && g->bonus.y == y) return false;
    return true;
}

static Cell spawn(Grind *g) {
    // uniform over free cells, deterministic
    int nfree = 0;
    for (int y = 0; y < GR_H; y++)
        for (int x = 0; x < GR_W; x++) nfree += free_cell(g, x, y);
    if (!nfree) return (Cell){-1, -1};
    int k = rng_int(&g->rng, nfree);
    for (int y = 0; y < GR_H; y++)
        for (int x = 0; x < GR_W; x++)
            if (free_cell(g, x, y) && k-- == 0) return (Cell){(int8_t)x, (int8_t)y};
    return (Cell){-1, -1};
}

void grind_init(Grind *g, uint64_t seed, int mode) {
    memset(g, 0, sizeof *g);
    rng_seed(&g->rng, seed);
    g->mode = mode;
    g->dir = DIR_RIGHT;
    g->len = 4;
    g->tail = 0;
    for (int i = 0; i < g->len; i++) g->body[i] = (Cell){(int8_t)(6 + i), GR_H / 2};
    g->last_tail = (Cell){5, GR_H / 2};
    g->speed = BASE_SPEED;
    g->mult = 1;
    g->alive = true;
    g->food = (Cell){-1, -1};
    g->food = spawn(g);
}

void grind_turn(Grind *g, int dir) {
    if (dir < 0 || !g->alive) return;
    int last = g->nq ? g->queue[g->nq - 1] : g->dir;
    if (dir == last || dir == dir_opposite(last)) return;
    if (g->nq < 2) g->queue[g->nq++] = dir;
}

static void die(Grind *g, Events *ev) {
    g->alive = false;
    g->dead_t = 0;
    Cell h = grind_head(g);
    ev_push(ev, EV_DIE, h.x + 0.5f, h.y + 0.5f, g->score);
    ev_push(ev, EV_OVER, h.x + 0.5f, h.y + 0.5f, g->score);
}

void grind_step(Grind *g, Events *ev) {
    if (g->nq) {
        int d = g->queue[0];
        g->queue[0] = g->queue[1];
        g->nq--;
        if (d != dir_opposite(g->dir)) {
            if (d != g->dir) ev_push(ev, EV_TURN, 0, 0, d);
            g->dir = d;
        }
    }
    Cell h = grind_head(g);
    int nx = h.x + DIR_DX[g->dir], ny = h.y + DIR_DY[g->dir];
    g->last_wrap = 0;
    if (g->mode == GRIND_INFINITE) {
        if (nx < 0 || ny < 0 || nx >= GR_W || ny >= GR_H) {
            g->last_wrap = 1;
            ev_push(ev, EV_WRAP, h.x + 0.5f, h.y + 0.5f, g->dir);
        }
        nx = (nx + GR_W) % GR_W;
        ny = (ny + GR_H) % GR_H;
    }
    if (grind_blocked(g, nx, ny)) { die(g, ev); return; }
    bool eat = g->food.x == nx && g->food.y == ny;
    bool prism = g->bonus_t > 0 && g->bonus.x == nx && g->bonus.y == ny;
    bool growing = g->grow > 0 || eat || prism;
    // self: the tail cell is free this step unless we grow
    for (int i = growing ? 0 : 1; i < g->len; i++) {
        Cell c = grind_seg(g, i);
        if (c.x == nx && c.y == ny) { die(g, ev); return; }
    }
    g->last_tail = grind_seg(g, 0);
    if (g->grow > 0 || eat || prism) {
        if (g->grow > 0) g->grow--;
        g->body[(g->tail + g->len) % GR_MAX] = (Cell){(int8_t)nx, (int8_t)ny};
        g->len++;
    } else {
        g->body[(g->tail + g->len) % GR_MAX] = (Cell){(int8_t)nx, (int8_t)ny};
        g->tail = (g->tail + 1) % GR_MAX;
    }
    if (eat) {
        if (g->mult_t > 0 && g->mult < GR_MULT_MAX) g->mult++;
        g->mult_t = GR_MULT_WINDOW;
        int pts = 10 * g->mult;
        g->score += pts;
        g->eaten++;
        g->speed = BASE_SPEED + 0.22f * (float)g->eaten;
        if (g->speed > MAX_SPEED) g->speed = MAX_SPEED;
        ev_push(ev, EV_EAT, nx + 0.5f, ny + 0.5f, pts);
        g->food = spawn(g);
        g->food_age = 0;
        if (g->eaten % 6 == 0 && g->bonus_t <= 0) {
            g->bonus = spawn(g);
            if (g->bonus.x >= 0) g->bonus_t = GR_BONUS_TIME;
        }
        if (g->food.x < 0) die(g, ev);   // the board is full: a perfect game ends here
    }
    if (prism) {
        int pts = 50 * g->mult;
        g->score += pts;
        g->grow += 1;   // the prism adds two segments in total
        g->bonus_t = 0;
        ev_push(ev, EV_BONUS, nx + 0.5f, ny + 0.5f, pts);
    }
}

void grind_tick(Grind *g, const Input *in, Events *ev) {
    g->time += GR_DT;
    if (!g->alive) { g->dead_t += GR_DT; return; }
    if (in && in->turn >= 0) grind_turn(g, in->turn);
    g->food_age += GR_DT;
    if (g->bonus_t > 0) {
        g->bonus_t -= GR_DT;
        if (g->bonus_t < 0) g->bonus_t = 0;
    }
    if (g->mult_t > 0) {
        g->mult_t -= GR_DT;
        if (g->mult_t <= 0) { g->mult_t = 0; g->mult = 1; }
    }
    g->acc += GR_DT * g->speed;
    while (g->acc >= 1.0f && g->alive) {
        g->acc -= 1.0f;
        grind_step(g, ev);
    }
}

// ------------------------------------------------------------------------------------------- autopilot
// BFS toward the food (then the prism) avoiding the body; if no path, the move with the most room.
static int flood(const Grind *g, int sx, int sy, uint8_t *seen) {
    static int16_t q[GR_MAX];
    int qh = 0, qt = 0, n = 0;
    q[qt++] = (int16_t)(sy * GR_W + sx);
    seen[sy * GR_W + sx] = 1;
    while (qh < qt) {
        int c = q[qh++];
        n++;
        int x = c % GR_W, y = c / GR_W;
        for (int d = 0; d < 4; d++) {
            int nx = x + DIR_DX[d], ny = y + DIR_DY[d];
            if (g->mode == GRIND_INFINITE) { nx = (nx + GR_W) % GR_W; ny = (ny + GR_H) % GR_H; }
            if (grind_blocked(g, nx, ny) || seen[ny * GR_W + nx]) continue;
            seen[ny * GR_W + nx] = 1;
            q[qt++] = (int16_t)(ny * GR_W + nx);
        }
    }
    return n;
}

int grind_autopilot(const Grind *g) {
    uint8_t block[GR_MAX];
    memset(block, 0, sizeof block);
    for (int i = 1; i < g->len; i++) {   // tail moves away
        Cell c = grind_seg(g, i);
        block[c.y * GR_W + c.x] = 1;
    }
    Cell h = grind_head(g);
    Cell goal = g->bonus_t > 1.0f ? g->bonus : g->food;
    // BFS from head
    static int16_t q[GR_MAX];
    int8_t first[GR_MAX];
    uint8_t seen[GR_MAX];
    memcpy(seen, block, sizeof seen);
    int qh = 0, qt = 0;
    seen[h.y * GR_W + h.x] = 1;
    for (int d = 0; d < 4; d++) {
        if (d == dir_opposite(g->dir)) continue;
        int nx = h.x + DIR_DX[d], ny = h.y + DIR_DY[d];
        if (g->mode == GRIND_INFINITE) { nx = (nx + GR_W) % GR_W; ny = (ny + GR_H) % GR_H; }
        if (grind_blocked(g, nx, ny) || seen[ny * GR_W + nx]) continue;
        seen[ny * GR_W + nx] = 1;
        first[ny * GR_W + nx] = (int8_t)d;
        q[qt++] = (int16_t)(ny * GR_W + nx);
    }
    int found = -1;
    while (qh < qt) {
        int c = q[qh++];
        int x = c % GR_W, y = c / GR_W;
        if (x == goal.x && y == goal.y) { found = first[c]; break; }
        for (int d = 0; d < 4; d++) {
            int nx = x + DIR_DX[d], ny = y + DIR_DY[d];
            if (g->mode == GRIND_INFINITE) { nx = (nx + GR_W) % GR_W; ny = (ny + GR_H) % GR_H; }
            if (grind_blocked(g, nx, ny) || seen[ny * GR_W + nx]) continue;
            seen[ny * GR_W + nx] = 1;
            first[ny * GR_W + nx] = first[c];
            q[qt++] = (int16_t)(ny * GR_W + nx);
        }
    }
    // safety: the chosen move must leave room at least the body's length
    int best = -1, best_room = -1;
    for (int d = 0; d < 4; d++) {
        if (d == dir_opposite(g->dir)) continue;
        int nx = h.x + DIR_DX[d], ny = h.y + DIR_DY[d];
        if (g->mode == GRIND_INFINITE) { nx = (nx + GR_W) % GR_W; ny = (ny + GR_H) % GR_H; }
        if (grind_blocked(g, nx, ny) || block[ny * GR_W + nx]) continue;
        uint8_t s2[GR_MAX];
        memcpy(s2, block, sizeof s2);
        s2[h.y * GR_W + h.x] = 1;
        int room = flood(g, nx, ny, s2);
        if (d == found && room > g->len + 2) return d;
        if (room > best_room) { best_room = room; best = d; }
    }
    return best >= 0 ? best : g->dir;
}
