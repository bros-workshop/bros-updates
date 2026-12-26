// sign.c - see sign.h. Cairo and Pango on a small picture: no GPU, nothing to warm up.
// SPDX-License-Identifier: MIT
#include "sign.h"
#include <json-c/json.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <string.h>

#define FONT "Inter, sans-serif"
enum { TUBE = 34, EDGE = 14, WIDEST = SIGN_W - 2 * SIGN_PAD, NARROWEST = 118 };

static bool color(struct json_object *root, const char *key, struct sign_color *to) {
    struct json_object *v;
    unsigned rgb;
    char end;
    if (!json_object_object_get_ex(root, key, &v) || json_object_get_type(v) != json_type_string) return false;
    const char *s = json_object_get_string(v);
    if (strlen(s) != 7 || sscanf(s, "#%6x%c", &rgb, &end) != 1) return false;
    *to = (struct sign_color){(rgb >> 16) / 255., (rgb >> 8 & 255) / 255., (rgb & 255) / 255.};
    return true;
}

void sign_theme_read(struct sign_theme *t, const char *path) {
    *t = (struct sign_theme){.accent = {.22, .85, .87}, .accent2 = {.71, .41, 1}, .bg = {.043, .051, .071}, .fg = {.91, .925, .957},
                             .muted = {.545, .576, .655}, .warn = {1, .875, .267}, .bad = {1, .27, .27}};
    struct json_object *root = path ? json_object_from_file(path) : NULL, *c;
    if (root && json_object_object_get_ex(root, "palette", &c)) {
        color(c, "accent", &t->accent), color(c, "accent2", &t->accent2), color(c, "bg", &t->bg), color(c, "fg", &t->fg);
        color(c, "muted", &t->muted), color(c, "warn", &t->warn), color(c, "bad", &t->bad);
    }
    json_object_put(root);
    // Light Decks: this glass is always smoked, so its words are always light.
    double bright = .3 * t->bg.r + .59 * t->bg.g + .11 * t->bg.b;
    if (bright > .35) t->bg = (struct sign_color){.05, .055, .07}, t->fg = (struct sign_color){.93, .94, .96}, t->muted = (struct sign_color){.6, .63, .7};
}

static void ink(cairo_t *cr, struct sign_color c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }
static struct sign_color mix(struct sign_color a, struct sign_color b, double t) {
    return (struct sign_color){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t};
}

// Two long cuts and two short ones: the house shape, not a rounded box.
static void facet(cairo_t *cr, double x, double y, double w, double h, double cut) {
    double s = cut * .35;
    cairo_new_path(cr);
    cairo_move_to(cr, x + cut, y), cairo_line_to(cr, x + w - s, y), cairo_line_to(cr, x + w, y + s);
    cairo_line_to(cr, x + w, y + h - cut), cairo_line_to(cr, x + w - cut, y + h), cairo_line_to(cr, x + s, y + h);
    cairo_line_to(cr, x, y + h - s), cairo_line_to(cr, x, y + cut);
    cairo_close_path(cr);
}

static PangoLayout *text(cairo_t *cr, const char *s, double size, PangoWeight weight) {
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(FONT);
    pango_font_description_set_absolute_size(f, size * PANGO_SCALE);
    pango_font_description_set_weight(f, weight);
    pango_layout_set_font_description(l, f);
    pango_font_description_free(f);
    pango_layout_set_single_paragraph_mode(l, TRUE);
    pango_layout_set_text(l, s, -1);
    return l;
}
static double wide(PangoLayout *l) {
    int w;
    pango_layout_get_pixel_size(l, &w, NULL);
    return w;
}
static void put(cairo_t *cr, PangoLayout *l, double x, double middle) {
    int h;
    pango_layout_get_pixel_size(l, NULL, &h);
    cairo_move_to(cr, x, round(middle - h / 2.));
    pango_cairo_show_layout(cr, l);
}

static const char *line(const struct sign *s) { return s->words && *s->words ? s->words : s->say; }

