// lift-helper: small Wayland client used by `bro lift`.
//
//   lift-helper load [--fps N] [--app-id ID] [--title T] [--colors N]
//       An xdg toplevel that repaints its whole surface N times per second (a 1x1 shm buffer scaled
//       by wp_viewporter: zero CPU per frame, the compositor does all the work). Deterministic redraw
//       load for "what does glow/blur/shadow cost while something animates". --fps 0 = static.
//   lift-helper overlay [--until HH:MM] [--notice-seconds S] [--idle-ms MS] [--no-abort] [--text T]
//       The "benchmarking, hands off" notice: full-screen for S seconds, then a small static pill at
//       the top (no countdown: a ticking clock would itself cost frames). Watches ext-idle-notify:
//       prints "idle" once no input arrived for MS, then "input" and exits 3 at the next input.
//   lift-helper idle-watch [--idle-ms MS]
//       The same input watch without a surface.
//   lift-helper glass-bar --monitor NAME --margin PX
//       Static translucent xray bar for the mouse benchmark.
//   lift-helper poke [--count N]
//       Moves a virtual pointer by 1 px N times (tests in a nested compositor only).
//
// stdout protocol (line-buffered): "ready", "idle", "input", "closed", "error <text>".
// Exit: 0 normal (SIGTERM/SIGINT/stdin closed), 3 input seen, 2 usage, 1 error.
#define _GNU_SOURCE
#include <cairo.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>

#include "ext-idle-notify-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"
#include "wlr-virtual-pointer-unstable-v1-client-protocol.h"
#include "xdg-shell-client-protocol.h"

static struct wl_display*                    dpy;
static struct wl_compositor*                 compositor;
static struct wl_shm*                        shm;
static struct wl_seat*                       seat;
static struct xdg_wm_base*                   wm_base;
static struct wp_viewporter*                 viewporter;
static struct zwlr_layer_shell_v1*           layer_shell;
static struct ext_idle_notifier_v1*          idle_notifier;
static uint32_t                              idle_notifier_version;
static struct zwlr_virtual_pointer_manager_v1* vptr_mgr;
static uint32_t                              compositor_version;
static const char*                           bar_monitor;
static struct wl_output*                     bar_output;

static void output_geometry(void* d, struct wl_output* o, int32_t x, int32_t y, int32_t w, int32_t h,
                            int32_t subpixel, const char* make, const char* model, int32_t transform) {}
static void output_mode(void* d, struct wl_output* o, uint32_t flags, int32_t w, int32_t h, int32_t hz) {}
static void output_done(void* d, struct wl_output* o) {}
static void output_scale(void* d, struct wl_output* o, int32_t scale) {}
static void output_name(void* d, struct wl_output* o, const char* name) {
    if (!strcmp(name, bar_monitor))
        bar_output = o;
}
static void output_description(void* d, struct wl_output* o, const char* name) {}
static const struct wl_output_listener output_listener = {
    output_geometry, output_mode, output_done, output_scale, output_name, output_description,
};

static volatile sig_atomic_t quit;
static int                   exit_code;
static bool                  saw_idle;
static bool                  abort_on_input = true;

static void say(const char* s) {
    printf("%s\n", s);
    fflush(stdout);
}

static void on_signal(int sig) {
    (void)sig;
    quit = 1;
}

