// Night Session - pure game logic. SPDX-License-Identifier: MIT
#include "night_logic.h"
#include <string.h>
#include <stdlib.h>

#include "night_parks.inc"

// ------------------------------------------------------------------------------------------- maze
static int wrapx(int x) { return ((x % NS_W) + NS_W) % NS_W; }

bool night_open(const Night *n, int face, int x, int y, bool drone) {
    (void)drone;
    if (y < 0 || y >= NS_H) return false;
    x = wrapx(x);
    return n->mz.tile[face][y][x] == T_PATH;
}

int night_open_dirs(const Night *n, int face, int x, int y, bool drone) {
    int k = 0;
    for (int d = 0; d < 4; d++) k += night_open(n, face, x + DIR_DX[d], y + DIR_DY[d], drone);
    return k;
}

static bool is_path_char(char c) { return c != '#' && c != 0; }

bool night_maze_valid(const char g[NS_H][NS_W + 1], bool front) {
    (void)front;
    for (int x = 0; x < NS_W; x++)
        if (g[0][x] != '#' || g[NS_H - 1][x] != '#') return false;
    for (int y = 0; y < NS_H; y++)
        if (g[y][0] != '#' || g[y][NS_W - 1] != '#') return false;
    int total = 0, sx = -1, sy = -1;
    for (int y = 0; y < NS_H; y++)
        for (int x = 0; x < NS_W; x++) {
            if (!is_path_char(g[y][x])) continue;
            total++;
            sx = x; sy = y;
            int nb = 0;
            for (int d = 0; d < 4; d++) {
                int nx = wrapx(x + DIR_DX[d]), ny = y + DIR_DY[d];
                if (ny < 0 || ny >= NS_H) continue;
                nb += is_path_char(g[ny][nx]);
            }
            if (nb < 2) return false;
        }
    if (!total) return false;
    static uint8_t seen[NS_H][NS_W];
    static int16_t q[NS_W * NS_H];
    memset(seen, 0, sizeof seen);
    int qh = 0, qt = 0, cnt = 0;
    q[qt++] = (int16_t)(sy * NS_W + sx);
    seen[sy][sx] = 1;
    while (qh < qt) {
        int c = q[qh++], x = c % NS_W, y = c / NS_W;
        cnt++;
        for (int d = 0; d < 4; d++) {
            int nx = wrapx(x + DIR_DX[d]), ny = y + DIR_DY[d];
            if (ny < 0 || ny >= NS_H || seen[ny][nx] || !is_path_char(g[ny][nx])) continue;
            seen[ny][nx] = 1;
            q[qt++] = (int16_t)(ny * NS_W + nx);
        }
    }
    return cnt == total;
}

// the generator (levels 3+): an open park, then features dropped in at random (a bowl, long ledges, boxes,
// 45-degree rails), each kept only if the park stays closed, connected and free of dead ends. Sparks go in lines
// along the features and as a ring in the bowl; never a uniform grid. Not mirrored.
static bool gen_ok(char g[NS_H][NS_W + 1]) { return night_maze_valid((const char (*)[NS_W + 1])g, true); }

static bool try_cells(char g[NS_H][NS_W + 1], const int (*c)[2], int n) {
    char save[NS_H][NS_W + 1];
    memcpy(save, g, sizeof save);
    for (int i = 0; i < n; i++) {
        int x = c[i][0], y = c[i][1];
        if (x < 2 || y < 2 || x > NS_W - 3 || y > NS_H - 3) { memcpy(g, save, sizeof save); return false; }
        g[y][x] = '#';
    }
    if (gen_ok(g)) return true;
    memcpy(g, save, sizeof save);
    return false;
}

static void spark_beside(char g[NS_H][NS_W + 1], const int (*c)[2], int n, int dx, int dy) {
    for (int i = 0; i < n; i++) {
        int x = c[i][0] + dx, y = c[i][1] + dy;
        if (x > 0 && y > 0 && x < NS_W - 1 && y < NS_H - 1 && g[y][x] == ' ') g[y][x] = '.';
    }
}

static bool free_cell(char g[NS_H][NS_W + 1], int x, int y) { return g[y][x] == ' ' || g[y][x] == '.'; }

