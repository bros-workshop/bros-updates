// draw.c - the glass, the line of facts under the file, and the card for what has no picture. Pipe Up's material (chamfered
// smoked glass, the Deck's rainbow along a neon edge, a halo in its accent) shaped around whatever is shown.
// SPDX-License-Identifier: MIT
#include "peek.h"

#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <string.h>

static void ink(cairo_t *cr, bro_rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }
static bro_rgb mix(bro_rgb a, bro_rgb b, float k) { return (bro_rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static const bro_rgb white = {1, 1, 1};

static void cut(cairo_t *cr, double x, double y, double w, double h, double c) {
    cairo_new_path(cr);
    cairo_move_to(cr, x + c, y);
    cairo_line_to(cr, x + w, y);
    cairo_line_to(cr, x + w, y + h - c);
    cairo_line_to(cr, x + w - c, y + h);
    cairo_line_to(cr, x, y + h);
    cairo_line_to(cr, x, y + c);
    cairo_close_path(cr);
}
static void rainbow(cairo_t *cr, const struct bro_deck *d, double x0, double y0, double x1, double y1, double a, float hot) {
    cairo_pattern_t *p = cairo_pattern_create_linear(x0, y0, x1, y1);
    int n = d->nrainbow;
    for (int i = 0; i < n; i++) {
        bro_rgb c = mix(d->rainbow[i], white, hot);
        cairo_pattern_add_color_stop_rgba(p, n > 1 ? (double)i / (n - 1) : 0, c.r, c.g, c.b, a);
    }
    cairo_set_source(cr, p);
    cairo_pattern_destroy(p);
}
static bro_rgb rainbow_at(const struct bro_deck *d, double t) {
    double p = fmin(fmax(t, 0), 1) * (d->nrainbow - 1);
    int i = (int)p;
    return i + 1 < d->nrainbow ? mix(d->rainbow[i], d->rainbow[i + 1], (float)(p - i)) : d->rainbow[d->nrainbow - 1];
}

// one line of words; returns how wide it came out
static double text(cairo_t *cr, const struct look *l, const char *s, double x, double mid, double max, double px, int weight, bro_rgb c, double a, double align) {
    if (!s || !*s || max < 8) return 0;
    static __thread cairo_t *none;       // to measure with
    if (!cr && !none) {
        cairo_surface_t *u = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
        none = cairo_create(u);
        cairo_surface_destroy(u);
    }
    PangoLayout *t = pango_cairo_create_layout(cr ? cr : none);
    PangoFontDescription *f = pango_font_description_from_string(l->d->font);
    pango_font_description_set_absolute_size(f, px * PANGO_SCALE);
    pango_font_description_set_weight(f, (PangoWeight)weight);
    pango_layout_set_font_description(t, f);
    pango_layout_set_single_paragraph_mode(t, TRUE);
    pango_layout_set_text(t, s, -1);
    int w, h;
    pango_layout_get_size(t, &w, &h);
    double tw = (double)w / PANGO_SCALE;
    if (tw > max) {
        pango_layout_set_width(t, (int)(max * PANGO_SCALE));
        pango_layout_set_ellipsize(t, PANGO_ELLIPSIZE_MIDDLE);
        tw = max;
    }
    pango_layout_get_size(t, NULL, &h);
    if (cr) {
        ink(cr, c, a);
        cairo_move_to(cr, x - align * tw, mid - (double)h / PANGO_SCALE / 2);
        pango_cairo_show_layout(cr, t);
    }
    pango_font_description_free(f);
    g_object_unref(t);
    return tw;
}

// The first word of a program wakes the fonts, and that takes as long as a photo. Anywhere but where the picture is waited for.
void draw_wake(const struct look *l) {
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 8, 8);
    cairo_t *cr = cairo_create(s);
    text(cr, l, "Open 1 of 2 \u00b7 \u00d7", 0, 4, 100, 13.5, 600, l->d->fg, 1, 0);
    cairo_destroy(cr);
    cairo_surface_destroy(s);
}

double bar_height(bool plays) { return BAR + (plays ? METER : 0); }
struct rect bar_open(double w, double h) { return (struct rect){w - PAD - 92, h - 12 - 30, 92, 30}; }
struct rect bar_sound(double w, double h) { return (struct rect){w - PAD - 92 - 8 - 34, h - 12 - 30, 34, 30}; }

static void chip(cairo_t *cr, const struct look *l, struct rect r, bool hot) {
    bro_rgb a = l->d->accent;
    cut(cr, r.x + .5, r.y + .5, r.w - 1, r.h - 1, 8);
    ink(cr, mix(l->d->surface, a, hot ? .34f : .16f), .92);
    cairo_fill_preserve(cr);
    ink(cr, mix(a, white, hot ? .45f : 0), hot ? 1 : .8);
    cairo_set_line_width(cr, 1.2);
    cairo_stroke(cr);
}
static void speaker(cairo_t *cr, const struct look *l, struct rect r, bool on, bool hot) {
    double x = r.x + r.w / 2 - 7, y = r.y + r.h / 2;
    ink(cr, on ? mix(l->d->accent, white, .35f) : mix(l->d->muted, l->d->fg, hot ? .8f : .45f), 1);
    cairo_new_path(cr);
    cairo_move_to(cr, x, y - 2.5);
    cairo_line_to(cr, x + 3, y - 2.5);
    cairo_line_to(cr, x + 7, y - 6);
    cairo_line_to(cr, x + 7, y + 6);
    cairo_line_to(cr, x + 3, y + 2.5);
    cairo_line_to(cr, x, y + 2.5);
    cairo_close_path(cr);
    cairo_fill(cr);
    cairo_set_line_width(cr, 1.5);
    if (on) {
        cairo_arc(cr, x + 7.5, y, 3.2, -.9, .9);
        cairo_stroke(cr);
        cairo_arc(cr, x + 7.5, y, 6.4, -.9, .9);
        cairo_stroke(cr);
    } else {
        cairo_move_to(cr, x + 10, y - 2.6), cairo_line_to(cr, x + 15, y + 2.6);
        cairo_move_to(cr, x + 15, y - 2.6), cairo_line_to(cr, x + 10, y + 2.6);
        cairo_stroke(cr);
    }
}

// The halo: the Deck's accent, falling off with distance. Worked out px by px: as strokes this wide it took cairo longer than the photo.
static double away(double x, double y, double w, double h) {       // from the edge of the pane, corners cut
    const double p[7][2] = {{CUT, 0}, {w, 0}, {w, h - CUT}, {w - CUT, h}, {0, h}, {0, CUT}, {CUT, 0}};
    double best = 1e9;
    for (int i = 0; i < 6; i++) {
        double ax = p[i][0], ay = p[i][1], bx = p[i + 1][0] - ax, by = p[i + 1][1] - ay;
        double t = fmin(fmax(((x - ax) * bx + (y - ay) * by) / (bx * bx + by * by), 0), 1);
        double dx = x - ax - t * bx, dy = y - ay - t * by;
        best = fmin(best, dx * dx + dy * dy);
    }
    return sqrt(best);
}
static void halo(cairo_t *cr, const struct look *l, double w, double h) {
    enum { STEP = 8, N = HALO * STEP + 2 };
    static uint32_t glow[N];
    bro_rgb c = l->d->accent;
    for (int i = 0; i < N; i++) {
        double near = 1 - fmin((double)i / (HALO * STEP), 1), a = .30 * pow(near, 2.1);
        glow[i] = (uint32_t)lround(a * 255) << 24 | (uint32_t)lround(c.r * a * 255) << 16 | (uint32_t)lround(c.g * a * 255) << 8 | (uint32_t)lround(c.b * a * 255);
    }
    cairo_surface_t *sf = cairo_get_target(cr);
    cairo_surface_flush(sf);
    int W = cairo_image_surface_get_width(sf), H = cairo_image_surface_get_height(sf), row = cairo_image_surface_get_stride(sf) / 4;
    uint32_t *px = (uint32_t *)(void *)cairo_image_surface_get_data(sf);
    double s = l->scale;
    int side = (int)ceil((HALO + CUT + 2) * s), band = (int)ceil((HALO + 2) * s);      // corners; straight edges
    side = side * 2 > W ? W / 2 : side;
    int tall = side * 2 > H ? H / 2 : side;
#define AT(d) glow[(int)fmin((d) * STEP, N - 1)]
    for (int y = 0; y < H; y++) {
        double Y = (y + .5) / s - HALO;
        uint32_t *o = px + (size_t)y * (size_t)row;
        if (y < tall || y >= H - tall) {
            for (int x = 0; x < side; x++) o[x] = AT(away((x + .5) / s - HALO, Y, w, h));
            for (int x = W - side; x < W; x++) o[x] = AT(away((x + .5) / s - HALO, Y, w, h));
            if (y < band || y >= H - band) {
                uint32_t v = AT(fabs(y < tall ? Y : Y - h));
                for (int x = side; x < W - side; x++) o[x] = v;
            }
        } else if (y == tall) {
            for (int x = 0; x < band; x++) o[x] = AT(fabs((x + .5) / s - HALO));
            for (int x = W - band; x < W; x++) o[x] = AT(fabs((x + .5) / s - HALO - w));
        } else {
            const uint32_t *first = px + (size_t)tall * (size_t)row;
            memcpy(o, first, (size_t)band * 4);
            memcpy(o + W - band, first + W - band, (size_t)band * 4);
        }
    }
#undef AT
    cairo_surface_mark_dirty(sf);
}

// cr: fresh and empty, or, with only_bar, the pane as it was
void draw_glass(cairo_t *cr, const struct look *l, double w, double h, double pic_w, double pic_h, const struct bar *b, bool only_bar) {
    const struct bro_deck *d = l->d;
    cairo_save(cr);
    cairo_scale(cr, l->scale, l->scale);
    cairo_translate(cr, HALO, HALO);
    double by = PAD + pic_h;       // the line of facts
    if (only_bar) {
        // inside the rainbow edge, so that nothing drawn over the halo is drawn twice
        cairo_move_to(cr, 4, by + 1), cairo_line_to(cr, w - 4, by + 1), cairo_line_to(cr, w - 4, h - CUT - 2), cairo_line_to(cr, w - CUT - 2, h - 4);
        cairo_line_to(cr, 4, h - 4), cairo_close_path(cr);
        if (b->thumb_len > 0) cairo_rectangle(cr, (w + pic_w) / 2 + 1, PAD, 9, pic_h);
        cairo_clip(cr);
    } else halo(cr, l, w, h);
    cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
    cut(cr, 0, 0, w, h, CUT);
    ink(cr, mix(d->bg, d->surface, .35f), .84);
    cairo_fill(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
    if (!only_bar) {
        // light falls on the top of the pane
        double deep = fmin(h * .3, 160);
        cairo_move_to(cr, CUT, 0), cairo_line_to(cr, w, 0), cairo_line_to(cr, w, deep), cairo_line_to(cr, 0, deep), cairo_line_to(cr, 0, CUT), cairo_close_path(cr);
        cairo_pattern_t *p = cairo_pattern_create_linear(0, 0, 0, deep);
        cairo_pattern_add_color_stop_rgba(p, 0, d->fg.r, d->fg.g, d->fg.b, .085);
        cairo_pattern_add_color_stop_rgba(p, 1, d->fg.r, d->fg.g, d->fg.b, 0);
        cairo_set_source(cr, p);
        cairo_fill(cr);
        cairo_pattern_destroy(p);
        // the edge: a soft line under a sharp one, white where the light comes from
        cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
        cut(cr, .8, .8, w - 1.6, h - 1.6, CUT);
        rainbow(cr, d, 0, 0, w, h * .35, .30, 0);
        cairo_set_line_width(cr, 5);
        cairo_stroke_preserve(cr);
        rainbow(cr, d, 0, 0, w, h * .35, 1, .12f);
        cairo_set_line_width(cr, 1.6);
        cairo_stroke(cr);
        cairo_pattern_t *q = cairo_pattern_create_linear(CUT, 0, w * .62, 0);
        cairo_pattern_add_color_stop_rgba(q, 0, 1, 1, 1, 0);
        cairo_pattern_add_color_stop_rgba(q, .45, 1, 1, 1, .85);
        cairo_pattern_add_color_stop_rgba(q, 1, 1, 1, 1, 0);
        cairo_set_source(cr, q);
        cairo_rectangle(cr, CUT, .2, w * .62 - CUT, 1.3);
        cairo_fill(cr);
        cairo_pattern_destroy(q);
        // a hairline seat for the picture
        cairo_rectangle(cr, (w - pic_w) / 2 - .5, PAD - .5, pic_w + 1, pic_h + 1);
        ink(cr, white, .10);
        cairo_set_line_width(cr, 1);
        cairo_stroke(cr);
    }
    if (!b->words) {
        cairo_restore(cr);
        return;
    }
    // ---- the line of facts
    double mid = h - 12 - 15, left = PAD + 4;
    struct rect o = bar_open(w, h), s = bar_sound(w, h);
    chip(cr, l, o, b->hot == H_OPEN);
    text(cr, l, "Open", o.x + 14, o.y + o.h / 2, 60, 13.5, 600, mix(d->accent, white, .55f), 1, 0);
    // the Enter key's own sign
    double ex = o.x + o.w - 27, ey = o.y + o.h / 2;
    ink(cr, mix(d->accent, d->fg, .35f), .8);
    cairo_set_line_width(cr, 1.4);
    cairo_move_to(cr, ex + 12, ey - 5), cairo_line_to(cr, ex + 12, ey + 2), cairo_line_to(cr, ex + 1, ey + 2);
    cairo_move_to(cr, ex + 4.5, ey - 1.5), cairo_line_to(cr, ex + 1, ey + 2), cairo_line_to(cr, ex + 4.5, ey + 5.5);
    cairo_stroke(cr);
    double right = o.x - 14;
    if (b->has_sound) {
        chip(cr, l, s, b->hot == H_SOUND);
        speaker(cr, l, s, b->sound, b->hot == H_SOUND);
        right = s.x - 14;
    }
    bro_rgb soft = mix(d->muted, d->fg, .35f);
    if (b->place && w > 560) right -= text(cr, l, b->place, right, mid, 120, 12.5, 500, soft, .8, 1) + 22;
    double room = right - left;
    double nw = text(cr, l, b->name, left, mid, room * (b->facts && *b->facts ? .58 : 1), 15, 650, d->fg, 1, 0);
    if (nw > 0) nw += 16;
    // what doesn't fit goes a fact at a time, the last one first
    char facts[512];
    snprintf(facts, sizeof facts, "%s", b->facts ? b->facts : "");
    for (char *cut; text(NULL, l, facts, 0, 0, 1e6, 13, 450, soft, 1, 0) > room - nw && (cut = strrchr(facts, '\xb7')) && cut - facts > 2;) cut[-2] = 0;
    text(cr, l, facts, left + nw, mid, room - nw, 13, 450, soft, 1, 0);
    // ---- how far down: the same meter standing up, lit where you are
    if (b->thumb_len > 0) {
        double x = (w + pic_w) / 2 + 5, step = 9;
        int n = (int)(pic_h / step);
        step = pic_h / n;
        for (int i = 0; i < n; i++) {
            double t = (i + .5) / n;
            bool lit = t >= b->thumb - .5 / n && t <= b->thumb + b->thumb_len + .5 / n;
            ink(cr, lit ? rainbow_at(d, t) : mix(d->surface, d->fg, .12f), lit ? 1 : .7);
            cairo_rectangle(cr, x, PAD + i * step + 1, 3.5, step - 2);
            cairo_fill(cr);
        }
    }
    // ---- where it is: the house's segmented meter
    if (b->plays) {
        double mx = (w - pic_w) / 2, my = by + 9, mw = pic_w, step = 10;
        int n = (int)(mw / step);
        step = mw / n;
        for (int i = 0; i < n; i++) {
            double t = (i + .5) / n;
            bool lit = t <= b->pos;
            ink(cr, lit ? rainbow_at(d, t) : mix(d->surface, d->fg, .12f), lit ? 1 : .8);
            cairo_rectangle(cr, mx + i * step, my, step - 2, 4);
            cairo_fill(cr);
        }
        double hx = mx + fmin(fmax(b->pos, 0), 1) * mw, r = b->hot == H_METER ? 7 : 5.5;
        cairo_move_to(cr, hx, my + 2 - r), cairo_line_to(cr, hx + r, my + 2), cairo_line_to(cr, hx, my + 2 + r), cairo_line_to(cr, hx - r, my + 2);
        cairo_close_path(cr);
        ink(cr, mix(rainbow_at(d, b->pos), white, .5f), 1);
        cairo_fill(cr);
    }
    cairo_restore(cr);
}

// what a kind of file is called, by its ending
static const char *kind_word(const char *ext, char *own, size_t n) {
    static const char *words[][2] = {{"iso img", "Disk image"}, {"exe msi", "Windows program"}, {"appimage", "App in one file"}, {"flatpakref", "App to install"},
        {"deb rpm", "Package"}, {"sqlite db", "Database"}, {"torrent", "Torrent"}, {"blend", "Blender scene"}, {"doc", "Word document"}, {"xls", "Excel sheet"},
        {"ppt", "PowerPoint slides"}, {"so dll", "Program library"}, {"bin dat", "Data"}, {"gba nds nes sfc smc gb gbc z64 n64", "Game"}, {"sav", "Saved game"},
        {"qcow2 vdi vmdk", "Virtual disk"}, {"desktop", "Shortcut"}, {"kdbx", "Password safe"}, {"gpg pgp asc", "Locked file"}, {"ics", "Calendar"}, {"vcf", "Contact"}};
    size_t len = strlen(ext);
    if (!len) return "File";
    for (size_t i = 0; i < sizeof words / sizeof *words; i++)
        for (const char *p = words[i][0]; (p = strstr(p, ext)); p += len)
            if ((p == words[i][0] || p[-1] == ' ') && (p[len] == ' ' || !p[len])) return words[i][1];
    char up[16];
    size_t k = 0;
    for (; k < len && k < sizeof up - 1; k++) up[k] = (char)(ext[k] >= 'a' && ext[k] <= 'z' ? ext[k] - 32 : ext[k]);
    up[k] = 0;
    snprintf(own, n, "%s file", up);
    return own;
}

void draw_card(cairo_t *cr, const struct look *l, double w, double h, const struct view *v) {
    const struct bro_deck *d = l->d;
    cairo_save(cr);
    cairo_scale(cr, l->scale, l->scale);
    ink(cr, mix(d->bg, d->surface, .2f), 1);
    cairo_paint(cr);
    char ext[16] = "", own[40];
    const char *dot = strrchr(v->name, '.');
    if (dot && dot != v->name && strlen(dot + 1) < 12)
        for (size_t i = 0; dot[1 + i]; i++) ext[i] = (char)(dot[1 + i] >= 'A' && dot[1 + i] <= 'Z' ? dot[1 + i] + 32 : dot[1 + i]);
    // a sheet of glass with its ending on it
    double pw = 108, ph = 138, px = 34, py = (h - ph) / 2, c = 18;
    for (int i = 0; i < 5; i++) {
        cut(cr, px, py, pw, ph, c);
        ink(cr, d->accent, .05);
        cairo_set_line_width(cr, 4 + i * 6);
        cairo_stroke(cr);
    }
    cut(cr, px, py, pw, ph, c);
    ink(cr, mix(d->surface, d->accent, .10f), 1);
    cairo_fill_preserve(cr);
    rainbow(cr, d, px, py, px + pw, py + ph, 1, .1f);
    cairo_set_line_width(cr, 1.8);
    cairo_stroke(cr);
    for (int i = 0; i < 4; i++) {
        ink(cr, d->fg, .13);
        cairo_rectangle(cr, px + 18, py + 28 + i * 12, (i == 3 ? .4 : i == 1 ? .6 : .68) * pw, 3);
        cairo_fill(cr);
    }
    char up[8] = "";
    for (size_t i = 0; ext[i] && i < 5; i++) up[i] = (char)(ext[i] >= 'a' && ext[i] <= 'z' ? ext[i] - 32 : ext[i]);
    text(cr, l, up, px + pw / 2, py + ph - 30, pw - 16, strlen(up) > 4 ? 18 : 23, 800, mix(d->accent, white, .3f), 1, .5);
    double x = px + pw + 30, r = w - x - 26;
    bool more = v->state == V_CARD && v->why[0];
    double y = h / 2 + (more ? -26 : -14);
    text(cr, l, v->name, x, y, r, 19, 700, d->fg, 1, 0);
    text(cr, l, v->kind == 2 ? "Folder" : v->kind == 3 ? "Part of the system" : kind_word(ext, own, sizeof own), x, y + 28, r, 14, 500, mix(d->accent, d->fg, .2f), 1, 0);
    if (more) text(cr, l, v->why, x, y + 54, r, 13, 450, mix(d->warn, d->fg, .3f), 1, 0);
    cairo_restore(cr);
}