double sign_width(const struct sign *s) {
    cairo_surface_t *none = cairo_recording_surface_create(CAIRO_CONTENT_ALPHA, NULL);
    cairo_t *cr = cairo_create(none);
    double w = 0;
    if (line(s)) {
        PangoLayout *l = text(cr, line(s), 14, PANGO_WEIGHT_MEDIUM);
        w = wide(l) + TUBE + EDGE;
        g_object_unref(l);
    }
    if (s->state == SIGN_ASKING) w = fmax(w, 430);
    else if (!line(s)) w = TUBE;
    cairo_destroy(cr), cairo_surface_destroy(none);
    return fmin(WIDEST, line(s) ? fmax(w, NARROWEST) : w);
}

// A text cursor bent from glass tube. Unlit it is only its outline, so on and off never look alike.
static void tube(cairo_t *cr, double x, double y, const struct sign *s, struct sign_color c) {
    double h = 9.5 + 1.6 * s->level * s->lit, lit = s->lit;
    // The glow is one long soft light. Rings of wider strokes would show their edges.
    for (int layer = 0; layer < 2 && lit > .01; layer++) {
        double r = layer ? 8 + 2 * s->level : 17 + 9 * s->level, a = (layer ? .34 : .26) * lit * (.7 + .6 * s->level);
        cairo_save(cr);
        cairo_translate(cr, x, y), cairo_scale(cr, 1, (h + r * .72) / r);
        cairo_pattern_t *p = cairo_pattern_create_radial(0, 0, 0, 0, 0, r);
        for (int i = 0; i <= 8; i++) {
            double far = i / 8.;
            cairo_pattern_add_color_stop_rgba(p, far, c.r, c.g, c.b, a * pow(1 - far, 2) * (1 + far));
        }
        cairo_set_source(cr, p), cairo_arc(cr, 0, 0, r, 0, 2 * M_PI), cairo_fill(cr), cairo_pattern_destroy(p);
        cairo_restore(cr);
    }
    for (int pass = 0; pass < 3; pass++) {
        static const double width[] = {4.2, 2.4, 1.1}, strength[] = {.5, .9, 1};
        ink(cr, pass ? mix(c, (struct sign_color){1, 1, 1}, pass == 1 ? .55 : .95) : c, pass ? strength[pass] * lit : .22 + .38 * lit);
        cairo_set_line_width(cr, width[pass]);
        cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND), cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
        cairo_new_path(cr);
        cairo_move_to(cr, x - 4, y - h), cairo_line_to(cr, x, y - h + 2.4), cairo_line_to(cr, x + 4, y - h);
        cairo_move_to(cr, x, y - h + 2.4), cairo_line_to(cr, x, y + h - 2.4);
        cairo_move_to(cr, x - 4, y + h), cairo_line_to(cr, x, y + h - 2.4), cairo_line_to(cr, x + 4, y + h);
        cairo_stroke(cr);
    }
    // The house scanlines, on the lit tube alone.
    cairo_save(cr);
    cairo_rectangle(cr, x - 5, y - 13, 10, 26), cairo_clip(cr);
    ink(cr, (struct sign_color){0, 0, 0}, .15 * lit);
    for (double at = floor(y - 13); at < y + 13; at += 3) cairo_rectangle(cr, x - 5, at, 10, 1);
    cairo_fill(cr);
    cairo_restore(cr);
}

// The end of a long text stays in view, and the start fades away under the tube.
static void words(cairo_t *cr, const char *s, double x, double w, double middle, struct sign_color c, bool heard) {
    PangoLayout *l = text(cr, s, 14, PANGO_WEIGHT_MEDIUM);
    double over = wide(l) - w;
    cairo_save(cr);
    cairo_rectangle(cr, x - 2, middle - 16, w + 4, 32), cairo_clip(cr);
    if (heard) {
        cairo_pattern_t *p = cairo_pattern_create_linear(x, 0, x + fmin(w, wide(l)), 0);
        cairo_pattern_add_color_stop_rgba(p, 0, c.r, c.g, c.b, .72 * fmax(0, 1 - fmax(0, over) / 12));
        if (over > 0) cairo_pattern_add_color_stop_rgba(p, fmin(.25, 40 / w), c.r, c.g, c.b, .66);
        cairo_pattern_add_color_stop_rgba(p, .72, c.r, c.g, c.b, .82);
        cairo_pattern_add_color_stop_rgba(p, 1, c.r, c.g, c.b, 1);
        cairo_set_source(cr, p), cairo_pattern_destroy(p);
    } else
        ink(cr, c, 1);
    put(cr, l, x - fmax(0, over), middle);
    cairo_restore(cr);
    g_object_unref(l);
}

