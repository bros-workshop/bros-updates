// BrOS Arcade - deterministic game-logic tests (no GL, no SDL). SPDX-License-Identifier: MIT
#include "../src/grind_logic.h"
#include "../src/night_logic.h"
#include "../src/shatter_logic.h"
#include "../src/skate_logic.h"
#include "../src/survivors_logic.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static Input none(void) { Input in; memset(&in, 0, sizeof in); in.turn = DIR_NONE; in.turn2 = 0; in.mouse_x = -1; return in; }
static int count_ev(const Events *e, int type) { int k = 0; for (int i = 0; i < e->n; i++) k += e->e[i].type == type; return k; }

// ------------------------------------------------------------------------------------------- grind
static void grind_set_body(Grind *g, const Cell *cells, int n, int dir) {
    g->tail = 0;
    g->len = n;
    for (int i = 0; i < n; i++) g->body[i] = cells[i];
    g->dir = dir;
    g->nq = 0;
    g->grow = 0;
    g->acc = 0;
}

static void test_grind(void) {
    Grind g;
    Events ev = {0};
    Input in = none();
    // movement: one step at 7/s takes 1/7 s
    grind_init(&g, 1, GRIND_WALLS);
    g.food = (Cell){0, 0};   // out of the way (a blocked corner, never reached)
    Cell h0 = grind_head(&g);
    for (int i = 0; i < 18; i++) grind_tick(&g, &in, &ev);
    CHECK(grind_head(&g).x == h0.x + 1 && grind_head(&g).y == h0.y, "head moved one cell right (%d,%d)", grind_head(&g).x, grind_head(&g).y);
    // reversal is ignored, a perpendicular turn is taken at the next step
    grind_turn(&g, DIR_LEFT);
    CHECK(g.nq == 0, "reverse turn ignored");
    grind_turn(&g, DIR_UP);
    grind_turn(&g, DIR_LEFT);
    CHECK(g.nq == 2, "two turns buffered (got %d)", g.nq);
    ev.n = 0;
    grind_step(&g, &ev);
    CHECK(g.dir == DIR_UP, "first buffered turn applied");
    grind_step(&g, &ev);
    CHECK(g.dir == DIR_LEFT, "second buffered turn applied");
    // walls: driving into the right wall ends it
    grind_init(&g, 2, GRIND_WALLS);
    Cell b1[] = {{27, 9}, {28, 9}, {29, 9}, {30, 9}};
    grind_set_body(&g, b1, 4, DIR_RIGHT);
    g.food = (Cell){5, 5};
    ev.n = 0;
    grind_step(&g, &ev);
    CHECK(g.alive && grind_head(&g).x == 31, "moves into the last column");
    grind_step(&g, &ev);
    CHECK(!g.alive && count_ev(&ev, EV_DIE) == 1, "hits the wall");
    // infinite: same move wraps to column 0
    grind_init(&g, 2, GRIND_INFINITE);
    Cell b2[] = {{28, 9}, {29, 9}, {30, 9}, {31, 9}};
    grind_set_body(&g, b2, 4, DIR_RIGHT);
    g.food = (Cell){5, 5};
    ev.n = 0;
    grind_step(&g, &ev);
    CHECK(g.alive && grind_head(&g).x == 0 && grind_head(&g).y == 9, "wraps to x=0 (got %d)", grind_head(&g).x);
    CHECK(count_ev(&ev, EV_WRAP) == 1, "wrap event");
    // vertical wrap
    Cell b3[] = {{4, 3}, {4, 2}, {4, 1}, {4, 0}};
    grind_set_body(&g, b3, 4, DIR_UP);
    grind_step(&g, &ev);
    CHECK(g.alive && grind_head(&g).y == GR_H - 1, "wraps top to bottom");
    // chamfered corners: blocked with walls, open in infinite
    grind_init(&g, 3, GRIND_WALLS);
    CHECK(grind_blocked(&g, 0, 0) && grind_blocked(&g, 1, 0) && grind_blocked(&g, 0, 1) && !grind_blocked(&g, 1, 1), "walls: chamfer cells");
    CHECK(grind_blocked(&g, GR_W - 1, GR_H - 1) && !grind_blocked(&g, 2, 0), "walls: chamfer is symmetric");
    grind_init(&g, 3, GRIND_INFINITE);
    CHECK(!grind_blocked(&g, 0, 0), "infinite: corners open");
    // self collision: a hook that turns into itself
    grind_init(&g, 4, GRIND_WALLS);
    Cell b4[] = {{10, 10}, {10, 9}, {11, 9}, {12, 9}, {12, 10}, {11, 10}};
    grind_set_body(&g, b4, 6, DIR_LEFT);   // head (11,10) moving left into (10,10) = the tail, which moves away
    g.food = (Cell){20, 3};
    ev.n = 0;
    grind_step(&g, &ev);
    CHECK(g.alive, "chasing your own tail is legal (the tail moves)");
    grind_set_body(&g, b4, 6, DIR_UP);     // head (11,10) moving up into (11,9) = body
    grind_step(&g, &ev);
    CHECK(!g.alive, "biting the body ends it");
    // eating, combo, speed ramp
    grind_init(&g, 5, GRIND_WALLS);
    Cell b5[] = {{5, 5}, {6, 5}, {7, 5}, {8, 5}};
    grind_set_body(&g, b5, 4, DIR_RIGHT);
    g.food = (Cell){9, 5};
    float s0 = g.speed;
    ev.n = 0;
    grind_step(&g, &ev);
    CHECK(g.score == 10 && g.len == 5 && count_ev(&ev, EV_EAT) == 1, "eat: +10, grows (score %d len %d)", g.score, g.len);
    CHECK(g.speed > s0, "speed ramps");
    CHECK(!(g.food.x == 9 && g.food.y == 5) && !grind_occupied(&g, g.food.x, g.food.y), "new food on a free cell");
    g.food = (Cell){10, 5};
    grind_step(&g, &ev);
    CHECK(g.mult == 2 && g.score == 30, "combo x2 inside the window (mult %d score %d)", g.mult, g.score);
    for (int i = 0; i < (int)(GR_MULT_WINDOW * 120) + 2; i++) { g.acc = 0; grind_tick(&g, &in, &ev); }
    CHECK(g.mult == 1, "combo resets after the window");
    // determinism + autopilot competence
    int sc[2];
    for (int r = 0; r < 2; r++) {
        grind_init(&g, 42, GRIND_WALLS);
        for (int i = 0; i < 120 * 60 && g.alive; i++) {
            Input a = none();
            a.turn = grind_autopilot(&g);
            ev.n = 0;
            grind_tick(&g, &a, &ev);
        }
        sc[r] = g.score;
    }
    CHECK(sc[0] == sc[1], "deterministic (%d vs %d)", sc[0], sc[1]);
    CHECK(sc[0] >= 200, "the demo pilot eats (score %d)", sc[0]);
}

