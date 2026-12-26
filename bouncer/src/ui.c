// ui.c - layout and the cairo/pango-drawn pieces of the lock screen ("sprites"), shared by the GL and the
// plain (shm) backends. Sprites are redrawn only when their content changes (clock minute, battery, media,
// password length, message) and always at the output's own pixel scale, so text stays crisp.
// SPDX-License-Identifier: MIT
#include "locker.h"
#include <unistd.h>
#include <sys/stat.h>

#include <fontconfig/fontconfig.h>

#include <langinfo.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define DEG (M_PI / 180.0)

// ------------------------------------------------------------------------------------------ helpers
static void rrect(cairo_t *cr, double x, double y, double w, double h, double r) {
    if (r > h / 2) r = h / 2;
    if (r > w / 2) r = w / 2;
    cairo_new_sub_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -90 * DEG, 0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0, 90 * DEG);
    cairo_arc(cr, x + r, y + h - r, r, 90 * DEG, 180 * DEG);
    cairo_arc(cr, x + r, y + r, r, 180 * DEG, 270 * DEG);
    cairo_close_path(cr);
}

static cairo_surface_t *new_surface(int w, int h) {
    if (w < 1) w = 1;
    if (h < 1) h = 1;
    return cairo_image_surface_create(CAIRO_FORMAT_ARGB32, w, h);
}

static void sprite_set(struct sprite *s, cairo_surface_t *surf, float x, float y) {
    if (s->surf) cairo_surface_destroy(s->surf);
    s->surf = surf;
    s->w = surf ? cairo_image_surface_get_width(surf) : 0;
    s->h = surf ? cairo_image_surface_get_height(surf) : 0;
    s->x = x;
    s->y = y;
    s->tex_stale = true;
}

static void sprite_clear(struct sprite *s) {
    if (s->surf) cairo_surface_destroy(s->surf);
    s->surf = NULL;
    s->w = s->h = 0;
    s->tex_stale = true;
}

// Separable box blur, 3 passes (~gaussian), in place on an ARGB32 (premultiplied) surface.
static void box_blur(cairo_surface_t *s, int radius) {
    if (radius < 1) return;
    cairo_surface_flush(s);
    int w = cairo_image_surface_get_width(s), h = cairo_image_surface_get_height(s);
    int stride = cairo_image_surface_get_stride(s);
    uint8_t *d = cairo_image_surface_get_data(s);
    int n = w > h ? w : h;
    uint32_t *tmp = malloc(sizeof(uint32_t) * (size_t)n * 4);
    if (!tmp) return;
    for (int pass = 0; pass < 3; pass++) {
        for (int y = 0; y < h; y++) {  // horizontal
            uint8_t *row = d + (size_t)y * stride;
            uint32_t acc[4] = {0, 0, 0, 0};
            int win = 2 * radius + 1;
            for (int i = -radius; i <= radius; i++) {
                int x = i < 0 ? 0 : i >= w ? w - 1 : i;
                for (int c = 0; c < 4; c++) acc[c] += row[x * 4 + c];
            }
            for (int x = 0; x < w; x++) {
                for (int c = 0; c < 4; c++) tmp[x * 4 + c] = acc[c] / win;
                int xo = x - radius < 0 ? 0 : x - radius;
                int xi = x + radius + 1 >= w ? w - 1 : x + radius + 1;
                for (int c = 0; c < 4; c++) acc[c] += row[xi * 4 + c] - row[xo * 4 + c];
            }
            for (int x = 0; x < w * 4; x++) row[x] = (uint8_t)tmp[x];
        }
        for (int x = 0; x < w; x++) {  // vertical
            uint32_t acc[4] = {0, 0, 0, 0};
            int win = 2 * radius + 1;
            for (int i = -radius; i <= radius; i++) {
                int y = i < 0 ? 0 : i >= h ? h - 1 : i;
                for (int c = 0; c < 4; c++) acc[c] += d[(size_t)y * stride + x * 4 + c];
            }
            for (int y = 0; y < h; y++) {
                for (int c = 0; c < 4; c++) tmp[y * 4 + c] = acc[c] / win;
                int yo = y - radius < 0 ? 0 : y - radius;
                int yi = y + radius + 1 >= h ? h - 1 : y + radius + 1;
                for (int c = 0; c < 4; c++) acc[c] += d[(size_t)yi * stride + x * 4 + c] - d[(size_t)yo * stride + x * 4 + c];
            }
            for (int y = 0; y < h; y++)
                for (int c = 0; c < 4; c++) d[(size_t)y * stride + x * 4 + c] = (uint8_t)tmp[y * 4 + c];
        }
    }
    free(tmp);
    cairo_surface_mark_dirty(s);
}

// ------------------------------------------------------------------------------------------ fonts
// The display faces Bouncer ships (bouncer/fonts, installed next to the binary) are added to fontconfig as
// application fonts: usable by name, nothing is installed into the user's font directory.
void ui_fonts_init(void) {
    static bool done;
    if (done) return;
    done = true;
    char exe[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    exe[n] = 0;
    char *slash = strrchr(exe, '/');
    if (!slash) return;
    *slash = 0;
    char cand[3][PATH_MAX + 16];
    snprintf(cand[0], sizeof cand[0], "%s/fonts", exe);       // installed: $HYPRBRO_LIB/bouncer/fonts
    snprintf(cand[1], sizeof cand[1], "%s/../fonts", exe);    // the repo: bouncer/build/.. /fonts
    snprintf(cand[2], sizeof cand[2], "%s", getenv("BOUNCER_FONTS") ? getenv("BOUNCER_FONTS") : "");
    for (int i = 0; i < 3; i++) {
        struct stat st;
        if (!cand[i][0] || stat(cand[i], &st) != 0 || !S_ISDIR(st.st_mode)) continue;
        if (FcConfigAppFontAddDir(NULL, (const FcChar8 *)cand[i])) LOGD("fonts: added %s", cand[i]);
    }
}

// Does `family` resolve to itself (installed or shipped)? *actual = what fontconfig picks instead.
bool ui_font_available(const char *family, char *actual, size_t n) {
    if (actual && n) actual[0] = 0;
    FcPattern *pat = FcNameParse((const FcChar8 *)"");
    if (!pat) return true;
    FcPatternAddString(pat, FC_FAMILY, (const FcChar8 *)family);
    FcConfigSubstitute(NULL, pat, FcMatchPattern);
    FcDefaultSubstitute(pat);
    FcResult res;
    FcPattern *m = FcFontMatch(NULL, pat, &res);
    bool ok = false;
    if (m) {
        FcChar8 *fam;
        for (int i = 0; FcPatternGetString(m, FC_FAMILY, i, &fam) == FcResultMatch; i++) {
            if (i == 0 && actual) snprintf(actual, n, "%s", (const char *)fam);
            if (!strcasecmp((const char *)fam, family)) ok = true;
        }
        FcPatternDestroy(m);
    }
    FcPatternDestroy(pat);
    return ok;
}

// Fonts the options ask for that aren't there become config problems (the fallback is used meanwhile).
void ui_check_fonts(const struct config *c) {
    const char *which[2] = {c->font_clock, c->font};
    const char *key[2] = {"fonts.clock", "fonts.ui"};
    for (int i = 0; i < 2; i++) {
        char actual[128];
        if (which[i][0] && !ui_font_available(which[i], actual, sizeof actual) && config_problems.n < CONFIG_MAX_PROBLEMS)
            snprintf(config_problems.msg[config_problems.n++], sizeof config_problems.msg[0], "%s: \"%s\" is not installed (showing %s)", key[i],
                     which[i], actual[0] ? actual : "a fallback");
    }
}

// ------------------------------------------------------------------------------------------ text
struct textstyle {
    const char *family;
    PangoWeight weight;
    double px;               // font size in pixels
    rgba color;
    double shadow_dy;        // pixels; 0 = none
    rgba shadow;
    double shadow_blur;      // pixels (glass)
    double letter_spacing;   // em
    int max_w;               // ellipsize at this width (pixels), 0 = unlimited
};

static PangoLayout *make_layout(cairo_t *cr, const struct textstyle *ts, const char *text) {
    PangoLayout *pl = pango_cairo_create_layout(cr);
    PangoFontDescription *fd = pango_font_description_new();
    pango_font_description_set_family(fd, ts->family && ts->family[0] ? ts->family : "sans-serif");
    pango_font_description_set_weight(fd, ts->weight);
    pango_font_description_set_absolute_size(fd, ts->px * PANGO_SCALE);
    pango_layout_set_font_description(pl, fd);
    pango_font_description_free(fd);
    if (ts->letter_spacing != 0) {
        PangoAttrList *al = pango_attr_list_new();
        pango_attr_list_insert(al, pango_attr_letter_spacing_new((int)(ts->letter_spacing * ts->px * PANGO_SCALE)));
        pango_layout_set_attributes(pl, al);
        pango_attr_list_unref(al);
    }
    if (ts->max_w > 0) {
        pango_layout_set_width(pl, ts->max_w * PANGO_SCALE);
        pango_layout_set_ellipsize(pl, PANGO_ELLIPSIZE_END);
    }
    pango_layout_set_single_paragraph_mode(pl, TRUE);
    pango_layout_set_text(pl, text, -1);
    return pl;
}

static cairo_font_options_t *font_opts(void) {
    static cairo_font_options_t *fo;
    if (!fo) {
        fo = cairo_font_options_create();
        cairo_font_options_set_antialias(fo, CAIRO_ANTIALIAS_GRAY);
        cairo_font_options_set_hint_style(fo, CAIRO_HINT_STYLE_SLIGHT);
        cairo_font_options_set_hint_metrics(fo, CAIRO_HINT_METRICS_OFF);
    }
    return fo;
}

// Render text into its own surface. *ink_w/h get the logical box (for centering).
static cairo_surface_t *text_surface(const struct textstyle *ts, const char *text, int *box_w, int *box_h) {
    cairo_surface_t *probe = new_surface(1, 1);
    cairo_t *cr = cairo_create(probe);
    PangoLayout *pl = make_layout(cr, ts, text);
    pango_cairo_context_set_font_options(pango_layout_get_context(pl), font_opts());
    pango_layout_context_changed(pl);
    PangoRectangle ink, log;
    pango_layout_get_pixel_extents(pl, &ink, &log);
    g_object_unref(pl);
    cairo_destroy(cr);
    cairo_surface_destroy(probe);
    int pad = (int)ceil(ts->shadow_blur * 2 + fabs(ts->shadow_dy) + 2);
    int w = log.width + pad * 2, h = log.height + pad * 2;
    cairo_surface_t *s = new_surface(w, h);
    cr = cairo_create(s);
    pl = make_layout(cr, ts, text);
    pango_cairo_context_set_font_options(pango_layout_get_context(pl), font_opts());
    pango_layout_context_changed(pl);
    if (ts->shadow.a > 0) {
        if (ts->shadow_blur > 0) {
            cairo_surface_t *sh = new_surface(w, h);
            cairo_t *c2 = cairo_create(sh);
            PangoLayout *p2 = make_layout(c2, ts, text);
            cairo_set_source_rgba(c2, ts->shadow.r, ts->shadow.g, ts->shadow.b, ts->shadow.a);
            cairo_move_to(c2, pad - log.x, pad - log.y + ts->shadow_dy);
            pango_cairo_show_layout(c2, p2);
            g_object_unref(p2);
            cairo_destroy(c2);
            box_blur(sh, (int)ceil(ts->shadow_blur / 1.7));
            cairo_set_source_surface(cr, sh, 0, 0);
            cairo_paint(cr);
            cairo_surface_destroy(sh);
        } else {
            cairo_set_source_rgba(cr, ts->shadow.r, ts->shadow.g, ts->shadow.b, ts->shadow.a);
            cairo_move_to(cr, pad - log.x, pad - log.y + ts->shadow_dy);
            pango_cairo_show_layout(cr, pl);
        }
    }
    cairo_set_source_rgba(cr, ts->color.r, ts->color.g, ts->color.b, ts->color.a);
    cairo_move_to(cr, pad - log.x, pad - log.y);
    pango_cairo_show_layout(cr, pl);
    g_object_unref(pl);
    cairo_destroy(cr);
    if (box_w) *box_w = log.width;
    if (box_h) *box_h = log.height;
    return s;
}

// Place a text sprite centered on (cx, cy) in pixels.
static void text_sprite(struct sprite *sp, const struct textstyle *ts, const char *text, float cx, float cy) {
    int bw, bh;
    cairo_surface_t *s = text_surface(ts, text, &bw, &bh);
    float x = cx - cairo_image_surface_get_width(s) / 2.f;
    float y = cy - cairo_image_surface_get_height(s) / 2.f;
    sprite_set(sp, s, roundf(x), roundf(y));
}

static rgba RGBA(float r, float g, float b, float a) { return (rgba){r, g, b, a}; }

// ------------------------------------------------------------------------------------------ clock
static bool want_24h(const struct config *cfg) {
    if (cfg->clock == CLOCK_24H) return true;
    if (cfg->clock == CLOCK_12H) return false;
    static int cached = -1;
    if (cached >= 0) return cached;
    // Use Noctalia's bar clock format when configured, then fall back to the locale.
    char p[PATH_MAX];
    const char *x = getenv("XDG_CONFIG_HOME");
    snprintf(p, sizeof p, "%s/noctalia/config.toml", x && x[0] == '/' ? x : "");
    if (!(x && x[0] == '/')) snprintf(p, sizeof p, "%s/.config/noctalia/config.toml", getenv("HOME") ? getenv("HOME") : "");
    char *t = read_file(p, 1 << 20, NULL);
    if (t) {
        char *c = strstr(t, "[widget.clock]");
        char *f = c ? strstr(c, "format") : NULL;
        char *nl = f ? strchr(f, '\n') : NULL;
        if (f && nl) {
            *nl = 0;
            if (strstr(f, "%H") || strstr(f, "%R") || strstr(f, "%T")) cached = 1;
            else if (strstr(f, "%I") || strstr(f, "%r") || strstr(f, "%p")) cached = 0;
        }
        free(t);
    }
    if (cached < 0) {
        const char *fmt = nl_langinfo(T_FMT);
        cached = fmt && (strstr(fmt, "%H") || strstr(fmt, "%R") || strstr(fmt, "%T")) ? 1 : 0;
    }
    return cached;
}

static void clock_strings(const struct config *cfg, const struct tm *tm, char *ts, size_t tn, char *ds, size_t dn) {
    if (want_24h(cfg)) strftime(ts, tn, "%H:%M", tm);
    else {
        int h = tm->tm_hour % 12;
        snprintf(ts, tn, "%d:%02d", h ? h : 12, tm->tm_min);
    }
    strftime(ds, dn, "%A, %B %-d", tm);
}

// ------------------------------------------------------------------------------------------ layout
void ui_layout(struct layout *L, const struct config *cfg, int lw, int lh, float scale, bool clock_only, bool media) {
    memset(L, 0, sizeof *L);
    L->s = scale;
    L->lw = lw;
    L->lh = lh;
    L->pw = (int)lroundf(lw * scale);
    L->ph = (int)lroundf(lh * scale);
    float u = fminf(lh / 720.f, lw / 1000.f);
    if (u < 0.55f) u = 0.55f;
    L->u = u;
    float s = scale;
#define R(a, X, Y, W, H) do { a[0] = (X) * s; a[1] = (Y) * s; a[2] = (W) * s; a[3] = (H) * s; } while (0)
    bool glass = false;  // the glass transition no longer changes the layout; bands decide
    if (clock_only) {
        R(L->clock, 0, lh * 0.34f, lw, 150 * u);
        R(L->date, 0, lh * 0.34f + 150 * u, lw, 34 * u);
        R(L->track, 0, lh - 88 * u, lw, 60 * u);
        R(L->message, 0, lh - 74 * u, lw, 32 * u);
        return;
    }
    if (cfg->bands != BANDS_CLASSIC) {
        // the neon HUD: bands with chamfered tabs framing the clock (top) and the slider (bottom)
        L->hud = true;
        float hs = 100 * u, ht = 166 * u;
        if (cfg->clock_center) hs = ht = 36 * u;
        float tabw = fminf(620 * u, lw * 0.64f);
        float tw = fminf(540 * u, lw * 0.84f), th = 60 * u;
        float bhs = 82 * u, bht = 124 * u, btabw = fminf(tw + 140 * u, lw * 0.92f);
        L->top_hs = hs * s;
        L->top_ht = ht * s;
        L->top_x0 = (lw - tabw) / 2 * s;
        L->top_x1 = (lw + tabw) / 2 * s;
        L->bot_hs = bhs * s;
        L->bot_ht = bht * s;
        L->bot_x0 = (lw - btabw) / 2 * s;
        L->bot_x1 = (lw + btabw) / 2 * s;
        R(L->top_band, 0, 0, lw, ht);
        R(L->bot_band, 0, lh - bht, lw, bht);
        R(L->status, 0, 0, lw, 30 * u);
        R(L->emblem, lw / 2 - 44 * u, 3 * u, 88 * u, 28 * u);
        float clock_y = cfg->clock_center ? lh * 0.22f : 34 * u;
        float csz = cfg->clock_center ? 136 * u : 100 * u;
        R(L->clock, 0, clock_y, lw, csz);
        R(L->date, 0, clock_y + csz - 4 * u, lw, 28 * u);
        float tx = (lw - tw) / 2, ty = lh - bht / 2 - th / 2 + 6 * u;
        R(L->track, tx, ty, tw, th);
        float inset = 4 * u, kh = th - inset * 2, kw = kh * 1.55f;
        R(L->knob, tx + inset, ty + inset, kw, kh);
        L->knob_travel = (tw - inset * 2 - kw) * s;
        R(L->slider_text, tx + inset + kw, ty, tw - inset * 2 - kw, th);
        R(L->field, tx, ty, tw, th);
        R(L->hint, tx, ty + th + 6 * u, tw, 22 * u);
        R(L->message, tx, ty - 46 * u, tw, 32 * u);
        R(L->layout_pill, tx - 64 * u, ty + th / 2 - 15 * u, 52 * u, 30 * u);
        R(L->caps, tx + tw - 150 * u, ty, 140 * u, th);
        float mid_top = cfg->clock_center ? clock_y + csz + 40 * u : ht + 14 * u;
        float mid_bot = lh - bht - 50 * u;
        if (cfg->notif_pos == WP_TOP_LEFT) R(L->notif, 12 * u, 2 * u, 240 * u, 26 * u);
        else R(L->notif, (lw - 260 * u) / 2, mid_top, 260 * u, 32 * u);
        float card_w = fminf(560 * u, lw * 0.86f), card_h = 176 * u;
        float top_free = mid_top + (cfg->notif_pos == WP_TOP ? 48 * u : 0);
        float card_y = top_free + fmaxf(0, (mid_bot - top_free - card_h) / 2);
        if (cfg->media_pos == WP_BOTTOM) card_y = mid_bot - card_h + 20 * u;
        if (!media) card_y = top_free;
        float art = cfg->artwork ? card_h - 32 * u : 0;
        R(L->art, (lw - card_w) / 2, card_y, card_w, card_h);
        float textx = (lw - card_w) / 2 + 16 * u + art + (cfg->artwork ? 22 * u : 0), textw = card_w - (art + 16 * u + 22 * u + 18 * u);
        R(L->title, textx, card_y + 22 * u, textw, 30 * u);
        R(L->artist, textx, card_y + 54 * u, textw, 24 * u);
        float by = card_y + card_h - 16 * u - 44 * u;
        R(L->controls, textx, by, textw, 44 * u);
        for (int i = 0; i < 3; i++) R(L->btn[i], textx + i * 64 * u, by, 52 * u, 44 * u);
        return;
    }
    float top_h = glass ? 0 : 166 * u;
    float bot_h = glass ? 0 : 124 * u;
    R(L->top_band, 0, 0, lw, top_h);
    R(L->bot_band, 0, lh - bot_h, lw, bot_h);
    R(L->status, 0, 0, lw, 26 * u);
    if (cfg->clock_center) {
        R(L->clock, 0, lh * 0.22f, lw, 132 * u);
        R(L->date, 0, lh * 0.22f + 128 * u, lw, 28 * u);
    } else if (glass) {
        R(L->clock, 0, lh * 0.135f, lw, 132 * u);
        R(L->date, 0, lh * 0.135f + 112 * u, lw, 30 * u);
    } else {
        R(L->clock, 0, 30 * u, lw, 100 * u);
        R(L->date, 0, 126 * u, lw, 26 * u);
    }
    float tw = fminf(540 * u, lw * 0.84f), th = 60 * u;
    float tx = (lw - tw) / 2, ty = glass ? lh - 108 * u : lh - bot_h / 2 - th / 2;
    R(L->track, tx, ty, tw, th);
    float inset = 4 * u;
    float kh = th - inset * 2, kw = glass ? kh : kh * 1.55f;
    R(L->knob, tx + inset, ty + inset, kw, kh);
    L->knob_travel = (tw - inset * 2 - kw) * s;
    R(L->slider_text, tx + inset + kw, ty, tw - inset * 2 - kw, th);
    R(L->field, tx, ty, tw, th);
    R(L->hint, tx, ty + th + (glass ? 10 : 6) * u, tw, 22 * u);
    R(L->message, tx, ty - 46 * u, tw, 32 * u);
    R(L->layout_pill, tx - 64 * u, ty + th / 2 - 15 * u, 52 * u, 30 * u);
    R(L->caps, tx + tw - 150 * u, ty, 140 * u, th);
    // middle area: notification pill + media card
    float mid_top = cfg->clock_center ? lh * 0.22f + 166 * u : glass ? lh * 0.135f + 160 * u : top_h + 18 * u;
    float mid_bot = (glass ? ty - 60 * u : lh - bot_h - 56 * u);
    if (cfg->notif_pos == WP_TOP_LEFT) R(L->notif, 12 * u, 2 * u, 240 * u, 26 * u);
    else R(L->notif, (lw - 260 * u) / 2, mid_top, 260 * u, 32 * u);
    float card_w = fminf(560 * u, lw * 0.86f), card_h = 176 * u;
    float card_y = mid_top + 48 * u + fmaxf(0, (mid_bot - mid_top - 48 * u - card_h) / 2);
    if (cfg->media_pos == WP_BOTTOM) card_y = mid_bot - card_h + 20 * u;
    if (!media) card_y = mid_top + 48 * u;
    float art = cfg->artwork ? card_h - 32 * u : 0;
    R(L->art, (lw - card_w) / 2, card_y, card_w, card_h);  // the whole card; art is inside at +16u
    float textx = (lw - card_w) / 2 + 16 * u + art + (cfg->artwork ? 22 * u : 0), textw = card_w - (art + 16 * u + 22 * u + 18 * u);
    R(L->title, textx, card_y + 22 * u, textw, 30 * u);
    R(L->artist, textx, card_y + 54 * u, textw, 24 * u);
    float by = card_y + card_h - 16 * u - 44 * u;
    R(L->controls, textx, by, textw, 44 * u);
    for (int i = 0; i < 3; i++) R(L->btn[i], textx + i * 64 * u, by, 52 * u, 44 * u);
#undef R
}

// ------------------------------------------------------------------------------------------ shapes
static void draw_band(cairo_t *cr, double w, double h, bool top, double u, double ex, double ey) {
    // golden-era glass bar: translucent black, gloss on the upper half, bevel line at the inner edge.
    // ex, ey: CRT overscan - the bar runs on past the sides and its screen edge (gradients pad there)
    double y0 = top ? -ey : 0, y1 = top ? h : h + ey;
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
    cairo_pattern_add_color_stop_rgba(g, 0, 0.02, 0.02, 0.03, top ? 0.70 : 0.50);
    cairo_pattern_add_color_stop_rgba(g, 1, 0.02, 0.02, 0.03, top ? 0.52 : 0.70);
    cairo_set_source(cr, g);
    cairo_rectangle(cr, -ex, y0, w + 2 * ex, y1 - y0);
    cairo_fill(cr);
    cairo_pattern_destroy(g);
    cairo_pattern_t *gl = cairo_pattern_create_linear(0, 0, 0, h * 0.5);
    cairo_pattern_add_color_stop_rgba(gl, 0, 1, 1, 1, 0.13);
    cairo_pattern_add_color_stop_rgba(gl, 1, 1, 1, 1, 0.025);
    cairo_set_source(cr, gl);
    cairo_rectangle(cr, -ex, top ? y0 : 0, w + 2 * ex, h * 0.5 - (top ? y0 : 0));
    cairo_fill(cr);
    cairo_pattern_destroy(gl);
    double lw = fmax(1, round(u));
    if (top) {
        cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
        cairo_rectangle(cr, -ex, h - 2 * lw, w + 2 * ex, lw);
        cairo_fill(cr);
        cairo_set_source_rgba(cr, 0, 0, 0, 0.55);
        cairo_rectangle(cr, -ex, h - lw, w + 2 * ex, lw);
        cairo_fill(cr);
    } else {
        cairo_set_source_rgba(cr, 0, 0, 0, 0.55);
        cairo_rectangle(cr, -ex, 0, w + 2 * ex, lw);
        cairo_fill(cr);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.18);
        cairo_rectangle(cr, -ex, lw, w + 2 * ex, lw);
        cairo_fill(cr);
    }
}

