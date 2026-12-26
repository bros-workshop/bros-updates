// office.c - Word, Excel, PowerPoint, OpenDocument, EPUB and CSV, read by the house itself: the words, their shape and their
// pictures, the numbers in their cells, the slides as slides. Not every trick of the original; quick, and nothing in them runs.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "pages.h"
#include "rich.h"

#include <archive.h>
#include <archive_entry.h>
#include <ctype.h>
#include <expat.h>
#include <pango/pangocairo.h>
#include <setjmp.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <jpeglib.h>

static struct box *B;

// ------------------------------------------------------------------------------------------ the parts of the file
#define PART_MOST (24u << 20)
#define ALL_MOST (200u << 20)
struct part { char *name; char *data; size_t n; bool cut; };
static struct part *parts;
static int nparts;
static bool wanted(const char *p) {
    const char *e = strrchr(p, '.');
    if (!e) return !strcmp(p, "mimetype");
    static const char *k[] = {".xml", ".rels", ".opf", ".xhtml", ".html", ".htm", ".png", ".jpg", ".jpeg", ".ncx"};
    for (size_t i = 0; i < sizeof k / sizeof *k; i++)
        if (!strcasecmp(e, k[i])) return true;
    return false;
}
static void unzip(void) {
    struct archive *a = archive_read_new();
    archive_read_support_format_zip(a);
    int fd = dup(B->file);
    lseek(fd, 0, SEEK_SET);
    if (archive_read_open_fd(a, fd, 1 << 16) != ARCHIVE_OK) fail(B->nhead > 4 && !memcmp(B->head, "\xd0\xcf\x11\xe0", 4) ? "It's locked with a password" : "It looks damaged");
    struct archive_entry *e;
    size_t all = 0;
    double t = now_s();
    while (nparts < 20000 && all < ALL_MOST && now_s() - t < 5) {
        int r = archive_read_next_header(a, &e);
        if (r != ARCHIVE_OK && r != ARCHIVE_WARN) break;
        const char *p = archive_entry_pathname(e);
        if (!p || !wanted(p)) continue;
        if (archive_entry_is_encrypted(e)) fail("It's locked with a password");
        size_t room = 1 << 14, n = 0;
        char *d = malloc(room);
        for (ssize_t got; d && (got = archive_read_data(a, d + n, room - n - 1)) > 0;) {
            n += (size_t)got;
            if (n >= PART_MOST) break;
            if (room - n < 4096 && !(d = realloc(d, room *= 2))) break;
        }
        if (!d || !(parts = realloc(parts, (size_t)(nparts + 1) * sizeof *parts))) _exit(1);
        d[n] = 0;
        parts[nparts++] = (struct part){strdup(p), d, n, n >= PART_MOST};
        all += n;
    }
}
static struct part *part(const char *name) {
    while (*name == '/') name++;
    for (int i = 0; i < nparts; i++)
        if (!strcmp(parts[i].name, name)) return &parts[i];
    return NULL;
}
// a path written inside the part `from`
static struct part *part_from(const char *from, const char *to) {
    if (!to) return NULL;
    char p[1024];
    if (*to == '/') return part(to);
    const char *s = strrchr(from, '/');
    int n = snprintf(p, sizeof p, "%.*s%s", s ? (int)(s - from + 1) : 0, from, to);
    if (n >= (int)sizeof p) return NULL;
    char *h = strchr(p, '#');
    if (h) *h = 0;
    for (char *d; (d = strstr(p, "../"));) {
        char *b = d;
        if (b > p) for (b--; b > p && b[-1] != '/'; b--) {}
        memmove(b, d + 3, strlen(d + 3) + 1);
    }
    char *plain = g_uri_unescape_string(p, NULL);
    struct part *r = part(plain ? plain : p);
    g_free(plain);
    return r;
}

// ------------------------------------------------------------------------------------------ XML as a tree
struct node { char *name, **att, *text; size_t len; struct node *up, *down, *last, *next; };    // name NULL: words. att: name, value, name...
#define NODES 3000000
#define DEEP 200
static int nnodes;
struct build { struct node *root, *now; int deep, skip; XML_Parser p; };
static void *more_room(size_t n) {
    static char *at;
    static size_t left;
    n = (n + 15) & ~(size_t)15;
    if (n > left) {
        left = MAX(n, 1u << 18);
        if (!(at = malloc(left))) _exit(1);
    }
    void *r = at;
    at += n, left -= n;
    memset(r, 0, n);
    return r;
}
static char *keep(const char *s, size_t n) {
    char *r = more_room(n + 1);
    memcpy(r, s, n);
    return r;
}
static void hang(struct build *b, struct node *k) {
    k->up = b->now;
    if (b->now->last) b->now->last->next = k;
    else b->now->down = k;
    b->now->last = k;
}
static void XMLCALL x_in(void *u, const char *name, const char **att) {
    struct build *b = u;
    if (b->skip || b->deep >= DEEP || nnodes >= NODES) {
        b->skip++;
        if (nnodes >= NODES) XML_StopParser(b->p, XML_FALSE);
        return;
    }
    nnodes++, b->deep++;
    struct node *k = more_room(sizeof *k);
    const char *c = strchr(name, ':');
    k->name = keep(c ? c + 1 : name, strlen(c ? c + 1 : name));
    int n = 0;
    while (att[n]) n++;
    if (n) {
        k->att = more_room((size_t)(n + 1) * sizeof *k->att);
        for (int i = 0; i < n; i++) k->att[i] = keep(att[i], strlen(att[i]));
    }
    hang(b, k);
    b->now = k;
}
static void XMLCALL x_out(void *u, const char *name) {
    struct build *b = u;
    if (b->skip) b->skip--;
    else if (b->now->up) b->now = b->now->up, b->deep--;
}
static void XMLCALL x_text(void *u, const char *s, int n) {
    struct build *b = u;
    if (b->skip || n < 1) return;
    struct node *l = b->now->last;
    if (l && !l->name && l->len + (size_t)n < 1 << 20) {              // expat gives long words in pieces
        char *t = more_room(l->len + (size_t)n + 1);
        memcpy(t, l->text, l->len), memcpy(t + l->len, s, (size_t)n);
        l->text = t, l->len += (size_t)n;
        return;
    }
    if (nnodes++ >= NODES) return;
    struct node *k = more_room(sizeof *k);
    k->text = keep(s, (size_t)n), k->len = (size_t)n;
    hang(b, k);
}
// &nbsp; and its like, in a page of a book: to the letters they stand for
static void plain_names(struct part *p) {
    static const char *k[][2] = {{"nbsp", "\u00a0"}, {"mdash", "—"}, {"ndash", "–"}, {"hellip", "…"}, {"rsquo", "’"}, {"lsquo", "‘"}, {"ldquo", "“"}, {"rdquo", "”"}, {"shy", ""},
        {"copy", "©"}, {"eacute", "é"}, {"egrave", "è"}, {"agrave", "à"}, {"ccedil", "ç"}, {"ouml", "ö"}, {"uuml", "ü"}, {"auml", "ä"}, {"middot", "·"}, {"bull", "•"}, {"deg", "°"}, {"times", "×"}};
    char *o = p->data, *e = p->data + p->n;
    for (char *q = p->data; q < e;) {
        size_t n = 0;
        if (*q == '&')
            while (q + 1 + n < e && n < 12 && isalnum((unsigned char)q[1 + n])) n++;
        if (!n || q + 1 + n >= e || q[1 + n] != ';' || (n < 5 && strstr("&amp;&lt;&gt;&quot;&apos;", g_strndup(q, n + 2)))) {
            *o++ = *q++;
            continue;
        }
        for (size_t i = 0; i < sizeof k / sizeof *k; i++)
            if (strlen(k[i][0]) == n && !memcmp(k[i][0], q + 1, n)) o = stpcpy(o, k[i][1]);
        q += n + 2;
    }
    p->n = (size_t)(o - p->data);
}
static struct node *tree(const struct part *p) {
    struct build b = {.root = more_room(sizeof(struct node))};
    b.now = b.root, b.root->name = keep("", 0);
    if (!p) return b.root;
    b.p = XML_ParserCreate(NULL);
    XML_SetUserData(b.p, &b);
    XML_SetElementHandler(b.p, x_in, x_out);
    XML_SetCharacterDataHandler(b.p, x_text);
    // a part that breaks off still shows what came before the break
    for (size_t at = 0; at < p->n; at += 1 << 20)
        if (XML_Parse(b.p, p->data + at, (int)MIN(p->n - at, 1u << 20), at + (1 << 20) >= p->n && !p->cut) == XML_STATUS_ERROR) break;
    XML_ParserFree(b.p);
    return b.root;
}
static const char *att(const struct node *k, const char *name) {
    if (!k || !k->att) return NULL;
    bool whole = strchr(name, ':') != NULL;
    for (int i = 0; k->att[i]; i += 2) {
        const char *a = k->att[i], *c = whole ? NULL : strchr(a, ':');
        if (!strcmp(c ? c + 1 : a, name)) return k->att[i + 1];
    }
    return NULL;
}
static double num(const char *s, double other) {
    if (!s) return other;
    char *e;
    double v = g_ascii_strtod(s, &e);
    return e == s || !isfinite(v) ? other : v;
}
static struct node *kid(const struct node *k, const char *name) {
    if (k)
        for (struct node *c = k->down; c; c = c->next)
            if (c->name && !strcmp(c->name, name)) return c;
    return NULL;
}
static struct node *way(const struct node *k, const char *path) {       // "a/b/c"
    char p[128];
    snprintf(p, sizeof p, "%s", path);
    struct node *r = (struct node *)k;
    char *save = NULL;
    for (char *t_ = strtok_r(p, "/", &save); t_ && r; t_ = strtok_r(NULL, "/", &save)) r = kid(r, t_);
    return r;
}
static struct node *find(const struct node *k, const char *name) {      // anywhere below
    for (struct node *c = k ? k->down : NULL; c; c = c->next) {
        if (c->name && !strcmp(c->name, name)) return c;
        struct node *r = find(c, name);
        if (r) return r;
    }
    return NULL;
}
static void all_text(const struct node *k, GString *o) {
    for (const struct node *c = k ? k->down : NULL; c; c = c->next) {
        if (c->name) all_text(c, o);
        else g_string_append_len(o, c->text, (gssize)c->len);
    }
}
static bool is(const struct node *k, const char *name) { return k && k->name && !strcmp(k->name, name); }
static bool on(const struct node *k) {                                  // <w:b/> yes, <w:b w:val="0"/> no
    const char *v = att(k, "val");
    return k && (!v || (strcmp(v, "0") && strcmp(v, "false") && strcmp(v, "none")));
}
static long rgb_of(const char *s) {
    if (!s) return -1;
    if (*s == '#') s++;
    return strlen(s) == 6 && strspn(s, "0123456789abcdefABCDEF") == 6 ? strtol(s, NULL, 16) : -1;
}
static struct part *rel(const char *from, const char *id) {             // what rId7 stands for in this part
    static struct { char from[256]; struct node *t; } seen[64];
    static int n;
    if (!id) return NULL;
    struct node *r = NULL;
    for (int i = 0; i < n; i++)
        if (!strcmp(seen[i].from, from)) r = seen[i].t;
    if (!r) {
        char p[300];
        const char *s = strrchr(from, '/');
        snprintf(p, sizeof p, "%.*s_rels/%s.rels", s ? (int)(s - from + 1) : 0, from, s ? s + 1 : from);
        r = kid(tree(part(p)), "Relationships");
        int at = n < 64 ? n++ : 63;
        snprintf(seen[at].from, sizeof seen[at].from, "%s", from);
        seen[at].t = r;
    }
    for (struct node *k = r ? r->down : NULL; k; k = k->next)
        if (k->name && att(k, "Id") && !strcmp(att(k, "Id"), id)) return part_from(from, att(k, "Target"));
    return NULL;
}
static struct part *rel_kind(const char *from, const char *kind) {      // the slide's layout, the layout's master
    rel(from, "");
    char p[300];
    const char *s = strrchr(from, '/');
    snprintf(p, sizeof p, "%.*s_rels/%s.rels", s ? (int)(s - from + 1) : 0, from, s ? s + 1 : from);
    struct node *r = kid(tree(part(p)), "Relationships");
    for (struct node *k = r ? r->down : NULL; k; k = k->next) {
        const char *t = att(k, "Type");
        if (t && g_str_has_suffix(t, kind)) return part_from(from, att(k, "Target"));
    }
    return NULL;
}

