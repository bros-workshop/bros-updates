// pic.c - photos: JPEG and PNG read directly, a camera's RAW through the picture it carries.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "box.h"

#include <libraw/libraw.h>
#include <png.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
// after stdio.h
#include <jpeglib.h>

// ------------------------------------------------------------------------------------------ what the camera wrote down
struct exif { int turn; const uint8_t *thumb; size_t nthumb; int64_t taken; };
struct tiff { const uint8_t *p; size_t n; bool big; };
static uint32_t rd(const struct tiff *t, size_t at, int n) {
    if (at + (size_t)n > t->n || at + (size_t)n < at) return 0;
    uint32_t v = 0;
    for (int i = 0; i < n; i++) v |= (uint32_t)t->p[at + (size_t)i] << 8 * (t->big ? n - 1 - i : i);
    return v;
}
static void ifd(const struct tiff *t, uint32_t at, int depth, struct exif *e) {
    if (!at || depth > 3) return;
    uint32_t n = rd(t, at, 2), off = 0, len = 0;
    if (n > 512) return;
    for (uint32_t i = 0; i < n; i++) {
        size_t q = (size_t)at + 2 + i * 12;
        uint32_t tag = rd(t, q, 2), type = rd(t, q + 2, 2), v = type == 3 ? rd(t, q + 8, 2) : rd(t, q + 8, 4);
        if (tag == 0x112 && depth == 0 && v >= 1 && v <= 8) e->turn = (int)v;
        else if (tag == 0x8769) ifd(t, v, 2, e);
        else if (tag == 0x201) off = v;
        else if (tag == 0x202) len = v;
        else if ((tag == 0x9003 || (tag == 0x132 && !e->taken)) && rd(t, q + 4, 4) >= 19 && (size_t)v + 19 <= t->n) {
            char s[20] = "";
            memcpy(s, t->p + v, 19);
            struct tm tm = {.tm_isdst = -1};
            if (strptime(s, "%Y:%m:%d %H:%M:%S", &tm)) e->taken = timegm(&tm);
        }
    }
    if (off && len && (size_t)off + len <= t->n && len > 100) e->thumb = t->p + off, e->nthumb = len;
    if (depth == 0) ifd(t, rd(t, (size_t)at + 2 + n * 12, 4), 1, e);
}
static struct exif exif_read(const uint8_t *p, size_t n) {
    struct exif e = {.turn = 1};
    if (n < 8) return e;
    struct tiff t = {p, n, p[0] == 'M'};
    ifd(&t, rd(&t, 4, 4), 0, &e);
    return e;
}

// ------------------------------------------------------------------------------------------ JPEG
struct oops { struct jpeg_error_mgr m; jmp_buf at; };
static void jpeg_stop(j_common_ptr c) { longjmp(((struct oops *)c->err)->at, 1); }
static void jpeg_quiet(j_common_ptr c, int level) {}

static void turned(int turn, int w, int h, int *ow, int *oh) { *ow = turn > 4 ? h : w, *oh = turn > 4 ? w : h; }
// src is as the sensor lay; dst the way up it was held
static void turn_pic(const uint32_t *src, int w, int h, int turn, uint32_t *dst) {
    int ow, oh;
    turned(turn, w, h, &ow, &oh);
    for (int by = 0; by < h; by += 32)
        for (int bx = 0; bx < w; bx += 32)
            for (int y = by; y < MIN(by + 32, h); y++)
                for (int x = bx; x < MIN(bx + 32, w); x++) {
                    int X = x, Y = y;
                    switch (turn) {
                    case 2: X = w - 1 - x; break;
                    case 3: X = w - 1 - x, Y = h - 1 - y; break;
                    case 4: Y = h - 1 - y; break;
                    case 5: X = y, Y = x; break;
                    case 6: X = h - 1 - y, Y = x; break;
                    case 7: X = h - 1 - y, Y = w - 1 - x; break;
                    case 8: X = y, Y = w - 1 - x; break;
                    }
                    dst[(size_t)Y * ow + X] = src[(size_t)y * w + x];
                }
}

