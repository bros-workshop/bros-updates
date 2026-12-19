// Night Session: the view (neon-glass two-faced maze, drones, the flip). SPDX-License-Identifier: MIT
#include "game.h"
#include "night_logic.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define TRAIL 22
typedef struct {
    Night n;
    Fx fx;
    float trail[TRAIL][2];
    int ntrail;
    int trail_face;
    float spot[NS_DRONES];    // Hallpass "spotted" flash
    float bust_flash;
    float pad_pulse[NS_PADS];
    float od_flash;
    uint8_t walls[2][NS_H][NS_W];
    int bowls[2][4][4];   // per face: bowl bounding boxes (x0, y0, x1, y1)
    int nbowls[2];
} NightView;

static const char *level_name(int level) {
    static char b[32];
    if (level == 1) return "Ollie";
    if (level == 2) return "Pop Shove-it";
    if ((level - 1) % 4 == 0) return "Ollie";
    if ((level - 1) % 4 == 1) return "Pop Shove-it";
    snprintf(b, sizeof b, "Night spot %d", level);
    return b;
}

static void sync_walls(NightView *v) {
    for (int f = 0; f < 2; f++) {
        for (int y = 0; y < NS_H; y++)
            for (int x = 0; x < NS_W; x++) v->walls[f][y][x] = v->n.mz.tile[f][y][x] == T_WALL;
        // bowls: bounding boxes of the connected bowl-floor regions
        uint8_t seen[NS_H][NS_W] = {{0}};
        v->nbowls[f] = 0;
        for (int y = 0; y < NS_H; y++)
            for (int x = 0; x < NS_W; x++) {
                if (!v->n.mz.bowl[f][y][x] || seen[y][x] || v->nbowls[f] >= 4) continue;
                int st[NS_W * NS_H][2], ns = 0, b[4] = {x, y, x, y};
                st[ns][0] = x; st[ns][1] = y; ns++;
                seen[y][x] = 1;
                while (ns) {
                    ns--;
                    int cx = st[ns][0], cy = st[ns][1];
                    if (cx < b[0]) b[0] = cx;
                    if (cy < b[1]) b[1] = cy;
                    if (cx > b[2]) b[2] = cx;
                    if (cy > b[3]) b[3] = cy;
                    for (int d = 0; d < 4; d++) {
                        int nx = cx + DIR_DX[d], ny = cy + DIR_DY[d];
                        if (nx < 0 || ny < 0 || nx >= NS_W || ny >= NS_H || seen[ny][nx] || !v->n.mz.bowl[f][ny][nx]) continue;
                        seen[ny][nx] = 1;
                        st[ns][0] = nx; st[ns][1] = ny; ns++;
                    }
                }
                memcpy(v->bowls[f][v->nbowls[f]++], b, sizeof b);
            }
    }
}

static void *create(uint64_t seed, int mode) {
    NightView *v = calloc(1, sizeof *v);
    night_init(&v->n, seed, 1 + mode * 2);
    v->n.demo_pads = getenv("ARCADE_DEMO_PADS") != NULL;
    fx_init(&v->fx, seed);
    sync_walls(v);
    return v;
}
static void destroy(void *p) { free(p); }

static Col drone_col(const Palette *P, int kind) {
    static const int stop[NS_DRONES] = {0, 1, 3, 5};
    return pal_stop(P, P->n >= 6 ? stop[kind] : kind);
}
static Col face_col(const Palette *P, int face) { return face ? P->accent2 : P->accent; }