// ------------------------------------------------------------------------------------------ registry
static void reg_global(void* data, struct wl_registry* reg, uint32_t name, const char* iface, uint32_t ver) {
    (void)data;
    if (!strcmp(iface, wl_compositor_interface.name)) {
        compositor_version = ver < 6 ? ver : 6;
        compositor         = wl_registry_bind(reg, name, &wl_compositor_interface, compositor_version);
    } else if (!strcmp(iface, wl_shm_interface.name))
        shm = wl_registry_bind(reg, name, &wl_shm_interface, 1);
    else if (!strcmp(iface, wl_seat_interface.name) && !seat)
        seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
    else if (!strcmp(iface, xdg_wm_base_interface.name))
        wm_base = wl_registry_bind(reg, name, &xdg_wm_base_interface, 1);
    else if (!strcmp(iface, wp_viewporter_interface.name))
        viewporter = wl_registry_bind(reg, name, &wp_viewporter_interface, 1);
    else if (!strcmp(iface, zwlr_layer_shell_v1_interface.name))
        layer_shell = wl_registry_bind(reg, name, &zwlr_layer_shell_v1_interface, ver < 4 ? ver : 4);
    else if (!strcmp(iface, ext_idle_notifier_v1_interface.name)) {
        idle_notifier_version = ver < 2 ? ver : 2;
        idle_notifier         = wl_registry_bind(reg, name, &ext_idle_notifier_v1_interface, idle_notifier_version);
    } else if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name))
        vptr_mgr = wl_registry_bind(reg, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
    else if (bar_monitor && ver >= 4 && !strcmp(iface, wl_output_interface.name)) {
        struct wl_output* output = wl_registry_bind(reg, name, &wl_output_interface, 4);
        wl_output_add_listener(output, &output_listener, NULL);
    }
}
static void reg_remove(void* d, struct wl_registry* r, uint32_t n) {
    (void)d, (void)r, (void)n;
}
static const struct wl_registry_listener reg_listener = {reg_global, reg_remove};

static void wm_ping(void* d, struct xdg_wm_base* b, uint32_t serial) {
    (void)d;
    xdg_wm_base_pong(b, serial);
}
static const struct xdg_wm_base_listener wm_listener = {wm_ping};

// ------------------------------------------------------------------------------------------ shm
struct buf {
    struct wl_buffer* wl;
    void*             data;
    size_t            size;
    int               w, h;
    bool              busy;
};

static void buf_release(void* data, struct wl_buffer* b) {
    (void)b;
    ((struct buf*)data)->busy = false;
}
static const struct wl_buffer_listener buf_listener = {buf_release};

static bool buf_create(struct buf* b, int w, int h) {
    int    stride = w * 4;
    size_t size   = (size_t)stride * h;
    int    fd     = memfd_create("lift-helper", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, (off_t)size) < 0) {
        if (fd >= 0)
            close(fd);
        return false;
    }
    void* data = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (data == MAP_FAILED) {
        close(fd);
        return false;
    }
    struct wl_shm_pool* pool = wl_shm_create_pool(shm, fd, (int32_t)size);
    b->wl                    = wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    b->data = data;
    b->size = size;
    b->w    = w;
    b->h    = h;
    b->busy = false;
    wl_buffer_add_listener(b->wl, &buf_listener, b);
    return true;
}

static void buf_destroy(struct buf* b) {
    if (b->wl)
        wl_buffer_destroy(b->wl);
    if (b->data)
        munmap(b->data, b->size);
    memset(b, 0, sizeof(*b));
}

// ------------------------------------------------------------------------------------------ idle watch
static void idle_idled(void* d, struct ext_idle_notification_v1* n) {
    (void)d, (void)n;
    if (!saw_idle) {
        saw_idle = true;
        say("idle");
    }
}
static void idle_resumed(void* d, struct ext_idle_notification_v1* n) {
    (void)d, (void)n;
    if (!saw_idle)
        return; // input before we ever saw a quiet moment: keep waiting for one
    say("input");
    if (abort_on_input) {
        exit_code = 3;
        quit      = 1;
    } else
        saw_idle = false;
}
static const struct ext_idle_notification_v1_listener idle_listener = {idle_idled, idle_resumed};

static bool idle_watch_start(uint32_t ms) {
    if (!idle_notifier || !seat) {
        say("error no ext-idle-notify-v1 (or no seat): cannot watch input");
        return false;
    }
    struct ext_idle_notification_v1* n =
        idle_notifier_version >= 2 ? ext_idle_notifier_v1_get_input_idle_notification(idle_notifier, ms, seat)
                                   : ext_idle_notifier_v1_get_idle_notification(idle_notifier, ms, seat);
    ext_idle_notification_v1_add_listener(n, &idle_listener, NULL);
    return true;
}

