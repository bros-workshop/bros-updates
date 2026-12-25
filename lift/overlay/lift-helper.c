// lift-helper: small Wayland client used by `bro lift`.
//
//   lift-helper load [--fps N] [--app-id ID] [--title T] [--colors N]
//       An xdg toplevel that repaints its whole surface N times per second (a 1x1 shm buffer scaled
//       by wp_viewporter: zero CPU per frame, the compositor does all the work). Deterministic redraw
//       load for "what does glow/blur/shadow cost while something animates". --fps 0 = static.
//   lift-helper overlay [--monitor NAME] [--idle-ms MS]
//       Retained boot-console-style status. Receives tab-separated phase and progress fields on stdin.
//       The display moves below test windows when Lift begins a measured scene.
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
#include <math.h>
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
#include <xkbcommon/xkbcommon.h>

#include "ext-idle-notify-v1-client-protocol.h"
#include "idle-inhibit-unstable-v1-client-protocol.h"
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
static struct zwp_idle_inhibit_manager_v1*   idle_inhibit;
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
    } else if (!strcmp(iface, zwp_idle_inhibit_manager_v1_interface.name))
        idle_inhibit = wl_registry_bind(reg, name, &zwp_idle_inhibit_manager_v1_interface, 1);
    else if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name))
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
static int loop(int extra_fd, void (*on_tick)(void), bool watch_stdin, void (*on_message)(char*, size_t)) {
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
            char    tmp[4097];
            ssize_t k = read(0, tmp, sizeof tmp - 1);
            if (k <= 0)
                quit = 1; // parent went away
            else if (on_message) {
                tmp[k] = '\0';
                on_message(tmp, (size_t)k);
            }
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
    int rc  = loop(fps > 0 ? tfd : -1, load_tick, true, NULL);
    fprintf(stderr, "lift-helper load: %lu frames, %lu skipped (buffer busy)\n", load_frames, load_skipped);
    for (int i = 0; i < load_ncol; i++)
        buf_destroy(&load_bufs[i]);
    return rc;
}

// ------------------------------------------------------------------------------------------ overlay
enum { ST_MODE, ST_SUITE, ST_STEP, ST_ETA, ST_TITLE, ST_WORK, ST_SENSOR, ST_POWER, ST_IDLE, ST_HOURS, ST_FIELDS };
enum { ROW_TAG, ROW_NAME, ROW_READING, ROW_NOTE, ROW_FIELDS };

static struct wl_surface* ov_surf;
static struct zwlr_layer_surface_v1* ov_ls;
static struct zwp_idle_inhibitor_v1* ov_inhibitor;
static struct buf ov_buf;
static int ov_w, ov_h, ov_scale = 1;
static bool scene_visible, interactive;
static char status[ST_FIELDS][224] = {
    "cover", "Lift", "", "", "Quieting the desktop", "Checking background activity"
};
static char rows[128][ROW_FIELDS][224];
static int row_count, row_offset, rows_visible;
static char frame[32768];
static size_t frame_size;

static bool status_is(const char* mode) {
    return strcmp(status[ST_MODE], mode) == 0;
}

static void console_text(cairo_t* cr, double x, double y, double width, double size,
                         double r, double g, double b, const char* text) {
    cairo_save(cr);
    cairo_rectangle(cr, x, y - size * 1.25, width, size * 1.6);
    cairo_clip(cr);
    cairo_set_source_rgb(cr, r, g, b);
    cairo_set_font_size(cr, size);
    cairo_move_to(cr, x, y);
    cairo_show_text(cr, text);
    cairo_restore(cr);
}

static int console_note(cairo_t* cr, double x, double y, double w, double s, const char* text, int limit) {
    // Measure in monospaced cells and split on words without breaking a UTF-8 character.
    char line[224];
    const char* rest = text;
    double size = 13 * s;
    int columns = (int)(w / (.61 * size));
    cairo_font_extents_t fe;
    cairo_set_font_size(cr, size);
    cairo_font_extents(cr, &fe);
    columns = fmax(8, columns);
    int count = 0;
    while (*rest && count < limit) {
        const char* end = rest;
        const char* space = NULL;
        int used = 0;
        while (*end && used < columns) {
            if (*end == ' ')
                space = end;
            end++;
            while ((*end & 0xc0) == 0x80)
                end++;
            used++;
        }
        if (*end && *end != ' ' && space && space > rest)
            end = space;
        size_t bytes = fmin((size_t)(end - rest), sizeof line - 1);
        memcpy(line, rest, bytes);
        line[bytes] = '\0';
        console_text(cr, x, y + count * fe.height, w, size, .68, .76, .81, line);
        count++;
        rest = end;
        while (*rest == ' ')
            rest++;
    }
    return count;
}

