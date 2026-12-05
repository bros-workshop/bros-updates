// outline/test/pattern.c — test wallpaper: one full-output background layer surface with vertical stripes
// (64 px period: 32 light, 32 dark), so a displaced copy of it is easy to measure.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

static struct wl_compositor *comp;
static struct wl_subcompositor *subcompositor;
static struct wl_shm *shm;
static struct zwlr_layer_shell_v1 *shell;
static struct wl_surface *surf, *tile;
static int done;
static const char *wallpaper;
static uint32_t width, height;
static int square;
static int bar;

static void global(void *d, struct wl_registry *r, uint32_t n, const char *i, uint32_t v) {
    (void)d; (void)v;
    if (!strcmp(i, "wl_compositor")) comp = wl_registry_bind(r, n, &wl_compositor_interface, 4);
    else if (!strcmp(i, "wl_subcompositor")) subcompositor = wl_registry_bind(r, n, &wl_subcompositor_interface, 1);
    else if (!strcmp(i, "wl_shm")) shm = wl_registry_bind(r, n, &wl_shm_interface, 1);
    else if (!strcmp(i, "zwlr_layer_shell_v1")) shell = wl_registry_bind(r, n, &zwlr_layer_shell_v1_interface, 1);
}
static void global_remove(void *d, struct wl_registry *r, uint32_t n) { (void)d; (void)r; (void)n; }
static const struct wl_registry_listener registry_listener = {global, global_remove};

static void paint(struct wl_surface *target, uint32_t w, uint32_t h, unsigned update) {
    size_t n = (size_t)w * h * 4;
    int fd = memfd_create("pattern", 0);
    if (fd < 0 || ftruncate(fd, (off_t)n) != 0) { done = 1; return; }
    uint32_t *px = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (px == MAP_FAILED) { close(fd); done = 1; return; }
    if (wallpaper) {
        FILE *image = fopen(wallpaper, "rb");
        const int ok = image && fread(px, 1, n, image) == n;
        if (image) fclose(image);
        if (!ok) { munmap(px, n); close(fd); done = 1; return; }
    } else if (bar) {
        for (size_t i = 0; i < (size_t)w * h; i++) px[i] = 0x78202025;
    } else if (target == tile) {
        const uint32_t color = !update ? 0xffd0d0d0 : update % 2 ? 0xff40a0e0 : 0xffe040a0;
        for (size_t i = 0; i < (size_t)w * h; i++) px[i] = color;
    } else if (square) {
        memset(px, 0, n);
    } else {
        for (uint32_t y = 0; y < h; y++)
            for (uint32_t x = 0; x < w; x++) px[(size_t)y * w + x] = (x / 32) % 2 ? 0xff202020 : 0xffd0d0d0;
    }
    munmap(px, n);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)n);
    struct wl_buffer *buf = wl_shm_pool_create_buffer(pool, 0, (int32_t)w, (int32_t)h, (int32_t)w * 4, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    wl_surface_attach(target, buf, 0, 0);
    wl_surface_damage_buffer(target, 0, 0, (int32_t)w, (int32_t)h);
    wl_surface_commit(target);
    wl_buffer_destroy(buf);
}
static void configure(void *d, struct zwlr_layer_surface_v1 *ls, uint32_t serial, uint32_t w, uint32_t h) {
    (void)d;
    zwlr_layer_surface_v1_ack_configure(ls, serial);
    width = w;
    height = h;
    paint(surf, w, h, 0);
    if (tile) paint(tile, 8, 8, 0);
}
static void closed(void *d, struct zwlr_layer_surface_v1 *ls) { (void)d; (void)ls; done = 1; }
static const struct zwlr_layer_surface_v1_listener layer_listener = {configure, closed};

int main(int argc, char **argv) {
    square = argc == 2 && !strcmp(argv[1], "repaint");
    bar = argc == 2 && !strcmp(argv[1], "bar");
    wallpaper = argc == 2 && !square && !bar ? argv[1] : NULL;
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return 1;
    struct wl_registry *r = wl_display_get_registry(dpy);
    wl_registry_add_listener(r, &registry_listener, NULL);
    wl_display_roundtrip(dpy);
    if (!comp || !shm || !shell) return 1;
    surf = wl_compositor_create_surface(comp);
    if (square) {
        if (!subcompositor) return 1;
        tile = wl_compositor_create_surface(comp);
        struct wl_subsurface *subsurface = wl_subcompositor_get_subsurface(subcompositor, tile, surf);
        wl_subsurface_set_desync(subsurface);
        wl_subsurface_set_position(subsurface, 664, 320);
    }
    struct zwlr_layer_surface_v1 *ls =
        zwlr_layer_shell_v1_get_layer_surface(shell, surf, NULL,
            square ? ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM : bar ? ZWLR_LAYER_SHELL_V1_LAYER_TOP : ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND,
            square ? "outline-test-repaint" : bar ? "outline-test-bar" : "outline-test-pattern");
    zwlr_layer_surface_v1_set_anchor(ls, bar ? 1 | 4 | 8 : 15);
    if (bar) zwlr_layer_surface_v1_set_size(ls, 0, 56);
    zwlr_layer_surface_v1_set_exclusive_zone(ls, -1);
    zwlr_layer_surface_v1_add_listener(ls, &layer_listener, NULL);
    wl_surface_commit(surf);
    if (square) {
        while (!done && !width && wl_display_dispatch(dpy) != -1) {}
        if (done || !width || getchar() == EOF) return 1;
        for (unsigned i = 1; i <= 10; i++) {
            if (i == 10) {
                puts("ready");
                fflush(stdout);
                if (getchar() == EOF) return 1;
            }
            paint(tile, 8, 8, i);
            if (wl_display_roundtrip(dpy) < 0) return 1;
            usleep(100000);
        }
    }
    while (!done && wl_display_dispatch(dpy) != -1) {}
    return 0;
}