// One JPEG into a slot. turn 0: as its own EXIF says. Returns false when it isn't one. rough: only the size and the small copy.
static bool jpeg(struct box *b, const uint8_t *p, size_t n, int turn, double grow, int want_w, int want_h, int stage, bool lead) {
    struct jpeg_decompress_struct c;
    struct oops err;
    uint8_t *volatile tmp = NULL, *volatile cut = NULL;
    volatile bool drawn = false;
    volatile int slot = -1, ow = 0, oh = 0;
    c.err = jpeg_std_error(&err.m);
    err.m.error_exit = jpeg_stop;
    err.m.emit_message = jpeg_quiet;
    if (setjmp(err.at)) {
        jpeg_destroy_decompress(&c);
        free(tmp), free(cut);
        if (drawn && slot >= 0) frame(b, slot, ow, oh, stage);    // a cut-off file still shows what it has
        return drawn;
    }
    jpeg_create_decompress(&c);
    jpeg_mem_src(&c, p, n);
    jpeg_save_markers(&c, JPEG_APP0 + 1, 0xffff);
    if (jpeg_read_header(&c, TRUE) != JPEG_HEADER_OK) longjmp(err.at, 1);
    struct exif e = {.turn = 1};
    for (jpeg_saved_marker_ptr k = c.marker_list; k; k = k->next)
        if (k->marker == JPEG_APP0 + 1 && k->data_length > 14 && !memcmp(k->data, "Exif\0\0", 6)) {
            e = exif_read(k->data + 6, k->data_length - 6);
            break;
        }
    if (turn) e.turn = turn;
    int uw, uh, fw = want_w, fh = want_h;
    turned(e.turn, (int)c.image_width, (int)c.image_height, &uw, &uh);
    if (!fw) fit(b, uw, uh, grow, &fw, &fh);
    // The decoder can leave out detail as it reads, by halves. When one of those lands within a twelfth of the room there is,
    // that is the size to show: no second pass over the picture.
    int num = 8;
    for (int k = 1; k < 8; k *= 2)
        if ((uw * k + 7) / 8 >= fw && (uh * k + 7) / 8 >= fh) { num = k; break; }
    if (!want_w)
        for (int k = 1; k < 8; k *= 2) {
            int kw = (uw * k + 7) / 8, kh = (uh * k + 7) / 8;
            if (kw < fw && kw * 12 >= fw * 11) { num = k, fw = grid(b, kw), fh = grid(b, kh); break; }
        }
    if (lead) {
        say(B_SIZE, fw, fh, 0, 0, NULL);
        facts("%d × %d", uw, uh);
        if (e.taken) say(B_WHEN, 0, 0, 0, (int)(uint32_t)e.taken, NULL);
        // the camera's own small copy goes up while a large photo is read
        if (e.thumb && (int64_t)uw * uh > 3000000 && e.nthumb < n) {
            struct tiff probe = {e.thumb, e.nthumb, true};
            if (rd(&probe, 0, 2) == 0xffd8) jpeg(b, e.thumb, e.nthumb, e.turn, 1, fw, fh, 0, false);
        }
    }
    c.scale_num = (unsigned)num, c.scale_denom = 8;
    c.out_color_space = c.jpeg_color_space == JCS_CMYK || c.jpeg_color_space == JCS_YCCK ? JCS_CMYK : JCS_EXT_BGRX;
    c.dct_method = JDCT_IFAST;
    c.do_fancy_upsampling = num == 8 ? TRUE : FALSE;
    jpeg_start_decompress(&c);
    int w = (int)c.output_width, h = (int)c.output_height;
    if ((int64_t)w * h > 400000000) longjmp(err.at, 1);
    slot = slot_get(b);
    uint8_t *px = slot_px(b, slot);
    int tw, th;
    turned(e.turn, w, h, &tw, &th);
    bool cmyk = c.out_color_space == JCS_CMYK, larger = tw < fw || th < fh;
    bool trim = !larger && tw - fw < 8 && th - fh < 8;     // a few px over the grid: cut, don't blend
    ow = fw, oh = fh;
    // Straight into the slot when nothing else has to happen to it.
    bool direct = e.turn == 1 && !larger;
    struct scaler *s = direct && !trim ? scaler_new(w, h, fw, fh, px, fw * 4) : NULL;
    cut = malloc((size_t)w * 4 * 4 + 64);
    if (!direct) tmp = malloc((size_t)w * h * 4);
    if (!cut || (!direct && !tmp)) longjmp(err.at, 1);
    if (direct) memset(px, 0, (size_t)fw * fh * 4), drawn = true;
    while (c.output_scanline < c.output_height) {
        JSAMPROW rows[4];
        int y = (int)c.output_scanline;
        for (int i = 0; i < 4; i++) rows[i] = direct ? cut + (size_t)w * 4 * i : tmp + (size_t)MIN(y + i, h - 1) * w * 4;
        int got = (int)jpeg_read_scanlines(&c, rows, (JDIMENSION)MIN(4, h - y));
        for (int i = 0; i < got; i++) {
            uint8_t *r = rows[i];
            if (cmyk)
                for (int x = 0; x < w; x++) {
                    uint8_t *q = r + x * 4, C = q[0], M = q[1], Y = q[2], K = q[3];
                    q[0] = (uint8_t)(Y * K / 255), q[1] = (uint8_t)(M * K / 255), q[2] = (uint8_t)(C * K / 255), q[3] = 255;
                }
            if (s) scaler_row(s, r);
            else if (direct && y + i < fh) memcpy(px + (size_t)(y + i) * fw * 4, r, (size_t)fw * 4);
        }
    }
    if (s) scaler_free(s);
    if (!direct) {
        uint8_t *up = tmp;
        if (e.turn != 1) {
            up = malloc((size_t)w * h * 4);
            if (!up) longjmp(err.at, 1);
            turn_pic((uint32_t *)tmp, w, h, e.turn, (uint32_t *)up);
        }
        if (trim)
            for (int y = 0; y < fh; y++) memcpy(px + (size_t)y * fw * 4, up + (size_t)y * tw * 4, (size_t)fw * 4);
        else scale_pic(up, tw, th, tw * 4, px, fw, fh, false);
        if (up != tmp) free(up);
    }
    jpeg_finish_decompress(&c);
    jpeg_destroy_decompress(&c);
    free(tmp), free(cut);
    frame(b, slot, fw, fh, stage);
    return true;
}

