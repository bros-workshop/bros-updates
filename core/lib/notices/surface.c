/* Minimal Wayland host. The parent supplies premultiplied ARGB frames via stdin.
 * All dimensions and click rectangles in the header are in logical pixels. */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "layer-shell.h"

struct rect {
    uint32_t x, y, width, height;
};
struct hit {
    uint32_t id;
    struct rect body, close;
};
struct frame {
    uint32_t serial, width, height, anchor, scale, count;
    struct hit hits[3];
};
/* A receiver from an earlier release sends only the close-button rectangles. */
struct close_frame {
    uint32_t serial, width, height, anchor, scale, count;
    struct { uint32_t id; struct rect close; } hits[3];
};
struct app {
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct wl_seat *seat;
    struct wl_pointer *pointer;
    struct wl_surface *surface;
    struct zwlr_layer_shell_v1 *shell;
    struct zwlr_layer_surface_v1 *layer;
    struct wl_buffer *pending;
    struct frame frame;
    bool card_clicks;
    bool configured;
    bool closed;
    int x, y;
};

static bool read_all(void *buffer, size_t remaining)
{
    char *cursor = buffer;
    while (remaining > 0) {
        ssize_t result = read(STDIN_FILENO, cursor, remaining);
        if (result < 0 && errno == EINTR)
            continue;
        if (result <= 0)
            return false;
        remaining -= result;
        cursor += result;
    }
    return true;
}

static void buffer_release(void *data, struct wl_buffer *buffer)
{
    (void)data;
    wl_buffer_destroy(buffer);
}

static const struct wl_buffer_listener buffer_listener = {.release = buffer_release};

static void commit_done(void *data, struct wl_callback *callback, uint32_t time)
{
    (void)time;
    uint32_t serial = (uintptr_t)data;
    wl_callback_destroy(callback);
    printf("shown %u\n", serial);
    fflush(stdout);
}

static const struct wl_callback_listener commit_listener = {.done = commit_done};

static void attach(struct app *app)
{
    if (!app->pending || !app->configured)
        return;
    struct wl_region *region = wl_compositor_create_region(app->compositor);
    for (uint32_t i = 0; i < app->frame.count; ++i) {
        const struct rect *body = &app->frame.hits[i].body;
        wl_region_add(region, body->x, body->y, body->width, body->height);
    }
    wl_surface_set_input_region(app->surface, region);
    wl_region_destroy(region);
    wl_surface_set_buffer_scale(app->surface, app->frame.scale);
    wl_surface_attach(app->surface, app->pending, 0, 0);
    wl_surface_damage(app->surface, 0, 0, INT32_MAX, INT32_MAX);
    wl_surface_commit(app->surface);
    app->pending = NULL;
    struct wl_callback *confirmation = wl_display_sync(app->display);
    wl_callback_add_listener(confirmation, &commit_listener, (void *)(uintptr_t)app->frame.serial);
}

static void layer_configure(void *data, struct zwlr_layer_surface_v1 *layer,
                            uint32_t serial, uint32_t width, uint32_t height)
{
    (void)width;
    (void)height;
    struct app *app = data;
    zwlr_layer_surface_v1_ack_configure(layer, serial);
    app->configured = true;
    attach(app);
}

static void layer_closed(void *data, struct zwlr_layer_surface_v1 *layer)
{
    (void)layer;
    struct app *app = data;
    app->closed = true;
}

static const struct zwlr_layer_surface_v1_listener layer_listener = {
    .configure = layer_configure, .closed = layer_closed,
};

static void pointer_enter(void *data, struct wl_pointer *pointer, uint32_t serial,
                          struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y)
{
    (void)pointer;
    (void)serial;
    (void)surface;
    struct app *app = data;
    app->x = wl_fixed_to_int(x);
    app->y = wl_fixed_to_int(y);
}

static void pointer_leave(void *data, struct wl_pointer *pointer, uint32_t serial,
                          struct wl_surface *surface)
{
    (void)pointer;
    (void)serial;
    (void)surface;
    struct app *app = data;
    app->x = app->y = -1;
}

