// BrOS Arcade: particles and shared HUD bits. SPDX-License-Identifier: MIT
#include "game.h"
#include <stdio.h>
#include <string.h>

void fx_init(Fx *f, uint64_t seed) {
    f->n = 0;
    rng_seed(&f->rng, seed ^ 0xF00DULL);
}

static Particle *add(Fx *f) {
    if (f->n >= FX_MAX) return NULL;
    Particle *p = &f->p[f->n++];
    memset(p, 0, sizeof *p);
    return p;
}

void fx_update(Fx *f, float dt) {
    int w = 0;
    for (int i = 0; i < f->n; i++) {
        Particle *p = &f->p[i];
        p->life -= dt;
        if (p->life <= 0) continue;
        float k = expf(-p->drag * dt);
        p->vx *= k;
        p->vy *= k;
        p->x += p->vx * dt;
        p->y += p->vy * dt;
        p->rot += p->vr * dt;
        f->p[w++] = *p;
    }
    f->n = w;
}

void fx_sparks(Fx *f, float x, float y, int n, Col c, float speed, float life) {
    for (int i = 0; i < n; i++) {
        Particle *p = add(f);
        if (!p) return;
        float a = rng_f(&f->rng) * 6.2831853f, s = speed * (0.35f + 0.65f * rng_f(&f->rng));
        p->kind = PK_SPARK;
        p->x = x; p->y = y;
        p->vx = cosf(a) * s; p->vy = sinf(a) * s;
        p->max = p->life = life * (0.6f + 0.4f * rng_f(&f->rng));
        p->size = 0.06f + 0.05f * rng_f(&f->rng);
        p->drag = 4.0f;
        p->c = col_mix(c, col(1, 1, 1, 1), 0.25f * rng_f(&f->rng));
    }
}

void fx_shards(Fx *f, float x, float y, int n, Col c, float speed, float size) {
    for (int i = 0; i < n; i++) {
        Particle *p = add(f);
        if (!p) return;
        float a = rng_f(&f->rng) * 6.2831853f, s = speed * (0.3f + 0.7f * rng_f(&f->rng));
        p->kind = PK_SHARD;
        p->x = x + cosf(a) * size * 0.3f; p->y = y + sinf(a) * size * 0.3f;
        p->vx = cosf(a) * s; p->vy = sinf(a) * s + speed * 0.2f;
        p->max = p->life = 0.55f + 0.35f * rng_f(&f->rng);
        p->size = size * (0.25f + 0.35f * rng_f(&f->rng));
        p->rot = a;
        p->vr = (rng_f(&f->rng) - 0.5f) * 14.0f;
        p->drag = 2.2f;
        p->c = c;
    }
}

void fx_ring(Fx *f, float x, float y, Col c, float r1, float life) {
    Particle *p = add(f);
    if (!p) return;
    p->kind = PK_RING;
    p->x = x; p->y = y;
    p->size = r1;
    p->max = p->life = life;
    p->c = c;
}

void fx_text(Fx *f, float x, float y, const char *s, Col c) {
    Particle *p = add(f);
    if (!p) return;
    p->kind = PK_TEXT;
    p->x = x; p->y = y;
    p->vy = -1.3f;
    p->drag = 2.5f;
    p->max = p->life = 0.9f;
    p->c = c;
    snprintf(p->text, sizeof p->text, "%s", s);
}