// ------------------------------------------------------------------------------------------ event loop
// Runs until quit. extra_fd (timerfd) calls on_tick when readable. Stdin EOF ends the loop as well
// when watch_stdin (so lift dying takes the helper with it).
static int loop(int extra_fd, void (*on_tick)(void), bool watch_stdin) {
    struct pollfd fds[3];
    while (!quit) {
        while (wl_display_prepare_read(dpy) != 0)
            wl_display_dispatch_pending(dpy);
        if (wl_display_flush(dpy) < 0 && errno != EAGAIN) {
            wl_display_cancel_read(dpy);
            say("closed");
            return 1;
        }
        int n      = 0;
        fds[n++]   = (struct pollfd){.fd = wl_display_get_fd(dpy), .events = POLLIN};
        int tick_i = -1, in_i = -1;
        if (extra_fd >= 0) {
            tick_i   = n;
            fds[n++] = (struct pollfd){.fd = extra_fd, .events = POLLIN};
        }
        if (watch_stdin) {
            in_i     = n;
            fds[n++] = (struct pollfd){.fd = 0, .events = POLLIN};
        }
        int r = poll(fds, n, -1);
        if (r < 0) {
            wl_display_cancel_read(dpy);
            if (errno == EINTR)
                continue;
            return 1;
        }
        if (fds[0].revents & POLLIN) {
            if (wl_display_read_events(dpy) < 0) {
                say("closed");
                return 1;
            }
        } else
            wl_display_cancel_read(dpy);
        if (fds[0].revents & (POLLERR | POLLHUP)) {
            say("closed");
            return 1;
        }
        if (wl_display_dispatch_pending(dpy) < 0) {
            say("closed");
            return 1;
        }
        if (tick_i >= 0 && (fds[tick_i].revents & POLLIN)) {
            uint64_t exp;
            if (read(extra_fd, &exp, sizeof exp) > 0 && on_tick)
                on_tick();
        }
        if (in_i >= 0 && (fds[in_i].revents & (POLLIN | POLLHUP))) {
            char    tmp[256];
            ssize_t k = read(0, tmp, sizeof tmp);
            if (k <= 0)
                quit = 1; // parent went away
        }
    }
    return 0;
}

static int timer_fd(double hz) {
    int fd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC | TFD_NONBLOCK);
    if (fd < 0 || hz <= 0)
        return fd;
    long             ns = (long)(1e9 / hz);
    struct itimerspec its = {.it_interval = {ns / 1000000000L, ns % 1000000000L}, .it_value = {0, 1000000}};
    timerfd_settime(fd, 0, &its, NULL);
    return fd;
}

// ------------------------------------------------------------------------------------------ load
#define NCOL 8
static struct wl_surface*    load_surf;
static struct wp_viewport*   load_vp;
static struct xdg_surface*   load_xs;
static struct xdg_toplevel*  load_tl;
static struct buf            load_bufs[NCOL];
static int                   load_ncol = NCOL, load_next, load_w = 960, load_h = 600;
static bool                  load_configured;
static unsigned long         load_frames, load_skipped;

static void load_commit(void) {
    struct buf* b = &load_bufs[load_next % load_ncol];
    if (b->busy) {
        load_skipped++;
        return;
    }
    load_next++;
    b->busy = true;
    wl_surface_attach(load_surf, b->wl, 0, 0);
    wl_surface_damage(load_surf, 0, 0, INT32_MAX, INT32_MAX);
    wl_surface_commit(load_surf);
    load_frames++;
}

static void load_tick(void) {
    if (load_configured)
        load_commit();
}

static void xs_configure(void* d, struct xdg_surface* xs, uint32_t serial) {
    (void)d;
    xdg_surface_ack_configure(xs, serial);
    wp_viewport_set_destination(load_vp, load_w, load_h);
    if (!load_configured) {
        load_configured = true;
        load_commit();
        say("ready");
    } else
        wl_surface_commit(load_surf);
}
static const struct xdg_surface_listener xs_listener = {xs_configure};

static void tl_configure(void* d, struct xdg_toplevel* t, int32_t w, int32_t h, struct wl_array* s) {
    (void)d, (void)t, (void)s;
    if (w > 0 && h > 0) {
        load_w = w;
        load_h = h;
    }
}
static void tl_close(void* d, struct xdg_toplevel* t) {
    (void)d, (void)t;
    quit = 1;
}
static void tl_bounds(void* d, struct xdg_toplevel* t, int32_t w, int32_t h) {
    (void)d, (void)t, (void)w, (void)h;
}
static void tl_caps(void* d, struct xdg_toplevel* t, struct wl_array* c) {
    (void)d, (void)t, (void)c;
}
static const struct xdg_toplevel_listener tl_listener = {tl_configure, tl_close, tl_bounds, tl_caps};

