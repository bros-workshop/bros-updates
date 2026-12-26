// words.c - plain text, code in color, and Markdown.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "rich.h"

#include <errno.h>
#include <fcntl.h>
#include <md4c.h>
#include <pango/pangocairo.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MOST (8u << 20)             // bytes of a file that are read
#define COLORED (400u << 10)        // bytes of it that get color
#define LONGEST_NOTE ((size_t)8000)  // one paragraph of a note, bytes
static struct box *B;
static char *t;
static size_t n;
static bool cut_short;

// ------------------------------------------------------------------------------------------ the file as clean UTF-8
static void read_all(void) {
    size_t want = (size_t)MIN(B->size > 0 ? B->size : (int64_t)MOST, (int64_t)MOST), have = 0;
    char *raw = malloc(want + 1);
    if (!raw) fail("");
    while (have < want) {
        ssize_t r = pread(B->file, raw + have, want - have, (off_t)have);
        if (r <= 0) break;
        have += (size_t)r;
    }
    cut_short = B->size > (int64_t)have;
    const char *from = NULL;
    size_t skip = 0;
    if (have >= 2 && !memcmp(raw, "\xff\xfe", 2)) from = "UTF-16LE", skip = 2;
    else if (have >= 2 && !memcmp(raw, "\xfe\xff", 2)) from = "UTF-16BE", skip = 2;
    else if (have >= 3 && !memcmp(raw, "\xef\xbb\xbf", 3)) skip = 3;
    const char *bad;
    if (!from && !g_utf8_validate(raw + skip, (gssize)(have - skip), &bad) && raw + have - bad > 4) from = "WINDOWS-1252";
    if (from) {
        gsize got = 0;
        char *o = g_convert_with_fallback(raw + skip, (gssize)(skip == 2 ? (have - skip) / 2 * 2 : have - skip), "UTF-8", from, "?", NULL, &got, NULL);
        if (o) free(raw), raw = o, have = got, skip = 0;
    }
    t = malloc(have + 2);
    if (!t) fail("");
    for (size_t i = skip; i < have; i++) {
        unsigned char c = (unsigned char)raw[i];
        if (c == '\r') {
            if (i + 1 >= have || raw[i + 1] != '\n') t[n++] = '\n';
        } else if (c == 27 && i + 1 < have && raw[i + 1] == '[') {          // a log's own colors
            for (i += 2; i < have && !((unsigned char)raw[i] >= 0x40 && (unsigned char)raw[i] <= 0x7e); i++) {}
        } else t[n++] = c >= 32 || c == '\n' || c == '\t' ? (char)c : ' ';
    }
    free(raw);
    const char *end;
    while (!g_utf8_validate(t, (gssize)n, &end)) {                         // what's left over: a last character cut in half
        size_t at = (size_t)(end - t);
        if (n - at <= 4) n = at;
        else t[at] = '?';
    }
    t[n] = 0;
}

// ------------------------------------------------------------------------------------------ rows of code
struct row { uint32_t a, n, line; };          // line 0: goes on from the row before
static struct row *rows;
static int nrows, room_rows, lines;
static double cw, lh, padx, pady, gutter;
static int cols;
static bool numbers;
static struct roll R;

static int columns_of(gunichar c, int at) { return c == '\t' ? 4 - at % 4 : g_unichar_iszerowidth(c) ? 0 : g_unichar_iswide(c) ? 2 : 1; }
static void add_row(size_t a, size_t len, int line) {
    if (nrows == room_rows && !(rows = realloc(rows, (size_t)(room_rows = room_rows * 2 + 1024) * sizeof *rows))) _exit(1);
    rows[nrows++] = (struct row){(uint32_t)a, (uint32_t)len, (uint32_t)line};
}
static void break_rows(void) {
    nrows = lines = 0;
    for (size_t i = 0; i < n;) {
        char *e = memchr(t + i, '\n', n - i);
        size_t z = e ? (size_t)(e - t) : n, a = i, gap = 0;
        int at = 0, line = ++lines;
        for (size_t j = i; j < z;) {
            int w = columns_of(g_utf8_get_char(t + j), at);
            if (at + w > cols && j > a) {
                size_t to = gap > a && j - gap < 30 ? gap : j;
                add_row(a, to - a, line);
                line = 0, a = to, at = 0, gap = 0, j = to;
                continue;
            }
            at += w;
            j = (size_t)(g_utf8_next_char(t + j) - t);
            if (t[j - 1] == ' ' || t[j - 1] == ',' || t[j - 1] == ';') gap = j;
        }
        add_row(a, z - a, line);
        i = z + 1;
    }
}

