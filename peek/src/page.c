// page.c - PDF, through Poppler.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "pages.h"

#include <poppler.h>
#include <unistd.h>

static PopplerDocument *doc;
static bool size(int i, double *w, double *h) {
    PopplerPage *p = poppler_document_get_page(doc, i);
    if (!p) return false;
    poppler_page_get_size(p, w, h);
    g_object_unref(p);
    return *w >= 1 && *h >= 1 && *w < 1e5 && *h < 1e5;
}
static bool draw(int i, cairo_t *cr, double w, double h) {
    PopplerPage *p = poppler_document_get_page(doc, i);
    if (!p) return false;
    double pw = 0, ph = 0;
    poppler_page_get_size(p, &pw, &ph);
    if (pw >= 1 && ph >= 1) {
        cairo_scale(cr, w / pw, h / ph);
        poppler_page_render(p, cr);
    }
    g_object_unref(p);
    return true;
}
EXPORT void peek_run(struct box *b) {
    GError *e = NULL;
    int fd = dup(b->file);
    lseek(fd, 0, SEEK_SET);
    doc = poppler_document_new_from_fd(fd, NULL, &e);
    if (!doc) fail(e && g_error_matches(e, POPPLER_ERROR, POPPLER_ERROR_ENCRYPTED) ? "It's locked with a password" : "It looks damaged");
    struct stack s = {.b = b, .n = MIN(poppler_document_get_n_pages(doc), 100000), .one = "page", .size = size, .draw = draw};
    if (s.n < 1 || !size(0, &s.w, &s.h)) fail("It looks damaged");
    pages_show(&s);
}
