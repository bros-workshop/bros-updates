// follow.c - a preview Studio hosts in its own page (studio/ui/Guest.qml).
//
// Studio is the compositor and writes one JSON object a line on our stdin: {"show": KEY, "value": VALUE}, the option
// in hand and what it would be. The end of stdin is the end of the page. There is no screen to capture there, so the
// deck's wallpaper stands in for the desktop.
// SPDX-License-Identifier: MIT
#include "bro.h"

#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <turbojpeg.h>
#include <unistd.h>

void bro_follow_start(struct bro_app *a) {
    fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
    a->follow = true;
}

// A preview that the processor has to draw costs more than it shows: the page keeps its pictures then.
bool bro_gl_software(void) {
    const char *name = (const char *)glGetString(GL_RENDERER);
    return !name || strstr(name, "llvmpipe") || strstr(name, "softpipe") || strstr(name, "SWR");
}

int bro_follow_read(char *key, size_t nkey, char *value, size_t nvalue) {
    static char in[4096];
    static size_t len;
    ssize_t n = read(STDIN_FILENO, in + len, sizeof in - 1 - len);
    if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) return -1;
    if (n < 0) return 0;
    len += (size_t)n;
    in[len] = 0;
    int heard = 0;
    char *line = in, *end;
    for (; (end = strchr(line, '\n')); line = end + 1) {   // only the newest one counts
        *end = 0;
        json_object *said = json_tokener_parse(line), *k, *v;
        if (said && json_object_is_type(said, json_type_object) && json_object_object_get_ex(said, "show", &k) &&
            json_object_object_get_ex(said, "value", &v)) {
            snprintf(key, nkey, "%s", json_object_get_string(k));
            snprintf(value, nvalue, "%s", json_object_is_type(v, json_type_null) ? "" :
                     json_object_is_type(v, json_type_string) ? json_object_get_string(v) :
                     json_object_to_json_string_ext(v, JSON_C_TO_STRING_PLAIN));
            heard = 1;
        }
        if (said) json_object_put(said);
    }
    len = strlen(line);
    memmove(in, line, len + 1);
    if (len == sizeof in - 1) len = 0;
    return heard;
}

static uint8_t *jpeg_read(const char *path, int least, int *w, int *h) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    uint8_t *data = NULL, *out = NULL;
    long size = fseek(f, 0, SEEK_END) ? 0 : ftell(f);
    rewind(f);
    if (size > 0 && size < 64 << 20 && (data = malloc((size_t)size)) && fread(data, 1, (size_t)size, f) == (size_t)size) {
        tjhandle tj = tjInitDecompress();
        int ss, cs, n, iw, ih;
        if (tj && !tjDecompressHeader3(tj, data, (unsigned long)size, &iw, &ih, &ss, &cs)) {
            // the smallest of the decoder's own sizes that still covers the window
            const tjscalingfactor *by = tjGetScalingFactors(&n);
            *w = iw;
            *h = ih;
            for (int i = 0; by && i < n; i++) {
                int sw = TJSCALED(iw, by[i]);
                if (sw >= least && sw < *w) *w = sw, *h = TJSCALED(ih, by[i]);
            }
            if ((out = malloc((size_t)*w * (size_t)*h * 4)) &&
                tjDecompress2(tj, data, (unsigned long)size, out, *w, *w * 4, *h, TJPF_RGBA, 0)) {
                free(out);
                out = NULL;
            }
        }
        if (tj) tjDestroy(tj);
    }
    free(data);
    fclose(f);
    return out;
}

bool bro_follow_desktop(struct bro_capture *c, const char *path, int w, int h) {
    int iw = 0, ih = 0;
    uint8_t *from = path[0] ? bro_png_read(path, &iw, &ih) : NULL;
    if (!from && path[0]) from = jpeg_read(path, w, &iw, &ih);
    if (!from) return false;
    bro_capture_free(c);
    c->size = (size_t)w * (size_t)h * 4;
    c->data = mmap(NULL, c->size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (c->data == MAP_FAILED) {
        c->data = NULL;
        free(from);
        return false;
    }
    // fill the window from the middle of the picture, as the wallpaper does
    double by = fmin((double)iw / w, (double)ih / h), ox = (iw - w * by) / 2, oy = (ih - h * by) / 2;
    uint8_t *to = c->data;
    for (int y = 0; y < h; y++) {
        double sy = fmin(ih - 1.001, fmax(0, oy + (y + .5) * by - .5));
        int y0 = (int)sy, fy = (int)((sy - y0) * 256);
        for (int x = 0; x < w; x++, to += 4) {
            double sx = fmin(iw - 1.001, fmax(0, ox + (x + .5) * by - .5));
            int x0 = (int)sx, fx = (int)((sx - x0) * 256);
            const uint8_t *p = from + ((size_t)y0 * iw + x0) * 4, *q = p + (size_t)iw * 4;
            for (int k = 0; k < 4; k++)
                to[k] = (uint8_t)(((p[k] * (256 - fx) + p[k + 4] * fx) * (256 - fy) + (q[k] * (256 - fx) + q[k + 4] * fx) * fy) >> 16);
        }
    }
    free(from);
    c->w = w;
    c->h = h;
    c->stride = w * 4;
    c->format = WL_SHM_FORMAT_ABGR8888;
    c->ready = true;
    return true;
}