// color, from bat: the same text with its colors in between
struct tint { uint32_t a; uint8_t c; };
static struct tint *tints;
static size_t ntints, room_tints, tinted;     // tinted: how far the colors have come, bytes
static int bat_fd = -1;
static char esc[32];
static int nesc = -1;
static uint8_t now_c;
static void bat_start(void) {
    size_t len = MIN(n, COLORED);
    while (len < n && len && t[len - 1] != '\n') len--;
    int in[2], out[2];
    if (!len || access("/bat", X_OK) || pipe2(in, O_CLOEXEC) || pipe2(out, O_CLOEXEC)) return;
    signal(SIGCHLD, SIG_IGN);
    if (!fork()) {
        dup2(in[0], 0), dup2(out[1], 1), dup2(open("/dev/null", O_WRONLY), 2);
        signal(SIGCHLD, SIG_DFL);
        char *none[] = {"HOME=/tmp", NULL};      // an empty place of its own; bat won't start without one
        execle("/bat", "bat", "--color=always", "--theme=base16", "--style=plain", "--paging=never", "--wrap=never", "--tabs=0", "--file-name", B->name, "-", NULL, none);
        _exit(1);
    }
    if (!fork()) {
        for (size_t at = 0; at < len;) {
            ssize_t w = write(in[1], t + at, len - at);
            if (w <= 0) break;
            at += (size_t)w;
        }
        _exit(0);
    }
    close(in[0]), close(in[1]), close(out[1]);
    bat_fd = out[0];
}
static void bat_word(void) {
    esc[nesc] = 0;
    int a = 0, b = 0, c = 0;
    int k = sscanf(esc, "%d;%d;%d", &a, &b, &c);
    if (k == 3 && a == 38 && b == 5) now_c = (uint8_t)(c < 16 ? c : 7);
    else if (a >= 30 && a <= 37) now_c = (uint8_t)(a - 30);
    else if (a >= 90 && a <= 97) now_c = (uint8_t)(a - 82);
    else now_c = 7;
    if (now_c == 0 || now_c == 15) now_c = 7;
}
static bool bat_read(int ms) {
    struct pollfd p = {.fd = bat_fd, .events = POLLIN};
    if (poll(&p, 1, ms) <= 0) return true;
    char buf[32768];
    ssize_t r = read(bat_fd, buf, sizeof buf);
    if (r <= 0) {
        close(bat_fd), bat_fd = -1;
        return false;
    }
    for (ssize_t i = 0; i < r; i++) {
        char c = buf[i];
        if (nesc >= 0) {
            if (nesc == 0 && c == '[') continue;
            if (c == 'm') bat_word(), nesc = -1;
            else if (nesc < (int)sizeof esc - 1) esc[nesc++] = c;
        } else if (c == 27) nesc = 0;
        else {
            if (tinted >= n) continue;
            if (t[tinted] != c) {                       // not the same text: leave the rest as it is
                close(bat_fd), bat_fd = -1;
                return false;
            }
            if (!ntints || tints[ntints - 1].c != now_c) {
                if (ntints == room_tints && !(tints = realloc(tints, (room_tints = room_tints * 2 + 4096) * sizeof *tints))) _exit(1);
                tints[ntints++] = (struct tint){(uint32_t)tinted, now_c};
            }
            tinted++;
        }
    }
    return true;
}
static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static struct rgb tint(int c) {
    struct rgb blue = B->nrainbow > 4 ? B->rainbow[B->nrainbow * 3 / 4] : B->accent;
    switch (c) {
    case 8: return blend(B->muted, B->fg, .1f);
    case 1: return blend(B->bad, B->fg, .15f);
    case 2: return blend(B->good, B->fg, .15f);
    case 3: return blend(B->warn, B->fg, .15f);
    case 4: return blend(blue, B->fg, .3f);
    case 5: return blend(B->accent2, B->fg, .15f);
    case 6: return blend(B->accent, B->fg, .1f);
    case 9: case 11: return blend(B->nrainbow > 1 ? B->rainbow[1] : B->warn, B->fg, .15f);
    default: return B->fg;
    }
}

