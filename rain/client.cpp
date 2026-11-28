// SPDX-License-Identifier: MIT
#include "scene.hpp"
#define namespace namespace_name
#include "layer.h"
#undef namespace
#include "lock.h"
#include "power.h"
#include "viewport.h"
#include <wayland-client.h>
#include <cairo.h>
#include <chrono>
#include <cstring>
#include <memory>
#include <sys/mman.h>
#include <poll.h>
#include <unistd.h>

using Clock = std::chrono::steady_clock;
struct Buffer {
    wl_buffer *wl = nullptr;
    uint32_t *pixels = nullptr;
    size_t bytes = 0;
    bool busy = false;
    std::vector<int> cells;
    ~Buffer() {
        if (wl)
            wl_buffer_destroy(wl);
        if (pixels)
            munmap(pixels, bytes);
    }
};
static void released(void *data, wl_buffer *) { static_cast<Buffer *>(data)->busy = false; }
static const wl_buffer_listener bufferListener = {released};

struct Output {
    wl_output *wl;
    uint32_t id;
    std::string name;
};
struct Client {
    wl_display *display = nullptr;
    wl_compositor *compositor = nullptr;
    wl_shm *shm = nullptr;
    zwlr_layer_shell_v1 *shell = nullptr;
    wp_viewporter *viewporter = nullptr;
    hyprland_lock_notifier_v1 *locks = nullptr;
    zwlr_output_power_manager_v1 *power = nullptr;
    wl_surface *surface = nullptr;
    wp_viewport *viewport = nullptr;
    zwlr_layer_surface_v1 *layer = nullptr;
    std::vector<std::unique_ptr<Output>> outputs;
    Output *out = nullptr;
    std::unique_ptr<Scene> scene;
    std::unique_ptr<Buffer> buffers[2];
    std::vector<int> presented;
    bool awake = false, locked = false, done = false;
    int width = 0, height = 0, fade = 0;
    double scale = 1;
    uint32_t accent = 0x00ff55, bg = 0x020a04, head = 0xd8ffe6;
    std::string atlas, name;
    Clock::time_point deadline;

    void reset() {
        if (layer)
            zwlr_layer_surface_v1_destroy(layer);
        if (viewport)
            wp_viewport_destroy(viewport);
        if (surface)
            wl_surface_destroy(surface);
        layer = nullptr;
        viewport = nullptr;
        surface = nullptr;
        for (auto &b : buffers)
            b.reset();
        scene.reset();
        presented.clear();
        width = height = fade = 0;
    }