// ------------------------------------------------------------------------------------------ PNG
struct from { const uint8_t *p; size_t n, at; };
static void png_take(png_structp g, png_bytep out, size_t n) {
    struct from *f = png_get_io_ptr(g);
    if (n > f->n - f->at) png_error(g, "short");
    memcpy(out, f->p + f->at, n);
    f->at += n;
}
static void png_hush(png_structp g, png_const_charp s) {}
static void png_stop(png_structp g, png_const_charp s) { png_longjmp(g, 1); }
static bool png(struct box *b, const uint8_t *p, size_t n) {
    png_structp g = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, png_stop, png_hush);
    png_infop i = png_create_info_struct(g);
    struct from f = {p, n, 0};
    uint8_t *volatile rows = NULL;
    volatile int slot = -1, dw = 0, dh = 0;
    volatile bool see = false;
    if (setjmp(png_jmpbuf(g))) {
        png_destroy_read_struct(&g, &i, NULL);
        free(rows);
        if (slot < 0) return false;
        if (see) backing(slot_px(b, slot), dw, dh);
        frame(b, slot, dw, dh, 1);
        return true;
    }
    png_set_read_fn(g, &f, png_take);
    png_set_user_limits(g, 60000, 60000);
    png_read_info(g, i);
    int w = (int)png_get_image_width(g, i), h = (int)png_get_image_height(g, i), type = png_get_color_type(g, i);
    see = (type & PNG_COLOR_MASK_ALPHA) || png_get_valid(g, i, PNG_INFO_tRNS);
    bool tiny = w <= 64 && h <= 64;
    int fw, fh;
    fit(b, w, h, tiny ? MAX(1, (int)(256 * b->scale / MAX(w, h))) : 1, &fw, &fh);
    dw = fw, dh = fh;
    say(B_SIZE, fw, fh, 0, 0, NULL);
    facts("%d × %d", w, h);
    png_set_expand(g);
    png_set_strip_16(g);
    png_set_gray_to_rgb(g);
    png_set_bgr(g);
    png_set_add_alpha(g, 255, PNG_FILLER_AFTER);
    int passes = png_set_interlace_handling(g);
    png_read_update_info(g, i);
    bool all = passes > 1 || fw > w || fh > h;
    if (all && (int64_t)w * h > 200000000) png_longjmp(g, 1);
    rows = malloc((size_t)w * 4 * (all ? (size_t)h : 1));
    if (!rows) png_longjmp(g, 1);
    int k = slot_get(b);
    uint8_t *px = slot_px(b, k);
    memset(px, 0, (size_t)fw * fh * 4);
    slot = k;
    struct scaler *s = all ? NULL : scaler_new(w, h, fw, fh, px, fw * 4);
    for (int pass = 0; pass < passes; pass++)
        for (int y = 0; y < h; y++) {
            uint8_t *r = rows + (all ? (size_t)y * w * 4 : 0);
            png_read_row(g, r, NULL);
            if (pass < passes - 1) continue;
            if (see)
                for (int x = 0; x < w; x++) {
                    uint8_t *q = r + x * 4;
                    if (q[3] < 255)
                        for (int c = 0; c < 3; c++) q[c] = (uint8_t)((q[c] * q[3] + 127) / 255);
                }
            if (s) scaler_row(s, r);
        }
    if (s) scaler_free(s);
    else scale_pic(rows, w, h, w * 4, px, fw, fh, tiny);
    png_destroy_read_struct(&g, &i, NULL);
    free(rows);
    if (see) backing(px, fw, fh);
    frame(b, k, fw, fh, 1);
    return true;
}

