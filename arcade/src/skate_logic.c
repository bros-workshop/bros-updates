// S.K.A.T.E. - pure game logic. SPDX-License-Identifier: MIT
#include "skate_logic.h"
#include <string.h>

#define SK_BASE 7.5f
#define SK_MAX 14.0f

Cell skate_seg(const Rider *r, int i) { return r->body[(r->tail + i) % GR_MAX]; }
Cell skate_head(const Rider *r) { return skate_seg(r, r->len - 1); }

static bool blocked(int x, int y) {   // the same chamfered arena as Grind's walls mode
    if (x < 0 || y < 0 || x >= GR_W || y >= GR_H) return true;
    int cx = x < GR_W / 2 ? x : GR_W - 1 - x, cy = y < GR_H / 2 ? y : GR_H - 1 - y;
    return cx + cy < 2;
}

bool skate_occupied(const Skate *s, int x, int y) {
    for (int k = 0; k < 2; k++)
        for (int i = 0; i < s->r[k].len; i++) {
            Cell c = skate_seg(&s->r[k], i);
            if (c.x == x && c.y == y) return true;
        }
    return false;
}

static Cell spawn_gem(Skate *s) {
    int nfree = 0;
    for (int y = 0; y < GR_H; y++)
        for (int x = 0; x < GR_W; x++) {
            bool f = !blocked(x, y) && !skate_occupied(s, x, y);
            for (int g = 0; g < 2; g++) f = f && !(s->gem[g].x == x && s->gem[g].y == y);
            nfree += f;
        }
    if (!nfree) return (Cell){-1, -1};
    int k = rng_int(&s->rng, nfree);
    for (int y = 0; y < GR_H; y++)
        for (int x = 0; x < GR_W; x++) {
            bool f = !blocked(x, y) && !skate_occupied(s, x, y);
            for (int g = 0; g < 2; g++) f = f && !(s->gem[g].x == x && s->gem[g].y == y);
            if (f && k-- == 0) return (Cell){(int8_t)x, (int8_t)y};
        }
    return (Cell){-1, -1};
}

void skate_new_round(Skate *s) {
    for (int k = 0; k < 2; k++) {
        Rider *r = &s->r[k];
        memset(r, 0, sizeof *r);
        r->len = 4;
        r->alive = true;
        int y = k == 0 ? GR_H / 2 - 3 : GR_H / 2 + 2;
        for (int i = 0; i < 4; i++) {
            int x = k == 0 ? 4 + i : GR_W - 5 - i;   // rider 0 from the left heading right, 1 from the right
            r->body[i] = (Cell){(int8_t)x, (int8_t)y};
        }
        r->dir = k == 0 ? DIR_RIGHT : DIR_LEFT;
        r->last_tail = r->body[0];
    }
    s->gem[0] = s->gem[1] = (Cell){-1, -1};
    s->gem[0] = spawn_gem(s);
    s->gem[1] = spawn_gem(s);
    s->speed = SK_BASE;
    s->acc = 0;
    s->round++;
    s->phase = SKP_READY;
    s->phase_t = 0;
    s->crashed = -1;
}

void skate_init(Skate *s, uint64_t seed, int mode) {
    memset(s, 0, sizeof *s);
    rng_seed(&s->rng, seed);
    s->mode = mode;
    s->winner = -1;
    skate_new_round(s);
}

void skate_turn(Skate *s, int who, int dir) {
    Rider *r = &s->r[who];
    if (dir < 0 || !r->alive) return;
    int last = r->nq ? r->queue[r->nq - 1] : r->dir;
    if (dir == last || dir == dir_opposite(last)) return;
    if (r->nq < 2) r->queue[r->nq++] = dir;
}

