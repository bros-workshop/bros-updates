// svg.c - drawings. A part of its own, so that a photo doesn't wait for what draws them.
// SPDX-License-Identifier: MIT
#include "box.h"

#include <cairo.h>
#include <librsvg/rsvg.h>
#include <string.h>
#include <sys/mman.h>

static bool svg(struct box *b, const uint8_t *p, size_t n) {
    GInputStream *in = g_memory_input_stream_new_from_data(p, (gssize)n, NULL);
    RsvgHandle *h = rsvg_handle_new_from_stream_sync(in, NULL, RSVG_HANDLE_FLAGS_NONE, NULL, NULL);
    if (!h) return false;
    double w = 0, t = 0;
    if (!rsvg_handle_get_intrinsic_size_in_pixels(h, &w, &t) || w < 1 || t < 1) {
        gboolean hw, hh, hv;
        RsvgLength lw, lh;
        RsvgRectangle v;
        rsvg_handle_get_intrinsic_dimensions(h, &hw, &lw, &hh, &lh, &hv, &v);
        w = hv ? v.width : 512, t = hv ? v.height : 512;
    }
    // it has no size of its own: large, with room around it
    int fw, fh;
    fit(b, w, t, 1e6, &fw, &fh);
    fit(b, w, t, .8 * fw / w, &fw, &fh);
    say(B_SIZE, fw, fh, 0, 0, NULL);
    facts("Drawing · %.0f × %.0f", w, t);
    int k = slot_get(b);
    uint8_t *px = slot_px(b, k);
    memset(px, 0, (size_t)fw * fh * 4);
    cairo_surface_t *sf = cairo_image_surface_create_for_data(px, CAIRO_FORMAT_ARGB32, fw, fh, fw * 4);
    cairo_t *cr = cairo_create(sf);
    RsvgRectangle room = {0, 0, fw, fh};
    if (!rsvg_handle_render_document(h, cr, &room, NULL)) return false;
    cairo_surface_flush(sf);
    backing(px, fw, fh);
    frame(b, k, fw, fh, 1);
    return true;
}

EXPORT void peek_run(struct box *b) {
    if (b->size > (int64_t)1 << 30) fail("Too large to read");
    uint8_t *p = mmap(NULL, (size_t)b->size, PROT_READ, MAP_PRIVATE, b->file, 0);
    if (p == MAP_FAILED || !svg(b, p, (size_t)b->size)) fail("It looks damaged");
    rest(b);
}
