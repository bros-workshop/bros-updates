// SPDX-License-Identifier: MIT
// Reads a pointer from the Hyprcursor files of a theme and hands it over as an XCursor file in memory, so libXcursor
// and libwayland-cursor can show it without a second copy on disk. A Hyprcursor file is a zip with a small text,
// meta.hl, and a PNG for each frame. It reads what Fit draws: PNGs of 8-bit red, green, blue and alpha, not
// interlaced. For anything else it says there is no pointer, and the library looks on as it always did.
//
// Every number in a file is checked against the size of the file: programs load this library into themselves.
#define _GNU_SOURCE
#include "hyprcursor-file.h"

#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define MAX_PIXELS 512       // the widest pointer it reads
#define MAX_FRAMES 1024
#define MAX_FILE (64 << 20)

struct bytes {
    unsigned char *data;
    size_t size;
};

struct zip {
    int fd;
    size_t size;             // of the whole file
    struct bytes names;      // the central directory
    unsigned entries;
};

static unsigned le16 (const unsigned char *p) { return p[0] | p[1] << 8; }
static uint32_t le32 (const unsigned char *p) { return le16 (p) | (uint32_t) le16 (p + 2) << 16; }
static uint32_t be32 (const unsigned char *p) { return (uint32_t) p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

static int
read_at (int fd, void *to, size_t size, size_t at)
{
    while (size) {
        ssize_t n = pread (fd, to, size, (off_t) at);
        if (n <= 0)
            return 0;
        to = (char *) to + n;
        at += (size_t) n;
        size -= (size_t) n;
    }
    return 1;
}

// ---------------------------------------------------------------------------------------- zip
static void
zip_close (struct zip *z)
{
    free (z->names.data);
    close (z->fd);
}

static int
zip_open (struct zip *z, const char *path)
{
    unsigned char tail[1024];
    struct stat st;

    memset (z, 0, sizeof *z);
    z->fd = open (path, O_RDONLY | O_CLOEXEC);
    if (z->fd < 0)
        return 0;
    if (fstat (z->fd, &st) == 0 && S_ISREG (st.st_mode) && st.st_size >= 22 && st.st_size <= MAX_FILE) {
        z->size = (size_t) st.st_size;
        size_t n = z->size < sizeof tail ? z->size : sizeof tail;
        if (read_at (z->fd, tail, n, z->size - n)) {
            for (size_t i = n - 22 + 1; i-- > 0;) {
                if (memcmp (tail + i, "PK\5\6", 4) != 0)
                    continue;
                size_t size = le32 (tail + i + 12), at = le32 (tail + i + 16);
                z->entries = le16 (tail + i + 10);
                if (size > z->size || at > z->size - size)
                    break;
                z->names.size = size;
                z->names.data = malloc (size + 1);
                if (z->names.data && read_at (z->fd, z->names.data, size, at))
                    return 1;
                break;
            }
        }
    }
    zip_close (z);
    return 0;
}

// The contents of one file in the zip, with a 0 after them. The caller frees them.
static struct bytes
zip_read (struct zip *z, const char *name)
{
    struct bytes out = { NULL, 0 };
    size_t at = 0, length = strlen (name);

    for (unsigned i = 0; i < z->entries && at + 46 <= z->names.size; i++) {
        const unsigned char *e = z->names.data + at;
        size_t n = le16 (e + 28), next = at + 46 + n + le16 (e + 30) + le16 (e + 32);
        if (memcmp (e, "PK\1\2", 4) != 0 || next > z->names.size)
            break;
        at = next;
        if (n != length || memcmp (e + 46, name, n) != 0)
            continue;

        unsigned method = le16 (e + 10);
        size_t packed = le32 (e + 20), full = le32 (e + 24), from = le32 (e + 42);
        unsigned char local[30], *in = NULL;
        if (full > MAX_FILE || !read_at (z->fd, local, sizeof local, from) || memcmp (local, "PK\3\4", 4) != 0)
            break;
        from += 30 + le16 (local + 26) + le16 (local + 28);
        if (from > z->size || packed > z->size - from || !(in = malloc (packed + 1)))
            break;
        if (read_at (z->fd, in, packed, from)) {
            if (method == 0 && packed == full) {
                out.data = in;
                in = NULL;
            } else if (method == 8 && (out.data = malloc (full + 1))) {
                z_stream s = { .next_in = in, .avail_in = (uInt) packed, .next_out = out.data, .avail_out = (uInt) full };
                int done = inflateInit2 (&s, -MAX_WBITS) == Z_OK && inflate (&s, Z_FINISH) == Z_STREAM_END;
                inflateEnd (&s);
                if (!done || s.total_out != full) {
                    free (out.data);
                    out.data = NULL;
                }
            }
        }
        free (in);
        if (out.data) {
            out.size = full;
            out.data[full] = 0;
        }
        break;
    }
    return out;
}

// ---------------------------------------------------------------------------------------- PNG
static unsigned char
paeth (int a, int b, int c)
{
    int p = a + b - c, pa = abs (p - a), pb = abs (p - b), pc = abs (p - c);
    return (unsigned char) (pa <= pb && pa <= pc ? a : pb <= pc ? b : c);
}

// The rule cairo and xcursorgen use, so every way to the screen gives the same pixels.
static unsigned char
times (unsigned c, unsigned a)
{
    unsigned t = c * a + 0x80;
    return (unsigned char) ((t + (t >> 8)) >> 8);
}

// Turns a square PNG into the pixels of an XCursor file: blue, green, red, alpha, the colors multiplied by alpha.
static unsigned char *
png_pixels (struct bytes png, uint32_t *side)
{
    static const unsigned char magic[8] = { 0x89, 'P', 'N', 'G', 13, 10, 26, 10 };
    unsigned char *rows = NULL, *out = NULL;
    z_stream s = { 0 };
    size_t at = 8, stride = 0, want = 0;
    uint32_t w = 0;
    int ok = 0;

    if (png.size < 8 || memcmp (png.data, magic, 8) != 0)
        return NULL;
    while (png.size - at >= 12) {
        size_t size = be32 (png.data + at);
        const unsigned char *kind = png.data + at + 4, *data = kind + 4;
        if (size > png.size - at - 12)
            break;
        if (!rows) {
            if (memcmp (kind, "IHDR", 4) != 0 || size != 13)
                break;
            w = be32 (data);
            if (!w || w > MAX_PIXELS || be32 (data + 4) != w || memcmp (data + 8, "\10\6\0\0\0", 5) != 0)
                break;
            stride = 1 + (size_t) w * 4;
            want = stride * w;
            rows = malloc (want);
            if (!rows || inflateInit (&s) != Z_OK) {
                free (rows);
                return NULL;
            }
            s.next_out = rows;
            s.avail_out = (uInt) want;
        } else if (memcmp (kind, "IDAT", 4) == 0) {
            s.next_in = (Bytef *) data;
            s.avail_in = (uInt) size;
            int r = inflate (&s, Z_NO_FLUSH);
            if (r != Z_OK && r != Z_STREAM_END && r != Z_BUF_ERROR)
                break;
            ok = s.total_out == want;
        } else if (memcmp (kind, "IEND", 4) == 0) {
            break;
        }
        at += 12 + size;
    }
    if (rows)
        inflateEnd (&s);
    if (ok && (out = malloc ((size_t) w * w * 4))) {
        for (uint32_t y = 0; y < w; y++) {
            unsigned char *row = rows + y * stride + 1, *up = y ? row - stride : NULL, *to = out + (size_t) y * w * 4;
            for (size_t x = 0; x < stride - 1; x++) {
                int left = x >= 4 ? row[x - 4] : 0, above = up ? up[x] : 0, corner = up && x >= 4 ? up[x - 4] : 0;
                switch (row[-1]) {
                case 1: row[x] = (unsigned char) (row[x] + left); break;
                case 2: row[x] = (unsigned char) (row[x] + above); break;
                case 3: row[x] = (unsigned char) (row[x] + (left + above) / 2); break;
                case 4: row[x] = (unsigned char) (row[x] + paeth (left, above, corner)); break;
                }
            }
            for (uint32_t x = 0; x < w; x++, row += 4, to += 4) {
                to[0] = times (row[2], row[3]);
                to[1] = times (row[1], row[3]);
                to[2] = times (row[0], row[3]);
                to[3] = row[3];
            }
        }
        *side = w;
    }
    free (rows);
    return out;
}

// ---------------------------------------------------------------------------------------- meta.hl
struct frame {
    uint32_t size, delay;
    char *file;
};

struct meta {
    char *text;              // everything below points into it
    double x, y;             // the hotspot, as a part of the size
    struct frame frame[MAX_FRAMES];
    unsigned frames;
    char *alias[256];
    unsigned aliases;
    struct { uint32_t size, x, y; } exact[64];
    unsigned exacts;
};

static char *
trim (char *s)
{
    while (*s == ' ' || *s == '\t')
        s++;
    for (size_t n = strlen (s); n && strchr (" \t\r", s[n - 1]); n--)
        s[n - 1] = 0;
    return s;
}

// 0.28125, whatever the program's language writes instead of the point.
static double
part (const char *s)
{
    double v = 0, unit = 1;
    for (; *s >= '0' && *s <= '9'; s++)
        v = v * 10 + *s - '0';
    if (*s == '.')
        for (s++; *s >= '0' && *s <= '9'; s++)
            v += (*s - '0') * (unit /= 10);
    return v;
}

static struct meta *
read_meta (struct zip *z)
{
    struct bytes text = zip_read (z, "meta.hl");
    struct meta *m = text.data ? calloc (1, sizeof *m) : NULL;
    if (!m) {
        free (text.data);
        return NULL;
    }
    m->text = (char *) text.data;
    for (char *line, *rest = m->text; (line = strsep (&rest, "\n"));) {
        // Fit writes the hotspot XCursor would use as "# xcursor 48 3 4": rounded per size, not one for all sizes.
        unsigned size, x, y;
        if (m->exacts < 64 && sscanf (line, "# xcursor %u %u %u", &size, &x, &y) == 3) {
            m->exact[m->exacts].size = size;
            m->exact[m->exacts].x = x;
            m->exact[m->exacts++].y = y;
            continue;
        }
        line[strcspn (line, "#")] = 0;
        char *value = strchr (line, '=');
        if (!value)
            continue;
        *value++ = 0;
        char *key = trim (line);
        if (strcmp (key, "hotspot_x") == 0)
            m->x = part (trim (value));
        else if (strcmp (key, "hotspot_y") == 0)
            m->y = part (trim (value));
        else if (strcmp (key, "define_override") == 0)
            for (char *one; (one = strsep (&value, ";"));) {
                if (m->aliases < 256 && *(one = trim (one)))
                    m->alias[m->aliases++] = one;
            }
        else if (strcmp (key, "define_size") == 0)
            for (char *one; (one = strsep (&value, ";"));) {
                char *file = strchr (one, ',');
                if (!file || m->frames == MAX_FRAMES)
                    continue;
                *file++ = 0;
                char *delay = strchr (file, ',');
                if (delay)
                    *delay++ = 0;
                struct frame *f = &m->frame[m->frames++];
                f->size = (uint32_t) strtoul (one, NULL, 10);
                f->delay = delay ? (uint32_t) strtoul (delay, NULL, 10) : 0;
                f->file = trim (file);
            }
    }
    return m;
}

static void
free_meta (struct meta *m)
{
    if (m)
        free (m->text);
    free (m);
}

// ---------------------------------------------------------------------------------------- XCursor
static void
put32 (FILE *f, uint32_t v)
{
    unsigned char b[4] = { v & 255, v >> 8 & 255, v >> 16 & 255, v >> 24 };
    fwrite (b, 1, 4, f);
}

static uint32_t
distance (uint32_t a, uint32_t b)
{
    return a > b ? a - b : b - a;
}

static uint32_t
hotspot (double where, uint32_t side)
{
    double at = where * side + 0.5;
    return at < side ? (uint32_t) at : side - 1;
}

static FILE *
as_xcursor (struct zip *z, const struct meta *m, int size)
{
    uint32_t best = 0, count = 0, at;

    // The nearest size, the first one of two equally near: as libXcursor chooses.
    for (unsigned i = 0; i < m->frames; i++) {
        uint32_t this = m->frame[i].size;
        if (!best || distance (this, (uint32_t) size) < distance (best, (uint32_t) size)) {
            best = this;
            count = 1;
        } else if (this == best) {
            count++;
        }
    }
    if (!best || best > MAX_PIXELS)
        return NULL;

    int fd = memfd_create ("pointer", MFD_CLOEXEC);
    FILE *f = fd < 0 ? NULL : fdopen (fd, "w+");
    if (!f) {
        if (fd >= 0)
            close (fd);
        return NULL;
    }
    fwrite ("Xcur", 1, 4, f);
    put32 (f, 16);
    put32 (f, 0x10000);
    put32 (f, count);
    at = 16 + 12 * count;
    for (uint32_t i = 0; i < count; i++, at += 36 + best * best * 4) {
        put32 (f, 0xfffd0002);
        put32 (f, best);
        put32 (f, at);
    }
    uint32_t x = hotspot (m->x, best), y = hotspot (m->y, best);
    for (unsigned i = 0; i < m->exacts; i++) {
        if (m->exact[i].size == best && m->exact[i].x < best && m->exact[i].y < best) {
            x = m->exact[i].x;
            y = m->exact[i].y;
        }
    }
    for (unsigned i = 0; i < m->frames; i++) {
        if (m->frame[i].size != best)
            continue;
        struct bytes png = zip_read (z, m->frame[i].file);
        uint32_t side = 0;
        unsigned char *pixels = png.data ? png_pixels (png, &side) : NULL;
        free (png.data);
        if (!pixels || side != best) {
            free (pixels);
            fclose (f);
            return NULL;
        }
        put32 (f, 36);
        put32 (f, 0xfffd0002);
        put32 (f, best);
        put32 (f, 1);
        put32 (f, side);
        put32 (f, side);
        put32 (f, x);
        put32 (f, y);
        put32 (f, m->frame[i].delay ? m->frame[i].delay : 50);     // what xcursorgen writes when there is none
        fwrite (pixels, 4, (size_t) side * side, f);
        free (pixels);
    }
    if (fflush (f) != 0 || ferror (f)) {
        fclose (f);
        return NULL;
    }
    rewind (f);
    return f;
}

// ---------------------------------------------------------------------------------------- theme
// The folder with the .hlc files, NULL when the theme is an ordinary one. The caller frees it.
static char *
pointer_dir (const char *theme_dir)
{
    char *path = NULL, line[512], *dir = NULL;
    FILE *f;

    // A theme with files of both kinds keeps its XCursor ones, as with the unchanged library.
    if (asprintf (&path, "%s/cursors", theme_dir) < 0)
        return NULL;
    int ordinary = access (path, F_OK) == 0;
    free (path);
    if (ordinary || asprintf (&path, "%s/manifest.hl", theme_dir) < 0)
        return NULL;
    f = fopen (path, "re");
    free (path);
    if (!f)
        return NULL;
    while (!dir && fgets (line, sizeof line, f)) {
        line[strcspn (line, "#\n")] = 0;
        char *value = strchr (line, '=');
        if (!value)
            continue;
        *value++ = 0;
        if (strcmp (trim (line), "cursors_directory") == 0 && asprintf (&dir, "%s/%s", theme_dir, trim (value)) < 0)
            dir = NULL;
    }
    fclose (f);
    return dir;
}

// Calls `each` with every .hlc file of a folder, until it returns something other than 0.
static void
each_file (const char *dir, int (*each) (struct zip *, struct meta *, const char *stem, void *), void *data)
{
    DIR *d = opendir (dir);
    int done = 0;

    if (!d)
        return;
    for (struct dirent *e; !done && (e = readdir (d));) {
        size_t n = strlen (e->d_name);
        char *path;
        struct zip z;
        if (n < 5 || strcmp (e->d_name + n - 4, ".hlc") != 0 || asprintf (&path, "%s/%s", dir, e->d_name) < 0)
            continue;
        if (zip_open (&z, path)) {
            struct meta *m = read_meta (&z);
            e->d_name[n - 4] = 0;
            if (m)
                done = each (&z, m, e->d_name, data);
            free_meta (m);
            zip_close (&z);
        }
        free (path);
    }
    closedir (d);
}

struct wanted {
    const char *name;
    int size;
    FILE *found;
};

static int
by_alias (struct zip *z, struct meta *m, const char *stem, void *data)
{
    struct wanted *w = data;
    (void) stem;
    for (unsigned i = 0; i < m->aliases; i++) {
        if (strcmp (m->alias[i], w->name) == 0) {
            w->found = as_xcursor (z, m, w->size);
            return 1;
        }
    }
    return 0;
}

FILE *
hyprcursor_open (const char *theme_dir, const char *name, int size)
{
    struct wanted w = { name, size, NULL };
    char *dir, *path;
    struct zip z;

    if (!theme_dir || !name || !*name || size < 0 || strchr (name, '/') || !(dir = pointer_dir (theme_dir)))
        return NULL;
    if (asprintf (&path, "%s/%s.hlc", dir, name) >= 0) {
        if (zip_open (&z, path)) {
            struct meta *m = read_meta (&z);
            if (m)
                w.found = as_xcursor (&z, m, size);
            free_meta (m);
            zip_close (&z);
        } else {
            each_file (dir, by_alias, &w);
        }
        free (path);
    }
    free (dir);
    return w.found;
}

int
hyprcursor_has (const char *theme_dir)
{
    char *dir = pointer_dir (theme_dir);
    int found = dir && access (dir, F_OK) == 0;
    free (dir);
    return found;
}
