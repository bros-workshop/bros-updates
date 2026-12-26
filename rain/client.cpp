// SPDX-License-Identifier: MIT
#include "blossoms.hpp"
#include "scenes.hpp"
#include "events.hpp"
#include "fireworks.hpp"
#include "snow.hpp"
#define namespace namespace_name
#include "layer.h"
#undef namespace
#include "idle.h"
#include "lock.h"
#include "power.h"
#include "viewport.h"
#include "xdg.h"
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
    std::vector<Rect> petals;
    LivingPainter::Held living;
    Fireworks::Buffer sky;
    Snow::Buffer snow;
    bool fresh = true;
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
    wl_seat *seat = nullptr;
    ext_idle_notifier_v1 *idle = nullptr;
    ext_idle_notification_v1 *input = nullptr;
    wl_surface *surface = nullptr;
    wp_viewport *viewport = nullptr;
    zwlr_layer_surface_v1 *layer = nullptr;
    std::vector<std::unique_ptr<Output>> outputs;
    Output *out = nullptr;
    std::unique_ptr<Scene> scene;
    std::unique_ptr<BlossomScene> blossoms;
    std::vector<Rect> shownPetals;
    bool petalMode = false, petalGarden = false;
    const LivingKind *kind = nullptr;  // a living wallpaper (LIVING.md)
    LivingLook look;
    std::unique_ptr<LivingPainter> living;
    DesktopEvents events;
    PointerWatch pointer;
    Clock::time_point trailDue{};
    // A holiday: one volley or one show, and then this program ends. Or snow, for as long as our input stays open.
    enum Party { None, Volley, Show, Window, Snowing } party = None;
    std::unique_ptr<Fireworks> sparks;
    std::vector<uint32_t> colors;
    Sky sky;
    unsigned seed = 1;
    int count = 1, year = 0;
    double midnight = 0;  // Seconds since 1970, or 0 to start at once.
    bool waiting = false, slow = false;
    double effort = 0;
    std::unique_ptr<Snow> snow;  // It outlives the surface: what settled is still there after the lock screen.
    std::string news;            // The last thing rain/holidays.py said about the windows.
    double hurry = 1, since = 0;
    bool melts = false;
    xdg_wm_base *windows = nullptr;
    xdg_surface *window = nullptr;
    xdg_toplevel *toplevel = nullptr;
    int askedW = 0, askedH = 0;
    Clock::time_point lastFrame;
    std::unique_ptr<Buffer> buffers[2];
    std::vector<int> presented;
    bool awake = false, locked = false, done = false, shownOnce = false, lit = false;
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
        blossoms.reset();
        living.reset();
        sparks.reset();
        shownPetals.clear();
        presented.clear();
        width = height = fade = 0;
        shownOnce = false;
    }

    void configure(int w, int h) {
        if (w == width && h == height)
            return;
        if (w <= 0 || h <= 0)
            throw std::runtime_error("empty output");
        // Glow has a low spatial frequency. A 3:4 buffer retains glyph detail
        // while cutting shared-memory upload area by 44 percent.
        const double detail = kind ? kind->detail : window ? 1 : .75;
        int pw = std::lround(w * scale * detail), ph = std::lround(h * scale * detail);
        if (pw <= 0 || ph <= 0 || int64_t(pw) * ph > 64000000)
            throw std::runtime_error("unsupported output size");
        width = w;
        height = h;
        wl_surface_set_opaque_region(surface, nullptr);
        wp_viewport_set_destination(viewport, w, h);
        auto seed = std::hash<std::string>{}(name);
        if (party == Snowing)
            settle(pw, ph);
        else if (party)
            prepare(pw, ph);
        else if (kind) {
            look.seed = seed;
            living = std::make_unique<LivingPainter>();
            living->scene = kind->make(pw, ph, look);
            shareSun();
        } else if (petalMode)
            blossoms = std::make_unique<BlossomScene>(pw, ph, seed, petalGarden);
        else
            scene = std::make_unique<Scene>(pw, ph, atlas.c_str(), seed, accent, bg, head);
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
        deadline = lastFrame = Clock::now();
    }

    // Where the picture's sun is, for the mouse effect (fx_sun in fluid/effects/slot.c): x and y 0 to 1 across the screen, its
    // radius in heights of it, and our number, so that it counts only while we are here.
    void shareSun() {
        double x, y, r;
        const char *run = getenv("XDG_RUNTIME_DIR"), *instance = getenv("HYPRLAND_INSTANCE_SIGNATURE");
        if (!run || !instance)
            return;
        const std::string path = std::string(run) + "/hyprbro/picture-sun." + instance + "." + name, fresh = path + ".new";
        if (!living->scene->sun(x, y, r)) {
            unlink(path.c_str());
            return;
        }
        if (FILE *f = std::fopen(fresh.c_str(), "we")) {
            std::fprintf(f, "%.5f %.5f %.5f %d\n", x / living->scene->w, y / living->scene->h, r / living->scene->h, int(getpid()));
            if (std::fclose(f) || rename(fresh.c_str(), path.c_str()))
                unlink(fresh.c_str());
        }
    }

    // Seconds until this living wallpaper has something new to show.
    double livingFrame(Buffer &b) {
        const auto now = Clock::now();
        const double due = living->step(std::chrono::duration<double>(now - lastFrame).count());
        lastFrame = now;
        if (living->changed()) {
            const auto damage = living->paint(b.pixels, b.living);
            wl_surface_attach(surface, b.wl, 0, 0);
            for (auto r : damage)
                wl_surface_damage_buffer(surface, r.x, r.y, r.w, r.h);
            wl_surface_commit(surface);
            b.busy = true;
        } else if (!shownOnce) {
            // The first commit puts the empty layer up, so a later change has a place to show.
            for (int y = 0; y < living->scene->h; ++y)
                std::fill_n(b.pixels + size_t(y) * living->scene->w, living->scene->w, 0);
            b.living.fresh = false;
            wl_surface_attach(surface, b.wl, 0, 0);
            wl_surface_damage_buffer(surface, 0, 0, living->scene->w, living->scene->h);
            wl_surface_commit(surface);
            b.busy = true;
        }
        shownOnce = true;
        return due;
    }
    // What happened on the desktop, in the scene's own pixels.
    void hear() {
        const double sx = double(living->scene->w) / width, sy = double(living->scene->h) / height;
        for (const auto &e : events.take()) {
            if (e.kind == DesktopEvent::Covered)
                living->scene->covered();
            else
                living->scene->window(e.kind == DesktopEvent::Opened, e.x * sx, e.y * sy, e.w * sx, e.h * sy);
            deadline = Clock::now();
        }
        double x, y;
        if (living->scene->watchesPointer() && pointer.moved(x, y)) {
            if (Clock::now() >= trailDue) {
                living->scene->trail(mouseEffect());
                trailDue = Clock::now() + std::chrono::seconds(1);
            }
            living->scene->pointer((x - events.left) * sx, (y - events.top) * sy);
            // A scene that is moving sees it in its next picture. Only one at rest is woken for it.
            if (deadline > Clock::now() + std::chrono::milliseconds(100))
                deadline = Clock::now();
        }
        if (living->scene->watchesLights() && (lit || pointer.awake))
            look_up();
    }

    // The lights the mouse effect on this screen shares, in the scene's own pixels. Old news counts as none.
    void look_up() {
        struct {
            char magic[8];
            double t;
            uint32_t n, unused;
            float light[64][4];
        } said{};
        std::vector<AirLight> now;
        const char *run = getenv("XDG_RUNTIME_DIR"), *instance = getenv("HYPRLAND_INSTANCE_SIGNATURE");
        if (run && instance) {
            const int fd = open((std::string(run) + "/hyprbro/mouse-lights." + instance + "." + name).c_str(), O_RDONLY | O_CLOEXEC);
            timespec t;
            clock_gettime(CLOCK_MONOTONIC, &t);
            if (fd >= 0) {
                if (::read(fd, &said, sizeof said) == ssize_t(sizeof said) && !memcmp(said.magic, "BROSLIT1", 8) &&
                    std::abs(double(t.tv_sec) + t.tv_nsec / 1e9 - said.t) < .6)
                    for (uint32_t i = 0; i < std::min(said.n, 64u); ++i)
                        now.push_back({said.light[i][0] * living->scene->w, said.light[i][1] * living->scene->h, said.light[i][2], said.light[i][3] * living->scene->h});
                close(fd);
            }
        }
        if (now.empty() && !lit)
            return;
        if (!lit)
            deadline = std::min(deadline, Clock::now());
        lit = !now.empty();
        living->scene->lights(now);
    }

    int pace() const { return !party ? (petalMode ? 62 : 100) : party == Volley || slow ? 32 : 15; }
    static double clock() {
        return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
    }
    void prepare(int w, int h) {
        sparks = std::make_unique<Fireworks>(w, h, seed, colors, sky);
        if (party == Volley)
            sparks->volley(count);
        else
            sparks->show(year, midnight > 0 ? std::max(0., midnight - clock()) : 0);
        waiting = false;
    }
    // Seconds since the computer started, asleep or not.
    static double uptime() {
        timespec t;
        clock_gettime(CLOCK_BOOTTIME, &t);
        return t.tv_sec + t.tv_nsec / 1e9;
    }
    void settle(int w, int h) {
        if (!snow || snow->w != w || snow->h != h) {
            snow = std::make_unique<Snow>(w, h, w / Snow::width(news), seed, colors.at(0), melts, hurry);
            since = uptime();
        }
        snow->hear(news);
        shownPetals.clear();
        waiting = false;
    }
    // -> seconds until there is something to draw again, or less than 0 for never.
    double drift(Buffer &b) {
        const double at = uptime(), passed = std::max(0., at - since);
        since = at;
        snow->step(std::min(passed, .1), passed);
        auto damage = snow->paint(b.pixels, b.snow, buffers[&b == buffers[0].get()]->snow, shownPetals);
        if (!damage.empty()) {
            joinRects(damage);
            wl_surface_attach(surface, b.wl, 0, 0);
            for (auto r : damage)
                wl_surface_damage_buffer(surface, r.x, r.y, r.w, r.h);
            wl_surface_commit(surface);
            b.busy = true;
        }
        const double rest = snow->rest();
        // A flake moves a pixel or two in this time, and it is soft.
        return rest == 0 ? .042 : rest;
    }
    void light(Buffer &b) {
        const auto began = Clock::now();
        double dt = std::chrono::duration<double>(began - lastFrame).count();
        lastFrame = began;
        // Before midnight the wall clock leads, so the first burst breaks when the clock says so.
        if (midnight > 0 && sparks->now < 0) {
            dt = clock() - midnight - sparks->now;
            if (dt > 5 || dt < -5) {  // The clock was set meanwhile, and this is not that midnight.
                done = true;
                return;
            }
        }
        for (dt = std::max(0., dt); dt > .1; dt -= .1)
            sparks->step(.1);
        sparks->step(dt);
        auto damage = sparks->paint(b.pixels, b.sky, b.fresh, 255);
        b.fresh = false;
        effort += (std::chrono::duration<double>(Clock::now() - began).count() - effort) * .1;
        // Half the frames on a computer that is short of time. It stays that way, so the pace never flutters.
        slow |= effort > .009;
        const bool over = sparks->done();
        if (!damage.empty()) {
            joinRects(damage);
            wl_surface_attach(surface, b.wl, 0, 0);
            for (auto r : damage)
                wl_surface_damage_buffer(surface, r.x, r.y, r.w, r.h);
            static const wl_callback_listener next = {[](void *p, wl_callback *c, uint32_t) {
                auto &client = *static_cast<Client *>(p);
                wl_callback_destroy(c);
                if (client.waiting)
                    client.deadline = client.lastFrame + std::chrono::milliseconds(client.pace());
                client.waiting = false;
            }};
            wl_callback_add_listener(wl_surface_frame(surface), &next, this);
            wl_surface_commit(surface);
            waiting = b.busy = true;
        }
        if (over && party == Window) {
            seed = seed * 48271u + 11;
            midnight = 0;
            prepare(sparks->w, sparks->h);
            for (auto &one : buffers)
                one->fresh = true;
        } else if (over)
            done = true;
    }

    void frame(Buffer &b) {
        if (sparks)
            return light(b);
        if (!petalMode && fade == 3) {
            auto opaque = wl_compositor_create_region(compositor);
            wl_region_add(opaque, 0, 0, width, height);
            wl_surface_set_opaque_region(surface, opaque);
            wl_region_destroy(opaque);
        }
        fade = std::min(4, fade + 1);
        int alpha = std::min(255, fade * 64);
        std::vector<Rect> damage;
        if (blossoms) {
            auto now = Clock::now();
            blossoms->step(std::chrono::duration<double>(now - lastFrame).count());
            lastFrame = now;
            damage = blossoms->paint(b.pixels, b.petals, shownPetals, b.fresh, alpha);
            shownPetals = blossoms->current;
            b.fresh = false;
        } else {
            scene->step();
            damage = scene->paint(b.pixels, b.cells, presented, alpha);
            if (alpha == 255)
                presented = scene->cells;
        }
        if (damage.empty())
            return;
        joinRects(damage);
        wl_surface_attach(surface, b.wl, 0, 0);
        for (auto r : damage)
            wl_surface_damage_buffer(surface, r.x, r.y, r.w, r.h);
        wl_surface_commit(surface);
        b.busy = true;
    }
    // One line for every change of the windows. Only the newest counts.
    void hearSnow(const std::string &more) {
        half += more;
        const auto end = half.rfind('\n');
        if (end == std::string::npos)
            return;
        const auto begin = end ? half.rfind('\n', end - 1) : std::string::npos;
        news = half.substr(begin == std::string::npos ? 0 : begin + 1, end - (begin == std::string::npos ? 0 : begin + 1));
        half.erase(0, end + 1);
        if (news.size() > 1 && news[0] == '"')  // Studio says everything as JSON.
            news = news.substr(1, news.size() - 2);
        if (snow)
            snow->hear(news);
        deadline = Clock::now();
    }
    std::string half;
    void openWindow();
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
static const ext_idle_notification_v1_listener inputListener = {
    [](void *p, ext_idle_notification_v1 *) { static_cast<Client *>(p)->pointer.rest(); },
    [](void *p, ext_idle_notification_v1 *) { static_cast<Client *>(p)->pointer.wake(); }};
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
    BIND(seat, wl_seat, 1);
    BIND(idle, ext_idle_notifier_v1, 2);
    BIND(windows, xdg_wm_base, 1);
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