static int run_load(double fps, const char* app_id, const char* title, int ncol) {
    if (!wm_base || !viewporter || !shm) {
        say("error compositor lacks xdg_wm_base / wp_viewporter / wl_shm");
        return 1;
    }
    load_ncol = ncol < 1 ? 1 : ncol > NCOL ? NCOL : ncol;
    for (int i = 0; i < load_ncol; i++) {
        if (!buf_create(&load_bufs[i], 1, 1))
            return 1;
        // a slow walk around the hue circle, fully opaque
        static const uint32_t pal[NCOL] = {0xff3b4252, 0xff434c5e, 0xff4c566a, 0xff5e6a80,
                                           0xff6b7891, 0xff5e6a80, 0xff4c566a, 0xff434c5e};
        *(uint32_t*)load_bufs[i].data   = pal[i];
    }
    load_surf = wl_compositor_create_surface(compositor);
    load_vp   = wp_viewporter_get_viewport(viewporter, load_surf);
    load_xs   = xdg_wm_base_get_xdg_surface(wm_base, load_surf);
    xdg_surface_add_listener(load_xs, &xs_listener, NULL);
    load_tl = xdg_surface_get_toplevel(load_xs);
    xdg_toplevel_add_listener(load_tl, &tl_listener, NULL);
    xdg_toplevel_set_app_id(load_tl, app_id);
    xdg_toplevel_set_title(load_tl, title);
    wl_surface_commit(load_surf);
    int tfd = timer_fd(fps);
    int rc  = loop(fps > 0 ? tfd : -1, load_tick, true);
    fprintf(stderr, "lift-helper load: %lu frames, %lu skipped (buffer busy)\n", load_frames, load_skipped);
    for (int i = 0; i < load_ncol; i++)
        buf_destroy(&load_bufs[i]);
    return rc;
}

// ------------------------------------------------------------------------------------------ overlay
static struct wl_surface*             ov_surf;
static struct zwlr_layer_surface_v1*  ov_ls;
static struct buf                     ov_buf;
static int                            ov_w, ov_h, ov_scale = 1;
static bool                           ov_pill;
static char                           ov_text[256] = "bro lift is benchmarking · hands off";
static char                           ov_until[32];

static void rounded(cairo_t* cr, double x, double y, double w, double h, double r) {
    cairo_new_sub_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -1.5708, 0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0, 1.5708);
    cairo_arc(cr, x + r, y + h - r, r, 1.5708, 3.14159);
    cairo_arc(cr, x + r, y + r, r, 3.14159, 4.71239);
    cairo_close_path(cr);
}

static void text_center(cairo_t* cr, const char* s, double cx, double y) {
    cairo_text_extents_t e;
    cairo_text_extents(cr, s, &e);
    cairo_move_to(cr, cx - e.width / 2 - e.x_bearing, y);
    cairo_show_text(cr, s);
}

