// pages.h - a stack of pages or slides: the first one whole, the rest under the wheel. Each is painted once and kept a while.
// SPDX-License-Identifier: MIT
#pragma once
#include "doc.h"

struct stack {
    struct box *b;
    int n;
    double w, h;                                              // the first page, any unit
    const char *one;                                          // "page" or "slide"
    bool (*size)(int i, double *w, double *h);                // NULL: all like the first
    bool (*draw)(int i, cairo_t *cr, double w, double h);     // onto white, w x h px
};
_Noreturn void pages_show(const struct stack *s);
