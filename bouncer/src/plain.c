// plain.c - the GPU-free path: same sprites, painted with cairo into wl_shm buffers. Used for `bail`,
// `--plain`, and whenever EGL is unavailable. No effects, no shimmer; the slider and field still move.
// SPDX-License-Identifier: MIT
#include "locker.h"

#include "viewporter-client-protocol.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static struct shm_buffer *get_buffer(struct locker *L, struct output *o) {
    for (int i = 0; i < 2; i++) {
        struct shm_buffer *b = &o->plain[i];
        if (b->buffer && (b->w != o->pw || b->h != o->ph) && !b->busy) shm_buffer_destroy(b);
    }
    for (int i = 0; i < 2; i++) {
        struct shm_buffer *b = &o->plain[i];
        if (!b->buffer) {
            if (!shm_buffer_create(L, b, o->pw, o->ph, o->pw * 4, WL_SHM_FORMAT_XRGB8888)) return NULL;
            b->cairo = cairo_image_surface_create_for_data(b->data, CAIRO_FORMAT_RGB24, b->w, b->h, b->stride);
        }
        if (!b->busy) return b;
    }
    return NULL;
}

static void paint_sprite(cairo_t *cr, const struct sprite *s, float dx, float dy, float a) {
    if (!s->surf || a <= 0.002f) return;
    cairo_set_source_surface(cr, s->surf, roundf(s->x + dx), roundf(s->y + dy));
    cairo_paint_with_alpha(cr, a);
}

bool plain_render_output(struct locker *L, struct output *o, const struct frame *f) {
    if (o->pw < 1 || o->ph < 1) return false;
    struct shm_buffer *b = get_buffer(L, o);
    if (!b) {
        o->dirty = true;  // both buffers held by the compositor; try on the next release
        return false;
    }
    cairo_t *cr = cairo_create(b->cairo);
    cairo_set_source_rgb(cr, 0, 0, 0);
    cairo_paint(cr);
    struct output_sprites *sp = o->spr;
    float a = !o->main && L->cfg.others == OTHERS_BLANK ? 0 : f->scene_alpha;
    if (o->bg_surf) {
        cairo_save(cr);
        // bg_surf may carry a CRT overscan margin (bg_mx, bg_my) past each edge: only the frame is shown here
        double sx = (double)(o->pw + 2 * o->bg_mx) / cairo_image_surface_get_width(o->bg_surf);
        double sy = (double)(o->ph + 2 * o->bg_my) / cairo_image_surface_get_height(o->bg_surf);
        cairo_translate(cr, -o->bg_mx, -o->bg_my);
        cairo_scale(cr, sx, sy);
        cairo_set_source_surface(cr, o->bg_surf, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_BILINEAR);
        cairo_paint_with_alpha(cr, a);
        cairo_restore(cr);
    }
    if (sp) {
        struct sprite *s = sp->s;
        if (!sp->clock_only) {
            for (int i = SPR_TOP_BAND; i <= SPR_STATUS_R; i++) paint_sprite(cr, &s[i], 0, 0, a);
            paint_sprite(cr, &s[SPR_NOTIF], 0, 0, a);
            paint_sprite(cr, &s[SPR_GLINT], 0, 0, a);
            for (int i = SPR_ART; i <= SPR_BTN_NEXT; i++) paint_sprite(cr, &s[i], 0, 0, a * f->media_alpha);
        }
        paint_sprite(cr, &s[SPR_CLOCK], 0, 0, a);
        paint_sprite(cr, &s[SPR_DATE], 0, 0, a);
        if (!sp->clock_only) {
            float sa = a * f->slider_alpha;
            bool neon = L->cfg.slider == SLIDER_NEON;
            if (neon && sa > 0.002f) ui_paint_neon_static(cr, L, &sp->lay, 0, f->knob_px, 0, 0, sa);
            paint_sprite(cr, &s[SPR_TRACK], 0, 0, sa);
            const struct sprite *t = &s[SPR_SLIDER_TEXT];
            if (t->surf && sa * f->slider_text_alpha > 0.002f) {
                cairo_set_source_rgba(cr, 0.66, 0.67, 0.70, 0.92 * sa * f->slider_text_alpha);
                cairo_mask_surface(cr, t->surf, t->x, t->y);
            }
            if (!neon) paint_sprite(cr, &s[SPR_KNOB], f->knob_px, 0, sa);
            float pa = a * f->pw_alpha;
            if (neon && pa > 0.002f) ui_paint_neon_static(cr, L, &sp->lay, 1, 0, f->shake_dx, f->pw_dy, pa);
            paint_sprite(cr, &s[SPR_FIELD], f->shake_dx, f->pw_dy, pa);
            paint_sprite(cr, &s[SPR_DOTS], f->shake_dx, f->pw_dy, pa * f->dots_alpha);
            if (pa > 0.002f) ui_paint_gems_static(cr, L, &sp->lay, f->shake_dx, f->pw_dy, pa);
            paint_sprite(cr, &s[SPR_LAYOUT], 0, f->pw_dy, pa);
            paint_sprite(cr, &s[SPR_HINT], 0, f->pw_dy, pa);
            paint_sprite(cr, &s[SPR_MESSAGE], 0, 0, a * f->msg_alpha);
        }
        if (f->lockout_notice) paint_sprite(cr, &s[SPR_MESSAGE], 0, 0, 1);
        paint_sprite(cr, &s[SPR_BANNER], 0, 0, a);
    }
    cairo_destroy(cr);
    cairo_surface_flush(b->cairo);
    if (o->viewport) wp_viewport_set_destination(o->viewport, o->lw, o->lh);
    wl_surface_attach(o->surface, b->buffer, 0, 0);
    wl_surface_damage_buffer(o->surface, 0, 0, b->w, b->h);
    wl_request_frame(o);
    wl_surface_commit(o->surface);
    b->busy = true;
    o->committed = true;
    return true;
}
