// rich.c - see rich.h. Only what's on the screen is drawn, and only as much as was looked at is measured.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "rich.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct rich P;
#define MOST_BLOCKS 60000
#define LONGEST 12000           // bytes in one paragraph; Pango's work grows faster than the text does

static struct rgb of(long c) { return (struct rgb){(float)(c >> 16 & 255) / 255, (float)(c >> 8 & 255) / 255, (float)(c & 255) / 255}; }
static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static struct rgb ground(void) { return P.paper ? (struct rgb){.985f, .982f, .972f} : blend(P.b->bg, P.b->surface, .2f); }
static struct rgb ink(void) { return P.paper ? (struct rgb){.11f, .11f, .14f} : P.b->fg; }
static struct rgb panel(void) { return blend(ground(), ink(), .07f); }
static struct rgb link_ink(void) { return P.paper ? blend(P.b->accent, (struct rgb){0, .15f, .45f}, .72f) : P.b->accent; }
static void use(cairo_t *cr, struct rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }

struct block *block_new(int kind, float size) {
    if (P.n == P.room) {
        P.room = P.room ? P.room * 2 : 128;
        if (!(P.all = realloc(P.all, (size_t)P.room * sizeof *P.all))) _exit(1);
    }
    if (P.n >= MOST_BLOCKS) P.n--;          // far past what anyone looks through here: the last one is written over
    struct block *k = &P.all[P.n++];
    *k = (struct block){.kind = kind, .size = size, .weight = 400, .color = -1, .after = size * .7f};
    return k;
}
struct block *cell_new(struct block *t, float size) {
    if (!(t->cells = realloc(t->cells, (size_t)(t->ncells + 1) * sizeof *t->cells))) _exit(1);
    struct block *k = &t->cells[t->ncells++];
    *k = (struct block){.size = size, .weight = 400, .color = -1};
    return k;
}
void block_say(struct block *k, const char *s, size_t n, int how, long color, float size) {
    const char *end;
    if (!g_utf8_validate(s, (gssize)n, &end)) n = (size_t)(end - s);
    if (k->n + n > LONGEST) {
        n = LONGEST - k->n;
        while (n && (s[n] & 0xc0) == 0x80) n--;
    }
    if (!n) return;
    if (k->n + n + 1 > k->room && !(k->text = realloc(k->text, k->room = (unsigned)(k->n + n) * 2 + 64))) _exit(1);
    for (size_t i = 0; i < n; i++) k->text[k->n + i] = (unsigned char)s[i] < 32 && s[i] != '\n' && s[i] != '\t' ? ' ' : s[i];
    if (how || color >= 0 || size > 0) {
        struct run *l = k->nruns ? &k->runs[k->nruns - 1] : NULL;
        if (l && l->z == k->n && l->how == how && l->color == color && l->size == size) l->z += (unsigned)n;
        else {
            if (k->nruns == k->room_runs && !(k->runs = realloc(k->runs, (k->room_runs = k->room_runs * 2 + 8) * sizeof *k->runs))) _exit(1);
            k->runs[k->nruns++] = (struct run){k->n, k->n + (unsigned)n, how, color, size};
        }
    }
    k->n += (unsigned)n;
    k->text[k->n] = 0;
}
void rich_count(const struct block *k) {
    bool in = false;
    for (unsigned i = 0; i < k->n; i++) {
        bool c = (unsigned char)k->text[i] > ' ';
        P.words += c && !in;
        in = c;
    }
    for (int i = 0; i < k->ncells; i++) rich_count(&k->cells[i]);
}

void rich_free(struct block *k) {
    for (int i = 0; i < k->ncells; i++) rich_free(&k->cells[i]);
    free(k->cells), free(k->text), free(k->runs);
    *k = (struct block){0};
}