static void ov_draw(void) {
    int bw = ov_w * ov_scale, bh = ov_h * ov_scale;
    if (bw <= 0 || bh <= 0)
        return;
    if (ov_buf.w != bw || ov_buf.h != bh) {
        buf_destroy(&ov_buf);
        if (!buf_create(&ov_buf, bw, bh))
            return;
    }
    cairo_surface_t* cs = cairo_image_surface_create_for_data(ov_buf.data, CAIRO_FORMAT_ARGB32, bw, bh, bw * 4);
    cairo_t*         cr = cairo_create(cs);
    cairo_scale(cr, ov_scale, ov_scale);
    cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
    cairo_set_source_rgba(cr, 0, 0, 0, 0);
    cairo_paint(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
    cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_BOLD);
    char line2[160];
    snprintf(line2, sizeof line2, "%s%s%s", abort_on_input ? "touch anything to stop" : "running",
             ov_until[0] ? " · done around " : "", ov_until);
    if (!ov_pill) {
        cairo_set_source_rgba(cr, 0.05, 0.06, 0.09, 0.92);
        cairo_paint(cr);
        // rainbow rule
        cairo_pattern_t* g = cairo_pattern_create_linear(ov_w * 0.3, 0, ov_w * 0.7, 0);
        const double     c[7][3] = {{1, .27, .27}, {1, .57, .17}, {1, .87, .27}, {.27, .85, .45}, {.22, .85, .87}, {.32, .52, 1}, {.71, .41, 1}};
        for (int i = 0; i < 7; i++)
            cairo_pattern_add_color_stop_rgb(g, i / 6.0, c[i][0], c[i][1], c[i][2]);
        cairo_set_source(cr, g);
        cairo_rectangle(cr, ov_w * 0.3, ov_h * 0.5 - 2, ov_w * 0.4, 4);
        cairo_fill(cr);
        cairo_pattern_destroy(g);
        cairo_set_source_rgb(cr, 0.93, 0.94, 0.97);
        cairo_set_font_size(cr, ov_h / 16.0);
        text_center(cr, "bro, do you even lift?", ov_w / 2.0, ov_h * 0.5 - ov_h / 14.0);
        cairo_set_font_size(cr, ov_h / 34.0);
        text_center(cr, ov_text, ov_w / 2.0, ov_h * 0.5 + ov_h / 14.0);
        cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);
        cairo_set_source_rgb(cr, 0.65, 0.68, 0.75);
        cairo_set_font_size(cr, ov_h / 48.0);
        text_center(cr, line2, ov_w / 2.0, ov_h * 0.5 + ov_h / 14.0 + ov_h / 22.0);
    } else {
        cairo_set_source_rgba(cr, 0.05, 0.06, 0.09, 0.88);
        rounded(cr, 1, 1, ov_w - 2, ov_h - 2, (ov_h - 2) / 2.0);
        cairo_fill_preserve(cr);
        cairo_set_source_rgba(cr, 0.32, 0.52, 1, 0.9);
        cairo_set_line_width(cr, 1.5);
        cairo_stroke(cr);
        cairo_set_source_rgb(cr, 0.93, 0.94, 0.97);
        cairo_set_font_size(cr, ov_h * 0.36);
        char pill[256];
        snprintf(pill, sizeof pill, "lifting · hands off · %s", line2);
        text_center(cr, pill, ov_w / 2.0, ov_h * 0.63);
    }
    cairo_destroy(cr);
    cairo_surface_destroy(cs);
    if (compositor_version >= 3)
        wl_surface_set_buffer_scale(ov_surf, ov_scale);
    wl_surface_attach(ov_surf, ov_buf.wl, 0, 0);
    wl_surface_damage(ov_surf, 0, 0, INT32_MAX, INT32_MAX);
    // input region = nothing: clicks reach the desktop; the idle watch sees them anyway
    struct wl_region* empty = wl_compositor_create_region(compositor);
    wl_surface_set_input_region(ov_surf, empty);
    wl_region_destroy(empty);
    wl_surface_commit(ov_surf);
}

static void ls_configure(void* d, struct zwlr_layer_surface_v1* ls, uint32_t serial, uint32_t w, uint32_t h) {
    (void)d;
    zwlr_layer_surface_v1_ack_configure(ls, serial);
    if (w)
        ov_w = (int)w;
    if (h)
        ov_h = (int)h;
    ov_draw();
    static bool once;
    if (!once) {
        once = true;
        say("ready");
    }
}
static void ls_closed(void* d, struct zwlr_layer_surface_v1* ls) {
    (void)d, (void)ls;
    quit = 1;
}
static const struct zwlr_layer_surface_v1_listener ls_listener = {ls_configure, ls_closed};

static void surf_enter(void* d, struct wl_surface* s, struct wl_output* o) {
    (void)d, (void)s, (void)o;
}
static void surf_leave(void* d, struct wl_surface* s, struct wl_output* o) {
    (void)d, (void)s, (void)o;
}
static void surf_scale(void* d, struct wl_surface* s, int32_t f) {
    (void)d, (void)s;
    if (f >= 1 && f != ov_scale) {
        ov_scale = f;
        ov_draw();
    }
}
static void surf_transform(void* d, struct wl_surface* s, uint32_t t) {
    (void)d, (void)s, (void)t;
}
static const struct wl_surface_listener surf_listener = {surf_enter, surf_leave, surf_scale, surf_transform};