// ------------------------------------------------------------------------------------------ RAW
static bool raw(struct box *b, uint8_t *p, size_t n) {
    libraw_data_t *r = libraw_init(0);
    if (!r || libraw_open_buffer(r, p, n)) return false;
    static const int turns[8] = {1, 1, 1, 3, 1, 8, 6, 1};
    int turn = turns[r->sizes.flip & 7];
    if (r->other.timestamp > 0) {
        // the camera's clock has no zone; libraw read it in this box's, which is UTC
        say(B_WHEN, 0, 0, 0, (int)(uint32_t)r->other.timestamp, NULL);
    }
    int W = r->sizes.iwidth, H = r->sizes.iheight;
    if (!libraw_unpack_thumb(r) && r->thumbnail.thumb && r->thumbnail.tformat == LIBRAW_THUMBNAIL_JPEG && r->thumbnail.twidth >= 640 &&
        jpeg(b, (uint8_t *)r->thumbnail.thumb, r->thumbnail.tlength, turn, 1, 0, 0, 1, true)) {
        if (turn > 4) facts("%d × %d", H, W);
        else facts("%d × %d", W, H);
        return true;
    }
    // no picture inside worth showing: develop it at half size
    r->params.half_size = 1;
    r->params.use_camera_wb = 1;
    r->params.output_bps = 8;
    if (libraw_unpack(r) || libraw_dcraw_process(r)) return false;
    int e = 0;
    libraw_processed_image_t *im = libraw_dcraw_make_mem_image(r, &e);
    if (!im || im->type != LIBRAW_IMAGE_BITMAP || im->colors != 3 || im->bits != 8) return false;
    int w = im->width, h = im->height, fw, fh;
    fit(b, w, h, 1, &fw, &fh);
    say(B_SIZE, fw, fh, 0, 0, NULL);
    facts("%d × %d", W, H);
    int k = slot_get(b);
    struct scaler *s = scaler_new(w, h, fw, fh, slot_px(b, k), fw * 4);
    uint8_t *row = malloc((size_t)w * 4);
    if (!row) return false;
    for (int y = 0; y < h; y++) {
        const uint8_t *q = im->data + (size_t)y * w * 3;
        for (int x = 0; x < w; x++, q += 3) row[x * 4] = q[2], row[x * 4 + 1] = q[1], row[x * 4 + 2] = q[0], row[x * 4 + 3] = 255;
        scaler_row(s, row);
    }
    frame(b, k, fw, fh, 1);
    return true;
}

EXPORT void peek_run(struct box *b) {
    if (b->size > (int64_t)1 << 30) fail("Too large to read");
    uint8_t *p = mmap(NULL, (size_t)b->size, PROT_READ | PROT_WRITE, MAP_PRIVATE | (b->size < 32 << 20 ? MAP_POPULATE : 0), b->file, 0);
    if (p == MAP_FAILED) fail("It can't be read");
    size_t n = (size_t)b->size;
    bool ok;
    if (n > 3 && p[0] == 0xff && p[1] == 0xd8) ok = jpeg(b, p, n, 0, 1, 0, 0, 1, true);
    else if (n > 8 && !memcmp(p, "\x89PNG", 4)) ok = png(b, p, n);
    else ok = raw(b, p, n);
    if (!ok) fail("It looks damaged");
    rest(b);
}