// ------------------------------------------------------------------------------------------- night
static void place_player(Night *n, int face, int x, int y, int dir) {
    n->p = (Mover){x, y, dir, 0, face, false};
    n->phase = NP_PLAY;
    n->phase_t = 0;
    n->on_pad = n->mz.item[face][y][x] == I_PAD;
}
static void park_drones(Night *n) {
    for (int i = 0; i < NS_DRONES; i++) { n->d[i].state = DS_DOCK; n->d[i].timer = 999; }
}
static void activate(Night *n, int i, int face, int x, int y, int dir) {
    Drone *d = &n->d[i];
    d->state = DS_ACTIVE;
    d->m = (Mover){x, y, dir, 0, face, true};
    d->spooked = false;
    d->chase = 0;
}
static bool open_(const Night *n, int f, int x, int y) { return night_open(n, f, x, y, false); }
// a horizontal run of `len` open cells on face f, no items that would interfere (returns its left end)
static bool find_run(const Night *n, int f, int len, int *rx, int *ry) {
    for (int y = 1; y < NS_H - 1; y++)
        for (int x = 1; x + len < NS_W; x++) {
            bool ok = true;
            for (int k = 0; k < len && ok; k++) ok = open_(n, f, x + k, y) && n->mz.item[f][y][x + k] != I_PAD && n->mz.item[f][y][x + k] != I_KICK;
            if (ok) { *rx = x; *ry = y; return true; }
        }
    return false;
}