static void console_panel(cairo_t* cr, double x, double y, double w, double h, double s, const char* label) {
    cairo_rectangle(cr, x, y, w, h);
    cairo_set_source_rgb(cr, .071, .085, .114);
    cairo_fill_preserve(cr);
    cairo_set_source_rgb(cr, .20, .25, .30);
    cairo_set_line_width(cr, 1);
    cairo_stroke(cr);
    cairo_rectangle(cr, x, y, w, 2 * s);
    cairo_set_source_rgb(cr, .32, .76, .79);
    cairo_fill(cr);
    console_text(cr, x + 18 * s, y + 28 * s, w - 36 * s, 13 * s, .55, .87, .90, label);
}

static void console_row(cairo_t* cr, double x, double y, double width, double s, const char* tag, const char* text) {
    bool warning = !strcmp(tag, "BUSY") || !strcmp(tag, "WARN");
    bool done = !strcmp(tag, "OK") || !strcmp(tag, "DONE");
    bool queued = !strcmp(tag, "NEXT");
    bool history = !strcmp(tag, "OK") || !strcmp(tag, "SKIP");
    char padded[12];
    snprintf(padded, sizeof padded, "[ %-5.5s ]", tag);
    double red = warning ? .96 : .43;
    double green = queued ? .52 : .82;
    double blue = warning || done ? .49 : queued ? .59 : .80;
    console_text(cr, x, y, 87 * s, 15 * s, red, green, blue, padded);
    console_text(cr, x + 94 * s, y, width - 94 * s, 15 * s,
                 queued ? .52 : history ? .72 : .87,
                 queued ? .60 : history ? .78 : .92,
                 queued ? .66 : history ? .83 : .95, text);
}

static void console_log(cairo_t* cr, double x, double y, double w, double h, double s, int complete) {
    bool busy = status_is("busy");
    bool done = status_is("done");
    const char* tag = busy ? "BUSY" : done ? "DONE" : status_is("paused") ? "HOLD" : "NOW";
    double base = y + 61 * s;
    double line = w - 36 * s;
    x += 18 * s;
    console_row(cr, x, base, line, s, tag, status[ST_TITLE]);
    int extra = console_note(cr, x + 94 * s, base + 23 * s, line - 94 * s, s, status[ST_WORK], 2);
    double top = base + (37 + extra * 16) * s;
    if (busy && *status[ST_SENSOR]) {
        int wrapped = console_note(cr, x + 94 * s, top, line - 94 * s, s, status[ST_SENSOR], 3);
        top += (wrapped * 17 + 12) * s;
    }
    double row_h = (row_count > 12 ? 49 : 43) * s;
    rows_visible = fmax(1, (int)((y + h - top - 12 * s) / row_h));
    int max_offset = fmax(0, row_count - rows_visible);
    if (!interactive)
        row_offset = fmax(0, complete - rows_visible + 3);
    row_offset = fmin(max_offset, row_offset);
    int shown = 0;
    for (int i = row_offset; i < row_count && shown < rows_visible; i++) {
        const char (*row)[224] = rows[i];
        if (!strcmp(row[ROW_TAG], "NOW"))
            continue; // The current stage already has its own line above the list.
        double vertical = top + (shown++ + .4) * row_h;
        console_row(cr, x, vertical, line * .72, s, row[ROW_TAG], row[ROW_NAME]);
        console_text(cr, x + line * .73, vertical, line * .27, 15 * s, .86, .96, .93, row[ROW_READING]);
        console_note(cr, x + 94 * s, vertical + 16 * s, line - 94 * s, s, row[ROW_NOTE], 2);
    }
}