static void gen_face(Rng *r, char g[NS_H][NS_W + 1]) {
    for (int y = 0; y < NS_H; y++) {
        for (int x = 0; x < NS_W; x++) g[y][x] = (x == 0 || y == 0 || x == NS_W - 1 || y == NS_H - 1) ? '#' : ' ';
        g[y][NS_W] = 0;
    }
    // one bowl: a coping ring with two or three gaps, floor sparks on the ring
    for (int tries = 0; tries < 40; tries++) {
        int w = 3 + rng_int(r, 3), h = 3 + rng_int(r, 2);
        int x0 = 2 + rng_int(r, NS_W - 4 - w), y0 = 2 + rng_int(r, NS_H - 4 - h);
        char save[NS_H][NS_W + 1];
        memcpy(save, g, sizeof save);
        for (int x = x0 - 1; x <= x0 + w; x++) { g[y0 - 1][x] = '#'; g[y0 + h][x] = '#'; }
        for (int y = y0 - 1; y <= y0 + h; y++) { g[y][x0 - 1] = '#'; g[y][x0 + w] = '#'; }
        for (int y = y0; y < y0 + h; y++)
            for (int x = x0; x < x0 + w; x++) g[y][x] = (x == x0 || y == y0 || x == x0 + w - 1 || y == y0 + h - 1) ? '*' : 'b';
        int gaps = 2 + rng_int(r, 2);
        for (int k = 0; k < gaps; k++) {
            int side = rng_int(r, 4);
            if (side == 0) g[y0 - 1][x0 + rng_int(r, w)] = ' ';
            else if (side == 1) g[y0 + h][x0 + rng_int(r, w)] = ' ';
            else if (side == 2) g[y0 + rng_int(r, h)][x0 - 1] = ' ';
            else g[y0 + rng_int(r, h)][x0 + w] = ' ';
        }
        if (gen_ok(g)) break;
        memcpy(g, save, sizeof save);
    }
    // features
    int placed = 0;
    for (int tries = 0; tries < 400 && placed < 13; tries++) {
        int c[8][2], n = 0, kind = rng_int(r, 10), x = 1 + rng_int(r, NS_W - 2), y = 1 + rng_int(r, NS_H - 2);
        int sdx = 0, sdy = 0;
        if (kind < 3) {            // ledge, horizontal
            n = 3 + rng_int(r, 5);
            for (int i = 0; i < n; i++) { c[i][0] = x + i; c[i][1] = y; }
            sdy = rng_int(r, 2) ? 1 : -1;
        } else if (kind < 5) {     // ledge, vertical
            n = 3 + rng_int(r, 4);
            for (int i = 0; i < n; i++) { c[i][0] = x; c[i][1] = y + i; }
            sdx = rng_int(r, 2) ? 1 : -1;
        } else if (kind < 8) {     // a 45-degree rail
            n = 3 + rng_int(r, 4);
            int dx = rng_int(r, 2) ? 1 : -1;
            for (int i = 0; i < n; i++) { c[i][0] = x + i * dx; c[i][1] = y + i; }
            sdx = dx; sdy = -1;
        } else {                   // a box
            int w = 2 + rng_int(r, 2), h = 1 + rng_int(r, 2);
            for (int j = 0; j < h; j++)
                for (int i = 0; i < w; i++) { c[n][0] = x + i; c[n][1] = y + j; n++; }
        }
        bool clear = true;   // keep one free cell around every new piece (no wall soup)
        for (int i = 0; i < n && clear; i++)
            for (int ddy = -1; ddy <= 1 && clear; ddy++)
                for (int ddx = -1; ddx <= 1; ddx++) {
                    int px = c[i][0] + ddx, py = c[i][1] + ddy;
                    bool own = false;
                    for (int k = 0; k < n; k++) own |= c[k][0] == px && c[k][1] == py;
                    if (!own && px > 0 && py > 0 && px < NS_W - 1 && py < NS_H - 1 && g[py][px] != ' ' && g[py][px] != '.') { clear = false; break; }
                }
        if (!clear || !try_cells(g, (const int (*)[2])c, n)) continue;
        placed++;
        if (sdx || sdy) spark_beside(g, (const int (*)[2])c, n, sdx, sdy);
    }
    // gems near the corners, two kickers
    const int corner[4][2] = {{1, 1}, {NS_W - 2, 1}, {NS_W - 2, NS_H - 2}, {1, NS_H - 2}};
    for (int k = 0; k < 4; k++)
        for (int d = 0; d < 30; d++) {
            int x = corner[k][0] + (k == 1 || k == 2 ? -1 : 1) * (d % 6), y = corner[k][1] + (k >= 2 ? -1 : 1) * (d / 6);
            if (free_cell(g, x, y)) { g[y][x] = 'o'; break; }
        }
    for (int k = 0, t = 0; k < 2 && t < 200; t++) {
        int x = 2 + rng_int(r, NS_W - 4), y = 2 + rng_int(r, NS_H - 4);
        if (g[y][x] == ' ') { g[y][x] = 'k'; k++; }
    }
}

static bool border_cell(char g[NS_H][NS_W + 1], int x, int y) {
    return g[y][x] == ' ' && (x == 1 || y == 1 || x == NS_W - 2 || y == NS_H - 2);
}

