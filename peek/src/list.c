// list.c - what's in a folder or an archive, and how much. An archive is only leafed through; nothing in it is unpacked.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "doc.h"

#include <archive.h>
#include <archive_entry.h>
#include <ctype.h>
#include <dirent.h>
#include <fcntl.h>
#include <pango/pangocairo.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define ROW 34.0
#define TOP 12.0
#define WIDE 760.0
#define MOST 60000
static struct box *B;
static struct roll R;
struct item { char *path; int64_t size; bool dir; };
static struct item *items;
static int nitems, room_items;
struct row { const char *name; int depth; bool dir; int64_t size; int count; };     // size -1: not known
static struct row *rows;
static int nrows, room_rows;
static int64_t total, largest;
static int nfiles, ndirs;

static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static struct rgb hue(double p) {
    p = MIN(MAX(p, 0), 1) * (B->nrainbow - 1);
    int i = (int)p;
    return i + 1 < B->nrainbow ? blend(B->rainbow[i], B->rainbow[i + 1], (float)(p - i)) : B->rainbow[B->nrainbow - 1];
}
static void add(const char *path, int64_t size, bool dir) {
    if (nitems >= MOST) return;
    if (nitems == room_items && !(items = realloc(items, (size_t)(room_items = room_items * 2 + 256) * sizeof *items))) _exit(1);
    char *p = strdup(path);
    if (!p) _exit(1);
    for (char *q = p; *q; q++)
        if ((unsigned char)*q < 32) *q = ' ';
    items[nitems++] = (struct item){p, size, dir};
}
static int by_name(const char *a, size_t na, const char *b, size_t nb) {
    while (na && nb) {
        if (isdigit((unsigned char)*a) && isdigit((unsigned char)*b)) {
            while (na > 1 && *a == '0' && isdigit((unsigned char)a[1])) a++, na--;
            while (nb > 1 && *b == '0' && isdigit((unsigned char)b[1])) b++, nb--;
            size_t la = 0, lb = 0;
            while (la < na && isdigit((unsigned char)a[la])) la++;
            while (lb < nb && isdigit((unsigned char)b[lb])) lb++;
            if (la != lb) return la < lb ? -1 : 1;
            int c = memcmp(a, b, la);
            if (c) return c;
            a += la, na -= la, b += lb, nb -= lb;
            continue;
        }
        int x = tolower((unsigned char)*a), y = tolower((unsigned char)*b);
        if (x != y) return x - y;
        a++, b++, na--, nb--;
    }
    return na ? 1 : nb ? -1 : 0;
}
// folders first, then names the way people count
static int order(const void *va, const void *vb) {
    const struct item *a = va, *b = vb;
    const char *p = a->path, *q = b->path;
    for (;;) {
        const char *e = strchrnul(p, '/'), *f = strchrnul(q, '/');
        bool da = *e || a->dir, db = *f || b->dir;
        size_t na = (size_t)(e - p), nb = (size_t)(f - q);
        if (na != nb || memcmp(p, q, na)) {
            if (da != db) return da ? -1 : 1;
            int c = by_name(p, na, q, nb);
            return c ? c : na != nb ? (na < nb ? -1 : 1) : memcmp(p, q, na);
        }
        if (!*e || !*f) return *e ? 1 : *f ? -1 : 0;
        p = e + 1, q = f + 1;
    }
}
static struct row *row_add(const char *name, int depth, bool dir, int64_t size) {
    if (nrows == room_rows && !(rows = realloc(rows, (size_t)(room_rows = room_rows * 2 + 256) * sizeof *rows))) _exit(1);
    rows[nrows] = (struct row){name, depth, dir, size, 0};
    return &rows[nrows++];
}
// the archive's paths as a tree, with the folders they pass through
static void grow_tree(void) {
    static char **names;
    static int nnames;
    for (int i = 0; i < nnames; i++) free(names[i]);
    nnames = 0;
    nrows = nfiles = ndirs = 0;
    total = largest = 0;
    qsort(items, (size_t)nitems, sizeof *items, order);
    int at[32], depth = 0;               // the folders we're inside of
    char *in[32];
    for (int i = 0; i < nitems; i++) {
        const char *p = items[i].path;
        int d = 0;
        for (;; d++) {
            const char *e = strchrnul(p, '/');
            bool dir = *e || items[i].dir;
            size_t len = (size_t)(e - p);
            if (d >= 31) break;
            if (!dir) {
                depth = d;
                row_add(p, d, false, items[i].size);
                nfiles++;
                if (items[i].size > 0) {
                    total += items[i].size;
                    largest = MAX(largest, items[i].size);
                    for (int k = 0; k < d; k++) rows[at[k]].size += items[i].size;
                }
                for (int k = 0; k < d; k++) rows[at[k]].count++;
                break;
            }
            if (!(d < depth && strlen(in[d]) == len && !memcmp(in[d], p, len))) {
                if (!(names = realloc(names, (size_t)(nnames + 1) * sizeof *names)) || !(names[nnames] = strndup(p, len))) _exit(1);
                at[d] = nrows, in[d] = names[nnames];
                row_add(names[nnames++], d, true, 0);
                ndirs++;
                depth = d + 1;
            }
            if (!*e) break;
            p = e + 1;
        }
    }
    R.total = nrows * ROW * B->scale + 2 * TOP * B->scale;
}