static void tick(void *p, const Input *in, Events *ev) {
    NightView *v = p;
    Night *n = &v->n;
    int level0 = n->level;
    int n0 = ev->n;
    night_tick(n, in, ev);
    if (n->level != level0) sync_walls(v);
    fx_update(&v->fx, NS_DT);
    for (int i = 0; i < NS_DRONES; i++) v->spot[i] = fmaxf(0, v->spot[i] - NS_DT * 2.0f);
    v->od_flash = fmaxf(0, v->od_flash - NS_DT * 2.0f);
    for (int i = 0; i < NS_PADS; i++) v->pad_pulse[i] = fmaxf(0, v->pad_pulse[i] - NS_DT * 2.5f);
    // trail of continuous positions
    float px, py;
    night_pos(&n->p, &px, &py);
    if (v->trail_face != n->p.face || n->phase == NP_READY) { v->ntrail = 0; v->trail_face = n->p.face; }
    if (n->phase == NP_PLAY) {
        bool far = v->ntrail && (fabsf(v->trail[0][0] - px) > 2 || fabsf(v->trail[0][1] - py) > 2);
        if (far) v->ntrail = 0;
        memmove(v->trail[1], v->trail[0], sizeof(float) * 2 * (TRAIL - 1));
        v->trail[0][0] = px;
        v->trail[0][1] = py;
        if (v->ntrail < TRAIL) v->ntrail++;
    }
    const Palette *P = &game_pal;
    for (int i = n0; i < ev->n; i++) {
        Event *e = &ev->e[i];
        switch (e->type) {
        case EV_EAT: fx_sparks(&v->fx, e->x, e->y, 3, col_white_hot(pal_rainbow(P, e->x / NS_W * 0.8f), 0.3f), 4.0f, 0.25f); break;
        case EV_BONUS:
            fx_ring(&v->fx, e->x, e->y, pal_rainbow(P, n->time * 0.2f), 1.8f, 0.5f);
            fx_sparks(&v->fx, e->x, e->y, 16, pal_rainbow(P, n->time * 0.2f), 7.0f, 0.5f);
            if (e->value == 500) fx_text(&v->fx, e->x, e->y - 0.6f, "+500", col(1, 1, 1, 1));
            break;
        case EV_POWER:
            v->od_flash = 1;
            fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 6.0f, 0.7f);
            for (int k = 0; k < 7; k++) fx_sparks(&v->fx, e->x, e->y, 6, pal_stop(P, k), 11.0f, 0.6f);
            break;
        case EV_BUST: {
            char b[16];
            snprintf(b, sizeof b, "+%d", e->value);
            fx_shards(&v->fx, e->x, e->y, 14, col(0.85f, 0.92f, 1, 1), 6.0f, 0.5f);
            fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 2.2f, 0.45f);
            fx_text(&v->fx, e->x, e->y - 0.5f, b, col(1, 1, 1, 1));
            break;
        }
        case EV_DIE:
            fx_shards(&v->fx, e->x, e->y, 22, col(1, 1, 1, 1), 7.0f, 0.55f);
            for (int k = 0; k < 7; k++) fx_sparks(&v->fx, e->x, e->y, 5, pal_stop(P, k), 8.0f, 0.9f);
            fx_ring(&v->fx, e->x, e->y, P->bad, 3.0f, 0.8f);
            v->ntrail = 0;
            break;
        case EV_FLIP:
            for (int k = 0; k < n->mz.npads; k++)
                if (fabsf(n->mz.pads[k][0] + 0.5f - e->x) < 0.1f && fabsf(n->mz.pads[k][1] + 0.5f - e->y) < 0.1f) v->pad_pulse[k] = 1;
            if (e->value < 100) fx_ring(&v->fx, e->x, e->y, col(1, 1, 1, 1), 1.6f, 0.4f);
            break;
        case EV_HIT:
            if (e->value >= 400) {   // a drone launches from its dock
                fx_ring(&v->fx, e->x, e->y, drone_col(P, e->value - 400), 1.4f, 0.45f);
                fx_sparks(&v->fx, e->x, e->y, 10, drone_col(P, e->value - 400), 5.0f, 0.4f);
            } else if (e->value >= 300) {   // a kicker: a burst of speed lines
                fx_sparks(&v->fx, e->x, e->y, 12, pal_stop(P, 1), 7.0f, 0.35f);
            }
            break;
        case EV_TURN:
            if (e->value == 200) {
                v->spot[D_HALLPASS] = 1;
                fx_ring(&v->fx, e->x, e->y, drone_col(P, D_HALLPASS), 1.3f, 0.35f);
            }
            break;
        case EV_LEVEL:
            for (int k = 0; k < 40; k++) fx_sparks(&v->fx, 1.5f + (float)(k % 10) * 2.6f, 2.0f + (float)(k / 10) * 3.2f, 3, pal_stop(P, k), 5.0f, 0.9f);
            break;
        default: break;
        }
    }
}

static void autopilot(void *p, Input *in) {
    NightView *v = p;
    bool send = false;
    int d = night_autopilot(&v->n, &send);
    in->turn = d;
    in->pressed[ACT_A] = send;
}

static void geom(Rect r, float *cell, float *ox, float *oy) {
    *cell = fminf(r.w / (NS_W + 0.6f), r.h / (NS_H + 0.6f));
    *ox = r.x + (r.w - NS_W * *cell) / 2;
    *oy = r.y + (r.h - NS_H * *cell) / 2;
}