static void pointer_motion(void *data, struct wl_pointer *pointer, uint32_t time, wl_fixed_t x, wl_fixed_t y)
{
    (void)time;
    pointer_enter(data, pointer, 0, NULL, x, y);
}

static bool contains(const struct rect *rect, unsigned x, unsigned y)
{
    return x >= rect->x && x - rect->x < rect->width && y >= rect->y && y - rect->y < rect->height;
}

static void pointer_button(void *data, struct wl_pointer *pointer, uint32_t serial,
                           uint32_t time, uint32_t button, uint32_t state)
{
    (void)pointer;
    (void)serial;
    (void)time;
    struct app *app = data;
    if ((button != BTN_LEFT && button != BTN_MIDDLE) || state != WL_POINTER_BUTTON_STATE_PRESSED
        || app->x < 0 || app->y < 0)
        return;
    for (uint32_t i = 0; i < app->frame.count; ++i) {
        const struct hit *hit = &app->frame.hits[i];
        unsigned x = app->x, y = app->y;
        if (contains(&hit->body, x, y)) {
            const bool dismiss = button == BTN_MIDDLE || contains(&hit->close, x, y);
            printf("%s %u\n", dismiss ? "click" : "open", hit->id);
            fflush(stdout);
            return;
        }
    }
}

static void pointer_axis(void *data, struct wl_pointer *pointer, uint32_t time, uint32_t axis, wl_fixed_t value)
{
    (void)data;
    (void)pointer;
    (void)time;
    (void)axis;
    (void)value;
}

static const struct wl_pointer_listener pointer_listener = {
    .enter = pointer_enter, .leave = pointer_leave, .motion = pointer_motion,
    .button = pointer_button, .axis = pointer_axis,
};

static void seat_capabilities(void *data, struct wl_seat *seat, uint32_t capabilities)
{
    struct app *app = data;
    if ((capabilities & WL_SEAT_CAPABILITY_POINTER) && !app->pointer) {
        app->pointer = wl_seat_get_pointer(seat);
        wl_pointer_add_listener(app->pointer, &pointer_listener, app);
    } else if (!(capabilities & WL_SEAT_CAPABILITY_POINTER) && app->pointer) {
        wl_pointer_destroy(app->pointer);
        app->pointer = NULL;
    }
}

static const struct wl_seat_listener seat_listener = {.capabilities = seat_capabilities};

static void registry_add(void *data, struct wl_registry *registry, uint32_t name,
                         const char *interface, uint32_t version)
{
    struct app *app = data;
    if (strcmp(interface, wl_compositor_interface.name) == 0 && version >= 3)
        app->compositor = wl_registry_bind(registry, name, &wl_compositor_interface, 3);
    else if (strcmp(interface, wl_shm_interface.name) == 0)
        app->shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
    else if (strcmp(interface, zwlr_layer_shell_v1_interface.name) == 0)
        app->shell = wl_registry_bind(registry, name, &zwlr_layer_shell_v1_interface, 1);
    else if (strcmp(interface, wl_seat_interface.name) == 0 && !app->seat) {
        app->seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
        wl_seat_add_listener(app->seat, &seat_listener, app);
    }
}

static void registry_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data;
    (void)registry;
    (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = registry_add, .global_remove = registry_remove,
};