static void draw_track(cairo_t *cr, double w, double h, double r, double u, bool glass) {
    double p = fmax(1, round(u));
    if (glass) {
        rrect(cr, p, p, w - 2 * p, h - 2 * p, h / 2);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.12);
        cairo_fill_preserve(cr);
        cairo_set_line_width(cr, p);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.30);
        cairo_stroke(cr);
        cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
        cairo_pattern_add_color_stop_rgba(g, 0, 1, 1, 1, 0.14);
        cairo_pattern_add_color_stop_rgba(g, 0.5, 1, 1, 1, 0.0);
        rrect(cr, 2 * p, 2 * p, w - 4 * p, h - 4 * p, h / 2);
        cairo_set_source(cr, g);
        cairo_fill(cr);
        cairo_pattern_destroy(g);
        return;
    }
    // recessed slot: highlight below, dark fill, inner shadow on top
    rrect(cr, 0, p, w, h - p, r);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.20);
    cairo_fill(cr);
    rrect(cr, 0, 0, w, h - p, r);
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
    cairo_pattern_add_color_stop_rgba(g, 0, 0, 0, 0, 0.78);
    cairo_pattern_add_color_stop_rgba(g, 1, 0.06, 0.06, 0.07, 0.62);
    cairo_set_source(cr, g);
    cairo_fill_preserve(cr);
    cairo_pattern_destroy(g);
    cairo_save(cr);
    cairo_clip(cr);
    cairo_pattern_t *sh = cairo_pattern_create_linear(0, 0, 0, 7 * u);
    cairo_pattern_add_color_stop_rgba(sh, 0, 0, 0, 0, 0.55);
    cairo_pattern_add_color_stop_rgba(sh, 1, 0, 0, 0, 0);
    cairo_set_source(cr, sh);
    cairo_paint(cr);
    cairo_pattern_destroy(sh);
    cairo_restore(cr);
    rrect(cr, p / 2, p / 2, w - p, h - p * 2, r);
    cairo_set_line_width(cr, p);
    cairo_set_source_rgba(cr, 0, 0, 0, 0.6);
    cairo_stroke(cr);
}

static void arrow_path(cairo_t *cr, double cx, double cy, double sz) {
    // chunky right arrow: shaft + head
    double sw = sz * 0.36, sl = sz * 0.62, hh = sz * 0.98, hl = sz * 0.58;
    double x0 = cx - (sl + hl) / 2;
    cairo_new_path(cr);
    cairo_move_to(cr, x0, cy - sw / 2);
    cairo_line_to(cr, x0 + sl, cy - sw / 2);
    cairo_line_to(cr, x0 + sl, cy - hh / 2);
    cairo_line_to(cr, x0 + sl + hl, cy);
    cairo_line_to(cr, x0 + sl, cy + hh / 2);
    cairo_line_to(cr, x0 + sl, cy + sw / 2);
    cairo_line_to(cr, x0, cy + sw / 2);
    cairo_close_path(cr);
}

static void draw_knob(cairo_t *cr, double w, double h, double r, double u, bool glass) {
    double p = fmax(1, round(u));
    if (glass) {
        double R0 = h / 2 - p;
        cairo_arc(cr, w / 2, h / 2, R0, 0, 2 * M_PI);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.92);
        cairo_fill(cr);
        arrow_path(cr, w / 2, h / 2, h * 0.36);
        cairo_set_source_rgba(cr, 0.16, 0.18, 0.22, 0.85);
        cairo_fill(cr);
        return;
    }
    // shadow
    rrect(cr, p, 2 * p, w - 2 * p, h - 2 * p, r);
    cairo_set_source_rgba(cr, 0, 0, 0, 0.45);
    cairo_fill(cr);
    // body
    rrect(cr, p, p, w - 2 * p, h - 3 * p, r);
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
    cairo_pattern_add_color_stop_rgb(g, 0, 0.99, 0.99, 0.99);
    cairo_pattern_add_color_stop_rgb(g, 0.5, 0.90, 0.90, 0.91);
    cairo_pattern_add_color_stop_rgb(g, 0.52, 0.84, 0.84, 0.86);
    cairo_pattern_add_color_stop_rgb(g, 1, 0.74, 0.74, 0.76);
    cairo_set_source(cr, g);
    cairo_fill_preserve(cr);
    cairo_pattern_destroy(g);
    cairo_set_line_width(cr, p);
    cairo_set_source_rgba(cr, 0.35, 0.35, 0.38, 0.9);
    cairo_stroke(cr);
    // inner top highlight
    rrect(cr, 2 * p, 2 * p, w - 4 * p, h * 0.45, r * 0.8);
    cairo_pattern_t *hl = cairo_pattern_create_linear(0, 2 * p, 0, h * 0.45);
    cairo_pattern_add_color_stop_rgba(hl, 0, 1, 1, 1, 0.9);
    cairo_pattern_add_color_stop_rgba(hl, 1, 1, 1, 1, 0.15);
    cairo_set_source(cr, hl);
    cairo_fill(cr);
    cairo_pattern_destroy(hl);
    // arrow, engraved (light edge below, gray body)
    arrow_path(cr, w / 2, h / 2 + p, h * 0.42);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.8);
    cairo_fill(cr);
    arrow_path(cr, w / 2, h / 2, h * 0.42);
    cairo_pattern_t *ag = cairo_pattern_create_linear(0, h * 0.3, 0, h * 0.7);
    cairo_pattern_add_color_stop_rgb(ag, 0, 0.55, 0.56, 0.58);
    cairo_pattern_add_color_stop_rgb(ag, 1, 0.66, 0.67, 0.69);
    cairo_set_source(cr, ag);
    cairo_fill(cr);
    cairo_pattern_destroy(ag);
}

static void draw_field(cairo_t *cr, double w, double h, double r, double u, bool glass, rgba accent, bool dark) {
    double p = fmax(1, round(u));
    if (glass) {
        rrect(cr, p, p, w - 2 * p, h - 2 * p, h / 2);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
        cairo_fill_preserve(cr);
        cairo_set_line_width(cr, p * 1.5);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.45);
        cairo_stroke(cr);
        return;
    }
    if (dark) {
        // gems glow best on black glass: a recessed slot like the slider track, with the accent focus ring
        for (int i = 3; i >= 1; i--) {
            rrect(cr, -i * p + 3 * p, -i * p + 3 * p, w + 2 * i * p - 6 * p, h + 2 * i * p - 6 * p, r + i * p);
            cairo_set_source_rgba(cr, accent.r, accent.g, accent.b, 0.12 * (4 - i));
            cairo_set_line_width(cr, 2 * p);
            cairo_stroke(cr);
        }
        rrect(cr, 3 * p, 3 * p, w - 6 * p, h - 6 * p, r);
        cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
        cairo_pattern_add_color_stop_rgba(g, 0, 0.0, 0.0, 0.0, 0.88);
        cairo_pattern_add_color_stop_rgba(g, 1, 0.05, 0.05, 0.07, 0.80);
        cairo_set_source(cr, g);
        cairo_fill_preserve(cr);
        cairo_pattern_destroy(g);
        cairo_save(cr);
        cairo_clip_preserve(cr);
        cairo_pattern_t *sh = cairo_pattern_create_linear(0, 3 * p, 0, 3 * p + 8 * u);
        cairo_pattern_add_color_stop_rgba(sh, 0, 0, 0, 0, 0.6);
        cairo_pattern_add_color_stop_rgba(sh, 1, 0, 0, 0, 0);
        cairo_set_source(cr, sh);
        cairo_paint(cr);
        cairo_pattern_destroy(sh);
        cairo_restore(cr);
        cairo_set_line_width(cr, p);
        cairo_set_source_rgba(cr, accent.r * 0.6 + 0.4, accent.g * 0.6 + 0.4, accent.b * 0.6 + 0.4, 0.55);
        cairo_stroke(cr);
        return;
    }
    // focus glow in the accent color
    for (int i = 3; i >= 1; i--) {
        rrect(cr, -i * p + 3 * p, -i * p + 3 * p, w + 2 * i * p - 6 * p, h + 2 * i * p - 6 * p, r + i * p);
        cairo_set_source_rgba(cr, accent.r, accent.g, accent.b, 0.10 * (4 - i));
        cairo_set_line_width(cr, 2 * p);
        cairo_stroke(cr);
    }
    rrect(cr, 3 * p, 3 * p, w - 6 * p, h - 6 * p, r);
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
    cairo_pattern_add_color_stop_rgb(g, 0, 0.90, 0.90, 0.91);
    cairo_pattern_add_color_stop_rgb(g, 0.25, 0.98, 0.98, 0.98);
    cairo_pattern_add_color_stop_rgb(g, 1, 1, 1, 1);
    cairo_set_source(cr, g);
    cairo_fill_preserve(cr);
    cairo_pattern_destroy(g);
    cairo_set_line_width(cr, p);
    cairo_set_source_rgba(cr, 0.2, 0.2, 0.22, 0.85);
    cairo_stroke(cr);
}