void Client::openWindow() {
    if (!windows || !compositor || !shm || !viewporter)
        throw std::runtime_error("this window needs xdg-shell");
    static const xdg_wm_base_listener base = {[](void *, xdg_wm_base *b, uint32_t serial) { xdg_wm_base_pong(b, serial); }};
    static const xdg_surface_listener ready = {[](void *p, xdg_surface *x, uint32_t serial) {
        auto &c = *static_cast<Client *>(p);
        xdg_surface_ack_configure(x, serial);
        c.configure(c.askedW > 0 ? c.askedW : 960, c.askedH > 0 ? c.askedH : 540);
    }};
    static const xdg_toplevel_listener size = {[](void *p, xdg_toplevel *, int32_t w, int32_t h, wl_array *) {
                                                   static_cast<Client *>(p)->askedW = w;
                                                   static_cast<Client *>(p)->askedH = h;
                                               },
                                               [](void *p, xdg_toplevel *) { static_cast<Client *>(p)->done = true; },
                                               [](void *, xdg_toplevel *, int32_t, int32_t) {},
                                               [](void *, xdg_toplevel *, wl_array *) {}};
    xdg_wm_base_add_listener(windows, &base, this);
    surface = wl_compositor_create_surface(compositor);
    viewport = wp_viewporter_get_viewport(viewporter, surface);
    window = xdg_wm_base_get_xdg_surface(windows, surface);
    xdg_surface_add_listener(window, &ready, this);
    toplevel = xdg_surface_get_toplevel(window);
    xdg_toplevel_add_listener(toplevel, &size, this);
    xdg_toplevel_set_title(toplevel, "Holiday effects");
    wl_surface_commit(surface);
}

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
    if (name == "-") {
        openWindow();
    } else if (!out || !locks || !power || !shell || !compositor || !shm || !viewporter)
        throw std::runtime_error("output or required visibility protocol unavailable");
    if (!window) {
        auto lock = hyprland_lock_notifier_v1_get_lock_notification(locks);
        hyprland_lock_notification_v1_add_listener(lock, &lockListener, this);
        auto dpms = zwlr_output_power_manager_v1_get_output_power(power, out->wl);
        zwlr_output_power_v1_add_listener(dpms, &powerListener, this);
    }
    wl_display_roundtrip(display);
    while (!done) {
        if (window) {
        } else if (party && party != Snowing && (!awake || locked)) {
            break;  // Nobody sees it. A volley or a show is not kept for later.
        } else if (awake && !locked && !layer && !(snow && snow->gone())) {
            surface = wl_compositor_create_surface(compositor);
            viewport = wp_viewporter_get_viewport(viewporter, surface);
            auto empty = wl_compositor_create_region(compositor);
            wl_surface_set_input_region(surface, empty);
            wl_region_destroy(empty);
            // The film gives its wallpaper a dedicated background stack.
            // On bottom, the pet sees a screen-sized obstacle and the
            // opaque code rain can cover a previously mapped Fluid layer.
            // The midnight show passes over the windows. A full-screen one still covers this layer.
            const auto plane = party == Show                     ? ZWLR_LAYER_SHELL_V1_LAYER_TOP
                               : getenv("HYPRBRO_SHOWOFF_STAGE") ? ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND
                                                               : ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM;
            layer = zwlr_layer_shell_v1_get_layer_surface(shell, surface, out->wl, plane, "hyprbro-rain");
            zwlr_layer_surface_v1_add_listener(layer, &layerListener, this);
            zwlr_layer_surface_v1_set_anchor(layer, 15);
            zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
            wl_surface_commit(surface);
        } else if ((!awake || locked || (snow && snow->gone())) && layer)
            reset();
        int timeout = -1;
        if (snow && surface && buffers[0])
            for (auto &b : buffers)
                if (!b->busy) {
                    const auto now = Clock::now();
                    if (now >= deadline) {
                        const double rest = drift(*b);
                        deadline = rest < 0 ? Clock::time_point::max() : now + std::chrono::milliseconds(std::lround(rest * 1000));
                    }
                    if (deadline != Clock::time_point::max())
                        timeout = std::max(1, int(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count() + 1));
                    break;
                }
        if (snow && layer && snow->gone())
            continue;  // Nothing of it is left on the screen. It remembers what had settled.
        if (living) {
            if (living->scene->watchesPointer() && !input && idle && seat) {
                // Ends after a fifth of a second without input, so a resting pointer costs no turns at all.
                input = ext_idle_notifier_v1_get_input_idle_notification(idle, 200, seat);
                ext_idle_notification_v1_add_listener(input, &inputListener, this);
            }
            hear();
            for (auto &b : buffers)
                if (!b->busy) {
                    if (Clock::now() >= deadline) {
                        const double due = livingFrame(*b);
                        deadline = due == NOTHING_DUE ? Clock::time_point::max()
                                                      : lastFrame + std::chrono::microseconds(int64_t(std::max(due, 1 / 60.) * 1e6));
                    }
                    if (deadline != Clock::time_point::max())
                        timeout = std::max(1, int(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count() + 1));
                    break;
                }
            if (const int next = pointer.next(); next >= 0 && living->scene->watchesPointer())
                timeout = timeout < 0 ? next : std::min(timeout, next);
        } else if (scene || blossoms || sparks)
            for (auto &b : buffers)
                if (!b->busy) {
                    auto now = Clock::now();
                    if (now >= deadline) {
                        waiting = false;
                        frame(*b);
                        if (done)
                            break;
                        deadline = now + std::chrono::milliseconds(pace());
                        // The compositor says when the next one can be seen. After a frame in which nothing changed it can
                        // stay silent.
                        if (waiting)
                            deadline = now + std::chrono::milliseconds(100);
                    }
                    timeout = std::max(
                        1, int(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now())
                                   .count() +
                               1));
                    break;
                }
        if (done)
            break;  // The last spark is out, and nobody will wake us for it.
        int flushed = wl_display_flush(display);
        if (flushed < 0 && errno != EAGAIN)
            break;
        // Our input: the desktop's news for a living wallpaper, or the windows the snow settles on. A window in Studio's
        // page lives as long as the page keeps its end of that open. So does the snow.
        const bool guest = window || party == Snowing;
        pollfd fds[2] = {{wl_display_get_fd(display), short(POLLIN | (flushed < 0 ? POLLOUT : 0)), 0}, {guest ? STDIN_FILENO : events.fd, POLLIN, 0}};
        if (poll(fds, 2, timeout) < 0 && errno != EINTR)
            break;
        if (char heard[4096]; guest && fds[1].revents) {
            const auto n = read(STDIN_FILENO, heard, sizeof heard);
            if (n == 0)
                break;
            if (n > 0 && party == Snowing)
                hearSnow(std::string(heard, n));
        } else if (fds[1].revents)
            events.read();
        const pollfd &fd = fds[0];
        if (fd.revents & (POLLHUP | POLLERR))
            break;
        if ((fd.revents & POLLIN) && wl_display_dispatch(display) < 0)
            break;
    }
    reset();
}

