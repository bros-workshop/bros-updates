// outline/test/window.c — test window: one opaque, fullscreen xdg toplevel in a flat dark gray (0x181818: not black like the arrow, too dark to pass for fire), so the
// tests can check what still shows over a fullscreen window.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "xdg-shell-client-protocol.h"

static struct wl_compositor *comp;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wl_surface *surf;
static int width = 1280, height = 720, done;

static void ping(void *d, struct xdg_wm_base *b, uint32_t serial) { (void)d; xdg_wm_base_pong(b, serial); }
static const struct xdg_wm_base_listener wm_listener = {ping};

static void global(void *d, struct wl_registry *r, uint32_t n, const char *i, uint32_t v) {
    (void)d; (void)v;
    if (!strcmp(i, "wl_compositor")) comp = wl_registry_bind(r, n, &wl_compositor_interface, 4);
    else if (!strcmp(i, "wl_shm")) shm = wl_registry_bind(r, n, &wl_shm_interface, 1);
    else if (!strcmp(i, "xdg_wm_base")) {
        wm = wl_registry_bind(r, n, &xdg_wm_base_interface, 1);
        xdg_wm_base_add_listener(wm, &wm_listener, NULL);
    }
}
static void global_remove(void *d, struct wl_registry *r, uint32_t n) { (void)d; (void)r; (void)n; }
static const struct wl_registry_listener registry_listener = {global, global_remove};

static void paint(void) {
    size_t n = (size_t)width * height * 4;
    int fd = memfd_create("window", 0);
    if (fd < 0 || ftruncate(fd, (off_t)n) < 0) { done = 1; return; }
    uint32_t *px = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (px == MAP_FAILED) { done = 1; return; }
    for (size_t i = 0; i < (size_t)width * height; i++) px[i] = 0xff181818u;
    munmap(px, n);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)n);
    struct wl_buffer *buf = wl_shm_pool_create_buffer(pool, 0, width, height, width * 4, WL_SHM_FORMAT_XRGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    wl_surface_attach(surf, buf, 0, 0);
    struct wl_region *opaque = wl_compositor_create_region(comp);
    wl_region_add(opaque, 0, 0, width, height);
    wl_surface_set_opaque_region(surf, opaque);
    wl_region_destroy(opaque);
    wl_surface_damage_buffer(surf, 0, 0, width, height);
    wl_surface_commit(surf);
}

static void surface_configure(void *d, struct xdg_surface *xs, uint32_t serial) {
    (void)d;
    xdg_surface_ack_configure(xs, serial);
    paint();
}
static const struct xdg_surface_listener surface_listener = {surface_configure};

static void top_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states) {
    (void)d; (void)t; (void)states;
    if (w > 0 && h > 0) { width = w; height = h; }
}
static void top_close(void *d, struct xdg_toplevel *t) { (void)d; (void)t; done = 1; }
static const struct xdg_toplevel_listener top_listener = {top_configure, top_close};

int main(int argc, char **argv) {
    const int normal = argc == 2 && !strcmp(argv[1], "normal");
    if (normal) { width = 960; height = 520; }
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return 1;
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &registry_listener, NULL);
    wl_display_roundtrip(dpy);
    if (!comp || !shm || !wm) return 1;
    surf = wl_compositor_create_surface(comp);
    struct xdg_surface *xs = xdg_wm_base_get_xdg_surface(wm, surf);
    xdg_surface_add_listener(xs, &surface_listener, NULL);
    struct xdg_toplevel *top = xdg_surface_get_toplevel(xs);
    xdg_toplevel_add_listener(top, &top_listener, NULL);
    xdg_toplevel_set_title(top, "outline-test-window");
    xdg_toplevel_set_app_id(top, "outline-test-window");
    if (!normal)
        xdg_toplevel_set_fullscreen(top, NULL);
    wl_surface_commit(surf);
    while (!done && wl_display_dispatch(dpy) != -1) {}
    return 0;
}
