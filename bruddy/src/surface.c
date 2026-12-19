// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <cairo.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "layer.h"
#include "viewport.h"
#include "idle.h"
#include "power.h"
#include "lock.h"
#include "fraction.h"

struct output {
    struct wl_output *wl;
    uint32_t id;
    char name[256];
};
struct app {
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct wl_seat *seat;
    struct zwlr_layer_shell_v1 *shell;
    struct wp_viewporter *viewporter;
    struct ext_idle_notifier_v1 *idle;
    struct zwlr_output_power_manager_v1 *power;
    struct hyprland_lock_notifier_v1 *lock;
    struct wp_fractional_scale_manager_v1 *fraction;
    struct wl_surface *surface;
    struct zwlr_layer_surface_v1 *layer;
    struct wp_viewport *viewport;
    struct wp_fractional_scale_v1 *scale;
    struct wl_callback *frame;
    struct output outputs[64], *output;
    const char *wanted;
    const char *directory;
    char pose[64];
    unsigned background, next_background;
    cairo_surface_t *furniture;
    int x, y, width, height;
    uint32_t plane;
    unsigned scale120;
    bool awake, locked, configured, dirty, done;
};

static void reset(struct app *a) {
    if (a->frame) wl_callback_destroy(a->frame);
    if (a->scale) wp_fractional_scale_v1_destroy(a->scale);
    if (a->viewport) wp_viewport_destroy(a->viewport);
    if (a->layer) zwlr_layer_surface_v1_destroy(a->layer);
    if (a->surface) wl_surface_destroy(a->surface);
    a->frame = NULL;
    a->scale = NULL;
    a->viewport = NULL;
    a->layer = NULL;
    a->surface = NULL;
    a->configured = false;
}

static void release(void *data, struct wl_buffer *buffer) {
    (void)data;
    wl_buffer_destroy(buffer);
}
static const struct wl_buffer_listener buffer_listener = {release};

static void frame_done(void *data, struct wl_callback *frame, uint32_t ms) {
    (void)ms;
    ((struct app *)data)->frame = NULL;
    wl_callback_destroy(frame);
}
static const struct wl_callback_listener frame_listener = {frame_done};

// The stationary layer and pose share one commit, input region and scale.
// Keep only the current underlay decoded, even during a change of scene.
static void background(struct app *a, unsigned id) {
    if (id == a->background) return;
    if (a->furniture) cairo_surface_destroy(a->furniture);
    a->background = id;
    a->furniture = NULL;
    char path[4096];
    if (!id || snprintf(path, sizeof(path), "%s/terrain_%u.png", a->directory, id) >= (int)sizeof(path))
        return;
    cairo_surface_t *image = cairo_image_surface_create_from_png(path);
    if (cairo_surface_status(image) == CAIRO_STATUS_SUCCESS) a->furniture = image;
    else cairo_surface_destroy(image);
}

static void paint(struct app *a, cairo_t *ctx, cairo_surface_t *image) {
    if (a->furniture && cairo_image_surface_get_width(a->furniture) == cairo_image_surface_get_width(image)
                     && cairo_image_surface_get_height(a->furniture) == cairo_image_surface_get_height(image)) {
        cairo_set_source_surface(ctx, a->furniture, 0, 0);
        cairo_paint(ctx);
    }
    cairo_set_source_surface(ctx, image, 0, 0);
    cairo_paint(ctx);
}