static void icon_padlock(cairo_t *cr, double cx, double cy, double sz, rgba c) {
    double bw = sz * 0.78, bh = sz * 0.56;
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_set_line_width(cr, sz * 0.13);
    cairo_new_path(cr);
    cairo_arc(cr, cx, cy - sz * 0.08, sz * 0.24, M_PI, 2 * M_PI);
    cairo_line_to(cr, cx + sz * 0.24, cy + sz * 0.02);
    cairo_move_to(cr, cx - sz * 0.24, cy + sz * 0.02);
    cairo_line_to(cr, cx - sz * 0.24, cy - sz * 0.08);
    cairo_stroke(cr);
    rrect(cr, cx - bw / 2, cy, bw, bh, sz * 0.08);
    cairo_fill(cr);
}

static void icon_bell(cairo_t *cr, double cx, double cy, double sz, rgba c) {
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_new_path(cr);
    double w = sz * 0.62, top = cy - sz * 0.38, bot = cy + sz * 0.22;
    cairo_move_to(cr, cx - w / 2, bot);
    cairo_curve_to(cr, cx - w / 2, top + sz * 0.05, cx - w * 0.35, top, cx, top);
    cairo_curve_to(cr, cx + w * 0.35, top, cx + w / 2, top + sz * 0.05, cx + w / 2, bot);
    cairo_line_to(cr, cx + w * 0.62, bot + sz * 0.08);
    cairo_line_to(cr, cx - w * 0.62, bot + sz * 0.08);
    cairo_close_path(cr);
    cairo_fill(cr);
    cairo_arc(cr, cx, bot + sz * 0.16, sz * 0.09, 0, 2 * M_PI);
    cairo_fill(cr);
}

static void icon_battery(cairo_t *cr, double x, double cy, double sz, float pct, bool charging, rgba c, rgba fill) {
    double w = sz * 1.55, h = sz * 0.78, lw = fmax(1, sz * 0.08);
    cairo_set_line_width(cr, lw);
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    rrect(cr, x, cy - h / 2, w, h, h * 0.22);
    cairo_stroke(cr);
    rrect(cr, x + w + lw * 0.6, cy - h * 0.2, lw * 1.6, h * 0.4, lw * 0.6);
    cairo_fill(cr);
    double in = lw * 1.6;
    double fw = (w - 2 * in) * clampf(pct / 100.f, 0.03f, 1.f);
    rrect(cr, x + in, cy - h / 2 + in, fw, h - 2 * in, h * 0.1);
    cairo_set_source_rgba(cr, fill.r, fill.g, fill.b, fill.a);
    cairo_fill(cr);
    if (charging) {
        double bx = x + w / 2, s = h * 0.92;
        cairo_new_path(cr);
        cairo_move_to(cr, bx + s * 0.10, cy - s * 0.55);
        cairo_line_to(cr, bx - s * 0.30, cy + s * 0.08);
        cairo_line_to(cr, bx - s * 0.02, cy + s * 0.08);
        cairo_line_to(cr, bx - s * 0.12, cy + s * 0.55);
        cairo_line_to(cr, bx + s * 0.30, cy - s * 0.08);
        cairo_line_to(cr, bx + s * 0.02, cy - s * 0.08);
        cairo_close_path(cr);
        cairo_set_source_rgba(cr, 0, 0, 0, 0.55);
        cairo_set_line_width(cr, lw * 1.2);
        cairo_stroke_preserve(cr);
        cairo_set_source_rgba(cr, 1, 1, 1, 1);
        cairo_fill(cr);
    }
}

static void icon_media(cairo_t *cr, int which, bool playing, double cx, double cy, double sz, rgba c) {
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_new_path(cr);
    double h = sz * 0.62;
    if (which == 1) {
        if (playing) {
            double bw = sz * 0.17;
            rrect(cr, cx - sz * 0.22, cy - h / 2, bw, h, bw * 0.25);
            rrect(cr, cx + sz * 0.05, cy - h / 2, bw, h, bw * 0.25);
        } else {
            cairo_move_to(cr, cx - sz * 0.2, cy - h / 2);
            cairo_line_to(cr, cx + sz * 0.3, cy);
            cairo_line_to(cr, cx - sz * 0.2, cy + h / 2);
            cairo_close_path(cr);
        }
        cairo_fill(cr);
        return;
    }
    double dir = which == 0 ? -1 : 1, tw = sz * 0.26;
    for (int i = 0; i < 2; i++) {
        double bx = cx + dir * (i == 0 ? -tw * 0.5 : tw * 0.5);
        cairo_move_to(cr, bx - dir * tw / 2, cy - h * 0.4);
        cairo_line_to(cr, bx + dir * tw / 2, cy);
        cairo_line_to(cr, bx - dir * tw / 2, cy + h * 0.4);
        cairo_close_path(cr);
    }
    cairo_rectangle(cr, cx + dir * (tw + sz * 0.02) - (dir > 0 ? 0 : sz * 0.07), cy - h * 0.4, sz * 0.07, h * 0.8);
    cairo_fill(cr);
}

// ------------------------------------------------------------------------------------------ background
static uint8_t clamp8(float v) { return v <= 0 ? 0 : v >= 255 ? 255 : (uint8_t)(v + 0.5f); }

cairo_surface_t *ui_render_background(const struct config *cfg, const struct image *wall, int pw, int ph, bool blur) {
    bool glass = cfg->style == STYLE_GLASS;
    int div = blur ? (glass ? 4 : 2) : 1;
    int w = (pw + div - 1) / div, h = (ph + div - 1) / div;
    cairo_surface_t *s = new_surface(w, h);
    cairo_t *cr = cairo_create(s);
    const struct palette *p = &cfg->pal;
    bool have_wall = cfg->bg != BG_MOTIF && wall && wall->rgba && wall->w > 0;
    if (have_wall) {
        // straight RGBA -> premultiplied ARGB32 cairo surface
        cairo_surface_t *src = new_surface(wall->w, wall->h);
        cairo_surface_flush(src);
        uint8_t *d = cairo_image_surface_get_data(src);
        int st = cairo_image_surface_get_stride(src);
        for (int y = 0; y < wall->h; y++) {
            uint32_t *row = (uint32_t *)(d + (size_t)y * st);
            const uint8_t *in = wall->rgba + (size_t)y * wall->w * 4;
            for (int x = 0; x < wall->w; x++) {
                unsigned a = in[x * 4 + 3];
                unsigned r = in[x * 4] * a / 255, g = in[x * 4 + 1] * a / 255, b = in[x * 4 + 2] * a / 255;
                row[x] = (a << 24) | (r << 16) | (g << 8) | b;
            }
        }
        cairo_surface_mark_dirty(src);
        double sc = fmax((double)w / wall->w, (double)h / wall->h);  // cover
        cairo_set_source_rgb(cr, 0, 0, 0);
        cairo_paint(cr);
        cairo_translate(cr, (w - wall->w * sc) / 2, (h - wall->h * sc) / 2);
        cairo_scale(cr, sc, sc);
        cairo_set_source_surface(cr, src, 0, 0);
        // the decoder already shrank it to about this size: a bilinear cover-fit is enough (and fast)
        cairo_pattern_set_filter(cairo_get_source(cr), sc < 0.75 ? CAIRO_FILTER_GOOD : CAIRO_FILTER_BILINEAR);
        cairo_paint(cr);
        cairo_identity_matrix(cr);
        cairo_surface_destroy(src);
    } else {
        // no wallpaper: deep palette gradient with a soft accent glow
        cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, h);
        cairo_pattern_add_color_stop_rgb(g, 0, p->surface.r, p->surface.g, p->surface.b);
        cairo_pattern_add_color_stop_rgb(g, 1, p->bg.r, p->bg.g, p->bg.b);
        cairo_set_source(cr, g);
        cairo_paint(cr);
        cairo_pattern_destroy(g);
        cairo_pattern_t *rg = cairo_pattern_create_radial(w * 0.5, h * 0.42, 0, w * 0.5, h * 0.42, fmax(w, h) * 0.55);
        cairo_pattern_add_color_stop_rgba(rg, 0, p->accent.r, p->accent.g, p->accent.b, 0.22);
        cairo_pattern_add_color_stop_rgba(rg, 0.5, p->accent2.r, p->accent2.g, p->accent2.b, 0.08);
        cairo_pattern_add_color_stop_rgba(rg, 1, 0, 0, 0, 0);
        cairo_set_source(cr, rg);
        cairo_paint(cr);
        cairo_pattern_destroy(rg);
    }
    if (cfg->bg == BG_MOTIF) {
        cairo_save(cr);
        cairo_translate(cr, w / 2.0, h / 2.0);
        cairo_scale(cr, h / 3.0, h / 3.0);
        cairo_set_source_rgba(cr, p->accent.r, p->accent.g, p->accent.b, 0.30);
        for (int i = 1; i <= 4; i++) {
            double r = 0.43 + i * 0.19;
            switch (cfg->motif) {
            case MOTIF_RING: cairo_arc(cr, 0, 0, r, 0, 2 * M_PI); break;
            case MOTIF_GRID: cairo_rectangle(cr, -r, -r * 0.64, 2 * r, r * 1.28); break;
            case MOTIF_FLAME:
                cairo_move_to(cr, 0, -r);
                cairo_curve_to(cr, -r, 0.2 * r, -0.6 * r, 0.8 * r, 0, 0.8 * r);
                cairo_curve_to(cr, 0.6 * r, 0.8 * r, r, 0.2 * r, 0, -r);
                break;
            case MOTIF_BLOSSOM:
                for (int n = 0; n < 180; n++) {
                    double a = n * M_PI / 90;
                    double petal = (1.0 + cos(5 * a)) * 0.5;
                    double d = r * (0.52 + 0.54 * petal - 0.11 * pow(petal, 20));
                    if (n == 0) cairo_move_to(cr, 0, -d);
                    else cairo_line_to(cr, sin(a) * d, -cos(a) * d);
                }
                cairo_close_path(cr);
                break;
            case MOTIF_ECLIPSE: // a black sun: the last pass is its edge, the ones before it the crown
                if (i == 4) {
                    cairo_arc(cr, 0, 0, 0.62, 0, 2 * M_PI);
                    cairo_set_source_rgba(cr, 0, 0, 0, 0.88);
                    cairo_fill_preserve(cr);
                    cairo_set_source_rgba(cr, p->accent.r, p->accent.g, p->accent.b, 0.42);
                    break;
                }
                for (int n = i; n < 96; n += 3) {
                    double a = n * M_PI / 48, wing = fabs(sin(a)), d = 0.70 + (0.10 + 0.52 * wing * wing) * (0.55 + 0.45 * sin(n * 2.4));
                    cairo_move_to(cr, sin(a) * 0.65, -cos(a) * 0.65);
                    cairo_curve_to(cr, sin(a) * d, -cos(a) * d, sin(a) * d * 1.1, -cos(a) * d * 0.96, sin(a) * d * 1.3, -cos(a) * d * 1.05);
                }
                break;
            case MOTIF_MOTH:
                // each half: a fore wing, a hind wing with its tail, and next to nothing between the two halves
                for (int n = 0; n < 360; n++) {
                    double t = n * M_PI / 180, x = sin(t), y = cos(t), a = atan2(y, fabs(x)), k = (a + 1.12) / 0.13;
                    double fore = 1.06 * pow(fmax(cos((a - 0.46) * 1.75), 0), 0.62), hind = 0.66 * pow(fmax(cos((a + 0.72) * 1.8), 0), 0.6) + 0.36 * exp(-k * k);
                    double d = r * fmax(fmax(fore, hind), 0.13);
                    if (n == 0) cairo_move_to(cr, x * d, -y * d);
                    else cairo_line_to(cr, x * d, -y * d);
                }
                cairo_close_path(cr);
                for (int side = -1; side <= 1; side += 2) {
                    cairo_move_to(cr, side * 0.03 * r, -0.14 * r);
                    cairo_curve_to(cr, side * 0.08 * r, -0.36 * r, side * 0.22 * r, -0.52 * r, side * 0.36 * r, -0.60 * r);
                }
                break;
            case MOTIF_STAR:
                cairo_move_to(cr, 0, -r);
                for (int n = 1; n < 10; n++) {
                    double a = n * M_PI / 5, d = n % 2 ? r * 0.42 : r;
                    cairo_line_to(cr, sin(a) * d, -cos(a) * d);
                }
                cairo_close_path(cr);
                break;
            }
            cairo_set_line_width(cr, i == 4 ? 0.025 : 0.009);
            cairo_stroke(cr);
        }
        cairo_restore(cr);
    }
    cairo_destroy(cr);
    if (have_wall && cfg->bg_blur > 0) {
        double radius = glass ? w / 120.0 + 4 : w / 640.0 + 1;
        int pixels = (int)(radius * cfg->bg_blur * (blur ? 1 : 2));
        if (pixels > 0) box_blur(s, pixels);
    }
    // dim + gentle vignette (+ a touch of saturation for glass), in place
    cairo_surface_flush(s);
    uint8_t *d = cairo_image_surface_get_data(s);
    int st = cairo_image_surface_get_stride(s);
    float dim = have_wall ? cfg->bg_dim : (glass ? 0.84f : 0.90f);
    for (int y = 0; y < h; y++) {
        uint32_t *row = (uint32_t *)(d + (size_t)y * st);
        float vy = (y + 0.5f) / h - 0.5f;
        for (int x = 0; x < w; x++) {
            float vx = (x + 0.5f) / w - 0.5f;
            float v = 1.f - (glass ? 0.5f : 0.38f) * (vx * vx + vy * vy * 1.3f);
            uint32_t px = row[x];
            float r = (px >> 16 & 255), g = (px >> 8 & 255), b = (px & 255);
            if (glass) {
                float l = 0.299f * r + 0.587f * g + 0.114f * b;
                r = l + (r - l) * 1.18f;
                g = l + (g - l) * 1.18f;
                b = l + (b - l) * 1.18f;
            }
            float k = dim * v;
            row[x] = 0xff000000u | (uint32_t)clamp8(r * k) << 16 | (uint32_t)clamp8(g * k) << 8 | clamp8(b * k);
        }
    }
    cairo_surface_mark_dirty(s);
    return s;
}

// Fontconfig + Pango cost ~15 ms on first use: pay it before the lock is requested, not mid-animation.
void ui_prewarm(const struct config *cfg) {
    struct textstyle ts = {cfg->font, PANGO_WEIGHT_LIGHT, 40, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, 0, 0};
    int w, h;
    cairo_surface_t *s = text_surface(&ts, "01:23 slide to unlock", &w, &h);
    cairo_surface_destroy(s);
}

// ------------------------------------------------------------------------------------------ gems
void ui_gem_geometry(const struct layout *lay, const struct config *cfg, float *x0, float *step, float *radius) {
    float u = lay->u * lay->s;
    bool gems = cfg->dots != DOTS_DOTS;
    *step = (gems ? 27.f : 21.f) * u;
    *radius = (cfg->dots == DOTS_DIAMONDS ? 10.2f : gems ? 9.6f : 6.6f) * u;
    *x0 = lay->field[0] + 26.f * u;
}

int ui_gem_slots(const struct layout *lay, const struct config *cfg) {
    float x0, step, rad;
    ui_gem_geometry(lay, cfg, &x0, &step, &rad);
    float u = lay->u * lay->s;
    int n = (int)((lay->field[2] - 52.f * u) / step) + 1;
    return n < 1 ? 1 : n > GEM_MAX ? GEM_MAX : n;
}

static void gem_path(cairo_t *cr, int shape, double cx, double cy, double r) {
    cairo_new_path(cr);
    if (shape == GEM_HEX) {
        for (int i = 0; i < 6; i++) {
            double a = -M_PI / 2 + i * M_PI / 3;
            if (i == 0) cairo_move_to(cr, cx + r * cos(a), cy + r * sin(a));
            else cairo_line_to(cr, cx + r * cos(a), cy + r * sin(a));
        }
        cairo_close_path(cr);
    } else if (shape == GEM_DIAMOND) {
        cairo_move_to(cr, cx, cy - r * 1.14);
        cairo_line_to(cr, cx + r * 0.78, cy);
        cairo_line_to(cr, cx, cy + r * 1.14);
        cairo_line_to(cr, cx - r * 0.78, cy);
        cairo_close_path(cr);
    } else cairo_arc(cr, cx, cy, r * 0.82, 0, 2 * M_PI);
}

// The GPU-free path: the glyphs at rest (no springs, no glow), same positions and colors.
void ui_paint_gems_static(cairo_t *cr, const struct locker *L, const struct layout *lay, float dx, float dy, float alpha) {
    const struct gemrow *r = &L->ui.gems;
    const struct config *cfg = &L->cfg;
    float x0, step, rad;
    ui_gem_geometry(lay, cfg, &x0, &step, &rad);
    int shape = cfg->dots == DOTS_DOTS ? GEM_DOT : cfg->dots == DOTS_DIAMONDS ? GEM_DIAMOND : GEM_HEX;
    double cy = lay->field[1] + lay->field[3] / 2 + dy;
    for (int i = 0; i < r->n; i++) {
        double cx = x0 + i * step + dx;
        gem_path(cr, shape, cx, cy, rad);
        if (shape == GEM_DOT) cairo_set_source_rgba(cr, 0.13, 0.13, 0.15, alpha);
        else {
            const rgba *c = &cfg->pal.rainbow[r->g[i].color % (cfg->pal.n_rainbow > 0 ? cfg->pal.n_rainbow : 1)];
            cairo_set_source_rgba(cr, c->r, c->g, c->b, alpha);
        }
        cairo_fill_preserve(cr);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.35 * alpha);
        cairo_set_line_width(cr, fmax(1, lay->u * lay->s));
        cairo_stroke(cr);
    }
}