static void test_night(void) {
    Night n;
    Events ev = {0};
    int tx, ty;
    // parks: hand-made + generated, both sides: closed border, connected, no dead ends, not mirror symmetric,
    // docks split across the sides, pads open on both sides, sparks in lines and clusters (not a dot grid)
    for (int level = 1; level <= 24; level++) {
        night_init(&n, 9, level);
        char g[2][NS_H][NS_W + 1];
        for (int f = 0; f < 2; f++)
            for (int y = 0; y < NS_H; y++) {
                for (int x = 0; x < NS_W; x++) g[f][y][x] = n.mz.tile[f][y][x] == T_WALL ? '#' : '.';
                g[f][y][NS_W] = 0;
            }
        for (int f = 0; f < 2; f++) {
            CHECK(night_maze_valid((const char (*)[NS_W + 1])g[f], f == 0), "level %d side %c valid (closed, connected, no dead ends)", level, 'A' + f);
            bool mirror = true;
            for (int y = 0; y < NS_H; y++)
                for (int x = 0; x < NS_W; x++) mirror &= (g[f][y][x] == '#') == (g[f][y][NS_W - 1 - x] == '#');
            CHECK(!mirror, "level %d side %c is not mirror symmetric", level, 'A' + f);
            int path = 0, sparks = 0;
            for (int y = 0; y < NS_H; y++)
                for (int x = 0; x < NS_W; x++) {
                    path += n.mz.tile[f][y][x] == T_PATH;
                    sparks += n.mz.item[f][y][x] == I_SPARK;
                }
            CHECK(sparks >= 25 && sparks * 4 < path * 3, "level %d side %c: sparks are lines/clusters (%d of %d cells)", level, 'A' + f, sparks, path);
        }
        CHECK(n.mz.npads >= 2, "level %d has pads (%d)", level, n.mz.npads);
        for (int k = 0; k < n.mz.npads; k++)
            CHECK(n.mz.item[1][n.mz.pads[k][1]][n.mz.pads[k][0]] == I_PAD && open_(&n, 0, n.mz.pads[k][0], n.mz.pads[k][1]), "level %d pad %d on both sides", level, k);
        for (int i = 0; i < NS_DRONES; i++) {
            const int *d = n.mz.docks[i];
            CHECK(d[0] > 0 && d[2] == (i < 2 ? 0 : 1) && open_(&n, d[2], d[0], d[1]), "level %d dock %d on side %c", level, i + 1, i < 2 ? 'A' : 'B');
        }
        CHECK(open_(&n, 0, n.mz.start_x, n.mz.start_y), "level %d start is open", level);
        CHECK(n.sparks_left > 60, "level %d has sparks (%d)", level, n.sparks_left);
    }
    char a[2][NS_H][NS_W + 1], b[2][NS_H][NS_W + 1];
    night_gen(1, a);
    night_gen(2, b);
    CHECK(memcmp(a, b, sizeof a) != 0, "generator varies with the seed");

    // docks: drones charge at their docks, two on each side, then launch from there
    night_init(&n, 1, 1);
    CHECK(n.d[0].state == DS_DOCK && n.d[0].m.face == 0 && n.d[2].m.face == 1 && n.d[3].m.face == 1, "two drones dock on each side");
    Input in = none();
    for (int i = 0; i < 120 * 4; i++) night_tick(&n, &in, &ev);
    CHECK(n.d[0].state == DS_ACTIVE && n.d[2].state == DS_ACTIVE, "drones launch from their docks");

    // movement, stopping at a wall, instant reversal, no tunnels
    night_init(&n, 1, 1);
    park_drones(&n);
    int rx = 0, ry = 0;
    CHECK(find_run(&n, 0, 6, &rx, &ry), "a run of six open cells exists");
    place_player(&n, 0, rx + 1, ry, DIR_RIGHT);
    in = none();
    in.turn = DIR_RIGHT;
    for (int i = 0; i < 20; i++) night_tick(&n, &in, &ev);
    CHECK(n.p.x == rx + 2 && n.p.moving, "moves right (x=%d)", n.p.x);
    in.turn = DIR_LEFT;
    night_tick(&n, &in, &ev);
    CHECK(n.p.dir == DIR_LEFT, "instant reversal");
    // into a wall: find an open cell with a wall to its left
    int wx = -1, wy = -1;
    for (int y = 1; y < NS_H - 1 && wx < 0; y++)
        for (int x = 1; x < NS_W - 1; x++)
            if (open_(&n, 0, x, y) && !open_(&n, 0, x - 1, y) && n.mz.item[0][y][x] != I_PAD && n.mz.item[0][y][x] != I_KICK) { wx = x; wy = y; break; }
    place_player(&n, 0, wx, wy, DIR_LEFT);
    n.want = DIR_NONE;
    in.turn = DIR_LEFT;
    for (int i = 0; i < 30; i++) night_tick(&n, &in, &ev);
    CHECK(!n.p.moving && n.p.x == wx && n.p.y == wy, "won't skate into a wall");
    CHECK(!open_(&n, 0, 0, 7) && !open_(&n, 0, NS_W - 1, 7), "no side tunnels");

    // kickers: a burst of speed
    night_init(&n, 1, 1);
    park_drones(&n);
    int kx = -1, ky = -1, kd = -1;
    for (int y = 1; y < NS_H - 1 && kx < 0; y++)
        for (int x = 1; x < NS_W - 1 && kx < 0; x++)
            if (n.mz.item[0][y][x] == I_KICK)
                for (int d = 0; d < 4; d++)
                    if (open_(&n, 0, x - DIR_DX[d], y - DIR_DY[d]) && n.mz.item[0][y - DIR_DY[d]][x - DIR_DX[d]] != I_PAD) { kx = x; ky = y; kd = d; break; }
    CHECK(kx > 0, "the park has a kicker");
    place_player(&n, 0, kx - DIR_DX[kd], ky - DIR_DY[kd], kd);
    in = none();
    in.turn = kd;
    ev.n = 0;
    for (int i = 0; i < 20 && n.boost_t <= 0; i++) night_tick(&n, &in, &ev);
    CHECK(n.boost_t > 0, "a kicker boosts you");

    // Hallpass patrols its side's corners, then chases on line of sight
    night_init(&n, 1, 1);
    park_drones(&n);
    CHECK(find_run(&n, 0, 6, &rx, &ry), "run for line of sight");
    place_player(&n, 0, rx, ry, DIR_LEFT);
    activate(&n, D_HALLPASS, 0, rx + 5, ry, DIR_LEFT);
    n.d[D_HALLPASS].wp = 0;
    night_drone_target(&n, &n.d[D_HALLPASS], &tx, &ty);
    CHECK(tx == n.mz.corners[0][0][0] && ty == n.mz.corners[0][0][1], "Hallpass patrols to its corner (%d,%d)", tx, ty);
    ev.n = 0;
    in = none();
    night_tick(&n, &in, &ev);
    CHECK(n.d[D_HALLPASS].chase > 0, "Hallpass spots you down a straight line");
    night_drone_target(&n, &n.d[D_HALLPASS], &tx, &ty);
    CHECK(tx == n.p.x && ty == n.p.y, "...and then chases you");

    // Tailgate follows the route you skated
    night_init(&n, 1, 1);
    park_drones(&n);
    for (int i = 0; i < 120 * 4; i++) {   // past "ready" (1.6 s), then skate a while
        Input ai = none();
        bool send;
        ai.turn = night_autopilot(&n, &send);
        night_tick(&n, &ai, &ev);
    }
    activate(&n, D_TAILGATE, n.p.face, n.mz.corners[n.p.face][2][0], n.mz.corners[n.p.face][2][1], DIR_UP);
    night_drone_target(&n, &n.d[D_TAILGATE], &tx, &ty);
    const int *tp = n.trail[(n.ntrail - 6) % NS_TRAIL];
    CHECK(n.ntrail >= 6 && tx == tp[0] && ty == tp[1], "Tailgate targets your trail 5 steps back (%d,%d vs %d,%d)", tx, ty, tp[0], tp[1]);

    // Cutback: heads for the junction ahead of you; up close it goes straight for you
    night_init(&n, 1, 1);
    park_drones(&n);
    CHECK(find_run(&n, 0, 5, &rx, &ry), "run for Cutback");
    place_player(&n, 0, rx, ry, DIR_RIGHT);
    n.p.moving = true;
    activate(&n, D_CUTBACK, 0, n.mz.corners[0][2][0], n.mz.corners[0][2][1], DIR_UP);
    night_drone_target(&n, &n.d[D_CUTBACK], &tx, &ty);
    {   // the expected cell: walk ahead from the next tile until a junction or a wall
        int x = rx + 1, y = ry;
        for (int k = 0; k < 12; k++) {
            if (night_open_dirs(&n, 0, x, y, true) >= 3) break;
            if (!open_(&n, 0, x + 1, y)) break;
            x++;
        }
        CHECK(tx == x && ty == y && tx > rx, "Cutback targets the junction ahead (%d,%d vs %d,%d)", tx, ty, x, y);
    }
    activate(&n, D_CUTBACK, 0, rx + 2, ry, DIR_LEFT);
    night_drone_target(&n, &n.d[D_CUTBACK], &tx, &ty);
    CHECK(tx == rx && ty == ry, "Cutback close up targets you");

    // Wobbles: mostly the greedy move, sometimes not; never reverses on a corridor
    night_init(&n, 3, 1);
    park_drones(&n);
    place_player(&n, 0, n.mz.corners[0][0][0], n.mz.corners[0][0][1], DIR_RIGHT);
    int greedy = 0, trials = 0;
    for (int y = 1; y < NS_H - 1; y++)
        for (int x = 1; x < NS_W - 1; x++) {
            if (!open_(&n, 0, x, y) || night_open_dirs(&n, 0, x, y, true) < 3 || trials >= 400) continue;
            for (int r = 0; r < 20; r++) {
                activate(&n, D_WOBBLES, 0, x, y, DIR_RIGHT);
                Drone ref = n.d[D_WOBBLES];
                ref.kind = D_HALLPASS;   // greedy reference: same target rule, no wobble
                ref.chase = 1;
                int want = night_drone_choose(&n, &ref);
                int d = night_drone_choose(&n, &n.d[D_WOBBLES]);
                CHECK(d != DIR_LEFT || !open_(&n, 0, x + 1, y), "no reversing");
                greedy += d == want;
                trials++;
            }
        }
    CHECK(trials > 100 && greedy > trials * 0.55 && greedy < trials * 0.95, "Wobbles drifts toward you, with a wobble (%d/%d)", greedy, trials);

    // Send it: full meter + A -> spooked drones, chained busts 200 -> 400
    night_init(&n, 1, 1);
    park_drones(&n);
    int sx = n.mz.start_x, sy = n.mz.start_y;
    place_player(&n, 0, sx, sy, DIR_LEFT);
    n.meter = 4;
    activate(&n, 0, 0, n.mz.corners[0][0][0], n.mz.corners[0][0][1], DIR_RIGHT);
    activate(&n, 1, 0, n.mz.corners[0][1][0], n.mz.corners[0][1][1], DIR_LEFT);
    in = none();
    in.pressed[ACT_A] = true;
    ev.n = 0;
    night_tick(&n, &in, &ev);
    CHECK(n.od_t > 0 && n.meter == 0 && n.d[0].spooked && n.d[1].spooked, "send it spooks the active drones");
    CHECK(count_ev(&ev, EV_POWER) == 1, "power event");
    int s0 = n.score;
    n.d[0].m = n.p;
    n.d[0].m.moving = true;
    in = none();
    night_tick(&n, &in, &ev);
    CHECK(n.d[0].state == DS_GONE && n.score - s0 >= 200, "bust 1 = 200 (got %d)", n.score - s0);
    s0 = n.score;
    n.d[1].m = n.p;
    n.d[1].m.moving = true;
    night_tick(&n, &in, &ev);
    CHECK(n.d[1].state == DS_GONE && n.score - s0 >= 400, "bust 2 = 400 (got %d)", n.score - s0);
    in.pressed[ACT_A] = true;
    float od = n.od_t;
    night_tick(&n, &in, &ev);
    CHECK(n.od_t < od, "no second send while sending");
    for (int i = 0; i < 120 * 2.6; i++) night_tick(&n, &in, &ev);
    CHECK(n.d[0].state == DS_DOCK && n.d[0].m.x == n.mz.docks[0][0] && n.d[0].m.y == n.mz.docks[0][1], "a busted drone goes back to its dock to recharge");

    // contact without overdrive costs a life
    night_init(&n, 1, 1);
    park_drones(&n);
    place_player(&n, 0, sx, sy, DIR_LEFT);
    activate(&n, 2, 0, sx, sy, DIR_RIGHT);
    ev.n = 0;
    in = none();
    night_tick(&n, &in, &ev);
    CHECK(n.phase == NP_DYING && n.lives == 2 && count_ev(&ev, EV_DIE) == 1, "caught: a life lost");

    // flip pads: arriving flips the side after the animation; hunters follow through the pad
    night_init(&n, 1, 1);
    park_drones(&n);
    int px = n.mz.pads[0][0], py = n.mz.pads[0][1], pd = -1;
    for (int d = 0; d < 4; d++)
        if (open_(&n, 0, px - DIR_DX[d], py - DIR_DY[d])) { pd = d; break; }
    place_player(&n, 0, px - DIR_DX[pd], py - DIR_DY[pd], pd);
    in = none();
    in.turn = pd;
    ev.n = 0;
    for (int i = 0; i < 20 && n.phase == NP_PLAY; i++) night_tick(&n, &in, &ev);
    CHECK(n.phase == NP_FLIP && count_ev(&ev, EV_FLIP) == 1, "a pad starts the flip");
    for (int i = 0; i < 60; i++) night_tick(&n, &in, &ev);
    CHECK(n.p.face == 1 && n.phase == NP_PLAY, "...and lands on the B side");
    CHECK(n.last_pad[0] == px && n.last_pad[1] == py, "the pad is remembered");
    activate(&n, D_TAILGATE, 0, px - DIR_DX[pd], py - DIR_DY[pd], pd);
    night_drone_target(&n, &n.d[D_TAILGATE], &tx, &ty);
    CHECK(tx == px && ty == py, "Tailgate heads for the pad you used");
    n.p.moving = false;
    n.want = DIR_NONE;
    in = none();
    activate(&n, D_HALLPASS, 0, px - DIR_DX[pd], py - DIR_DY[pd], pd);
    n.d[D_HALLPASS].m.t = 0.99f;
    n.d[D_TAILGATE].state = DS_DOCK;
    for (int i = 0; i < 4; i++) night_tick(&n, &in, &ev);
    CHECK(n.d[D_HALLPASS].m.face == 0, "Hallpass never flips");
    n.d[D_HALLPASS].state = DS_DOCK;
    activate(&n, D_TAILGATE, 0, px - DIR_DX[pd], py - DIR_DY[pd], pd);
    n.d[D_TAILGATE].m.t = 0.99f;
    for (int i = 0; i < 4; i++) night_tick(&n, &in, &ev);
    CHECK(n.d[D_TAILGATE].m.face == 1, "Tailgate follows you through the pad");

    // level clear
    night_init(&n, 1, 1);
    park_drones(&n);
    CHECK(find_run(&n, 0, 3, &rx, &ry), "run for the last spark");
    place_player(&n, 0, rx + 1, ry, DIR_LEFT);
    for (int f = 0; f < 2; f++)
        for (int y = 0; y < NS_H; y++)
            for (int x = 0; x < NS_W; x++)
                if (n.mz.item[f][y][x] == I_SPARK || n.mz.item[f][y][x] == I_CELL) n.mz.item[f][y][x] = I_NONE;
    n.mz.item[0][ry][rx] = I_SPARK;
    n.sparks_left = 1;
    in = none();
    in.turn = DIR_LEFT;
    ev.n = 0;
    for (int i = 0; i < 40; i++) night_tick(&n, &in, &ev);
    CHECK(n.phase == NP_CLEAR && count_ev(&ev, EV_LEVEL) == 1, "last spark clears the level");
    for (int i = 0; i < 120 * 3; i++) night_tick(&n, &in, &ev);
    CHECK(n.level == 2 && n.sparks_left > 60, "next level loaded");

    // determinism + the demo pilot plays a real game
    int sc[2];
    for (int r = 0; r < 2; r++) {
        night_init(&n, 77, 1);
        for (int i = 0; i < 120 * 90 && n.phase != NP_OVER; i++) {
            Input ai = none();
            bool send;
            ai.turn = night_autopilot(&n, &send);
            ai.pressed[ACT_A] = send;
            ev.n = 0;
            night_tick(&n, &ai, &ev);
        }
        sc[r] = n.score;
    }
    CHECK(sc[0] == sc[1], "deterministic (%d vs %d)", sc[0], sc[1]);
    CHECK(sc[0] > 500, "the demo pilot scores (%d)", sc[0]);
}