// a quad-rotor drone: a small octagonal body with a visor, four glowing rotors on the diagonals
static void draw_drone(Gfx *G, const Palette *P, const Night *n, const Drone *d, float x, float y, float cell, float t, float spot, float alpha, bool ghost, float dens) {
    Col c = drone_col(P, d->kind);
    bool spooked = d->spooked && n->od_t > 0;
    if (spooked) {
        bool late = n->od_t < 1.5f && fmodf(n->od_t, 0.3f) < 0.15f;
        c = late ? c : col(0.80f, 0.90f, 1.0f, 1);
    }
    bool docked = d->state == DS_DOCK;
    float hover = docked ? 0 : sinf(t * 3.0f + d->kind * 1.7f) * cell * 0.025f;
    y += hover;
    float arm = cell * 0.27f, rr = cell * 0.14f;
    if (ghost) {   // on the other side: seen faintly through the glass
        Shape s = shape(SH_OCT, x, y, cell * 0.20f, cell * 0.20f);
        s.type = SH_OCT + 16 * SF_HOLLOW;
        s.edge = col_a(c, 0.35f * alpha);
        s.ew = 1.0f * dens;
        gfx_push(G, &s);
        for (int k = 0; k < 4; k++) {
            float a = 0.785398f + k * 1.570796f;
            Shape ring = shape(SH_RING, x + cosf(a) * arm, y + sinf(a) * arm, rr + 2, rr + 2);
            ring.p1 = rr * 0.8f;
            ring.ew = 1.0f * dens;
            ring.edge = col_a(c, 0.25f * alpha);
            gfx_push(G, &ring);
        }
        return;
    }
    gfx_glow(G, x, y, cell * 0.8f, col_a(c, (docked ? 0.06f : 0.11f) * alpha));
    // arms, then rotors (ring + a spinning blade), then the body on top
    for (int k = 0; k < 4; k++) {
        float a = 0.785398f + k * 1.570796f;
        float rx = x + cosf(a) * arm, ry = y + sinf(a) * arm;
        Shape armc = shape(SH_CAPSULE, (x + rx) / 2, (y + ry) / 2, arm / 2 + 1.0f * dens, 1.0f * dens);
        armc.rc = cosf(a); armc.rs = sinf(a);
        armc.fill = col_a(col_mix(P->bg, c, 0.45f), alpha);
        gfx_push(G, &armc);
        float spin = (docked ? 4.0f : (spooked ? 14.0f : 38.0f)) * t + k * 0.9f;
        Shape blade = shape(SH_CAPSULE, rx, ry, rr * 0.95f, 0.9f * dens);
        blade.rc = cosf(spin); blade.rs = sinf(spin);
        blade.fill = col_a(col_white_hot(c, 0.4f), 0.55f * alpha);
        gfx_push(G, &blade);
        Shape ring = shape(SH_RING, rx, ry, rr + 3, rr + 3);
        ring.p1 = rr;
        ring.ew = 1.4f * dens;
        ring.edge = col_a(c, (docked ? 0.6f : 1.0f) * alpha);
        ring.glow = (docked ? 1.5f : 3.0f) * dens;
        gfx_push(G, &ring);
    }
    Shape s = shape(SH_OCT, x, y, cell * 0.20f, cell * 0.20f);
    s.fill = col_a(col_mix(P->bg, c, spooked ? 0.10f : 0.25f), 0.95f * alpha);
    s.edge = col_a(c, (spooked ? 0.9f : 1.1f) * alpha);
    s.ew = 1.5f * dens;
    s.glow = 3 * dens;
    gfx_push(G, &s);
    // the visor shows the habit and faces where it's heading
    int dir = d->m.dir < 0 ? DIR_RIGHT : d->m.dir;
    float hx = (float)DIR_DX[dir], hy = (float)DIR_DY[dir], r = cell * 0.20f;
    float vx = x + hx * r * 0.35f, vy = y + hy * r * 0.35f;
    Col vc = col_white_hot(c, 0.55f + 0.45f * spot);
    float vk = alpha * (docked ? 0.6f : 1.0f + spot);
    if (spooked) {
        for (int k = -1; k <= 1; k++) {
            Shape w = shape(SH_CIRCLE, x + k * r * 0.4f, y + ((k & 1) ? -1 : 1) * r * 0.12f, r * 0.12f, r * 0.12f);
            w.fill = col_a(col(1, 1, 1, 1), 0.9f * alpha);
            gfx_push(G, &w);
        }
        return;
    }
    switch (d->kind) {
    case D_HALLPASS: {   // a wide visor bar across the heading
        Shape b = shape(SH_CAPSULE, vx, vy, r * 0.72f, r * 0.17f);
        b.rc = -hy; b.rs = hx;
        if (hx == 0) { b.rc = 1; b.rs = 0; }
        b.fill = col_a(vc, vk); b.edge = col_a(c, vk); b.glow = (3 + 6 * spot) * dens;
        gfx_push(G, &b);
        break;
    }
    case D_TAILGATE:     // twin headlights
        for (int k = -1; k <= 1; k += 2) {
            Shape b = shape(SH_CIRCLE, vx - hy * r * 0.42f * k, vy + hx * r * 0.42f * k, r * 0.19f, r * 0.19f);
            b.fill = col_a(vc, vk); b.edge = col_a(c, vk); b.glow = 3 * dens;
            gfx_push(G, &b);
        }
        break;
    case D_CUTBACK: {    // a chevron pointing the way it's cutting
        Shape b = shape(SH_KITE, vx, vy, r * 0.62f, r * 0.62f);
        b.rc = hx; b.rs = hy;
        b.fill = col_a(vc, vk); b.edge = col_a(c, vk); b.glow = 3 * dens;
        gfx_push(G, &b);
        break;
    }
    default: {           // Wobbles: a little orbiting light
        float a = t * 5.0f;
        Shape b = shape(SH_CIRCLE, x + cosf(a) * r * 0.45f, y + sinf(a) * r * 0.45f, r * 0.2f, r * 0.2f);
        b.fill = col_a(vc, vk); b.edge = col_a(c, vk); b.glow = 3 * dens;
        gfx_push(G, &b);
        break;
    }
    }
}