static int ov_timer = -1;
static void ov_to_pill(void) {
    if (ov_pill)
        return;
    ov_pill = true;
    zwlr_layer_surface_v1_set_anchor(ov_ls, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP);
    zwlr_layer_surface_v1_set_size(ov_ls, 640, 34);
    zwlr_layer_surface_v1_set_margin(ov_ls, 6, 0, 0, 0);
    wl_surface_commit(ov_surf); // the next configure redraws at the new size
    struct itimerspec off = {0};
    timerfd_settime(ov_timer, 0, &off, NULL);
}

static int run_overlay(double notice_s, uint32_t idle_ms) {
    if (!layer_shell || !shm) {
        say("error compositor lacks wlr-layer-shell / wl_shm");
        return 1;
    }
    if (idle_ms > 0 && !idle_watch_start(idle_ms) && abort_on_input)
        return 1;
    ov_surf = wl_compositor_create_surface(compositor);
    wl_surface_add_listener(ov_surf, &surf_listener, NULL);
    ov_ls = zwlr_layer_shell_v1_get_layer_surface(layer_shell, ov_surf, NULL, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "hyprbro-lift");
    zwlr_layer_surface_v1_add_listener(ov_ls, &ls_listener, NULL);
    if (notice_s > 0) {
        zwlr_layer_surface_v1_set_anchor(ov_ls, 15);
        zwlr_layer_surface_v1_set_size(ov_ls, 0, 0);
    } else {
        ov_pill = true;
        zwlr_layer_surface_v1_set_anchor(ov_ls, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP);
        zwlr_layer_surface_v1_set_size(ov_ls, 640, 34);
        zwlr_layer_surface_v1_set_margin(ov_ls, 6, 0, 0, 0);
    }
    zwlr_layer_surface_v1_set_exclusive_zone(ov_ls, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(ov_ls, 0);
    wl_surface_commit(ov_surf);
    ov_timer = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC | TFD_NONBLOCK);
    if (notice_s > 0) {
        struct itimerspec its = {.it_value = {(time_t)notice_s, (long)((notice_s - (long)notice_s) * 1e9)}};
        timerfd_settime(ov_timer, 0, &its, NULL);
    }
    int rc = loop(ov_timer, ov_to_pill, true);
    buf_destroy(&ov_buf);
    return rc;
}

static struct buf bar_buffer;

static void bar_configure(void* data, struct zwlr_layer_surface_v1* ls, uint32_t serial, uint32_t w, uint32_t h) {
    struct wl_surface* surface = data;
    zwlr_layer_surface_v1_ack_configure(ls, serial);
    if (bar_buffer.wl)
        return;
    if (!w || !h || !buf_create(&bar_buffer, w, h)) {
        quit = 1;
        exit_code = 1;
        return;
    }
    uint32_t* pixels = bar_buffer.data;
    for (size_t i = 0; i < (size_t)w * h; i++)
        pixels[i] = 0xb0171922; // premultiplied smoked glass
    wl_surface_attach(surface, bar_buffer.wl, 0, 0);
    wl_surface_damage(surface, 0, 0, w, h);
    wl_surface_commit(surface);
    say("ready");
}

static const struct zwlr_layer_surface_v1_listener bar_listener = {bar_configure, ls_closed};