void night_gen(uint64_t seed, char out[2][NS_H][NS_W + 1]) {
    Rng r;
    rng_seed(&r, seed);
    gen_face(&r, out[0]);
    gen_face(&r, out[1]);
    // flip pads: three cells open on both sides, spread out
    int placed = 0;
    const int zones[3][2] = {{NS_W / 5, NS_H / 3}, {NS_W * 4 / 5, NS_H / 3}, {NS_W / 2, NS_H * 4 / 5}};
    for (int k = 0; k < 3; k++)
        for (int d = 0; d < 200; d++) {
            int x = zones[k][0] + (d % 9) - 4, y = zones[k][1] + (d / 9 % 7) - 3;
            if (x < 1 || y < 1 || x > NS_W - 2 || y > NS_H - 2) continue;
            if (free_cell(out[0], x, y) && free_cell(out[1], x, y)) { out[0][y][x] = out[1][y][x] = 'F'; placed++; break; }
        }
    (void)placed;
    // docks on the edges: 1,2 on the A side, 3,4 on the B side; the start near the middle of A
    const char dk[2][2] = {{'1', '2'}, {'3', '4'}};
    for (int f = 0; f < 2; f++)
        for (int k = 0; k < 2; k++)
            for (int d = 0; d < 400; d++) {
                int x = 1 + rng_int(&r, NS_W - 2), y = 1 + rng_int(&r, NS_H - 2);
                if ((k == 0) != (x < NS_W / 2)) continue;   // one dock on each half
                if (border_cell(out[f], x, y)) { out[f][y][x] = dk[f][k]; break; }
            }
    for (int d = 0; d < 300; d++) {
        int x = NS_W / 2 + (d % 11) - 5, y = NS_H / 2 + (d / 11 % 7) - 3;
        if (out[0][y][x] == ' ') { out[0][y][x] = 'P'; break; }
    }
}

static void parse_face(Night *n, int f, const char *const *rows) {
    NightMaze *m = &n->mz;
    for (int y = 0; y < NS_H; y++)
        for (int x = 0; x < NS_W; x++) {
            char c = rows[y][x];
            uint8_t t = T_PATH, it = I_NONE;
            switch (c) {
            case '#': t = T_WALL; break;
            case '.': it = I_SPARK; break;
            case 'o': it = I_CELL; break;
            case 'k': it = I_KICK; break;
            case '*': it = I_SPARK; m->bowl[f][y][x] = 1; break;
            case 'b': m->bowl[f][y][x] = 1; break;
            case 'F':
                it = I_PAD;
                if (f == 0 && m->npads < NS_PADS) { m->pads[m->npads][0] = x; m->pads[m->npads][1] = y; m->npads++; }
                break;
            case 'P': m->start_x = x; m->start_y = y; break;
            case '1': case '2': case '3': case '4': {
                int i = c - '1';
                m->docks[i][0] = x; m->docks[i][1] = y; m->docks[i][2] = f;
                break;
            }
            default: break;
            }
            m->tile[f][y][x] = t;
            m->item[f][y][x] = it;
            if (it == I_SPARK || it == I_CELL) n->sparks_left++;
        }
}

static void build_level(Night *n, int level) {
    memset(&n->mz, 0, sizeof n->mz);
    n->sparks_left = 0;
    int which = (level - 1) % 4;   // 1 Ollie, 2 Pop Shove-it, 3-4 generated; every 4th comes back to a hand-made one
    if (level == 1 || (level > 4 && which == 0)) {
        parse_face(n, 0, PARK_OLLIE_A);
        parse_face(n, 1, PARK_OLLIE_B);
    } else if (level == 2 || (level > 4 && which == 1)) {
        parse_face(n, 0, PARK_SHOVE_A);
        parse_face(n, 1, PARK_SHOVE_B);
    } else {
        char g[2][NS_H][NS_W + 1];
        night_gen(0xB05ULL * (uint64_t)level + 17, g);
        const char *a[NS_H], *b[NS_H];
        for (int y = 0; y < NS_H; y++) { a[y] = g[0][y]; b[y] = g[1][y]; }
        parse_face(n, 0, a);
        parse_face(n, 1, b);
    }
    NightMaze *m = &n->mz;
    m->sparks_total = n->sparks_left;
    const int cs[4][2] = {{0, 0}, {NS_W - 1, 0}, {NS_W - 1, NS_H - 1}, {0, NS_H - 1}};
    for (int f = 0; f < 2; f++)
        for (int k = 0; k < 4; k++) {
            int best = 1 << 30;
            for (int y = 0; y < NS_H; y++)
                for (int x = 0; x < NS_W; x++)
                    if (m->tile[f][y][x] == T_PATH) {
                        int d = (x - cs[k][0]) * (x - cs[k][0]) + (y - cs[k][1]) * (y - cs[k][1]);
                        if (d < best) { best = d; m->corners[f][k][0] = x; m->corners[f][k][1] = y; }
                    }
        }
}

