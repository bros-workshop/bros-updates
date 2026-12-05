// tools/presenter.c - Show Off's window on your desktop. The show's picture is drawn on a headless stage compositor at
// the panel's own pixels; this puts those very buffers on your compositor, so that a scaled monitor shows them 1:1.
//   presenter STAGE_SOCKET OUTPUT HOST_SOCKET [--monitor NAME] [--log FILE]
//     STAGE_SOCKET   the show's own outer stage, guarded exactly as stagehand guards it (stage_guard.h)
//     OUTPUT         the stage's output to show
//     HOST_SOCKET    your session's compositor: an absolute path to a socket of yours, and never a stage
//     --monitor NAME fullscreen on that monitor of yours (its wl_output name); without it, wherever you are
//     --log FILE     a line per frame, for measuring (only then is wp_presentation also bound on your compositor)
//
// On your compositor it makes one fullscreen toplevel (app id bro-showoff, title "BrOS show") and no other surface,
// hides the cursor over it, and reads no clipboard and no screen of yours. On the stage it asks wlr-screencopy to fill
// dmabufs: one request always waiting, a second when the first is late, and the newest finished frame goes to your
// compositor, as the same buffer, at its next frame callback. Until the first one arrives the window is black.
//
// It also ends the show. From 1.2 s after the first frame is on screen, a key, a click, a scroll, or the pointer moved
// more than 48 logical px prints one line, once, on stdout:  SHOWOFF-END interrupt:key|click|scroll|pointer
// and it goes on presenting until it is told to stop. Nothing typed or clicked is passed on to the stage.
//
// Exit status: 0 told to stop (SIGTERM, SIGINT, SIGHUP, or its parent gone), a compositor gone, the window closed or
// the stage's output gone; 3 "presenter: cannot present (why)", with no stage frame ever shown, so that the show can
// fall back to a window of the stage; 64 refused (the sockets or the usage), with no connection attempt of any kind.
// Neither compositor is ever learned from the environment: WAYLAND_DISPLAY, WAYLAND_SOCKET and
// HYPRLAND_INSTANCE_SIGNATURE are dropped first, both sockets are opened here and libwayland gets the descriptors.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#pragma GCC diagnostic ignored "-Wunused-parameter"  // Wayland listeners are handed more than they use
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <drm_fourcc.h>
#include <gbm.h>
#include <wayland-client.h>

#include "linux-dmabuf-v1-client-protocol.h"
#include "presentation-time-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "wlr-screencopy-unstable-v1-client-protocol.h"
#include "xdg-shell-client-protocol.h"

#define EXIT_CANNOT 3
#define EXIT_REFUSED 64
#define USAGE "usage: presenter STAGE_SOCKET OUTPUT HOST_SOCKET [--monitor NAME] [--log FILE]"
// A session's runtime directory is <this>/<uid>. The Makefile never sets it; the guard's own test builds a copy
// with a stand-in, so that the rule can be proved without going near anybody's real session.
#ifndef PRESENTER_SESSION_ROOT
#define PRESENTER_SESSION_ROOT "/run/user"
#endif
#define ARM_MS 1200.0       // from the first frame on screen: the key that started the show does not end it
#define POINTER_PX 48.0     // |dx| + |dy|, logical px
#define SETUP_S 8           // a compositor that has not answered by then never will
#define NBUFS 6             // one on screen, one on its way back, one waiting, two being filled, one spare
#define MAXMODS 4096
#define MAXLIST 256
#define MAXOUT 16
#define RENDER_NODE "/dev/dri/renderD128"  // the one the headless stage draws on (film/headless.cpp)

// ------------------------------------------------------------------------------------------------ saying things

static FILE *frames;  // --log, else nothing at all is recorded
#define LOG(...) do { if (frames) { fprintf(frames, __VA_ARGS__); fputc('\n', frames); } } while (0)

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

__attribute__((format(printf, 1, 2))) static void note(const char *fmt, ...) {
    if (!frames) return;
    va_list ap;
    va_start(ap, fmt);
    fprintf(frames, "I %.3f ", now_ms());
    vfprintf(frames, fmt, ap);
    fputc('\n', frames);
    fflush(frames);
    va_end(ap);
}

__attribute__((format(printf, 3, 0))) static void vsay(const char *lead, const char *tail, const char *fmt, va_list ap) {
    char line[2 * PATH_MAX + 256];
    vsnprintf(line, sizeof line, fmt, ap);
    for (char *p = line; *p; p++)  // one line, whatever the argument held
        if ((unsigned char)*p < 32 || *p == 127) *p = '?';
    fprintf(stderr, "presenter: %s%s%s\n", lead, line, tail);
    note("said: %s%s%s", lead, line, tail);
}

__attribute__((format(printf, 1, 2), noreturn)) static void refuse(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsay("refused: ", "", fmt, ap);
    va_end(ap);
    exit(EXIT_REFUSED);
}

// Only ever before the first stage frame is on screen.
__attribute__((format(printf, 1, 2), noreturn)) static void fail(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsay("cannot present (", ")", fmt, ap);
    va_end(ap);
    exit(EXIT_CANNOT);
}

__attribute__((format(printf, 1, 2))) static void remark(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsay("", "", fmt, ap);
    va_end(ap);
}

#include "stage_guard.h"