// ------------------------------------------------------------------------------------------ pictures
struct feed { const char *p; size_t left; };
static cairo_status_t feed_png(void *u, unsigned char *o, unsigned n) {
    struct feed *f = u;
    if (n > f->left) return CAIRO_STATUS_READ_ERROR;
    memcpy(o, f->p, n);
    f->p += n, f->left -= n;
    return CAIRO_STATUS_SUCCESS;
}
struct oops { struct jpeg_error_mgr m; jmp_buf out; };
static void j_exit(j_common_ptr c) { longjmp(((struct oops *)c->err)->out, 1); }
static void j_quiet(j_common_ptr c, int l) {}
static cairo_surface_t *picture(const struct part *p) {
    if (!p || p->n < 32) return NULL;
    static struct { const struct part *p; cairo_surface_t *s; } had[256];
    static int nhad;
    for (int i = 0; i < nhad; i++)
        if (had[i].p == p) return had[i].s;
    cairo_surface_t *volatile s = NULL;
    if (!memcmp(p->data, "\x89PNG", 4)) {
        const unsigned char *h = (const unsigned char *)p->data;
        double w = h[16] * 16777216. + h[17] * 65536. + h[18] * 256. + h[19], t = h[20] * 16777216. + h[21] * 65536. + h[22] * 256. + h[23];
        if (w * t > 40e6) return NULL;
        struct feed f = {p->data, p->n};
        s = cairo_image_surface_create_from_png_stream(feed_png, &f);
    } else if (!memcmp(p->data, "\xff\xd8", 2)) {
        struct jpeg_decompress_struct c;
        struct oops e;
        c.err = jpeg_std_error(&e.m);
        e.m.error_exit = j_exit, e.m.emit_message = j_quiet;
        jpeg_create_decompress(&c);
        if (!setjmp(e.out)) {
            jpeg_mem_src(&c, (const unsigned char *)p->data, p->n);
            jpeg_read_header(&c, TRUE);
            c.scale_num = 1, c.scale_denom = 1;
            while (c.scale_denom < 8 && MAX(c.image_width, c.image_height) / c.scale_denom > 2400) c.scale_denom *= 2;
            c.out_color_space = JCS_EXT_BGRX;
            if (c.jpeg_color_space == JCS_CMYK || c.jpeg_color_space == JCS_YCCK) longjmp(e.out, 1);
            jpeg_start_decompress(&c);
            s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, (int)c.output_width, (int)c.output_height);
            if (cairo_surface_status(s)) longjmp(e.out, 1);
            unsigned char *px = cairo_image_surface_get_data(s);
            int st = cairo_image_surface_get_stride(s);
            while (c.output_scanline < c.output_height) {
                JSAMPROW r = px + (size_t)c.output_scanline * (size_t)st;
                jpeg_read_scanlines(&c, &r, 1);
            }
            cairo_surface_mark_dirty(s);
        }
        jpeg_destroy_decompress(&c);
    }
    if (s && (cairo_surface_status(s) || cairo_image_surface_get_width(s) < 1)) s = NULL;
    if (nhad < 256) had[nhad].p = p, had[nhad++].s = s;
    return s;
}
static void picture_block(const struct part *p, double w, double h, double indent) {      // logical px, 0: its own
    cairo_surface_t *s = picture(p);
    if (!s) return;
    struct block *k = block_new(R_PIC, 14);
    double iw = cairo_image_surface_get_width(s), ih = cairo_image_surface_get_height(s);
    if (w < 1 || h < 1) w = iw, h = ih;
    k->pic = s, k->pw = (float)w, k->ph = (float)h, k->indent = (float)indent, k->after = 12;
}