float night_od_len(int level) { float s = 7.0f - 0.4f * (float)(level - 1); return s < 4.0f ? 4.0f : s; }

static float player_speed(const Night *n) {
    float s = 7.0f + 0.1f * (float)(n->level < 5 ? n->level : 5);
    if (n->boost_t > 0) s *= 1.35f;
    return n->od_t > 0 ? s * 1.2f : s;
}
static float drone_speed(const Night *n, const Drone *d) {
    if (d->spooked) return 4.0f;
    int l = n->level - 1;
    float s = 5.6f + 0.3f * (float)(l < 6 ? l : 6);
    if (d->kind == D_HALLPASS) s *= d->chase > 0 ? 1.05f : 0.9f;
    if (d->kind == D_WOBBLES) s *= 0.95f;
    return s;
}

static void reset_actors(Night *n) {
    NightMaze *m = &n->mz;
    n->p = (Mover){m->start_x, m->start_y, DIR_LEFT, 0, 0, false};
    n->want = DIR_NONE;
    n->on_pad = false;
    n->od_t = 0;
    n->ntrail = 0;
    n->last_pad[0] = n->last_pad[1] = -1;
    n->boost_t = 0;
    float k = 1.0f - 0.1f * (float)(n->level - 1);
    if (k < 0.4f) k = 0.4f;
    const float rel[NS_DRONES] = {1.2f, 4.0f, 2.2f, 6.0f};   // A dock 1, A dock 2, B dock 3, B dock 4
    for (int i = 0; i < NS_DRONES; i++) {
        Drone *d = &n->d[i];
        Rng keep = d->rng;
        memset(d, 0, sizeof *d);
        d->rng = keep;
        d->kind = i;
        d->state = DS_DOCK;
        d->timer = d->charge_len = rel[i] * k;
        d->m = (Mover){m->docks[i][0], m->docks[i][1], DIR_LEFT, 0, m->docks[i][2], false};
        d->wp = i;
        d->pad_lock = -1;
    }
}

void night_load_level(Night *n, int level) {
    n->level = level;
    build_level(n, level);
    n->sparks_eaten = 0;
    n->sticker_t = 0;
    n->sticker_done = false;
    n->meter = 0;
    n->bust_chain = 0;
    reset_actors(n);
    n->phase = NP_READY;
    n->phase_t = 0;
}

void night_init(Night *n, uint64_t seed, int level) {
    memset(n, 0, sizeof *n);
    rng_seed(&n->rng, seed);
    for (int i = 0; i < NS_DRONES; i++) rng_seed(&n->d[i].rng, seed * 31 + (uint64_t)i + 1);
    n->lives = 3;
    n->next_life = 10000;
    night_load_level(n, level < 1 ? 1 : level);
}

void night_pos(const Mover *m, float *x, float *y) {
    *x = (float)m->x + 0.5f + (float)DIR_DX[m->dir < 0 ? 0 : m->dir] * (m->moving ? m->t : 0);
    *y = (float)m->y + 0.5f + (float)DIR_DY[m->dir < 0 ? 0 : m->dir] * (m->moving ? m->t : 0);
}

static float wdist2(float ax, float ay, float bx, float by) {
    float dx = fabsf(ax - bx), dy = ay - by;
    if (dx > NS_W / 2.0f) dx = NS_W - dx;
    return dx * dx + dy * dy;
}

// ------------------------------------------------------------------------------------------- drones
static bool los(const Night *n, int face, int ax, int ay, int bx, int by, int maxd) {
    if (ay == by) {
        int d = abs(ax - bx);
        if (d > maxd) return false;
        int s = ax < bx ? 1 : -1;
        for (int x = ax; x != bx; x += s)
            if (n->mz.tile[face][ay][x] != T_PATH) return false;
        return true;
    }
    if (ax == bx) {
        int d = abs(ay - by);
        if (d > maxd) return false;
        int s = ay < by ? 1 : -1;
        for (int y = ay; y != by; y += s)
            if (n->mz.tile[face][y][ax] != T_PATH) return false;
        return true;
    }
    return false;
}

static void next_junction(const Night *n, int *tx, int *ty) {
    int x = n->p.x, y = n->p.y, d = n->p.dir;
    if (n->p.moving) { x = wrapx(x + DIR_DX[d]); y += DIR_DY[d]; }
    for (int k = 0; k < 12; k++) {
        if (night_open_dirs(n, n->p.face, x, y, true) >= 3) break;
        if (!night_open(n, n->p.face, x + DIR_DX[d], y + DIR_DY[d], true)) break;
        x = wrapx(x + DIR_DX[d]);
        y += DIR_DY[d];
    }
    *tx = x;
    *ty = y;
}

