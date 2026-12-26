// font.c - a font shown in its own letters.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "doc.h"

#include <cairo-ft.h>
#include <pango/pangocairo.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static struct box *B;
static FT_Face face;
static cairo_font_face_t *own;
static struct roll R;
static bool latin;
static unsigned *signs;
static int nsigns;
static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static void use(cairo_t *cr, struct rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }
static struct rgb hue(double p) {
    p = MIN(MAX(p, 0), 1) * (B->nrainbow - 1);
    int i = (int)p;
    return i + 1 < B->nrainbow ? blend(B->rainbow[i], B->rainbow[i + 1], (float)(p - i)) : B->rainbow[B->nrainbow - 1];
}
// a line in the font itself, no wider than max; returns its width
static double line(cairo_t *cr, const char *s, double x, double base, double max, double px, bool show) {
    cairo_text_extents_t e;
    cairo_set_font_face(cr, own);
    cairo_set_font_size(cr, px);
    cairo_text_extents(cr, s, &e);
    if (e.x_advance > max && e.x_advance > 0) {
        cairo_set_font_size(cr, px * max / e.x_advance);
        cairo_text_extents(cr, s, &e);
    }
    if (show) {
        cairo_move_to(cr, x, base);
        cairo_show_text(cr, s);
    }
    return e.x_advance;
}
static void small(cairo_t *cr, const char *s, double x, double base, struct rgb c) {
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(B->font);
    pango_font_description_set_absolute_size(f, 12 * PANGO_SCALE);
    pango_layout_set_font_description(l, f);
    pango_font_description_free(f);
    pango_layout_set_text(l, s, -1);
    use(cr, c, 1);
    cairo_move_to(cr, x, base - pango_layout_get_baseline(l) / (double)PANGO_SCALE);
    pango_cairo_show_layout(cr, l);
    g_object_unref(l);
}
#define W 900.0
#define CELL 75.0
static double height(void) { return latin ? 640 : 150 + ceil(nsigns / 11.0) * CELL + 30; }
static void paint(cairo_t *cr, double top) {
    double z = R.w / W;
    struct rgb g = blend(B->bg, B->surface, .2f), soft = blend(B->muted, B->fg, .15f);
    use(cr, g, 1);
    cairo_paint(cr);
    cairo_translate(cr, 0, -top);
    cairo_scale(cr, z, z);
    if (!latin) {
        small(cr, face->family_name ? face->family_name : B->name, 40, 60, B->fg);
        for (int i = 0; i < nsigns; i++) {
            double x = 37 + i % 11 * CELL, y = 90 + i / 11 * CELL;
            char s[8] = "";
            s[g_unichar_to_utf8(signs[i], s)] = 0;
            if (i / 11 % 2 == i % 11 % 2) {
                use(cr, B->fg, .03);
                cairo_rectangle(cr, x, y, CELL, CELL);
                cairo_fill(cr);
            }
            cairo_set_font_face(cr, own);
            cairo_set_font_size(cr, 36);
            cairo_text_extents_t e;
            cairo_text_extents(cr, s, &e);
            use(cr, B->fg, 1);
            cairo_move_to(cr, x + (CELL - e.width) / 2 - e.x_bearing, y + (CELL - e.height) / 2 - e.y_bearing);
            cairo_show_text(cr, s);
        }
        return;
    }
    // two letters, as large as they go, in the house's colors
    cairo_text_extents_t e;
    cairo_set_font_face(cr, own);
    cairo_set_font_size(cr, 220);
    cairo_text_extents(cr, "Aa", &e);
    cairo_set_font_size(cr, 220 * MIN(1, MIN(300 / MAX(1, e.width), 190 / MAX(1, e.height))));
    cairo_text_extents(cr, "Aa", &e);
    cairo_pattern_t *p = cairo_pattern_create_linear(44, 60, 44 + 300, 240);
    for (int i = 0; i < 8; i++) {
        struct rgb c = blend(hue(i / 7.0), B->fg, .12f);
        cairo_pattern_add_color_stop_rgb(p, i / 7.0, c.r, c.g, c.b);
    }
    cairo_set_source(cr, p);
    cairo_move_to(cr, 44 - e.x_bearing, 226);
    cairo_show_text(cr, "Aa");
    cairo_pattern_destroy(p);
    double x = MAX(400, 44 + e.width + 50), r = W - x - 40;
    use(cr, B->fg, 1);
    line(cr, "ABCDEFGHIJKLM", x, 84, r, 34, true);
    line(cr, "NOPQRSTUVWXYZ", x, 126, r, 34, true);
    line(cr, "abcdefghijklmnopqrstuvwxyz", x, 172, r, 30, true);
    use(cr, blend(B->accent, B->fg, .2f), 1);
    line(cr, "0123456789  & ? ! @ # $ %", x, 220, r, 30, true);
    for (int i = 0; i < 82; i++) {
        use(cr, hue(i / 81.0), .9);
        cairo_rectangle(cr, 40 + i * 10, 272, 7.5, 3);
        cairo_fill(cr);
    }
    static const struct { double px, y; const char *s; } say_[] = {
        {13, 310, "Sphinx of black quartz, judge my vow. Pack my box with five dozen liquor jugs."}, {17, 344, "Sphinx of black quartz, judge my vow. Pack my box with five dozen jugs."},
        {24, 386, "Sphinx of black quartz, judge my vow. Pack my box."}, {34, 440, "Sphinx of black quartz, judge my vow."}, {48, 508, "Sphinx of black quartz"}, {72, 594, "Judge my vow"}};
    for (size_t i = 0; i < sizeof say_ / sizeof *say_; i++) {
        char s[12];
        snprintf(s, sizeof s, "%.0f", say_[i].px);
        small(cr, s, 44, say_[i].y, soft);
        use(cr, B->fg, 1);
        line(cr, say_[i].s, 84, say_[i].y, W - 84 - 40, say_[i].px, true);
    }
}
EXPORT void peek_run(struct box *b) {
    B = b;
    if (b->size > 200 << 20) fail("");
    unsigned char *data = malloc((size_t)b->size + 1);
    size_t n = 0;
    while (data && n < (size_t)b->size) {
        ssize_t r = pread(b->file, data + n, (size_t)b->size - n, (off_t)n);
        if (r <= 0) break;
        n += (size_t)r;
    }
    FT_Library lib;
    if (!data || FT_Init_FreeType(&lib) || FT_New_Memory_Face(lib, data, (FT_Long)n, 0, &face)) fail("It looks damaged");
    own = cairo_ft_font_face_create_for_ft_face(face, 0);
    if (cairo_font_face_status(own)) fail("It can't be shown");
    FT_UInt g;
    int count = 0, letters = 0;
    signs = calloc(330, sizeof *signs);
    for (FT_ULong c = FT_Get_First_Char(face, &g); g && count < 1100000; c = FT_Get_Next_Char(face, c, &g)) {
        count++;
        if (c < 128 && ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'))) letters++;
        else if (c > 0xa0 && nsigns < 330 && !g_unichar_iszerowidth((gunichar)c) && g_unichar_validate((gunichar)c) && !g_unichar_isspace((gunichar)c)) signs[nsigns++] = (unsigned)c;
    }
    latin = letters == 52;
    if (!latin && !nsigns) fail("It has no letters of its own");
    facts("%s%s%s · %s characters", face->family_name ? face->family_name : "Font", face->style_name ? " " : "", face->style_name ? face->style_name : "", commas(count));
    R = (struct roll){.b = b, .paint = paint};
    double tall = height();
    R.w = grid(b, MIN(W * b->scale, b->maxw));
    if (latin) fit(b, W * b->scale, tall * b->scale, 1, &R.w, &R.h);
    R.total = tall * R.w / W;
    if (!latin) R.h = grid(b, MIN(b->maxh, R.total + 1));
    say(B_SIZE, R.w, R.h, R.total > R.h + 2 ? F_SCROLLS : 0, 0, NULL);
    R.stale = true;
    roll_run(&R);
}