// The GPU-free neon slider/field: chamfered dark glass, rainbow edge, handle with chevrons. No effects.
static void chamfer_path(cairo_t *cr, double x, double y, double w, double h, double c) {
    cairo_new_path(cr);
    cairo_move_to(cr, x + c, y);
    cairo_line_to(cr, x + w - c, y);
    cairo_line_to(cr, x + w, y + c);
    cairo_line_to(cr, x + w, y + h - c);
    cairo_line_to(cr, x + w - c, y + h);
    cairo_line_to(cr, x + c, y + h);
    cairo_line_to(cr, x, y + h - c);
    cairo_line_to(cr, x, y + c);
    cairo_close_path(cr);
}

void ui_paint_neon_static(cairo_t *cr, const struct locker *L, const struct layout *ly, int mode, float knob_px, float dx, float dy, float alpha) {
    const struct palette *pal = &L->cfg.pal;
    float u = ly->u * ly->s;
    double x = ly->track[0] + dx, y = ly->track[1] + dy, w = ly->track[2], h = ly->track[3];
    chamfer_path(cr, x, y, w, h, h * 0.30);
    cairo_set_source_rgba(cr, 0.03, 0.035, 0.05, 0.76 * alpha);
    cairo_fill_preserve(cr);
    cairo_pattern_t *g = cairo_pattern_create_linear(x, 0, x + w, 0);
    int n = pal->n_rainbow > 1 ? pal->n_rainbow : 1;
    for (int i = 0; i < n; i++) cairo_pattern_add_color_stop_rgba(g, n > 1 ? (double)i / (n - 1) : 0, pal->rainbow[i].r, pal->rainbow[i].g, pal->rainbow[i].b, alpha);
    cairo_set_source(cr, g);
    cairo_set_line_width(cr, fmax(1, 1.5 * u));
    cairo_stroke(cr);
    cairo_pattern_destroy(g);
    if (mode != 0) return;
    double kx = ly->knob[0] + knob_px + dx, ky = ly->knob[1] + dy, kw = ly->knob[2], kh = ly->knob[3];
    chamfer_path(cr, kx, ky, kw, kh, kh * 0.30);
    cairo_set_source_rgba(cr, 0.16, 0.17, 0.21, 0.94 * alpha);
    cairo_fill_preserve(cr);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.75 * alpha);
    cairo_set_line_width(cr, fmax(1, 1.3 * u));
    cairo_stroke(cr);
    cairo_set_line_width(cr, fmax(1, 0.07 * kh));
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    for (int i = 0; i < 2; i++) {
        double cx = kx + kw / 2 + (-0.11 + 0.21 * i) * kh, cy = ky + kh / 2;
        cairo_move_to(cr, cx - 0.09 * kh, cy - 0.17 * kh);
        cairo_line_to(cr, cx + 0.05 * kh, cy);
        cairo_line_to(cr, cx - 0.09 * kh, cy + 0.17 * kh);
    }
    cairo_stroke(cr);
}

// ------------------------------------------------------------------------------------------ sprites
void ui_free_sprites(struct output_sprites *sp) {
    for (int i = 0; i < SPR_COUNT; i++) sprite_clear(&sp->s[i]);
}

static cairo_t *sprite_canvas(struct sprite *sp, int w, int h, float x, float y) {
    cairo_surface_t *s = new_surface(w, h);
    sprite_set(sp, s, x, y);
    return cairo_create(s);
}

// ------------------------------------------------------------------------------------------ house geometry
// Peace Out's language for the small parts (HOUSE-STYLE: the brand exemplar): chamfered smoked glass with a
// neon edge and a soft glow, crisp vector glyphs, numerals in the clock's family, labels in the date line's
// treatment. The iOS 6 bars (bands = classic) keep their own rounded parts.
static bool has_word_ci(const char *hay, const char *needle);

static bool upper_labels(const struct config *c, const struct layout *ly) { return ly->hud && c->label_case == CASE_UPPER; }

// the date line's treatment: the UI family, medium, spaced caps (or as written, barely tracked)
static struct textstyle label_style(const struct config *c, const struct layout *ly, float px, rgba col) {
    return (struct textstyle){c->font, PANGO_WEIGHT_MEDIUM, px, col, 0, RGBA(0, 0, 0, 0), 0, upper_labels(c, ly) ? 0.22 : 0.03, 0};
}
static char *label_text(const struct config *c, const struct layout *ly, const char *s) {
    return upper_labels(c, ly) ? g_utf8_strup(s, -1) : g_strdup(s);
}
// small numerals (battery percent, counts) in the clock's family
static struct textstyle numeral_style(const struct config *c, float px, rgba col) {
    bool mono = has_word_ci(c->font_clock, "mono");
    return (struct textstyle){c->font_clock, mono ? PANGO_WEIGHT_NORMAL : PANGO_WEIGHT_MEDIUM, px, col, 0, RGBA(0, 0, 0, 0), 0, 0.02, 0};
}
// any text fits `room` px: shrink down to 72 %, then end it with an ellipsis
static void fit_style(struct textstyle *ts, const char *text, float room) {
    int tw, th;
    cairo_surface_t *probe = text_surface(ts, text, &tw, &th);
    cairo_surface_destroy(probe);
    if (room > 0 && tw > room) {
        ts->px *= fmaxf(0.72f, room / tw);
        ts->max_w = (int)room;
    }
}

// a polygon with cut corners (top-left, top-right, bottom-right, bottom-left; 0 = square)
static void cut_path(cairo_t *cr, double x, double y, double w, double h, double tl, double tr, double br, double bl) {
    cairo_new_sub_path(cr);
    cairo_move_to(cr, x + tl, y);
    cairo_line_to(cr, x + w - tr, y);
    cairo_line_to(cr, x + w, y + tr);
    cairo_line_to(cr, x + w, y + h - br);
    cairo_line_to(cr, x + w - br, y + h);
    cairo_line_to(cr, x + bl, y + h);
    cairo_line_to(cr, x, y + h - bl);
    cairo_line_to(cr, x, y + tl);
    cairo_close_path(cr);
}

static void set_edge(cairo_t *cr, double x0, double x1, rgba e0, rgba e1, float a) {
    cairo_pattern_t *g = cairo_pattern_create_linear(x0, 0, x1, 0);
    cairo_pattern_add_color_stop_rgba(g, 0, e0.r, e0.g, e0.b, a);
    cairo_pattern_add_color_stop_rgba(g, 1, e1.r, e1.g, e1.b, a);
    cairo_set_source(cr, g);
    cairo_pattern_destroy(g);
}

// Smoked glass with a neon edge (gradient e0 -> e1) and its glow. The canvas needs ~4u of room around the
// panel for the glow. cut = {tl, tr, br, bl}.
static void glass_panel(cairo_t *cr, double x, double y, double w, double h, const double cut[4], rgba e0, rgba e1, float edge_a,
                        float glow_a, double u, float fill_a) {
    cairo_surface_t *tgt = cairo_get_target(cr);
    if (glow_a > 0) {
        cairo_surface_t *gs = new_surface(cairo_image_surface_get_width(tgt), cairo_image_surface_get_height(tgt));
        cairo_t *c2 = cairo_create(gs);
        cut_path(c2, x, y, w, h, cut[0], cut[1], cut[2], cut[3]);
        set_edge(c2, x, x + w, e0, e1, 1);
        cairo_set_line_width(c2, 3 * u);
        cairo_stroke(c2);
        cairo_destroy(c2);
        box_blur(gs, (int)fmax(2, 4.5 * u));
        cairo_set_source_surface(cr, gs, 0, 0);
        cairo_paint_with_alpha(cr, glow_a);
        cairo_surface_destroy(gs);
    }
    cut_path(cr, x, y, w, h, cut[0], cut[1], cut[2], cut[3]);
    cairo_pattern_t *f = cairo_pattern_create_linear(0, y, 0, y + h);
    cairo_pattern_add_color_stop_rgba(f, 0, 0.075, 0.085, 0.115, fill_a);
    cairo_pattern_add_color_stop_rgba(f, 1, 0.018, 0.020, 0.032, fminf(1, fill_a + 0.08f));
    cairo_set_source(cr, f);
    cairo_fill_preserve(cr);
    cairo_pattern_destroy(f);
    set_edge(cr, x, x + w, e0, e1, edge_a);
    cairo_set_line_width(cr, fmax(1, 1.15 * u));
    cairo_stroke(cr);
    // a hairline of light just inside the top edge (the glass has a bevel)
    cairo_move_to(cr, x + cut[0] + 2 * u, y + 1.8 * u);
    cairo_line_to(cr, x + w - cut[1] - 2 * u, y + 1.8 * u);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.09);
    cairo_set_line_width(cr, fmax(1, 0.8 * u));
    cairo_stroke(cr);
}

// crisp glyphs ------------------------------------------------------------------------------------------
static void glyph_bell(cairo_t *cr, double cx, double cy, double sz, rgba c) {   // faceted, like Fit's glyphs
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_new_path(cr);
    double w = sz * 0.66, top = cy - sz * 0.40, sh = cy + sz * 0.16, bot = cy + sz * 0.26;
    cairo_move_to(cr, cx - sz * 0.08, top);
    cairo_line_to(cr, cx + sz * 0.08, top);
    cairo_line_to(cr, cx + w * 0.36, top + sz * 0.14);
    cairo_line_to(cr, cx + w * 0.40, sh);
    cairo_line_to(cr, cx + w * 0.56, bot);
    cairo_line_to(cr, cx - w * 0.56, bot);
    cairo_line_to(cr, cx - w * 0.40, sh);
    cairo_line_to(cr, cx - w * 0.36, top + sz * 0.14);
    cairo_close_path(cr);
    cairo_fill(cr);
    cairo_move_to(cr, cx - sz * 0.11, bot + sz * 0.07);
    cairo_line_to(cr, cx + sz * 0.11, bot + sz * 0.07);
    cairo_line_to(cr, cx + sz * 0.06, bot + sz * 0.15);
    cairo_line_to(cr, cx - sz * 0.06, bot + sz * 0.15);
    cairo_close_path(cr);
    cairo_fill(cr);
}

// the battery: a chamfered cell, the level as a bar, a bolt while charging
static void glyph_battery(cairo_t *cr, double x, double cy, double sz, float pct, bool charging, rgba c, rgba fill) {
    double w = sz * 1.70, h = sz * 0.84, lw = fmax(1, sz * 0.085), ct = h * 0.24;
    cairo_set_line_width(cr, lw);
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cut_path(cr, x + lw / 2, cy - h / 2, w, h, ct, ct, ct, ct);
    cairo_stroke(cr);
    double nx = x + w + lw * 1.1, nh = h * 0.40;
    cut_path(cr, nx, cy - nh / 2, lw * 1.7, nh, 0, lw * 0.8, lw * 0.8, 0);
    cairo_fill(cr);
    double in = lw * 1.9, iw = w - 2 * in + lw / 2, ih = h - 2 * in, it = fmax(0, ct - in * 0.6);
    double fw = iw * clampf(pct / 100.f, 0.04f, 1.f);
    cut_path(cr, x + in, cy - ih / 2, fw, ih, it, fw >= iw - it ? it : 0, fw >= iw - it ? it : 0, it);
    cairo_set_source_rgba(cr, fill.r, fill.g, fill.b, fill.a);
    cairo_fill(cr);
    if (charging) {
        double bx = x + w / 2 + lw / 2, s = h * 0.98;
        cairo_new_path(cr);
        cairo_move_to(cr, bx + s * 0.12, cy - s * 0.56);
        cairo_line_to(cr, bx - s * 0.30, cy + s * 0.06);
        cairo_line_to(cr, bx - s * 0.02, cy + s * 0.06);
        cairo_line_to(cr, bx - s * 0.12, cy + s * 0.56);
        cairo_line_to(cr, bx + s * 0.30, cy - s * 0.06);
        cairo_line_to(cr, bx + s * 0.02, cy - s * 0.06);
        cairo_close_path(cr);
        cairo_set_source_rgba(cr, 0, 0, 0, 0.6);
        cairo_set_line_width(cr, lw * 1.3);
        cairo_stroke_preserve(cr);
        cairo_set_source_rgba(cr, 1, 1, 1, 1);
        cairo_fill(cr);
    }
}

// transport: 0 previous, 1 play/pause, 2 next - sharp triangles and bars
static void glyph_transport(cairo_t *cr, int which, bool playing, double cx, double cy, double sz, rgba c) {
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_new_path(cr);
    double h = sz * 0.56;
    if (which == 1) {
        if (playing) {
            double bw = sz * 0.15, gap = sz * 0.12, ch = bw * 0.35;
            cut_path(cr, cx - gap / 2 - bw, cy - h / 2, bw, h, ch, 0, ch, 0);
            cut_path(cr, cx + gap / 2, cy - h / 2, bw, h, ch, 0, ch, 0);
        } else {
            cairo_move_to(cr, cx - sz * 0.19, cy - h / 2);
            cairo_line_to(cr, cx + sz * 0.29, cy);
            cairo_line_to(cr, cx - sz * 0.19, cy + h / 2);
            cairo_close_path(cr);
        }
        cairo_fill(cr);
        return;
    }
    double dir = which == 0 ? -1 : 1, tw = sz * 0.30, th = h * 0.80, bw = sz * 0.075;
    // one triangle and a bar: |<  >|
    cairo_move_to(cr, cx - dir * tw / 2, cy - th / 2);
    cairo_line_to(cr, cx + dir * tw / 2, cy);
    cairo_line_to(cr, cx - dir * tw / 2, cy + th / 2);
    cairo_close_path(cr);
    double bx = cx + dir * (tw / 2 + sz * 0.035) - (dir > 0 ? 0 : bw);
    cairo_rectangle(cr, bx, cy - th / 2, bw, th);
    cairo_fill(cr);
}

// caps lock: an open arrow over a bar
static void glyph_caps(cairo_t *cr, double cx, double cy, double sz, rgba c) {
    cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
    cairo_set_line_width(cr, fmax(1, sz * 0.11));
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
    cairo_new_path(cr);
    double top = cy - sz * 0.46, mid = cy + sz * 0.02;
    cairo_move_to(cr, cx, top);
    cairo_line_to(cr, cx + sz * 0.40, mid);
    cairo_line_to(cr, cx + sz * 0.18, mid);
    cairo_line_to(cr, cx + sz * 0.18, cy + sz * 0.22);
    cairo_line_to(cr, cx - sz * 0.18, cy + sz * 0.22);
    cairo_line_to(cr, cx - sz * 0.18, mid);
    cairo_line_to(cr, cx - sz * 0.40, mid);
    cairo_close_path(cr);
    cairo_stroke(cr);
    cairo_rectangle(cr, cx - sz * 0.18, cy + sz * 0.34, sz * 0.36, sz * 0.10);
    cairo_fill(cr);
}

// Keep the conventional ending steady. Other instructions keep their first-word split.
static const char *slide_prefix_end(const char *label) {
    g_autoptr(GRegex) suffix = g_regex_new("(?:^|\\s+)to\\s+unlock\\s*\\z", G_REGEX_CASELESS, 0, NULL);
    g_autoptr(GMatchInfo) match = NULL;
    if (g_regex_match(suffix, label, 0, &match)) {
        int start;
        g_match_info_fetch_pos(match, 0, &start, NULL);
        return label + start;
    }
    const char *end = label;
    while (*end && g_unichar_isspace(g_utf8_get_char(end))) end = g_utf8_next_char(end);
    if (!*end) return label;
    while (*end && !g_unichar_isspace(g_utf8_get_char(end))) end = g_utf8_next_char(end);
    return end;
}

// The original Zalgo deck supplies a hand-marked "slide" and a clean beat between tears.
static bool plain_slide(const char *prefix, char clean[6]) {
    g_autofree char *decomposed = g_utf8_normalize(prefix, -1, G_NORMALIZE_NFD);
    int n = 0;
    for (const char *p = decomposed; p && *p; p = g_utf8_next_char(p)) {
        gunichar c = g_utf8_get_char(p);
        if (g_unichar_ismark(c)) continue;
        if (n == 5 || c > 127) return false;
        clean[n++] = (char)c;
    }
    return !g_ascii_strcasecmp(clean, "slide");
}