// ------------------------------------------------------------------------------------------ Word
struct style { const char *id, *base; struct node *k; };
static struct style *styles;
static int nstyles;
static struct node *numbering;
static int counts[200][9];
struct look { int how; long color; float size; int align, level; float left, before, after; const char *num, *lvl; bool quote; };
static float half(const char *v, float other) { return v ? (float)(num(v, 0) / 2 * 96 / 72) : other; }
static void word_run(struct look *l, const struct node *r) {
    struct node *k;
    static const struct { const char *n; int f; } f[] = {{"b", T_BOLD}, {"i", T_ITALIC}, {"strike", T_STRIKE}, {"u", T_UNDER}};
    for (size_t i = 0; i < 4; i++)
        if ((k = kid(r, f[i].n))) l->how = on(k) ? l->how | f[i].f : l->how & ~f[i].f;
    if ((k = kid(r, "color"))) l->color = rgb_of(att(k, "val"));
    if (l->color == 0) l->color = -1;
    if ((k = kid(r, "sz"))) l->size = half(att(k, "val"), l->size);
    if ((k = kid(r, "vertAlign")) && att(k, "val")) l->how |= !strcmp(att(k, "val"), "superscript") ? T_SUPER : !strcmp(att(k, "val"), "subscript") ? T_SUB : 0;
}
static void word_para(struct look *l, const struct node *p) {
    struct node *k;
    if ((k = kid(p, "jc")) && att(k, "val")) l->align = !strcmp(att(k, "val"), "center") ? 1 : !strcmp(att(k, "val"), "right") || !strcmp(att(k, "val"), "end") ? 2 : 0;
    if ((k = kid(p, "ind"))) l->left = (float)(num(att(k, "left") ? att(k, "left") : att(k, "start"), l->left * 15) / 15);
    if ((k = kid(p, "spacing"))) l->before = (float)(num(att(k, "before"), l->before * 15) / 15), l->after = (float)(num(att(k, "after"), l->after * 15) / 15);
    if ((k = kid(p, "outlineLvl"))) l->level = (int)num(att(k, "val"), -1) + 1;
    if ((k = kid(p, "numPr"))) {
        struct node *n = kid(k, "numId"), *v = kid(k, "ilvl");
        if (n) l->num = att(n, "val");
        if (v) l->lvl = att(v, "val");
    }
}
static void word_style(struct look *l, const char *id, int deep) {
    if (!id || deep > 10) return;
    for (int i = 0; i < nstyles; i++)
        if (!strcmp(styles[i].id, id)) {
            word_style(l, styles[i].base, deep + 1);
            word_para(l, kid(styles[i].k, "pPr"));
            word_run(l, kid(styles[i].k, "rPr"));
            struct node *n = kid(styles[i].k, "name");
            const char *v = att(n, "val");
            if (v && strcasestr(v, "quote")) l->quote = true;
            return;
        }
}
static void word_words(struct block *b, const struct node *p, struct look l, const char *from, int deep);
static const struct part *pics[64];
static double pic_w[64], pic_h[64];
static int npics;
static void word_words(struct block *b, const struct node *p, struct look l, const char *from, int deep) {
    if (deep > 40) return;
    for (struct node *r = p->down; r; r = r->next) {
        if (!r->name || is(r, "del") || is(r, "Fallback") || is(r, "pPr") || is(r, "rPr") || is(r, "instrText")) continue;
        if (is(r, "r")) {
            struct look k = l;
            struct node *pr = kid(r, "rPr"), *st = kid(pr, "rStyle");
            if (st) word_style(&k, att(st, "val"), 0);
            word_run(&k, pr);
            word_words(b, r, k, from, deep + 1);
        } else if (is(r, "t")) {
            for (struct node *t = r->down; t; t = t->next)
                if (!t->name) block_say(b, t->text, t->len, l.how, l.color, fabsf(l.size - b->size) > .1f ? l.size : 0);
        } else if (is(r, "tab")) block_say(b, "\t", 1, l.how, -1, 0);
        else if (is(r, "br") || is(r, "cr")) {
            if (!att(r, "type")) block_say(b, "\n", 1, 0, -1, 0);
        } else if (is(r, "noBreakHyphen")) block_say(b, "-", 1, l.how, l.color, 0);
        else if (is(r, "blip")) {
            struct part *q = rel(from, att(r, "r:embed"));
            if (q && npics < 64) pics[npics++] = q;
        } else if (is(r, "extent") && npics < 64) {
            pic_w[npics] = num(att(r, "cx"), 0) / 9525, pic_h[npics] = num(att(r, "cy"), 0) / 9525;
        } else {
            if (is(r, "hyperlink")) l.how |= T_LINK;
            word_words(b, r, l, from, deep + 1);
            if (is(r, "hyperlink")) l.how &= ~T_LINK;
        }
    }
}
static void word_number(struct block *b, const struct look *l) {
    int id = (int)num(l->num, 0), lv = MIN(MAX((int)num(l->lvl, 0), 0), 8);
    if (id <= 0 || id >= 200) return;
    const char *abs = NULL, *fmt = "bullet";
    for (struct node *k = numbering ? numbering->down : NULL; k; k = k->next)
        if (is(k, "num") && att(k, "numId") && (int)num(att(k, "numId"), 0) == id) abs = att(kid(k, "abstractNumId"), "val");
    float left = 0;
    for (struct node *k = numbering ? numbering->down : NULL; k && abs; k = k->next)
        if (is(k, "abstractNum") && att(k, "abstractNumId") && !strcmp(att(k, "abstractNumId"), abs))
            for (struct node *v = k->down; v; v = v->next)
                if (is(v, "lvl") && (int)num(att(v, "ilvl"), -1) == lv) {
                    fmt = att(kid(v, "numFmt"), "val") ? att(kid(v, "numFmt"), "val") : fmt;
                    left = (float)(num(att(way(v, "pPr/ind"), "left"), 0) / 15);
                }
    if (!strcmp(fmt, "none")) return;
    b->indent = MAX(left, 26.f * (float)(lv + 1));
    int n = ++counts[id][lv];
    for (int i = lv + 1; i < 9; i++) counts[id][i] = 0;
    if (!strcmp(fmt, "bullet")) snprintf(b->mark, sizeof b->mark, "%s", lv % 2 ? "◦" : "•");
    else if (strstr(fmt, "Letter")) snprintf(b->mark, sizeof b->mark, "%c.", (fmt[0] == 'u' ? 'A' : 'a') + (n - 1) % 26);
    else snprintf(b->mark, sizeof b->mark, "%d.", n);
}
static void word_dress(struct block *b, const struct look *l) {
    b->size = l->size, b->align = l->align, b->quote = l->quote;
    b->before = MIN(l->before, 60), b->after = MIN(l->after, 60);
    b->indent = MIN(l->left, 300);
}
static struct look word_plain;
static void word_body(const struct node *body, const char *from, int deep);
static void word_cell(struct block *t, const struct node *c, const char *from) {
    struct block *b = cell_new(t, word_plain.size);
    for (struct node *p = c->down; p; p = p->next) {
        if (!is(p, "p")) continue;
        struct look l = word_plain;
        struct node *pr = kid(p, "pPr");
        word_style(&l, att(kid(pr, "pStyle"), "val"), 0);
        word_para(&l, pr);
        if (b->n) block_say(b, "\n", 1, 0, -1, 0);
        b->align = l.align;
        npics = 0;
        word_words(b, p, l, from, 0);
        npics = 0;
    }
}
static void word_table(const struct node *k, const char *from) {
    int cols = 0, rows = 0;
    for (struct node *r = k->down; r; r = r->next)
        if (is(r, "tr")) {
            int n = 0;
            for (struct node *c = r->down; c; c = c->next)
                if (is(c, "tc")) n += (int)MIN(MAX(num(att(way(c, "tcPr/gridSpan"), "val"), 1), 1), 40);
            cols = MAX(cols, n);
        }
    if (!cols) return;
    struct block *t = block_new(R_TABLE, word_plain.size);
    t->cols = MIN(cols, 40), t->after = 14, t->before = 12;
    for (struct node *r = k->down; r && rows < 500; r = r->next)
        if (is(r, "tr")) {
            int n = 0;
            if (kid(kid(r, "trPr"), "tblHeader")) t->heads = rows + 1;
            for (struct node *c = r->down; c && n < t->cols; c = c->next)
                if (is(c, "tc")) {
                    word_cell(t, c, from);
                    n++;
                    for (int span = (int)MIN(num(att(way(c, "tcPr/gridSpan"), "val"), 1), 40); span > 1 && n < t->cols; span--, n++) cell_new(t, word_plain.size);
                }
            for (; n < t->cols; n++) cell_new(t, word_plain.size);
            rows++;
        }
}
static void word_body(const struct node *body, const char *from, int deep) {
    if (deep > 20) return;
    for (struct node *p = body ? body->down : NULL; p; p = p->next) {
        if (is(p, "tbl")) word_table(p, from);
        else if (is(p, "p")) {
            struct look l = word_plain;
            struct node *pr = kid(p, "pPr"), *st = kid(pr, "pStyle");
            word_style(&l, att(st, "val"), 0);
            word_para(&l, pr);
            struct block *b = block_new(R_WORDS, l.size);
            word_dress(b, &l);
            if (l.num) word_number(b, &l);
            npics = 0;
            memset(pic_w, 0, sizeof pic_w), memset(pic_h, 0, sizeof pic_h);
            word_words(b, p, l, from, 0);
            if (!b->n && npics) P.n--;                                  // only a picture
            int m = npics;
            for (int i = 0; i < m; i++) picture_block(pics[i], pic_w[i], pic_h[i], 0), P.all[P.n - 1].align = l.align;
        } else if (p->name && strcmp(p->name, "sectPr") && strcmp(p->name, "tblPr")) word_body(p, from, deep + 1);
    }
}
static void paper(double w, double left, double right, double top) {     // logical px
    P.b = B, P.paper = true;
    w = MIN(MAX(w, 320), 1300);
    left = MIN(MAX(left, 40), 110), right = MIN(MAX(right, 40), 110);
    P.side = (float)((left + right) / 2);
    P.width = (float)(w - left - right);
    P.top = (float)MIN(MAX(top, 36), 96);
}
_Noreturn static void word(void) {
    struct part *d = part("word/document.xml");
    if (!d)
        for (int i = 0; i < nparts; i++)
            if (g_str_has_prefix(parts[i].name, "word/document")) d = &parts[i];
    if (!d) fail("It looks damaged");
    struct node *st = kid(tree(part("word/styles.xml")), "styles");
    numbering = kid(tree(part("word/numbering.xml")), "numbering");
    for (struct node *k = st ? st->down : NULL; k; k = k->next)
        if (is(k, "style") && att(k, "styleId")) {
            if (!(styles = realloc(styles, (size_t)(nstyles + 1) * sizeof *styles))) _exit(1);
            styles[nstyles++] = (struct style){att(k, "styleId"), att(kid(k, "basedOn"), "val"), k};
        }
    word_plain = (struct look){.color = -1, .size = 13.33f, .after = 0};
    word_para(&word_plain, way(st, "docDefaults/pPrDefault/pPr"));
    word_run(&word_plain, way(st, "docDefaults/rPrDefault/rPr"));
    for (int i = 0; i < nstyles; i++)
        if (is(styles[i].k, "style") && att(styles[i].k, "default") && !strcmp(att(styles[i].k, "default"), "1") && att(styles[i].k, "type") && !strcmp(att(styles[i].k, "type"), "paragraph"))
            word_style(&word_plain, styles[i].id, 0);
    word_plain.num = NULL;
    const char *f = att(way(st, "docDefaults/rPrDefault/rPr/rFonts"), "ascii");
    if (f && strlen(f) < 40 && !strpbrk(f, ",")) snprintf(P.face, sizeof P.face, "%s, Carlito, Liberation Sans, sans-serif", f);
    struct node *body = way(tree(d), "document/body"), *sec = kid(body, "sectPr"), *pg = kid(sec, "pgSz"), *mar = kid(sec, "pgMar");
    paper(num(att(pg, "w"), 12240) / 15, num(att(mar, "left"), 1440) / 15, num(att(mar, "right"), 1440) / 15, num(att(mar, "top"), 1440) / 15);
    word_body(body, d->name, 0);
    rich_show();
}