static void put(PangoAttrList *l, PangoAttribute *a, unsigned from, unsigned to) {
    a->start_index = from, a->end_index = to;
    pango_attr_list_insert(l, a);
}
static PangoAttribute *paint_of(struct rgb c) { return pango_attr_foreground_new((guint16)(c.r * 65535), (guint16)(c.g * 65535), (guint16)(c.b * 65535)); }
PangoLayout *rich_lay(cairo_t *cr, const struct block *k, double width) {
    double z = P.zoom;
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(k->kind == R_CODE ? "JetBrains Mono, monospace" : k->face ? k->face : P.face);
    pango_font_description_set_absolute_size(f, k->size * z * PANGO_SCALE);
    pango_font_description_set_weight(f, (PangoWeight)k->weight);
    pango_layout_set_font_description(l, f);
    pango_font_description_free(f);
    pango_layout_set_width(l, width < 1 ? -1 : (int)(width * PANGO_SCALE));
    pango_layout_set_wrap(l, PANGO_WRAP_WORD_CHAR);
    pango_layout_set_line_spacing(l, k->lines > 0 ? k->lines : k->kind == R_CODE ? 1.12f : k->size > 20 ? 1.05f : 1.2f);
    pango_layout_set_alignment(l, k->align == 1 ? PANGO_ALIGN_CENTER : k->align == 2 ? PANGO_ALIGN_RIGHT : PANGO_ALIGN_LEFT);
    pango_layout_set_text(l, k->text ? k->text : "", (int)k->n);
    PangoAttrList *at = pango_attr_list_new();
    for (unsigned i = 0; i < k->nruns; i++) {
        const struct run *r = &k->runs[i];
        if (r->how & T_BOLD) put(at, pango_attr_weight_new((PangoWeight)MAX(650, k->weight)), r->a, r->z);
        if (r->how & T_ITALIC) put(at, pango_attr_style_new(PANGO_STYLE_ITALIC), r->a, r->z);
        if (r->how & T_STRIKE) put(at, pango_attr_strikethrough_new(TRUE), r->a, r->z);
        if (r->how & T_UNDER) put(at, pango_attr_underline_new(PANGO_UNDERLINE_SINGLE), r->a, r->z);
        if (r->how & (T_SUPER | T_SUB)) put(at, pango_attr_rise_new((int)((r->how & T_SUPER ? .34 : -.16) * k->size * z * PANGO_SCALE)), r->a, r->z);
        float s = r->size > 0 ? r->size : r->how & (T_SUPER | T_SUB) ? k->size * .7f : r->how & T_CODE ? k->size * .92f : 0;
        if (s > 0) put(at, pango_attr_size_new_absolute((int)(s * z * PANGO_SCALE)), r->a, r->z);
        if (r->how & T_CODE) {
            struct rgb c = blend(ground(), ink(), .13f);
            put(at, pango_attr_family_new("JetBrains Mono, monospace"), r->a, r->z);
            put(at, pango_attr_background_new((guint16)(c.r * 65535), (guint16)(c.g * 65535), (guint16)(c.b * 65535)), r->a, r->z);
        }
        if (r->color >= 0) {
            // a color picked for white paper stays readable on this ground
            struct rgb c = of(r->color), g = ground();
            float d = fabsf((c.r * .3f + c.g * .59f + c.b * .11f) - (g.r * .3f + g.g * .59f + g.b * .11f));
            put(at, paint_of(d < .25f && !P.exact ? blend(c, ink(), .7f) : c), r->a, r->z);
        } else if (r->how & T_LINK) put(at, paint_of(link_ink()), r->a, r->z);
    }
    pango_layout_set_attributes(l, at);
    pango_attr_list_unref(at);
    return l;
}
static void block_ink(cairo_t *cr, const struct block *k) {
    struct rgb c = k->color >= 0 ? of(k->color) : k->soft || k->quote ? blend(ink(), ground(), .22f) : ink();
    use(cr, c, 1);
}