// Your compositor's socket: a socket of yours like any other, and in no stage's directory (the two never swap).
static void guard_host(const char *given, char resolved[PATH_MAX], char dir[PATH_MAX]) {
    struct stat ds, st;
    socket_of_mine(given, "desktop's", resolved, dir, &ds);
    char path[PATH_MAX];
    if (snprintf(path, sizeof path, "%s/%s", dir, MARKER) >= (int)sizeof path) refuse("%s: its directory's path is too long to check", resolved);
    if (!lstat(path, &st)) refuse("%s: %s carries the " MARKER " marker, so it is a Show Off stage and not your desktop", resolved, dir);
    if (errno != ENOENT) refuse("%s: cannot tell whether %s is a Show Off stage (%s)", resolved, dir, strerror(errno));
}

// ------------------------------------------------------------------------------------------------ signals

static volatile sig_atomic_t stopping;
static void stop_now(int s) { _exit(0); }  // while still setting up: there is nothing to tidy
static void stop_soon(int s) { stopping = 1; }
static void no_answer(int s) {
    static const char m[] = "presenter: cannot present (a compositor did not answer in time)\n";
    ssize_t r = write(STDERR_FILENO, m, sizeof m - 1);
    (void)r;
    _exit(EXIT_CANNOT);
}
static void on_signal(int sig, void (*handler)(int)) {
    struct sigaction sa = {.sa_handler = handler};
    sigemptyset(&sa.sa_mask);
    sigaction(sig, &sa, NULL);
}
static void on_stop_signals(void (*handler)(int)) {
    on_signal(SIGTERM, handler);
    on_signal(SIGINT, handler);
    on_signal(SIGHUP, handler);
}

// ------------------------------------------------------------------------------------------------ state

enum bstate { B_FREE, B_CAPTURE, B_PENDING, B_HOST };
struct buf {
    int idx;
    struct gbm_bo *bo;
    struct wl_buffer *on_stage, *on_host;
    enum bstate state;
    double ready, stamp;  // stamp: when the stage presented the frame in it
    uint32_t n;           // the commit that put it on screen
};
struct cap {
    struct zwlr_screencopy_frame_v1 *f;
    bool done_seen;
    struct buf *b;
    double sent, due;  // due: when a second request goes out if this one is still unanswered
    uint32_t flags;
};
struct side {
    const char *name;
    struct wl_display *dpy;
    struct zwp_linux_dmabuf_v1 *dmabuf;
    struct { uint32_t fmt; uint64_t mod; } mods[MAXMODS];
    int nmods;
};
struct out {
    struct wl_output *o;
    uint32_t global;
    char name[64];
    int32_t refresh;  // mHz
};
static struct side stage = {.name = "stage"}, host = {.name = "desktop"};
static struct out stage_outs[MAXOUT], host_outs[MAXOUT];
static int n_stage_outs, n_host_outs;
static struct out *source;
static bool want_monitor;
static struct zwlr_screencopy_manager_v1 *scm;

static struct wl_compositor *compositor;
static struct xdg_wm_base *wm_base;
static struct wp_viewporter *viewporter;
static struct wp_presentation *presentation;
static struct wl_seat *seat;
static struct wl_pointer *pointer;
static struct wl_keyboard *keyboard;
static struct wl_surface *surface;
static struct wp_viewport *viewport;
static struct wl_callback *frame_cb;
static bool cb_covers_stage;  // the outstanding callback answers a commit that carried a stage frame

static struct buf bufs[NBUFS];
static uint32_t cap_fmt, cap_w, cap_h;
static struct cap *flight[2], *spare;
static int nflight, failures;
static struct buf *pending;
static bool configured, mapped, host_free, y_invert;
static int log_w, log_h;
static double stage_period = 1000.0 / 60, newest_stamp, retry_at;
static uint32_t n_commit, n_captured;

static double shown_at;  // when the first stage frame was on screen
static bool inside, have_ref, said;
static double px, py, rx, ry;

static void start_capture(void);
static void present_pending(void);

// ------------------------------------------------------------------------------------------------ ending the show

static bool counting(void) { return shown_at > 0 && now_ms() >= shown_at + ARM_MS; }

static void end_show(const char *why) {
    if (said) return;
    said = true;
    printf("SHOWOFF-END interrupt:%s\n", why);
    fflush(stdout);
    note("said interrupt:%s", why);
}

static void pointer_at(double x, double y) {
    if (counting()) {
        if (!have_ref) {  // where it was when the counting began, or its first position since
            rx = inside ? px : x;
            ry = inside ? py : y;
            have_ref = true;
        }
        if (fabs(x - rx) + fabs(y - ry) > POINTER_PX) end_show("pointer");
    }
    px = x;
    py = y;
    inside = true;
}