static int run_glass_bar(int margin) {
    wl_display_roundtrip(dpy); // the output names follow the registry globals
    if (!bar_output || !layer_shell || !shm) {
        say("error no target output or layer shell");
        return 1;
    }
    struct wl_surface* surface = wl_compositor_create_surface(compositor);
    struct wl_region* empty = wl_compositor_create_region(compositor);
    wl_surface_set_input_region(surface, empty);
    wl_region_destroy(empty);
    struct zwlr_layer_surface_v1* layer = zwlr_layer_shell_v1_get_layer_surface(
        layer_shell, surface, bar_output, ZWLR_LAYER_SHELL_V1_LAYER_TOP, "hyprbro-lift-mouse-bar");
    zwlr_layer_surface_v1_add_listener(layer, &bar_listener, surface);
    zwlr_layer_surface_v1_set_anchor(layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM |
                                           ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT | ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_size(layer, 0, 36);
    zwlr_layer_surface_v1_set_margin(layer, 0, 0, margin, 0);
    zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
    wl_surface_commit(surface);
    int rc = loop(-1, NULL, true);
    buf_destroy(&bar_buffer);
    return rc;
}

static int run_idle_watch(uint32_t idle_ms) {
    if (!idle_watch_start(idle_ms))
        return 1;
    say("ready");
    return loop(-1, NULL, true);
}

// ------------------------------------------------------------------------------------------ poke
static int run_poke(int count) {
    if (!vptr_mgr || !seat) {
        say("error no zwlr_virtual_pointer_manager_v1");
        return 1;
    }
    struct zwlr_virtual_pointer_v1* vp = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(vptr_mgr, seat);
    for (int i = 0; i < count; i++) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        uint32_t t = (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
        zwlr_virtual_pointer_v1_motion(vp, t, wl_fixed_from_int(i % 2 ? -1 : 1), 0);
        zwlr_virtual_pointer_v1_frame(vp);
        wl_display_roundtrip(dpy);
        usleep(20000);
    }
    zwlr_virtual_pointer_v1_destroy(vp);
    wl_display_roundtrip(dpy);
    say("poked");
    return 0;
}

// ------------------------------------------------------------------------------------------ main
static void usage(void) {
    fprintf(stderr, "usage: lift-helper load [--fps N] [--app-id ID] [--title T] [--colors N]\n"
                    "       lift-helper overlay [--until HH:MM] [--notice-seconds S] [--idle-ms MS] [--no-abort] [--text T]\n"
                    "       lift-helper idle-watch [--idle-ms MS] [--no-abort]\n"
                    "       lift-helper glass-bar --monitor NAME --margin PX\n"
                    "       lift-helper poke [--count N]\n");
}

int main(int argc, char** argv) {
    if (argc < 2) {
        usage();
        return 2;
    }
    const char* mode   = argv[1];
    double      fps    = 30, notice = 5;
    uint32_t    idle   = 1500;
    int         count  = 5, ncol = NCOL, margin = 0;
    const char *app_id = "lift-load", *title = "lift load";
    for (int i = 2; i < argc; i++) {
        const char* a = argv[i];
        const char* v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--no-abort"))
            abort_on_input = false;
        else if (!v) {
            usage();
            return 2;
        } else if (!strcmp(a, "--fps"))
            fps = atof(v), i++;
        else if (!strcmp(a, "--app-id"))
            app_id = v, i++;
        else if (!strcmp(a, "--title"))
            title = v, i++;
        else if (!strcmp(a, "--colors"))
            ncol = atoi(v), i++;
        else if (!strcmp(a, "--notice-seconds"))
            notice = atof(v), i++;
        else if (!strcmp(a, "--idle-ms"))
            idle = (uint32_t)atoi(v), i++;
        else if (!strcmp(a, "--until"))
            snprintf(ov_until, sizeof ov_until, "%s", v), i++;
        else if (!strcmp(a, "--text"))
            snprintf(ov_text, sizeof ov_text, "%s", v), i++;
        else if (!strcmp(a, "--monitor"))
            bar_monitor = v, i++;
        else if (!strcmp(a, "--margin"))
            margin = atoi(v), i++;
        else if (!strcmp(a, "--count"))
            count = atoi(v), i++;
        else {
            usage();
            return 2;
        }
    }
    struct sigaction sa = {.sa_handler = on_signal};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    dpy = wl_display_connect(NULL);
    if (!dpy) {
        say("error cannot connect to the Wayland display");
        return 1;
    }
    struct wl_registry* reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &reg_listener, NULL);
    wl_display_roundtrip(dpy);
    if (wm_base)
        xdg_wm_base_add_listener(wm_base, &wm_listener, NULL);
    if (!compositor) {
        say("error no wl_compositor");
        return 1;
    }
    int rc;
    if (!strcmp(mode, "load"))
        rc = run_load(fps, app_id, title, ncol);
    else if (!strcmp(mode, "overlay"))
        rc = run_overlay(notice, idle);
    else if (!strcmp(mode, "idle-watch"))
        rc = run_idle_watch(idle);
    else if (!strcmp(mode, "glass-bar"))
        rc = run_glass_bar(margin);
    else if (!strcmp(mode, "poke"))
        rc = run_poke(count);
    else {
        usage();
        return 2;
    }
    wl_display_disconnect(dpy);
    return exit_code ? exit_code : rc;
}