// ------------------------------------------------------------------------------------------ OpenDocument text
static struct node *odf_auto, *odf_named;
static double len_px(const char *s, double other) {                     // "2.54cm" -> 96
    if (!s) return other;
    char *e;
    double v = g_ascii_strtod(s, &e);
    if (e == s || !isfinite(v)) return other;
    if (!strncmp(e, "cm", 2)) return v / 2.54 * 96;
    if (!strncmp(e, "mm", 2)) return v / 25.4 * 96;
    if (!strncmp(e, "in", 2)) return v * 96;
    if (!strncmp(e, "pt", 2)) return v / 72 * 96;
    if (!strncmp(e, "pc", 2)) return v / 6 * 96;
    return v;
}
static struct node *odf_style(const char *name, const char *family) {
    if (!name) return NULL;
    struct node *in[] = {odf_auto, odf_named};
    for (int i = 0; i < 2; i++)
        for (struct node *k = in[i] ? in[i]->down : NULL; k; k = k->next)
            if (is(k, "style") && att(k, "style:name") && !strcmp(att(k, "style:name"), name) && (!family || !att(k, "family") || !strcmp(att(k, "family"), family))) return k;
    return NULL;
}
static void odf_dress(struct look *l, const char *name, const char *family, int deep) {
    struct node *s = deep > 10 ? NULL : odf_style(name, family);
    if (!s) return;
    odf_dress(l, att(s, "parent-style-name"), family, deep + 1);
    struct node *t = kid(s, "text-properties"), *p = kid(s, "paragraph-properties");
    const char *v;
    if ((v = att(t, "fo:font-weight"))) l->how = !strcmp(v, "normal") ? l->how & ~T_BOLD : l->how | T_BOLD;
    if ((v = att(t, "fo:font-style"))) l->how = !strcmp(v, "normal") ? l->how & ~T_ITALIC : l->how | T_ITALIC;
    if ((v = att(t, "text-underline-style"))) l->how = !strcmp(v, "none") ? l->how & ~T_UNDER : l->how | T_UNDER;
    if ((v = att(t, "text-line-through-style"))) l->how = !strcmp(v, "none") ? l->how & ~T_STRIKE : l->how | T_STRIKE;
    if ((v = att(t, "fo:color"))) l->color = rgb_of(v), l->color = l->color == 0 ? -1 : l->color;
    if ((v = att(t, "fo:font-size"))) l->size = strchr(v, '%') ? l->size * (float)num(v, 100) / 100 : (float)len_px(v, l->size);
    if ((v = att(p, "fo:text-align"))) l->align = !strcmp(v, "center") ? 1 : !strcmp(v, "end") || !strcmp(v, "right") ? 2 : 0;
    l->left = (float)len_px(att(p, "fo:margin-left"), l->left);
    l->before = (float)len_px(att(p, "fo:margin-top"), l->before);
    l->after = (float)len_px(att(p, "fo:margin-bottom"), l->after);
}
static void odf_words(struct block *b, const struct node *p, struct look l, int deep) {
    if (deep > 40) return;
    for (struct node *k = p->down; k; k = k->next) {
        if (!k->name) {
            // white space between the tags is one space
            GString *s = g_string_new(NULL);
            for (size_t i = 0; i < k->len; i++) {
                char c = k->text[i] == '\n' || k->text[i] == '\t' || k->text[i] == '\r' ? ' ' : k->text[i];
                if (c == ' ' && s->len && s->str[s->len - 1] == ' ') continue;
                g_string_append_c(s, c);
            }
            block_say(b, s->str, s->len, l.how, l.color, fabsf(l.size - b->size) > .1f ? l.size : 0);
            g_string_free(s, TRUE);
        } else if (is(k, "s")) {
            for (int i = (int)MIN(num(att(k, "c"), 1), 200); i > 0; i--) block_say(b, " ", 1, l.how, -1, 0);
        } else if (is(k, "tab")) block_say(b, "\t", 1, l.how, -1, 0);
        else if (is(k, "line-break")) block_say(b, "\n", 1, 0, -1, 0);
        else if (is(k, "image")) {
            struct part *q = part_from("content.xml", att(k, "href"));
            if (q && npics < 64) pic_w[npics] = len_px(att(k->up, "svg:width"), 0), pic_h[npics] = len_px(att(k->up, "svg:height"), 0), pics[npics++] = q;
        } else if (!is(k, "note") && !is(k, "annotation") && !is(k, "text-box")) {
            struct look m = l;
            if (is(k, "span")) odf_dress(&m, att(k, "style-name"), "text", 0);
            if (is(k, "a")) m.how |= T_LINK;
            odf_words(b, k, m, deep + 1);
        }
    }
}
static struct look odf_plain;
static bool odf_list_counts(const char *name, int level) {
    struct node *in[] = {odf_auto, odf_named};
    for (int i = 0; i < 2 && name; i++)
        for (struct node *k = in[i] ? in[i]->down : NULL; k; k = k->next)
            if (is(k, "list-style") && att(k, "style:name") && !strcmp(att(k, "style:name"), name))
                for (struct node *v = k->down; v; v = v->next)
                    if ((int)num(att(v, "level"), 0) == level) return is(v, "list-level-style-number");
    return false;
}
static void odf_body(const struct node *body, int depth, const char *mark, int deep) {
    if (deep > 40) return;
    int item = 0;
    const char *list = is(body, "list") ? att(body, "style-name") : NULL;
    static const char *lists[16];
    if (is(body, "list") && depth < 16) lists[depth] = list ? list : depth > 1 ? lists[depth - 1] : NULL;
    for (struct node *k = body ? body->down : NULL; k; k = k->next) {
        if (is(k, "p") || is(k, "h")) {
            struct look l = odf_plain;
            if (is(k, "h")) {
                static const float h[] = {26, 21, 18, 16, 15, 14};
                l.size = h[MIN(MAX((int)num(att(k, "outline-level"), 1), 1), 6) - 1], l.how |= T_BOLD, l.before = 14, l.after = 6;
            }
            odf_dress(&l, att(k, "style-name"), "paragraph", 0);
            struct block *b = block_new(R_WORDS, l.size);
            word_dress(b, &l);
            if (depth) b->indent = 26.f * (float)depth, b->after = MIN(b->after, 5);
            if (depth && mark) snprintf(b->mark, sizeof b->mark, "%s", mark), mark = NULL;
            npics = 0;
            odf_words(b, k, l, 0);
            if (!b->n && npics) P.n--;
            int m = npics;
            for (int i = 0; i < m; i++) picture_block(pics[i], pic_w[i], pic_h[i], 0), P.all[P.n - 1].align = l.align;
        } else if (is(k, "list")) odf_body(k, depth + 1, NULL, deep + 1);
        else if (is(k, "list-item") || is(k, "list-header")) {
            char m[24];
            item++;
            if (depth < 16 && odf_list_counts(lists[depth], depth)) snprintf(m, sizeof m, "%d.", item);
            else snprintf(m, sizeof m, "%s", depth % 2 ? "•" : "◦");
            odf_body(k, depth, m, deep + 1);
        } else if (is(k, "table")) {
            int cols = 0, rows = 0;
            struct node *r;
            for (int pass = 0; pass < 2; pass++) {
                struct block *t = pass ? block_new(R_TABLE, odf_plain.size) : NULL;
                if (t) t->cols = MIN(MAX(cols, 1), 40), t->after = 14, t->before = 12;
                for (struct node *g = k->down; g; g = g->next)
                    for (r = is(g, "table-row") ? g : is(g, "table-header-rows") ? g->down : NULL; r; r = r == g ? NULL : r->next) {
                        if (!is(r, "table-row")) continue;
                        int n = 0;
                        for (struct node *c = r->down; c; c = c->next) {
                            if (!is(c, "table-cell") && !is(c, "covered-table-cell")) continue;
                            if (t && n < t->cols && rows < 500) {
                                struct block *b = cell_new(t, odf_plain.size);
                                for (struct node *q = c->down; q; q = q->next)
                                    if (is(q, "p") || is(q, "h")) {
                                        struct look l = odf_plain;
                                        odf_dress(&l, att(q, "style-name"), "paragraph", 0);
                                        if (b->n) block_say(b, "\n", 1, 0, -1, 0);
                                        b->align = l.align;
                                        npics = 0;
                                        odf_words(b, q, l, 0);
                                    }
                            }
                            n++;
                        }
                        if (t)
                            for (; n < t->cols && rows < 500; n++) cell_new(t, odf_plain.size);
                        if (t && g != r && !rows) t->heads = 1;
                        if (t) rows++;
                        cols = MAX(cols, n);
                    }
            }
        } else if (is(k, "section") || is(k, "index-body") || is(k, "table-of-content")) odf_body(k, depth, mark, deep + 1);
    }
}
static struct node *odf_open(void) {
    struct part *c = part("content.xml");
    if (!c) fail("It looks damaged");
    struct node *d = kid(tree(c), "document-content"), *s = kid(tree(part("styles.xml")), "document-styles");
    odf_auto = kid(d, "automatic-styles"), odf_named = kid(s, "styles");
    return kid(d, "body");
}
_Noreturn static void odt(void) {
    struct node *body = kid(odf_open(), "text"), *page = NULL;
    struct node *s = kid(tree(part("styles.xml")), "document-styles");
    page = find(kid(s, "automatic-styles"), "page-layout-properties");
    odf_plain = (struct look){.color = -1, .size = 16};
    for (struct node *k = odf_named ? odf_named->down : NULL; k; k = k->next)
        if (is(k, "default-style") && att(k, "family") && !strcmp(att(k, "family"), "paragraph")) {
            struct node *t = kid(k, "text-properties");
            odf_plain.size = (float)len_px(att(t, "fo:font-size"), 16);
            const char *f = att(kid(odf_style("Standard", "paragraph"), "text-properties"), "style:font-name");
            if (!f) f = att(t, "style:font-name");
            if (f && strlen(f) < 40 && !strpbrk(f, ",")) snprintf(P.face, sizeof P.face, "%s, Carlito, Liberation Sans, sans-serif", f);
        }
    paper(len_px(att(page, "fo:page-width"), 816), len_px(att(page, "fo:margin-left"), 76), len_px(att(page, "fo:margin-right"), 76), len_px(att(page, "fo:margin-top"), 76));
    odf_body(body, 0, NULL, 0);
    rich_show();
}