// the player: a little board seen from above (kicktails = chamfered ends, four wheel glints), the rider's light on top
static void draw_rider(Gfx *G, const Palette *P, float x, float y, float ang, float cell, float t, bool od, Col fc, float dens) {
    gfx_glow(G, x, y, cell * (od ? 1.5f : 0.8f), col_a(od ? pal_rainbow(P, t * 0.3f) : fc, od ? 0.4f : 0.14f));
    float L = cell * 0.44f, Wd = cell * 0.15f, ca = cosf(ang), sa = sinf(ang);
    for (int k = 0; k < 4; k++) {
        float ax = (k < 2 ? 1 : -1) * L * 0.58f, ay = (k & 1 ? 1 : -1) * Wd * 1.05f;
        Shape w = shape(SH_CIRCLE, x + ax * ca - ay * sa, y + ax * sa + ay * ca, cell * 0.045f, cell * 0.045f);
        w.fill = col_a(col_white_hot(fc, 0.5f), 1);
        w.edge = col_a(fc, 1);
        w.glow = 2 * dens;
        gfx_push(G, &w);
    }
    Shape deck = shape(SH_BOX, x, y, L, Wd);
    deck.type = SH_BOX + 16 * SF_CONIC;
    deck.rc = ca; deck.rs = sa;
    deck.p1 = Wd * 0.9f;
    deck.fill = col_a(col_mix(P->bg, od ? pal_rainbow(P, t * 0.5f) : fc, 0.35f), 1);
    deck.edge = col(1, 1, 1, 1.1f);
    deck.ew = 1.6f * dens;
    deck.glow = (od ? 7 : 4) * dens;
    deck.extra[0] = t * 0.3f;
    gfx_push(G, &deck);
    // the rider: a white-hot light a little forward of center
    Shape rider = shape(SH_CIRCLE, x + ca * L * 0.12f, y + sa * L * 0.12f, cell * 0.085f, cell * 0.085f);
    rider.fill = col(1, 1, 1, 1);
    rider.edge = col_a(od ? pal_rainbow(P, t * 0.4f) : col_white_hot(fc, 0.3f), 1.1f);
    rider.ew = 1.4f * dens;
    rider.glow = 3 * dens;
    gfx_push(G, &rider);
}