static void draw(struct app *a) {
    a->dirty = false;
    char path[4096];
    if (snprintf(path, sizeof(path), "%s/%s.png", a->directory, a->pose) >= (int)sizeof(path))
        return;
    cairo_surface_t *image = cairo_image_surface_create_from_png(path);
    if (cairo_surface_status(image) != CAIRO_STATUS_SUCCESS) {
        cairo_surface_destroy(image);
        return;
    }
    int src_w = cairo_image_surface_get_width(image);
    int src_h = cairo_image_surface_get_height(image);
    int w = (a->width * a->scale120 + 119) / 120, h = (a->height * a->scale120 + 119) / 120;
    int stride = cairo_format_stride_for_width(CAIRO_FORMAT_ARGB32, w);
    int bytes = h * stride;
    int fd = memfd_create("bruddy-pose", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, bytes) < 0) {
        if (fd >= 0) close(fd);
        cairo_surface_destroy(image);
        return;
    }
    void *mem = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mem == MAP_FAILED) {
        close(fd);
        cairo_surface_destroy(image);
        return;
    }
    cairo_surface_t *dest = cairo_image_surface_create_for_data(mem, CAIRO_FORMAT_ARGB32, w, h, stride);
    cairo_t *ctx = cairo_create(dest);
    cairo_scale(ctx, (double)w / src_w, (double)h / src_h);
    paint(a, ctx, image);
    cairo_destroy(ctx);
    cairo_surface_flush(dest);
    cairo_surface_destroy(dest);
    cairo_surface_destroy(image);
    munmap(mem, bytes);

    struct wl_shm_pool *pool = wl_shm_create_pool(a->shm, fd, bytes);
    struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    wl_buffer_add_listener(buffer, &buffer_listener, NULL);
    zwlr_layer_surface_v1_set_margin(a->layer, a->y, 0, 0, a->x);
    wl_surface_attach(a->surface, buffer, 0, 0);
    wl_surface_damage_buffer(a->surface, 0, 0, w, h);
    a->frame = wl_surface_frame(a->surface);
    wl_callback_add_listener(a->frame, &frame_listener, a);
    wl_surface_commit(a->surface);
}

static void configure(void *data, struct zwlr_layer_surface_v1 *layer,
                      uint32_t serial, uint32_t w, uint32_t h) {
    struct app *a = data;
    zwlr_layer_surface_v1_ack_configure(layer, serial);
    a->configured = (!w || w == (unsigned)a->width) && (!h || h == (unsigned)a->height);
    if (!a->configured) a->done = true;
}
static void closed(void *data, struct zwlr_layer_surface_v1 *layer) {
    (void)layer;
    ((struct app *)data)->done = true;
}
static const struct zwlr_layer_surface_v1_listener layer_listener = {configure, closed};

static void scale_changed(void *data, struct wp_fractional_scale_v1 *scale, uint32_t value) {
    (void)scale;
    struct app *a = data;
    if (value >= 60 && value <= 720 && value != a->scale120) {
        a->scale120 = value;
        a->dirty = true;
    }
}
static const struct wp_fractional_scale_v1_listener scale_listener = {scale_changed};

static void map(struct app *a) {
    a->surface = wl_compositor_create_surface(a->compositor);
    struct wl_region *empty = wl_compositor_create_region(a->compositor);
    wl_surface_set_input_region(a->surface, empty);
    wl_region_destroy(empty);
    a->viewport = wp_viewporter_get_viewport(a->viewporter, a->surface);
    wp_viewport_set_destination(a->viewport, a->width, a->height);
    if (a->fraction) {
        a->scale = wp_fractional_scale_manager_v1_get_fractional_scale(a->fraction, a->surface);
        wp_fractional_scale_v1_add_listener(a->scale, &scale_listener, a);
    }
    a->layer = zwlr_layer_shell_v1_get_layer_surface(a->shell, a->surface, a->output->wl,
                a->plane, "hyprbro-bruddy");
    zwlr_layer_surface_v1_add_listener(a->layer, &layer_listener, a);
    zwlr_layer_surface_v1_set_keyboard_interactivity(a->layer,
                0);
    zwlr_layer_surface_v1_set_exclusive_zone(a->layer, -1);
    zwlr_layer_surface_v1_set_anchor(a->layer,
                ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT);
    zwlr_layer_surface_v1_set_margin(a->layer, a->y, 0, 0, a->x);
    zwlr_layer_surface_v1_set_size(a->layer, a->width, a->height);
    wl_surface_commit(a->surface);
    a->dirty = true;
}

static void mode(void *data, struct zwlr_output_power_v1 *p, uint32_t value) {
    (void)p;
    ((struct app *)data)->awake = value == ZWLR_OUTPUT_POWER_V1_MODE_ON;
}
static void fail_power(void *data, struct zwlr_output_power_v1 *p) {
    (void)p;
    ((struct app *)data)->awake = false;
}
static const struct zwlr_output_power_v1_listener power_listener = {mode, fail_power};
static void locked(void *data, struct hyprland_lock_notification_v1 *n) {
    (void)n;
    ((struct app *)data)->locked = true;
}
static void unlocked(void *data, struct hyprland_lock_notification_v1 *n) {
    (void)n;
    ((struct app *)data)->locked = false;
}
static const struct hyprland_lock_notification_v1_listener lock_listener = {locked, unlocked};
static void idled(void *data, struct ext_idle_notification_v1 *n) {
    (void)data; (void)n;
    puts("sleep");
}
static void resumed(void *data, struct ext_idle_notification_v1 *n) {
    (void)data; (void)n;
    puts("wake");
}
static const struct ext_idle_notification_v1_listener idle_listener = {idled, resumed};