static double cell_pad(void) { return 9 * P.zoom; }
// how wide each column gets: what it asks for, or its share when there isn't room
static void columns(cairo_t *cr, const struct block *t, double width, double *w) {
    double sum = 0, least = 0;
    for (int c = 0; c < t->cols; c++) {
        w[c] = 24 * P.zoom;
        for (int i = c; i < t->ncells && i < t->cols * 40; i += t->cols) {
            PangoLayout *l = rich_lay(cr, &t->cells[i], 0);
            int a;
            pango_layout_get_pixel_size(l, &a, NULL);
            g_object_unref(l);
            w[c] = MAX(w[c], a + 1);
        }
        w[c] += 2 * cell_pad();
        sum += w[c];
    }
    if (sum <= width) return;
    double fair = width / t->cols, over = 0;
    for (int c = 0; c < t->cols; c++) w[c] <= fair ? (least += w[c]) : (over += w[c]);
    for (int c = 0; c < t->cols; c++)
        if (w[c] > fair) w[c] *= (width - least) / over;
}
static double table(cairo_t *cr, const struct block *t, double x, double y, double width, bool draw) {
    if (t->cols < 1) return 0;
    double *w = calloc((size_t)t->cols, sizeof *w), at = y, pad = cell_pad(), z = P.zoom;
    if (!w) return 0;
    columns(cr, t, width, w);
    double wide = 0;
    for (int c = 0; c < t->cols; c++) wide += w[c];
    for (int r = 0; r * t->cols < t->ncells; r++) {
        double tall = 0;
        PangoLayout *l[64] = {0};
        for (int c = 0; c < t->cols && c < 64 && r * t->cols + c < t->ncells; c++) {
            int h;
            l[c] = rich_lay(cr, &t->cells[r * t->cols + c], MAX(8, w[c] - 2 * pad));
            pango_layout_get_pixel_size(l[c], NULL, &h);
            tall = MAX(tall, h);
        }
        tall = floor(tall + 12 * z);
        if (draw) {
            if (r < t->heads) {
                use(cr, panel(), 1);
                cairo_rectangle(cr, x, at, wide, tall);
                cairo_fill(cr);
            }
            double cx = x;
            for (int c = 0; c < t->cols && c < 64 && l[c]; cx += w[c++]) {
                block_ink(cr, &t->cells[r * t->cols + c]);
                cairo_move_to(cr, cx + pad, at + 6 * z);
                pango_cairo_show_layout(cr, l[c]);
            }
            use(cr, r < t->heads ? link_ink() : ink(), r < t->heads ? .8 : .14);
            cairo_rectangle(cr, x, at + tall - z, wide, z);
            cairo_fill(cr);
        }
        for (int c = 0; c < 64; c++)
            if (l[c]) g_object_unref(l[c]);
        at += tall;
    }
    free(w);
    return at - y;
}

// measure (draw false) or paint one block whose top is at y; returns its height without the room around it
static double one(cairo_t *cr, const struct block *k, double y, bool draw) {
    double z = P.zoom, x = (P.side + k->indent) * z, w = (P.width - k->indent) * z;
    if (k->kind == R_RULE) {
        if (draw) {
            use(cr, ink(), .18);
            cairo_rectangle(cr, x, y, w, MAX(1, z));
            cairo_fill(cr);
        }
        return MAX(1, z);
    }
    if (k->kind == R_PIC) {
        double pw = k->pw * z, ph = k->ph * z;
        if (pw > w) ph *= w / pw, pw = w;
        if (draw && k->pic) {
            cairo_save(cr);
            cairo_translate(cr, x + (k->align == 1 ? (w - pw) / 2 : 0), y);
            cairo_scale(cr, pw / cairo_image_surface_get_width(k->pic), ph / cairo_image_surface_get_height(k->pic));
            cairo_set_source_surface(cr, k->pic, 0, 0);
            cairo_paint(cr);
            cairo_restore(cr);
        }
        return ph;
    }
    if (k->kind == R_TABLE) return table(cr, k, x, y, w, draw);
    double pad = k->kind == R_CODE ? 14 * z : 0;
    PangoLayout *l = rich_lay(cr, k, w - 2 * pad);
    int h;
    pango_layout_get_pixel_size(l, NULL, &h);
    if (draw) {
        if (k->kind == R_CODE) {
            use(cr, panel(), 1);
            cairo_rectangle(cr, x, y, w, h + 2 * pad);
            cairo_fill(cr);
            use(cr, link_ink(), .9);
            cairo_rectangle(cr, x, y, 2 * z, h + 2 * pad);
            cairo_fill(cr);
        }
        if (k->quote) {
            use(cr, P.b->accent2, .9);
            cairo_rectangle(cr, x - 16 * z, y, 3 * z, h);
            cairo_fill(cr);
        }
        if (k->mark[0]) {
            struct block m = {.size = k->size, .weight = 600, .color = -1, .text = (char *)k->mark, .n = (unsigned)strlen(k->mark)};
            PangoLayout *ml = rich_lay(cr, &m, 0);
            int mw;
            pango_layout_get_pixel_size(ml, &mw, NULL);
            use(cr, link_ink(), 1);
            cairo_move_to(cr, x - mw - 9 * z, y);
            pango_cairo_show_layout(cr, ml);
            g_object_unref(ml);
        }
        block_ink(cr, k);
        cairo_move_to(cr, x + pad, y + pad);
        pango_cairo_show_layout(cr, l);
    }
    g_object_unref(l);
    return h + 2 * pad;
}