static void p_enter(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
    wl_pointer_set_cursor(p, serial, NULL, 0, 0);
    LOG("P %.3f enter %.1f %.1f", now_ms(), wl_fixed_to_double(x), wl_fixed_to_double(y));
    pointer_at(wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void p_leave(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) {
    LOG("P %.3f leave", now_ms());
    inside = false;
}
static void p_motion(void *d, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y) {
    LOG("P %.3f motion %.1f %.1f t=%u", now_ms(), wl_fixed_to_double(x), wl_fixed_to_double(y), t);
    pointer_at(wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void p_button(void *d, struct wl_pointer *p, uint32_t serial, uint32_t t, uint32_t button, uint32_t state) {
    LOG("P %.3f button %u %s t=%u", now_ms(), button, state ? "pressed" : "released", t);
    if (state == WL_POINTER_BUTTON_STATE_PRESSED && counting()) end_show("click");
}
static void p_axis(void *d, struct wl_pointer *p, uint32_t t, uint32_t axis, wl_fixed_t v) {
    LOG("P %.3f axis %u %.2f t=%u", now_ms(), axis, wl_fixed_to_double(v), t);
    if (counting()) end_show("scroll");
}
static void p_frame(void *d, struct wl_pointer *p) {}
static void p_axis_source(void *d, struct wl_pointer *p, uint32_t src) { LOG("P %.3f axis_source %u", now_ms(), src); }
static void p_axis_stop(void *d, struct wl_pointer *p, uint32_t t, uint32_t axis) {
    LOG("P %.3f axis_stop %u t=%u", now_ms(), axis, t);
    if (counting()) end_show("scroll");
}
static void p_axis_discrete(void *d, struct wl_pointer *p, uint32_t axis, int32_t v) {
    LOG("P %.3f axis_discrete %u %d", now_ms(), axis, v);
    if (counting()) end_show("scroll");
}
static const struct wl_pointer_listener pointer_listener = {
    .enter = p_enter, .leave = p_leave, .motion = p_motion, .button = p_button, .axis = p_axis, .frame = p_frame,
    .axis_source = p_axis_source, .axis_stop = p_axis_stop, .axis_discrete = p_axis_discrete};

static void k_keymap(void *d, struct wl_keyboard *k, uint32_t format, int32_t fd, uint32_t size) { close(fd); }
static void k_enter(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {
    LOG("P %.3f keyboard_enter", now_ms());  // keys already held are not presses
}
static void k_leave(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) { LOG("P %.3f keyboard_leave", now_ms()); }
static void k_key(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t t, uint32_t key, uint32_t state) {
    LOG("P %.3f key %s t=%u", now_ms(), state ? "pressed" : "released", t);  // which key is nobody's business
    if (state == WL_KEYBOARD_KEY_STATE_PRESSED && counting()) end_show("key");
}
static void k_modifiers(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t a, uint32_t b, uint32_t c, uint32_t g) {}
static void k_repeat(void *d, struct wl_keyboard *k, int32_t rate, int32_t delay) {}
static const struct wl_keyboard_listener keyboard_listener = {
    .keymap = k_keymap, .enter = k_enter, .leave = k_leave, .key = k_key, .modifiers = k_modifiers, .repeat_info = k_repeat};

static void seat_capabilities(void *d, struct wl_seat *s, uint32_t caps) {
    bool want_p = caps & WL_SEAT_CAPABILITY_POINTER, want_k = caps & WL_SEAT_CAPABILITY_KEYBOARD;
    if (want_p && !pointer) {
        pointer = wl_seat_get_pointer(s);
        wl_pointer_add_listener(pointer, &pointer_listener, NULL);
    } else if (!want_p && pointer) {
        if (wl_pointer_get_version(pointer) >= 3) wl_pointer_release(pointer);
        else wl_pointer_destroy(pointer);
        pointer = NULL;
        inside = false;
    }
    if (want_k && !keyboard) {
        keyboard = wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(keyboard, &keyboard_listener, NULL);
    } else if (!want_k && keyboard) {
        if (wl_keyboard_get_version(keyboard) >= 3) wl_keyboard_release(keyboard);
        else wl_keyboard_destroy(keyboard);
        keyboard = NULL;
    }
}
static void seat_name(void *d, struct wl_seat *s, const char *name) {}
static const struct wl_seat_listener seat_listener = {.capabilities = seat_capabilities, .name = seat_name};

// ------------------------------------------------------------------------------------------------ registries

static void o_geometry(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sub,
                       const char *make, const char *model, int32_t transform) {}
static void o_mode(void *d, struct wl_output *o, uint32_t flags, int32_t w, int32_t h, int32_t refresh) {
    if (flags & WL_OUTPUT_MODE_CURRENT) ((struct out *)d)->refresh = refresh;
}
static void o_done(void *d, struct wl_output *o) {}
static void o_scale(void *d, struct wl_output *o, int32_t factor) {}
static void o_name(void *d, struct wl_output *o, const char *name) { snprintf(((struct out *)d)->name, sizeof((struct out *)d)->name, "%s", name); }
static void o_description(void *d, struct wl_output *o, const char *s) {}
static const struct wl_output_listener output_listener = {
    .geometry = o_geometry, .mode = o_mode, .done = o_done, .scale = o_scale, .name = o_name, .description = o_description};

static void add_output(struct out *list, int *n, struct wl_registry *r, uint32_t name, uint32_t v) {
    if (*n >= MAXOUT || v < 4) return;  // version 4: outputs have names
    struct out *o = &list[(*n)++];
    o->global = name;
    o->o = wl_registry_bind(r, name, &wl_output_interface, 4);
    wl_output_add_listener(o->o, &output_listener, o);
}

static void df_format(void *d, struct zwp_linux_dmabuf_v1 *m, uint32_t format) {}
static void df_modifier(void *d, struct zwp_linux_dmabuf_v1 *m, uint32_t format, uint32_t hi, uint32_t lo) {
    struct side *s = d;
    if (s->nmods >= MAXMODS) return;
    s->mods[s->nmods].fmt = format;
    s->mods[s->nmods].mod = ((uint64_t)hi << 32) | lo;
    s->nmods++;
}
static const struct zwp_linux_dmabuf_v1_listener dmabuf_listener = {.format = df_format, .modifier = df_modifier};
static void bind_dmabuf(struct side *s, struct wl_registry *r, uint32_t name) {
    s->dmabuf = wl_registry_bind(r, name, &zwp_linux_dmabuf_v1_interface, 3);  // version 3 lists formats and modifiers
    zwp_linux_dmabuf_v1_add_listener(s->dmabuf, &dmabuf_listener, s);
}

static void stage_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
    if (!strcmp(iface, zwlr_screencopy_manager_v1_interface.name) && v >= 3 && !scm)
        scm = wl_registry_bind(r, name, &zwlr_screencopy_manager_v1_interface, 3);
    else if (!strcmp(iface, zwp_linux_dmabuf_v1_interface.name) && v >= 3 && !stage.dmabuf) bind_dmabuf(&stage, r, name);
    else if (!strcmp(iface, wl_output_interface.name)) add_output(stage_outs, &n_stage_outs, r, name, v);
}
static void stage_global_gone(void *d, struct wl_registry *r, uint32_t name) {
    if (source && name == source->global) {
        note("the stage's output is gone");
        stopping = 1;
    }
}
static const struct wl_registry_listener stage_registry = {.global = stage_global, .global_remove = stage_global_gone};

static void wm_ping(void *d, struct xdg_wm_base *w, uint32_t serial) { xdg_wm_base_pong(w, serial); }
static const struct xdg_wm_base_listener wm_listener = {.ping = wm_ping};
static void presentation_clock(void *d, struct wp_presentation *p, uint32_t clock) { note("desktop presentation clock %u", clock); }
static const struct wp_presentation_listener presentation_listener = {.clock_id = presentation_clock};

// Everything this binds on your compositor is here.
static void host_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
    if (!strcmp(iface, wl_compositor_interface.name) && v >= 4 && !compositor)
        compositor = wl_registry_bind(r, name, &wl_compositor_interface, 4);
    else if (!strcmp(iface, xdg_wm_base_interface.name) && !wm_base) {
        wm_base = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
        xdg_wm_base_add_listener(wm_base, &wm_listener, NULL);
    } else if (!strcmp(iface, wp_viewporter_interface.name) && !viewporter)
        viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
    else if (!strcmp(iface, zwp_linux_dmabuf_v1_interface.name) && v >= 3 && !host.dmabuf) bind_dmabuf(&host, r, name);
    else if (!strcmp(iface, wl_seat_interface.name) && !seat) {
        seat = wl_registry_bind(r, name, &wl_seat_interface, v < 7 ? v : 7);
        wl_seat_add_listener(seat, &seat_listener, NULL);
    } else if (!strcmp(iface, wl_output_interface.name) && want_monitor) add_output(host_outs, &n_host_outs, r, name, v);
    else if (!strcmp(iface, wp_presentation_interface.name) && frames && !presentation) {  // --log only: for measuring
        presentation = wl_registry_bind(r, name, &wp_presentation_interface, 1);
        wp_presentation_add_listener(presentation, &presentation_listener, NULL);
    }
}
static void host_global_gone(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener host_registry = {.global = host_global, .global_remove = host_global_gone};

static void settle(struct side *s) {
    if (wl_display_roundtrip(s->dpy) < 0) fail("the %s did not answer as a compositor", s->name);
}

// ------------------------------------------------------------------------------------------------ buffers

struct made {
    struct wl_buffer *b;
    int state;
};
static void params_created(void *d, struct zwp_linux_buffer_params_v1 *p, struct wl_buffer *b) {
    struct made *m = d;
    m->b = b;
    m->state = 1;
}
static void params_failed(void *d, struct zwp_linux_buffer_params_v1 *p) { ((struct made *)d)->state = -1; }
static const struct zwp_linux_buffer_params_v1_listener params_listener = {.created = params_created, .failed = params_failed};

// `bo` as a wl_buffer of that compositor's, or NULL if it will not have it.
static struct wl_buffer *import(struct side *s, struct gbm_bo *bo) {
    struct made m = {0};
    struct zwp_linux_buffer_params_v1 *p = zwp_linux_dmabuf_v1_create_params(s->dmabuf);
    zwp_linux_buffer_params_v1_add_listener(p, &params_listener, &m);
    uint64_t mod = gbm_bo_get_modifier(bo);
    int planes = gbm_bo_get_plane_count(bo), fds[4] = {-1, -1, -1, -1};
    if (planes < 1 || planes > 4) fail("gbm made a buffer of %d planes", planes);
    for (int i = 0; i < planes; i++) {
        fds[i] = gbm_bo_get_fd_for_plane(bo, i);
        if (fds[i] < 0) fail("gbm could not export a buffer");
        zwp_linux_buffer_params_v1_add(p, fds[i], i, gbm_bo_get_offset(bo, i), gbm_bo_get_stride_for_plane(bo, i), mod >> 32, mod & 0xffffffffu);
    }
    zwp_linux_buffer_params_v1_create(p, gbm_bo_get_width(bo), gbm_bo_get_height(bo), gbm_bo_get_format(bo), 0);
    while (!m.state)
        if (wl_display_roundtrip(s->dpy) < 0) fail("the %s refused the dmabuf buffers and hung up", s->name);
    zwp_linux_buffer_params_v1_destroy(p);
    for (int i = 0; i < 4; i++)
        if (fds[i] >= 0) close(fds[i]);
    return m.state > 0 ? m.b : NULL;
}

static void host_release(void *d, struct wl_buffer *wb) {
    struct buf *b = d;
    LOG("U %.3f %d %u", now_ms(), b->idx, b->n);
    if (b->state == B_HOST) b->state = B_FREE;
    start_capture();
}
static const struct wl_buffer_listener host_buffer_listener = {.release = host_release};

static void drop_buffers(void) {
    for (int i = 0; i < NBUFS; i++) {
        if (bufs[i].on_stage) wl_buffer_destroy(bufs[i].on_stage);
        if (bufs[i].on_host) wl_buffer_destroy(bufs[i].on_host);
        if (bufs[i].bo) gbm_bo_destroy(bufs[i].bo);
        bufs[i] = (struct buf){0};
    }
}

// The ring, in a layout both compositors list for the stage's format (any of them, gbm choosing; or linear only).
// NULL, or why not.
static const char *make_buffers(struct gbm_device *gbm, bool linear) {
    uint64_t both[MAXLIST];
    int n = 0;
    for (int i = 0; i < stage.nmods && n < MAXLIST; i++) {
        uint64_t m = stage.mods[i].mod;
        if (stage.mods[i].fmt != cap_fmt || m == DRM_FORMAT_MOD_INVALID || (linear && m != DRM_FORMAT_MOD_LINEAR)) continue;
        for (int j = 0; j < host.nmods; j++)
            if (host.mods[j].fmt == cap_fmt && host.mods[j].mod == m) {
                both[n++] = m;
                break;
            }
    }
    note("format %.4s %ux%u: %d layouts in common%s", (const char *)&cap_fmt, cap_w, cap_h, n, linear ? " (linear)" : "");
    if (!n) return "the two compositors share no buffer layout for the stage's format";
    for (int i = 0; i < NBUFS; i++) {
        struct buf *b = &bufs[i];
        b->idx = i;
        b->bo = gbm_bo_create_with_modifiers2(gbm, cap_w, cap_h, cap_fmt, both, n, GBM_BO_USE_RENDERING);
        if (!b->bo) return "gbm could not allocate the buffers";
        if (!(b->on_stage = import(&stage, b->bo))) return "the stage refused the dmabuf buffers";
        if (!(b->on_host = import(&host, b->bo))) return "the desktop refused the dmabuf buffers";
        wl_buffer_add_listener(b->on_host, &host_buffer_listener, b);
    }
    note("buffers: modifier 0x%016llx planes %d stride %u, %d made and accepted by both",
         (unsigned long long)gbm_bo_get_modifier(bufs[0].bo), gbm_bo_get_plane_count(bufs[0].bo), gbm_bo_get_stride(bufs[0].bo), NBUFS);
    return NULL;
}

// One black pixel, stretched over the window until the stage's first frame is there.
static struct wl_buffer *black_pixel(struct gbm_device *gbm) {
    const uint64_t linear = DRM_FORMAT_MOD_LINEAR;
    struct gbm_bo *bo = gbm_bo_create_with_modifiers2(gbm, 1, 1, GBM_FORMAT_XRGB8888, &linear, 1, GBM_BO_USE_RENDERING);
    if (!bo) fail("gbm could not allocate a buffer");
    uint32_t stride = 0;
    void *map = NULL;
    uint32_t *pixel = gbm_bo_map(bo, 0, 0, 1, 1, GBM_BO_TRANSFER_WRITE, &stride, &map);
    if (!pixel) fail("gbm could not write a buffer");
    *pixel = 0;
    gbm_bo_unmap(bo, map);
    struct wl_buffer *wb = import(&host, bo);
    gbm_bo_destroy(bo);  // the compositor has its own hold on it
    if (!wb) fail("the desktop refused a dmabuf buffer");
    return wb;
}

// ------------------------------------------------------------------------------------------------ capture

static void frame_buffer(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h, uint32_t stride) {}
static void frame_dmabuf(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h) {
    if (!cap_fmt) {
        cap_fmt = fmt;
        cap_w = w;
        cap_h = h;
    } else if (fmt != cap_fmt || w != cap_w || h != cap_h) {  // the output these buffers were made for is no more
        remark("the stage's output changed to %ux%u", w, h);
        stopping = 1;
    }
}
static void send_copy(struct cap *c) {
    c->sent = now_ms();
    double next = c->sent + stage_period;  // the stage presentation that should take this request
    if (newest_stamp > 0) next = newest_stamp + ceil((c->sent - newest_stamp + 0.2) / stage_period) * stage_period;
    c->due = next + 3.0;
    zwlr_screencopy_frame_v1_copy(c->f, c->b->on_stage);
    wl_display_flush(stage.dpy);
}
static void frame_buffer_done(void *d, struct zwlr_screencopy_frame_v1 *f) {
    struct cap *c = d;
    c->done_seen = true;
    if (c->b && !c->sent && !stopping) send_copy(c);
}
static void frame_flags(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t flags) { ((struct cap *)d)->flags = flags; }
static void frame_damage(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t x, uint32_t y, uint32_t w, uint32_t h) {}
static void drop_flight(const struct cap *c) {
    if (nflight && flight[0] == c) {
        flight[0] = flight[1];
        nflight--;
    } else if (nflight == 2 && flight[1] == c) nflight--;
}
static void frame_ready(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t hi, uint32_t lo, uint32_t ns) {
    struct cap *c = d;
    struct buf *b = c->b;
    b->ready = now_ms();
    b->stamp = (((uint64_t)hi << 32) | lo) * 1000.0 + ns / 1e6;
    b->state = B_PENDING;
    y_invert = c->flags & ZWLR_SCREENCOPY_FRAME_V1_FLAGS_Y_INVERT;
    n_captured++;
    failures = 0;
    LOG("Y %.3f %.3f %.3f", now_ms(), b->ready, c->sent);
    zwlr_screencopy_frame_v1_destroy(f);
    drop_flight(c);
    free(c);
    if (b->stamp < newest_stamp + 1.0) {  // the same stage frame twice, or an older one: never shown
        LOG("O %.3f %.3f", now_ms(), b->stamp - newest_stamp);
        b->state = B_FREE;
        start_capture();
        return;
    }
    newest_stamp = b->stamp;
    if (pending) {
        LOG("D %.3f %u", now_ms(), n_captured - 1);
        pending->state = B_FREE;
    }
    pending = b;
    if (host_free) present_pending();
    start_capture();
}
static void frame_failed(void *d, struct zwlr_screencopy_frame_v1 *f) {
    struct cap *c = d;
    note("a capture failed");
    if (c->b) c->b->state = B_FREE;
    drop_flight(c);
    if (c == spare) spare = NULL;
    zwlr_screencopy_frame_v1_destroy(f);
    free(c);
    if (++failures >= 5 && !n_captured) fail("the stage would not copy a frame into the buffers");
    retry_at = now_ms() + stage_period;
}
static const struct zwlr_screencopy_frame_v1_listener frame_listener = {
    .buffer = frame_buffer, .flags = frame_flags, .ready = frame_ready, .failed = frame_failed, .damage = frame_damage,
    .linux_dmabuf = frame_dmabuf, .buffer_done = frame_buffer_done};

static struct cap *new_cap(void) {
    struct cap *c = calloc(1, sizeof *c);
    if (!c) abort();
    c->f = zwlr_screencopy_manager_v1_capture_output(scm, 0, source->o);
    zwlr_screencopy_frame_v1_add_listener(c->f, &frame_listener, c);
    return c;
}
static void push_capture(void) {
    static int next;
    struct buf *b = NULL;
    for (int i = 0; i < NBUFS && !b; i++) {  // round robin: the longest free first
        struct buf *t = &bufs[(next + i) % NBUFS];
        if (t->state == B_FREE) b = t;
    }
    if (!b) {
        LOG("N %.3f", now_ms());
        return;
    }
    next = (b->idx + 1) % NBUFS;
    struct cap *c = spare ? spare : new_cap();
    spare = NULL;
    b->state = B_CAPTURE;
    c->b = b;
    flight[nflight++] = c;
    if (c->done_seen) send_copy(c);
    spare = new_cap();  // the next frame object is made ahead, so that its request can go out at once
    wl_display_flush(stage.dpy);
}
static void start_capture(void) {
    if (mapped && !nflight && !stopping && now_ms() >= retry_at) push_capture();
}
// A request still unanswered a few ms after the stage frame it should have taken is waiting on the GPU: ask again, or
// the next stage frame would go by with nobody asking for it.
static bool overdue_possible(void) { return mapped && !stopping && nflight == 1 && flight[0]->sent > 0; }
static void start_overdue(void) {
    if (overdue_possible() && now_ms() >= flight[0]->due) {
        LOG("A %.3f", now_ms());
        push_capture();
        if (nflight == 1) flight[0]->due = now_ms() + stage_period;  // no buffer free: do not ask again at once
    }
}

// ------------------------------------------------------------------------------------------------ your desktop

static void fb_sync(void *d, struct wp_presentation_feedback *f, struct wl_output *o) {}
static void fb_presented(void *d, struct wp_presentation_feedback *f, uint32_t hi, uint32_t lo, uint32_t ns, uint32_t refresh,
                         uint32_t seq_hi, uint32_t seq_lo, uint32_t flags) {
    LOG("V %.3f %u %u %llu %u", (((uint64_t)hi << 32) | lo) * 1000.0 + ns / 1e6, (uint32_t)(uintptr_t)d, flags,
        (unsigned long long)(((uint64_t)seq_hi << 32) | seq_lo), refresh);
    wp_presentation_feedback_destroy(f);
}
static void fb_discarded(void *d, struct wp_presentation_feedback *f) {
    LOG("X %.3f %u", now_ms(), (uint32_t)(uintptr_t)d);
    wp_presentation_feedback_destroy(f);
}
static const struct wp_presentation_feedback_listener feedback_listener = {.sync_output = fb_sync, .presented = fb_presented,
                                                                           .discarded = fb_discarded};

static void callback_done(void *d, struct wl_callback *cb, uint32_t t);
static const struct wl_callback_listener callback_listener = {.done = callback_done};
// A callback only ever answers the commit it was asked with.
static void request_callback(bool stage_frame) {
    if (frame_cb) wl_callback_destroy(frame_cb);
    frame_cb = wl_surface_frame(surface);
    wl_callback_add_listener(frame_cb, &callback_listener, NULL);
    cb_covers_stage = stage_frame;
}
static void present_pending(void) {
    struct buf *b = pending;
    if (!b || !mapped) return;
    pending = NULL;
    n_commit++;
    request_callback(true);
    wl_surface_set_buffer_transform(surface, y_invert ? WL_OUTPUT_TRANSFORM_FLIPPED_180 : WL_OUTPUT_TRANSFORM_NORMAL);
    wl_surface_attach(surface, b->on_host, 0, 0);
    wl_surface_damage_buffer(surface, 0, 0, cap_w, cap_h);
    if (presentation)
        wp_presentation_feedback_add_listener(wp_presentation_feedback(presentation, surface), &feedback_listener, (void *)(uintptr_t)n_commit);
    wl_surface_commit(surface);
    wl_display_flush(host.dpy);
    b->state = B_HOST;
    b->n = n_commit;
    host_free = false;
    LOG("C %.3f %.3f %.3f %u %d", now_ms(), b->ready, b->stamp, n_commit, b->idx);
    if (n_commit == 1) note("first stage frame committed to the desktop");
}
static void callback_done(void *d, struct wl_callback *cb, uint32_t t) {
    wl_callback_destroy(cb);
    frame_cb = NULL;
    host_free = true;
    LOG("K %.3f", now_ms());
    if (cb_covers_stage && !shown_at) {
        shown_at = now_ms();
        note("first stage frame on screen; input counts from %.3f", shown_at + ARM_MS);
    }
    if (pending) present_pending();
    else LOG("R %.3f", now_ms());  // nothing new yet: the next finished frame goes straight out
}

static void set_geometry(void) {
    wp_viewport_set_destination(viewport, log_w, log_h);
    struct wl_region *r = wl_compositor_create_region(compositor);
    wl_region_add(r, 0, 0, log_w, log_h);
    wl_surface_set_opaque_region(surface, r);
    wl_region_destroy(r);
}
static void surface_configure(void *d, struct xdg_surface *s, uint32_t serial) {
    xdg_surface_ack_configure(s, serial);
    if (log_w <= 0 || log_h <= 0) {  // no size asked for yet: the stage's own, until there is one
        log_w = cap_w;
        log_h = cap_h;
    }
    set_geometry();
    if (mapped) wl_surface_commit(surface);
    configured = true;
}
static const struct xdg_surface_listener surface_listener = {.configure = surface_configure};
static void toplevel_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states) {
    if (w <= 0 || h <= 0) return;
    if (w != log_w || h != log_h) {
        inside = have_ref = false;  // positions on a window of another size cannot be compared with the old ones
        note("window %dx%d logical", w, h);
    }
    log_w = w;
    log_h = h;
}
static void toplevel_close(void *d, struct xdg_toplevel *t) {
    note("the desktop closed the window");
    stopping = 1;
}
static const struct xdg_toplevel_listener toplevel_listener = {.configure = toplevel_configure, .close = toplevel_close};

__attribute__((format(printf, 1, 0))) static void quiet_wayland(const char *fmt, va_list ap) {  // libwayland's own complaints: the log, not stderr
    if (!frames) return;
    fprintf(frames, "I %.3f libwayland: ", now_ms());
    vfprintf(frames, fmt, ap);
    fflush(frames);
}

// ------------------------------------------------------------------------------------------------ main

int main(int argc, char **argv) {
    // first of all: nothing in the environment can name a compositor to this tool, or to libwayland inside it
    unsetenv("WAYLAND_DISPLAY");
    unsetenv("WAYLAND_SOCKET");
    unsetenv("HYPRLAND_INSTANCE_SIGNATURE");
    on_stop_signals(stop_now);
    pid_t parent = getppid();

    const char *monitor = NULL, *log_path = NULL;
    if (argc < 4) refuse(USAGE);
    for (int i = 1; i < 4; i++)
        if (!strncmp(argv[i], "--", 2)) refuse(USAGE);
    for (int i = 4; i < argc; i += 2) {
        if (i + 1 < argc && !strcmp(argv[i], "--monitor") && !monitor) monitor = argv[i + 1];
        else if (i + 1 < argc && !strcmp(argv[i], "--log") && !log_path) log_path = argv[i + 1];
        else refuse(USAGE);
    }
    const char *want_output = argv[2];

    // it dies with the show: the kernel says when the parent goes, and the parent may have gone already
    prctl(PR_SET_PDEATHSIG, SIGTERM);
    if (parent <= 1 || getppid() != parent) return 0;

    // both sockets are judged before either is touched
    char stage_path[PATH_MAX], stage_dir[PATH_MAX], host_path[PATH_MAX], host_dir[PATH_MAX];
    guard_stage(argv[1], PRESENTER_SESSION_ROOT, getenv("XDG_RUNTIME_DIR"), stage_path, stage_dir);  // XDG: compared, nothing else
    guard_host(argv[3], host_path, host_dir);
    if (log_path && !(frames = fopen(log_path, "we"))) refuse("%s: cannot write the log there (%s)", log_path, strerror(errno));
    if (frames) setvbuf(frames, NULL, _IOFBF, 1 << 16);
    want_monitor = monitor != NULL;
    note("start");

    on_signal(SIGPIPE, SIG_IGN);
    on_signal(SIGALRM, no_answer);
    alarm(SETUP_S);
    wl_log_set_handler_client(quiet_wayland);
    int stage_fd = connect_socket(stage_path, stage_dir);
    if (stage_fd < 0) fail("nothing answers on the stage's socket: %s", strerror(errno));
    int host_fd = connect_socket(host_path, host_dir);
    if (host_fd < 0) fail("nothing answers on the desktop's socket: %s", strerror(errno));
    stage.dpy = wl_display_connect_to_fd(stage_fd);
    host.dpy = wl_display_connect_to_fd(host_fd);
    if (!stage.dpy || !host.dpy) fail("cannot start a Wayland connection");
    wl_registry_add_listener(wl_display_get_registry(stage.dpy), &stage_registry, NULL);
    wl_registry_add_listener(wl_display_get_registry(host.dpy), &host_registry, NULL);
    for (int i = 0; i < 2; i++) {
        settle(&stage);
        settle(&host);
    }

    if (!scm) fail("the stage lacks wlr-screencopy version 3");
    if (!stage.dmabuf) fail("the stage lacks linux-dmabuf version 3");
    for (int i = 0; i < n_stage_outs; i++)
        if (!strcmp(stage_outs[i].name, want_output)) source = &stage_outs[i];
    if (!source) fail("the stage has no output named %s", want_output);
    if (source->refresh > 0) stage_period = 1e6 / source->refresh;
    if (!compositor) fail("the desktop lacks wl_compositor version 4");
    if (!wm_base) fail("the desktop lacks xdg_wm_base");
    if (!viewporter) fail("the desktop lacks wp_viewporter");
    if (!host.dmabuf) fail("the desktop lacks linux-dmabuf version 3");
    if (!seat) fail("the desktop has no seat, so nothing could end the show");
    struct wl_output *on = NULL;
    if (monitor) {
        for (int i = 0; i < n_host_outs; i++)
            if (!strcmp(host_outs[i].name, monitor)) on = host_outs[i].o;
        if (!on) fail("the desktop has no monitor named %s", monitor);
    }

    // what the stage's screencopy wants: one frame object, asked and dropped
    struct cap *probe = new_cap();
    while (!failures && !probe->done_seen) settle(&stage);  // (a failed frame has been freed already)
    if (failures) fail("the stage will not capture %s", want_output);
    if (!cap_fmt) fail("the stage offers no dmabuf capture of %s", want_output);
    zwlr_screencopy_frame_v1_destroy(probe->f);
    free(probe);

    int drm = open(RENDER_NODE, O_RDWR | O_CLOEXEC);
    struct gbm_device *gbm = drm < 0 ? NULL : gbm_create_device(drm);
    if (!gbm) fail("no render node at " RENDER_NODE);
    const char *why = make_buffers(gbm, false);  // the layout gbm likes best of those both list; failing that, linear
    if (why) {
        note("%s: trying linear", why);
        drop_buffers();
        why = make_buffers(gbm, true);
        if (why) fail("%s", why);
    }
    struct wl_buffer *black = black_pixel(gbm);

    // the one window, asked for fullscreen before its first commit, and black from its first moment
    surface = wl_compositor_create_surface(compositor);
    struct xdg_surface *xsurf = xdg_wm_base_get_xdg_surface(wm_base, surface);
    xdg_surface_add_listener(xsurf, &surface_listener, NULL);
    struct xdg_toplevel *toplevel = xdg_surface_get_toplevel(xsurf);
    xdg_toplevel_add_listener(toplevel, &toplevel_listener, NULL);
    xdg_toplevel_set_title(toplevel, "BrOS show");
    xdg_toplevel_set_app_id(toplevel, "bro-showoff");
    xdg_toplevel_set_fullscreen(toplevel, on);
    viewport = wp_viewporter_get_viewport(viewporter, surface);
    wl_surface_commit(surface);
    while (!configured) settle(&host);
    wl_surface_attach(surface, black, 0, 0);
    wl_surface_damage_buffer(surface, 0, 0, 1, 1);
    request_callback(false);
    wl_surface_commit(surface);
    wl_display_flush(host.dpy);
    mapped = host_free = true;
    note("window up, black, %dx%d logical", log_w, log_h);

    alarm(0);
    on_stop_signals(stop_soon);
    start_capture();

    struct side *sides[2] = {&stage, &host};
    while (!stopping) {
        for (int i = 0; i < 2; i++)
            while (wl_display_prepare_read(sides[i]->dpy) != 0)
                if (wl_display_dispatch_pending(sides[i]->dpy) < 0) goto gone;
        wl_display_flush(stage.dpy);
        wl_display_flush(host.dpy);
        double now = now_ms(), wake = now + 200;
        if (overdue_possible() && flight[0]->due < wake) wake = flight[0]->due;
        if (!nflight && retry_at > now && retry_at < wake) wake = retry_at;
        int wait = wake > now ? (int)ceil(wake - now) : 0;
        struct pollfd p[2] = {{.fd = wl_display_get_fd(stage.dpy), .events = POLLIN}, {.fd = wl_display_get_fd(host.dpy), .events = POLLIN}};
        int r = stopping ? 0 : poll(p, 2, wait);
        bool lost = false;
        for (int i = 0; i < 2; i++) {
            if (r > 0 && (p[i].revents & (POLLIN | POLLHUP | POLLERR))) {
                if (wl_display_read_events(sides[i]->dpy) < 0) {
                    note("the %s is gone", sides[i]->name);
                    lost = true;
                }
            } else wl_display_cancel_read(sides[i]->dpy);
        }
        if (lost) break;
        for (int i = 0; i < 2; i++)
            if (wl_display_dispatch_pending(sides[i]->dpy) < 0) goto gone;
        start_overdue();
        start_capture();
        if (r == 0 && frames) fflush(frames);
    }
    goto out;
gone:
    for (int i = 0; i < 2; i++)
        if (wl_display_get_error(sides[i]->dpy) == EPROTO) remark("the %s dropped the connection over a protocol error", sides[i]->name);
    note("a compositor is gone");
out:
    note("end: captured %u committed %u", n_captured, n_commit);
    if (frames) fclose(frames);
    return 0;
}
