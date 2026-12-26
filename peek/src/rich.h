// rich.h - written pages: paragraphs, headings, lists, tables, code and pictures, laid out as far as they're looked at.
// SPDX-License-Identifier: MIT
#pragma once
#include "doc.h"

#include <pango/pangocairo.h>

enum { T_BOLD = 1, T_ITALIC = 2, T_CODE = 4, T_STRIKE = 8, T_UNDER = 16, T_LINK = 32, T_SUPER = 64, T_SUB = 128 };
enum { R_WORDS, R_CODE, R_RULE, R_TABLE, R_PIC };
struct run { unsigned a, z; int how; long color; float size; };       // color -1: the block's own. size 0: the same
struct block {
    int kind, weight, align;            // align 0 left, 1 middle, 2 right
    char *text;
    unsigned n, room, nruns, room_runs;
    struct run *runs;
    float size, indent, before, after;  // logical px
    char mark[24];                      // hangs left of the indent: a bullet, a number
    bool quote, soft;
    const char *face;                   // NULL: the page's
    float lines;                        // the room between lines, 0: the usual
    long color;                         // -1: the page's ink
    int cols, ncells, heads;            // R_TABLE: cells row by row, the first `heads` rows on top
    struct block *cells;
    cairo_surface_t *pic;
    float pw, ph;                       // the picture's size, logical px
    double y, h;                        // laid out, px
};
struct rich {
    struct box *b;
    struct roll roll;
    bool paper;                         // dark on white, as it would print
    float width, side, top;             // the column of words, and the room around it; logical px
    struct block *all;
    int n, room, laid;
    double foot;                        // where the next block goes, px
    char face[80];
    double zoom;                        // px per logical px
    bool exact;                         // colors as they're written, also when they're hard to read here
    int words;
    int facts;                          // 0 words, 1 the reader says its own
};
extern struct rich P;

struct block *block_new(int kind, float size);
void block_say(struct block *k, const char *s, size_t n, int how, long color, float size);
struct block *cell_new(struct block *table, float size);
_Noreturn void rich_show(void);         // sizes the window, says the facts, rolls
void rich_count(const struct block *k);
PangoLayout *rich_lay(cairo_t *cr, const struct block *k, double width);     // width in px, 0: one line as long as it takes
void rich_free(struct block *k);