static PangoFontDescription *mono;
static void code_paint(cairo_t *cr, double top) {
    struct rgb g = blend(B->bg, B->surface, .2f), soft = blend(B->muted, g, .35f);
    cairo_set_source_rgb(cr, g.r, g.g, g.b);
    cairo_paint(cr);
    if (numbers) {
        struct rgb e = blend(g, B->surface, .6f);
        cairo_set_source_rgb(cr, e.r, e.g, e.b);
        cairo_rectangle(cr, 0, 0, gutter - cw * .6, R.h);
        cairo_fill(cr);
    }
    PangoLayout *l = pango_cairo_create_layout(cr);
    pango_layout_set_font_description(l, mono);
    PangoTabArray *tabs = pango_tab_array_new(1, FALSE);
    pango_tab_array_set_tab(tabs, 0, PANGO_TAB_LEFT, (int)(cw * 4 * PANGO_SCALE));
    pango_layout_set_tabs(l, tabs);
    pango_tab_array_free(tabs);
    for (int i = MAX(0, (int)((top - pady) / lh)); i < nrows; i++) {
        double y = pady + i * lh - top;
        if (y > R.h) break;
        const struct row *r = &rows[i];
        if (numbers && r->line) {
            char s[16];
            int k = snprintf(s, sizeof s, "%u", r->line);
            pango_layout_set_attributes(l, NULL);
            pango_layout_set_text(l, s, k);
            cairo_set_source_rgb(cr, soft.r, soft.g, soft.b);
            cairo_move_to(cr, gutter - cw * (1.8 + k), y);
            pango_cairo_show_layout(cr, l);
        }
        if (!r->n) continue;
        PangoAttrList *at = pango_attr_list_new();
        size_t a = 0, z = ntints;
        while (a + 1 < z) {
            size_t m = (a + z) / 2;
            if (tints[m].a <= r->a) a = m;
            else z = m;
        }
        for (size_t k = a; k < ntints && tints[k].a < r->a + r->n; k++) {
            size_t from = MAX(tints[k].a, r->a), to = MIN(k + 1 < ntints ? tints[k + 1].a : tinted, r->a + r->n);
            if (tints[k].c == 7 || to <= from) continue;
            struct rgb c = tint(tints[k].c);
            PangoAttribute *p = pango_attr_foreground_new((guint16)(c.r * 65535), (guint16)(c.g * 65535), (guint16)(c.b * 65535));
            p->start_index = (guint)(from - r->a), p->end_index = (guint)(to - r->a);
            pango_attr_list_insert(at, p);
        }
        pango_layout_set_attributes(l, at);
        pango_attr_list_unref(at);
        pango_layout_set_text(l, t + r->a, (int)r->n);
        cairo_set_source_rgb(cr, B->fg.r, B->fg.g, B->fg.b);
        cairo_move_to(cr, gutter + (numbers ? cw * .6 : 0), y);
        pango_cairo_show_layout(cr, l);
    }
    g_object_unref(l);
}
static size_t seen_to(void) {
    int i = MIN(nrows - 1, (int)((R.top + R.h) / lh));
    return i < 0 ? 0 : rows[i].a + rows[i].n;
}
static bool code_more(void) {
    static size_t painted;
    if (bat_fd < 0) return false;
    bool on = bat_read(12);
    size_t want = MIN(seen_to(), MIN(n, COLORED));
    if (painted < want && (tinted >= want || !on)) painted = tinted, R.stale = true;
    return on;
}
_Noreturn static void code(bool number) {
    double z = B->scale;
    numbers = number;
    mono = pango_font_description_from_string("JetBrains Mono, monospace");
    pango_font_description_set_absolute_size(mono, 14 * z * PANGO_SCALE);
    cairo_t *cr = cairo_create(cairo_image_surface_create(CAIRO_FORMAT_RGB24, 1, 1));
    PangoLayout *l = pango_cairo_create_layout(cr);
    pango_layout_set_font_description(l, mono);
    pango_layout_set_text(l, "0000000000", 10);
    int w, h;
    pango_layout_get_size(l, &w, &h);
    g_object_unref(l);
    cw = w / 10.0 / PANGO_SCALE;
    lh = floor(MAX(h / (double)PANGO_SCALE * 1.12, 20 * z));
    padx = 22 * z, pady = 16 * z;
    if (bat_fd < 0 && number) bat_start();
    // as wide as its lines, within reason
    int longest = 0, count = 0;
    for (size_t i = 0; i < n; count++) {
        char *e = memchr(t + i, '\n', n - i);
        size_t end = e ? (size_t)(e - t) : n;
        if (count < 4000 && end - i < 400) {
            int at = 0;
            for (const char *p = t + i; p < t + end; p = g_utf8_next_char(p)) at += columns_of(g_utf8_get_char(p), at);
            longest = MAX(longest, at);
        }
        i = end + 1;
    }
    int digits = snprintf(NULL, 0, "%d", count);
    gutter = number ? (MAX(digits, 2) + 2.8) * cw : padx;
    cols = MIN(MAX(longest, 56), 118);
    double wide = gutter + (number ? cw * .6 : 0) + cols * cw + padx;
    if (wide > B->maxw) cols = MAX(12, (int)((B->maxw - gutter - padx - cw) / cw)), wide = B->maxw;
    break_rows();
    double tall = nrows * lh + 2 * pady;
    R = (struct roll){.b = B, .total = tall, .paint = code_paint, .more = code_more};
    R.w = grid(B, wide), R.h = grid(B, MIN(B->maxh, MAX(tall + z, 120 * z)));
    say(B_SIZE, R.w, R.h, tall > R.h + 1 ? F_SCROLLS : 0, 0, NULL);
    if (cut_short) facts("The first %s lines", commas(lines));
    else facts(lines == 1 ? "%s line" : "%s lines", commas(lines));
    // bat takes about as long as a blink: color from the first picture on, unless it's slow
    for (double until = now_s() + .03; bat_fd >= 0 && now_s() < until && tinted < MIN(seen_to(), MIN(n, COLORED));) bat_read(5);
    R.stale = true;
    roll_run(&R);
}