static void output_name(void *data, struct wl_output *out, const char *name) {
    (void)out;
    snprintf(((struct output *)data)->name, 256, "%s", name);
}
static void output_geometry(void *data, struct wl_output *output, int32_t x, int32_t y,
                            int32_t w, int32_t h, int32_t subpixel, const char *make,
                            const char *model, int32_t transform) {
    (void)data; (void)output; (void)x; (void)y; (void)w; (void)h;
    (void)subpixel; (void)make; (void)model; (void)transform;
}
static void output_mode(void *data, struct wl_output *output, uint32_t flags,
                        int32_t w, int32_t h, int32_t refresh) {
    (void)data; (void)output; (void)flags; (void)w; (void)h; (void)refresh;
}
static void output_done(void *data, struct wl_output *output) {(void)data; (void)output;}
static void output_scale(void *data, struct wl_output *output, int32_t scale) {
    (void)data; (void)output; (void)scale;
}
static void output_description(void *data, struct wl_output *output, const char *desc) {
    (void)data; (void)output; (void)desc;
}
static const struct wl_output_listener output_listener = {
    output_geometry, output_mode, output_done, output_scale, output_name, output_description
};

static void global(void *data, struct wl_registry *r, uint32_t id, const char *iface, uint32_t version) {
    struct app *a = data;
#define BIND(field, type, v) if (!strcmp(iface, #type) && version >= v) \
    a->field = wl_registry_bind(r, id, &type##_interface, v)
    BIND(compositor, wl_compositor, 4);
    BIND(seat, wl_seat, 1);
    BIND(shm, wl_shm, 1);
    BIND(shell, zwlr_layer_shell_v1, 1);
    BIND(viewporter, wp_viewporter, 1);
    BIND(idle, ext_idle_notifier_v1, 1);
    BIND(power, zwlr_output_power_manager_v1, 1);
    BIND(lock, hyprland_lock_notifier_v1, 1);
    BIND(fraction, wp_fractional_scale_manager_v1, 1);
#undef BIND
    if (!strcmp(iface, "wl_output") && version >= 4)
        for (size_t i = 0; i < sizeof(a->outputs) / sizeof(*a->outputs); i++) {
            struct output *o = &a->outputs[i];
            if (o->wl) continue;
            o->wl = wl_registry_bind(r, id, &wl_output_interface, 4);
            o->id = id;
            wl_output_add_listener(o->wl, &output_listener, o);
            break;
        }
}
static void removed(void *data, struct wl_registry *r, uint32_t id) {
    (void)r;
    struct app *a = data;
    if (a->output && a->output->id == id) a->done = true;
}
static const struct wl_registry_listener registry_listener = {global, removed};

static void command(struct app *a, char *line) {
    if (!a->awake || a->locked) return;
    int x = a->x, y = a->y;
    // An older surface ignores this prefix and keeps showing normal poses.
    // Latch it only with the next pose, even across a split pipe read.
    if (*line == '+') {
        unsigned id;
        char tail;
        if (sscanf(line+1, "%9u%c", &id, &tail) == 1) a->next_background = id;
        return;
    }
    unsigned scene = a->next_background;
    a->next_background = 0;
    char *margin = strchr(line, ' ');
    if (margin) {
        char tail;
        *margin++ = 0;
        if (sscanf(margin, "%6d %6d %c", &x, &y, &tail) != 2 || x < 0 || y < 0) return;
    }
    size_t len = strlen(line);
    if (!len || len >= sizeof(a->pose) || strspn(line, "abcdefghijklmnopqrstuvwxyz0123456789_") != len)
        return;
    if (x == a->x && y == a->y && !strcmp(a->pose, line) && scene == a->background) return;
    background(a, scene);
    memcpy(a->pose, line, len + 1);
    a->x = x;
    a->y = y;
    a->dirty = true;
}

int main(int argc, char **argv) {
    if (argc != 9 && argc != 10) return 2;
    struct app a = {.wanted = argv[1], .directory = argv[2], .x = atoi(argv[3]), .y = atoi(argv[4]),
                    .width = atoi(argv[5]), .height = atoi(argv[6]), .scale120 = atoi(argv[7]),
                    .plane = ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM};
    if (argc == 10) {
        if (!strcmp(argv[9], "top")) a.plane = ZWLR_LAYER_SHELL_V1_LAYER_TOP;
        else if (!strcmp(argv[9], "overlay")) a.plane = ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY;
        else return 2;
    }
    int idle_ms = atoi(argv[8]);
    if (a.width <= 0 || a.width > 320 || a.height <= 0 || a.height > 320 ||
        a.x < 0 || a.y < 0 || a.scale120 < 60 || a.scale120 > 720 || idle_ms <= 0) return 2;
    setvbuf(stdout, NULL, _IOLBF, 0);
    a.display = wl_display_connect(NULL);
    if (!a.display) return 1;
    struct wl_registry *registry = wl_display_get_registry(a.display);
    wl_registry_add_listener(registry, &registry_listener, &a);
    if (wl_display_roundtrip(a.display) < 0 || wl_display_roundtrip(a.display) < 0) return 1;
    for (size_t i = 0; i < sizeof(a.outputs) / sizeof(*a.outputs); i++)
        if (a.outputs[i].wl && !strcmp(a.outputs[i].name, a.wanted)) a.output = &a.outputs[i];
    if (!a.output || !a.compositor || !a.seat || !a.shm || !a.shell || !a.viewporter ||
        !a.idle || !a.power || !a.lock) return 1;
    struct zwlr_output_power_v1 *output = zwlr_output_power_manager_v1_get_output_power(a.power, a.output->wl);
    zwlr_output_power_v1_add_listener(output, &power_listener, &a);
    struct hyprland_lock_notification_v1 *lock = hyprland_lock_notifier_v1_get_lock_notification(a.lock);
    hyprland_lock_notification_v1_add_listener(lock, &lock_listener, &a);
    struct ext_idle_notification_v1 *idle = ext_idle_notifier_v1_get_idle_notification(a.idle, idle_ms, a.seat);
    ext_idle_notification_v1_add_listener(idle, &idle_listener, &a);
    if (wl_display_roundtrip(a.display) < 0) return 1;

    char pending[128];
    size_t used = 0;
    int reported_visible = -1;
    while (!a.done) {
        bool visible = a.awake && !a.locked;
        if (visible != reported_visible) {
            reported_visible = visible;
            puts(visible ? "visible" : "hidden");
            if (!visible) {
                a.pose[0] = 0;
                a.next_background = 0;
                background(&a, 0);
                if (a.surface) reset(&a);
            }
        }
        if (a.awake && !a.locked && a.pose[0] && !a.surface) map(&a);
        if (a.surface && a.configured && a.dirty && !a.frame) draw(&a);
        int flushed = wl_display_flush(a.display);
        if (flushed < 0 && errno != EAGAIN) break;
        struct pollfd fds[] = {
            {wl_display_get_fd(a.display), POLLIN | (flushed < 0 ? POLLOUT : 0), 0},
            {STDIN_FILENO, POLLIN, 0},
        };
        if (poll(fds, 2, -1) < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (fds[0].revents & (POLLHUP | POLLERR)) break;
        if ((fds[0].revents & POLLIN) && wl_display_dispatch(a.display) < 0) break;
        if (fds[1].revents & POLLIN) {
            ssize_t count = read(STDIN_FILENO, pending + used, sizeof(pending) - used);
            if (count <= 0) break;
            used += count;
            char *newline;
            while ((newline = memchr(pending, '\n', used))) {
                size_t len = newline - pending;
                pending[len] = 0;
                command(&a, pending);
                used -= len + 1;
                memmove(pending, newline + 1, used);
            }
            if (used == sizeof(pending)) break;
        }
        if (fds[1].revents & (POLLHUP | POLLERR)) break;
    }
    reset(&a);
    background(&a, 0);
    wl_display_flush(a.display);
    wl_display_disconnect(a.display);
    return 0;
}