// ------------------------------------------------------------------------------------------ a book
static void book(const struct node *k, struct block **b, int how, int depth, const char *from, int deep) {
    if (deep > 60) return;
    for (struct node *c = k->down; c; c = c->next) {
        if (!c->name) {
            size_t i = 0;
            while (i < c->len && isspace((unsigned char)c->text[i])) i++;
            if (i == c->len && !*b) continue;
            if (!*b) *b = block_new(R_WORDS, 17), (*b)->after = 10, (*b)->indent = 24.f * (float)depth;
            GString *s = g_string_new(NULL);
            for (size_t j = 0; j < c->len; j++) {
                char q = isspace((unsigned char)c->text[j]) ? ' ' : c->text[j];
                if (q == ' ' && (s->len ? s->str[s->len - 1] == ' ' : !(*b)->n || (*b)->text[(*b)->n - 1] == ' ')) continue;
                g_string_append_c(s, q);
            }
            block_say(*b, s->str, s->len, how, -1, 0);
            g_string_free(s, TRUE);
            continue;
        }
        const char *n = c->name;
        if (!strcmp(n, "head") || !strcmp(n, "script") || !strcmp(n, "style")) continue;
        if (!strcmp(n, "img") || !strcmp(n, "image")) {
            picture_block(part_from(from, att(c, "src") ? att(c, "src") : att(c, "href")), 0, 0, 0);
            if (P.n) P.all[P.n - 1].align = 1;
            *b = NULL;
            continue;
        }
        if (!strcmp(n, "br")) {
            if (*b) block_say(*b, "\n", 1, 0, -1, 0);
            continue;
        }
        bool head = n[0] == 'h' && n[1] >= '1' && n[1] <= '6' && !n[2];
        bool stands = head || strstr(" p div li ul ol blockquote section article body html table tr td th figure hr pre dt dd header footer nav aside ", g_strdup_printf(" %s ", n));
        int h = how | (!strcmp(n, "b") || !strcmp(n, "strong") ? T_BOLD : !strcmp(n, "i") || !strcmp(n, "em") ? T_ITALIC : !strcmp(n, "a") ? T_LINK : !strcmp(n, "code") ? T_CODE :
                      !strcmp(n, "sup") ? T_SUPER : !strcmp(n, "sub") ? T_SUB : 0);
        if (!stands) {
            book(c, b, h, depth, from, deep + 1);
            continue;
        }
        *b = NULL;
        if (!strcmp(n, "hr")) {
            block_new(R_RULE, 14)->after = 16;
            continue;
        }
        if (head) {
            static const float z[] = {30, 25, 21, 18, 17, 17};
            *b = block_new(R_WORDS, z[n[1] - '1']);
            (*b)->weight = 700, (*b)->before = 18, (*b)->after = 12;
        } else if (!strcmp(n, "li")) {
            *b = block_new(R_WORDS, 17);
            (*b)->indent = 24.f * (float)MAX(depth, 1), (*b)->after = 5;
            snprintf((*b)->mark, sizeof (*b)->mark, "•");
        }
        struct block *own = *b;
        int first = P.n;
        book(c, b, h, depth + (!strcmp(n, "ul") || !strcmp(n, "ol") || !strcmp(n, "blockquote")), from, deep + 1);
        if (!strcmp(n, "blockquote"))
            for (int i = first; i < P.n; i++) P.all[i].quote = true;
        (void)own;
        *b = NULL;
    }
}
_Noreturn static void epub(void) {
    struct part *o = part_from("", att(find(tree(part("META-INF/container.xml")), "rootfile"), "full-path"));
    struct node *pk = kid(tree(o), "package"), *man = kid(pk, "manifest"), *spine = kid(pk, "spine");
    if (!o || !man || !spine) fail("It looks damaged");
    GString *title = g_string_new(NULL), *who = g_string_new(NULL);
    all_text(way(pk, "metadata/title"), title), all_text(way(pk, "metadata/creator"), who);
    paper(760, 84, 84, 64);
    snprintf(P.face, sizeof P.face, "Liberation Serif, serif");
    int chapters = 0;
    double t = now_s();
    for (struct node *i = spine->down; i; i = i->next) {
        const char *id = att(i, "idref");
        if (!is(i, "itemref") || !id) continue;
        for (struct node *m = man->down; m; m = m->next)
            if (is(m, "item") && att(m, "id") && !strcmp(att(m, "id"), id)) {
                struct part *c = part_from(o->name, att(m, "href"));
                struct block *b = NULL;
                if (c) plain_names(c);
                if (c && now_s() - t < 1.5) book(tree(c), &b, 0, 0, c->name, 0);
                chapters++;
            }
    }
    // the last word on what it is called: the book's own title
    if (title->len) say(B_TITLE, 0, 0, 0, 0, title->str);
    if (who->len) P.facts = 1, facts("%s · %d parts", who->str, chapters);
    // block pointers move while they're made; a block with nothing in it leaves a gap
    int n = 0;
    for (int i = 0; i < P.n; i++)
        if (P.all[i].n || P.all[i].kind != R_WORDS) P.all[n++] = P.all[i];
    P.n = n;
    rich_show();
}