void night_drone_target(Night *n, Drone *d, int *tx, int *ty) {
    bool same = d->m.face == n->p.face;
    int px = n->p.x, py = n->p.y;
    switch (d->kind) {
    case D_HALLPASS:   // patrols the corners; chases only after seeing you down a straight line
        if (same && d->chase > 0) { *tx = px; *ty = py; return; }
        *tx = n->mz.corners[d->m.face][d->wp & 3][0];
        *ty = n->mz.corners[d->m.face][d->wp & 3][1];
        return;
    case D_TAILGATE:   // walks your exact route, a few steps behind
        if (!same) { *tx = n->last_pad[0] >= 0 ? n->last_pad[0] : px; *ty = n->last_pad[0] >= 0 ? n->last_pad[1] : py; return; }
        if (n->ntrail > 5) {
            const int *t = n->trail[(n->ntrail - 6) % NS_TRAIL];
            if (t[2] == d->m.face) { *tx = t[0]; *ty = t[1]; return; }
        }
        *tx = px; *ty = py;
        return;
    case D_CUTBACK:    // heads for the junction you're about to reach; up close it just goes for you
        if (!same) { *tx = n->last_pad[0] >= 0 ? n->last_pad[0] : px; *ty = n->last_pad[0] >= 0 ? n->last_pad[1] : py; return; }
        if (abs(d->m.x - px) + abs(d->m.y - py) <= 3) { *tx = px; *ty = py; return; }
        next_junction(n, tx, ty);
        return;
    default:           // Wobbles: drifts toward you, but only about half the time
        if (same) { *tx = px; *ty = py; }
        else { *tx = n->mz.corners[d->m.face][d->wp & 3][0]; *ty = n->mz.corners[d->m.face][d->wp & 3][1]; }
        return;
    }
}

int night_drone_choose(Night *n, Drone *d) {
    int opts[4], no = 0;
    for (int k = 0; k < 4; k++) {
        if (k == dir_opposite(d->m.dir)) continue;
        if (night_open(n, d->m.face, d->m.x + DIR_DX[k], d->m.y + DIR_DY[k], true)) opts[no++] = k;
    }
    if (!no) return dir_opposite(d->m.dir);
    if (no == 1) return opts[0];
    float px, py;
    night_pos(&n->p, &px, &py);
    if (d->spooked) {
        if (rng_int(&d->rng, 4) == 0) return opts[rng_int(&d->rng, no)];
        int best = opts[0];
        float bd = -1;
        for (int i = 0; i < no; i++) {
            float dd = wdist2(d->m.x + DIR_DX[opts[i]] + 0.5f, d->m.y + DIR_DY[opts[i]] + 0.5f, px, py);
            if (dd > bd) { bd = dd; best = opts[i]; }
        }
        return best;
    }
    if (d->kind == D_WOBBLES && rng_int(&d->rng, 100) >= 55) return opts[rng_int(&d->rng, no)];
    int tx, ty;
    night_drone_target(n, d, &tx, &ty);
    d->tx = tx;
    d->ty = ty;
    int best = opts[0];
    float bd = 1e9f;
    for (int i = 0; i < no; i++) {
        float dd = wdist2(d->m.x + DIR_DX[opts[i]] + 0.5f, d->m.y + DIR_DY[opts[i]] + 0.5f, tx + 0.5f, ty + 0.5f);
        if (dd < bd - 1e-4f) { bd = dd; best = opts[i]; }
    }
    return best;
}

static void drone_arrive(Night *n, Drone *d, Events *ev) {
    NightMaze *m = &n->mz;
    int x = d->m.x, y = d->m.y;
    if (d->kind == D_HALLPASS || d->kind == D_WOBBLES) {
        int cx = m->corners[d->m.face][d->wp & 3][0], cy = m->corners[d->m.face][d->wp & 3][1];
        if (abs(cx - x) + abs(cy - y) <= 1) d->wp = (d->wp + 1) & 3;
    }
    if (m->item[d->m.face][y][x] == I_PAD) {
        int idx = y * NS_W + x;
        if (d->pad_lock != idx) {
            bool flip = false;
            if (d->kind == D_TAILGATE || d->kind == D_CUTBACK) flip = d->m.face != n->p.face;
            else if (d->kind == D_WOBBLES) flip = rng_int(&d->rng, 100) < 35;
            if (flip) {
                d->m.face ^= 1;
                d->pad_lock = idx;
                ev_push(ev, EV_FLIP, x + 0.5f, y + 0.5f, 100 + d->kind);
            }
        }
    } else {
        d->pad_lock = -1;
    }
}

static void move_drone(Night *n, Drone *d, Events *ev) {
    float dist = drone_speed(n, d) * NS_DT;
    if (!d->m.moving) { d->m.moving = true; d->m.dir = night_drone_choose(n, d); }
    d->m.t += dist;
    while (d->m.t >= 1.0f) {
        d->m.t -= 1.0f;
        d->m.x = wrapx(d->m.x + DIR_DX[d->m.dir]);
        d->m.y += DIR_DY[d->m.dir];
        drone_arrive(n, d, ev);
        d->m.dir = night_drone_choose(n, d);
    }
}

