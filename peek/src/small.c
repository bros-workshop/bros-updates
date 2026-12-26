// small.c - the small picture a file manager already made of this file, up while the large one is read. It is read here, not in a
// box: it's this user's own cache, written by the desktop from its own pixels. Only looked up, never made and never written.
// SPDX-License-Identifier: MIT
#include "peek.h"

#include <fcntl.h>
#include <glib.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

struct from { const uint8_t *p; size_t n, at; };
static cairo_status_t take(void *d, unsigned char *out, unsigned n) {
    struct from *f = d;
    if (n > f->n - f->at) return CAIRO_STATUS_READ_ERROR;
    memcpy(out, f->p + f->at, n);
    f->at += n;
    return CAIRO_STATUS_SUCCESS;
}
static uint32_t be(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }

// It says itself which moment of the file it shows. Another one's: the file has changed since.
static bool fits(const uint8_t *p, size_t n, int64_t mtime, int side, bool *picture) {
    if (n < 57 || memcmp(p, "\x89PNG\r\n\x1a\n", 8) || be(p + 16) > (uint32_t)side || be(p + 20) > (uint32_t)side) return false;
    bool same = false;
    for (size_t at = 8; at + 12 <= n;) {
        size_t len = be(p + at);
        const char *kind = (const char *)p + at + 4, *t = kind + 4;
        if (len > n - at - 12 || !memcmp(kind, "IDAT", 4)) break;
        char v[64];
        if (!memcmp(kind, "tEXt", 4) && len < sizeof v) {
            memcpy(v, t, len), v[len] = 0;
            size_t k = strlen(v);
            const char *is = k < len ? v + k + 1 : "";
            if (!strcmp(v, "Thumb::MTime")) same = strtoll(is, NULL, 10) == mtime;
            if (!strcmp(v, "Thumb::Mimetype")) *picture = !strncmp(is, "image/", 6) || !strncmp(is, "video/", 6);
        }
        at += len + 12;
    }
    return same;
}

static bool load(struct view *v, const char *file, int side) {
    int fd = open(file, O_RDONLY | O_CLOEXEC | O_NOATIME | O_NONBLOCK);
    if (fd < 0) return false;
    struct stat st;
    uint8_t *p = NULL;
    bool ok = false, picture = false;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size < 4 << 20 && (p = malloc((size_t)st.st_size)) &&
        read(fd, p, (size_t)st.st_size) == st.st_size && fits(p, (size_t)st.st_size, v->mtime, side, &picture)) {
        struct from f = {p, (size_t)st.st_size, 0};
        cairo_surface_t *s = cairo_image_surface_create_from_png_stream(take, &f);
        // one with see-through parts would need the ground the large one gets
        if (!cairo_surface_status(s) && cairo_image_surface_get_format(s) == CAIRO_FORMAT_RGB24) {
            int w = cairo_image_surface_get_width(s), h = cairo_image_surface_get_height(s);
            if (own_make(&v->small, w, h)) {
                for (int y = 0; y < h; y++) {
                    const uint32_t *q = (const uint32_t *)(const void *)(cairo_image_surface_get_data(s) + (size_t)y * (size_t)cairo_image_surface_get_stride(s));
                    uint32_t *o = (uint32_t *)(void *)v->small.px + (size_t)y * (size_t)w;
                    for (int x = 0; x < w; x++) o[x] = q[x] | 0xff000000u;
                }
                v->small_is_all = w < side && h < side;
                v->small_picture = picture;
                ok = true;
            }
        }
        cairo_surface_destroy(s);
    }
    free(p);
    close(fd);
    return ok;
}

// The small picture of a file whose date is known, if there is one and it has the shape the large one will have.
bool view_small(struct view *v) {
    if (v->slot >= 0 || v->state == V_CARD || v->kind != 1 || !v->mtime || v->flags & (F_SCROLLS | F_MUSIC)) return false;
    if (!v->looked) {
        v->looked = true;
        const char *cache = getenv("XDG_CACHE_HOME"), *home = getenv("HOME");
        char dir[1024], *uri = g_filename_to_uri(v->path, NULL, NULL);
        snprintf(dir, sizeof dir, cache && *cache == '/' ? "%s/thumbnails" : "%s/.cache/thumbnails", cache && *cache == '/' ? cache : home ? home : "");
        if (uri) {
            // Qt leaves ; as it is, GLib doesn't
            GString *u = g_string_new(uri);
            g_string_replace(u, "%3B", ";", 0);
            char *sum = g_compute_checksum_for_string(G_CHECKSUM_MD5, u->str, -1), file[1200];
            static const struct { const char *name; int side; } sizes[] = {{"x-large", 512}, {"large", 256}, {"xx-large", 1024}, {"normal", 128}};
            for (size_t i = 0; i < 4; i++) {
                snprintf(file, sizeof file, "%s/%s/%s.png", dir, sizes[i].name, sum);
                if (load(v, file, sizes[i].side)) break;
            }
            g_free(sum), g_string_free(u, TRUE), g_free(uri);
        }
    }
    if (!v->small.wb) return false;
    if (v->nw > 0) return fabs((double)v->small.w / v->small.h * v->nh / v->nw - 1) < .04;
    return v->small_picture;
}