// ------------------------------------------------------------------------------------------ sheets
struct cell { int c; const char *s; bool num, bold; long ground; };
struct line { int no, n, room, sheet; struct cell *c; const char *title; };      // title: a sheet's name, above its rows
struct sheet { int cols; double *w; };
static struct line *lines;
static int nlines, room_lines;
static struct sheet sheets[64];
static int nsheets;
static struct roll R;
#define MOST_LINES 200000
#define MOST_COLS 200
#define CELL_H 27.0
#define CELL_TOP 0.0
static struct line *line_new(int no, const char *title) {
    if (nlines >= MOST_LINES) return NULL;
    if (nlines == room_lines && !(lines = realloc(lines, (size_t)(room_lines = room_lines * 2 + 256) * sizeof *lines))) _exit(1);
    struct line *l = &lines[nlines++];
    *l = (struct line){.no = no, .sheet = nsheets - 1, .title = title};
    return l;
}
static struct line *line_title(const char *s) {      // with room over it
    line_new(-1, "");
    return line_new(-1, s);
}
static struct cell *cell(struct line *l, int c, const char *s, bool number) {
    static struct cell none;
    if (!l || c < 0 || c >= MOST_COLS) return &none;
    if (l->n == l->room && !(l->c = realloc(l->c, (size_t)(l->room = l->room * 2 + 8) * sizeof *l->c))) _exit(1);
    l->c[l->n] = (struct cell){c, s, number, false, -1};
    if (l->sheet >= 0) sheets[l->sheet].cols = MAX(sheets[l->sheet].cols, c + 1);
    return &l->c[l->n++];
}
static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static void use(cairo_t *cr, struct rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }
static PangoLayout *brush(cairo_t *cr, double px, int weight) {
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(B->font);
    pango_font_description_set_absolute_size(f, px * PANGO_SCALE);
    pango_font_description_set_weight(f, (PangoWeight)weight);
    pango_layout_set_font_description(l, f);
    pango_font_description_free(f);
    pango_layout_set_single_paragraph_mode(l, TRUE);
    pango_layout_set_ellipsize(l, PANGO_ELLIPSIZE_END);
    return l;
}
static void put(cairo_t *cr, PangoLayout *l, const char *s, double x, double mid, double w, int align) {
    pango_layout_set_width(l, -1);
    pango_layout_set_text(l, s, (int)MIN(strlen(s), 300u));
    int tw, th;
    pango_layout_get_size(l, &tw, &th);
    double a = (double)tw / PANGO_SCALE;
    if (a > w) pango_layout_set_width(l, (int)(w * PANGO_SCALE)), a = w;
    cairo_move_to(cr, x + (align == 2 ? w - a : align == 1 ? (w - a) / 2 : 0), mid - (double)th / PANGO_SCALE / 2);
    pango_cairo_show_layout(cr, l);
}
static double side;           // the row numbers' width
static void sheet_paint(cairo_t *cr, double top) {
    double z = B->scale, w = R.w / z, h = R.h / z;
    struct rgb g = blend(B->bg, B->surface, .2f), edge = blend(g, B->surface, .75f), soft = blend(B->muted, B->fg, .15f);
    use(cr, g, 1);
    cairo_paint(cr);
    cairo_scale(cr, z, z);
    top /= z;
    PangoLayout *plain = brush(cr, 13.5, 450), *bold = brush(cr, 13.5, 680), *tiny = brush(cr, 11.5, 500), *big = brush(cr, 17, 700);
    pango_layout_set_attributes(plain, NULL);
    use(cr, edge, 1);
    cairo_rectangle(cr, 0, 0, side, h);
    cairo_fill(cr);
    for (int i = MAX(0, (int)(top / CELL_H)); i < nlines; i++) {
        double y = i * CELL_H - top, mid = y + CELL_H / 2;
        if (y > h) break;
        const struct line *l = &lines[i];
        const struct sheet *s = l->sheet >= 0 ? &sheets[l->sheet] : NULL;
        if (l->title) {
            use(cr, g, 1);
            cairo_rectangle(cr, 0, y, w, CELL_H);
            cairo_fill(cr);
            use(cr, blend(B->accent, B->fg, .25f), 1);
            put(cr, big, l->title, 14, mid - 5, w - 28, 0);
            continue;
        }
        if (l->no == 0) {                                          // A, B, C
            use(cr, edge, 1);
            cairo_rectangle(cr, 0, y, w, CELL_H);
            cairo_fill(cr);
        }
        char no[16];
        snprintf(no, sizeof no, "%d", l->no);
        use(cr, soft, .8);
        if (l->no > 0) put(cr, tiny, no, 4, mid, side - 12, 2);
        double x = side;
        int k = 0;
        for (int c = 0; s && c < s->cols && x < w; x += s->w[c++]) {
            if (l->no == 0) {
                char a[4] = "";
                if (c >= 26) a[0] = (char)('A' + c / 26 - 1), a[1] = (char)('A' + c % 26);
                else a[0] = (char)('A' + c);
                use(cr, soft, .8);
                put(cr, tiny, a, x, mid, s->w[c], 1);
            } else {
                while (k < l->n && l->c[k].c < c) k++;
                if (k < l->n && l->c[k].c == c && l->c[k].s) {
                    const struct cell *q = &l->c[k];
                    double room = s->w[c];
                    // words run on over empty cells, the way sheets do it
                    if (!q->num)
                        for (int e = c + 1, j = k + 1; e < s->cols && !(j < l->n && l->c[j].c == e); e++) room += s->w[e];
                    if (q->ground >= 0) {
                        struct rgb a = {(float)(q->ground >> 16 & 255) / 255, (float)(q->ground >> 8 & 255) / 255, (float)(q->ground & 255) / 255};
                        use(cr, blend(g, a, .34f), 1);
                        cairo_rectangle(cr, x, y, s->w[c], CELL_H);
                        cairo_fill(cr);
                    }
                    cairo_save(cr);
                    cairo_rectangle(cr, x, y, room, CELL_H);
                    cairo_clip(cr);
                    use(cr, q->num ? blend(B->fg, B->accent, .22f) : B->fg, 1);
                    put(cr, q->bold ? bold : plain, q->s, x + 8, mid, MAX(4, room - 16), q->num ? 2 : 0);
                    cairo_restore(cr);
                }
            }
            use(cr, B->fg, .07);
            cairo_rectangle(cr, x + s->w[c] - 1, y, 1, CELL_H);
            cairo_fill(cr);
        }
        use(cr, B->fg, .07);
        cairo_rectangle(cr, 0, y + CELL_H - 1, w, 1);
        cairo_fill(cr);
    }
    g_object_unref(plain), g_object_unref(bold), g_object_unref(tiny), g_object_unref(big);
}
_Noreturn static void sheets_show(int rows, bool more_rows) {
    double z = B->scale;
    if (!rows) fail("Empty");
    cairo_t *cr = cairo_create(cairo_image_surface_create(CAIRO_FORMAT_RGB24, 1, 1));
    PangoLayout *plain = brush(cr, 13.5, 600);
    int most = 0, seen[64] = {0};
    for (int i = 0; i < nsheets; i++) {
        sheets[i].cols = MAX(sheets[i].cols, 1);
        sheets[i].w = calloc((size_t)sheets[i].cols, sizeof(double));
        if (!sheets[i].w) _exit(1);
        for (int c = 0; c < sheets[i].cols; c++) sheets[i].w[c] = 64;
    }
    for (int i = 0; i < nlines; i++) {
        most = MAX(most, lines[i].no);
        int s = lines[i].sheet;
        if (s < 0 || seen[s]++ > 150) continue;
        for (int k = 0; k < lines[i].n; k++) {
            const struct cell *q = &lines[i].c[k];
            if (!q->s) continue;
            bool runs = !q->num && k == lines[i].n - 1 && lines[i].n == 1;      // a title over the table doesn't widen its column
            int tw;
            pango_layout_set_width(plain, -1);
            pango_layout_set_text(plain, q->s, (int)MIN(strlen(q->s), 60u));
            pango_layout_get_pixel_size(plain, &tw, NULL);
            sheets[s].w[q->c] = MAX(sheets[s].w[q->c], MIN(tw + 18, runs ? 120 : 300));
        }
    }
    side = snprintf(NULL, 0, "%d", most) * 8 + 24;
    double wide = 0;
    for (int i = 0; i < nsheets; i++) {
        double w = side;
        for (int c = 0; c < sheets[i].cols; c++) w += sheets[i].w[c];
        wide = MAX(wide, w);
    }
    R = (struct roll){.b = B, .paint = sheet_paint, .total = nlines * CELL_H * z};
    R.w = grid(B, MIN(MAX(wide, 480) * z, B->maxw));
    R.h = grid(B, MIN(B->maxh, MAX(R.total, 90 * z) + z));
    say(B_SIZE, R.w, R.h, R.total > R.h + 1 ? F_SCROLLS : 0, 0, NULL);
    if (nsheets > 1) facts("%d sheets · %s%s rows", nsheets, more_rows ? "more than " : "", commas(rows));
    else facts(rows == 1 ? "%s%s row" : "%s%s rows", more_rows ? "More than " : "", commas(rows));
    R.stale = true;
    roll_run(&R);
}
static bool sheet_new(const char *name, bool many) {
    if (nsheets >= 64) return false;
    sheets[nsheets++] = (struct sheet){0};
    if (many) line_title(name && *name ? name : "Sheet");
    line_new(0, NULL);
    return true;
}
static void date_words(double days, bool clock, bool day, char *o, size_t n) {
    // counted from the last day of 1899, the way sheets do
    time_t t = (time_t)llround((days - 25569) * 86400);
    struct tm a;
    gmtime_r(&t, &a);
    strftime(o, n, day && clock ? "%b %-d, %Y %-I:%M %p" : day ? "%b %-d, %Y" : "%-I:%M %p", &a);
}
static void xlsx(void) {
    struct node *st = kid(tree(part("xl/styles.xml")), "styleSheet"), *wb = kid(tree(part("xl/workbook.xml")), "workbook"), *ss = kid(tree(part("xl/sharedStrings.xml")), "sst");
    // how each style writes its numbers: 0 as they are, 1 a date, 2 a time, 3 both, 4 and 7 percent, 5 money or two places, 6 whole with commas
    int nf = 0;
    struct { char how; bool bold; long ground; char money[8]; } *xf = NULL;
    struct node *fills = kid(st, "fills"), *fonts = kid(st, "fonts");
    for (struct node *k = way(st, "cellXfs") ? way(st, "cellXfs")->down : NULL; k; k = k->next) {
        if (!is(k, "xf")) continue;
        if (!(xf = realloc(xf, (size_t)(nf + 1) * sizeof *xf))) _exit(1);
        int id = (int)num(att(k, "numFmtId"), 0), how = 0;
        const char *code = NULL;
        for (struct node *m = kid(st, "numFmts") ? kid(st, "numFmts")->down : NULL; m; m = m->next)
            if (is(m, "numFmt") && (int)num(att(m, "numFmtId"), -1) == id) code = att(m, "formatCode");
        xf[nf].money[0] = 0;
        if (code) {
            char c[80] = "";
            size_t j = 0;
            for (const char *p = code; *p && *p != ';' && j < sizeof c - 1; p++) {
                if (*p == '"') {
                    for (p++; *p && *p != '"'; p++)
                        if (strchr("$", *p) || (unsigned char)*p > 127) { if (strlen(xf[nf].money) < 6) strncat(xf[nf].money, p, 1); }
                    if (!*p) break;
                } else if (*p == '[') {
                    if (p[1] == '$') for (const char *q = p + 2; *q && *q != '-' && *q != ']' && strlen(xf[nf].money) < 6; q++) strncat(xf[nf].money, q, 1);
                    while (*p && *p != ']') p++;
                    if (!*p) break;
                } else if (*p == '\\' && p[1]) p++;
                else {
                    if (*p == '$') snprintf(xf[nf].money, sizeof xf[nf].money, "$");
                    c[j++] = *p;
                }
            }
            bool day = strpbrk(c, "dDyY"), clock = strpbrk(c, "hH");
            how = strcasecmp(c, "General") == 0 ? 0 : day && clock ? 3 : day ? 1 : clock ? 2 : strchr(c, '%') ? strchr(c, '.') ? 7 : 4 : strstr(c, "0.00") ? 5 : strstr(c, "#,##0") ? 6 : 0;
        } else how = (id >= 14 && id <= 17) ? 1 : id >= 18 && id <= 21 ? 2 : id == 22 ? 3 : id == 9 ? 4 : id == 10 ? 7 : id == 4 || id == 2 || id == 44 || id == 39 || id == 40 ? 5 : id == 3 || id == 37 || id == 38 ? 6 : 0;
        xf[nf].how = (char)how;
        int i = (int)num(att(k, "fontId"), 0);
        struct node *f = fonts ? fonts->down : NULL;
        for (; f && i > 0; f = f->next) i -= is(f, "font");
        xf[nf].bold = f && kid(f, "b") && on(kid(f, "b"));
        i = (int)num(att(k, "fillId"), 0);
        f = fills ? fills->down : NULL;
        for (; f && i > 0; f = f->next) i -= is(f, "fill");
        const char *a = att(way(f, "patternFill/fgColor"), "rgb");
        xf[nf].ground = a && strlen(a) == 8 ? rgb_of(a + 2) : -1;
        nf++;
    }
    const char **shared = NULL;
    int nshared = 0, room = 0;
    for (struct node *k = ss ? ss->down : NULL; k; k = k->next) {
        if (!is(k, "si")) continue;
        if (nshared == room && !(shared = realloc(shared, (size_t)(room = room * 2 + 1024) * sizeof *shared))) _exit(1);
        GString *s = g_string_new(NULL);
        struct node *t = kid(k, "t");
        if (t) all_text(t, s);
        else
            for (struct node *r = k->down; r; r = r->next)
                if (is(r, "r")) all_text(kid(r, "t"), s);
        shared[nshared++] = g_string_free(s, FALSE);
    }
    int many = 0, rows = 0;
    bool cut_ = false;
    struct node *list = kid(wb, "sheets");
    for (struct node *k = list ? list->down : NULL; k; k = k->next) many += is(k, "sheet") && !(att(k, "state") && strcmp(att(k, "state"), "visible"));
    double t0 = now_s();
    for (struct node *k = list ? list->down : NULL; k; k = k->next) {
        if (!is(k, "sheet") || (att(k, "state") && strcmp(att(k, "state"), "visible"))) continue;
        struct part *p = rel("xl/workbook.xml", att(k, "r:id"));
        if (!p) continue;
        if (now_s() - t0 > 2 || !sheet_new(att(k, "name"), many > 1)) { cut_ = true; break; }
        if (p->n > 8u << 20) p->n = 8u << 20, p->cut = true;
        cut_ |= p->cut;
        struct node *d = way(tree(p), "worksheet/sheetData");
        int last = 0;
        for (struct node *r = d ? d->down : NULL; r; r = r->next) {
            if (!is(r, "row")) continue;
            int no = (int)num(att(r, "r"), last + 1);
            for (int gap = last + 1; gap < no && gap < last + 40; gap++) line_new(gap, NULL);
            last = no;
            struct line *l = line_new(no, NULL);
            rows++;
            int at = 0;
            for (struct node *c = r->down; c; c = c->next) {
                if (!is(c, "c")) continue;
                const char *ref = att(c, "r"), *t = att(c, "t");
                if (t && !strcmp(t, "n")) t = NULL;
                if (ref) for (at = 0; isalpha((unsigned char)*ref); ref++) at = MIN(at * 26 + toupper((unsigned char)*ref) - 'A' + 1, 100000);
                else at++;
                GString *s = g_string_new(NULL);
                all_text(t && !strcmp(t, "inlineStr") ? kid(c, "is") : kid(c, "v"), s);
                int x = (int)num(att(c, "s"), -1);
                bool ok = x >= 0 && x < nf, number = false;
                char *o = NULL;
                if (t && !strcmp(t, "s")) {
                    int i = atoi(s->str);
                    o = i >= 0 && i < nshared ? (char *)shared[i] : NULL;
                } else if (t && !strcmp(t, "b")) o = *s->str == '1' ? "Yes" : "No";
                else if (s->len && !t) {
                    double v = num(s->str, 0);
                    int how = ok ? xf[x].how : 0;
                    char b[64];
                    number = true;
                    if (how >= 1 && how <= 3 && v > -1e6 && v < 3e6) date_words(v, how != 1, how != 2, b, sizeof b);
                    else if (how == 4 || how == 7) snprintf(b, sizeof b, "%.*f%%", how == 4 ? 0 : 1, v * 100);
                    else if (how == 5 || how == 6) {
                        double q = fabs(v);
                        long whole = q < 9e15 ? (long)q : 0;
                        int cents = how == 5 ? (int)lround((q - (double)whole) * 100) : 0;
                        if (cents == 100) whole++, cents = 0;
                        if (how == 6) whole = q < 9e15 ? lround(q) : 0;
                        snprintf(b, sizeof b, how == 5 ? "%s%s%s.%02d" : "%s%s%s", v < 0 ? "-" : "", xf[x].money, commas(whole), cents);
                    } else snprintf(b, sizeof b, "%.10g", v);
                    o = strdup(b);
                } else o = s->len ? s->str : NULL;
                if (o || (ok && xf[x].ground >= 0)) {
                    struct cell *q = cell(l, at - 1, o ? o : "", number);
                    if (ok) q->bold = xf[x].bold, q->ground = xf[x].ground;
                }
            }
        }
    }
    sheets_show(rows, cut_);
}
static void ods(void) {
    struct node *body = kid(odf_open(), "spreadsheet");
    int many = 0, rows = 0;
    for (struct node *k = body ? body->down : NULL; k; k = k->next) many += is(k, "table");
    for (struct node *k = body ? body->down : NULL; k; k = k->next) {
        if (!is(k, "table") || !sheet_new(att(k, "table:name"), many > 1)) continue;
        int no = 0, blank = 0;
        for (struct node *g = k->down; g; g = g->next)
            for (struct node *r = is(g, "table-row") ? g : g->name && (strstr(g->name, "rows") || strstr(g->name, "row-group")) ? g->down : NULL; r; r = r == g ? NULL : r->next) {
                if (!is(r, "table-row")) continue;
                int times = (int)MIN(MAX(num(att(r, "number-rows-repeated"), 1), 1), 1100000), at = 0;
                struct cell tmp[MOST_COLS];
                int n = 0;
                for (struct node *c = r->down; c && at < MOST_COLS; c = c->next) {
                    if (!is(c, "table-cell") && !is(c, "covered-table-cell")) continue;
                    int again = (int)MIN(MAX(num(att(c, "number-columns-repeated"), 1), 1), 20000);
                    if (kid(c, "p")) {
                        GString *s = g_string_new(NULL);
                        for (struct node *p = c->down; p; p = p->next)
                            if (is(p, "p")) {
                                if (s->len) g_string_append_c(s, ' ');
                                all_text(p, s);
                            }
                        const char *t = att(c, "value-type");
                        struct look l = {.color = -1};
                        odf_dress(&l, att(c, "style-name"), "table-cell", 0);
                        long ground = rgb_of(att(kid(odf_style(att(c, "style-name"), "table-cell"), "table-cell-properties"), "fo:background-color"));
                        for (int i = 0; i < again && at + i < MOST_COLS; i++) tmp[n++] = (struct cell){at + i, s->str, t && strcmp(t, "string"), l.how & T_BOLD, ground};
                    }
                    at += again;
                }
                if (!n) {
                    blank += times;
                    continue;
                }
                for (int i = 0; i < MIN(blank, 40); i++) line_new(no + 1 + i, NULL);
                no += blank, blank = 0;
                for (int i = 0; i < MIN(times, 1000); i++) {
                    struct line *l = line_new(++no, NULL);
                    rows++;
                    for (int c = 0; c < n; c++) *cell(l, tmp[c].c, tmp[c].s, tmp[c].num) = tmp[c];
                }
            }
    }
    sheets_show(rows, false);
}
static void csv(void) {
    size_t n = 0, want = (size_t)MIN(B->size, 8 << 20);
    char *t = malloc(want + 2);
    while (t && n < want) {
        ssize_t r = pread(B->file, t + n, want - n, (off_t)n);
        if (r <= 0) break;
        n += (size_t)r;
    }
    if (!t || !n) fail("Empty");
    t[n] = 0;
    bool wide = n > 2 && (!memcmp(t, "\xff\xfe", 2) || !memcmp(t, "\xfe\xff", 2));
    if (wide || !g_utf8_validate(t, (gssize)n, NULL)) {
        gsize got = 0;
        char *o = g_convert_with_fallback(wide ? t + 2 : t, (gssize)(wide ? (n - 2) / 2 * 2 : n), "UTF-8", !wide ? "WINDOWS-1252" : t[0] == '\xff' ? "UTF-16LE" : "UTF-16BE", "?", NULL, &got, NULL);
        if (o) t = o, n = got;
    }
    char *p = t, *e = t + n;
    if (n > 3 && !memcmp(p, "\xef\xbb\xbf", 3)) p += 3;
    // what stands between the values: whatever the first line has most of
    int c[4] = {0};
    for (char *q = p; q < e && *q != '\n'; q++) c[0] += *q == ',', c[1] += *q == ';', c[2] += *q == '\t', c[3] += *q == '|';
    int best = 0;
    for (int i = 1; i < 4; i++)
        if (c[i] > c[best]) best = i;
    char sep = !strcmp(B->ext, "tsv") ? '\t' : ",;\t|"[best];
    sheet_new(NULL, false);
    int no = 0;
    while (p < e && nlines < MOST_LINES) {
        struct line *l = line_new(++no, NULL);
        for (int k = 0;; k++) {
            char *from = p, *to = p;
            bool quoted = p < e && *p == '"';
            if (quoted) {
                for (p++, from = p, to = p; p < e; p++) {
                    if (*p == '"' && p[1] == '"') p++;
                    else if (*p == '"') {
                        p++;
                        break;
                    }
                    *to++ = *p == '\n' ? ' ' : *p;
                }
                while (p < e && *p != sep && *p != '\n') p++;
            } else {
                while (p < e && *p != sep && *p != '\n') p++;
                to = p > from && p[-1] == '\r' ? p - 1 : p;
            }
            bool end = p >= e || *p == '\n';
            p++;
            *to = 0;
            if (to > from) {
                char *x;
                g_ascii_strtod(from, &x);
                cell(l, k, from, x > from && (!*x || !strcmp(x, "%")))->bold = no == 1;
            }
            if (end) break;
        }
    }
    sheets_show(no, B->size > (int64_t)want || nlines >= MOST_LINES);
}
#include "slides.h"

EXPORT void peek_run(struct box *b) {
    B = b;
    if (!strcmp(b->ext, "csv") || !strcmp(b->ext, "tsv")) csv();
    unzip();
    if (!nparts) fail(b->nhead > 4 && !memcmp(b->head, "\xd0\xcf\x11\xe0", 4) ? "It's locked with a password" : "It looks damaged");
    if (part("xl/workbook.xml")) xlsx();
    if (part("ppt/presentation.xml")) pptx();
    if (part("META-INF/container.xml") && !part("content.xml")) epub();
    if (part("content.xml")) {
        struct node *body = odf_open();
        if (kid(body, "spreadsheet")) ods();
        if (kid(body, "presentation") || kid(body, "drawing")) odp();
        odt();
    }
    word();
}
