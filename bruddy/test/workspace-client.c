#define _GNU_SOURCE
#include <cairo.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "xdg.h"

static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wl_surface *surface;
static cairo_surface_t *pages[4];
static int width = 1200, height = 650, page;
static bool running = true, configured, tiled;

static void release(void *data, struct wl_buffer *buffer) { wl_buffer_destroy(buffer); }
static const struct wl_buffer_listener buffer_events = {.release = release};

static void repaint(int previous) {
    const int stride = cairo_format_stride_for_width(CAIRO_FORMAT_RGB24, width);
    const int bytes = stride * height;
    const int fd = memfd_create("bruddy-workspace-fixture", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, bytes)) exit(2);
    unsigned char *pixels = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) exit(3);
    cairo_surface_t *canvas = cairo_image_surface_create_for_data(pixels, CAIRO_FORMAT_RGB24, width, height, stride);
    cairo_t *ctx = cairo_create(canvas);
    if (tiled)
        page = width < 900;
    cairo_scale(ctx, (double)width/cairo_image_surface_get_width(pages[page]),
                (double)height/cairo_image_surface_get_height(pages[page]));
    cairo_set_source_surface(ctx, pages[page], 0, 0);
    cairo_paint(ctx);
    cairo_destroy(ctx);
    cairo_surface_destroy(canvas);
    munmap(pixels, bytes);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, bytes);
    close(fd);
    struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, width, height, stride, WL_SHM_FORMAT_XRGB8888);
    wl_shm_pool_destroy(pool);
    wl_buffer_add_listener(buffer, &buffer_events, NULL);
    struct wl_region *region = wl_compositor_create_region(compositor);
    wl_region_add(region, 0, 0, width, height);
    wl_surface_set_opaque_region(surface, region);
    wl_region_destroy(region);
    wl_surface_attach(surface, buffer, 0, 0);
    if ((previous == 1 && page == 0) || (previous == 0 && page == 1)) {
        wl_surface_damage(surface, width*274/1280, height*82/720,
                          width*(1100-274)/1280+2, height*(714-82)/720+2);
    } else if (previous == 1 && (page == 2 || page == 3)) {
        const int x = width*1097/1280;
        const int y = height*(page == 2 ? 70 : 331)/720;
        wl_surface_damage(surface, x, y, width-x, page == 2 ? height*251/720+2 : height-y);
    } else {
        wl_surface_damage(surface, 0, 0, width, height);
    }
    wl_surface_commit(surface);
}

static void configure(void *data, struct xdg_surface *self, uint32_t serial) {
    xdg_surface_ack_configure(self, serial);
    configured = true;
    repaint(-1);
}
static const struct xdg_surface_listener surface_events = {.configure = configure};

static void resize(void *data, struct xdg_toplevel *self, int32_t w, int32_t h, struct wl_array *states) {
    if (w > 0 && h > 0) { width = w; height = h; }
}
static void shut(void *data, struct xdg_toplevel *self) { running = false; }
static const struct xdg_toplevel_listener window_events = {.configure = resize, .close = shut};

static void ping(void *data, struct xdg_wm_base *self, uint32_t serial) { xdg_wm_base_pong(self, serial); }
static const struct xdg_wm_base_listener wm_events = {.ping = ping};

static void announce(void *data, struct wl_registry *registry, uint32_t id, const char *kind, uint32_t version) {
    if (!strcmp(kind, wl_compositor_interface.name) && version >= 4)
        compositor = wl_registry_bind(registry, id, &wl_compositor_interface, 4);
    else if (!strcmp(kind, wl_shm_interface.name))
        shm = wl_registry_bind(registry, id, &wl_shm_interface, 1);
    else if (!strcmp(kind, xdg_wm_base_interface.name))
        wm = wl_registry_bind(registry, id, &xdg_wm_base_interface, 1);
}
static void retire(void *data, struct wl_registry *registry, uint32_t id) {}
static const struct wl_registry_listener registry_events = {.global = announce, .global_remove = retire};

int main(int argc, char *argv[]) {
    tiled = argc == 4 && !strcmp(argv[3], "--scene");
    if (argc != 3 && !tiled) return 1;
    for (int i = 0; i < 4; ++i) {
        char *path;
        if (asprintf(&path, "%s/page-%d.png", argv[1], tiled ? i%2 : i) < 0) return 1;
        pages[i] = cairo_image_surface_create_from_png(path);
        free(path);
        if (cairo_surface_status(pages[i])) return 4;
    }
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) return 5;
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_events, NULL);
    if (wl_display_roundtrip(display) < 0 || !compositor || !shm || !wm) return 6;
    xdg_wm_base_add_listener(wm, &wm_events, NULL);
    surface = wl_compositor_create_surface(compositor);
    struct xdg_surface *role = xdg_wm_base_get_xdg_surface(wm, surface);
    xdg_surface_add_listener(role, &surface_events, NULL);
    struct xdg_toplevel *top = xdg_surface_get_toplevel(role);
    xdg_toplevel_add_listener(top, &window_events, NULL);
    xdg_toplevel_set_app_id(top, "com.t3tools.T3Code");
    xdg_toplevel_set_title(top, argv[2]);
    if (!tiled) xdg_toplevel_set_maximized(top);
    wl_surface_commit(surface);
    struct pollfd events[2] = {{.fd = wl_display_get_fd(display), .events = POLLIN},
                               {.fd = STDIN_FILENO, .events = POLLIN}};
    while (running) {
        wl_display_flush(display);
        if (poll(events, 2, 100) < 0) break;
        if (events[0].revents && wl_display_dispatch(display) < 0) break;
        if (events[1].revents) {
            char command;
            if (read(STDIN_FILENO, &command, 1) != 1) break;
            if (configured && command >= '0' && command <= '3') {
                const int previous = page;
                page = command-'0';
                repaint(previous);
            }
        }
    }
    wl_display_disconnect(display);
    return 0;
}