// ------------------------------------------------------------------------------------------- shatter
static void test_shatter(void) {
    Shatter s;
    Events ev = {0};
    Input in = none();
    const Input in0 = none();
    shatter_init(&s, 1, 1);
    // launch: the ball leaves the paddle upward
    in.pressed[ACT_A] = true;
    shatter_tick(&s, &in, &ev);
    CHECK(!s.ball[0].stuck && s.ball[0].vy < 0, "launch goes up");
    // side wall reflection
    memset(s.b, 0, sizeof s.b);
    s.left = 99;
    s.ball[0] = (Ball){0.3f, 5, -6, -3, true, false};
    in = none();
    for (int i = 0; i < 10; i++) shatter_tick(&s, &in, &ev);
    CHECK(s.ball[0].vx > 0, "bounces off the left wall");
    // paddle: center sends it straight up, the right edge sends it right
    s.px = 8; s.pw = 1.1f;
    s.ball[0] = (Ball){8, SH_PADDLE_Y - 0.4f, 0, 8, true, false};
    for (int i = 0; i < 12; i++) shatter_tick(&s, &in, &ev);
    CHECK(s.ball[0].vy < 0 && fabsf(s.ball[0].vx) <= 0.75f, "center hit goes up (vx %.2f)", s.ball[0].vx);
    s.ball[0] = (Ball){9.0f, SH_PADDLE_Y - 0.4f, 0, 8, true, false};
    s.px = 8;
    for (int i = 0; i < 12; i++) shatter_tick(&s, &in, &ev);
    CHECK(s.ball[0].vy < 0 && s.ball[0].vx > 2.0f, "edge hit angles right (vx %.2f)", s.ball[0].vx);
    // bricks: a 2-hit brick takes two hits; breaking scores and counts down
    shatter_init(&s, 2, 1);
    memset(s.b, 0, sizeof s.b);
    s.b[3][6] = (Brick){2, 2, 0, 0};
    s.left = 1;
    s.ball[0] = (Ball){shatter_brick_x(6), shatter_brick_y(3) + 0.9f, 0, -7, true, false};
    s.phase = SP_PLAY;
    ev.n = 0;
    for (int i = 0; i < 30; i++) shatter_tick(&s, &in0, &ev);
    CHECK(s.b[3][6].hp == 1 && count_ev(&ev, EV_HIT) >= 1, "first hit cracks it (hp %d)", s.b[3][6].hp);
    s.ball[0] = (Ball){shatter_brick_x(6), shatter_brick_y(3) + 0.9f, 0, -7, true, false};
    int sc = s.score;
    ev.n = 0;
    for (int i = 0; i < 30; i++) shatter_tick(&s, &in0, &ev);
    CHECK(s.b[3][6].hp == 0 && s.score > sc && count_ev(&ev, EV_BREAK) == 1, "second hit breaks it");
    CHECK(s.phase == SP_CLEAR, "last brick clears the level");
    // losing the ball costs one
    shatter_init(&s, 3, 1);
    s.phase = SP_PLAY;
    s.ball[0] = (Ball){2, 9.9f, 0, 7, true, false};
    s.px = 12;
    for (int i = 0; i < 60; i++) shatter_tick(&s, &in0, &ev);
    CHECK(s.lives == 2, "dropped ball: lives %d", s.lives);
    // the demo pilot keeps a rally going and breaks glass
    shatter_init(&s, 4, 1);
    int breaks = 0;
    for (int i = 0; i < 120 * 40 && s.phase != SP_OVER; i++) {
        Input pa = none();
        float tx;
        shatter_autopilot(&s, &pa, &tx);
        ev.n = 0;
        shatter_tick(&s, &pa, &ev);
        breaks += count_ev(&ev, EV_BREAK);
    }
    CHECK(breaks >= 15, "demo pilot breaks bricks (%d)", breaks);
    CHECK(s.lives >= 2, "…and mostly keeps the ball (lives %d)", s.lives);
}


