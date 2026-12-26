// doc.h - what page.c and words.c share: something taller than the window, that rolls under the wheel.
// SPDX-License-Identifier: MIT
#pragma once
#include "box.h"

#include <cairo.h>
#include <math.h>
#include <stdio.h>

// 12,345
static inline const char *commas(int64_t v) {
    static char o[4][32];
    static int i;
    char *p = o[i = (i + 1) % 4] + 31;
    int k = 0;
    *p = 0;
    do {
        if (k && k % 3 == 0) *--p = ',';
        *--p = (char)('0' + v % 10), v /= 10, k++;
    } while (v > 0);
    return p;
}
static inline const char *amount(int64_t n) {
    static const char *u[] = {"bytes", "KB", "MB", "GB", "TB", "PB"};
    static char o[4][24];
    static int k;
    double x = (double)n;
    int i = 0;
    while (x >= 999.5 && i < 5) x /= 1000, i++;
    char *p = o[k = (k + 1) % 4];
    if (n == 1) snprintf(p, 24, "1 byte");
    else snprintf(p, 24, i && x < 9.95 ? "%.1f %s" : "%.0f %s", x, u[i]);
    return p;
}

struct roll {
    struct box *b;
    int w, h;                                // the window, px
    double total, top, want;                 // px; top follows want
    void (*paint)(cairo_t *cr, double top);  // everything in the window
    bool (*more)(void);                      // one short piece of work while nothing moves; false when there's none left
    void (*moved)(void);                     // top changed
    bool stale;                              // what's painted isn't what it should be
};

static inline double roll_end(const struct roll *r) { return MAX(0, r->total - r->h); }
static inline void roll_take(struct roll *r, const struct msg *m) {
    if (m->type == P_SCROLL) r->want += m->a;
    else if (m->type == P_JUMP) r->want = m->a < 0 ? 0 : roll_end(r);
}
static inline void roll_show(struct roll *r, int stage) {
    int k = slot_get(r->b);
    cairo_surface_t *s = cairo_image_surface_create_for_data(slot_px(r->b, k), CAIRO_FORMAT_RGB24, r->w, r->h, r->w * 4);
    cairo_t *cr = cairo_create(s);
    r->stale = false;
    r->paint(cr, floor(r->top + .5));
    cairo_destroy(cr);
    cairo_surface_flush(s);
    cairo_surface_destroy(s);
    frame(r->b, k, r->w, r->h, stage);
    say(B_SCROLL, (int)r->top, r->h, (int)MIN(r->total, 2e9), 0, NULL);
}
_Noreturn static inline void roll_run(struct roll *r) {
    double last = now_s();
    bool busy = r->more != NULL;
    for (;;) {
        struct msg m;
        r->want = MIN(MAX(r->want, 0), roll_end(r));
        bool moving = fabs(r->want - r->top) > .5;
        int wait = moving ? 12 : busy || r->stale ? 0 : -1;
        while (hear(r->b, &m, wait)) roll_take(r, &m), wait = 0;
        r->want = MIN(MAX(r->want, 0), roll_end(r));
        double now = now_s(), dt = MIN(now - last, .05);
        last = now;
        if (fabs(r->want - r->top) > .5) {
            r->top += (r->want - r->top) * (1 - exp(-dt * 22));
            if (fabs(r->want - r->top) <= .5) r->top = r->want;
            if (r->moved) r->moved();
            r->stale = true;
        }
        if (r->stale) {
            roll_show(r, 1);
            busy = r->more != NULL;
        } else if (busy) busy = r->more();
    }
}