// Runs a scene without a screen. Two buffers and the reported damage must add up to the same picture as drawing it all
// anew, and a scene nobody disturbs must come to rest with nothing drawn.
static int livingTest(const std::string &name, const char *folder, int count, const std::string &trail) {
    const auto kind = findLiving(name);
    if (!kind)
        throw std::runtime_error("no living wallpaper called " + name);
    LivingPainter painter;
    const std::string root = getenv("HYPRBRO_ROOT") ? getenv("HYPRBRO_ROOT") : "..";
    painter.scene = kind->make(960, 540, {root + "/rain/scenes/" + name, 1, 74, 0xff7a2b, 0xfff4e6});
    const int w = painter.scene->w, h = painter.scene->h;
    std::vector<uint32_t> frames[2] = {std::vector<uint32_t>(size_t(w) * h, 0x55555555), std::vector<uint32_t>(size_t(w) * h, 0x55555555)};
    std::vector<uint32_t> desktop(size_t(w) * h), anew(size_t(w) * h);
    LivingPainter::Held held[2];
    int painted = 0, turn = 0;
    painter.scene->trail(trail);
    for (int k = 0; k < count; ++k) {
        if (k == 5)
            painter.scene->window(true, 480, 60, 420, 300);
        if (k == 25)
            painter.scene->window(false, 60, 200, 300, 300);
        if (k < 40 && painter.scene->watchesPointer())
            painter.scene->pointer(100 + 18 * k, 400 - 6 * k);
        if (k < 50 && painter.scene->watchesLights())
            painter.scene->lights({{120. + 17 * k, 300 - 2. * k, .9, 0}, {200. + 14 * k, 120 + 3. * k, .5, 30}});
        else
            painter.scene->lights({});
        painter.step(1 / 30.);
        if (painter.changed()) {
            auto &frame = frames[turn];
            for (auto r : painter.paint(frame.data(), held[turn]))
                for (int y = r.y; y < r.y + r.h; ++y)
                    std::copy_n(frame.begin() + size_t(y) * w + r.x, r.w, desktop.begin() + size_t(y) * w + r.x);
            turn ^= 1, ++painted;
            std::fill(anew.begin(), anew.end(), 0);
            Canvas all{anew.data(), w, h, {}};
            for (size_t i = 0; i < painter.now.size(); ++i)
                if (all.clip = overlap(painter.now[i].box, {0, 0, w, h}); all.clip.w && all.clip.h)
                    painter.scene->paint(i, all);
            if (anew != frame || anew != desktop)
                throw std::runtime_error(name + ": frame " + std::to_string(k) + " differs from a fresh drawing");
        }
        auto image = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(desktop.data()), CAIRO_FORMAT_ARGB32, w, h, w * 4);
        char path[4096];
        snprintf(path, sizeof path, "%s/%s-%03d.png", folder, name.c_str(), k);
        const auto status = cairo_surface_write_to_png(image, path);
        cairo_surface_destroy(image);
        if (status != CAIRO_STATUS_SUCCESS)
            return 1;
    }
    painter.scene->covered();
    for (int k = 0; k < 40; ++k)
        painter.step(1 / 30.);
    if (!painter.now.empty())
        throw std::runtime_error(name + ": still drawing over a second after it was covered");
    printf("%s: %d of %d turns drew something, and it came to rest\n", name.c_str(), painted, count);
    return 0;
}