// ------------------------------------------------------------------------------------------ drawing
static void cut(cairo_t *cr, double x, double y, double w, double h, double c) {
    cairo_new_path(cr);
    cairo_move_to(cr, x + c, y), cairo_line_to(cr, x + w, y), cairo_line_to(cr, x + w, y + h - c);
    cairo_line_to(cr, x + w - c, y + h), cairo_line_to(cr, x, y + h), cairo_line_to(cr, x, y + c);
    cairo_close_path(cr);
}
static void use(cairo_t *cr, struct rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }
static double text(cairo_t *cr, const char *s, double x, double mid, double max, double px, int weight, struct rgb c, double align) {
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(B->font);
    pango_font_description_set_absolute_size(f, px * PANGO_SCALE);
    pango_font_description_set_weight(f, (PangoWeight)weight);
    pango_layout_set_font_description(l, f);
    pango_font_description_free(f);
    pango_layout_set_single_paragraph_mode(l, TRUE);
    char *ok = g_utf8_make_valid(s, (gssize)strnlen(s, 1000));
    pango_layout_set_text(l, ok, -1);
    g_free(ok);
    pango_layout_set_width(l, (int)(max * PANGO_SCALE));
    pango_layout_set_ellipsize(l, PANGO_ELLIPSIZE_MIDDLE);
    int h;
    PangoRectangle r;
    pango_layout_get_extents(l, NULL, &r);
    pango_layout_get_size(l, NULL, &h);
    double w = (double)r.width / PANGO_SCALE;
    use(cr, c, 1);
    cairo_move_to(cr, x - align * w, mid - (double)h / PANGO_SCALE / 2);
    pango_cairo_show_layout(cr, l);
    g_object_unref(l);
    return w;
}
static double kind_hue(const char *name) {
    static const struct { const char *ext; double at; } k[] = {
        {"mp4 mkv mov webm avi m4v wmv mpg", 0}, {"jpg jpeg png gif webp avif heic svg bmp tif tiff raw dng cr2 nef arw psd xcf ico", .17},
        {"zip 7z rar tar gz xz zst bz2 iso deb rpm jar", .3}, {"mp3 flac ogg opus wav m4a aac mid", .5}, {"pdf doc docx odt xls xlsx ods ppt pptx odp csv epub txt md rtf", .68},
        {"c h cpp hpp py js ts rs go java sh lua html css json toml yaml yml xml ini conf qml", .84}};
    const char *dot = strrchr(name, '.');
    if (!dot || !dot[1] || strlen(dot) > 8) return -1;
    char e[10] = "";
    for (int i = 0; dot[1 + i] && i < 8; i++) e[i] = (char)tolower((unsigned char)dot[1 + i]);
    size_t n = strlen(e);
    for (size_t i = 0; i < sizeof k / sizeof *k; i++)
        for (const char *p = k[i].ext; (p = strstr(p, e)); p += n)
            if ((p == k[i].ext || p[-1] == ' ') && (p[n] == ' ' || !p[n])) return k[i].at;
    return -1;
}
static void sign(cairo_t *cr, const struct row *r, double x, double mid) {
    if (r->dir) {
        double y = mid - 8;
        cairo_new_path(cr);
        cairo_move_to(cr, x, y + 1.5), cairo_line_to(cr, x + 7.5, y + 1.5), cairo_line_to(cr, x + 10, y + 4), cairo_line_to(cr, x + 21, y + 4);
        cairo_line_to(cr, x + 21, y + 13), cairo_line_to(cr, x + 18, y + 16), cairo_line_to(cr, x, y + 16);
        cairo_close_path(cr);
        use(cr, blend(B->surface, B->accent, .38f), 1);
        cairo_fill_preserve(cr);
        use(cr, blend(B->accent, (struct rgb){1, 1, 1}, .15f), 1);
        cairo_set_line_width(cr, 1.2);
        cairo_stroke(cr);
        return;
    }
    double h = kind_hue(r->name);
    struct rgb c = h < 0 ? blend(B->muted, B->fg, .15f) : hue(h);
    cut(cr, x + 3, mid - 9, 15, 18, 4);
    use(cr, blend(B->surface, c, .24f), 1);
    cairo_fill_preserve(cr);
    use(cr, c, .95);
    cairo_set_line_width(cr, 1.2);
    cairo_stroke(cr);
    cairo_rectangle(cr, x + 6.5, mid - 2.5, 8, 1.4), cairo_rectangle(cr, x + 6.5, mid + 1.5, 5.5, 1.4);
    use(cr, c, .7);
    cairo_fill(cr);
}
static void paint(cairo_t *cr, double top) {
    double z = B->scale, w = R.w / z, h = R.h / z;
    struct rgb g = blend(B->bg, B->surface, .2f), soft = blend(B->muted, B->fg, .3f);
    use(cr, g, 1);
    cairo_paint(cr);
    cairo_scale(cr, z, z);
    top /= z;
    for (int i = MAX(0, (int)((top - TOP) / ROW)); i < nrows; i++) {
        double y = TOP + i * ROW - top, mid = y + ROW / 2;
        if (y > h) break;
        const struct row *r = &rows[i];
        if (i % 2 == 0) {
            use(cr, B->fg, .028);
            cairo_rectangle(cr, 12, y, w - 24, ROW);
            cairo_fill(cr);
        }
        double x = 26 + MIN(r->depth, 12) * 24, right = w - 28;
        for (int d = 0; d < MIN(r->depth, 12); d++) {
            use(cr, B->fg, .09);
            cairo_rectangle(cr, 36 + d * 24, y, 1, ROW);
            cairo_fill(cr);
        }
        sign(cr, r, x, mid);
        // how much of it all this one is
        double bar = w > 560 ? 120 : 0;
        if (r->size >= 0) text(cr, amount(r->size), right, mid, 90, 13, 500, soft, 1);
        if (bar && r->size > 0 && total > 0) {
            double part = (double)r->size / (double)total, bx = right - 88 - bar, step = 6;
            int n = (int)(bar / step), lit = (int)(part * n + .5);
            for (int k = 0; k < n; k++) {
                use(cr, k < lit ? hue((k + .5) / n) : B->fg, k < lit ? .95 : .08);
                cairo_rectangle(cr, bx + k * step, mid - 2, step - 1.5, 4);
                cairo_fill(cr);
            }
        }
        double name = right - 88 - bar - 18 - (x + 32);
        double used = text(cr, r->name, x + 32, mid, name, 14.5, r->dir ? 620 : 480, B->fg, 0);
        if (r->dir && r->count > 0 && name - used > 90) {
            char c[40];
            snprintf(c, sizeof c, r->count == 1 ? "%s file" : "%s files", commas(r->count));
            text(cr, c, x + 32 + used + 12, mid, 90, 12.5, 450, soft, 0);
        }
    }
}
_Noreturn static void show(void) {
    double z = B->scale;
    R.b = B, R.paint = paint;
    double wide = 640;
    for (int i = 0; i < MIN(nrows, 400); i++) wide = MAX(wide, 26 + rows[i].depth * 24 + 32 + (double)strlen(rows[i].name) * 7.7 + 290);
    R.w = grid(B, MIN(MIN(wide, WIDE + 140) * z, B->maxw));
    R.h = grid(B, MIN(B->maxh, MAX(R.total, 90 * z) + z));
    say(B_SIZE, R.w, R.h, R.total > R.h + 1 ? F_SCROLLS : 0, 0, NULL);
    R.stale = true;
    roll_run(&R);
}