static void build_slide_word(struct output_sprites *sp, struct textstyle ts, const char *label, float unit) {
    const char *end = slide_prefix_end(label);
    if (end == label) return;
    g_autofree char *prefix = g_strndup(label, end - label);
    char slide[6] = {0};
    bool deck_slide = plain_slide(prefix, slide);
    const char *clean = deck_slide ? slide : prefix;
    g_autofree char *line = g_strconcat(clean, end, NULL);
    struct sprite *suffix = &sp->s[SPR_SLIDE_SUFFIX];
    struct layout *ly = &sp->lay;
    float cx = ly->slider_text[0] + ly->slider_text[2] / 2;
    float cy = ly->slider_text[1] + ly->slider_text[3] / 2;
    fit_style(&ts, line, ly->slider_text[2] - 20 * unit);
    text_sprite(suffix, &ts, line, cx, cy);
    cairo_t *cr = cairo_create(suffix->surf);
    PangoLayout *pl = make_layout(cr, &ts, line);
    pango_cairo_context_set_font_options(pango_layout_get_context(pl), font_opts());
    pango_layout_context_changed(pl);
    PangoRectangle pos;
    pango_layout_index_to_pos(pl, strlen(clean), &pos);
    // Pango indexes UTF-8 bytes. Split in the separator, on the visual side of
    // the prefix (negative character widths indicate a right-to-left run).
    int cut = CLAMP(3 + PANGO_PIXELS(pos.x + pos.width / 2), 0, suffix->w);
    bool right = *end && pos.width < 0;
    int x0 = right ? cut : 0;
    int x1 = right || !*end ? suffix->w : cut;
    g_object_unref(pl);
    int pad = (int)ceilf(unit * 38);
    int left = (int)fmaxf(ly->slider_text[0], suffix->x + x0 - (right ? 0 : pad));
    int limit = (int)(ly->slider_text[0] + ly->slider_text[2]);
    int w = MIN(limit, (int)suffix->x + x1 + (right || !*end ? pad : 0)) - left;
    int h = (int)ceilf(47 * unit);
    int top = (int)roundf(cy - h / 2.f + 3 * unit);
    if (w <= 0 || x1 <= x0) { cairo_destroy(cr); return; }
    cairo_t *mask = sprite_canvas(&sp->s[SPR_WORD_CLEAN], w, h, left, top);
    cairo_set_source_surface(mask, suffix->surf, suffix->x - left, suffix->y - top);
    cairo_paint(mask);
    cairo_destroy(mask);
    cairo_set_operator(cr, CAIRO_OPERATOR_CLEAR);
    cairo_rectangle(cr, x0, 0, x1 - x0, suffix->h);
    cairo_fill(cr);
    cairo_destroy(cr);

    if (!deck_slide) return;  // tear the original shaped glyphs, preserving custom scripts and accents
    if (!strcmp(clean, prefix)) {
        const char *deck_word = "ṣ͕̆ḹ̷̛͉͕̈͂͆͊ị̸͇͉͂͊͗ͭͯḑ̷͉͖̂̃ͣͭẻ";
        g_free(prefix);
        prefix = g_ascii_islower(clean[0]) ? g_strdup(deck_word) : g_utf8_strup(deck_word, -1);
    }
    mask = sprite_canvas(&sp->s[SPR_WORD_MARKED], w, h, left, top);
    ts.family = "Inter";
    pl = make_layout(mask, &ts, prefix);
    PangoRectangle ink;
    pango_layout_get_pixel_extents(pl, &ink, NULL);
    if (!pango_layout_get_unknown_glyphs_count(pl)) {
        cairo_move_to(mask, suffix->x - left + 2 - ink.x, (h - ink.height) / 2. - ink.y);
        cairo_set_source_rgba(mask, 1, 1, 1, 1);
        pango_cairo_show_layout(mask, pl);
    } else {
        sprite_clear(&sp->s[SPR_WORD_CLEAN]);  // keep the ordinary label on systems missing the font
    }
    g_object_unref(pl);
    cairo_destroy(mask);
}

static void build_static(struct locker *L, struct output *o, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    struct layout *ly = &sp->lay;
    bool glass = cfg->style == STYLE_GLASS;
    float u = ly->u * ly->s;  // UI unit in pixels
    for (int i = 0; i < SPR_COUNT; i++) sprite_clear(&sp->s[i]);
    if (sp->clock_only) return;
    if (cfg->bands == BANDS_CLASSIC) {
        int mx, my;   // CRT curvature: the bars run on past the frame so the curved picture keeps them
        crt_overscan(cfg, o->pw, o->ph, &mx, &my);
        float th = ceilf(ly->top_band[3]), bh = ceilf(ly->bot_band[3]);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_TOP_BAND], (int)ly->top_band[2] + 2 * mx, (int)th + my, -mx, -my);
        cairo_translate(cr, mx, my);
        draw_band(cr, ly->top_band[2], th, true, u, mx, my);
        cairo_destroy(cr);
        cr = sprite_canvas(&sp->s[SPR_BOT_BAND], (int)ly->bot_band[2] + 2 * mx, (int)bh + my, -mx, floorf(ly->bot_band[1]));
        cairo_translate(cr, mx, 0);
        draw_band(cr, ly->bot_band[2], bh, false, u, mx, my);
        cairo_destroy(cr);
    }
    bool neon = cfg->slider == SLIDER_NEON;
    cairo_t *cr;
    if (!neon) {  // the classic knob, track and white field are sprites; neon is drawn live by FS_SLIDER
        float r = (glass ? ly->track[3] / 2 : 12 * u);
        cr = sprite_canvas(&sp->s[SPR_TRACK], (int)ceilf(ly->track[2]), (int)ceilf(ly->track[3]), roundf(ly->track[0]), roundf(ly->track[1]));
        draw_track(cr, ceilf(ly->track[2]), ceilf(ly->track[3]), r, u, glass);
        cairo_destroy(cr);
        cr = sprite_canvas(&sp->s[SPR_KNOB], (int)ceilf(ly->knob[2]), (int)ceilf(ly->knob[3]), roundf(ly->knob[0]), roundf(ly->knob[1]));
        draw_knob(cr, ceilf(ly->knob[2]), ceilf(ly->knob[3]), 9 * u, u, glass);
        cairo_destroy(cr);
        cr = sprite_canvas(&sp->s[SPR_FIELD], (int)ceilf(ly->field[2]), (int)ceilf(ly->field[3]), roundf(ly->field[0]), roundf(ly->field[1]));
        draw_field(cr, ceilf(ly->field[2]), ceilf(ly->field[3]), 12 * u, u, glass, cfg->pal.accent, cfg->dots != DOTS_DOTS);
        cairo_destroy(cr);
    }
    // slider text as a white mask; the shader colors it and runs the shimmer/sweep through it. On the HUD
    // it wears the date line's treatment (family, weight, spaced caps); the iOS 6 bars keep their own.
    const char *label = cfg->label[0] ? cfg->label : "slide to unlock";
    struct textstyle ts;
    char *lt;
    if (ly->hud) {
        ts = label_style(cfg, ly, 16 * u, RGBA(1, 1, 1, 1));
        lt = label_text(cfg, ly, label);
    } else {
        char fam[160];
        snprintf(fam, sizeof fam, neon ? "Inter, %s" : "%s", cfg->font);
        ts = (struct textstyle){g_strdup(fam), PANGO_WEIGHT_NORMAL, (neon ? 22 : 25) * u, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, neon ? 0.06 : 0.01, 0};
        lt = g_strdup(label);
    }
    if (cfg->slide_zalgo && !cfg->less_motion && L->use_gl && !cfg->no_anim && cfg->style != STYLE_PLAIN)
        build_slide_word(sp, ts, lt, u);
    fit_style(&ts, lt, ly->slider_text[2] - 20 * u);   // any text fits: shrink down to 72 %, then an ellipsis
    text_sprite(&sp->s[SPR_SLIDER_TEXT], &ts, lt, ly->slider_text[0] + ly->slider_text[2] / 2, ly->slider_text[1] + ly->slider_text[3] / 2);
    if (!ly->hud) g_free((char *)ts.family);
    g_free(lt);
    // the subtext under the password field
    const char *sub = cfg->text[TX_SUBTEXT];
    if (sub[0] && ly->hud) {
        struct textstyle hs = label_style(cfg, ly, 11.5f * u, RGBA(1, 1, 1, 0.52f));
        char *st = label_text(cfg, ly, sub);
        fit_style(&hs, st, ly->hint[2] + 120 * u);
        text_sprite(&sp->s[SPR_HINT], &hs, st, ly->hint[0] + ly->hint[2] / 2, ly->hint[1] + ly->hint[3] / 2);
        g_free(st);
    } else if (sub[0]) {
        struct textstyle hs = {cfg->font, PANGO_WEIGHT_NORMAL, 13.5 * u, RGBA(1, 1, 1, 0.55), glass ? 1 * u : -1 * u, RGBA(0, 0, 0, 0.5), glass ? 2 * u : 0, 0.02, 0};
        fit_style(&hs, sub, ly->hint[2] + 120 * u);
        text_sprite(&sp->s[SPR_HINT], &hs, sub, ly->hint[0] + ly->hint[2] / 2, ly->hint[1] + ly->hint[3] / 2);
    }
    // the success line: drawn over the desktop as it comes back (the reveal). White-hot with the deck's glow,
    // on a soft dark aura so it reads over a white page as well as a dark wallpaper.
    if (cfg->text[TX_SUCCESS][0]) {
        rgba ac = cfg->pal.accent;
        struct textstyle ss = {cfg->font, PANGO_WEIGHT_MEDIUM, 30 * u, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, 0.02, 0};
        fit_style(&ss, cfg->text[TX_SUCCESS], ly->lw * ly->s * 0.86f);
        int bw, bh;
        cairo_surface_t *core = text_surface(&ss, cfg->text[TX_SUCCESS], &bw, &bh);
        int tw = cairo_image_surface_get_width(core), th = cairo_image_surface_get_height(core);
        int pad = (int)ceilf(34 * u), w = tw + 2 * pad, h = th + 2 * pad;
        cairo_t *cr2 = sprite_canvas(&sp->s[SPR_SUCCESS], w, h, roundf(ly->pw / 2.f - w / 2.f), roundf(ly->ph / 2.f - 30 * u - h / 2.f));
        // the aura: the text dilated (stamped around two rings), blurred, in near-black
        cairo_surface_t *aura = new_surface(w, h);
        cairo_t *ca = cairo_create(aura);
        for (int ring = 1; ring <= 3; ring++)
            for (int k = 0; k < 16; k++) {
                double an = k * M_PI / 8 + ring * 0.2, r = ring * 4.5 * u;
                cairo_set_source_surface(ca, core, pad + r * cos(an), pad + r * sin(an));
                cairo_paint(ca);
            }
        cairo_destroy(ca);
        box_blur(aura, (int)ceilf(7 * u));
        cairo_surface_t *dark = new_surface(w, h);
        ca = cairo_create(dark);
        cairo_set_source_rgba(ca, 0.01, 0.012, 0.02, 1);
        cairo_mask_surface(ca, aura, 0, 0);
        cairo_destroy(ca);
        cairo_set_source_surface(cr2, dark, 0, 0);
        cairo_paint_with_alpha(cr2, 0.72);
        // the glow: the text, blurred a little, in the accent
        cairo_surface_t *glow = new_surface(w, h);
        ca = cairo_create(glow);
        cairo_set_source_rgba(ca, ac.r, ac.g, ac.b, 1);
        cairo_mask_surface(ca, core, pad, pad);
        cairo_destroy(ca);
        box_blur(glow, (int)ceilf(4 * u));
        cairo_set_source_surface(cr2, glow, 0, 0);
        cairo_paint_with_alpha(cr2, 0.95);
        cairo_set_source_surface(cr2, core, pad, pad);
        cairo_paint(cr2);
        cairo_destroy(cr2);
        cairo_surface_destroy(aura);
        cairo_surface_destroy(dark);
        cairo_surface_destroy(glow);
        cairo_surface_destroy(core);
    }
    if (L->preview && !L->follow) {  // never mistaken for the real lock screen
        struct textstyle bs = {cfg->font, PANGO_WEIGHT_BOLD, 11 * u, RGBA(0.02, 0.03, 0.05, 1), 0, RGBA(0, 0, 0, 0), 0, 0.12, 0};
        int bw, bh;
        char btxt[160] = "PREVIEW - NOTHING IS LOCKED";
        if (L->tour && cfg->bg == BG_SCENE) {
            char *up = g_utf8_strup(cfg->bg_scene, -1);
            snprintf(btxt, sizeof btxt, "PREVIEW - NOTHING IS LOCKED  \u00b7  TOUR: %s  \u00b7  \u2190 \u2192", up);
            g_free(up);
        }
        cairo_surface_t *t = text_surface(&bs, btxt, &bw, &bh);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        cairo_t *cb = sprite_canvas(&sp->s[SPR_BANNER], tw + (int)(24 * u), th + (int)(8 * u), roundf(10 * u), roundf(ly->ph - th - 18 * u));
        rrect(cb, 0, 0, tw + 24 * u, th + 8 * u, 6 * u);
        cairo_set_source_rgba(cb, cfg->pal.accent.r, cfg->pal.accent.g, cfg->pal.accent.b, 0.92);
        cairo_fill(cb);
        cairo_set_source_surface(cb, t, 12 * u, 4 * u);
        cairo_paint(cb);
        cairo_destroy(cb);
        cairo_surface_destroy(t);
    }
#ifdef BOUNCER_TEST_BUILD
    struct textstyle bs = {cfg->font, PANGO_WEIGHT_BOLD, 11 * u, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, 0.04, 0};
    int bw, bh;
    cairo_surface_t *t = text_surface(&bs, "TEST BUILD — password is hunter2 — never install", &bw, &bh);
    int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
    cr = sprite_canvas(&sp->s[SPR_BANNER], tw + (int)(24 * u), th + (int)(8 * u), roundf(10 * u), roundf(4 * u));
    rrect(cr, 0, 0, tw + 24 * u, th + 8 * u, 6 * u);
    cairo_set_source_rgba(cr, 0.85, 0.05, 0.1, 0.92);
    cairo_fill(cr);
    cairo_set_source_surface(cr, t, 12 * u, 4 * u);
    cairo_paint(cr);
    cairo_destroy(cr);
    cairo_surface_destroy(t);
#endif
}

static const char ATLAS_CHARS[] = "0123456789:#%&$@?<>/*+=X";

static bool has_word_ci(const char *hay, const char *needle) {
    size_t n = strlen(needle);
    for (const char *p = hay; *p; p++)
        if (!strncasecmp(p, needle, n)) return true;
    return false;
}

// The clock's glyphs, once per font and size: one cell per glyph (digits share the widest digit's advance:
// tabular), packed as R = sharp mask, G = tight glow, B = wide glow. Glitch glyphs ride along.
static void build_atlas(struct locker *L, struct output_sprites *sp, float size) {
    const struct config *cfg = &L->cfg;
    struct clock_atlas *a = &sp->atlas;
    if (a->ok && fabsf(a->size - size) < 0.5f && !strcmp(a->font, cfg->font_clock) && sp->s[SPR_ATLAS].surf) return;
    memset(a, 0, sizeof *a);
    snprintf(a->font, sizeof a->font, "%s", cfg->font_clock);
    a->size = size;
    bool mono = has_word_ci(cfg->font_clock, "mono");
    struct textstyle ts = {cfg->font_clock, mono ? PANGO_WEIGHT_NORMAL : PANGO_WEIGHT_LIGHT, size, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, 0, 0};
    int n = (int)strlen(ATLAS_CHARS);
    float wmax = 0, w[CLOCK_GLYPHS];
    int lh = 0;
    for (int i = 0; i < n; i++) {
        char g[2] = {ATLAS_CHARS[i], 0};
        int bw, bh;
        cairo_surface_t *t = text_surface(&ts, g, &bw, &bh);
        cairo_surface_destroy(t);
        w[i] = (float)bw;
        if (lh < bh) lh = bh;
        if (i < 10 && bw > wmax) wmax = (float)bw;
    }
    float pad = ceilf(size * 0.30f);
    float x = 0;
    for (int i = 0; i < n; i++) {
        a->ch[i] = ATLAS_CHARS[i];
        a->adv[i] = ATLAS_CHARS[i] == ':' ? w[i] * 0.9f : wmax;
        a->cell_w[i] = ceilf(a->adv[i] + 2 * pad);
        a->u0[i] = x;
        x += a->cell_w[i];
        a->u1[i] = x;
    }
    int W = (int)x, H = (int)(lh + 2 * pad);
    cairo_surface_t *sharp = new_surface(W, H);
    cairo_t *cr = cairo_create(sharp);
    for (int i = 0; i < n; i++) {
        char g[2] = {ATLAS_CHARS[i], 0};
        PangoLayout *pl = make_layout(cr, &ts, g);
        pango_cairo_context_set_font_options(pango_layout_get_context(pl), font_opts());
        pango_layout_context_changed(pl);
        PangoRectangle ink, log;
        pango_layout_get_pixel_extents(pl, &ink, &log);
        cairo_set_source_rgba(cr, 1, 1, 1, 1);
        cairo_move_to(cr, a->u0[i] + pad + (a->adv[i] - log.width) / 2.0 - log.x, pad - log.y);
        pango_cairo_show_layout(cr, pl);
        g_object_unref(pl);
    }
    cairo_destroy(cr);
    cairo_surface_flush(sharp);
    cairo_surface_t *g1 = new_surface(W, H), *g2 = new_surface(W, H);
    for (int k = 0; k < 2; k++) {
        cairo_t *c2 = cairo_create(k ? g2 : g1);
        cairo_set_source_surface(c2, sharp, 0, 0);
        cairo_paint(c2);
        cairo_destroy(c2);
        box_blur(k ? g2 : g1, (int)ceilf(size * (k ? 0.11f : 0.035f)));
    }
    cairo_surface_t *out = new_surface(W, H);
    cairo_surface_flush(out);
    cairo_surface_flush(g1);
    cairo_surface_flush(g2);
    uint8_t *d = cairo_image_surface_get_data(out), *ds = cairo_image_surface_get_data(sharp), *d1 = cairo_image_surface_get_data(g1),
            *d2 = cairo_image_surface_get_data(g2);
    int st = cairo_image_surface_get_stride(out);
    for (int y = 0; y < H; y++)
        for (int xx = 0; xx < W; xx++) {
            size_t o = (size_t)y * st + xx * 4;
            d[o + 0] = ds[o + 3];  // uploaded as RGBA: R = sharp
            d[o + 1] = d1[o + 3];  // G = tight glow
            d[o + 2] = d2[o + 3];  // B = wide glow
            d[o + 3] = 255;
        }
    cairo_surface_mark_dirty(out);
    cairo_surface_destroy(sharp);
    cairo_surface_destroy(g1);
    cairo_surface_destroy(g2);
    for (int i = 0; i < n; i++) {
        a->u0[i] /= W;
        a->u1[i] /= W;
    }
    a->n = n;
    a->cell_h = (float)H;
    a->pad = pad;
    a->ok = true;
    sprite_set(&sp->s[SPR_ATLAS], out, 0, 0);
}

