// test/vinput.c - TEST TOOL: drives a (nested!) compositor with a virtual keyboard and pointer.
//   vinput [--output NAME] ACTION...
//     type:TEXT        type TEXT (us layout)          key:NAME   press+release a key (Return, Escape...)
//     move:FX,FY       pointer to a fraction of the output          down / up   left button
//     drag:FX0,FY0,FX1,FY1,MS   press, glide, release               click:FX,FY
//     hscroll:PX,STEPS two-finger horizontal scroll, then axis_stop  sleep:MS
// Refuses to run unless WAYLAND_DISPLAY is set explicitly and BOUNCER_TEST_ALLOW=1 (test/nested.sh does it).
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <linux/input-event-codes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

#include "virtual-keyboard-unstable-v1-client-protocol.h"
#include "wlr-virtual-pointer-unstable-v1-client-protocol.h"

static struct wl_display *dpy;
static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *kbm;
static struct zwlr_virtual_pointer_manager_v1 *ptm;
static struct zwp_virtual_keyboard_v1 *kb;
static struct zwlr_virtual_pointer_v1 *ptr;
static struct xkb_keymap *km;
static const char *want_output;
static struct wl_output *outputs[16];
static char out_names[16][64];
static int n_out;

static uint32_t ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

static void o_geo(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t s, const char *a, const char *b, int32_t t) {}
static void o_mode(void *d, struct wl_output *o, uint32_t f, int32_t w, int32_t h, int32_t r) {}
static void o_done(void *d, struct wl_output *o) {}
static void o_scale(void *d, struct wl_output *o, int32_t s) {}
static void o_name(void *d, struct wl_output *o, const char *n) { snprintf(out_names[(intptr_t)d], 64, "%s", n); }
static void o_desc(void *d, struct wl_output *o, const char *s) {}
static const struct wl_output_listener ol = {o_geo, o_mode, o_done, o_scale, o_name, o_desc};

static void reg(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
    if (!strcmp(iface, wl_seat_interface.name) && !seat) seat = wl_registry_bind(r, name, &wl_seat_interface, 1);
    else if (!strcmp(iface, zwp_virtual_keyboard_manager_v1_interface.name)) kbm = wl_registry_bind(r, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
    else if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name)) ptm = wl_registry_bind(r, name, &zwlr_virtual_pointer_manager_v1_interface, v < 2 ? v : 2);
    else if (!strcmp(iface, wl_output_interface.name) && n_out < 16) {
        outputs[n_out] = wl_registry_bind(r, name, &wl_output_interface, v < 4 ? v : 4);
        wl_output_add_listener(outputs[n_out], &ol, (void *)(intptr_t)n_out);
        n_out++;
    }
}
static void reg_rm(void *d, struct wl_registry *r, uint32_t n) {}
static const struct wl_registry_listener rl = {reg, reg_rm};

static void keymap_setup(void) {
    struct xkb_context *ctx = xkb_context_new(0);
    struct xkb_rule_names names = {"evdev", "pc105", "us", "", ""};
    km = xkb_keymap_new_from_names(ctx, &names, 0);
    char *s = xkb_keymap_get_as_string(km, XKB_KEYMAP_FORMAT_TEXT_V1);
    size_t len = strlen(s) + 1;
    int fd = memfd_create("vinput-keymap", MFD_CLOEXEC);
    if (ftruncate(fd, (off_t)len) < 0) exit(1);
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    memcpy(p, s, len);
    munmap(p, len);
    zwp_virtual_keyboard_v1_keymap(kb, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)len);
    close(fd);
    free(s);
}

static void tap(uint32_t keycode, bool shift) {
    if (shift) zwp_virtual_keyboard_v1_modifiers(kb, 1, 0, 0, 0);  // Shift = mod index 0 in the us keymap
    zwp_virtual_keyboard_v1_key(kb, ms(), keycode - 8, WL_KEYBOARD_KEY_STATE_PRESSED);
    wl_display_roundtrip(dpy);
    usleep(12000);
    zwp_virtual_keyboard_v1_key(kb, ms(), keycode - 8, WL_KEYBOARD_KEY_STATE_RELEASED);
    if (shift) zwp_virtual_keyboard_v1_modifiers(kb, 0, 0, 0, 0);
    wl_display_roundtrip(dpy);
    usleep(25000);
}

static bool find_sym(xkb_keysym_t sym, uint32_t *kc, bool *shift) {
    for (xkb_keycode_t k = xkb_keymap_min_keycode(km); k <= xkb_keymap_max_keycode(km); k++) {
        for (int lvl = 0; lvl < 2; lvl++) {
            const xkb_keysym_t *syms;
            int n = xkb_keymap_key_get_syms_by_level(km, k, 0, (xkb_level_index_t)lvl, &syms);
            if (n > 0 && syms[0] == sym) {
                *kc = k;
                *shift = lvl == 1;
                return true;
            }
        }
    }
    return false;
}

static void type_text(const char *t) {
    for (const char *p = t; *p; p++) {
        uint32_t kc;
        bool sh;
        if (find_sym(xkb_utf32_to_keysym((uint32_t)(unsigned char)*p), &kc, &sh)) tap(kc, sh);
        else fprintf(stderr, "vinput: no key for '%c'\n", *p);
    }
}