    void configure(int w, int h) {
        if (w == width && h == height)
            return;
        if (w <= 0 || h <= 0)
            throw std::runtime_error("empty output");
        // Glow has a low spatial frequency. A 3:4 buffer retains glyph detail
        // while cutting shared-memory upload area by 44 percent.
        int pw = std::lround(w * scale * .75), ph = std::lround(h * scale * .75);
        if (pw <= 0 || ph <= 0 || int64_t(pw) * ph > 64000000)
            throw std::runtime_error("unsupported output size");
        width = w;
        height = h;
        wl_surface_set_opaque_region(surface, nullptr);
        wp_viewport_set_destination(viewport, w, h);
        scene =
            std::make_unique<Scene>(pw, ph, atlas.c_str(), std::hash<std::string>{}(name), accent, bg, head);
        presented.clear();
        fade = 0;
        for (auto &b : buffers) {
            b = std::make_unique<Buffer>();
            b->bytes = size_t(pw) * ph * 4;
            int fd = memfd_create("rain", MFD_CLOEXEC);
            if (fd < 0 || ftruncate(fd, b->bytes) < 0)
                throw std::runtime_error("rain buffer allocation failed");
            auto map = mmap(nullptr, b->bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
            if (map == MAP_FAILED)
                throw std::runtime_error("rain buffer mapping failed");
            b->pixels = static_cast<uint32_t *>(map);
            auto pool = wl_shm_create_pool(shm, fd, b->bytes);
            b->wl = wl_shm_pool_create_buffer(pool, 0, pw, ph, pw * 4, WL_SHM_FORMAT_ARGB8888);
            wl_shm_pool_destroy(pool);
            close(fd);
            wl_buffer_add_listener(b->wl, &bufferListener, b.get());
        }
        deadline = Clock::now();
    }

    void frame(Buffer &b) {
        scene->step();
        if (fade == 3) {
            auto opaque = wl_compositor_create_region(compositor);
            wl_region_add(opaque, 0, 0, width, height);
            wl_surface_set_opaque_region(surface, opaque);
            wl_region_destroy(opaque);
        }
        fade = std::min(4, fade + 1);
        int alpha = std::min(255, fade * 64);
        auto damage = scene->paint(b.pixels, b.cells, presented, alpha);
        if (alpha == 255)
            presented = scene->cells;
        if (damage.empty())
            return;
        wl_surface_attach(surface, b.wl, 0, 0);
        for (auto r : damage)
            wl_surface_damage_buffer(surface, r.x, r.y, r.w, r.h);
        wl_surface_commit(surface);
        b.busy = true;
    }
    void run();
};

static void configure(void *p, zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    zwlr_layer_surface_v1_ack_configure(l, serial);
    static_cast<Client *>(p)->configure(w, h);
}
static void closed(void *p, zwlr_layer_surface_v1 *) { static_cast<Client *>(p)->done = true; }
static const zwlr_layer_surface_v1_listener layerListener = {configure, closed};
static void powerMode(void *p, zwlr_output_power_v1 *, uint32_t mode) {
    static_cast<Client *>(p)->awake = mode == ZWLR_OUTPUT_POWER_V1_MODE_ON;
}
static void powerFailed(void *p, zwlr_output_power_v1 *) { static_cast<Client *>(p)->awake = false; }
static const zwlr_output_power_v1_listener powerListener = {powerMode, powerFailed};
static void locked(void *p, hyprland_lock_notification_v1 *) { static_cast<Client *>(p)->locked = true; }
static void unlocked(void *p, hyprland_lock_notification_v1 *) { static_cast<Client *>(p)->locked = false; }
static const hyprland_lock_notification_v1_listener lockListener = {locked, unlocked};
static const wl_output_listener outputListener = {
    [](void *, wl_output *, int32_t, int32_t, int32_t, int32_t, int32_t, const char *, const char *,
       int32_t) {},
    [](void *, wl_output *, uint32_t, int32_t, int32_t, int32_t) {},
    [](void *, wl_output *) {},
    [](void *, wl_output *, int32_t) {},
    [](void *p, wl_output *, const char *name) { static_cast<Output *>(p)->name = name; },
    [](void *, wl_output *, const char *) {}};

static void global(void *data, wl_registry *reg, uint32_t id, const char *iface, uint32_t version) {
    auto &c = *static_cast<Client *>(data);
#define BIND(field, type, v)                                                                                 \
    if (!strcmp(iface, #type) && version >= v)                                                               \
    c.field = static_cast<type *>(wl_registry_bind(reg, id, &type##_interface, v))
    BIND(compositor, wl_compositor, 4);
    BIND(shm, wl_shm, 1);
    BIND(shell, zwlr_layer_shell_v1, 1);
    BIND(locks, hyprland_lock_notifier_v1, 1);
    BIND(power, zwlr_output_power_manager_v1, 1);
    BIND(viewporter, wp_viewporter, 1);
#undef BIND
    if (!strcmp(iface, "wl_output") && version >= 4) {
        auto out = std::make_unique<Output>();
        out->wl = static_cast<wl_output *>(wl_registry_bind(reg, id, &wl_output_interface, 4));
        out->id = id;
        wl_output_add_listener(out->wl, &outputListener, out.get());
        c.outputs.push_back(std::move(out));
    }
}
static void removed(void *p, wl_registry *, uint32_t id) {
    auto &c = *static_cast<Client *>(p);
    if (c.out && c.out->id == id)
        c.done = true;
}
static const wl_registry_listener registryListener = {global, removed};

void Client::run() {
    display = wl_display_connect(nullptr);
    if (!display)
        throw std::runtime_error("no Wayland display");
    wl_registry_add_listener(wl_display_get_registry(display), &registryListener, this);
    wl_display_roundtrip(display);
    wl_display_roundtrip(display);
    for (auto &o : outputs)
        if (o->name == name)
            out = o.get();
    if (!out || !locks || !power || !shell || !compositor || !shm || !viewporter)
        throw std::runtime_error("output or required visibility protocol unavailable");
    auto lock = hyprland_lock_notifier_v1_get_lock_notification(locks);
    hyprland_lock_notification_v1_add_listener(lock, &lockListener, this);
    auto dpms = zwlr_output_power_manager_v1_get_output_power(power, out->wl);
    zwlr_output_power_v1_add_listener(dpms, &powerListener, this);
    wl_display_roundtrip(display);
    while (!done) {
        if (awake && !locked && !layer) {
            surface = wl_compositor_create_surface(compositor);
            viewport = wp_viewporter_get_viewport(viewporter, surface);
            auto empty = wl_compositor_create_region(compositor);
            wl_surface_set_input_region(surface, empty);
            wl_region_destroy(empty);
            layer = zwlr_layer_shell_v1_get_layer_surface(shell, surface, out->wl,
                                                          ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM, "hyprbro-rain");
            zwlr_layer_surface_v1_add_listener(layer, &layerListener, this);
            zwlr_layer_surface_v1_set_anchor(layer, 15);
            zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
            wl_surface_commit(surface);
        } else if ((!awake || locked) && layer)
            reset();
        int timeout = -1;
        if (scene)
            for (auto &b : buffers)
                if (!b->busy) {
                    auto now = Clock::now();
                    if (now >= deadline) {
                        frame(*b);
                        deadline = now + std::chrono::milliseconds(100);
                    }
                    timeout = std::max(
                        1, int(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now())
                                   .count() +
                               1));
                    break;
                }
        int flushed = wl_display_flush(display);
        if (flushed < 0 && errno != EAGAIN)
            break;
        pollfd fd{wl_display_get_fd(display), short(POLLIN | (flushed < 0 ? POLLOUT : 0)), 0};
        if (poll(&fd, 1, timeout) < 0 && errno != EINTR)
            break;
        if (fd.revents & (POLLHUP | POLLERR))
            break;
        if ((fd.revents & POLLIN) && wl_display_dispatch(display) < 0)
            break;
    }
    reset();
}

int main(int argc, char **argv) try {
    if (argc == 5 && !strcmp(argv[1], "--selftest")) {
        Scene s(960, 540, argv[2], 17, 0x00ff53, 0x020a04, 0xc9ffd9);
        std::vector<uint32_t> frames[2] = {std::vector<uint32_t>(s.w * s.h),
                                           std::vector<uint32_t>(s.w * s.h)};
        std::vector<int> bufferCells[2], prev;
        std::vector<uint32_t> desktop(s.w * s.h);
        for (int k = 0; k < std::stoi(argv[4]); k++) {
            s.step();
            auto &pixels = frames[k % 2];
            auto damage = s.paint(pixels.data(), bufferCells[k % 2], prev);
            for (auto rect : damage)
                for (int y = rect.y; y < rect.y + rect.h; ++y) {
                    auto offset = y * s.w + rect.x;
                    std::copy_n(pixels.begin() + offset, rect.w, desktop.begin() + offset);
                }
            prev = s.cells;
            // Compare incremental repaint with a brand-new buffer at each step.
            std::vector<uint32_t> reference(s.w * s.h);
            std::vector<int> empty;
            s.paint(reference.data(), empty, {});
            if (reference != pixels || reference != desktop)
                throw std::runtime_error("incremental frame mismatch");
            auto img = cairo_image_surface_create_for_data((uint8_t *)pixels.data(), CAIRO_FORMAT_ARGB32, s.w,
                                                           s.h, s.w * 4);
            char path[4096];
            snprintf(path, sizeof(path), "%s/%03d.png", argv[3], k);
            if (cairo_surface_write_to_png(img, path) != CAIRO_STATUS_SUCCESS)
                return 1;
            cairo_surface_destroy(img);
        }
        return 0;
    }
    if (argc != 7)
        throw std::runtime_error("expected ATLAS OUTPUT SCALE ACCENT BG HEAD");
    Client c;
    c.atlas = argv[1];
    c.name = argv[2];
    c.scale = std::stod(argv[3]);
    c.accent = std::stoul(argv[4], nullptr, 16);
    c.bg = std::stoul(argv[5], nullptr, 16);
    c.head = std::stoul(argv[6], nullptr, 16);
    c.run();
    return 0;
} catch (const std::exception &e) {
    fprintf(stderr, "rain: %s\n", e.what());
    return 1;
}
