// tools/stagehand.c - Show Off's hand: a virtual pointer for the show's OWN stage compositors, and nothing else.
//   stagehand SOCKET [--output NAME] ACTION...
//     move:FX,FY       pointer to a fraction of the output          down / up   left button
//     sleep:MS
// The action syntax is that of bouncer/test/vinput.c for these four, from which the protocol code also comes.
// There is no keyboard here at all.
//
// The guard (stage_guard.h, which presenter.c shares), all of it before any socket is made:
//   - SOCKET is an absolute path to a socket of the calling user's (after realpath);
//   - its directory holds the marker .bro-showoff-stage, a regular file of that user's (not a symlink), which the
//     show puts in the private runtime directory it makes for its stages;
//   - its directory is never the session's /run/user/<uid>, and never the caller's XDG_RUNTIME_DIR without a marker.
// The tool never learns a compositor from the environment: it drops WAYLAND_DISPLAY, WAYLAND_SOCKET and
// HYPRLAND_INSTANCE_SIGNATURE before anything else, opens SOCKET itself and hands libwayland the descriptor.
// A refusal is one line on stderr, exit status 64, and no connection attempt of any kind.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>

#include "wlr-virtual-pointer-unstable-v1-client-protocol.h"

#define EXIT_REFUSED 64
#define USAGE "usage: stagehand SOCKET [--output NAME] ACTION... (move:FX,FY down up sleep:MS)"
// A session's runtime directory is <this>/<uid>. The Makefile never sets it; the guard's own test builds a copy
// with a stand-in, so that the rule can be proved without going near anybody's real session.
#ifndef STAGEHAND_SESSION_ROOT
#define STAGEHAND_SESSION_ROOT "/run/user"
#endif
#define EXTENT 10000
#define MAX_SLEEP_MS 86400000.0
#define MAX_OUTPUTS 16

// ------------------------------------------------------------------------------------------------ saying no

__attribute__((format(printf, 2, 0))) static void vsay(const char *lead, const char *fmt, va_list ap) {
    char line[2 * PATH_MAX + 256];
    vsnprintf(line, sizeof line, fmt, ap);
    for (char *p = line; *p; p++)  // one line, whatever the argument held
        if ((unsigned char)*p < 32 || *p == 127) *p = '?';
    fprintf(stderr, "stagehand: %s%s\n", lead, line);
}

__attribute__((format(printf, 1, 2), noreturn)) static void refuse(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsay("refused: ", fmt, ap);
    va_end(ap);
    exit(EXIT_REFUSED);
}

__attribute__((format(printf, 1, 2), noreturn)) static void fail(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsay("", fmt, ap);
    va_end(ap);
    exit(1);
}

#include "stage_guard.h"

// ------------------------------------------------------------------------------------------------ actions

enum kind { MOVE, DOWN, UP, SLEEP };
struct action {
    enum kind kind;
    double a, b;
};

static bool number(const char **s, char end, double *out) {
    char *stop;
    *out = strtod(*s, &stop);
    if (stop == *s || *stop != end || !isfinite(*out)) return false;
    *s = stop + 1;
    return true;
}

static bool parse(const char *text, struct action *out) {
    const char *s;
    if (!strcmp(text, "down")) {
        out->kind = DOWN;
        return true;
    }
    if (!strcmp(text, "up")) {
        out->kind = UP;
        return true;
    }
    if (!strncmp(text, "move:", 5)) {
        out->kind = MOVE;
        s = text + 5;
        return number(&s, ',', &out->a) && number(&s, '\0', &out->b);
    }
    if (!strncmp(text, "sleep:", 6)) {
        out->kind = SLEEP;
        s = text + 6;
        return number(&s, '\0', &out->a) && out->a >= 0 && out->a <= MAX_SLEEP_MS;
    }
    return false;
}

// ------------------------------------------------------------------------------------------------ the hand

static struct wl_display *dpy;
static struct wl_seat *seat;
static struct zwlr_virtual_pointer_manager_v1 *ptm;
static struct zwlr_virtual_pointer_v1 *ptr;
static struct wl_output *outputs[MAX_OUTPUTS];
static char out_names[MAX_OUTPUTS][64];
static int n_out;

static void o_geo(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t s, const char *a,
                  const char *b, int32_t t) {
    (void)d, (void)o, (void)x, (void)y, (void)pw, (void)ph, (void)s, (void)a, (void)b, (void)t;
}
static void o_mode(void *d, struct wl_output *o, uint32_t f, int32_t w, int32_t h, int32_t r) {
    (void)d, (void)o, (void)f, (void)w, (void)h, (void)r;
}
static void o_done(void *d, struct wl_output *o) { (void)d, (void)o; }
static void o_scale(void *d, struct wl_output *o, int32_t s) { (void)d, (void)o, (void)s; }
static void o_name(void *d, struct wl_output *o, const char *name) {
    (void)o;
    snprintf(out_names[(intptr_t)d], sizeof out_names[0], "%s", name);
}
static void o_desc(void *d, struct wl_output *o, const char *s) { (void)d, (void)o, (void)s; }
static const struct wl_output_listener output_listener = {
    .geometry = o_geo, .mode = o_mode, .done = o_done, .scale = o_scale, .name = o_name, .description = o_desc};