void skate_step(Skate *s, Events *ev) {
    Cell next[2];
    bool eat[2] = {false, false}, dead[2] = {false, false};
    for (int k = 0; k < 2; k++) {
        Rider *r = &s->r[k];
        if (r->nq) {
            int d = r->queue[0];
            r->queue[0] = r->queue[1];
            r->nq--;
            if (d != dir_opposite(r->dir)) r->dir = d;
        }
        Cell h = skate_head(r);
        next[k] = (Cell){(int8_t)(h.x + DIR_DX[r->dir]), (int8_t)(h.y + DIR_DY[r->dir])};
        for (int g = 0; g < 2; g++) eat[k] |= s->gem[g].x == next[k].x && s->gem[g].y == next[k].y;
    }
    for (int k = 0; k < 2; k++) {
        if (blocked(next[k].x, next[k].y)) { dead[k] = true; continue; }
        // bodies after this step: a tail that isn't growing moves out of the way
        for (int o = 0; o < 2 && !dead[k]; o++) {
            const Rider *r = &s->r[o];
            bool grows = r->grow > 0 || eat[o];
            for (int i = grows ? 0 : 1; i < r->len; i++) {
                Cell c = skate_seg(r, i);
                if (c.x == next[k].x && c.y == next[k].y) { dead[k] = true; break; }
            }
        }
    }
    // head to head: same cell, or swapping cells through each other
    Cell h0 = skate_head(&s->r[0]), h1 = skate_head(&s->r[1]);
    if ((next[0].x == next[1].x && next[0].y == next[1].y) ||
        (next[0].x == h1.x && next[0].y == h1.y && next[1].x == h0.x && next[1].y == h0.y))
        dead[0] = dead[1] = true;
    if (dead[0] || dead[1]) {
        for (int k = 0; k < 2; k++)
            if (dead[k]) {
                s->r[k].alive = false;
                Cell h = skate_head(&s->r[k]);
                ev_push(ev, EV_DIE, h.x + 0.5f, h.y + 0.5f, k);
            }
        s->crashed = dead[0] && dead[1] ? 2 : dead[0] ? 0 : 1;
        if (s->crashed < 2) {
            s->letters[s->crashed]++;
            s->rounds_won[1 - s->crashed]++;
        }
        if (s->crashed < 2 && s->letters[s->crashed] >= SK_LETTERS) {
            s->phase = SKP_MATCH;
            s->winner = 1 - s->crashed;
            ev_push(ev, EV_OVER, 0, 0, s->winner);
        } else {
            s->phase = SKP_ROUND;
        }
        s->phase_t = 0;
        return;
    }
    bool overtime = s->phase_t >= SK_OVERTIME;   // overtime: both ribbons grow every step until someone crashes
    for (int k = 0; k < 2; k++) {
        Rider *r = &s->r[k];
        if (overtime) r->grow = r->grow > 0 ? r->grow : 1;
        r->last_tail = skate_seg(r, 0);
        r->body[(r->tail + r->len) % GR_MAX] = next[k];
        if (r->grow > 0 || eat[k]) {
            if (r->grow > 0) r->grow--;
            r->len++;
        } else {
            r->tail = (r->tail + 1) % GR_MAX;
        }
        if (eat[k]) {
            s->gems[k]++;
            for (int g = 0; g < 2; g++)
                if (s->gem[g].x == next[k].x && s->gem[g].y == next[k].y) s->gem[g] = spawn_gem(s);
            r->grow += 1;   // two segments per gem: the arena fills up and rounds stay short
            ev_push(ev, EV_EAT, next[k].x + 0.5f, next[k].y + 0.5f, k);
        }
    }
}

void skate_tick(Skate *s, const Input *in, Events *ev) {
    s->time += GR_DT;
    s->phase_t += GR_DT;
    if (in) {
        if (in->turn >= 0) skate_turn(s, 0, in->turn);
        if (in->turn2 > 0) skate_turn(s, 1, in->turn2 - 1);
    }
    switch (s->phase) {
    case SKP_READY:
        if (s->phase_t >= 1.5f) { s->phase = SKP_PLAY; s->phase_t = 0; }
        return;
    case SKP_ROUND:
        if (s->phase_t >= 1.8f) skate_new_round(s);
        return;
    case SKP_MATCH:
        return;
    default: break;
    }
    if (s->speed < SK_MAX) s->speed += GR_DT * 0.12f;   // rounds speed up as they go
    s->acc += GR_DT * s->speed;
    while (s->acc >= 1.0f && s->phase == SKP_PLAY) {
        s->acc -= 1.0f;
        skate_step(s, ev);
    }
}