// The new year hangs where the picture has room for it, or in the usual place, and none of it leaves the screen.
static void yearTest(const char *place, int w, int h, double x, double y, double wide) {
    Fireworks f(w, h, 7, {0xff4545, 0x38d9de}, Sky::read(place));
    f.show(2027, 2.5);
    for (int k = 0; k < 74; ++k)
        f.step(1 / 12.);
    std::vector<uint32_t> pixels(w * h);
    Fireworks::Buffer blank;
    f.paint(pixels.data(), blank, true, 255);
    int left = w, right = 0, top = h, bottom = 0;
    for (int i = 0; i < w * h; ++i)
        if (pixels[i] >> 24 > 100) {
            left = std::min(left, i % w), right = std::max(right, i % w);
            top = std::min(top, i / w), bottom = std::max(bottom, i / w);
        }
    const double atX = (left + right) / 2. / w, atY = (top + bottom) / 2. / h, across = double(right - left) / w;
    printf("year at \"%s\" on %dx%d: %.3f, %.3f, %.3f wide\n", place, w, h, atX, atY, across);
    if (std::abs(atX - x) > .02 || std::abs(atY - y) > .02 || std::abs(across - wide) > .03 || left < 4 || right > w - 5)
        throw std::runtime_error("the year is not where the picture has room for it");
}