// ------------------------------------------------------------------------------------------- player
static void push_trail(Night *n) {
    int *t = n->trail[n->ntrail % NS_TRAIL];
    t[0] = n->p.x; t[1] = n->p.y; t[2] = n->p.face;
    n->ntrail++;
}

static void add_score(Night *n, int pts, Events *ev) {
    n->score += pts;
    if (n->score >= n->next_life) {
        n->lives++;
        n->next_life += n->next_life < 20000 ? 10000 : 20000;
        ev_push(ev, EV_LIFE, 0, 0, n->lives);
    }
}

static bool player_arrive(Night *n, Events *ev) {
    NightMaze *m = &n->mz;
    int f = n->p.face, x = n->p.x, y = n->p.y;
    push_trail(n);
    uint8_t *it = &m->item[f][y][x];
    if (*it == I_SPARK) {
        *it = I_NONE;
        n->sparks_left--;
        n->sparks_eaten++;
        add_score(n, n->od_t > 0 ? 20 : 10, ev);
        ev_push(ev, EV_EAT, x + 0.5f, y + 0.5f, 0);
    } else if (*it == I_CELL) {
        *it = I_NONE;
        n->sparks_left--;
        add_score(n, n->meter >= 4 ? 100 : 50, ev);
        if (n->meter < 4) n->meter++;
        ev_push(ev, EV_BONUS, x + 0.5f, y + 0.5f, n->meter);
    }
    if (*it == I_KICK) {
        n->boost_t = 0.9f;
        ev_push(ev, EV_HIT, x + 0.5f, y + 0.5f, 300 + n->p.dir);
    }
    if (n->sticker_t > 0 && f == 0 && x == m->start_x && y == m->start_y) {
        n->sticker_t = 0;
        add_score(n, 500, ev);
        ev_push(ev, EV_BONUS, x + 0.5f, y + 0.5f, 500);
    }
    if (!n->sticker_done && n->sparks_eaten * 2 >= m->sparks_total) { n->sticker_done = true; n->sticker_t = 9.0f; }
    if (*it == I_PAD) {
        if (!n->on_pad) {
            n->on_pad = true;
            n->phase = NP_FLIP;
            n->phase_t = 0;
            n->flip_t = 0;
            n->flip_to = f ^ 1;
            n->last_pad[0] = x; n->last_pad[1] = y; n->last_pad[2] = f;
            ev_push(ev, EV_FLIP, x + 0.5f, y + 0.5f, n->flip_to);
            return true;
        }
    } else {
        n->on_pad = false;
    }
    return false;
}

static void move_player(Night *n, Events *ev) {
    Mover *p = &n->p;
    int w = n->want;
    if (!p->moving) {
        if (w >= 0 && night_open(n, p->face, p->x + DIR_DX[w], p->y + DIR_DY[w], false)) {
            p->dir = w;
            p->moving = true;
            p->t = 0;
        } else return;
    } else if (w >= 0 && w == dir_opposite(p->dir)) {
        // instant reversal: we are now leaving the tile ahead, the other way
        p->x = wrapx(p->x + DIR_DX[p->dir]);
        p->y += DIR_DY[p->dir];
        p->t = 1.0f - p->t;
        p->dir = w;
    }
    p->t += player_speed(n) * NS_DT;
    while (p->t >= 1.0f) {
        p->t -= 1.0f;
        p->x = wrapx(p->x + DIR_DX[p->dir]);
        p->y += DIR_DY[p->dir];
        bool flipped = player_arrive(n, ev);
        w = n->want;
        if (w >= 0 && night_open(n, p->face, p->x + DIR_DX[w], p->y + DIR_DY[w], false)) p->dir = w;
        if (!night_open(n, flipped ? n->flip_to : p->face, p->x + DIR_DX[p->dir], p->y + DIR_DY[p->dir], false)) {
            p->moving = false;
            p->t = 0;
            break;
        }
        if (flipped) { p->t = 0; break; }
    }
}

// ------------------------------------------------------------------------------------------- tick
static void die(Night *n, Events *ev) {
    float x, y;
    night_pos(&n->p, &x, &y);
    n->phase = NP_DYING;
    n->phase_t = 0;
    n->lives--;
    for (int i = 0; i < NS_DRONES; i++) n->d[i].spooked = false;
    n->od_t = 0;
    ev_push(ev, EV_DIE, x, y, n->lives);
}

