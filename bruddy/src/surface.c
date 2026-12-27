// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <cairo.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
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
// A few buffers are reused for every frame. The compositor copies one and hands
// it straight back, so three are enough and a late one only delays a frame.
struct frame {
    struct wl_buffer *wl;
    uint32_t *pixels;
    bool busy;
};
// One breath, already drawn. It plays here on the shared monotonic clock, so
// the worker sleeps until the next one and either side knows the current step.
struct breath {
    int64_t began, period;
    int runs, at;
    struct { uint64_t id; int until; } run[36];  // a tile, and the step after its last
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
    int tiles;
    uint64_t background, next_background;
    cairo_surface_t *furniture;
    int x, y, width, height;
    uint32_t plane;
    unsigned scale120;
    struct frame frames[3], *shown;
    int frame_w, frame_h, shown_x, shown_y;
    struct breath breath;
    bool awake, locked, configured, dirty, done;
};

static void drop_frames(struct app *a) {
    for (size_t i = 0; i < sizeof(a->frames) / sizeof(*a->frames); i++) {
        struct frame *f = &a->frames[i];
        if (f->wl) wl_buffer_destroy(f->wl);
        if (f->pixels) munmap(f->pixels, (size_t)a->frame_w * a->frame_h * 4);
        *f = (struct frame){0};
    }
    a->shown = NULL;
}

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
    drop_frames(a);
}

static void release(void *data, struct wl_buffer *buffer) {
    (void)buffer;
    ((struct frame *)data)->busy = false;
}
static const struct wl_buffer_listener buffer_listener = {release};

// A buffer the compositor is not reading. The shown one is kept for comparison.
static struct frame *free_frame(struct app *a, int w, int h) {
    if (w != a->frame_w || h != a->frame_h) drop_frames(a);
    a->frame_w = w;
    a->frame_h = h;
    for (size_t i = 0; i < sizeof(a->frames) / sizeof(*a->frames); i++) {
        struct frame *f = &a->frames[i];
        if (f->busy || f == a->shown) continue;
        if (f->wl) return f;
        int bytes = w * h * 4, fd = memfd_create("bruddy-pose", MFD_CLOEXEC);
        void *mem = MAP_FAILED;
        if (fd >= 0 && !ftruncate(fd, bytes))
            mem = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (mem != MAP_FAILED) {
            struct wl_shm_pool *pool = wl_shm_create_pool(a->shm, fd, bytes);
            f->wl = wl_shm_pool_create_buffer(pool, 0, w, h, w * 4, WL_SHM_FORMAT_ARGB8888);
            wl_shm_pool_destroy(pool);
            wl_buffer_add_listener(f->wl, &buffer_listener, f);
            f->pixels = mem;
        }
        if (fd >= 0) close(fd);
        return f->wl ? f : NULL;
    }
    return NULL;
}

static void frame_done(void *data, struct wl_callback *frame, uint32_t ms) {
    (void)ms;
    ((struct app *)data)->frame = NULL;
    wl_callback_destroy(frame);
}
static const struct wl_callback_listener frame_listener = {frame_done};

// The companion (speech) still supplies named pictures. The desktop actor
// passes one anonymous file descriptor at startup and only IDs on stdin.
struct tile_header { uint64_t id; uint32_t width, height; };

