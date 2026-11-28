// image.c - PNG read/write (libpng) and text rendering (pango/cairo) to premultiplied RGBA.
// SPDX-License-Identifier: MIT
#include "bro.h"

#include <pango/pangocairo.h>
#include <png.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

bool bro_png_write(const char *path, const uint8_t *rgba, int w, int h, bool flip_y) {
    FILE *f = fopen(path, "wb");
    if (!f) return false;
    png_structp png = png_create_write_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, NULL);
    png_infop info = png_create_info_struct(png);
    if (setjmp(png_jmpbuf(png))) {
        png_destroy_write_struct(&png, &info);
        fclose(f);
        return false;
    }
    png_init_io(png, f);
    png_set_compression_level(png, 6);
    png_set_IHDR(png, info, (png_uint_32)w, (png_uint_32)h, 8, PNG_COLOR_TYPE_RGB_ALPHA, PNG_INTERLACE_NONE,
                 PNG_COMPRESSION_TYPE_DEFAULT, PNG_FILTER_TYPE_DEFAULT);
    png_write_info(png, info);
    for (int y = 0; y < h; y++) {
        int sy = flip_y ? h - 1 - y : y;
        png_write_row(png, (png_const_bytep)(rgba + (size_t)sy * w * 4));
    }
    png_write_end(png, NULL);
    png_destroy_write_struct(&png, &info);
    fclose(f);
    return true;
}

uint8_t *bro_png_read(const char *path, int *w, int *h) {
    png_image img;
    memset(&img, 0, sizeof img);
    img.version = PNG_IMAGE_VERSION;
    if (!png_image_begin_read_from_file(&img, path)) return NULL;
    img.format = PNG_FORMAT_RGBA;
    uint8_t *buf = malloc(PNG_IMAGE_SIZE(img));
    if (!buf || !png_image_finish_read(&img, NULL, buf, 0, NULL)) {
        free(buf);
        png_image_free(&img);
        return NULL;
    }
    *w = (int)img.width;
    *h = (int)img.height;
    return buf;
}

uint8_t *bro_text_rgba(const char *text, const char *font, float px, bro_rgb col, float alpha, int *w, int *h, int max_w) {
    cairo_surface_t *probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
    cairo_t *cr = cairo_create(probe);
    PangoLayout *lay = pango_cairo_create_layout(cr);
    PangoFontDescription *fd = pango_font_description_from_string(font);
    pango_font_description_set_absolute_size(fd, px * PANGO_SCALE);
    pango_layout_set_font_description(lay, fd);
    pango_layout_set_text(lay, text, -1);
    if (max_w > 0) {
        pango_layout_set_width(lay, max_w * PANGO_SCALE);
        pango_layout_set_ellipsize(lay, PANGO_ELLIPSIZE_END);
    }
    PangoRectangle ink, logical;
    pango_layout_get_pixel_extents(lay, &ink, &logical);
    int tw = logical.width + 4, th = logical.height + 4;
    if (tw < 1) tw = 1;
    if (th < 1) th = 1;
    cairo_surface_t *surf = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, tw, th);
    cairo_t *c2 = cairo_create(surf);
    cairo_set_source_rgba(c2, col.r, col.g, col.b, alpha);
    cairo_move_to(c2, 2 - logical.x, 2 - logical.y);
    pango_cairo_update_layout(c2, lay);
    pango_cairo_show_layout(c2, lay);
    cairo_surface_flush(surf);
    // cairo ARGB32 = premultiplied BGRA in memory (little endian) -> premultiplied RGBA
    int stride = cairo_image_surface_get_stride(surf);
    const uint8_t *src = cairo_image_surface_get_data(surf);
    uint8_t *out = malloc((size_t)tw * th * 4);
    for (int y = 0; y < th; y++)
        for (int x = 0; x < tw; x++) {
            const uint8_t *s = src + (size_t)y * stride + x * 4;
            uint8_t *d = out + ((size_t)y * tw + x) * 4;
            d[0] = s[2];
            d[1] = s[1];
            d[2] = s[0];
            d[3] = s[3];
        }
    cairo_destroy(c2);
    cairo_surface_destroy(surf);
    pango_font_description_free(fd);
    g_object_unref(lay);
    cairo_destroy(cr);
    cairo_surface_destroy(probe);
    *w = tw;
    *h = th;
    return out;
}