int ui_atlas_index(const struct clock_atlas *a, char c) {
    for (int i = 0; i < a->n; i++)
        if (a->ch[i] == c) return i;
    return -1;
}

bool ui_clock_24h(const struct config *cfg) { return want_24h(cfg); }

static void build_clock(struct locker *L, struct output_sprites *sp, double now) {
    const struct config *cfg = &L->cfg;
    struct layout *ly = &sp->lay;
    float u = ly->u * ly->s;
    bool glass = false;  // (the old glass layout is gone: one layout per band style)
    char ts_[32], ds[96];
    time_t wall = (time_t)lk_wall(L, now);
    struct tm tm;
    localtime_r(&wall, &tm);
    clock_strings(cfg, &tm, ts_, sizeof ts_, ds, sizeof ds);
    if (cfg->clock_style != CLK_CLASSIC && (ly->hud || sp->clock_only)) {
        // neon / glitch: glyphs drawn live from the atlas (the locker picks them per frame); the date as text
        float csz = sp->clock_only ? 112 * u : (cfg->clock_center ? 128 * u : 92 * u);
        build_atlas(L, sp, csz);
        sprite_clear(&sp->s[SPR_CLOCK]);
        bool upper = cfg->label_case == CASE_UPPER;
        gchar *up = upper ? g_utf8_strup(ds, -1) : g_strdup(ds);
        struct textstyle dt = {cfg->font, PANGO_WEIGHT_MEDIUM, (sp->clock_only ? 17 : 14.5f) * u, RGBA(1, 1, 1, 0.82f), 0, RGBA(0, 0, 0, 0), 0, upper ? 0.22 : 0.03, 0};
        if (cfg->date) text_sprite(&sp->s[SPR_DATE], &dt, up, ly->date[0] + ly->date[2] / 2, ly->date[1] + ly->date[3] / 2);
        else sprite_clear(&sp->s[SPR_DATE]);
        g_free(up);
        sprite_clear(&sp->s[SPR_AMPM]);
        if (!want_24h(cfg)) {
            struct textstyle at = {cfg->font_clock, PANGO_WEIGHT_NORMAL, csz * 0.24f, RGBA(1, 1, 1, 0.85f), 0, RGBA(0, 0, 0, 0), 0, 0.1, 0};
            text_sprite(&sp->s[SPR_AMPM], &at, tm.tm_hour < 12 ? "AM" : "PM", 0, 0);
        }
        return;
    }
    sprite_clear(&sp->s[SPR_ATLAS]);
    sp->atlas.ok = false;
    float csz = sp->clock_only ? 112 * u : glass ? 118 * u : 86 * u;
    if (cfg->seconds && cfg->send == SEND_FULL) {
        size_t l = strlen(ts_);
        snprintf(ts_ + l, sizeof ts_ - l, ":%02d", tm.tm_sec);
    }
    struct textstyle ct = {cfg->font_clock, glass || sp->clock_only ? PANGO_WEIGHT_THIN : PANGO_WEIGHT_LIGHT, csz, RGBA(1, 1, 1, 1),
                           glass ? 3 * u : -1.5 * u, RGBA(0, 0, 0, glass ? 0.35 : 0.6), glass ? 9 * u : 0, glass ? -0.01 : 0.0, 0};
    text_sprite(&sp->s[SPR_CLOCK], &ct, ts_, ly->clock[0] + ly->clock[2] / 2, ly->clock[1] + ly->clock[3] / 2);
    struct textstyle dt = {cfg->font, PANGO_WEIGHT_NORMAL, (sp->clock_only ? 22 : glass ? 21 : 18) * u, RGBA(1, 1, 1, glass ? 0.92 : 0.86),
                           glass ? 1.5 * u : -1 * u, RGBA(0, 0, 0, 0.55), glass ? 4 * u : 0, 0.01, 0};
    if (cfg->date) text_sprite(&sp->s[SPR_DATE], &dt, ds, ly->date[0] + ly->date[2] / 2, ly->date[1] + ly->date[3] / 2);
    else sprite_clear(&sp->s[SPR_DATE]);
}

// ------------------------------------------------------------------------------------------ emblems
static void chamfer_poly(cairo_t *cr, double x, double y, double w, double h, double c) {
    cairo_new_sub_path(cr);
    cairo_move_to(cr, x + c, y);
    cairo_line_to(cr, x + w - c, y);
    cairo_line_to(cr, x + w, y + c);
    cairo_line_to(cr, x + w, y + h - c);
    cairo_line_to(cr, x + w - c, y + h);
    cairo_line_to(cr, x + c, y + h);
    cairo_line_to(cr, x, y + h - c);
    cairo_line_to(cr, x, y + c);
    cairo_close_path(cr);
}

static void lock_paths(cairo_t *cr, double w, double h, bool shackle) {
    if (shackle) {
        cairo_move_to(cr, 0.31 * w, 0.47 * h);
        cairo_line_to(cr, 0.31 * w, 0.25 * h);
        cairo_line_to(cr, 0.41 * w, 0.11 * h);
        cairo_line_to(cr, 0.59 * w, 0.11 * h);
        cairo_line_to(cr, 0.69 * w, 0.25 * h);
        cairo_line_to(cr, 0.69 * w, 0.47 * h);
    } else chamfer_poly(cr, 0.19 * w, 0.43 * h, 0.62 * w, 0.50 * h, 0.11 * w);
}

// The neon-glass padlock: chamfered smoked-glass body, faceted shackle, rainbow edge with a glow, a
// white-hot keyhole. Static.
static void paint_neon_lock(cairo_t *cr, double w, double h, const struct palette *pal) {
    cairo_pattern_t *rb = cairo_pattern_create_linear(0, 0, w, h);
    int n = pal->n_rainbow > 1 ? pal->n_rainbow : 1;
    for (int i = 0; i < n; i++) cairo_pattern_add_color_stop_rgb(rb, n > 1 ? (double)i / (n - 1) : 0, pal->rainbow[i].r, pal->rainbow[i].g, pal->rainbow[i].b);
    // glow: the edges blurred underneath
    cairo_surface_t *gs = new_surface((int)ceil(w), (int)ceil(h));
    cairo_t *g = cairo_create(gs);
    cairo_set_source(g, rb);
    cairo_set_line_width(g, w * 0.09);
    cairo_set_line_join(g, CAIRO_LINE_JOIN_MITER);
    lock_paths(g, w, h, true);
    cairo_stroke(g);
    lock_paths(g, w, h, false);
    cairo_stroke(g);
    cairo_destroy(g);
    box_blur(gs, (int)ceil(w * 0.07));
    cairo_set_source_surface(cr, gs, 0, 0);
    cairo_paint_with_alpha(cr, 0.95);
    cairo_surface_destroy(gs);
    // body: smoked glass
    lock_paths(cr, w, h, false);
    cairo_set_source_rgba(cr, 0.04, 0.05, 0.08, 0.82);
    cairo_fill(cr);
    // crisp neon edges
    cairo_set_source(cr, rb);
    cairo_set_line_width(cr, fmax(1.2, w * 0.052));
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
    lock_paths(cr, w, h, true);
    cairo_stroke(cr);
    lock_paths(cr, w, h, false);
    cairo_stroke(cr);
    // a thin white-hot core on the shackle
    cairo_set_source_rgba(cr, 1, 1, 1, 0.55);
    cairo_set_line_width(cr, fmax(0.6, w * 0.018));
    lock_paths(cr, w, h, true);
    cairo_stroke(cr);
    // keyhole
    double kx = 0.5 * w, ky = 0.63 * h, kr = 0.065 * w;
    cairo_new_path(cr);
    for (int i = 0; i < 6; i++) {
        double a = M_PI / 6 + i * M_PI / 3;
        if (i == 0) cairo_move_to(cr, kx + kr * cos(a), ky + kr * sin(a));
        else cairo_line_to(cr, kx + kr * cos(a), ky + kr * sin(a));
    }
    cairo_close_path(cr);
    cairo_rectangle(cr, kx - kr * 0.45, ky, kr * 0.9, 0.14 * h);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.92);
    cairo_fill(cr);
    cairo_pattern_destroy(rb);
}

// The bone key as a facet map for FS_EMBLEM (an original drawing, inspired by the idea of an ornate
// holographic bone key): R = bevel light, G = facet hue (the foil's phase), B = outline, A = coverage.
static void facet(cairo_t *cr, double bevel, double hue) { cairo_set_source_rgba(cr, bevel, hue, 0, 1); }

static void paint_bone_key(cairo_t *cr, double w, double h) {
    double u = h;  // drawing unit: the key is ~3.1 units long
    double ox = (w - 3.12 * u) / 2, cy = 0.5 * u;
    cairo_save(cr);
    cairo_translate(cr, ox, 0);
    // the bow: a pointed diamond frame in four facets around a hexagonal gem
    double bx = 0.60 * u, rx = 0.56 * u, ry = 0.46 * u;
    double P[4][2] = {{bx, cy - ry}, {bx + rx, cy}, {bx, cy + ry}, {bx - rx, cy}};
    double hue4[4] = {0.00, 0.25, 0.50, 0.75}, bev4[4] = {1.0, 0.7, 0.45, 0.8};
    for (int i = 0; i < 4; i++) {
        cairo_move_to(cr, bx, cy);
        cairo_line_to(cr, P[i][0], P[i][1]);
        cairo_line_to(cr, P[(i + 1) % 4][0], P[(i + 1) % 4][1]);
        cairo_close_path(cr);
        facet(cr, bev4[i], hue4[i]);
        cairo_fill(cr);
    }
    // the gem: six facets, bright
    double gr = 0.21 * u;
    for (int i = 0; i < 6; i++) {
        double a0 = -M_PI / 2 + i * M_PI / 3, a1 = a0 + M_PI / 3;
        cairo_move_to(cr, bx, cy);
        cairo_line_to(cr, bx + gr * cos(a0), cy + gr * sin(a0));
        cairo_line_to(cr, bx + gr * cos(a1), cy + gr * sin(a1));
        cairo_close_path(cr);
        facet(cr, 0.75 + 0.25 * cos(i * 1.3), fmod(0.10 + i / 6.0, 1.0));
        cairo_fill(cr);
    }
    // the shaft: a femur - knobbly heads at both ends, a waisted bone between, lit along its top
    for (int e = 0; e < 2; e++) {  // the two heads, each two knuckles
        double hx = e ? 2.56 * u : 1.24 * u;
        for (int k = 0; k < 2; k++) {
            cairo_arc(cr, hx, cy + (k ? 0.12 : -0.12) * u, 0.15 * u, 0, 2 * M_PI);
            facet(cr, k ? 0.55 : 0.95, e ? 0.30 + k * 0.08 : 0.40 + k * 0.08);
            cairo_fill(cr);
        }
    }
    for (int k = 0; k < 2; k++) {
        double sgn = k ? 1.0 : -1.0;
        cairo_move_to(cr, 1.30 * u, cy);
        cairo_line_to(cr, 1.30 * u, cy + sgn * 0.15 * u);
        cairo_curve_to(cr, 1.62 * u, cy + sgn * 0.10 * u, 2.18 * u, cy + sgn * 0.10 * u, 2.50 * u, cy + sgn * 0.15 * u);
        cairo_line_to(cr, 2.50 * u, cy);
        cairo_close_path(cr);
        facet(cr, k ? 0.42 : 1.0, k ? 0.62 : 0.15);
        cairo_fill(cr);
    }
    // the bit: an angular flag with two sharp teeth
    cairo_move_to(cr, 2.68 * u, cy - 0.10 * u);
    cairo_line_to(cr, 3.08 * u, cy - 0.10 * u);
    cairo_line_to(cr, 3.08 * u, cy + 0.44 * u);
    cairo_line_to(cr, 3.00 * u, cy + 0.36 * u);
    cairo_line_to(cr, 2.95 * u, cy + 0.44 * u);
    cairo_line_to(cr, 2.88 * u, cy + 0.26 * u);
    cairo_line_to(cr, 2.81 * u, cy + 0.44 * u);
    cairo_line_to(cr, 2.74 * u, cy + 0.36 * u);
    cairo_line_to(cr, 2.68 * u, cy + 0.44 * u);
    cairo_close_path(cr);
    facet(cr, 0.62, 0.83);
    cairo_fill(cr);
    cairo_move_to(cr, 2.68 * u, cy - 0.10 * u);
    cairo_line_to(cr, 3.08 * u, cy - 0.10 * u);
    cairo_line_to(cr, 3.08 * u, cy + 0.08 * u);
    cairo_line_to(cr, 2.68 * u, cy + 0.08 * u);
    cairo_close_path(cr);
    facet(cr, 1.0, 0.33);
    cairo_fill(cr);
    cairo_restore(cr);
}

static void build_emblem(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    struct layout *ly = &sp->lay;
    sprite_clear(&sp->s[SPR_EMBLEM]);
    sp->emblem_holo = false;
    if (cfg->emblem == EMBLEM_NONE || !ly->hud) return;
    float h = ly->emblem[3];
    if (cfg->emblem == EMBLEM_KEY) {
        int W = (int)ceilf(h * 3.2f), H = (int)ceilf(h);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_EMBLEM], W, H, roundf(ly->pw / 2.f - W / 2.f), roundf(ly->emblem[1]));
        paint_bone_key(cr, W, H);
        cairo_destroy(cr);
        sp->emblem_holo = true;
    } else {
        int S = (int)ceilf(h * 1.05f);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_EMBLEM], S, S, roundf(ly->pw / 2.f - S / 2.f), roundf(ly->emblem[1] - h * 0.02f));
        paint_neon_lock(cr, S, S, &cfg->pal);
        cairo_destroy(cr);
    }
}

// ------------------------------------------------------------------------------------------ the arrival glint
// One 45-degree facet beside the count (bouncer.notify_glint): a sliver of smoked glass whose edge keeps a faint
// residue once a notification has arrived; the light itself is drawn by gl.c (FS_GLINT) for 600 ms. Urgent mode
// adds a second, Error-colored facet for a critical arrival that stays until unlock. Nothing here knows anything
// about the notification but that it came (and, for urgent, that it was critical).
static void facet_path(cairo_t *cr, double x, double y, double h, double t) {
    cairo_new_path(cr);
    cairo_move_to(cr, x + h, y);
    cairo_line_to(cr, x + h + t, y);
    cairo_line_to(cr, x + t, y + h);
    cairo_line_to(cr, x, y + h);
    cairo_close_path(cr);
}

static void paint_facet(cairo_t *cr, double x, double y, double h, double t, rgba edge, float edge_a, float glow_a,
                        float fill_a, float core_a, double u) {
    if (glow_a > 0) {
        cairo_surface_t *tgt = cairo_get_target(cr);
        cairo_surface_t *gs = new_surface(cairo_image_surface_get_width(tgt), cairo_image_surface_get_height(tgt));
        cairo_t *c2 = cairo_create(gs);
        facet_path(c2, x, y, h, t);
        cairo_set_source_rgba(c2, edge.r, edge.g, edge.b, 1);
        cairo_set_line_width(c2, 3 * u);
        cairo_stroke(c2);
        cairo_destroy(c2);
        box_blur(gs, (int)fmax(2, 3.5 * u));
        cairo_set_source_surface(cr, gs, 0, 0);
        cairo_paint_with_alpha(cr, glow_a);
        cairo_surface_destroy(gs);
    }
    facet_path(cr, x, y, h, t);
    cairo_pattern_t *f = cairo_pattern_create_linear(0, y, 0, y + h);
    cairo_pattern_add_color_stop_rgba(f, 0, 0.075 + edge.r * 0.10, 0.085 + edge.g * 0.10, 0.115 + edge.b * 0.10, fill_a);
    cairo_pattern_add_color_stop_rgba(f, 1, 0.018, 0.020, 0.032, fminf(1, fill_a + 0.08f));
    cairo_set_source(cr, f);
    cairo_fill_preserve(cr);
    cairo_pattern_destroy(f);
    cairo_set_source_rgba(cr, edge.r, edge.g, edge.b, edge_a);
    cairo_set_line_width(cr, fmax(1, 1.1 * u));
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
    cairo_stroke(cr);
    if (core_a > 0) {   // the white core down the facet's long axis
        cairo_move_to(cr, x + h + t / 2 - 1.6 * u, y + 1.6 * u);
        cairo_line_to(cr, x + t / 2 + 1.6 * u, y + h - 1.6 * u);
        cairo_set_source_rgba(cr, 1, 1, 1, core_a);
        cairo_set_line_width(cr, fmax(1, 0.9 * u));
        cairo_stroke(cr);
    }
}