static void console_progress(cairo_t* cr, double x, double y, double w, double s, int complete, int total) {
    x += 18 * s;
    w -= 36 * s;
    console_text(cr, x, y + 65 * s, w, 13 * s, .59, .71, .77, "Progress");
    console_text(cr, x, y + 94 * s, w, 21 * s, .91, .96, .98, status[ST_STEP]);
    if (total > 12) {
        cairo_set_source_rgb(cr, .17, .23, .28);
        cairo_rectangle(cr, x, y + 116 * s, w, 6 * s);
        cairo_fill(cr);
        cairo_set_source_rgb(cr, .32, .76, .79);
        cairo_rectangle(cr, x, y + 116 * s, w * complete / total, 6 * s);
        cairo_fill(cr);
    } else {
        for (int i = 0; i < total; i++) {
            double block = w / total;
            bool filled = i < complete;
            cairo_set_source_rgb(cr, filled ? .32 : .17, filled ? .76 : .23, filled ? .79 : .28);
            cairo_rectangle(cr, x + i * block, y + 116 * s, block - 3 * s, 6 * s);
            cairo_fill(cr);
        }
    }
    if (!status_is("done")) {
        console_text(cr, x, y + 157 * s, w, 13 * s, .59, .71, .77, "Estimated time left");
        console_text(cr, x, y + 185 * s, w, 16 * s, .91, .96, .98, status[ST_ETA]);
    }
    if (*status[ST_IDLE]) {
        double offset = status_is("done") ? 158 : 229;
        console_text(cr, x, y + offset * s, w, 13 * s, .59, .71, .77, "Quiet battery draw");
        console_text(cr, x, y + (offset + 26) * s, w, 17 * s, .91, .96, .98, status[ST_IDLE]);
        console_note(cr, x, y + (offset + 53) * s, w, s, status[ST_HOURS], 2);
    } else if (!status_is("busy") && *status[ST_SENSOR]) {
        console_note(cr, x, y + 226 * s, w, s, status[ST_SENSOR], 4);
    }
    if (*status[ST_POWER]) {
        const char* power_label = (status_is("paused") || status_is("done")) ? "Last NVIDIA board draw" : "NVIDIA board draw";
        console_text(cr, x, y + 327 * s, w, 13 * s, .59, .71, .77, power_label);
        console_text(cr, x, y + 351 * s, w, 16 * s, .91, .96, .98, status[ST_POWER]);
    }
    if (status_is("paused") && row_count > rows_visible)
        console_note(cr, x, ov_h - 110 * s, w, s, "Up / Down to browse", 1);
}

static void console_footer(cairo_t* cr, double x, double y, double w, double s) {
    if (status_is("busy")) {
        console_row(cr, x, y, w, s, "ENTER", "Continue with approximate results");
        console_row(cr, x, y + 24 * s, w, s, "ESC", "Pause Lift. Resume from Toggles when you're ready.");
    } else if (status_is("paused")) {
        console_row(cr, x, y, w, s, "ENTER", "Resume Lift");
        console_row(cr, x, y + 24 * s, w, s, "ESC", "Return to your desktop");
    } else if (status_is("done")) {
        console_row(cr, x, y, w, s, "ENTER", "Return to your desktop");
        if (row_count > rows_visible) {
            char paging[100];
            snprintf(paging, sizeof paging, "Browse results  /  %d–%d of %d", row_offset + 1,
                     row_offset + rows_visible, row_count);
            console_row(cr, x, y + 24 * s, w, s, "UP/DN", paging);
        }
    } else {
        console_row(cr, x, y, w, s, "PAUSE", "Move the mouse or press a key to pause");
        if (!scene_visible && row_count > rows_visible)
            console_row(cr, x, y + 24 * s, w, s, "LIST", "Browse all stages after Lift pauses or finishes");
    }
}