// ------------------------------------------------------------------------------------------ Markdown
static struct { int how; int list[16], num[16], depth, quote; struct block *cur, *tab; int align; bool head, item; } M;
static float H[] = {0, 30, 23, 18.5f, 16.5f, 15.5f, 15};
static struct block *para(int kind, float size) {
    struct block *k = block_new(kind, size);
    k->indent = 26.f * (float)M.depth + 18.f * (float)M.quote;
    k->quote = M.quote > 0;
    if (M.item && M.depth) {
        int d = M.depth - 1;
        if (M.list[d] < 0) snprintf(k->mark, sizeof k->mark, "%s", d % 2 ? "◦" : "•");
        else snprintf(k->mark, sizeof k->mark, "%d.", M.num[d]);
        M.item = false;
    }
    if (M.depth) k->after = 5;
    return M.cur = k;
}
static int enter(MD_BLOCKTYPE type, void *d, void *u) {
    switch (type) {
    case MD_BLOCK_H: {
        int lv = (int)((MD_BLOCK_H_DETAIL *)d)->level;
        struct block *k = para(R_WORDS, H[MIN(MAX(lv, 1), 6)]);
        k->weight = lv < 3 ? 750 : 680, k->before = lv == 1 ? 6 : 14, k->after = lv < 3 ? 12 : 8;
        if (lv > 4) k->soft = true;
        break;
    }
    case MD_BLOCK_P: para(R_WORDS, 15.5f); break;
    case MD_BLOCK_CODE: {
        struct block *k = para(R_CODE, 13.5f);
        k->after = 14;
        break;
    }
    case MD_BLOCK_HR: para(R_RULE, 14)->before = 8, M.cur->after = 18, M.cur = NULL; break;
    case MD_BLOCK_QUOTE: M.quote++; break;
    case MD_BLOCK_UL: case MD_BLOCK_OL:
        if (M.depth < 15) {
            M.list[M.depth] = type == MD_BLOCK_UL ? -1 : 1;
            M.num[M.depth] = type == MD_BLOCK_OL ? (int)((MD_BLOCK_OL_DETAIL *)d)->start - 1 : 0;
        }
        M.depth = MIN(M.depth + 1, 15);
        M.cur = NULL;
        break;
    case MD_BLOCK_LI: {
        MD_BLOCK_LI_DETAIL *li = d;
        if (M.depth) M.num[M.depth - 1]++;
        M.item = true, M.cur = NULL;
        if (li->is_task) {
            struct block *k = para(R_WORDS, 15.5f);
            snprintf(k->mark, sizeof k->mark, "%s", li->task_mark == ' ' ? "☐" : "☑");
        }
        break;
    }
    case MD_BLOCK_TABLE: {
        M.tab = block_new(R_TABLE, 14.5f);
        M.tab->indent = 26.f * (float)M.depth + 18.f * (float)M.quote;
        M.tab->cols = (int)((MD_BLOCK_TABLE_DETAIL *)d)->col_count;
        M.tab->after = 18;
        break;
    }
    case MD_BLOCK_TR: if (M.tab && M.head) M.tab->heads++; break;
    case MD_BLOCK_THEAD: M.head = true; break;
    case MD_BLOCK_TH: case MD_BLOCK_TD:
        if (M.tab) {
            M.cur = cell_new(M.tab, 14.5f);
            MD_ALIGN a = ((MD_BLOCK_TD_DETAIL *)d)->align;
            M.cur->align = a == MD_ALIGN_CENTER ? 1 : a == MD_ALIGN_RIGHT ? 2 : 0;
            if (type == MD_BLOCK_TH) M.cur->weight = 650;
        }
        break;
    default: break;
    }
    return 0;
}
static int leave(MD_BLOCKTYPE type, void *d, void *u) {
    switch (type) {
    case MD_BLOCK_QUOTE: M.quote = MAX(0, M.quote - 1); break;
    case MD_BLOCK_UL: case MD_BLOCK_OL:
        M.depth = MAX(0, M.depth - 1);
        if (!M.depth && P.n) P.all[P.n - 1].after = 14;
        break;
    case MD_BLOCK_TABLE: M.tab = NULL; break;
    case MD_BLOCK_THEAD: M.head = false; break;
    case MD_BLOCK_CODE:
        if (M.cur && M.cur->n && M.cur->text[M.cur->n - 1] == '\n') M.cur->n--;
        break;
    default: break;
    }
    if (type != MD_BLOCK_UL && type != MD_BLOCK_OL) M.cur = NULL;
    return 0;
}
static int span_how(MD_SPANTYPE type) {
    switch (type) {
    case MD_SPAN_EM: return T_ITALIC;
    case MD_SPAN_STRONG: return T_BOLD;
    case MD_SPAN_CODE: return T_CODE;
    case MD_SPAN_DEL: return T_STRIKE;
    case MD_SPAN_A: return T_LINK;
    case MD_SPAN_IMG: return T_ITALIC;
    default: return 0;
    }
}
static int span_in(MD_SPANTYPE type, void *d, void *u) { M.how |= span_how(type); return 0; }
static int span_out(MD_SPANTYPE type, void *d, void *u) { M.how &= ~span_how(type); return 0; }
static int say_md(MD_TEXTTYPE type, const MD_CHAR *s, MD_SIZE len, void *u) {
    if (type == MD_TEXT_HTML) return 0;
    if (!M.cur) para(R_WORDS, 15.5f);            // a tight list item has no paragraph of its own
    if (type == MD_TEXT_BR) block_say(M.cur, "\n", 1, 0, -1, 0);
    else if (type == MD_TEXT_SOFTBR) block_say(M.cur, " ", 1, M.how, -1, 0);
    else if (type == MD_TEXT_ENTITY) {
        char *x = NULL, e[40];
        snprintf(e, sizeof e, "%.*s", (int)MIN(len, 38u), s);
        if (!strcmp(e, "&nbsp;")) x = g_strdup("\u00a0");
        else if (!pango_parse_markup(e, -1, 0, NULL, &x, NULL, NULL)) x = g_strdup(e);
        block_say(M.cur, x, strlen(x), M.how, -1, 0);
        g_free(x);
    } else if (type != MD_TEXT_NULLCHAR) block_say(M.cur, s, len, M.how, -1, 0);
    return 0;
}
_Noreturn static void markdown(void) {
    P.b = B, P.width = 700, P.side = 48, P.top = 36;
    char *s = t;
    size_t len = MIN(n, 2u << 20);
    // the block of settings some notes start with isn't part of the text
    if (len > 4 && !strncmp(s, "---\n", 4)) {
        char *e = strstr(s + 4, "\n---\n");
        if (e && e - s < 4000) len -= (size_t)(e + 5 - s), s = e + 5;
    }
    MD_PARSER p = {.abi_version = 0, .flags = MD_FLAG_TABLES | MD_FLAG_STRIKETHROUGH | MD_FLAG_TASKLISTS | MD_FLAG_PERMISSIVEURLAUTOLINKS | MD_FLAG_COLLAPSEWHITESPACE,
        .enter_block = enter, .leave_block = leave, .enter_span = span_in, .leave_span = span_out, .text = say_md};
    md_parse(s, (MD_SIZE)len, &p, NULL);
    if (!P.n) code(false);
    rich_show();
}
// a note: lines that wrap, in the house's own letters
_Noreturn static void note(void) {
    P.b = B, P.width = 660, P.side = 44, P.top = 32;
    size_t len = MIN(n, 2u << 20);
    int longest = 0;
    for (size_t i = 0; i < len;) {
        char *e = memchr(t + i, '\n', len - i);
        size_t z = e ? (size_t)(e - t) : len;
        longest = MAX(longest, (int)MIN(z - i, 1000));
        struct block *k = block_new(R_WORDS, 16);
        k->after = 4;
        for (size_t at = i; at < z;) {
            size_t part = MIN(z - at, LONGEST_NOTE);
            while (at + part < z && (t[at + part] & 0xc0) == 0x80) part--;
            if (at > i) k = block_new(R_WORDS, 16), k->after = 4;
            block_say(k, t + at, part, 0, -1, 0);
            at += part;
        }
        if (z == i) block_say(k, " ", 1, 0, -1, 0);
        i = z + 1;
    }
    if (longest < 60) P.width = MAX(380, (float)longest * 9.2f);
    rich_show();
}