static void reg_add(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
    (void)d;
    if (!strcmp(iface, wl_seat_interface.name) && !seat) seat = wl_registry_bind(r, name, &wl_seat_interface, 1);
    else if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name) && !ptm)
        ptm = wl_registry_bind(r, name, &zwlr_virtual_pointer_manager_v1_interface, v < 2 ? v : 2);
    else if (!strcmp(iface, wl_output_interface.name) && n_out < MAX_OUTPUTS) {
        outputs[n_out] = wl_registry_bind(r, name, &wl_output_interface, v < 4 ? v : 4);
        wl_output_add_listener(outputs[n_out], &output_listener, (void *)(intptr_t)n_out);
        n_out++;
    }
}
static void reg_remove(void *d, struct wl_registry *r, uint32_t n) { (void)d, (void)r, (void)n; }
static const struct wl_registry_listener registry_listener = {.global = reg_add, .global_remove = reg_remove};

static void settle(void) {
    if (wl_display_roundtrip(dpy) < 0) fail("lost the stage (it did not answer as a compositor)");
}

static uint32_t now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

static void nap(double ms) {
    long long ns = (long long)(ms * 1e6);
    struct timespec t = {.tv_sec = (time_t)(ns / 1000000000), .tv_nsec = (long)(ns % 1000000000)};
    while (nanosleep(&t, &t) && errno == EINTR) {}
}

static uint32_t fraction(double f) { return (uint32_t)((f < 0 ? 0 : f > 1 ? 1 : f) * EXTENT); }

static void move_to(double fx, double fy) {
    zwlr_virtual_pointer_v1_motion_absolute(ptr, now_ms(), fraction(fx), fraction(fy), EXTENT, EXTENT);
    zwlr_virtual_pointer_v1_frame(ptr);
    settle();
}

static void button(bool down) {
    zwlr_virtual_pointer_v1_button(ptr, now_ms(), BTN_LEFT,
                                   down ? WL_POINTER_BUTTON_STATE_PRESSED : WL_POINTER_BUTTON_STATE_RELEASED);
    zwlr_virtual_pointer_v1_frame(ptr);
    settle();
}

int main(int argc, char **argv) {
    // first of all: nothing in the environment can name a compositor to this tool, or to libwayland inside it
    unsetenv("WAYLAND_DISPLAY");
    unsetenv("WAYLAND_SOCKET");
    unsetenv("HYPRLAND_INSTANCE_SIGNATURE");

    if (argc < 3) refuse(USAGE);
    int i = 2;
    const char *want_output = NULL;
    if (!strcmp(argv[i], "--output")) {
        if (argc < 4) refuse(USAGE);
        want_output = argv[3];
        i = 4;
    }
    int n = argc - i;
    if (n < 1) refuse(USAGE);
    struct action *acts = calloc((size_t)n, sizeof *acts);
    if (!acts) fail("out of memory");
    for (int k = 0; k < n; k++)  // all of them, before anything happens: a script runs whole or not at all
        if (!parse(argv[i + k], &acts[k])) refuse("%s is not an action; %s", argv[i + k], USAGE);

    char resolved[PATH_MAX], dir[PATH_MAX];
    guard_stage(argv[1], STAGEHAND_SESSION_ROOT, getenv("XDG_RUNTIME_DIR"), resolved, dir);  // XDG: compared, nothing else

    int fd = connect_socket(resolved, dir);  // our own connection: libwayland is never asked to find one
    if (fd < 0) fail("%s: nothing answers (%s)", resolved, strerror(errno));
    dpy = wl_display_connect_to_fd(fd);
    if (!dpy) fail("%s: cannot start a Wayland connection", resolved);
    wl_registry_add_listener(wl_display_get_registry(dpy), &registry_listener, NULL);
    settle();
    settle();
    if (!seat || !ptm) fail("the stage offers no virtual pointer");

    struct wl_output *bound = NULL;
    for (int k = 0; k < n_out; k++)
        if (want_output && !strcmp(out_names[k], want_output)) bound = outputs[k];
    if (want_output) {  // never the whole layout when one output was asked for
        if (!bound) fail("the stage has no output named %s", want_output);
        if (zwlr_virtual_pointer_manager_v1_get_version(ptm) < 2) fail("the stage cannot tie a pointer to one output");
        ptr = zwlr_virtual_pointer_manager_v1_create_virtual_pointer_with_output(ptm, seat, bound);
    } else ptr = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(ptm, seat);
    settle();
    nap(100);  // the same start-up as vinput's, which the show's timings count on

    bool held = false;
    for (int k = 0; k < n; k++) {
        switch (acts[k].kind) {
        case MOVE: move_to(acts[k].a, acts[k].b); break;
        case DOWN: button(true), held = true; break;
        case UP: button(false), held = false; break;
        case SLEEP: nap(acts[k].a); break;
        }
    }
    if (held) button(false);  // never leave the stage with a button stuck down
    settle();
    zwlr_virtual_pointer_v1_destroy(ptr);
    wl_display_disconnect(dpy);
    free(acts);
    return 0;
}