// one face of the park into the current target at ox, oy
static void draw_face(NightView *v, Gfx *G, int face, float ox, float oy, float cell, const DrawCtx *dc, bool actors) {
    Night *n = &v->n;
    const Palette *P = gfx_palette(G);
    float dens = gfx_density(G);
    float t = (float)dc->t;
    Col fc = face_col(P, face);
    float aw = NS_W * cell, ah = NS_H * cell;
    // the concrete: smoked glass slab
    Shape fl = shape(SH_BOX, ox + aw / 2, oy + ah / 2, aw / 2 - cell * 0.3f, ah / 2 - cell * 0.3f);
    fl.p1 = cell * 1.0f;
    fl.fill = col_a(col_mix(P->bg, fc, 0.05f), 0.55f);
    gfx_push(G, &fl);
    gfx_floor(G, ox, oy, aw, ah, cell, fc, 0.12f);
    // bowls: sunken floor with two coping contours
    for (int i = 0; i < v->nbowls[face]; i++) {
        const int *b = v->bowls[face][i];
        float bx = ox + (b[0] + b[2] + 1) * 0.5f * cell, by = oy + (b[1] + b[3] + 1) * 0.5f * cell;
        float hw = (b[2] - b[0] + 1) * 0.5f * cell, hh = (b[3] - b[1] + 1) * 0.5f * cell;
        Shape s = shape(SH_BOX, bx, by, hw + cell * 0.05f, hh + cell * 0.05f);
        s.p1 = cell * 0.9f;
        s.fill = col_a(col_mix(P->bg, P->bg, 0), 0.65f);
        s.edge = col_a(col_mix(fc, P->accent2, 0.5f), 0.35f);
        s.ew = 1.0f * dens;
        gfx_push(G, &s);
        for (int k = 1; k <= 2; k++) {
            Shape c = shape(SH_BOX, bx, by, hw - cell * 0.35f * k, hh - cell * 0.35f * k);
            if (c.hx < cell * 0.2f || c.hy < cell * 0.2f) continue;
            c.type = SH_BOX + 16 * SF_HOLLOW;
            c.p1 = cell * (0.9f - 0.3f * k);
            c.edge = col_a(col_mix(fc, P->accent2, 0.5f), 0.22f / k);
            c.ew = 1.0f * dens;
            gfx_push(G, &c);
        }
    }
    float pulse = 0;
    if (n->od_t > 0) pulse = 0.18f + 0.12f * sinf(t * 8.0f);
    if (n->phase == NP_CLEAR) pulse = 0.5f * (0.5f + 0.5f * sinf(n->phase_t * 14.0f));
    pulse += v->od_flash * 0.6f;
    gfx_walls(G, &v->walls[face][0][0], NS_W, NS_H, ox, oy, cell, fc, col_a(col_mix(P->bg, fc, 0.10f), 0.85f), 0.30f, pulse);
    // docks on this side: hex charging pads; the ring fills while its drone charges
    for (int i = 0; i < NS_DRONES; i++) {
        if (n->mz.docks[i][2] != face) continue;
        const Drone *d = &n->d[i];
        Col c = drone_col(P, d->kind);
        float cx = ox + (n->mz.docks[i][0] + 0.5f) * cell, cy = oy + (n->mz.docks[i][1] + 0.5f) * cell;
        float charge = d->state == DS_DOCK ? 1.0f - d->timer / fmaxf(d->charge_len, 0.01f) : 0;
        Shape pad = shape(SH_HEX, cx, cy, cell * 0.44f / 0.866f, cell * 0.44f);
        pad.fill = col_a(col_mix(P->bg, c, 0.08f + 0.12f * charge), 0.9f);
        pad.edge = col_a(c, 0.45f + 0.6f * charge);
        pad.ew = 1.3f * dens;
        pad.glow = (1 + 5 * charge) * dens;
        gfx_push(G, &pad);
        int segs = 12, lit = d->state == DS_DOCK ? (int)(charge * segs + 0.5f) : 0;
        for (int k = 0; k < segs; k++) {
            float a = -1.5708f + k * 6.2831853f / segs;
            Shape seg = shape(SH_CIRCLE, cx + cosf(a) * cell * 0.34f, cy + sinf(a) * cell * 0.34f, cell * 0.03f, cell * 0.03f);
            seg.fill = col_a(k < lit ? col_white_hot(c, 0.3f) : col_mix(P->bg, c, 0.3f), 1);
            seg.edge = col_a(c, k < lit ? 0.9f : 0.0f);
            seg.glow = k < lit ? 2 * dens : 0;
            gfx_push(G, &seg);
        }
    }
    // items
    for (int y = 0; y < NS_H; y++)
        for (int x = 0; x < NS_W; x++) {
            uint8_t it = n->mz.item[face][y][x];
            if (!it) continue;
            float cx = ox + (x + 0.5f) * cell, cy = oy + (y + 0.5f) * cell;
            if (it == I_SPARK) {
                Col c = col_white_hot(pal_rainbow(P, (float)x / NS_W * 0.8f + (float)y / NS_H * 0.1f), 0.45f);
                Shape s = shape(SH_DIAMOND, cx, cy, cell * 0.085f, cell * 0.085f);
                s.fill = col_a(c, 1);
                s.edge = col_a(c, 0.7f);
                s.glow = 2.0f * dens;
                gfx_push(G, &s);
            } else if (it == I_CELL) {
                Col c = pal_rainbow(P, t * 0.15f + (x + y) * 0.07f);
                float k = 1.0f + 0.10f * sinf(t * 4.0f + x);
                gfx_glow(G, cx, cy, cell * 0.9f, col_a(c, 0.35f));
                Shape s = shape(SH_GEM, cx, cy, cell * 0.30f * k, cell * 0.30f * k);
                float a = t * 0.8f;
                s.rc = cosf(a); s.rs = sinf(a);
                s.fill = col_a(c, 1);
                s.edge = col_a(col_white_hot(c, 0.4f), 1.2f);
                s.ew = 1.2f * dens;
                s.glow = 4 * dens;
                gfx_push(G, &s);
            } else if (it == I_KICK) {   // a kicker: a little ramp with two chevrons running up it
                Shape r = shape(SH_BOX, cx, cy, cell * 0.34f, cell * 0.30f);
                r.type = SH_BOX + 16 * SF_GRAD;
                r.p1 = cell * 0.10f;
                r.fill = col(1, 1, 1, 0.55f);
                r.extra[0] = 0.05f; r.extra[1] = 0.12f; r.extra[3] = 0.35f;
                r.edge = col_a(pal_stop(P, 1), 0.9f);
                r.ew = 1.2f * dens;
                r.glow = 2 * dens;
                gfx_push(G, &r);
                for (int k = 0; k < 2; k++) {
                    float ph = fmodf(t * 1.6f + k * 0.5f, 1.0f);
                    Shape ch = shape(SH_TRI, cx, cy + cell * (0.18f - 0.36f * ph), cell * 0.12f, cell * 0.12f);
                    ch.rc = 0; ch.rs = 1;
                    ch.fill = col_a(col_white_hot(pal_stop(P, 1), 0.5f), 0.9f * sinf(ph * 3.14159f));
                    gfx_push(G, &ch);
                }
            } else if (it == I_PAD) {
                int pi = 0;
                for (int k = 0; k < n->mz.npads; k++)
                    if (n->mz.pads[k][0] == x && n->mz.pads[k][1] == y) pi = k;
                float pp = v->pad_pulse[pi];
                Shape s = shape(SH_BOX, cx, cy, cell * 0.40f, cell * 0.40f);
                s.type = SH_BOX + 16 * SF_CONIC;
                s.p1 = cell * 0.14f;
                s.fill = col_a(col_mix(P->bg, P->fg, 0.06f), 0.7f);
                s.edge = col(1, 1, 1, 0.9f + pp);
                s.ew = 1.4f * dens;
                s.glow = (3 + 8 * pp) * dens;
                s.extra[0] = t * 0.25f;
                gfx_push(G, &s);
                for (int k = 0; k < 2; k++) {   // the cube glyph: two squares turning against each other
                    float a = (k ? -1.0f : 1.0f) * t * 1.4f + 0.785f * k;
                    Shape q = shape(SH_BOX, cx, cy, cell * (0.17f - 0.05f * k), cell * (0.17f - 0.05f * k));
                    q.type = SH_BOX + 16 * SF_HOLLOW;
                    q.rc = cosf(a); q.rs = sinf(a);
                    q.edge = col_a(col_white_hot(fc, 0.4f), 0.9f);
                    q.ew = 1.1f * dens;
                    q.glow = 2 * dens;
                    gfx_push(G, &q);
                }
            }
        }
    // the sticker (bonus): the BrOS ring, where you started
    if (face == 0 && n->sticker_t > 0) {
        float cx = ox + (n->mz.start_x + 0.5f) * cell, cy = oy + (n->mz.start_y + 0.5f) * cell;
        float blink = n->sticker_t < 2 ? 0.55f + 0.45f * cosf(n->sticker_t * 16) : 1;
        Shape s = shape(SH_RING, cx, cy, cell * 0.5f, cell * 0.5f);
        s.type = SH_RING + 16 * SF_CONIC;
        s.p1 = cell * 0.30f;
        s.ew = 3.0f * dens;
        s.edge = col(1, 1, 1, 1.2f * blink);
        s.glow = 6 * dens;
        s.extra[0] = -t * 0.3f;
        gfx_push(G, &s);
    }
    if (!actors) return;
    for (int i = 0; i < NS_DRONES; i++) {
        Drone *d = &n->d[i];
        if (d->state == DS_GONE) continue;
        float x, y;
        night_pos(&d->m, &x, &y);
        bool ghost = d->m.face != face;
        if (ghost && d->state == DS_DOCK) continue;
        draw_drone(G, P, n, d, ox + x * cell, oy + y * cell, cell, t, v->spot[i], d->state == DS_DOCK ? 0.85f : 1.0f, ghost, dens);
    }
    // the rider rides the card: during the second half of a flip the incoming side is the one on screen
    int pface = (n->phase == NP_FLIP && n->flip_t >= 0.5f) ? n->flip_to : n->p.face;
    if (pface == face && n->phase != NP_DYING && n->phase != NP_OVER) {
        bool od = n->od_t > 0;
        int nt = v->ntrail;
        int len = od || n->boost_t > 0 ? nt : (nt < 9 ? nt : 9);
        for (int k = len - 1; k > 0; k--) {
            float a0x = v->trail[k][0], a0y = v->trail[k][1], a1x = v->trail[k - 1][0], a1y = v->trail[k - 1][1];
            if (fabsf(a0x - a1x) > 1.5f || fabsf(a0y - a1y) > 1.5f) continue;
            float f = 1.0f - (float)k / (float)(len + 1);
            float rr = cell * (od ? 0.16f : 0.09f) * f;
            Col c = od ? pal_rainbow(P, k * 0.05f - t * 0.6f) : col_white_hot(fc, 0.3f);
            float x0 = ox + a0x * cell, y0 = oy + a0y * cell, x1 = ox + a1x * cell, y1 = oy + a1y * cell;
            float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));
            Shape s = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
            if (L > 0) { s.rc = (x1 - x0) / L; s.rs = (y1 - y0) / L; }
            s.type = SH_CAPSULE + 16 * SF_ADD;
            s.fill = col_a(col_k(c, 0.8f * f), f);
            s.edge = col_a(c, 0.6f * f);
            s.glow = rr * 1.5f + 1;
            gfx_push(G, &s);
        }
        float px, py;
        night_pos(&n->p, &px, &py);
        float ang = (n->p.dir < 0 ? 0 : n->p.dir) * 1.5707963f;
        draw_rider(G, P, ox + px * cell, oy + py * cell, ang, cell, t, od, fc, dens);
    }
}