static void move_to(double fx, double fy) {
    zwlr_virtual_pointer_v1_motion_absolute(ptr, ms(), (uint32_t)(fx * 10000), (uint32_t)(fy * 10000), 10000, 10000);
    zwlr_virtual_pointer_v1_frame(ptr);
    wl_display_roundtrip(dpy);
}

static void button(bool down) {
    zwlr_virtual_pointer_v1_button(ptr, ms(), BTN_LEFT, down ? WL_POINTER_BUTTON_STATE_PRESSED : WL_POINTER_BUTTON_STATE_RELEASED);
    zwlr_virtual_pointer_v1_frame(ptr);
    wl_display_roundtrip(dpy);
}

int main(int argc, char **argv) {
    if (!getenv("BOUNCER_TEST_ALLOW") || !getenv("WAYLAND_DISPLAY")) {
        fprintf(stderr, "vinput: test tool; needs BOUNCER_TEST_ALLOW=1 and an explicit (nested) WAYLAND_DISPLAY\n");
        return 64;
    }
    int i = 1;
    if (argc > 2 && !strcmp(argv[1], "--output")) {
        want_output = argv[2];
        i = 3;
    }
    dpy = wl_display_connect(NULL);
    if (!dpy) return 1;
    wl_registry_add_listener(wl_display_get_registry(dpy), &rl, NULL);
    wl_display_roundtrip(dpy);
    wl_display_roundtrip(dpy);
    if (!seat || !kbm || !ptm) {
        fprintf(stderr, "vinput: compositor lacks virtual input\n");
        return 1;
    }
    kb = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(kbm, seat);
    keymap_setup();
    struct wl_output *bound = NULL;
    for (int k = 0; k < n_out; k++)
        if (want_output && !strcmp(out_names[k], want_output)) bound = outputs[k];
    if (bound && zwlr_virtual_pointer_manager_v1_get_version(ptm) >= 2)
        ptr = zwlr_virtual_pointer_manager_v1_create_virtual_pointer_with_output(ptm, seat, bound);
    else ptr = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(ptm, seat);
    wl_display_roundtrip(dpy);
    usleep(100000);
    for (; i < argc; i++) {
        const char *a = argv[i];
        double x0, y0, x1, y1, dur;
        if (!strncmp(a, "type:", 5)) type_text(a + 5);
        else if (!strcmp(a, "ctrl-enter")) {
            zwp_virtual_keyboard_v1_modifiers(kb, 1u << xkb_keymap_mod_get_index(km, XKB_MOD_NAME_CTRL), 0, 0, 0);
            tap(KEY_ENTER + 8, false);
            zwp_virtual_keyboard_v1_modifiers(kb, 0, 0, 0, 0);
        } else if (!strncmp(a, "key:", 4)) {
            uint32_t kc;
            bool sh;
            if (find_sym(xkb_keysym_from_name(a + 4, 0), &kc, &sh)) tap(kc, sh);
        } else if (sscanf(a, "move:%lf,%lf", &x0, &y0) == 2) move_to(x0, y0);
        else if (!strcmp(a, "down")) button(true);
        else if (!strcmp(a, "up")) button(false);
        else if (sscanf(a, "click:%lf,%lf", &x0, &y0) == 2) {
            move_to(x0, y0);
            button(true);
            usleep(60000);
            button(false);
        } else if (sscanf(a, "drag:%lf,%lf,%lf,%lf,%lf", &x0, &y0, &x1, &y1, &dur) == 5) {
            move_to(x0, y0);
            usleep(50000);
            button(true);
            int steps = (int)(dur / 16) + 1;
            for (int s = 1; s <= steps; s++) {
                double t = (double)s / steps;
                move_to(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t);
                usleep(16000);
            }
            button(false);
        } else if (sscanf(a, "hscroll:%lf,%lf", &x0, &dur) == 2) {
            for (int s = 0; s < (int)dur; s++) {
                zwlr_virtual_pointer_v1_axis_source(ptr, WL_POINTER_AXIS_SOURCE_FINGER);
                zwlr_virtual_pointer_v1_axis(ptr, ms(), WL_POINTER_AXIS_HORIZONTAL_SCROLL, wl_fixed_from_double(x0));
                zwlr_virtual_pointer_v1_frame(ptr);
                wl_display_roundtrip(dpy);
                usleep(16000);
            }
            zwlr_virtual_pointer_v1_axis_source(ptr, WL_POINTER_AXIS_SOURCE_FINGER);
            zwlr_virtual_pointer_v1_axis_stop(ptr, ms(), WL_POINTER_AXIS_HORIZONTAL_SCROLL);
            zwlr_virtual_pointer_v1_frame(ptr);
            wl_display_roundtrip(dpy);
        } else if (sscanf(a, "sleep:%lf", &dur) == 1) usleep((useconds_t)(dur * 1000));
        else fprintf(stderr, "vinput: unknown action %s\n", a);
    }
    wl_display_roundtrip(dpy);
    return 0;
}
