// BrOS Arcade: app glyphs (transparent neon art; Fit puts them on its tiles). SPDX-License-Identifier: MIT
#include "gfx.h"
#include "shelf.h"
#include "core.h"
#include "survivors_art.h"
#include <string.h>
#include <stdio.h>

static void ribbon(Gfx *g, const float (*p)[2], int n, float r, float k) {
    const Palette *P = gfx_palette(g);
    for (int pass = 0; pass < 4; pass++)
        for (int i = 0; i + 1 < n; i++) {
            float x0 = p[i][0] * k, y0 = p[i][1] * k, x1 = p[i + 1][0] * k, y1 = p[i + 1][1] * k;
            float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));
            float rr = pass == 1 ? r + 5 * k : pass == 3 ? r * 0.25f : r;
            Shape s = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
            s.rc = (x1 - x0) / L; s.rs = (y1 - y0) / L;
            float t0 = (float)i / (n - 1) * 0.85f, t1 = (float)(i + 1) / (n - 1) * 0.85f;
            float span = (L + 2 * rr) / L;
            s.extra[0] = t0 - (t1 - t0) * (span - 1) / 2;
            s.extra[1] = (t1 - t0) * span;
            if (pass == 0) { s.type = SH_CAPSULE + 16 * (SF_ADD | SF_GRAD | SF_HOLLOW); s.edge = col(1, 1, 1, 0.55f); s.glow = r * 0.8f; }
            else if (pass == 1) { s.fill = col_a(P->bg, 1); }
            else if (pass == 2) { s.type = SH_CAPSULE + 16 * SF_GRAD; s.fill = col(1, 1, 1, 1); s.extra[3] = 0.9f; }
            else { s.type = SH_CAPSULE + 16 * SF_GRAD; s.fill = col(1, 1, 1, 0.9f); s.extra[2] = 0.6f; }
            gfx_push(g, &s);
        }
}

static void kite(Gfx *g, float x, float y, float size, float ang, float k) {
    Shape s = shape(SH_KITE, x * k, y * k, size * k, size * k);
    s.type = SH_KITE + 16 * SF_CONIC;
    s.rc = cosf(ang); s.rs = sinf(ang);
    s.fill = col(1, 1, 1, 1);
    s.edge = col(1, 1, 1, 1.1f);
    s.ew = 6 * k;
    s.glow = 10 * k;
    gfx_push(g, &s);
}