void night_tick(Night *n, const Input *in, Events *ev) {
    n->time += NS_DT;
    n->phase_t += NS_DT;
    if (in && in->turn >= 0) n->want = in->turn;
    switch (n->phase) {
    case NP_READY:
        if (n->phase_t >= 1.6f) { n->phase = NP_PLAY; n->phase_t = 0; }
        return;
    case NP_FLIP:
        n->flip_t = n->phase_t / 0.45f;
        if (n->flip_t >= 1.0f) {
            n->p.face = n->flip_to;
            push_trail(n);
            n->flip_t = 0;
            n->phase = NP_PLAY;
            n->phase_t = 0;
            if (!night_open(n, n->p.face, n->p.x + DIR_DX[n->p.dir], n->p.y + DIR_DY[n->p.dir], false)) n->p.moving = false;
        }
        return;
    case NP_DYING:
        if (n->phase_t >= 1.6f) {
            if (n->lives <= 0) {
                n->phase = NP_OVER;
                n->phase_t = 0;
                ev_push(ev, EV_OVER, 0, 0, n->score);
            } else {
                reset_actors(n);
                n->phase = NP_READY;
                n->phase_t = 0.4f;
            }
        }
        return;
    case NP_CLEAR:
        if (n->phase_t >= 2.4f) night_load_level(n, n->level + 1);
        return;
    case NP_OVER:
        return;
    default: break;
    }
    // ---- play
    if (in && in->pressed[ACT_A] && n->meter >= 4 && n->od_t <= 0) {
        n->od_t = night_od_len(n->level);
        n->meter = 0;
        n->bust_chain = 0;
        for (int i = 0; i < NS_DRONES; i++) {
            Drone *d = &n->d[i];
            if (d->state != DS_ACTIVE) continue;
            d->spooked = true;
            if (d->m.moving) {   // they flinch: turn around on the spot
                d->m.x = wrapx(d->m.x + DIR_DX[d->m.dir]);
                d->m.y += DIR_DY[d->m.dir];
                d->m.t = 1.0f - d->m.t;
                d->m.dir = dir_opposite(d->m.dir);
            }
        }
        float x, y;
        night_pos(&n->p, &x, &y);
        ev_push(ev, EV_POWER, x, y, 0);
    }
    if (n->od_t > 0) {
        n->od_t -= NS_DT;
        if (n->od_t <= 0) {
            n->od_t = 0;
            for (int i = 0; i < NS_DRONES; i++) n->d[i].spooked = false;
        }
    }
    if (n->sticker_t > 0) n->sticker_t = fmaxf(0, n->sticker_t - NS_DT);
    if (n->boost_t > 0) n->boost_t = fmaxf(0, n->boost_t - NS_DT);
    move_player(n, ev);
    if (n->phase != NP_PLAY) return;   // a flip started
    for (int i = 0; i < NS_DRONES; i++) {
        Drone *d = &n->d[i];
        switch (d->state) {
        case DS_DOCK:   // charging: launches straight from its dock into the park
            d->timer -= NS_DT;
            if (d->timer <= 0) {
                d->state = DS_ACTIVE;
                d->m = (Mover){n->mz.docks[i][0], n->mz.docks[i][1], DIR_LEFT, 0, n->mz.docks[i][2], false};
                d->m.dir = night_drone_choose(n, d);
                d->m.moving = true;
                ev_push(ev, EV_HIT, d->m.x + 0.5f, d->m.y + 0.5f, 400 + i);
            }
            break;
        case DS_GONE:
            d->timer -= NS_DT;
            if (d->timer <= 0) {
                d->state = DS_DOCK;
                d->timer = d->charge_len = 1.6f;
                d->spooked = false;
                d->m = (Mover){n->mz.docks[i][0], n->mz.docks[i][1], DIR_LEFT, 0, n->mz.docks[i][2], false};
            }
            break;
        default:
            if (d->kind == D_HALLPASS) {
                if (d->chase > 0) d->chase -= NS_DT;
                if (d->m.face == n->p.face && los(n, d->m.face, d->m.x, d->m.y, n->p.x, n->p.y, 9)) {
                    if (d->chase <= 0) ev_push(ev, EV_TURN, d->m.x + 0.5f, d->m.y + 0.5f, 200);
                    d->chase = 3.5f;
                }
            }
            move_drone(n, d, ev);
            break;
        }
    }
    // ---- contact
    float px, py;
    night_pos(&n->p, &px, &py);
    for (int i = 0; i < NS_DRONES; i++) {
        Drone *d = &n->d[i];
        if (d->state != DS_ACTIVE || d->m.face != n->p.face) continue;
        float dx, dy;
        night_pos(&d->m, &dx, &dy);
        if (wdist2(px, py, dx, dy) < 0.62f * 0.62f) {
            if (d->spooked) {
                int pts = 200 << (n->bust_chain < 3 ? n->bust_chain : 3);
                n->bust_chain++;
                add_score(n, pts, ev);
                d->state = DS_GONE;
                d->timer = 2.5f;
                ev_push(ev, EV_BUST, dx, dy, pts);
            } else {
                die(n, ev);
                return;
            }
        }
    }
    if (n->sparks_left <= 0) {
        n->phase = NP_CLEAR;
        n->phase_t = 0;
        int bonus = 500 + 250 * n->level;
        add_score(n, bonus, ev);
        ev_push(ev, EV_LEVEL, 0, 0, bonus);
    }
}