// CPU rider: BFS to the nearest gem through free cells (both bodies, minus tails that move), never into a cell the
// other head could also take next; otherwise the move with the most room
static int flood(const uint8_t *block, int sx, int sy) {
    static int16_t q[GR_MAX];
    uint8_t seen[GR_MAX];
    memcpy(seen, block, GR_MAX);
    int qh = 0, qt = 0, n = 0;
    if (seen[sy * GR_W + sx]) return 0;
    seen[sy * GR_W + sx] = 1;
    q[qt++] = (int16_t)(sy * GR_W + sx);
    while (qh < qt && n < 200) {
        int c = q[qh++], x = c % GR_W, y = c / GR_W;
        n++;
        for (int d = 0; d < 4; d++) {
            int nx = x + DIR_DX[d], ny = y + DIR_DY[d];
            if (blocked(nx, ny) || seen[ny * GR_W + nx]) continue;
            seen[ny * GR_W + nx] = 1;
            q[qt++] = (int16_t)(ny * GR_W + nx);
        }
    }
    return n;
}

int skate_autopilot(const Skate *s, int who, bool careless) {
    const Rider *me = &s->r[who], *them = &s->r[1 - who];
    uint8_t block[GR_MAX];
    memset(block, 0, sizeof block);
    for (int k = 0; k < 2; k++)
        for (int i = 1; i < s->r[k].len; i++) {
            Cell c = skate_seg(&s->r[k], i);
            block[c.y * GR_W + c.x] = 1;
        }
    Cell th = skate_head(them);
    for (int d = 0; d < 4; d++) {   // the other head's possible next cells are off limits
        int x = th.x + DIR_DX[d], y = th.y + DIR_DY[d];
        if (!blocked(x, y)) block[y * GR_W + x] = 1;
    }
    Cell h = skate_head(me);
    static int16_t q[GR_MAX];
    int8_t first[GR_MAX];
    uint8_t seen[GR_MAX];
    memcpy(seen, block, sizeof seen);
    seen[h.y * GR_W + h.x] = 1;
    int qh = 0, qt = 0, found = -1;
    for (int d = 0; d < 4; d++) {
        if (d == dir_opposite(me->dir)) continue;
        int x = h.x + DIR_DX[d], y = h.y + DIR_DY[d];
        if (blocked(x, y) || seen[y * GR_W + x]) continue;
        seen[y * GR_W + x] = 1;
        first[y * GR_W + x] = (int8_t)d;
        q[qt++] = (int16_t)(y * GR_W + x);
    }
    while (qh < qt && found < 0) {
        int c = q[qh++], x = c % GR_W, y = c / GR_W;
        for (int g = 0; g < 2; g++)
            if (s->gem[g].x == x && s->gem[g].y == y) found = first[c];
        for (int d = 0; d < 4; d++) {
            int nx = x + DIR_DX[d], ny = y + DIR_DY[d];
            if (blocked(nx, ny) || seen[ny * GR_W + nx]) continue;
            seen[ny * GR_W + nx] = 1;
            first[ny * GR_W + nx] = first[c];
            q[qt++] = (int16_t)(ny * GR_W + nx);
        }
    }
    int best = -1, best_room = -1;
    for (int d = 0; d < 4; d++) {
        if (d == dir_opposite(me->dir)) continue;
        int x = h.x + DIR_DX[d], y = h.y + DIR_DY[d];
        if (blocked(x, y) || block[y * GR_W + x]) continue;
        int room = flood(block, x, y);
        if (d == found && (careless || room > me->len + 4)) return d;
        if (room > best_room) { best_room = room; best = d; }
    }
    return best >= 0 ? best : me->dir;
}
