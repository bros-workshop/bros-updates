// pages.c - see pages.h.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "pages.h"

#include <stdlib.h>

#define KEEP 8              // pages kept painted
static struct box *B;
static struct stack D;
static struct roll R;
static int n, known;        // known: pages whose size has been read
static struct page { double top, h; } *pages;      // px
static struct { int i; cairo_surface_t *s; unsigned used; } kept[KEEP];
static unsigned tick;
static int gap, told = -1;

static void lay(int from) {
    for (int i = MAX(1, from); i < n; i++) pages[i].top = pages[i - 1].top + pages[i - 1].h + gap;
    R.total = pages[n - 1].top + pages[n - 1].h;
}
static int page_at(double y) {
    int a = 0, z = n - 1;
    while (a < z) {
        int m = (a + z + 1) / 2;
        if (pages[m].top <= y) a = m;
        else z = m - 1;
    }
    return a;
}
static cairo_surface_t *have(int i) {
    for (int k = 0; k < KEEP; k++)
        if (kept[k].s && kept[k].i == i) {
            kept[k].used = ++tick;
            return kept[k].s;
        }
    return NULL;
}
static bool draw(int i) {
    int px = (int)ceil(pages[i].h), k = 0;
    for (int j = 1; j < KEEP; j++)
        if (!kept[j].s || (kept[k].s && kept[j].used < kept[k].used)) k = j;
    if (kept[k].s) cairo_surface_destroy(kept[k].s);
    cairo_surface_t *s = kept[k].s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, R.w, MIN(MAX(px, 1), 30000));
    kept[k].i = i, kept[k].used = ++tick;
    cairo_t *cr = cairo_create(s);
    cairo_set_source_rgb(cr, 1, 1, 1);
    cairo_paint(cr);
    bool ok = D.draw(i, cr, R.w, pages[i].h) && cairo_status(cr) == CAIRO_STATUS_SUCCESS;
    cairo_destroy(cr);
    return ok;
}
static void paint(cairo_t *cr, double top) {
    cairo_set_source_rgb(cr, B->bg.r, B->bg.g, B->bg.b);
    cairo_paint(cr);
    for (int i = page_at(top); i < n && pages[i].top < top + R.h; i++) {
        cairo_surface_t *s = have(i);
        double y = floor(pages[i].top - top + .5);
        if (s) cairo_set_source_surface(cr, s, 0, y);
        else cairo_set_source_rgb(cr, 1, 1, 1);
        cairo_rectangle(cr, 0, y, R.w, ceil(pages[i].h));
        cairo_fill(cr);
    }
}
static void moved(void) {
    int i = page_at(R.top + R.h / 2.0);
    if (R.top < 1) i = -1;
    if (i == told || n < 2) return;
    told = i;
    if (i < 0) facts("%d %ss", n, D.one);
    else facts("%c%s %d of %d", D.one[0] - 32, D.one + 1, i + 1, n);
}
static bool more(void) {
    int a = page_at(R.top), z = page_at(R.top + R.h);
    for (int i = a; i <= z + 1 && i < n; i++)
        if (!have(i)) {
            draw(i);
            if (i <= z) R.stale = true;
            return true;
        }
    if (known >= n || !D.size) return false;
    // the other pages may have a shape of their own
    int at = page_at(R.top);
    double in = R.top - pages[at].top, y = R.want - R.top;
    int from = known;
    for (double t = now_s(); known < n && now_s() - t < .008; known++) {
        double w, h;
        if (D.size(known, &w, &h) && w >= 1 && h >= 1) pages[known].h = MIN(R.w * h / w, 30000);
    }
    lay(from);
    if (R.top > 0) R.top = pages[at].top + in, R.want = R.top + y;
    return true;
}

_Noreturn void pages_show(const struct stack *s) {
    D = *s, B = s->b, n = s->n;
    R = (struct roll){.b = B, .paint = paint, .more = more, .moved = moved};
    // A page is shown whole. One much taller than it's wide (a receipt, a saved web page) keeps a readable width instead.
    fit(B, D.w, MIN(D.h, D.w * 1.6), 1e6, &R.w, &R.h);
    pages = calloc((size_t)n, sizeof *pages);
    if (!pages) fail("");
    gap = grid(B, 10 * B->scale);
    for (int i = 0; i < n; i++) pages[i].h = MIN(R.w * D.h / D.w, 30000);
    lay(1);
    known = 1;
    say(B_SIZE, R.w, R.h, F_PAGES | (R.total > R.h + 1 ? F_SCROLLS : 0), 0, NULL);
    if (n == 1) facts("1 %s", D.one);
    else moved();
    if (!draw(0)) fail("It looks damaged");
    R.stale = true;
    roll_run(&R);
}