static void ov_draw(void) {
    int bw = ov_w * ov_scale, bh = ov_h * ov_scale;
    if (bw <= 0 || bh <= 0)
        return;
    if (ov_buf.busy || ov_buf.w != bw || ov_buf.h != bh) {
        buf_destroy(&ov_buf);
        if (!buf_create(&ov_buf, bw, bh))
            return;
    }
    cairo_surface_t* image = cairo_image_surface_create_for_data(ov_buf.data, CAIRO_FORMAT_ARGB32, bw, bh, bw * 4);
    cairo_t* cr = cairo_create(image);
    cairo_scale(cr, ov_scale, ov_scale);
    cairo_set_source_rgb(cr, .043, .063, .086);
    cairo_paint(cr);
    cairo_select_font_face(cr, "monospace", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);

    double s = fmin(ov_w / 1080., ov_h / 630.);
    double pad = ov_w * .045, wide = ov_w - 2 * pad;
    cairo_set_line_width(cr, 1);
    if (scene_visible) {
        char overview[250];
        snprintf(overview, sizeof overview, "%.100s  /  %.100s left", status[ST_STEP], status[ST_ETA]);
        console_text(cr, pad, ov_h * .075, wide, 25 * s, .90, .96, .98, "BrOS / LIFT");
        console_row(cr, pad, ov_h * .133, wide, s, "NOW", status[ST_TITLE]);
        console_text(cr, pad + 94 * s, ov_h * .176, wide - 94 * s, 13 * s, .59, .71, .77, overview);
    } else {
        double y = 105 * s, h = ov_h - y - 90 * s;
        double left = wide * .735, gx = pad + left + 14 * s, right = ov_w - pad - gx;
        console_text(cr, pad, 55 * s, wide, 35 * s, .90, .96, .98, "BrOS");
        char subtitle[250];
        snprintf(subtitle, sizeof subtitle, "%.100s  /  DESKTOP EFFECTS BENCHMARK", status[ST_SUITE]);
        console_text(cr, pad, 80 * s, wide, 14 * s, .59, .71, .77, subtitle);
        console_panel(cr, pad, y, left, h, s, "MEASUREMENT LOG");
        console_panel(cr, gx, y, right, h, s, "RUN STATUS");
        int complete = 0, total = 0;
        sscanf(status[ST_STEP], "%d / %d", &complete, &total);
        console_log(cr, pad, y, left, h, s, complete);
        console_progress(cr, gx, y, right, s, complete, total);
    }
    console_footer(cr, pad, ov_h - 53 * s, wide, s);

    cairo_destroy(cr);
    cairo_surface_destroy(image);
    if (compositor_version >= 3)
        wl_surface_set_buffer_scale(ov_surf, ov_scale);
    wl_surface_attach(ov_surf, ov_buf.wl, 0, 0);
    ov_buf.busy = true;
    wl_surface_damage(ov_surf, 0, 0, INT32_MAX, INT32_MAX);
    wl_surface_commit(ov_surf);
}

static struct xkb_state* console_keymap;