void fx_draw(Fx *f, Gfx *g, float ox, float oy, float scale, float u, float detail) {
    for (int i = 0; i < f->n; i++) {
        Particle *p = &f->p[i];
        if (detail < 0.75f && (i & 1) && p->kind == PK_SPARK) continue;
        float k = p->life / p->max;   // 1 → 0
        float px = ox + p->x * scale, py = oy + p->y * scale;
        if (p->kind == PK_SPARK) {
            float vx = p->vx * scale, vy = p->vy * scale, sp = sqrtf(vx * vx + vy * vy);
            float len = fminf(sp * 0.045f, scale * 0.8f) + 1.0f;
            float r = fmaxf(p->size * scale * 0.5f * k, 0.6f);
            Shape s = shape(SH_CAPSULE, px, py, len * 0.5f + r, r);
            if (sp > 0) { s.rc = vx / sp; s.rs = vy / sp; }
            s.type = SH_CAPSULE + 16 * SF_ADD;
            s.fill = col_a(col_white_hot(p->c, 0.4f * k), k);
            s.fill = col_k(s.fill, 1.4f * k);
            s.fill.a = k;
            s.edge = col_a(p->c, 0.9f * k);
            s.glow = r * 2.5f;
            gfx_push(g, &s);
        } else if (p->kind == PK_SHARD) {
            Shape s = shape(SH_TRI, px, py, p->size * scale, p->size * scale);
            s.rc = cosf(p->rot); s.rs = sinf(p->rot);
            s.fill = col_a(col_k(p->c, 0.35f), 0.55f * k);
            s.edge = col_a(p->c, 1.1f * k);
            s.ew = fmaxf(1.0f, 1.2f * gfx_density(g));
            s.glow = 3.0f * gfx_density(g);
            gfx_push(g, &s);
        } else if (p->kind == PK_RING) {
            float e = 1 - k;
            float rr = p->size * scale * (1 - (1 - e) * (1 - e) * (1 - e));
            Shape s = shape(SH_RING, px, py, rr + 4, rr + 4);
            s.p1 = rr;
            s.ew = fmaxf(1.0f, 2.2f * gfx_density(g) * k);
            s.edge = col_a(p->c, 1.2f * k);
            s.glow = 6.0f * gfx_density(g);
            s.type = SH_RING + 16 * SF_ADD;
            gfx_push(g, &s);
        } else if (p->kind == PK_TEXT) {
            float a = k < 0.35f ? k / 0.35f : 1.0f;
            float pop = 1.0f + 0.25f * expf(-(1 - k) * 18.0f);
            gfx_text(g, FONT_MONO_BOLD, 17 * u * pop, p->text, px, py - 10 * u, AL_CENTER, col_a(col_white_hot(p->c, 0.35f), a), 0);
        }
    }
}

void hud_number(Gfx *g, float x, float y, const char *label, int value, int align, float u, Col c) {
    const Palette *P = gfx_palette(g);
    char buf[32];
    snprintf(buf, sizeof buf, "%d", value);
    gfx_text(g, FONT_UI_BOLD, 11 * u, label, x, y, align, col_a(P->muted, 1), 0.14f);
    gfx_text(g, FONT_MONO_BOLD, 26 * u, buf, x, y + 14 * u, align, c, 0);
}

void hud_meter(Gfx *g, float x, float y, float w, float h, int n, float fill, float u, bool hot) {
    const Palette *P = gfx_palette(g);
    float gap = 4 * u, sw = (w - gap * (n - 1)) / n;
    for (int i = 0; i < n; i++) {
        float f = clampf(fill * n - i, 0, 1);
        float sx = x + i * (sw + gap);
        Col c = pal_rainbow(P, (float)i / (float)n * 0.85f);
        gfx_box(g, sx, y, sw, h, h * 0.45f, col_a(col_k(P->surface, 1.4f), 0.6f), col_a(c, 0.35f), 1.0f * gfx_density(g), 0);
        if (f > 0) {
            Shape s = shape(SH_BOX, sx + sw * f / 2, y + h / 2, sw * f / 2, h / 2);
            s.p1 = h * 0.45f;
            s.fill = col_a(hot ? col_white_hot(c, 0.25f) : c, 1);
            s.edge = col_a(col_white_hot(c, 0.4f), 1.0f);
            s.ew = 1.0f * gfx_density(g);
            s.glow = hot ? 5 * u : 2 * u;
            gfx_push(g, &s);
        }
    }
}