static bool next_frame(struct app *app)
{
    struct frame frame;
    if (app->card_clicks) {
        if (!read_all(&frame, sizeof frame))
            return false;
    } else {
        struct close_frame old;
        if (!read_all(&old, sizeof old))
            return false;
        frame = (struct frame){.serial = old.serial, .width = old.width, .height = old.height,
                               .anchor = old.anchor, .scale = old.scale, .count = old.count};
        for (size_t i = 0; i < 3; ++i)
            frame.hits[i] = (struct hit){.id = old.hits[i].id, .body = old.hits[i].close, .close = old.hits[i].close};
    }
    if (!frame.width && !frame.height) {
        if (app->pending) {
            wl_buffer_destroy(app->pending);
            app->pending = NULL;
        }
        if (app->layer) {
            zwlr_layer_surface_v1_destroy(app->layer);
            wl_surface_destroy(app->surface);
            app->layer = NULL;
            app->surface = NULL;
            app->configured = false;
        }
        return true;
    }
    if (!frame.width || frame.width > 600 || !frame.height || frame.height > 1600
        || frame.scale < 1 || frame.scale > 2 || frame.count > 3
        || (frame.anchor != 5 && frame.anchor != 6 && frame.anchor != 9 && frame.anchor != 10))
        return false;
    int width = frame.width * frame.scale;
    int height = frame.height * frame.scale;
    size_t size = width * height * 4;
    int fd = memfd_create("bros-notices", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, size) < 0) {
        if (fd >= 0)
            close(fd);
        return false;
    }
    void *pixels = mmap(NULL, size, PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) {
        close(fd);
        return false;
    }
    bool valid = read_all(pixels, size);
    munmap(pixels, size);
    if (!valid) {
        close(fd);
        return false;
    }
    struct wl_shm_pool *pool = wl_shm_create_pool(app->shm, fd, size);
    close(fd);
    struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, width, height, width * 4, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    if (app->pending)
        wl_buffer_destroy(app->pending);
    app->pending = buffer;
    wl_buffer_add_listener(buffer, &buffer_listener, NULL);
    if (!app->layer) {
        app->surface = wl_compositor_create_surface(app->compositor);
        app->layer = zwlr_layer_shell_v1_get_layer_surface(
            app->shell, app->surface, NULL, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "bros-notices");
        zwlr_layer_surface_v1_add_listener(app->layer, &layer_listener, app);
        zwlr_layer_surface_v1_set_exclusive_zone(app->layer, -1);
    }
    unsigned margin = 22;
    zwlr_layer_surface_v1_set_anchor(app->layer, frame.anchor);
    zwlr_layer_surface_v1_set_margin(app->layer, frame.anchor & 1 ? margin : 0,
        frame.anchor & 8 ? margin : 0, frame.anchor & 2 ? margin : 0, frame.anchor & 4 ? margin : 0);
    zwlr_layer_surface_v1_set_size(app->layer, frame.width, frame.height);
    app->frame = frame;
    if (app->configured)
        attach(app);
    else
        wl_surface_commit(app->surface);
    return true;
}

int main(void)
{
    struct app app = {.x = -1, .y = -1};
    app.display = wl_display_connect(NULL);
    if (!app.display)
        return EXIT_FAILURE;
    struct wl_registry *registry = wl_display_get_registry(app.display);
    wl_registry_add_listener(registry, &registry_listener, &app);
    if (wl_display_roundtrip(app.display) < 0 || !app.compositor || !app.shm || !app.shell)
        return EXIT_FAILURE;
    const char *clicks = getenv("BROS_NOTICES_CARD_CLICKS");
    app.card_clicks = clicks && !strcmp(clicks, "1");
    puts(app.card_clicks ? "ready clicks" : "ready");
    fflush(stdout);
    struct pollfd fds[] = {
        {.fd = wl_display_get_fd(app.display), .events = POLLIN},
        {.fd = STDIN_FILENO, .events = POLLIN},
    };
    while (!app.closed) {
        if (wl_display_dispatch_pending(app.display) < 0)
            break;
        int result = wl_display_flush(app.display);
        if (result < 0 && errno != EAGAIN)
            break;
        fds[0].events = POLLIN | (result < 0 ? POLLOUT : 0);
        if (poll(fds, 2, -1) < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        if ((fds[0].revents & (POLLERR | POLLHUP)) || (fds[1].revents & POLLERR))
            break;
        if ((fds[0].revents & POLLIN) && wl_display_dispatch(app.display) < 0)
            break;
        if ((fds[1].revents & (POLLIN | POLLHUP)) && !next_frame(&app))
            break;
    }
    wl_display_disconnect(app.display);
    return EXIT_SUCCESS;
}