static bool prose(void) {
    if (strcmp(B->ext, "txt") && strcmp(B->ext, "text") && *B->ext) return false;
    if (!*B->ext && (n < 2 || !strncmp(t, "#!", 2) || !strcmp(B->name, "Makefile") || !strcmp(B->name, "Dockerfile") || !strcmp(B->name, "PKGBUILD"))) return false;
    // columns lined up with spaces, or drawn with lines, need letters that are all as wide
    int odd = 0;
    for (size_t i = 1; i + 3 < MIN(n, 6000u); i++)
        if ((t[i] == ' ' && t[i + 1] == ' ' && t[i + 2] == ' ' && t[i - 1] > ' ') || (t[i] == '\t' && t[i - 1] > ' ') || !strncmp(t + i, "----", 4) || !strncmp(t + i, "│", 3)) odd++;
    return odd < 3;
}
EXPORT void peek_run(struct box *b) {
    B = b;
    if (b->folder) fail("");
    for (int i = 0; i < b->nhead; i++)
        if (!b->head[i] && memcmp(b->head, "\xff\xfe", 2) && memcmp(b->head, "\xfe\xff", 2)) fail("");
    read_all();
    if (!n) fail("Empty");
    if (!strcmp(b->ext, "md") || !strcmp(b->ext, "markdown") || !strcmp(b->ext, "mdown")) markdown();
    if (prose()) note();
    code(strcmp(b->ext, "txt") && strcmp(b->ext, "log") && *b->ext);
}