// ------------------------------------------------------------------------------------------- autopilot
int night_autopilot(Night *n, bool *send) {
    *send = false;
    if (n->phase != NP_PLAY) return DIR_NONE;
    int f = n->p.face;
    static uint8_t danger[NS_H][NS_W];
    memset(danger, 0, sizeof danger);
    int near = 99;
    for (int i = 0; i < NS_DRONES; i++) {
        Drone *d = &n->d[i];
        if (d->state != DS_ACTIVE || d->m.face != f) continue;
        int dd = abs(d->m.x - n->p.x) + abs(d->m.y - n->p.y);
        if (!d->spooked && dd < near) near = dd;
        if (d->spooked) continue;
        for (int y = d->m.y - 2; y <= d->m.y + 2; y++)
            for (int x = d->m.x - 2; x <= d->m.x + 2; x++)
                if (y >= 0 && y < NS_H && abs(x - d->m.x) + abs(y - d->m.y) <= 2) danger[y][wrapx(x)] = 1;
    }
    if (n->meter >= 4 && n->od_t <= 0 && near <= 4) *send = true;
    static int16_t q[NS_W * NS_H];
    static int8_t first[NS_H][NS_W];
    static uint8_t seen[NS_H][NS_W];
    memset(seen, 0, sizeof seen);
    int qh = 0, qt = 0;
    int sx = n->p.x, sy = n->p.y;
    if (n->p.moving && n->p.t >= 0.5f) { sx = wrapx(sx + DIR_DX[n->p.dir]); sy += DIR_DY[n->p.dir]; }
    seen[sy][sx] = 1;
    if (sx != n->p.x || sy != n->p.y) {   // the tile ahead is itself worth reaching: keep going
        uint8_t it = n->mz.item[f][sy][sx];
        bool pads_first = n->demo_pads && !n->on_pad;
        if ((pads_first && it == I_PAD) || (!pads_first && (it == I_SPARK || it == I_CELL))) return n->p.dir;
    }
    for (int d = 0; d < 4; d++) {
        int nx = wrapx(sx + DIR_DX[d]), ny = sy + DIR_DY[d];
        if (!night_open(n, f, nx, ny, false) || seen[ny][nx] || danger[ny][nx]) continue;
        seen[ny][nx] = 1;
        first[ny][nx] = (int8_t)d;
        q[qt++] = (int16_t)(ny * NS_W + nx);
    }
    int goal_pad = -1;
    while (qh < qt) {
        int c = q[qh++], x = c % NS_W, y = c / NS_W;
        uint8_t it = n->mz.item[f][y][x];
        bool spooked_here = false;
        for (int i = 0; i < NS_DRONES; i++)
            if (n->d[i].spooked && n->d[i].state == DS_ACTIVE && n->d[i].m.face == f && n->d[i].m.x == x && n->d[i].m.y == y) spooked_here = true;
        bool pads_first = n->demo_pads && !n->on_pad;
        if (it == I_PAD && pads_first) return first[y][x];
        if (!pads_first && (it == I_SPARK || it == I_CELL || spooked_here)) return first[y][x];
        if (it == I_PAD && goal_pad < 0) goal_pad = first[y][x];
        for (int d = 0; d < 4; d++) {
            int nx = wrapx(x + DIR_DX[d]), ny = y + DIR_DY[d];
            if (!night_open(n, f, nx, ny, false) || seen[ny][nx] || danger[ny][nx]) continue;
            seen[ny][nx] = 1;
            first[ny][nx] = first[y][x];
            q[qt++] = (int16_t)(ny * NS_W + nx);
        }
    }
    if (goal_pad >= 0) return goal_pad;
    // boxed in: the open way that ends farthest from the nearest drone
    int best = n->p.dir;
    float bd = -1;
    for (int d = 0; d < 4; d++) {
        int nx = wrapx(sx + DIR_DX[d]), ny = sy + DIR_DY[d];
        if (!night_open(n, f, nx, ny, false)) continue;
        float m = 1e9f;
        for (int i = 0; i < NS_DRONES; i++) {
            Drone *dr = &n->d[i];
            if (dr->state != DS_ACTIVE || dr->m.face != f || dr->spooked) continue;
            float dd = wdist2(nx + 0.5f, ny + 0.5f, dr->m.x + 0.5f, dr->m.y + 0.5f);
            if (dd < m) m = dd;
        }
        if (m > bd) { bd = m; best = d; }
    }
    return best;
}