static void answer(cairo_t *cr, double *at, double y, const char *label, const char *key, struct sign_color c, struct sign_color fg, bool hot, double x[2]) {
    PangoLayout *l = text(cr, label, 12.5, PANGO_WEIGHT_SEMIBOLD), *k = text(cr, key, 11, PANGO_WEIGHT_MEDIUM);
    double w = wide(l) + wide(k) + 30;
    facet(cr, *at + .5, y + .5, w - 1, 23, 6);
    ink(cr, c, hot ? .34 : .13), cairo_fill_preserve(cr);
    ink(cr, c, hot ? 1 : .65), cairo_set_line_width(cr, 1), cairo_stroke(cr);
    ink(cr, fg, 1), put(cr, l, *at + 10, y + 12);
    ink(cr, fg, .62), put(cr, k, *at + 18 + wide(l), y + 12);
    x[0] = *at, x[1] = *at + w;
    *at += w + 8;
    g_object_unref(l), g_object_unref(k);
}

void sign_draw(cairo_t *cr, struct sign *s, const struct sign_theme *t) {
    struct sign_color c = s->state == SIGN_ASKING ? t->warn : s->state == SIGN_SORRY ? t->bad : t->accent;
    double w = s->wide, h = s->tall, x = s->left, y = s->above ? SIGN_H - SIGN_PAD - h : SIGN_PAD;
    double middle = y + SIGN_ROW / 2.;
    cairo_save(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE), cairo_set_source_rgba(cr, 0, 0, 0, 0), cairo_paint(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
    cairo_push_group(cr);
    // It drops the last few pixels into place, away from the line you're writing.
    cairo_translate(cr, 0, (s->above ? 1 : -1) * 5 * (1 - s->shown));

    for (int i = 4; i > 0; i--) {   // a soft shadow, then the glow the tube throws on the glass
        facet(cr, x - i, y - i + 2, w + 2 * i, h + 2 * i, 9 + i);
        cairo_set_source_rgba(cr, 0, 0, 0, .10), cairo_fill(cr);
    }
    facet(cr, x, y, w, h, 9);
    cairo_pattern_t *glass = cairo_pattern_create_linear(0, y, 0, y + h);
    struct sign_color up = mix(t->bg, (struct sign_color){1, 1, 1}, .07);
    cairo_pattern_add_color_stop_rgba(glass, 0, up.r, up.g, up.b, .90);
    cairo_pattern_add_color_stop_rgba(glass, 1, t->bg.r, t->bg.g, t->bg.b, .94);
    cairo_set_source(cr, glass), cairo_fill_preserve(cr), cairo_pattern_destroy(glass);
    cairo_save(cr), cairo_clip(cr);
    cairo_pattern_t *spill = cairo_pattern_create_radial(x + TUBE / 2., middle, 0, x + TUBE / 2., middle, 60 + 50 * s->level);
    cairo_pattern_add_color_stop_rgba(spill, 0, c.r, c.g, c.b, (.20 + .14 * s->level) * s->lit);
    cairo_pattern_add_color_stop_rgba(spill, 1, c.r, c.g, c.b, 0);
    cairo_set_source(cr, spill), cairo_paint(cr), cairo_pattern_destroy(spill);
    cairo_restore(cr);

    // The edge: quiet all around, brighter at the tube's end.
    facet(cr, x + .5, y + .5, w - 1, h - 1, 9);
    cairo_pattern_t *rim = cairo_pattern_create_linear(x, 0, x + w, 0);
    struct sign_color far = s->state == SIGN_ASKING || s->state == SIGN_SORRY ? c : t->accent2;
    cairo_pattern_add_color_stop_rgba(rim, 0, c.r, c.g, c.b, .38 + .5 * s->lit);
    cairo_pattern_add_color_stop_rgba(rim, 1, far.r, far.g, far.b, .30 + .12 * s->lit);
    cairo_set_source(cr, rim), cairo_set_line_width(cr, 1), cairo_stroke(cr), cairo_pattern_destroy(rim);

    // Your voice travels out along the lower edge as light.
    double from = x + 5, to = x + w - 11, foot = y + h - .5;
    if (s->state == SIGN_OPEN && to > from)
        for (int pass = 0; pass < 2; pass++) {
            cairo_pattern_t *p = cairo_pattern_create_linear(from, 0, to, 0);
            for (int i = 0; i < SIGN_TRAIL; i++) {
                double out = i / (double)(SIGN_TRAIL - 1), a = s->trail[i] * (1 - out);
                struct sign_color k = mix(mix(c, far, out), (struct sign_color){1, 1, 1}, pass * .6 * a);
                cairo_pattern_add_color_stop_rgba(p, out, k.r, k.g, k.b, pass ? a : a * .28);
            }
            cairo_set_source(cr, p), cairo_set_line_width(cr, pass ? 1.4 : 5), cairo_set_line_cap(cr, CAIRO_LINE_CAP_BUTT);
            cairo_move_to(cr, from, foot), cairo_line_to(cr, to, foot), cairo_stroke(cr), cairo_pattern_destroy(p);
        }
    // Let go: the light runs along it instead until the words land.
    if (s->state == SIGN_WORKING || s->state == SIGN_DONE) {
        double at = from + (to - from) * (s->state == SIGN_DONE ? .5 : s->sweep), reach = s->state == SIGN_DONE ? (to - from) : 70;
        cairo_pattern_t *run = cairo_pattern_create_linear(at - reach, 0, at + reach, 0);
        cairo_pattern_add_color_stop_rgba(run, 0, c.r, c.g, c.b, 0), cairo_pattern_add_color_stop_rgba(run, .5, 1, 1, 1, .95);
        cairo_pattern_add_color_stop_rgba(run, 1, far.r, far.g, far.b, 0);
        cairo_set_source(cr, run), cairo_set_line_width(cr, 1.6);
        cairo_move_to(cr, from, foot), cairo_line_to(cr, to, foot), cairo_stroke(cr), cairo_pattern_destroy(run);
    }

    tube(cr, x + TUBE / 2. + 1, middle, s, c);
    bool heard = s->words && *s->words;
    if (line(s) && w > TUBE + EDGE)
        words(cr, line(s), x + TUBE, w - TUBE - EDGE, middle, heard || s->state == SIGN_SORRY ? t->fg : t->muted, heard);
    s->here_x[0] = s->here_x[1] = s->toss_x[0] = s->toss_x[1] = 0;
    if (s->state == SIGN_ASKING && h > SIGN_ASK - 6) {
        double at = x + TUBE;
        s->keys_y[0] = y + SIGN_ROW - 1, s->keys_y[1] = s->keys_y[0] + 24;
        answer(cr, &at, s->keys_y[0], s->here, s->here_key, c, t->fg, s->hover == 1, s->here_x);
        answer(cr, &at, s->keys_y[0], s->toss, s->toss_key, t->muted, t->fg, s->hover == 2, s->toss_x);
        PangoLayout *l = text(cr, s->why, 11.5, PANGO_WEIGHT_NORMAL);
        if (at + wide(l) + 10 < x + w) ink(cr, t->muted, 1), put(cr, l, at + 2, s->keys_y[0] + 12);
        g_object_unref(l);
    }
    cairo_pop_group_to_source(cr);
    cairo_paint_with_alpha(cr, s->shown);
    cairo_restore(cr);
}