// Read a tile into `into` when it already has that many pixels, else into a new
// image. The worker draws at the output's own scale, so the first is usual.
static cairo_surface_t *load_tile(struct app *a, const char *name, uint32_t *into, int w, int h, bool *direct) {
    if (a->tiles < 0) {
        char path[4096];
        if (snprintf(path, sizeof(path), "%s/%s.png", a->directory, name) >= (int)sizeof(path))
            return NULL;
        cairo_surface_t *s = cairo_image_surface_create_from_png(path);
        if (cairo_surface_status(s) == CAIRO_STATUS_SUCCESS) return s;
        cairo_surface_destroy(s);
        return NULL;
    }
    const char *suffix = strrchr(name, '_');
    uint64_t id;
    char extra;
    if (!suffix || sscanf(suffix + 1, "%20" SCNu64 "%c", &id, &extra) != 1) return NULL;
    off_t offset = (uint32_t)id;
    struct tile_header header;
    cairo_surface_t *image = NULL;
    // POSIX locks belong to the two processes, even on an inherited fd.
    // Keep a private snapshot while the pose is drawn and shown.
    struct flock lock = {.l_type = F_RDLCK, .l_whence = SEEK_SET};
    if (fcntl(a->tiles, F_SETLKW, &lock) < 0) return NULL;
    if (pread(a->tiles, &header, sizeof(header), offset) == sizeof(header) && header.id == id &&
        header.width && header.width <= 320 * 6 && header.height && header.height <= 320 * 6) {
        ssize_t size = header.width * header.height * 4;
        if (into && (int)header.width == w && (int)header.height == h) {
            *direct = pread(a->tiles, into, size, offset + sizeof(header)) == size;
        } else {
            image = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, header.width, header.height);
            if (cairo_surface_status(image) != CAIRO_STATUS_SUCCESS ||
                pread(a->tiles, cairo_image_surface_get_data(image), size, offset + sizeof(header)) != size) {
                cairo_surface_destroy(image);
                image = NULL;
            } else cairo_surface_mark_dirty(image);
        }
    }
    lock.l_type = F_UNLCK;
    fcntl(a->tiles, F_SETLK, &lock);
    return image;
}