static void build_glint(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    const struct glint *g = &L->ui.glint;
    struct layout *ly = &sp->lay;
    if (cfg->notify_glint == NG_OFF || !g->seen) return;
    float u = ly->u * ly->s;
    const struct sprite *n = &sp->s[SPR_NOTIF];
    bool hud = ly->hud;
    double h = (cfg->notif_pos == WP_TOP_LEFT ? 15 : hud ? 22 : 18) * u, t = 5 * u, gap = 5 * u;
    double x, y;
    if (n->surf && cfg->notif_pos != WP_OFF) {
        bool tag = hud && cfg->notif_pos != WP_TOP_LEFT;   // the HUD tag's sprite carries 6u of glow pad
        x = n->x + n->w - (tag ? 6 * u : 0) + gap;
        y = n->y + n->h / 2.0 - h / 2;
    } else {   // no count shown: the facet takes the count's place under the clock
        x = ly->pw / 2.0 - (h + t) / 2;
        y = ly->notif[1] + ly->notif[3] / 2 - h / 2;
    }
    bool urgent = cfg->notify_glint == NG_URGENT && g->urgent;
    double second = t + 4 * u;                       // the Error facet sits just after the first, parallel
    double pad = 9 * u;
    int W = (int)ceilf((float)(h + t + (urgent ? second : 0) + 2 * pad)), H = (int)ceilf((float)(h + 2 * pad));
    float sx = roundf((float)(x - pad)), sy = roundf((float)(y - pad));
    cairo_t *cr = sprite_canvas(&sp->s[SPR_GLINT], W, H, sx, sy);
    double fx = x - sx, fy = y - sy;
    paint_facet(cr, fx, fy, h, t, cfg->pal.accent, 0.55f, 0.16f, 0.55f, 0.f, u);
    if (urgent) paint_facet(cr, fx + second, fy, h, t, cfg->pal.bad, 0.95f, 0.24f + 0.24f, 0.62f, 0.72f, u);
    cairo_destroy(cr);
    ly->glint[0] = (float)x;
    ly->glint[1] = (float)y;
    ly->glint[2] = (float)h;
    ly->glint[3] = (float)t;
}

static void build_status(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    const struct ui *ui = &L->ui;
    struct layout *ly = &sp->lay;
    float u = ly->u * ly->s;
    bool glass = cfg->style == STYLE_GLASS;
    sprite_clear(&sp->s[SPR_STATUS_L]);
    sprite_clear(&sp->s[SPR_STATUS_C]);
    sprite_clear(&sp->s[SPR_STATUS_R]);
    sprite_clear(&sp->s[SPR_NOTIF]);
    sprite_clear(&sp->s[SPR_GLINT]);
    ly->glint[0] = ly->glint[1] = ly->glint[2] = ly->glint[3] = 0;
    float sh = ly->status[3], cy = sh / 2;
    rgba white = RGBA(1, 1, 1, 0.92);
    build_emblem(L, sp);
    if (!sp->lay.hud && cfg->emblem != EMBLEM_NONE) {  // padlock in the middle of the status strip, like the phone
        int sz = (int)(sh * 0.62);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_STATUS_C], sz + 4, (int)sh, roundf(ly->pw / 2.f - (sz + 4) / 2.f), 0);
        icon_padlock(cr, (sz + 4) / 2.0, cy, sz, white);
        cairo_destroy(cr);
    }
    if (cfg->battery && ui->bat_present) {
        // the percent in the clock's family, then the cell (chamfered on the HUD)
        char pct[16];
        snprintf(pct, sizeof pct, "%d%%", (int)lroundf(ui->bat_pct));
        struct textstyle ts = ly->hud ? numeral_style(cfg, 14 * u, white)
                                      : (struct textstyle){cfg->font_clock, PANGO_WEIGHT_MEDIUM, 13 * u, white, -1 * u, RGBA(0, 0, 0, 0.5), 0, 0.02, 0};
        int bw, bh;
        cairo_surface_t *t = text_surface(&ts, pct, &bw, &bh);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        float isz = sh * (ly->hud ? 0.46f : 0.5f);
        int w = tw + (int)(isz * 2.0f + 10 * u), h = (int)sh;
        float bx = cfg->battery_pos == WP_TOP_LEFT ? 10 * u : ly->pw - w - 10 * u;
        cairo_t *cr = sprite_canvas(&sp->s[SPR_STATUS_R], w, h, roundf(bx), 0);
        cairo_set_source_surface(cr, t, 0, cy - th / 2.0);
        cairo_paint(cr);
        rgba fill = ui->bat_charging || ui->bat_full ? cfg->pal.good : ui->bat_pct <= 15 ? cfg->pal.bad : RGBA(1, 1, 1, 0.9f);
        if (ly->hud) glyph_battery(cr, tw + 4 * u, cy, isz, ui->bat_pct, ui->bat_charging, RGBA(1, 1, 1, 0.82f), fill);
        else icon_battery(cr, tw + 4 * u, cy, isz, ui->bat_pct, ui->bat_charging, white, fill);
        cairo_destroy(cr);
        cairo_surface_destroy(t);
    }
    bool waiting = cfg->notifications && (ui->notif_count > 0 || ui->reminder);
    if (waiting && cfg->notif_pos == WP_TOP_LEFT) {
        // compact: a bell and the count (in the clock's family) in the status row
        char txt[16];
        if (ui->reminder) snprintf(txt, sizeof txt, "%s", ui->reminder);
        else snprintf(txt, sizeof txt, "%d", ui->notif_count);
        struct textstyle ts = numeral_style(cfg, 14 * u, white);
        if (ui->reminder) ts.family = cfg->font;
        int bw, bh;
        cairo_surface_t *t = text_surface(&ts, txt, &bw, &bh);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        float isz = sh * 0.52f;
        float lx = cfg->battery_pos == WP_TOP_LEFT ? 150 * u : 10 * u;
        int w = (int)(tw + isz + 8 * u), h = (int)sh;
        cairo_t *cr = sprite_canvas(&sp->s[SPR_NOTIF], w, h, roundf(lx), 0);
        if (ly->hud) glyph_bell(cr, isz / 2, cy, isz, cfg->pal.warn);
        else icon_bell(cr, isz / 2, cy, isz, cfg->pal.warn);
        cairo_set_source_surface(cr, t, isz + 5 * u, cy - th / 2.0);
        cairo_paint(cr);
        cairo_destroy(cr);
        cairo_surface_destroy(t);
    } else if (waiting && ly->hud) {
        // a chamfered smoked-glass tag: bell, the count in the clock's family, the word in the date's treatment
        char num[16];
        snprintf(num, sizeof num, "%d", ui->notif_count);
        if (ui->reminder) num[0] = 0;  // a reminder is its word alone
        struct textstyle ns = numeral_style(cfg, 15 * u, RGBA(1, 1, 1, 0.96f));
        struct textstyle ws = label_style(cfg, ly, 11 * u, RGBA(1, 1, 1, ui->reminder ? 0.96f : 0.72f));
        char *word = label_text(cfg, ly, ui->reminder ? ui->reminder : ui->notif_count == 1 ? "notification" : "notifications");
        int b1, b2, bh;
        cairo_surface_t *tn = text_surface(&ns, num, &b1, &bh);
        cairo_surface_t *tw_ = text_surface(&ws, word, &b2, &bh);
        g_free(word);
        int n1 = ui->reminder ? 0 : cairo_image_surface_get_width(tn), n2 = cairo_image_surface_get_width(tw_);
        float ph = 28 * u, isz = ph * 0.56f, pad = 6 * u;
        float nw = ui->reminder ? 0 : n1 + 6 * u;
        float pw_ = 12 * u + isz + 8 * u + nw + n2 + 14 * u;
        int w = (int)ceilf(pw_ + 2 * pad), h = (int)ceilf(ph + 2 * pad);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_NOTIF], w, h, roundf(ly->pw / 2.f - w / 2.f), roundf(ly->notif[1] + ly->notif[3] / 2 - h / 2.f));
        const double cut[4] = {8 * u, 0, 8 * u, 0};
        glass_panel(cr, pad, pad, pw_, ph, cut, cfg->pal.accent, cfg->pal.accent2, 0.5f, 0.22f, u, 0.62f);
        float x = pad + 12 * u, mid = pad + ph / 2;
        glyph_bell(cr, x + isz / 2, mid, isz, cfg->pal.warn);
        x += isz + 8 * u;
        if (!ui->reminder) {
            cairo_set_source_surface(cr, tn, x, mid - cairo_image_surface_get_height(tn) / 2.0);
            cairo_paint(cr);
        }
        x += nw;
        cairo_set_source_surface(cr, tw_, x, mid - cairo_image_surface_get_height(tw_) / 2.0);
        cairo_paint(cr);
        cairo_destroy(cr);
        cairo_surface_destroy(tn);
        cairo_surface_destroy(tw_);
    } else if (waiting) {
        char txt[48];
        if (ui->reminder) snprintf(txt, sizeof txt, "%s", ui->reminder);
        else snprintf(txt, sizeof txt, ui->notif_count == 1 ? "1 notification" : "%d notifications", ui->notif_count);
        struct textstyle ts = {cfg->font, PANGO_WEIGHT_MEDIUM, 15 * u, RGBA(1, 1, 1, 0.95), 0, RGBA(0, 0, 0, 0), 0, 0.01, 0};
        int bw, bh;
        cairo_surface_t *t = text_surface(&ts, txt, &bw, &bh);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        float ph = ly->notif[3], isz = ph * 0.58f;
        int w = (int)(tw + isz + 34 * u), h = (int)ph;
        cairo_t *cr = sprite_canvas(&sp->s[SPR_NOTIF], w, h, roundf(ly->pw / 2.f - w / 2.f), roundf(ly->notif[1]));
        rrect(cr, 0.5, 0.5, w - 1, h - 1, h / 2.0);
        if (glass) cairo_set_source_rgba(cr, 1, 1, 1, 0.14);
        else cairo_set_source_rgba(cr, 0, 0, 0, 0.5);
        cairo_fill_preserve(cr);
        cairo_set_line_width(cr, fmax(1, u));
        cairo_set_source_rgba(cr, 1, 1, 1, glass ? 0.3 : 0.14);
        cairo_stroke(cr);
        icon_bell(cr, 14 * u + isz / 2, h / 2.0, isz, cfg->pal.warn);
        cairo_set_source_surface(cr, t, 22 * u + isz, h / 2.0 - th / 2.0);
        cairo_paint(cr);
        cairo_destroy(cr);
        cairo_surface_destroy(t);
    }
    build_glint(L, sp);
}

// the album art, cover-fit into a square, with a cut corner on the HUD (or the golden-era rounded square)
static void paint_art(cairo_t *cr, const struct media_info *m, const struct palette *p, double ax, double ay, double as, double cut, double rr) {
    if (cut > 0) cut_path(cr, ax, ay, as, as, cut, 0, 0, 0);
    else rrect(cr, ax, ay, as, as, rr);
    cairo_save(cr);
    cairo_clip(cr);
    if (m->art.rgba && m->art.w > 0) {
        cairo_surface_t *src = new_surface(m->art.w, m->art.h);
        cairo_surface_flush(src);
        uint8_t *d = cairo_image_surface_get_data(src);
        int st = cairo_image_surface_get_stride(src);
        for (int y = 0; y < m->art.h; y++) {
            uint32_t *row = (uint32_t *)(d + (size_t)y * st);
            const uint8_t *in = m->art.rgba + (size_t)y * m->art.w * 4;
            for (int x = 0; x < m->art.w; x++) {
                unsigned a = in[x * 4 + 3];
                row[x] = a << 24 | (in[x * 4] * a / 255) << 16 | (in[x * 4 + 1] * a / 255) << 8 | (in[x * 4 + 2] * a / 255);
            }
        }
        cairo_surface_mark_dirty(src);
        double sc = fmax(as / m->art.w, as / m->art.h);
        cairo_translate(cr, ax + (as - m->art.w * sc) / 2, ay + (as - m->art.h * sc) / 2);
        cairo_scale(cr, sc, sc);
        cairo_set_source_surface(cr, src, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
        cairo_paint(cr);
        cairo_identity_matrix(cr);
        cairo_surface_destroy(src);
    } else {
        // no art: a note on a palette gradient
        cairo_pattern_t *g = cairo_pattern_create_linear(ax, ay, ax + as, ay + as);
        cairo_pattern_add_color_stop_rgb(g, 0, p->accent.r * 0.8, p->accent.g * 0.8, p->accent.b * 0.8);
        cairo_pattern_add_color_stop_rgb(g, 1, p->accent2.r * 0.7, p->accent2.g * 0.7, p->accent2.b * 0.7);
        cairo_set_source(cr, g);
        cairo_paint(cr);
        cairo_pattern_destroy(g);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.85);
        double nx = ax + as * 0.42, ny = ay + as * 0.68;
        cairo_arc(cr, nx, ny, as * 0.11, 0, 2 * M_PI);
        cairo_fill(cr);
        cairo_rectangle(cr, nx + as * 0.085, ay + as * 0.24, as * 0.05, as * 0.45);
        cairo_fill(cr);
        cairo_move_to(cr, nx + as * 0.135, ay + as * 0.24);
        cairo_curve_to(cr, nx + as * 0.25, ay + as * 0.30, nx + as * 0.28, ay + as * 0.36, nx + as * 0.22, ay + as * 0.46);
        cairo_set_line_width(cr, as * 0.045);
        cairo_stroke(cr);
    }
    if (cut <= 0) {  // golden era: diagonal gloss over the art
        cairo_new_path(cr);
        cairo_move_to(cr, ax, ay);
        cairo_line_to(cr, ax + as, ay);
        cairo_line_to(cr, ax + as, ay + as * 0.28);
        cairo_curve_to(cr, ax + as * 0.6, ay + as * 0.42, ax + as * 0.3, ay + as * 0.48, ax, ay + as * 0.52);
        cairo_close_path(cr);
        cairo_pattern_t *gl = cairo_pattern_create_linear(0, ay, 0, ay + as * 0.5);
        cairo_pattern_add_color_stop_rgba(gl, 0, 1, 1, 1, 0.20);
        cairo_pattern_add_color_stop_rgba(gl, 1, 1, 1, 1, 0.03);
        cairo_set_source(cr, gl);
        cairo_fill(cr);
        cairo_pattern_destroy(gl);
    }
    cairo_restore(cr);
    if (cut > 0) cut_path(cr, ax, ay, as, as, cut, 0, 0, 0);
    else rrect(cr, ax, ay, as, as, rr);
    cairo_set_source_rgba(cr, 1, 1, 1, cut > 0 ? 0.24 : 0.18);
    cairo_set_line_width(cr, 1);
    cairo_stroke(cr);
}