bool icon_render(Gfx *g, const char *which, int size, const char *out) {
    const Palette *P = gfx_palette(g);
    float k = size / 512.0f;
    gfx_begin_icon(g, size, size, 1);
    if (!strcmp(which, "arcade")) {
        Shape r = shape(SH_RING, 256 * k, 256 * k, 200 * k, 200 * k);
        r.type = SH_RING + 16 * SF_CONIC;
        r.p1 = 168 * k; r.ew = 34 * k; r.edge = col(1, 1, 1, 1.05f); r.glow = 14 * k; r.extra[0] = 0.25f;
        gfx_push(g, &r);
        kite(g, 268, 256, 104, 0, k);
    } else if (!strcmp(which, "cartridges")) {
        shelf_glyph(g, size / 2.f, size / 2.f, size);
    } else if (!strcmp(which, "survivors")) {
        gfx_set_pet_style(g, 2);  // The launcher always wears the neon ring.
        sv_face(g, 256*k, 256*k, 137*k, (SvPose){.dx=.5f, .cast=.8f});
    } else if (!strcmp(which, "grind")) {
        const float p[][2] = {{96, 420}, {96, 288}, {256, 288}, {256, 150}, {380, 150}};
        ribbon(g, p, 5, 30 * k, k);
        kite(g, 410, 150, 52, 0, k);
        Shape gm = shape(SH_GEM, 400 * k, 380 * k, 58 * k, 58 * k);
        gm.fill = pal_stop(P, 4); gm.edge = col_a(col_white_hot(pal_stop(P, 4), 0.4f), 1.2f); gm.ew = 5 * k; gm.glow = 10 * k;
        gfx_push(g, &gm);
    } else if (!strcmp(which, "night")) {
        // a night skatepark from above: two 45-degree rails, a spark line down the run, a drone, the board
        for (int i = 0; i < 2; i++) {
            float x0 = (120 + i * 150) * k, y0 = 90 * k, x1 = (300 + i * 150) * k, y1 = 270 * k;
            float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0)), r = 18 * k;
            Shape t = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + r, r);
            t.type = SH_CAPSULE + 16 * SF_HOLLOW;
            t.rc = (x1 - x0) / L; t.rs = (y1 - y0) / L;
            t.edge = col_a(P->accent, 1.1f); t.ew = 8 * k; t.glow = 10 * k;
            gfx_push(g, &t);
        }
        for (int i = 0; i < 4; i++) {
            Shape d = shape(SH_DIAMOND, (215 + i * 38) * k, (110 + i * 38) * k, 12 * k, 12 * k);
            d.fill = col_white_hot(pal_rainbow(P, i * 0.15f), 0.4f); d.glow = 4 * k; d.edge = col_a(d.fill, 0.8f);
            gfx_push(g, &d);
        }
        Col c = pal_stop(P, 0);   // the drone: body, four rotors
        float dx = 380 * k, dy = 380 * k;
        for (int i = 0; i < 4; i++) {
            float an = 0.785398f + i * 1.570796f;
            Shape ring = shape(SH_RING, dx + cosf(an) * 52 * k, dy + sinf(an) * 52 * k, 32 * k, 32 * k);
            ring.p1 = 26 * k; ring.ew = 7 * k; ring.edge = col_a(c, 1.1f); ring.glow = 8 * k;
            gfx_push(g, &ring);
        }
        Shape body = shape(SH_OCT, dx, dy, 34 * k, 34 * k);
        body.fill = col_a(col_mix(P->bg, c, 0.3f), 1); body.edge = col_a(c, 1.2f); body.ew = 6 * k; body.glow = 8 * k;
        gfx_push(g, &body);
        Shape vis = shape(SH_CAPSULE, dx, dy, 22 * k, 6 * k);
        vis.fill = col_white_hot(c, 0.6f);
        gfx_push(g, &vis);
        Shape deck = shape(SH_BOX, 140 * k, 390 * k, 80 * k, 26 * k);   // the board
        deck.type = SH_BOX + 16 * SF_CONIC; deck.p1 = 23 * k;
        deck.rc = cosf(-0.6f); deck.rs = sinf(-0.6f);
        deck.fill = col_a(col_mix(P->bg, P->accent, 0.35f), 1); deck.edge = col(1, 1, 1, 1.1f); deck.ew = 6 * k; deck.glow = 10 * k;
        gfx_push(g, &deck);
        Shape rider = shape(SH_CIRCLE, 140 * k, 390 * k, 16 * k, 16 * k);
        rider.fill = col(1, 1, 1, 1); rider.edge = col_a(P->accent, 1); rider.ew = 4 * k; rider.glow = 8 * k;
        gfx_push(g, &rider);
    } else if (!strcmp(which, "shatter")) {
        for (int r = 0; r < 3; r++)
            for (int c = 0; c < 3; c++) {
                if (r == 2 && c == 1) continue;
                Col cc = pal_rainbow(P, r * 0.18f + 0.02f);
                Shape b = shape(SH_BOX, (136 + c * 120) * k, (120 + r * 62) * k, 52 * k, 22 * k);
                b.p1 = 12 * k; b.fill = col_a(col_mix(P->bg, cc, 0.4f), 1); b.edge = col_a(col_white_hot(cc, 0.2f), 1.1f); b.ew = 6 * k; b.glow = 8 * k;
                gfx_push(g, &b);
            }
        for (int i = 0; i < 4; i++) {
            Shape t = shape(SH_TRI, (240 + i * 22) * k, (262 + (i & 1) * 26) * k, 18 * k, 18 * k);
            t.rc = cosf(i * 1.7f); t.rs = sinf(i * 1.7f);
            t.type = SH_TRI + 16 * SF_HOLLOW; t.edge = col_a(pal_rainbow(P, 0.36f), 1); t.ew = 4 * k; t.glow = 4 * k;
            gfx_push(g, &t);
        }
        Shape ball = shape(SH_CIRCLE, 300 * k, 350 * k, 26 * k, 26 * k);
        ball.type = SH_CIRCLE + 16 * SF_CONIC; ball.fill = col(1, 1, 1, 1); ball.edge = col(1, 1, 1, 1); ball.ew = 5 * k; ball.glow = 12 * k;
        gfx_push(g, &ball);
        Shape pd = shape(SH_BOX, 256 * k, 430 * k, 130 * k, 22 * k);
        pd.type = SH_BOX + 16 * (SF_GRAD | SF_CONIC); pd.p1 = 18 * k; pd.fill = col(1, 1, 1, 1); pd.extra[1] = 0.9f; pd.extra[3] = 0.9f;
        pd.edge = col(1, 1, 1, 1); pd.ew = 5 * k; pd.glow = 10 * k;
        gfx_push(g, &pd);
    } else if (!strcmp(which, "skate")) {
        // two ribbons, warm and cool, heading at each other
        const float a[][2] = {{70, 120}, {70, 220}, {200, 220}, {200, 300}};
        const float b[][2] = {{442, 400}, {442, 300}, {312, 300}, {312, 220}};
        for (int who = 0; who < 2; who++) {
            const float (*p)[2] = who ? b : a;
            for (int pass = 0; pass < 4; pass++)
                for (int i = 0; i < 3; i++) {
                    float x0 = p[i][0] * k, y0 = p[i][1] * k, x1 = p[i + 1][0] * k, y1 = p[i + 1][1] * k;
                    float L = sqrtf((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0)), r = 26 * k;
                    float rr = pass == 1 ? r + 5 * k : pass == 3 ? r * 0.25f : r;
                    Shape sh = shape(SH_CAPSULE, (x0 + x1) / 2, (y0 + y1) / 2, L / 2 + rr, rr);
                    sh.rc = (x1 - x0) / L; sh.rs = (y1 - y0) / L;
                    float h = who ? 0.55f : 0.0f;
                    sh.extra[0] = h + i * 0.08f; sh.extra[1] = 0.08f;
                    if (pass == 0) { sh.type = SH_CAPSULE + 16 * (SF_ADD | SF_GRAD | SF_HOLLOW); sh.edge = col(1, 1, 1, 0.5f); sh.glow = r * 0.8f; }
                    else if (pass == 1) sh.fill = col_a(P->bg, 1);
                    else if (pass == 2) { sh.type = SH_CAPSULE + 16 * SF_GRAD; sh.fill = col(1, 1, 1, 1); sh.extra[3] = 0.9f; }
                    else { sh.type = SH_CAPSULE + 16 * SF_GRAD; sh.fill = col(1, 1, 1, 0.9f); sh.extra[2] = 0.6f; }
                    gfx_push(g, &sh);
                }
        }
        kite(g, 232, 300, 44, 0, k);
        kite(g, 280, 220, 44, 3.14159f, k);
    } else {
        return false;
    }
    gfx_flush(g);
    return gfx_save_scene_png(g, out);
}