// What was drawn over what stood there, and only where it said so, must equal the same moment drawn from nothing.
static int fireworksTest(const char *folder) {
    const std::vector<uint32_t> colors{0xff4545, 0xffdf44, 0x38d9de, 0xb669ff};
    const auto sky = Sky::read(".1,.9,.2,.5/.7,.5/0,.55:.5,.62:1,.5");
    yearTest("//", 960, 540, .5, .33, .414);
    yearTest("/.7,.5//.25,.3", 960, 540, .25, .3, .414);
    yearTest("///.5,.2,.6", 960, 540, .5, .2, .248);
    yearTest("///.05,.3", 960, 600, .255, .3, .46);
    for (const bool far : {false, true}) {
        Fireworks live(960, 540, 7, colors, sky), twin(960, 540, 7, colors, sky);
        for (auto *f : {&live, &twin})
            far ? f->volley(3) : f->show(2027, 2.5);
        std::vector<uint32_t> frames[2] = {std::vector<uint32_t>(960 * 540), std::vector<uint32_t>(960 * 540)};
        std::vector<uint32_t> desktop(960 * 540), whole(960 * 540);
        Fireworks::Buffer drawn[2], blank;
        int k = 0;
        uint32_t brightest = 0;
        for (; k < 3000 && !live.done(); ++k) {
            live.step(1 / 12.);
            twin.step(1 / 12.);
            auto damage = live.paint(frames[k % 2].data(), drawn[k % 2], k < 2, 255);
            joinRects(damage);
            for (auto r : damage)
                for (int y = r.y; y < r.y + r.h; ++y)
                    std::copy_n(frames[k % 2].begin() + y * 960 + r.x, r.w, desktop.begin() + y * 960 + r.x);
            twin.paint(whole.data(), blank, true, 255);
            if (whole != frames[k % 2] || whole != desktop)
                throw std::runtime_error("a frame of fireworks differs from the same frame drawn whole");
            for (auto p : k % 4 ? std::vector<uint32_t>{} : whole) {
                brightest = std::max(brightest, p >> 24);
                if ((p >> 16 & 255) > p >> 24 || (p >> 8 & 255) > p >> 24 || (p & 255) > p >> 24)
                    throw std::runtime_error("a color is stronger than its own opacity");
            }
            if (!far && k == 54) {
                auto image = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(whole.data()),
                                                                 CAIRO_FORMAT_ARGB32, 960, 540, 960 * 4);
                cairo_surface_write_to_png(image, (std::string(folder) + "/year.png").c_str());
                cairo_surface_destroy(image);
            }
        }
        if (!live.done() || brightest < 200 || std::any_of(desktop.begin(), desktop.end(), [](uint32_t p) { return p; }))
            throw std::runtime_error("the sky is not dark again at the end");
        printf("%s: %d frames, over at %.1f s\n", far ? "volley" : "show", k, live.now);
    }
    return 0;
}