static void build_media(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    const struct media_info *m = &L->ui.media;
    struct layout *ly = &sp->lay;
    float u = ly->u * ly->s;
    bool glass = cfg->style == STYLE_GLASS;
    for (int i = SPR_ART; i <= SPR_BTN_NEXT; i++) sprite_clear(&sp->s[i]);
    sprite_clear(&sp->s[SPR_BTN_HALO]);
    if (!cfg->media || !m->present || sp->clock_only) return;
    int cw = (int)ly->art[2], ch = (int)ly->art[3];
    cairo_t *cr;
    if (ly->hud) {
        // chamfered smoked glass with a neon edge (the deck's accent into accent2) - calm: the clock is the hero
        int pad = (int)ceilf(8 * u);
        cr = sprite_canvas(&sp->s[SPR_ART], cw + 2 * pad, ch + 2 * pad, roundf(ly->art[0]) - pad, roundf(ly->art[1]) - pad);
        const double cut[4] = {18 * u, 5 * u, 18 * u, 5 * u};
        glass_panel(cr, pad + 0.5, pad + 0.5, cw - 1, ch - 1, cut, cfg->pal.accent, cfg->pal.accent2, 0.62f, 0.30f, u, 0.66f);
        double as = ch - 32 * u;
        if (cfg->artwork) paint_art(cr, m, &cfg->pal, pad + 16 * u, pad + 16 * u, as, 12 * u, 0);
    } else {
        cr = sprite_canvas(&sp->s[SPR_ART], cw, ch, roundf(ly->art[0]), roundf(ly->art[1]));
        double rr = 18 * u;
        rrect(cr, 0.5, 0.5, cw - 1, ch - 1, rr);
        if (glass) cairo_set_source_rgba(cr, 1, 1, 1, 0.12);
        else {
            cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, 0, ch);
            cairo_pattern_add_color_stop_rgba(g, 0, 0.10, 0.10, 0.12, 0.72);
            cairo_pattern_add_color_stop_rgba(g, 1, 0.02, 0.02, 0.03, 0.78);
            cairo_set_source(cr, g);
            cairo_fill_preserve(cr);
            cairo_pattern_destroy(g);
            cairo_set_source_rgba(cr, 0, 0, 0, 0);
        }
        cairo_fill_preserve(cr);
        cairo_set_line_width(cr, fmax(1, u));
        cairo_set_source_rgba(cr, 1, 1, 1, glass ? 0.28 : 0.16);
        cairo_stroke(cr);
        if (!glass) {  // gloss on the upper half of the card
            rrect(cr, 1.5 * u, 1.5 * u, cw - 3 * u, ch * 0.48, rr - 1.5 * u);
            cairo_pattern_t *gl = cairo_pattern_create_linear(0, 0, 0, ch * 0.48);
            cairo_pattern_add_color_stop_rgba(gl, 0, 1, 1, 1, 0.12);
            cairo_pattern_add_color_stop_rgba(gl, 1, 1, 1, 1, 0.02);
            cairo_set_source(cr, gl);
            cairo_fill(cr);
            cairo_pattern_destroy(gl);
        }
        if (cfg->artwork) paint_art(cr, m, &cfg->pal, 16 * u, 16 * u, ch - 32 * u, 0, 9 * u);
    }
    cairo_destroy(cr);

    int tw = (int)ly->title[2];
    struct textstyle tt = {cfg->font, PANGO_WEIGHT_SEMIBOLD, (ly->hud ? 19 : 20) * u, RGBA(1, 1, 1, 1), 0, RGBA(0, 0, 0, 0), 0, 0, tw};
    int bw, bh;
    cairo_surface_t *t = text_surface(&tt, m->title[0] ? m->title : "Unknown title", &bw, &bh);
    sprite_set(&sp->s[SPR_TITLE], t, roundf(ly->title[0] - (cairo_image_surface_get_width(t) - bw) / 2.f), roundf(ly->title[1]));
    if (ly->hud) {   // the artist in the date line's treatment
        struct textstyle at = label_style(cfg, ly, 11.5f * u, RGBA(1, 1, 1, 0.62f));
        at.max_w = tw;
        char *ar = label_text(cfg, ly, m->artist[0] ? m->artist : " ");
        t = text_surface(&at, ar, &bw, &bh);
        g_free(ar);
        sprite_set(&sp->s[SPR_ARTIST], t, roundf(ly->artist[0] - (cairo_image_surface_get_width(t) - bw) / 2.f), roundf(ly->artist[1] + 4 * u));
    } else {
        struct textstyle at = {cfg->font, PANGO_WEIGHT_NORMAL, 16 * u, RGBA(1, 1, 1, 0.66), 0, RGBA(0, 0, 0, 0), 0, 0, tw};
        t = text_surface(&at, m->artist[0] ? m->artist : " ", &bw, &bh);
        sprite_set(&sp->s[SPR_ARTIST], t, roundf(ly->artist[0] - (cairo_image_surface_get_width(t) - bw) / 2.f), roundf(ly->artist[1]));
    }
    if (cfg->media_controls) {
        for (int i = 0; i < 3; i++) {
            bool en = i == 0 ? m->can_prev : i == 2 ? m->can_next : m->can_play;
            int w = (int)ly->btn[i][2], h = (int)ly->btn[i][3];
            cr = sprite_canvas(&sp->s[SPR_BTN_PREV + i], w, h, roundf(ly->btn[i][0]), roundf(ly->btn[i][1]));
            if (ly->hud) glyph_transport(cr, i, m->playing, w / 2.0, h / 2.0, h * (i == 1 ? 0.80 : 0.66), RGBA(1, 1, 1, en ? 0.88f : 0.28f));
            else icon_media(cr, i, m->playing, w / 2.0, h / 2.0, h * (i == 1 ? 0.78 : 0.62), RGBA(1, 1, 1, en ? 0.95 : 0.3));
            cairo_destroy(cr);
        }
        if (ly->hud) {   // the white-hot halo a hovered / pressed button sits in (gl.c moves it)
            int hs = (int)ceilf(64 * u);
            cr = sprite_canvas(&sp->s[SPR_BTN_HALO], hs, hs, 0, 0);
            rgba ac = cfg->pal.accent;
            cairo_pattern_t *g = cairo_pattern_create_radial(hs / 2.0, hs / 2.0, 0, hs / 2.0, hs / 2.0, hs / 2.0);
            cairo_pattern_add_color_stop_rgba(g, 0.00, 1, 1, 1, 0.34);
            cairo_pattern_add_color_stop_rgba(g, 0.22, ac.r, ac.g, ac.b, 0.30);
            cairo_pattern_add_color_stop_rgba(g, 0.60, ac.r, ac.g, ac.b, 0.08);
            cairo_pattern_add_color_stop_rgba(g, 1.00, ac.r, ac.g, ac.b, 0.0);
            cairo_set_source(cr, g);
            cairo_paint(cr);
            cairo_pattern_destroy(g);
            cairo_destroy(cr);
        }
    }
}

static void build_password(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    const struct ui *ui = &L->ui;
    struct layout *ly = &sp->lay;
    float u = ly->u * ly->s;
    bool glass = cfg->style == STYLE_GLASS;
    sprite_clear(&sp->s[SPR_DOTS]);
    sprite_clear(&sp->s[SPR_CAPS]);
    float fx = ly->field[0], fy = ly->field[1], fw = ly->field[2], fh = ly->field[3];
    int w = (int)fw, h = (int)fh;
    cairo_t *cr = sprite_canvas(&sp->s[SPR_DOTS], w, h, roundf(fx), roundf(fy));
    if (ui->pw_chars == 0 && ui->gems.n == 0 && !ui->authenticating) {
        // the prompt, centered in the field like the slide text it replaces
        const char *pr = cfg->text[TX_PROMPT];
        if (pr[0] && ly->hud) {
            struct textstyle ps = label_style(cfg, ly, 15 * u, RGBA(1, 1, 1, 0.64f));
            char *pt = label_text(cfg, ly, pr);
            fit_style(&ps, pt, fw - 48 * u);
            int bw, bh;
            cairo_surface_t *t = text_surface(&ps, pt, &bw, &bh);
            cairo_set_source_surface(cr, t, roundf(w / 2.0 - cairo_image_surface_get_width(t) / 2.0), roundf(h / 2.0 - cairo_image_surface_get_height(t) / 2.0));
            cairo_paint(cr);
            cairo_surface_destroy(t);
            g_free(pt);
        } else if (pr[0]) {
            bool light = glass || cfg->dots != DOTS_DOTS || cfg->slider == SLIDER_NEON;
            struct textstyle ps = {cfg->font, PANGO_WEIGHT_NORMAL, 20 * u, light ? RGBA(1, 1, 1, 0.55) : RGBA(0.45, 0.45, 0.48, 1), 0, RGBA(0, 0, 0, 0), 0, 0, 0};
            fit_style(&ps, pr, fw - 44 * u);
            int bw, bh;
            cairo_surface_t *t = text_surface(&ps, pr, &bw, &bh);
            cairo_set_source_surface(cr, t, 22 * u - (cairo_image_surface_get_width(t) - bw) / 2.0, h / 2.0 - cairo_image_surface_get_height(t) / 2.0);
            cairo_paint(cr);
            cairo_surface_destroy(t);
        }
    }
    cairo_destroy(cr);
    bool checking = ui->authenticating && cfg->text[TX_CHECKING][0];
    if (checking || (ui->caps && cfg->text[TX_CAPS][0])) {
        // the line under the field: "checking" while the password is checked, or caps lock (in the warn
        // color) - instead of the subtext
        rgba wc = checking ? RGBA(1, 1, 1, 0.62f) : cfg->pal.warn;
        const char *line = checking ? cfg->text[TX_CHECKING] : cfg->text[TX_CAPS];
        struct textstyle cs = ly->hud ? label_style(cfg, ly, 11.5f * u, RGBA(wc.r, wc.g, wc.b, 0.96f))
                                      : (struct textstyle){cfg->font, PANGO_WEIGHT_SEMIBOLD, 13 * u, RGBA(wc.r, wc.g, wc.b, 1), 0, RGBA(0, 0, 0, 0), 0, 0.02, 0};
        char *ct = ly->hud ? label_text(cfg, ly, line) : g_strdup(line);
        fit_style(&cs, ct, ly->hint[2] + 80 * u);
        int bw, bh;
        cairo_surface_t *t = text_surface(&cs, ct, &bw, &bh);
        g_free(ct);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        float gs = checking ? 0 : 13 * u, gap = checking ? 0 : 7 * u;
        int cw = (int)ceilf(gs + gap + tw), chh = (int)ceilf(fmaxf(th, gs + 4 * u));
        cairo_t *cc = sprite_canvas(&sp->s[SPR_CAPS], cw, chh, roundf(ly->hint[0] + ly->hint[2] / 2 - cw / 2.f),
                                    roundf(ly->hint[1] + ly->hint[3] / 2 - chh / 2.f));
        if (!checking) glyph_caps(cc, gs / 2, chh / 2.0, gs, RGBA(wc.r, wc.g, wc.b, 0.96f));
        cairo_set_source_surface(cc, t, gs + gap, chh / 2.0 - th / 2.0);
        cairo_paint(cc);
        cairo_destroy(cc);
        cairo_surface_destroy(t);
    }
    // keyboard layout tag (only when there is more than one layout) - factual, never re-worded
    sprite_clear(&sp->s[SPR_LAYOUT]);
    if (ui->n_layouts > 1 && ui->layout[0]) {
        struct textstyle ls = {cfg->font, PANGO_WEIGHT_BOLD, 13 * u, RGBA(1, 1, 1, 0.95), 0, RGBA(0, 0, 0, 0), 0, 0.06, 0};
        int bw, bh;
        cairo_surface_t *t = text_surface(&ls, ui->layout, &bw, &bh);
        int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
        int pw_ = tw + (int)(16 * u), ph = (int)(28 * u);
        if (ly->hud) {
            int pad = (int)ceilf(5 * u);
            cr = sprite_canvas(&sp->s[SPR_LAYOUT], pw_ + 2 * pad, ph + 2 * pad, roundf(fx - pw_ - 12 * u) - pad, roundf(fy + fh / 2 - ph / 2.f) - pad);
            const double cut[4] = {6 * u, 0, 6 * u, 0};
            glass_panel(cr, pad, pad, pw_, ph, cut, RGBA(1, 1, 1, 1), RGBA(1, 1, 1, 1), 0.30f, 0.f, u, 0.6f);
            cairo_set_source_surface(cr, t, pad + 8 * u, pad + ph / 2.0 - th / 2.0);
        } else {
            cr = sprite_canvas(&sp->s[SPR_LAYOUT], pw_, ph, roundf(fx - pw_ - 10 * u), roundf(fy + fh / 2 - ph / 2.f));
            rrect(cr, 0.5, 0.5, pw_ - 1, ph - 1, 7 * u);
            cairo_set_source_rgba(cr, 0, 0, 0, glass ? 0.3 : 0.55);
            cairo_fill_preserve(cr);
            cairo_set_source_rgba(cr, 1, 1, 1, 0.3);
            cairo_set_line_width(cr, fmax(1, u));
            cairo_stroke(cr);
            cairo_set_source_surface(cr, t, 8 * u, ph / 2.0 - th / 2.0);
        }
        cairo_paint(cr);
        cairo_destroy(cr);
        cairo_surface_destroy(t);
    }
}

static void build_message(struct locker *L, struct output_sprites *sp) {
    const struct config *cfg = &L->cfg;
    const struct ui *ui = &L->ui;
    struct layout *ly = &sp->lay;
    float u = ly->u * ly->s;
    sprite_clear(&sp->s[SPR_MESSAGE]);
    bool notice = ui->msg_kind >= MSG_LOCKOUT;
    if (!ui->message[0] || (sp->clock_only && !notice)) return;
    rgba col = ui->msg_kind == MSG_LOCKOUT || ui->msg_kind == MSG_ERROR ? cfg->pal.bad :
               ui->msg_kind == MSG_INFO ? cfg->pal.warn : RGBA(1, 1, 1, 0.9);
    float mh = ui->msg_kind == MSG_LOCKOUT ? 42 * u : ly->message[3];
    float y = ui->msg_kind == MSG_LOCKOUT ? ly->track[1] + (ly->track[3] - mh) / 2 : ly->message[1];
    // the words as written (they are sentences), any length: shrink, then an ellipsis
    struct textstyle ms = {cfg->font, PANGO_WEIGHT_MEDIUM, (notice ? 18 : 15) * u, RGBA(1, 1, 1, 0.96), 0, RGBA(0, 0, 0, 0), 0, 0.01, 0};
    float room = ly->lw * ly->s * 0.9f - 60 * u;
    const char *message = ui->message;
    struct textstyle fitted = ms;
    fit_style(&fitted, message, room);
    char short_message[64];
    // A long custom notice must never push the remaining time into an ellipsis.
    if (ui->msg_kind == MSG_LOCKOUT && ui->cooldown_until > 0 && fitted.max_w) {
        text_expand("Try again in {time}.", short_message, sizeof short_message, 0,
                    (int)(ui->cooldown_until - ui->cooldown_checked));
        message = short_message;
        fitted = ms;
        fit_style(&fitted, message, room);
    }
    int bw, bh;
    cairo_surface_t *t = text_surface(&fitted, message, &bw, &bh);
    int tw = cairo_image_surface_get_width(t), th = cairo_image_surface_get_height(t);
    if (ly->hud) {
        // a chamfered tag of smoked glass, edged in the message's color
        int pad = (int)ceilf(7 * u);
        float mw = tw + 34 * u;
        int w = (int)ceilf(mw + 2 * pad), h = (int)ceilf(mh + 2 * pad);
        cairo_t *cr = sprite_canvas(&sp->s[SPR_MESSAGE], w, h, roundf(ly->pw / 2.f - w / 2.f), roundf(y) - pad);
        const double cut[4] = {9 * u, 0, 9 * u, 0};
        glass_panel(cr, pad, pad, mw, mh, cut, col, col, 0.9f, 0.35f, u, notice ? 0.96f : 0.74f);
        cairo_set_source_surface(cr, t, pad + 17 * u, pad + mh / 2.0 - th / 2.0);
        cairo_paint(cr);
        cairo_destroy(cr);
    } else {
        int w = tw + (int)(30 * u), h = (int)mh;
        cairo_t *cr = sprite_canvas(&sp->s[SPR_MESSAGE], w, h, roundf(ly->pw / 2.f - w / 2.f), roundf(y));
        rrect(cr, 0.5, 0.5, w - 1, h - 1, h / 2.0);
        cairo_set_source_rgba(cr, col.r * 0.35, col.g * 0.35, col.b * 0.35, notice ? 0.96 : 0.82);
        cairo_fill_preserve(cr);
        cairo_set_source_rgba(cr, col.r, col.g, col.b, 0.9);
        cairo_set_line_width(cr, fmax(1, 1.2 * u));
        cairo_stroke(cr);
        cairo_set_source_surface(cr, t, 15 * u, h / 2.0 - th / 2.0);
        cairo_paint(cr);
        cairo_destroy(cr);
    }
    cairo_surface_destroy(t);
}

void ui_update_sprites(struct locker *L, struct output *o, double now) {
    if (!o->spr) o->spr = calloc(1, sizeof *o->spr);
    struct output_sprites *sp = o->spr;
    if (!sp) return;
    bool clock_only = !o->main;
    struct ui *ui = &L->ui;
    bool media = L->cfg.media && ui->media.present;
    struct layout probe;
    ui_layout(&probe, &L->cfg, o->lw, o->lh, (float)o->scale, clock_only, media);
    bool relayout = !sp->built_static || sp->built_pw != probe.pw || sp->built_ph != probe.ph || sp->clock_only != clock_only ||
                    fabsf(sp->built_scale - (float)o->scale) > 1e-4f || memcmp(&probe, &sp->lay, sizeof probe) != 0;
    if (relayout) {
        sp->lay = probe;
        sp->clock_only = clock_only;
        build_static(L, o, sp);
        sp->built_static = true;
        sp->built_pw = probe.pw;
        sp->built_ph = probe.ph;
        sp->built_scale = (float)o->scale;
        sp->built_clock = sp->built_status = sp->built_media = sp->built_msg = sp->built_dots = UINT32_MAX;
    }
    if (sp->built_clock != ui->clock_version) {
        build_clock(L, sp, now);
        sp->built_clock = ui->clock_version;
    }
    if (sp->built_msg != ui->msg_version) {
        build_message(L, sp);
        sp->built_msg = ui->msg_version;
    }
    if (clock_only) return;
    if (sp->built_status != ui->status_version) {
        build_status(L, sp);
        sp->built_status = ui->status_version;
    }
    if (sp->built_media != ui->media_version) {
        build_media(L, sp);
        sp->built_media = ui->media_version;
    }
    if (sp->built_dots != ui->dots_version) {
        build_password(L, sp);
        sp->built_dots = ui->dots_version;
    }
}