// ------------------------------------------------------------------------------------------ a folder
#define WALK 4.0                          // seconds of looking for sizes further down
static DIR *way[48];
static int deep = -1, now_row = -1;
static dev_t dev;
static double walk_from;
static void folder_facts(bool done, bool enough) {
    char a[64] = "";
    if (ndirs) snprintf(a, sizeof a, ndirs == 1 ? "%s folder" : "%s folders", commas(ndirs));
    if (nfiles) snprintf(a + strlen(a), sizeof a - strlen(a), nfiles == 1 ? "%s%s file" : "%s%s files", ndirs ? ", " : "", commas(nfiles));
    if (enough) facts("%s · more than %s", a, amount(total));
    else if (done) facts("%s · %s", a, amount(total));
    else facts("%s", a);
}
static bool folder_more(void) {
    double t = now_s();
    if (!walk_from) walk_from = t;
    int64_t was = total;
    for (int k = 0; ; k++) {
        if (k % 16 == 15 && now_s() - t > .01) break;
        if (deep < 0) {
            // the next folder of the list
            for (now_row++; now_row < nrows && !rows[now_row].dir; now_row++) {}
            if (now_row >= nrows || t - walk_from > WALK) {
                folder_facts(true, now_row < nrows);
                R.stale = true;
                return false;
            }
            int top = open("/folder", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
            int fd = top < 0 ? -1 : openat(top, rows[now_row].name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW | O_NOATIME);
            if (fd < 0 && top >= 0) fd = openat(top, rows[now_row].name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
            if (top >= 0) close(top);
            rows[now_row].size = MAX(rows[now_row].size, 0);
            if (fd >= 0 && (way[0] = fdopendir(fd))) deep = 0;
            continue;
        }
        struct dirent *e = readdir(way[deep]);
        if (!e || t - walk_from > WALK) {
            closedir(way[deep--]);
            continue;
        }
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        struct stat st;
        if (fstatat(dirfd(way[deep]), e->d_name, &st, AT_SYMLINK_NOFOLLOW) || st.st_dev != dev) continue;
        if (S_ISDIR(st.st_mode)) {
            int fd = deep < 47 ? openat(dirfd(way[deep]), e->d_name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW) : -1;
            if (fd >= 0 && (way[deep + 1] = fdopendir(fd))) deep++;
        } else if (S_ISREG(st.st_mode)) {
            rows[now_row].size += st.st_size, rows[now_row].count++;
            total += st.st_size;
        }
    }
    static double said;
    if (total != was && t - said > .1) said = t, folder_facts(true, false), R.stale = true;
    return true;
}
_Noreturn static void folder(void) {
    int fd = open("/folder", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    DIR *d = fd < 0 ? NULL : fdopendir(fd);
    if (!d) fail("You can't open this one");
    struct stat st;
    if (!fstat(fd, &st)) dev = st.st_dev;
    int hidden = 0;
    for (struct dirent *e; (e = readdir(d));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (fstatat(fd, e->d_name, &st, AT_SYMLINK_NOFOLLOW)) continue;
        bool dir = S_ISDIR(st.st_mode);
        if (S_ISLNK(st.st_mode)) st.st_size = 0;
        if (e->d_name[0] == '.') {
            hidden++;
            if (!dir) total += st.st_size;
            continue;
        }
        add(e->d_name, st.st_size, dir);
        if (nitems >= MOST) break;
    }
    if (!nitems) fail(hidden ? "Only hidden files" : "Empty");
    qsort(items, (size_t)nitems, sizeof *items, order);
    for (int i = 0; i < nitems; i++) {
        row_add(items[i].path, 0, items[i].dir, items[i].dir ? -1 : items[i].size);
        if (items[i].dir) ndirs++;
        else nfiles++, total += items[i].size;
    }
    folder_facts(!ndirs, false);
    R.total = nrows * ROW * B->scale + 2 * TOP * B->scale;
    R.more = ndirs ? folder_more : NULL;
    show();
}

// ------------------------------------------------------------------------------------------ an archive
#define LEAF 5.0                          // seconds of leafing through
static struct archive *ar;
static bool ended;
static double leaf_from;
static void archive_facts(void) {
    if (!nfiles) facts(ndirs == 1 ? "%s folder" : "%s folders", commas(ndirs));
    else facts(ended ? nfiles == 1 ? "%s file · %s inside" : "%s files · %s inside" : "More than %s files · %s", commas(nfiles), amount(total));
}
static bool leaf(double secs) {
    double t = now_s();
    struct archive_entry *e;
    while (now_s() - t < secs) {
        int r = archive_read_next_header(ar, &e);
        if (r == ARCHIVE_EOF || r == ARCHIVE_FATAL) {
            ended = r == ARCHIVE_EOF;
            return false;
        }
        if (r == ARCHIVE_RETRY) continue;
        const char *p = archive_entry_pathname_utf8(e);
        if (!p) p = archive_entry_pathname(e);
        if (!p) continue;
        while (*p == '/' || !strncmp(p, "./", 2)) p += *p == '/' ? 1 : 2;
        size_t n = strlen(p);
        char *own = strndup(p, MIN(n, 4000u));
        if (!own) _exit(1);
        while (n && n <= 4000 && own[n - 1] == '/') own[--n] = 0;
        if (*own && strcmp(own, ".")) add(own, archive_entry_size_is_set(e) ? archive_entry_size(e) : 0, archive_entry_filetype(e) == AE_IFDIR);
        free(own);
        if (nitems >= MOST) return false;
    }
    return true;
}
static bool archive_more(void) {
    static double drawn;
    bool on = leaf(.01);
    if (now_s() - leaf_from > LEAF) on = false;
    if (!on || now_s() - drawn > .25) grow_tree(), archive_facts(), R.stale = true, drawn = now_s();
    return on;
}
_Noreturn static void packed(void) {
    ar = archive_read_new();
    archive_read_support_filter_all(ar);
    archive_read_support_format_all(ar);
    int fd = dup(B->file);
    lseek(fd, 0, SEEK_SET);
    if (archive_read_open_fd(ar, fd, 1 << 16) != ARCHIVE_OK) fail("");
    leaf_from = now_s();
    bool on = leaf(.06);
    while (on && nitems < 1 && now_s() - leaf_from < LEAF) on = leaf(.06);
    if (!nitems) fail(archive_read_has_encrypted_entries(ar) > 0 ? "It's locked with a password" : ended ? "Empty" : "");
    grow_tree();
    archive_facts();
    R.more = on ? archive_more : NULL;
    show();
}

EXPORT void peek_run(struct box *b) {
    B = b;
    if (b->folder) folder();
    packed();
}