static cairo_t *ruler(void) {
    static cairo_t *cr;
    if (!cr) cr = cairo_create(cairo_image_surface_create(CAIRO_FORMAT_RGB24, 1, 1));
    return cr;
}
static void measure(double until, double secs) {
    double t = now_s(), z = P.zoom;
    while (P.laid < P.n && P.foot < until && now_s() - t < secs) {
        struct block *k = &P.all[P.laid++];
        k->y = floor(P.foot + (P.laid > 1 ? k->before * z : 0));
        k->h = one(ruler(), k, k->y, false);
        P.foot = k->y + k->h + k->after * z;
    }
    double end = P.foot;
    if (P.laid < P.n) end += (P.foot - P.top * z) / MAX(1, P.laid) * (P.n - P.laid);      // about, until it's known
    else if (P.n) end = P.all[P.n - 1].y + P.all[P.n - 1].h;
    P.roll.total = ceil(end + P.top * z);
}
static bool more(void) {
    if (P.laid >= P.n) return false;
    double was = P.roll.total;
    measure(1e18, .008);
    if (fabs(was - P.roll.total) > P.roll.h * .2) P.roll.stale = true;     // the thumb moves over
    return true;
}
static void paint(cairo_t *cr, double top) {
    measure(top + P.roll.h * 2, 1);
    use(cr, ground(), 1);
    cairo_paint(cr);
    int a = 0, z = P.laid - 1;
    while (a < z) {
        int m = (a + z + 1) / 2;
        if (P.all[m].y <= top) a = m;
        else z = m - 1;
    }
    for (int i = a; i < P.laid && P.all[i].y < top + P.roll.h; i++) one(cr, &P.all[i], P.all[i].y - top, true);
}

_Noreturn void rich_show(void) {
    struct box *b = P.b;
    double z = P.zoom = b->scale;
    while (P.n && P.all[P.n - 1].kind == R_WORDS && !P.all[P.n - 1].n) P.n--;
    if (!P.n) fail("Empty");
    if (!P.face[0]) snprintf(P.face, sizeof P.face, "%s", P.paper ? "Carlito, Calibri, Liberation Sans, sans-serif" : b->font);
    if (P.facts == 0) {
        for (int i = 0; i < P.n; i++) rich_count(&P.all[i]);
        if (P.words) facts(P.words == 1 ? "%s word" : "%s words", commas(P.words));
    }
    int w = grid(b, MIN((P.width + 2 * P.side) * z, b->maxw));
    if (w < (P.width + 2 * P.side) * z - 1) {
        P.side = MIN(P.side, 34);
        P.width = (float)(w / z - 2 * P.side);
    }
    P.foot = P.top * z;
    P.roll = (struct roll){.b = b, .w = w, .h = b->maxh, .paint = paint, .more = more};
    measure(b->maxh * 1.5, .5);
    if (P.laid == P.n && P.roll.total < b->maxh) P.roll.h = MIN(b->maxh, grid(b, MAX(P.roll.total, 120 * z) + z));
    else P.roll.h = grid(b, b->maxh);
    say(B_SIZE, P.roll.w, P.roll.h, P.laid < P.n || P.roll.total > P.roll.h + 1 ? F_SCROLLS : 0, 0, NULL);
    P.roll.stale = true;
    roll_run(&P.roll);
}