// ------------------------------------------------------------------------------------------- skate
static void sk_set(Rider *r, const Cell *c, int n, int dir) {
    memset(r, 0, sizeof *r);
    for (int i = 0; i < n; i++) r->body[i] = c[i];
    r->len = n;
    r->dir = dir;
    r->alive = true;
}

static void test_skate(void) {
    Skate s;
    Events ev = {0};
    skate_init(&s, 1, SK_TWO_PLAYERS);
    CHECK(s.r[0].dir == DIR_RIGHT && s.r[1].dir == DIR_LEFT && s.phase == SKP_READY, "riders start facing each other");
    Cell h0 = skate_head(&s.r[0]), h1 = skate_head(&s.r[1]);
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    skate_step(&s, &ev);
    CHECK(skate_head(&s.r[0]).x == h0.x + 1 && skate_head(&s.r[1]).x == h1.x - 1, "both move each step");
    // player 2's input is direction + 1, so a zeroed Input steers nobody
    Input in = none();
    int d1 = s.r[1].dir;
    skate_tick(&s, &in, &ev);
    CHECK(s.r[1].nq == 0 && s.r[1].dir == d1, "zeroed input: player 2 untouched");
    in.turn2 = 1 + DIR_UP;
    skate_tick(&s, &in, &ev);
    CHECK(s.r[1].nq == 1 && s.r[1].queue[0] == DIR_UP, "turn2 steers player 2");

    // a wall: the crasher takes a letter, the other wins the round
    skate_init(&s, 2, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    Cell a1[] = {{27, 5}, {28, 5}, {29, 5}, {30, 5}};
    Cell b1[] = {{10, 12}, {9, 12}, {8, 12}, {7, 12}};
    sk_set(&s.r[0], a1, 4, DIR_RIGHT);
    sk_set(&s.r[1], b1, 4, DIR_LEFT);
    ev.n = 0;
    skate_step(&s, &ev);
    skate_step(&s, &ev);
    CHECK(s.phase == SKP_ROUND && s.crashed == 0 && s.letters[0] == 1 && s.rounds_won[1] == 1 && s.letters[1] == 0, "wall: P1 takes an S");
    // head-on into the same cell: a draw, nobody gets a letter
    skate_init(&s, 3, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    Cell a2[] = {{10, 8}, {11, 8}, {12, 8}, {13, 8}};
    Cell b2[] = {{18, 8}, {17, 8}, {16, 8}, {15, 8}};
    sk_set(&s.r[0], a2, 4, DIR_RIGHT);
    sk_set(&s.r[1], b2, 4, DIR_LEFT);
    skate_step(&s, &ev);
    CHECK(s.crashed == 2 && s.letters[0] == 0 && s.letters[1] == 0, "heads meet: a draw");
    // heads swapping through each other: also a draw
    skate_init(&s, 3, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    Cell a3[] = {{11, 8}, {12, 8}, {13, 8}, {14, 8}};
    Cell b3[] = {{18, 8}, {17, 8}, {16, 8}, {15, 8}};
    sk_set(&s.r[0], a3, 4, DIR_RIGHT);
    sk_set(&s.r[1], b3, 4, DIR_LEFT);
    skate_step(&s, &ev);
    CHECK(s.crashed == 2, "passing through each other: a draw");
    // into the other's body
    skate_init(&s, 4, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    Cell a4[] = {{10, 6}, {10, 7}, {10, 8}, {10, 9}};   // P1 heading down
    Cell b4[] = {{14, 10}, {13, 10}, {12, 10}, {11, 10}, {10, 10}, {9, 10}};   // P2's body crosses below
    sk_set(&s.r[0], a4, 4, DIR_DOWN);
    sk_set(&s.r[1], b4, 6, DIR_LEFT);
    skate_step(&s, &ev);
    CHECK(s.crashed == 0 && s.letters[0] == 1, "into their ribbon: your letter");
    // gems grow you by two
    skate_init(&s, 5, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    Cell a5[] = {{5, 4}, {6, 4}, {7, 4}, {8, 4}};
    sk_set(&s.r[0], a5, 4, DIR_RIGHT);
    s.gem[0] = (Cell){9, 4};
    s.gem[1] = (Cell){0, 0};
    skate_step(&s, &ev);
    skate_step(&s, &ev);
    CHECK(s.r[0].len == 6 && s.gems[0] == 1, "a gem grows you by two (len %d)", s.r[0].len);
    // five letters spells it: the match is over
    skate_init(&s, 6, SK_TWO_PLAYERS);
    s.letters[1] = 4;
    s.phase = SKP_PLAY;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    Cell a6[] = {{10, 12}, {11, 12}, {12, 12}, {13, 12}};
    Cell b6[] = {{3, 5}, {2, 5}, {1, 5}, {0, 5}};   // column 0 is the last playable one
    sk_set(&s.r[0], a6, 4, DIR_RIGHT);
    sk_set(&s.r[1], b6, 4, DIR_LEFT);
    ev.n = 0;
    skate_step(&s, &ev);
    CHECK(s.phase == SKP_MATCH && s.winner == 0 && count_ev(&ev, EV_OVER) == 1, "SKATE spelled: player 1 wins");
    // CPU vs CPU: plays whole rounds, deterministic, and a match ends
    int rounds[2];
    for (int r = 0; r < 2; r++) {
        skate_init(&s, 77, SK_TWO_PLAYERS);
        for (int i = 0; i < 120 * 300 && s.phase != SKP_MATCH; i++) {
            Input ai = none();
            if (s.phase == SKP_PLAY) { ai.turn = skate_autopilot(&s, 0, rng_int(&s.rng, 100) < 10); ai.turn2 = 1 + skate_autopilot(&s, 1, rng_int(&s.rng, 100) < 10); }
            ev.n = 0;
            skate_tick(&s, &ai, &ev);
        }
        rounds[r] = s.round;
    }
    CHECK(rounds[0] == rounds[1], "deterministic (%d vs %d rounds)", rounds[0], rounds[1]);
    CHECK(s.phase == SKP_MATCH && s.round >= 5, "a CPU-vs-CPU match finishes (%d rounds, phase %d)", s.round, s.phase);
    CHECK(s.gems[0] + s.gems[1] > 10, "the pilots eat (%d gems)", s.gems[0] + s.gems[1]);
    // overtime: past 30 s both ribbons grow every step
    skate_init(&s, 8, SK_TWO_PLAYERS);
    s.phase = SKP_PLAY;
    s.phase_t = SK_OVERTIME + 1;
    s.gem[0] = s.gem[1] = (Cell){0, 0};
    int l0 = s.r[0].len, l1 = s.r[1].len;
    skate_step(&s, &ev);
    skate_step(&s, &ev);
    CHECK(s.r[0].len == l0 + 2 && s.r[1].len == l1 + 2, "overtime: both grow every step (%d->%d)", l0, s.r[0].len);
}

// Play a seeded circuit through the same pilot and input path used by the launcher.
static int circuit(void) {
    Survivors s;
    sv_init(&s,7,SV_FIRE);
    int seen=1<<s.world, cards=0, lucky=0, gates=0, active=0, dense=0;
    for (int step=0;step<125000 && !s.outcome;step++) {
        Events ev={0};
        Input in=none();
        if (s.picking==1) {
            cards++;
            CHECK(s.choices==3 || s.choices==4,"three or four choices");
            CHECK(sv_weapon(s.offer[0]) && !sv_weapon(s.offer[1]),"weapon and item");
            if (s.choices==4) {
                lucky++;
                CHECK(s.offer[3]==SV_SOUL+(int)s.world,"souvenir matches this world");
            }
            for (int i=0;i<s.choices;i++) for (int j=0;j<i;j++)
                CHECK(s.offer[i]!=s.offer[j],"distinct upgrades");
        }
        if (s.gates==1) {
            gates++;
            CHECK(s.clock==gates*105*120,"door %d opened at tick %d",gates,s.clock);
            for (int i=s.stage+1;i<SV_HEADS;i++)
                CHECK(!(seen & (1<<s.route[i])),"unvisited destinations only");
        }
        if (s.gates==1 || s.picking==1) {
            int tick=s.clock, hp=s.hp, foes=s.foes;
            bool search=s.gates!=0;
            in.pressed[ACT_A]=true;
            sv_tick(&s,&in,&ev);
            if (search) CHECK(s.gates==SV_SEARCH,"skipping the search cannot choose a door");
            in=none();
            for (int i=0;i<600;i++) sv_tick(&s,&in,&ev);
            CHECK((s.gates || s.picking) && s.clock==tick && s.hp==hp && s.foes==foes,
                  "a held hop cannot confirm and menus freeze the field");
        }
        int old=s.stage, gear[SV_CARDS];
        if (s.gates) memcpy(gear,s.rank,sizeof gear);
        if (!s.picking && !s.gates && !s.transition && !s.opening) active++;
        sv_pilot(&s,&in);
        sv_tick(&s,&in,&ev);
        if (!s.gates && s.clock%SV_DURATION>=75*SV_HZ && !(s.clock%30)) {
            int visible=0;
            for (int i=0;i<s.foes;i++) {
                SvPoint d=sv_sub(s.foe[i].pos,s.pos);
                visible+=fabsf(d.x)<=750 && fabsf(d.y)<=375;
            }
            if (visible>100) dense|=1<<s.stage;
        }
        if (s.stage!=old) {
            CHECK(s.head==SV_FIRE && !(seen&(1<<s.world)),"new world, same attack");
            CHECK(!memcmp(gear,s.rank,sizeof gear),"gear carries across doors");
            seen|=1<<s.world;
        }
    }
    CHECK(dense==255,"all eight final waves put over 100 enemies on screen");
    CHECK(s.outcome==1 && gates==7 && seen==255,"eight distinct wins");
    CHECK(s.clock==100800 && active==s.clock,"840 active seconds, %d ticks",active);
    CHECK(cards>15 && lucky>0 && lucky<cards,"run has both draws and a lasting build");
    return s.score;
}

static void test_survivors(void) {
    Events ev={0};
    Survivors s;
    for (int head=0;head<SV_HEADS;head++) {
        sv_init(&s,9,head);
        Input in=none();
        for (int i=0;i<120;i++) { ev.n=0; sv_tick(&s,&in,&ev); }
        CHECK(s.volley && (int)s.head==head && s.world==s.head,"automatic starter %s",sv_ids[head]);
    }
    sv_init(&s,7,SV_FIRE);
    s.spawn_wait=s.reload=500;
    s.foes=1;
    s.foe[0].pos=(SvPoint){200,0};
    Input still=none();
    sv_tick(&s,&still,&ev);
    CHECK(fabsf(s.foe[0].travel-(200-s.foe[0].pos.x))<.0001f,"stride tracks distance");
    float travel=s.foe[0].travel;
    s.foe[0].hold=10;
    sv_tick(&s,&still,&ev);
    CHECK(s.foe[0].travel==travel,"held enemy stops walking");
    sv_init(&s,7,SV_RING);
    for (int i=0;i<7;i++) {
        s.clock=(i+1)*SV_DURATION-1;
        s.immune=120;
        s.transition=0;
        SvHead next=s.route[i+(i<6?2:1)];
        Input in=none();
        for (int j=0;j<SV_DOORS;j++) { ev.n=0; sv_tick(&s,&in,&ev); }
        CHECK(s.gates==SV_DOORS && s.clock==(i+1)*SV_DURATION,"search pauses clock");
        in.pressed[ACT_RIGHT]=in.pressed[ACT_A]=true;
        sv_tick(&s,&in,&ev);
        CHECK(s.world==next && s.stage==i+1,"right door or only door at stage %d",i);
    }
    sv_init(&s,7,SV_FIRE);
    s.hp=80;
    s.foes=0; s.spawn_wait=2*SV_HZ;
    s.rank[SV_REGEN]=3;
    Input dash=none();
    dash.held[ACT_RIGHT]=dash.pressed[ACT_A]=true;
    for (int i=0;i<SV_HZ;i++) {
        ev.n=0;
        sv_tick(&s,&dash,&ev);
        dash.pressed[ACT_A]=false;
        if (i<SV_SAFE) CHECK(s.safe && s.immune,"visible dash protection");
        if (i==SV_DASH-1) CHECK(fabsf(s.pos.x-290)<1,"dash range");
    }
    CHECK(!s.safe && s.hp==81 && s.cooldown<2*SV_HZ,"moving heal and faster recovery");
    sv_init(&s,7,SV_RING);
    s.clock=47*SV_HZ;
    s.foes=0;
    s.spawn_wait=s.reload=500;
    for (int i=0;i<170;i++) {
        Input idle=none();
        ev.n=0;
        sv_tick(&s,&idle,&ev);
        if (i==110) CHECK(s.foe[0].action && !s.shots,"miniboss signals before firing");
    }
    CHECK(s.foe[0].kind==SV_MINI && s.foe[0].recovery && s.shots==5 && s.shot[0].kind==SV_HOSTILE &&
          sv_sq(s.shot[0].vel)<120*120,"slow spreading volley");
    for (int pad=0;pad<2;pad++) {
        sv_init(&s,7,SV_FIRE);
        s.clock=12*SV_HZ;
        s.hp=60;
        s.foes=0;
        s.spawn_wait=4*SV_HZ;
        Input idle=none();
        sv_tick(&s,&idle,&ev);
        s.pos=s.pad[pad];
        for (int i=0;i<SV_HZ;i++) { ev.n=0; sv_tick(&s,&idle,&ev); }
        CHECK(!s.window && s.score==250 && s.hp==(pad?60:78) && !!s.boon==pad,
              "exactly one reward at the crossroads");
    }
    for (int dodge=0;dodge<2;dodge++) {
        sv_init(&s,7,SV_RING);
        s.clock=83*SV_HZ;
        s.foes=0;
        s.spawn_wait=s.reload=500;
        for (int i=0;i<210;i++) {
            Input idle=none();
            idle.held[ACT_LEFT]=dodge && i>=100;
            ev.n=0;
            sv_tick(&s,&idle,&ev);
            if (i==100) CHECK(s.slamming && s.next_fan<SV_WINDUP && s.hp==100,
                              "slam locks the original target before damage");
        }
        CHECK(!s.slamming && (dodge?s.hp==100:s.hp<100),"guardian slam can be sidestepped");
    }
    sv_init(&s,7,SV_SUN);
    for (int i=0;i<125000 && !s.outcome;i++) {
        Input in=none();
        in.pressed[ACT_A]=s.picking>=30 || s.gates>=SV_DOORS;
        ev.n=0;
        sv_tick(&s,&in,&ev);
    }
    CHECK(s.outcome<0 && !s.hp,"standing still is dangerous");
    sv_init(&s,7,SV_RING);
    s.foes=2;
    s.spawn_wait=500;
    for(int j=0;j<2;j++) {
        s.foe[j].kind=j?SV_TANK:SV_MITE;
        s.foe[j].pos=(SvPoint){j?48:-48,0};
        s.foe[j].hp=100;
    }
    for(int j=0;j<11;j++) {
        Input rest=none();
        ev.n=0;
        sv_tick(&s,&rest,&ev);
    }
    CHECK(s.foe[0].hp<s.foe[1].hp && s.foe[1].hp<100,"armor resists the Ring");
    for (int head=0;head<SV_HEADS;head++) {
        sv_init(&s,7,head);
        CHECK(sv_weapon(sv_partner(head)) && sv_pair(&s,sv_partner(head)), "paired gear %s",sv_ids[head]);
    }
    s.rank[SV_SACK]=1;
    CHECK(sv_pair(&s,SV_POLE),"gear pair");
    for(int power=0;power<SV_POWERS;power++) {
        sv_init(&s,7,SV_FIRE);
        s.hp=50;
        s.foes=1;
        s.spawn_wait=s.reload=500;
        s.foe[0].pos=(SvPoint){285,0};
        s.supply[0]=(SvSupply){.type=power,.age=16};
        s.supplies=1;
        s.drop[0]=(SvDrop){{410,0},1,false};
        s.drops=1;
        Input in=none();
        ev.n=0;
        sv_tick(&s,&in,&ev);
        CHECK(!s.supplies && s.notice && (int)s.last_power==power,"collect supply %d",power);
        if(power==SV_MAGNET) CHECK(s.drop[0].pulled,"magnet reaches distant gems");
        if(power==SV_SEND) CHECK(!s.foes,"Send clears the screen");
        if(power==SV_HEART) CHECK(s.hp==82,"heart heals");
        if(power==SV_RUSH) CHECK(s.rush==600,"speed duration");
        if(power==SV_FREEZE) CHECK(s.foe[0].age==0 && s.freeze==360,"freeze pauses swarm");
    }
    sv_init(&s,7,SV_FIRE);
    s.supply[0]=(SvSupply){.type=SV_SEND,.prop=true};
    s.supplies=1;
    Input smash=none();
    smash.pressed[ACT_A]=true;
    sv_tick(&s,&smash,&ev);
    CHECK(s.supplies==1 && !s.supply[0].prop,"dash breaks prop before collection");
    for (int skip=0;skip<2;skip++) {
        sv_init(&s,7,SV_FIRE);
        s.foes=1;
        s.foe[0].kind=SV_MINI;
        s.foe[0].hp=0;
        s.spawn_wait=s.reload=500;
        s.rank[SV_SACK]=1;
        Input in=none();
        ev.n=0;
        sv_tick(&s,&in,&ev);
        CHECK(s.treasure && !s.opening,"miniboss leaves chest on the ground");
        s.pos=s.chest;
        sv_tick(&s,&in,&ev);
        CHECK(!s.treasure && s.opening && s.prizes>=1 && s.prizes<=3,"chest opens on contact");
        int tick=s.clock, ranks=s.rank[SV_HEAD]+s.rank[SV_SACK];
        CHECK(ranks==2+s.prizes,"only owned equipment upgraded");
        in.pressed[ACT_A]=skip;
        if(skip) { sv_tick(&s,&in,&ev); CHECK(s.opening==sv_land(s.prizes,s.prizes-1),"first press lands every reel"); }
        for(int j=0;s.opening && j<850;j++) sv_tick(&s,&in,&ev);
        CHECK(!s.opening && s.clock==tick && ranks==s.rank[SV_HEAD]+s.rank[SV_SACK],"opening pauses play and cannot roll twice");
    }
    sv_init(&s,7,SV_FIRE);
    s.rank[SV_HEAD]=sv_cards[SV_HEAD].cap;
    s.treasure=true;
    s.chest=s.pos;
    int capacity=s.maxhp;
    sv_tick(&s,&still,&ev);
    CHECK(s.opening && !s.rank[SV_MALLOW] && s.maxhp==capacity+10*s.prizes,"capped kit gains base health only");
    for(int i=0;i<SV_FUSIONS;i++) {
        SvHead original=i==SV_TETHER?SV_FIRE:i;
        sv_init(&s,23,original);
        const SvRecipe *r=&sv_recipes[i];
        s.rank[r->first]=2;
        s.rank[r->second]=1;
        bool ready=false;
        CHECK(!sv_ready(&s,i) && sv_match(&s,r->second,&ready)==r->first && ready,"last matching rank");
        s.rank[r->second]=2;
        CHECK(sv_ready(&s,i) && !s.fused,"no fusion without a Stash");
        s.treasure=true; s.chest=s.pos; ev.n=0;
        sv_tick(&s,&still,&ev);
        CHECK(s.fused==(1<<i) && !s.rank[r->second] && s.head==original,"merge preserves Deck identity");
        CHECK(i==SV_TETHER ? s.rank[SV_HEAD]==1 && s.tether_rank==2 && !s.rank[SV_POLE] : s.rank[SV_HEAD]==2,"one slot after fusion");
        Input skip=none(); skip.pressed[ACT_A]=true;
        sv_tick(&s,&skip,&ev);
        CHECK(s.opening==SV_FINALE,"skip to fused result");
        sv_tick(&s,&skip,&ev);
        CHECK(!s.opening && !sv_ready(&s,i),"continue after fusion");
    }
    sv_init(&s,7,SV_RING);
    s.rank[SV_HEAD]=s.rank[SV_POLE]=s.rank[SV_SACK]=2;
    s.treasure=true; s.chest=s.pos; ev.n=0;
    sv_tick(&s,&still,&ev);
    CHECK(s.options==2 && !s.fused,"multiple matches wait for input");
    Input pick=none(); pick.pressed[ACT_RIGHT]=pick.pressed[ACT_A]=true;
    sv_tick(&s,&pick,&ev);
    CHECK(s.fused==(1<<SV_TETHER) && s.rank[SV_HEAD]==2,"choose gear fusion");
    // A full kit can roll immediate powers, never three identical HP awards.
    for(int count=1;count<=3;count++) {
        sv_init(&s,7,SV_FIRE);
        for(int seed=1;;seed++) {
            rng_seed(&s.loot,seed);
            Rng copy=s.loot;
            int roll=rng_int(&copy,20);
            if((roll==0?3:roll<6?2:1)==count) break;
        }
        s.rank[SV_HEAD]=sv_cards[SV_HEAD].cap;
        s.treasure=true; s.chest=s.pos;
        ev.n=0;
        sv_tick(&s,&still,&ev);
        CHECK(s.prizes==count,"correct Stash tier");
        if(count==1) CHECK(s.maxhp==110,"single max health");
        else CHECK(s.maxhp==100 && s.freeze && s.rush && (count<3 || s.last_power==SV_SEND),"full kit gets powers");
    }
    SvBudget budget={0};
    sv_budget(&budget,.1);
    CHECK(!budget.lean,"one stall keeps full detail");
    for(int j=0;j<35;j++) sv_budget(&budget,.03);
    CHECK(budget.lean,"sustained slow frames reduce decoration");
    for(int j=0;j<60;j++) sv_budget(&budget,1./60);
    CHECK(budget.lean,"hold reduced detail during recovery");
    for(int j=0;j<90;j++) sv_budget(&budget,1./60);
    CHECK(!budget.lean,"restore decoration after sustained headroom");
    int score=circuit();
    CHECK(score>0 && score==circuit(),"deterministic tour score");
}

// Optional CSV pilot study. Start each world at rank three without level-up
// choices. Floor powers and chest upgrades remain part of the run.
static const int gear[]={SV_SACK,SV_PLANE_CARD,SV_LADDER_CARD,SV_POLE,SV_PENCIL};
static const char *weapon_name(int i) {
    if (i<0) return "-";
    return i<SV_HEADS?sv_ids[i]:sv_cards[gear[i-SV_HEADS]].title;
}
static void trial(int a,int b,int seed,SvHead world,int fusion) {
    Survivors s;
    bool solo_gear=a>=SV_HEADS;
    sv_init(&s,seed,solo_gear?SV_RING:a);
    s.world=world;
    s.rank[SV_HEAD]=solo_gear?0:3;
    if (solo_gear) s.rank[gear[a-SV_HEADS]]=3;
    if (b>=SV_HEADS) s.rank[gear[b-SV_HEADS]]=3;
    if(fusion>=0) {
        const SvRecipe *r=&sv_recipes[fusion];
        s.rank[r->first]=s.rank[r->second]=3;
        s.treasure=true;
        s.chest=s.pos;
    }
    while (s.clock<SV_DURATION && !s.outcome && !s.gates) {
        s.xp=0;
        s.picking=0;
        if (solo_gear) s.reload=500;
        Input in=none();
        Events ev={0};
        sv_pilot(&s,&in);
        sv_tick(&s,&in,&ev);
    }
    printf("%s,%s,%s,%d,%.0f,%d,%.3f,%d,%.0f\n",fusion<0?weapon_name(a):sv_recipes[fusion].name,weapon_name(b),
           sv_ids[world],seed,s.dealt,s.kills,s.clock/(double)SV_HZ,s.taken,s.elite);
    fflush(stdout);
}
static void weapon_matrix(void) {
    enum { TOTAL=SV_HEADS+sizeof gear/sizeof *gear };
    int seeds[]={7,23,91};
    SvHead worlds[]={SV_FIRE,SV_CODE,SV_CATS};
    puts("main,pair,world,seed,damage,kills,seconds,taken,elite");
    for (int a=0;a<TOTAL;a++) for(int z=0;z<3;z++) {
        if (a<SV_HEADS) for(int w=0;w<SV_HEADS;w++) trial(a,-1,seeds[z],w,-1);
        else trial(a,-1,seeds[z],worlds[z],-1);
    }
    for (int a=0;a<TOTAL;a++) for (int b=SV_HEADS;b<TOTAL;b++)
        if (b>a) for(int z=0;z<3;z++) trial(a,b,seeds[z],worlds[z],-1);
}

// A normal wave runs out of targets. Keep durable targets in three formations
// to measure damage potential without the ceiling from killing the entire wave.
static void fusion_matrix(void) {
    puts("recipe,formation,seed,pair,fused");
    for(int i=0;i<SV_FUSIONS;i++) for(int j=0;j<3;j++) for(int z=0;z<3;z++) {
        int seed=(int[]){7,23,91}[z];
        printf("%s,%d,%d",sv_recipes[i].name,j,seed);
        for(int on=0;on<2;on++) {
            Survivors s;
            sv_init(&s,seed,i==SV_TETHER?SV_RING:i);
            const SvRecipe *r=&sv_recipes[i];
            s.rank[SV_HEAD]=0;
            s.rank[r->first]=s.rank[r->second]=3;
            s.foes=0;
            s.spawn_wait=s.immune=9999;
            s.treasure=on;
            s.chest=s.pos;
            Input in=none();
            Events ev={0};
            if(i==SV_TETHER) s.reload=9999;
            sv_tick(&s,&in,&ev);
            s.opening=0;
            s.foes=j==0?9:j==1?45:88;
            for(int n=0;n<s.foes;n++) {
                float angle=seed+n*2.39996f;
                float range=55+(n*83+seed)%(j==2?410:200);
                s.foe[n]=(SvFoe){.kind=j?SV_MITE:SV_TANK,.pos=sv_mul(sv_axis(angle),range),
                    .hp=100000,.maxhp=100000,.radius=j?12:22,.serial=n+1};
            }
            for(int t=0;t<720;t++) {
                ev.n=0;
                sv_tick(&s,&in,&ev);
            }
            printf(",%.0f",s.dealt);
        }
        puts("");
    }
}

int main(int argc,char **argv) {
    if(argc==2 && !strcmp(argv[1],"--survivors-evolved")) {
        puts("main,pair,world,seed,damage,kills,seconds,taken,elite");
        for(int i=0;i<SV_FUSIONS;i++) for(int w=0;w<SV_HEADS;w++)
            for(int z=0;z<3;z++) trial(i,-1,(int[]){7,23,91}[z],w,i);
        return 0;
    }
    if(argc==2 && !strcmp(argv[1],"--survivors-fusions")) { fusion_matrix(); return 0; }
    if (argc==2 && !strcmp(argv[1],"--survivors-weapons")) {
        weapon_matrix();
        return 0;
    }
    test_grind();
    test_night();
    test_shatter();
    test_skate();
    test_survivors();
    printf("%s: %d checks, %d failed\n", fails ? "FAIL" : "ok", checks, fails);
    return fails ? 1 : 0;
}