// The same for snow, with windows that come, move, leave for another workspace, return and close, over pictures that notice.
static int snowTest() {
    const int w = 960, h = 540;
    const std::string pictures[] = {
        "=ring,d8f6ff,d8f6ff,0,.6,.7,1,.55/;=eclipse,ffb14a,fff0c0,.3,.4,.15,0,0/;=lamp,ffc98a,ffc98a,.7,.2,.2,0,0/;=ledge,0,0,4,0,0,0,0/.70:.60,.75:.55,.80:.60",
        "=glow,ff5fd2,4fe6ff,0,1,.64,1,0/;=crescent,ffb52e,ffd890,.1,.6,.3,.9,0/;=light,0,0,.05,0,0,0,0/0:.3,1:.5;=slip,0,0,.05,0,0,0,0/0:.55,1:.5"};
    for (const int turn : {0, 1, 2}) {
        const bool melts = turn == 2;
        Snow live(w, h, .75, 5, 0x8fe3ff, melts), twin(w, h, .75, 5, 0x8fe3ff, melts);
        std::vector<uint32_t> frames[2] = {std::vector<uint32_t>(w * h), std::vector<uint32_t>(w * h)}, desktop(w * h), whole(w * h);
        Snow::Buffer drawn[2], blank, other;
        std::vector<Rect> shown, none;
        size_t deepest = 0, after = 0, back = 0;
        const auto settled = [&](int y) {
            return size_t(std::count_if(desktop.begin() + (y - 4) * w, desktop.begin() + y * w, [](uint32_t p) { return p >> 24 > 200; }));
        };
        for (int k = 0; k < 1500; ++k) {
            const char *says = k < 100 ? "1280;falls;a,1,10,52,620,658;b,1,640,52,630,320" : k < 700 ? "1280;falls;a,1,10,52,620,658"
                             : k < 800 ? "1280;falls;a,0,10,52,620,658;c,1,60,200,900,300" : k < 1100 ? "1280;rests;a,1,10,52,620,658"
                             : k < 1300 ? "1280;hides;a,1,10,52,620,658" : "1280;falls;a,1,10,300,620,410";
            const double passed = k == 600 ? 3600 : .06;  // An hour with the lid closed.
            // The second picture comes while the first one is still on the screen, and then an unknown one.
            std::string news = says;
            news.insert(news.find(';', 5), ";" + (k < 900 ? pictures[turn % 2] : k < 1450 ? pictures[1 - turn % 2] : "="));
            for (auto *s : {&live, &twin}) {
                s->hear(news);
                s->step(.06, passed);
            }
            auto damage = live.paint(frames[k % 2].data(), drawn[k % 2], drawn[1 - k % 2], shown);
            joinRects(damage);
            for (auto r : damage)
                for (int y = r.y; y < r.y + r.h; ++y)
                    std::copy_n(frames[k % 2].begin() + y * w + r.x, r.w, desktop.begin() + y * w + r.x);
            blank.fresh = true;
            none.clear();
            twin.paint(whole.data(), blank, other, none);
            if (whole != frames[k % 2] || whole != desktop)
                throw std::runtime_error("frame " + std::to_string(k) + " of the snow differs from the same frame drawn whole");
            if (k == 699)
                deepest = settled(39);
            if (k == 750)
                after = settled(39);
            if (k == 850)
                back = settled(39);
            if (k == 1290 && (std::any_of(desktop.begin(), desktop.end(), [](uint32_t p) { return p; }) || live.rest() >= 0))
                throw std::runtime_error("hidden snow is still there");
        }
        if (melts ? deepest || back : deepest < 600 || after || back + 20 < deepest)  // A flake may have been passing.
            throw std::runtime_error("the drift on a window is " + std::to_string(deepest) + ", " + std::to_string(after) + ", " + std::to_string(back));
        printf("snow%s: 1500 frames, %zu pixels settled in an hour\n", melts ? " on a hot Deck" : turn ? " on a neon floor" : " on a lake", deepest);
    }
    return 0;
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
            joinRects(damage);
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
    if (argc >= 4 && argc <= 6 && !strcmp(argv[1], "--blossom-test")) {
        const int height = argc >= 5 ? std::stoi(argv[4]) : 360;
        if (height < 120 || height > 1080)
            throw std::runtime_error("blossom test height must be between 120 and 1080");
        BlossomScene scene(height * 16 / 9, height, 74, argc == 6 && std::string(argv[5]) == "garden");
        std::vector<uint32_t> frames[2] = {std::vector<uint32_t>(scene.w * scene.h),
                                           std::vector<uint32_t>(scene.w * scene.h)};
        std::vector<Rect> stale[2], shown, blank;
        std::vector<uint32_t> desktop(scene.w * scene.h), reference(desktop.size());
        for (int k = 0; k < std::stoi(argv[3]); ++k) {
            scene.step(.0625);
            auto &frame = frames[k % 2];
            auto damage = scene.paint(frame.data(), stale[k % 2], shown, k < 2, 255);
            joinRects(damage);
            shown = scene.current;
            for (auto rect : damage)
                for (int y = rect.y; y < rect.y + rect.h; ++y) {
                    auto offset = y * scene.w + rect.x;
                    std::copy_n(frame.begin() + offset, rect.w, desktop.begin() + offset);
                }
            scene.paint(reference.data(), blank, {}, true, 255);
            if (reference != frame || reference != desktop) {
                for (size_t i = 0; i < frame.size(); ++i)
                    if (reference[i] != frame[i] || reference[i] != desktop[i]) {
                        fprintf(stderr, "blossom frame %d at %zu,%zu expected %x frame %x presented %x\n",
                                k, i % scene.w, i / scene.w, reference[i], frame[i], desktop[i]);
                        break;
                    }
                throw std::runtime_error("incremental blossom frame mismatch");
            }
            auto image = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(frame.data()),
                                                              CAIRO_FORMAT_ARGB32, scene.w, scene.h, scene.w * 4);
            char path[4096];
            snprintf(path, sizeof(path), "%s/%03d.png", argv[2], k);
            auto status = cairo_surface_write_to_png(image, path);
            cairo_surface_destroy(image);
            if (status != CAIRO_STATUS_SUCCESS)
                return 1;
        }
        return 0;
    }
    if (argc >= 5 && argc <= 6 && !strcmp(argv[1], "--living-test"))
        return livingTest(argv[2], argv[3], std::stoi(argv[4]), argc == 6 ? argv[5] : "plasma");
    // --holiday volley|show|window OUTPUT SCALE COLOR,COLOR,... SKY SEED COUNT|YEAR [MIDNIGHT], from rain/holidays.py
    if (argc >= 9 && argc <= 10 && !strcmp(argv[1], "--holiday")) {
        Client c;
        const std::string what = argv[2];
        c.party = what == "volley" ? Client::Volley : what == "show" ? Client::Show : Client::Window;
        c.name = argv[3];
        c.scale = std::stod(argv[4]);
        for (std::string rest = argv[5]; !rest.empty();) {
            const auto cut = rest.find(',');
            c.colors.push_back(std::stoul(rest.substr(0, cut), nullptr, 16));
            rest = cut == std::string::npos ? "" : rest.substr(cut + 1);
        }
        c.sky = Sky::read(argv[6]);
        c.seed = std::stoul(argv[7]);
        c.count = std::clamp(std::atoi(argv[8]), 1, 5);
        c.year = std::atoi(argv[8]);
        c.midnight = argc == 10 ? std::stod(argv[9]) : 0;
        c.run();
        return 0;
    }
    // --holiday-snow OUTPUT SCALE COLOR falls|melts SEED HURRY WINDOWS, from the same. More WINDOWS follow on our input.
    if (argc == 9 && !strcmp(argv[1], "--holiday-snow")) {
        Client c;
        c.party = Client::Snowing;
        c.name = argv[2];
        c.scale = std::stod(argv[3]);
        c.colors = {uint32_t(std::stoul(argv[4], nullptr, 16))};
        c.melts = !strcmp(argv[5], "melts");
        c.seed = std::stoul(argv[6]);
        c.hurry = std::max(1., std::stod(argv[7]));
        c.news = argv[8];
        c.run();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "--snow-test"))
        return snowTest();
    if (argc == 3 && !strcmp(argv[1], "--fireworks-test"))
        return fireworksTest(argv[2]);
    if (argc != 7 && argc != 8)
        throw std::runtime_error("expected ATLAS OUTPUT SCALE ACCENT BG HEAD [blossoms | SCENE-PANEL]");
    Client c;
    c.atlas = argv[1];
    c.name = argv[2];
    c.scale = std::stod(argv[3]);
    c.accent = std::stoul(argv[4], nullptr, 16);
    c.bg = std::stoul(argv[5], nullptr, 16);
    c.head = std::stoul(argv[6], nullptr, 16);
    c.petalGarden = argc == 8 && std::string(argv[7]) == "blossoms-garden";
    c.petalMode = c.petalGarden || (argc == 8 && std::string(argv[7]) == "blossoms");
    if (argc == 8)
        if (const std::string effect = argv[7]; effect.find('-') != std::string::npos && !c.petalMode) {
            c.kind = findLiving(effect.substr(0, effect.find('-')));
            if (!c.kind)
                throw std::runtime_error("no living wallpaper called " + effect);
            c.look = {std::string(getenv("HYPRBRO_ROOT") ? getenv("HYPRBRO_ROOT") : "..") + "/rain/scenes/" + c.kind->name,
                      std::max(1, std::stoi(effect.substr(effect.find('-') + 1))), 0, c.accent, c.head};
            c.events.listen(0);
        }
    c.run();
    return 0;
} catch (const std::exception &e) {
    fprintf(stderr, "rain: %s\n", e.what());
    return 1;
}