static void keyboard_keymap(void* d, struct wl_keyboard* k, uint32_t fmt, int32_t fd, uint32_t size) {
    if (fmt == WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 && size) {
        char* map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
        if (map != MAP_FAILED) {
            struct xkb_context* context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
            if (context) {
                struct xkb_keymap* keys = xkb_keymap_new_from_buffer(context, map, size - 1,
                    XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
                if (keys) {
                    xkb_state_unref(console_keymap);
                    console_keymap = xkb_state_new(keys);
                    xkb_keymap_unref(keys);
                }
                xkb_context_unref(context);
            }
            munmap(map, size);
        }
    }
    close(fd);
}
static void keyboard_enter(void* d, struct wl_keyboard* k, uint32_t serial, struct wl_surface* s, struct wl_array* keys) {}
static void keyboard_leave(void* d, struct wl_keyboard* k, uint32_t serial, struct wl_surface* s) {}
static void keyboard_mods(void* d, struct wl_keyboard* k, uint32_t serial, uint32_t a, uint32_t b, uint32_t c, uint32_t g) {
    if (console_keymap)
        xkb_state_update_mask(console_keymap, a, b, c, 0, 0, g);
}
static void keyboard_key(void* d, struct wl_keyboard* k, uint32_t serial, uint32_t time, uint32_t key, uint32_t state) {
    if (!interactive || !console_keymap || state != WL_KEYBOARD_KEY_STATE_PRESSED)
        return;
    xkb_keysym_t symbol = xkb_state_key_get_one_sym(console_keymap, key + 8);
    if (symbol == XKB_KEY_Return || symbol == XKB_KEY_KP_Enter)
        say("enter");
    else if (symbol == XKB_KEY_Escape)
        say("escape");
    else if (status_is("done") || status_is("paused")) {
        if (symbol == XKB_KEY_Up || symbol == XKB_KEY_Page_Up)
            row_offset = fmax(0, row_offset - (symbol == XKB_KEY_Up ? 1 : rows_visible));
        else if (symbol == XKB_KEY_Down || symbol == XKB_KEY_Page_Down)
            row_offset += symbol == XKB_KEY_Down ? 1 : rows_visible;
        else
            return;
        ov_draw();
    }
}
static const struct wl_keyboard_listener console_keyboard = {
    .keymap = keyboard_keymap, .enter = keyboard_enter, .leave = keyboard_leave,
    .key = keyboard_key, .modifiers = keyboard_mods
};

static void pointer_enter(void* d, struct wl_pointer* p, uint32_t serial, struct wl_surface* s, wl_fixed_t x, wl_fixed_t y) {
    wl_pointer_set_cursor(p, serial, NULL, 0, 0);
}
static void pointer_leave(void* d, struct wl_pointer* p, uint32_t serial, struct wl_surface* s) {}
static void pointer_motion(void* d, struct wl_pointer* p, uint32_t t, wl_fixed_t x, wl_fixed_t y) {}
static void pointer_button(void* d, struct wl_pointer* p, uint32_t s, uint32_t t, uint32_t b, uint32_t state) {}
static void pointer_axis(void* d, struct wl_pointer* p, uint32_t t, uint32_t a, wl_fixed_t v) {}
static const struct wl_pointer_listener console_pointer = {
    .enter = pointer_enter, .leave = pointer_leave, .motion = pointer_motion, .button = pointer_button, .axis = pointer_axis
};

static void console_seat_capabilities(void* d, struct wl_seat* new_seat, uint32_t caps) {
    static struct wl_keyboard* keyboard;
    static struct wl_pointer* pointer;
    if (!keyboard && (caps & WL_SEAT_CAPABILITY_KEYBOARD)) {
        keyboard = wl_seat_get_keyboard(new_seat);
        wl_keyboard_add_listener(keyboard, &console_keyboard, NULL);
    }
    if (!pointer && (caps & WL_SEAT_CAPABILITY_POINTER)) {
        pointer = wl_seat_get_pointer(new_seat);
        wl_pointer_add_listener(pointer, &console_pointer, NULL);
    }
}
static const struct wl_seat_listener console_seat = {.capabilities = console_seat_capabilities};

static void ov_interaction(bool on) {
    interactive = on;
    zwlr_layer_surface_v1_set_keyboard_interactivity(ov_ls, on ? ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_EXCLUSIVE
                                                               : ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE);
    if (on) {
        wl_surface_set_input_region(ov_surf, NULL);
    } else {
        struct wl_region* empty = wl_compositor_create_region(compositor);
        wl_surface_set_input_region(ov_surf, empty);
        wl_region_destroy(empty);
    }
}

static void ov_frame(void) {
    char* rest = frame;
    for (int i = 0; i < ST_FIELDS; i++) {
        char* cell = strsep(&rest, "\t");
        snprintf(status[i], sizeof status[i], "%s", cell ? cell : "");
    }
    row_count = 0;
    while (rest && row_count < (int)(sizeof rows / sizeof rows[0])) {
        for (int i = 0; i < ROW_FIELDS; i++) {
            char* cell = strsep(&rest, "\t");
            snprintf(rows[row_count][i], sizeof rows[row_count][i], "%s", cell ? cell : "");
        }
        row_count++;
    }
    bool show_scene = status_is("scene");
    bool modal = status_is("busy") || status_is("paused") || status_is("done");
    if (scene_visible != show_scene) {
        scene_visible = show_scene;
        zwlr_layer_surface_v1_set_layer(ov_ls, show_scene ? ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM
                                                         : ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY);
    }
    if (interactive != modal) {
        ov_interaction(modal);
        if (status_is("done"))
            row_offset = 0;
    }
    if ((status_is("done") || status_is("paused")) && ov_inhibitor) {
        zwp_idle_inhibitor_v1_destroy(ov_inhibitor);
        ov_inhibitor = NULL;
    }
    ov_draw();
    if (wl_display_roundtrip(dpy) >= 0)
        say("painted");
}

static void ov_update(char* data, size_t bytes) {
    // One newline-delimited frame may span more than one pipe read.
    for (size_t i = 0; i < bytes; i++) {
        if (data[i] == '\n') {
            frame[frame_size] = '\0';
            ov_frame();
            frame_size = 0;
        } else if (frame_size < sizeof frame - 1) {
            frame[frame_size++] = data[i];
        } else {
            say("error console frame too long");
            quit = 1;
            return;
        }
    }
}

static void ls_configure(void* d, struct zwlr_layer_surface_v1* ls, uint32_t serial, uint32_t w, uint32_t h) {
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
    quit = 1;
}
static const struct zwlr_layer_surface_v1_listener ls_listener = {ls_configure, ls_closed};

static void surf_enter(void* d, struct wl_surface* s, struct wl_output* o) {}
static void surf_leave(void* d, struct wl_surface* s, struct wl_output* o) {}
static void surf_scale(void* d, struct wl_surface* s, int32_t f) {
    if (f >= 1 && f != ov_scale) {
        ov_scale = f;
        ov_draw();
    }
}
static void surf_transform(void* d, struct wl_surface* s, uint32_t t) {}
static const struct wl_surface_listener surf_listener = {surf_enter, surf_leave, surf_scale, surf_transform};

static int run_overlay(uint32_t idle_ms) {
    if (!layer_shell || !shm || zwlr_layer_shell_v1_get_version(layer_shell) < 2) {
        say("error compositor lacks layer control or shared memory");
        return 1;
    }
    // Listen before the first roundtrip: the seat names its keyboard once, and Enter and Esc need it.
    if (seat)
        wl_seat_add_listener(seat, &console_seat, NULL);
    if (idle_ms > 0 && !idle_watch_start(idle_ms) && abort_on_input)
        return 1;
    wl_display_roundtrip(dpy);
    if (bar_monitor && !bar_output) {
        say("error measured output is gone");
        return 1;
    }
    ov_surf = wl_compositor_create_surface(compositor);
    wl_surface_add_listener(ov_surf, &surf_listener, NULL);
    ov_ls = zwlr_layer_shell_v1_get_layer_surface(layer_shell, ov_surf, bar_output, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "hyprbro-lift");
    zwlr_layer_surface_v1_add_listener(ov_ls, &ls_listener, NULL);
    zwlr_layer_surface_v1_set_anchor(ov_ls, 15);
    zwlr_layer_surface_v1_set_size(ov_ls, 0, 0);
    zwlr_layer_surface_v1_set_exclusive_zone(ov_ls, -1);
    ov_interaction(false);
    if (idle_inhibit && idle_notifier_version >= 2)
        ov_inhibitor = zwp_idle_inhibit_manager_v1_create_inhibitor(idle_inhibit, ov_surf);
    wl_surface_commit(ov_surf);
    int rc = loop(-1, NULL, true, ov_update);
    if (ov_inhibitor)
        zwp_idle_inhibitor_v1_destroy(ov_inhibitor);
    xkb_state_unref(console_keymap);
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
    int rc = loop(-1, NULL, true, NULL);
    buf_destroy(&bar_buffer);
    return rc;
}

static int run_idle_watch(uint32_t idle_ms) {
    if (!idle_watch_start(idle_ms))
        return 1;
    say("ready");
    return loop(-1, NULL, true, NULL);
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
    double      fps    = 30;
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
            i++;  // legacy overlay timing argument
        else if (!strcmp(a, "--idle-ms"))
            idle = (uint32_t)atoi(v), i++;
        else if (!strcmp(a, "--until"))
            i++;  // legacy estimate argument
        else if (!strcmp(a, "--text"))
            i++;  // legacy subtitle argument
        else if (!strcmp(a, "--progress"))
            i++;  // legacy progress argument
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
        rc = run_overlay(idle);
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
