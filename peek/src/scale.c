// scale.c - making a picture smaller, row by row, so a huge one never has to fit in memory. Linked into the box itself.
// SPDX-License-Identifier: MIT
#include "box.h"

#include <stdlib.h>
#include <string.h>

// Every pixel out is the average of the area it covers.
struct scaler {
    int sw, sh, dw, dh, y, out;
    uint8_t *dst;
    int dstride;
    int *x0;               // first source px of each pixel out
    uint16_t *wa, *wb;     // weight of the first and the last source px, 0..256
    float *acc, *line;     // the row being gathered, and one source row made narrow
    float weight;
};
struct scaler *scaler_new(int sw, int sh, int dw, int dh, uint8_t *dst, int dstride) {
    struct scaler *s = calloc(1, sizeof *s);
    if (!s) abort();
    *s = (struct scaler){.sw = sw, .sh = sh, .dw = dw, .dh = dh, .dst = dst, .dstride = dstride};
    s->x0 = malloc((size_t)(dw + 1) * sizeof *s->x0);
    s->wa = malloc((size_t)(dw + 1) * sizeof *s->wa);
    s->wb = malloc((size_t)(dw + 1) * sizeof *s->wb);
    s->acc = calloc((size_t)dw * 4, sizeof *s->acc);
    s->line = malloc((size_t)dw * 4 * sizeof *s->line);
    if (!s->x0 || !s->wa || !s->wb || !s->acc || !s->line) abort();
    for (int x = 0; x <= dw; x++) {
        double e = (double)x * sw / dw;
        s->x0[x] = (int)e;
        s->wa[x] = (uint16_t)((1 - (e - (int)e)) * 256 + .5);
        s->wb[x] = (uint16_t)((e - (int)e) * 256 + .5);
    }
    return s;
}
static void put_row(struct scaler *s) {
    if (s->out >= s->dh) return;
    uint8_t *d = s->dst + (size_t)s->out * s->dstride;
    float k = 1.f / s->weight;
    for (int i = 0; i < s->dw * 4; i++) {
        float v = s->acc[i] * k + .5f;
        d[i] = v > 255.f ? 255 : (uint8_t)v;
    }
    s->out++;
}
static void next_row(struct scaler *s) {
    put_row(s);
    memset(s->acc, 0, (size_t)s->dw * 4 * sizeof *s->acc);
    s->weight = 0;
}
static void gather(struct scaler *s, float w) {
    for (int i = 0; i < s->dw * 4; i++) s->acc[i] += s->line[i] * w;
    s->weight += w;
}
void scaler_row(struct scaler *s, const uint8_t *row) {
    if (s->sw == s->dw && s->sh == s->dh) {
        if (s->out < s->dh) memcpy(s->dst + (size_t)s->out++ * s->dstride, row, (size_t)s->dw * 4);
        return;
    }
    for (int x = 0; x < s->dw; x++) {
        int a = s->x0[x], z = s->x0[x + 1];
        const uint8_t *p = row + (size_t)a * 4;
        uint32_t w = s->wa[x], c0 = p[0] * w, c1 = p[1] * w, c2 = p[2] * w, c3 = p[3] * w, sum = w;
        for (int i = a + 1; i < z; i++) {
            p += 4;
            c0 += p[0] * 256u, c1 += p[1] * 256u, c2 += p[2] * 256u, c3 += p[3] * 256u, sum += 256;
        }
        uint32_t wb = z < s->sw && z > a ? s->wb[x + 1] : 0;
        if (wb) {
            p += 4;
            c0 += p[0] * wb, c1 += p[1] * wb, c2 += p[2] * wb, c3 += p[3] * wb, sum += wb;
        }
        float k = 1.f / (float)sum, *l = s->line + (size_t)x * 4;
        l[0] = (float)c0 * k, l[1] = (float)c1 * k, l[2] = (float)c2 * k, l[3] = (float)c3 * k;
    }
    // this row covers dh/sh of a row out, which may straddle two
    double a = (double)s->y * s->dh / s->sh, z = (double)(s->y + 1) * s->dh / s->sh;
    s->y++;
    int first = (int)(a + 1e-9), last = (int)(z - 1e-9);
    if (first > s->out) next_row(s);     // the row before ended exactly here
    if (first >= last) gather(s, (float)(z - a));
    else {
        gather(s, (float)(last - a));
        next_row(s);
        gather(s, (float)(z - last));
    }
    if (s->y == s->sh) put_row(s);
}
void scaler_free(struct scaler *s) {
    free(s->x0), free(s->wa), free(s->wb), free(s->acc), free(s->line), free(s);
}

void scale_pic(const uint8_t *src, int sw, int sh, int sstride, uint8_t *dst, int dw, int dh, bool pixels) {
    if (dw <= sw && dh <= sh) {
        struct scaler *s = scaler_new(sw, sh, dw, dh, dst, dw * 4);
        for (int y = 0; y < sh; y++) scaler_row(s, src + (size_t)y * sstride);
        scaler_free(s);
        return;
    }
    // larger: whole pixels for tiny art, else a smooth blend
    for (int y = 0; y < dh; y++) {
        double fy = (y + .5) * sh / dh - .5;
        int y0 = pixels ? (int)((long)y * sh / dh) : MAX(0, (int)fy), y1 = MIN(y0 + 1, sh - 1);
        float ty = pixels ? 0 : MAX(0.f, (float)(fy - y0));
        const uint8_t *r0 = src + (size_t)y0 * sstride, *r1 = src + (size_t)y1 * sstride;
        uint8_t *d = dst + (size_t)y * dw * 4;
        for (int x = 0; x < dw; x++, d += 4) {
            double fx = (x + .5) * sw / dw - .5;
            int x0 = pixels ? (int)((long)x * sw / dw) : MAX(0, (int)fx), x1 = MIN(x0 + 1, sw - 1);
            float tx = pixels ? 0 : MAX(0.f, (float)(fx - x0));
            for (int c = 0; c < 4; c++) {
                float a = r0[x0 * 4 + c] * (1 - tx) + r0[x1 * 4 + c] * tx, z = r1[x0 * 4 + c] * (1 - tx) + r1[x1 * 4 + c] * tx;
                d[c] = (uint8_t)(a * (1 - ty) + z * ty + .5f);
            }
        }
    }
}

void backing(uint8_t *px, int w, int h) {
    // premultiplied BGRA in, opaque out. Dark ink gets a light ground, light ink a dark one.
    double lum = 0, cover = 0;
    size_t n = (size_t)w * h, step = n / 40000 + 1;
    for (size_t i = 0; i < n; i += step) {
        const uint8_t *p = px + i * 4;
        lum += .114 * p[0] + .587 * p[1] + .299 * p[2];
        cover += p[3];
    }
    if (cover >= 254.5 * (double)(n / step)) return;
    bool light = cover > 0 && lum / cover < .42;
    uint32_t g[3] = {light ? 244 : 30, light ? 238 : 21, light ? 236 : 18};
    for (size_t i = 0; i < n; i++) {
        uint8_t *p = px + i * 4;
        if (p[3] == 255) continue;
        uint32_t k = 255 - p[3];
        for (int c = 0; c < 3; c++) p[c] = (uint8_t)MIN(255u, p[c] + (g[c] * k + 127) / 255);
        p[3] = 255;
    }
}