// The stationary layer and pose share one commit, input region and scale.
// Keep only the current underlay decoded, even during a change of scene.
static void background(struct app *a, uint64_t id) {
    if (id == a->background) return;
    if (a->furniture) cairo_surface_destroy(a->furniture);
    a->background = id;
    a->furniture = NULL;
    if (!id) return;
    char name[64];
    snprintf(name, sizeof(name), "terrain_%" PRIu64, id);
    a->furniture = load_tile(a, name, NULL, 0, 0, NULL);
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

// The smallest box that holds every changed pixel. False when there is none.
static bool changed(const uint32_t *old, const uint32_t *new, int w, int h, int box[4]) {
    int top = 0, bottom = h, left = w, right = 0;
    while (top < h && !memcmp(old + top * w, new + top * w, w * 4)) top++;
    if (top == h) return false;
    while (!memcmp(old + (bottom - 1) * w, new + (bottom - 1) * w, w * 4)) bottom--;
    for (int y = top; y < bottom; y++) {
        const uint32_t *a = old + y * w, *b = new + y * w;
        int x = 0;
        while (x < left && a[x] == b[x]) x++;
        left = x;
        x = w;
        while (x > right && a[x - 1] == b[x - 1]) x--;
        right = x;
    }
    box[0] = left;
    box[1] = top;
    box[2] = right - left;
    box[3] = bottom - top;
    return true;
}

static void draw(struct app *a) {
    int w = (a->width * a->scale120 + 119) / 120, h = (a->height * a->scale120 + 119) / 120;
    struct frame *next = free_frame(a, w, h);
    if (!next) return;  // still dirty, and drawn as soon as one comes back
    a->dirty = false;
    bool direct = false;
    cairo_surface_t *image = load_tile(a, a->pose, a->furniture ? NULL : next->pixels, w, h, &direct);
    if (!image && !direct) return;
    if (image) {
        int src_w = cairo_image_surface_get_width(image);
        int src_h = cairo_image_surface_get_height(image);
        memset(next->pixels, 0, (size_t)w * h * 4);
        cairo_surface_t *dest = cairo_image_surface_create_for_data((unsigned char *)next->pixels,
                                                                    CAIRO_FORMAT_ARGB32, w, h, w * 4);
        cairo_t *ctx = cairo_create(dest);
        cairo_scale(ctx, (double)w / src_w, (double)h / src_h);
        paint(a, ctx, image);
        cairo_destroy(ctx);
        cairo_surface_finish(dest);
        cairo_surface_destroy(dest);
        cairo_surface_destroy(image);
    }

    // Tell the compositor only what moved. It redraws, and blurs, no more than that.
    int box[4] = {0, 0, w, h};
    if (a->shown && a->x == a->shown_x && a->y == a->shown_y &&
        !changed(a->shown->pixels, next->pixels, w, h, box)) return;
    if (!a->shown || a->x != a->shown_x || a->y != a->shown_y)
        zwlr_layer_surface_v1_set_margin(a->layer, a->y, 0, 0, a->x);
    bool first = !a->shown;
    a->shown = next;
    a->shown_x = a->x;
    a->shown_y = a->y;
    next->busy = true;
    wl_surface_attach(a->surface, next->wl, 0, 0);
    wl_surface_damage_buffer(a->surface, box[0], box[1], box[2], box[3]);
    a->frame = wl_surface_frame(a->surface);
    wl_callback_add_listener(a->frame, &frame_listener, a);
    wl_surface_commit(a->surface);
    if (first && a->tiles >= 0) puts("drawn");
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

static int64_t monotonic(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * INT64_C(1000000000) + t.tv_nsec;
}

// Show the tile that is due. Returns the time until the next one, or -1.
static int64_t breathe(struct app *a) {
    struct breath *b = &a->breath;
    if (!b->runs) return -1;
    int64_t now = monotonic();
    int due = b->at < 0 ? 0 : b->at;
    while (due < b->runs - 1 && now >= b->began + b->period * b->run[due].until) due++;
    if (due != b->at) {
        b->at = due;
        char pose[sizeof(a->pose)];
        snprintf(pose, sizeof(pose), "terrain_%" PRIu64, b->run[due].id);
        if (strcmp(pose, a->pose)) {
            memcpy(a->pose, pose, sizeof(pose));
            a->dirty = true;
        }
    }
    if (due == b->runs - 1) {
        b->runs = 0;
        return -1;
    }
    // Covered or still drawing: the compositor asks when it wants the next frame.
    if (a->dirty && a->frame) return -1;
    int64_t left = b->began + b->period * b->run[due].until - now;
    return left > 0 ? left : 0;
}

// "*began period x y id:steps id:steps ..."
static void start_breath(struct app *a, char *line) {
    struct breath b = {.at = -1};
    int x, y, used = 0, step = 0;
    uint64_t scene = a->next_background;
    a->next_background = 0;
    if (sscanf(line, "%20" SCNd64 " %12" SCNd64 " %6d %6d%n", &b.began, &b.period, &x, &y, &used) != 4 ||
        b.period < 1000000 || x < 0 || y < 0) return;
    for (line += used; *line; line += used) {
        int steps;
        if (b.runs == 36 || sscanf(line, " %20" SCNu64 ":%2d%n", &b.run[b.runs].id, &steps, &used) != 2 ||
            steps < 1 || steps > 36) return;
        step += steps;
        b.run[b.runs++].until = step;
    }
    if (!b.runs) return;
    if (x != a->x || y != a->y || scene != a->background) a->dirty = true;
    background(a, scene);
    a->x = x;
    a->y = y;
    a->breath = b;
}

static void command(struct app *a, char *line) {
    if (*line != '+') a->breath.runs = 0;  // anything newer than the breath replaces it
    if (!a->awake || a->locked) return;
    if (*line == '*') {
        start_breath(a, line + 1);
        return;
    }
    int x = a->x, y = a->y;
    // Latch it only with the next pose, even across a split pipe read.
    if (*line == '+') {
        uint64_t id;
        char tail;
        if (sscanf(line+1, "%20" SCNu64 "%c", &id, &tail) == 1) a->next_background = id;
        return;
    }
    uint64_t scene = a->next_background;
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
    a.tiles = -1;
    if (!strncmp(a.directory, "tiles:", 6)) {
        char tail;
        if (sscanf(a.directory + 6, "%9d%c", &a.tiles, &tail) != 1 || a.tiles < 3) return 2;
    }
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

    char pending[2048];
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
                a.breath.runs = 0;
                background(&a, 0);
                if (a.surface) reset(&a);
            }
        }
        int64_t wait = breathe(&a);
        if (a.awake && !a.locked && a.pose[0] && !a.surface) map(&a);
        if (a.surface && a.configured && a.dirty && !a.frame) draw(&a);
        int flushed = wl_display_flush(a.display);
        if (flushed < 0 && errno != EAGAIN) break;
        struct pollfd fds[] = {
            {wl_display_get_fd(a.display), POLLIN | (flushed < 0 ? POLLOUT : 0), 0},
            {STDIN_FILENO, POLLIN, 0},
        };
        struct timespec until = {wait / 1000000000, wait % 1000000000};
        if (ppoll(fds, 2, wait < 0 ? NULL : &until, NULL) < 0) {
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