static void draw(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    NightView *v = p;
    Night *n = &v->n;
    float cell, ox, oy;
    geom(r, &cell, &ox, &oy);
    float aw = NS_W * cell, ah = NS_H * cell;
    if (n->phase == NP_FLIP) {
        // the kickflip: render the face into a card and turn it about its vertical axis
        float k = smooth01(n->flip_t);
        int face = k < 0.5f ? n->p.face : n->flip_to;
        float ang = k < 0.5f ? k * 3.14159f : (k - 1.0f) * 3.14159f;
        float pad = cell * 0.6f;
        int lw = (int)(aw + 2 * pad), lh = (int)(ah + 2 * pad);
        gfx_layer_begin(G, lw, lh);
        draw_face(v, G, face, pad, pad, cell, dc, true);
        fx_draw(&v->fx, G, pad, pad, cell, dc->u, dc->detail);   // the sparks ride the card
        gfx_layer_end(G);
        gfx_layer_draw(G, ox + aw / 2, oy + ah / 2, (float)lw, (float)lh, ang, 1.0f, 0);
    } else {
        draw_face(v, G, n->p.face, ox, oy, cell, dc, true);
        fx_draw(&v->fx, G, ox, oy, cell, dc->u, dc->detail);
    }
}

static void hud(void *p, Gfx *G, Rect r, const DrawCtx *dc) {
    NightView *v = p;
    Night *n = &v->n;
    const Palette *P = gfx_palette(G);
    float u = dc->u, dens = gfx_density(G);
    float cell, ox, oy;
    geom(r, &cell, &ox, &oy);
    float aw = NS_W * cell, ah = NS_H * cell;
    float y = oy - 54 * u;
    char b[96];
    snprintf(b, sizeof b, "%d", n->score);
    gfx_text(G, FONT_UI_BOLD, 11 * u, "SCORE", ox, y, AL_LEFT, P->muted, 0.14f);
    gfx_text(G, FONT_MONO_BOLD, 26 * u, b, ox, y + 14 * u, AL_LEFT, P->fg, 0);
    // center: level + face chip
    snprintf(b, sizeof b, "LEVEL %d  ·  %s", n->level, level_name(n->level));
    for (char *c = b; *c; c++) if (*c >= 'a' && *c <= 'z') *c = (char)(*c - 32);
    gfx_text(G, FONT_UI_BOLD, 11 * u, b, ox + aw / 2, y, AL_CENTER, P->muted, 0.14f);
    int face = n->phase == NP_FLIP && n->flip_t > 0.5f ? n->flip_to : n->p.face;
    Col fc = face_col(P, face);
    // send meter
    float mw = 170 * u, mx = ox + aw / 2 - mw / 2;
    bool full = n->meter >= 4;
    if (n->od_t > 0) {
        float k = n->od_t / night_od_len(n->level);
        hud_meter(G, mx, y + 22 * u, mw, 9 * u, 1, k, u, true);
        gfx_flush(G);
        gfx_text(G, FONT_UI_BOLD, 11 * u, "SENDING IT", ox + aw / 2, y + 36 * u, AL_CENTER, col_white_hot(pal_rainbow(P, (float)dc->t * 0.4f), 0.4f), 0.2f);
    } else {
        hud_meter(G, mx, y + 22 * u, mw, 9 * u, 4, n->meter / 4.0f, u, full);
        gfx_flush(G);
        if (full) {
            float pulse = 0.7f + 0.3f * sinf((float)dc->t * 6);
            gfx_text(G, FONT_UI_BOLD, 11 * u, "SPACE  ·  SEND IT", ox + aw / 2, y + 36 * u, AL_CENTER, col_a(col_white_hot(pal_rainbow(P, (float)dc->t * 0.3f), 0.4f), pulse), 0.2f);
        }
    }
    // right: lives + face
    gfx_text(G, FONT_UI_BOLD, 11 * u, face ? "B SIDE" : "A SIDE", ox + aw, y, AL_RIGHT, col_white_hot(fc, 0.3f), 0.2f);
    for (int i = 0; i < n->lives && i < 6; i++) {
        Shape k = shape(SH_KITE, ox + aw - 10 * u - i * 26 * u, y + 30 * u, 9 * u, 9 * u);
        k.rc = 0; k.rs = -1;
        k.fill = col_a(col_white_hot(P->accent, 0.7f), 1);
        k.edge = col_a(P->accent, 1);
        k.ew = 1.2f * dens;
        k.glow = 3 * dens;
        gfx_push(G, &k);
    }
    gfx_flush(G);
    // banners
    const char *big = NULL, *small = NULL;
    char sb[96];
    if (n->phase == NP_READY) {
        big = n->level == 1 && n->lives == 3 && n->score == 0 ? "Session's on." : "Go.";
        snprintf(sb, sizeof sb, "Level %d  ·  %s", n->level, level_name(n->level));
        small = sb;
        if (n->lives < 3 || n->score > 0) { big = n->phase_t < 1.0f ? "Get back up." : "Go."; }
    } else if (n->phase == NP_CLEAR) {
        big = "Clean session.";
        snprintf(sb, sizeof sb, "+%d", 500 + 250 * n->level);
        small = sb;
    } else if (n->phase == NP_DYING && n->phase_t > 0.5f) {
        big = n->lives > 0 ? "Busted." : NULL;
    }
    if (big && !dc->preview) {
        float a = smooth01(n->phase_t / 0.2f);
        Shape s = shape(SH_BOX, ox + aw / 2, oy + ah / 2, 230 * u, 52 * u);
        s.type = SH_BOX + 16 * SF_CONIC;
        s.p1 = 20 * u;
        s.fill = col_a(col_mix(P->bg, P->surface, 0.6f), 0.86f * a);
        s.edge = col(1, 1, 1, 0.9f * a);
        s.ew = 1.8f * dens;
        s.glow = 6 * dens * a;
        s.extra[0] = (float)dc->t * 0.06f;
        gfx_push(G, &s);
        gfx_flush(G);
        gfx_text(G, FONT_DISPLAY, 38 * u, big, ox + aw / 2, oy + ah / 2 - 36 * u, AL_CENTER, col_a(col_white_hot(fc, 0.65f), a), 0.02f);
        if (small) gfx_text(G, FONT_UI_BOLD, 14 * u, small, ox + aw / 2, oy + ah / 2 + 14 * u, AL_CENTER, col_a(P->muted, a), 0.06f);
    }
}

static int score(void *p) { return ((NightView *)p)->n.score; }
static int level(void *p) { return ((NightView *)p)->n.level; }
static bool over_now(void *p) { NightView *v = p; return v->n.phase == NP_OVER && v->n.phase_t > 0.6f; }
static bool paused_by_game(void *p) { return ((NightView *)p)->n.phase == NP_FLIP; }

const GameDef GAME_NIGHT = {
    .id = "night",
    .title = "Night Session",
    .genre = "Skatepark chase",
    .blurb = "Skate a two-sided park at night: grab every spark, dodge four drones.",
    .over = "Kicked out.",
    .nmodes = 2,
    .modes = {"Session", "Late night"},
    .mode_help = {"Start at level 1.", "Start at level 3: generated parks, faster drones."},
    .how = {"Arrows / WASD  skate · kickers give you a burst of speed", "Fill the meter with the big gems, then Space: send it", "Flip pads kickflip you to the other side of the park", "Hallpass patrols · Tailgate follows your line · Cutback heads you off · Wobbles drifts"},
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
