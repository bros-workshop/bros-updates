// hypr/test/shortcut-probe.c - TEST TOOL for a NESTED compositor only (hypr/test/nested-bed.sh builds and runs it).
//   shortcut-probe inhibit
//       Map a small window and, once mapped, hold a keyboard-shortcuts inhibitor
//       (zwp_keyboard_shortcuts_inhibit_manager_v1) on it, and print "inhibit active" / "inhibit inactive"
//       as the compositor reports. Runs until SIGTERM. Also prints "focus" / "mapped" progress lines.
//   shortcut-probe chord SUPER+CONTROL+ALT+B [--hold MS]
//       Send that chord through a zwp_virtual_keyboard_v1: modifier keys down (with matching modifiers()
//       state), key down, hold, key up, modifier keys up. Exit 0 after a final roundtrip.
//       Modifiers: SUPER CONTROL|CTRL ALT SHIFT. Keys: A-Z 0-9 Return Escape Tab Space slash
//       Left Right Up Down grave.
// Refuses to run unless SHORTCUT_PROBE_ALLOW=1 and WAYLAND_DISPLAY is set explicitly.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

#include "keyboard-shortcuts-inhibit-unstable-v1-client-protocol.h"
#include "virtual-keyboard-unstable-v1-client-protocol.h"
#include "xdg-shell-client-protocol.h"

static struct wl_display *dpy;
static struct wl_compositor *comp;
static struct wl_shm *shm;
static struct wl_seat *seat;
static struct xdg_wm_base *wm;
static struct zwp_keyboard_shortcuts_inhibit_manager_v1 *inhib_mgr;
static struct zwp_virtual_keyboard_manager_v1 *vkb_mgr;

static volatile sig_atomic_t quit;
static void on_term(int sig) { (void)sig; quit = 1; }

static uint32_t ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

// one line, flushed at once: the test reads these from a log file
static void say(const char *s) {
    puts(s);
    fflush(stdout);
}

// ----------------------------------------------------------------------------------------------- registry
static void reg(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
    (void)d;
    if (!strcmp(iface, wl_compositor_interface.name)) comp = wl_registry_bind(r, name, &wl_compositor_interface, v < 4 ? v : 4);
    else if (!strcmp(iface, wl_shm_interface.name)) shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (!strcmp(iface, wl_seat_interface.name) && !seat) seat = wl_registry_bind(r, name, &wl_seat_interface, v < 5 ? v : 5);
    else if (!strcmp(iface, xdg_wm_base_interface.name)) wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
    else if (!strcmp(iface, zwp_keyboard_shortcuts_inhibit_manager_v1_interface.name))
        inhib_mgr = wl_registry_bind(r, name, &zwp_keyboard_shortcuts_inhibit_manager_v1_interface, 1);
    else if (!strcmp(iface, zwp_virtual_keyboard_manager_v1_interface.name))
        vkb_mgr = wl_registry_bind(r, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}
static void reg_rm(void *d, struct wl_registry *r, uint32_t n) { (void)d; (void)r; (void)n; }
static const struct wl_registry_listener rl = {reg, reg_rm};

static void connect_and_bind(void) {
    dpy = wl_display_connect(NULL);
    if (!dpy) {
        fprintf(stderr, "shortcut-probe: cannot connect to %s\n", getenv("WAYLAND_DISPLAY"));
        exit(1);
    }
    wl_registry_add_listener(wl_display_get_registry(dpy), &rl, NULL);
    wl_display_roundtrip(dpy);
    wl_display_roundtrip(dpy);
}

// ================================================================================================ inhibit mode
static struct wl_surface *surf;
static struct xdg_surface *xsurf;
static struct zwp_keyboard_shortcuts_inhibitor_v1 *inhibitor;
static struct wl_keyboard *kbd;
static int win_w = 200, win_h = 120, cur_w, cur_h;
static bool configured;

// a solid-color shm buffer; the old one is destroyed right after the new one is attached
static struct wl_buffer *make_buffer(int w, int h) {
    int stride = w * 4;
    size_t size = (size_t)stride * (size_t)h;
    int fd = memfd_create("probe-shm", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, (off_t)size) < 0) exit(1);
    uint32_t *px = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (px == MAP_FAILED) exit(1);
    for (size_t i = 0; i < size / 4; i++) px[i] = 0xff3070c0;  // opaque blue, XRGB
    munmap(px, size);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)size);
    struct wl_buffer *b = wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_XRGB8888);
    wl_shm_pool_destroy(pool);
    close(fd);
    return b;
}

static struct wl_buffer *last_buf;
static void draw(void) {
    int w = win_w > 0 ? win_w : 200, h = win_h > 0 ? win_h : 120;
    if (w == cur_w && h == cur_h) {
        wl_surface_commit(surf);
        return;
    }
    struct wl_buffer *b = make_buffer(w, h);
    wl_surface_attach(surf, b, 0, 0);
    wl_surface_damage_buffer(surf, 0, 0, w, h);
    wl_surface_commit(surf);
    if (last_buf) wl_buffer_destroy(last_buf);
    last_buf = b;
    cur_w = w;
    cur_h = h;
}

static void wm_ping(void *d, struct xdg_wm_base *b, uint32_t serial) { (void)d; xdg_wm_base_pong(b, serial); }
static const struct xdg_wm_base_listener wml = {wm_ping};

static void request_inhibitor(void);
static void xs_configure(void *d, struct xdg_surface *s, uint32_t serial) {
    (void)d;
    xdg_surface_ack_configure(s, serial);
    bool first = !configured;
    configured = true;
    draw();
    if (first) {
        say("mapped");
        // Ask right away: Hyprland judges inhibition by which window has focus (ShortcutsInhibit.cpp
        // isInhibited), not by wl_keyboard enter, which a headless seat may never send.
        request_inhibitor();
    }
}
static const struct xdg_surface_listener xsl = {xs_configure};

static void tl_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *st) {
    (void)d; (void)t; (void)st;
    if (w > 0 && h > 0) {
        win_w = w;
        win_h = h;
    }
}
static void tl_close(void *d, struct xdg_toplevel *t) { (void)d; (void)t; quit = 1; }
static void tl_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) { (void)d; (void)t; (void)w; (void)h; }
static void tl_caps(void *d, struct xdg_toplevel *t, struct wl_array *c) { (void)d; (void)t; (void)c; }
static const struct xdg_toplevel_listener tll = {tl_configure, tl_close, tl_bounds, tl_caps};

static void in_active(void *d, struct zwp_keyboard_shortcuts_inhibitor_v1 *i) { (void)d; (void)i; say("inhibit active"); }
static void in_inactive(void *d, struct zwp_keyboard_shortcuts_inhibitor_v1 *i) { (void)d; (void)i; say("inhibit inactive"); }
static const struct zwp_keyboard_shortcuts_inhibitor_v1_listener inl = {in_active, in_inactive};

static void request_inhibitor(void) {
    if (inhibitor || !inhib_mgr || !seat || !surf) return;
    inhibitor = zwp_keyboard_shortcuts_inhibit_manager_v1_inhibit_shortcuts(inhib_mgr, surf, seat);
    zwp_keyboard_shortcuts_inhibitor_v1_add_listener(inhibitor, &inl, NULL);
    wl_display_flush(dpy);
}
static void kb_keymap(void *d, struct wl_keyboard *k, uint32_t f, int32_t fd, uint32_t sz) { (void)d; (void)k; (void)f; (void)sz; close(fd); }
static void kb_enter(void *d, struct wl_keyboard *k, uint32_t ser, struct wl_surface *s, struct wl_array *keys) {
    (void)d; (void)k; (void)ser; (void)keys;
    if (s != surf) return;
    say("focus");
    request_inhibitor();
}
static void kb_leave(void *d, struct wl_keyboard *k, uint32_t ser, struct wl_surface *s) { (void)d; (void)k; (void)ser; if (s == surf) say("unfocus"); }
static void kb_key(void *d, struct wl_keyboard *k, uint32_t ser, uint32_t t, uint32_t key, uint32_t st) {
    (void)d; (void)k; (void)ser; (void)t;
    char b[64];
    snprintf(b, sizeof b, "key %u %s", key, st ? "down" : "up");  // what actually reached this client
    say(b);
}
static void kb_mods(void *d, struct wl_keyboard *k, uint32_t ser, uint32_t a, uint32_t b, uint32_t c, uint32_t g) { (void)d; (void)k; (void)ser; (void)a; (void)b; (void)c; (void)g; }
static void kb_rate(void *d, struct wl_keyboard *k, int32_t r, int32_t del) { (void)d; (void)k; (void)r; (void)del; }
static const struct wl_keyboard_listener kbl = {kb_keymap, kb_enter, kb_leave, kb_key, kb_mods, kb_rate};

static void seat_caps(void *d, struct wl_seat *s, uint32_t caps) {
    (void)d;
    if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !kbd) {
        kbd = wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(kbd, &kbl, NULL);
    }
}
static void seat_name(void *d, struct wl_seat *s, const char *n) { (void)d; (void)s; (void)n; }
static const struct wl_seat_listener sl = {seat_caps, seat_name};

static void keymap_upload(void);
static struct zwp_virtual_keyboard_v1 *vkb;

static int run_inhibit(void) {
    if (!comp || !shm || !seat || !wm || !inhib_mgr) {
        fprintf(stderr, "shortcut-probe: compositor lacks a needed global (compositor/shm/seat/xdg_wm_base/shortcuts-inhibit)\n");
        return 1;
    }
    // A headless compositor has no keyboard, so its seat offers no keyboard capability and nothing could
    // ever take focus. Keep one (idle) virtual keyboard alive so the seat has one, as a real machine does.
    if (vkb_mgr) {
        vkb = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(vkb_mgr, seat);
        keymap_upload();
    }
    xdg_wm_base_add_listener(wm, &wml, NULL);
    wl_seat_add_listener(seat, &sl, NULL);
    surf = wl_compositor_create_surface(comp);
    xsurf = xdg_wm_base_get_xdg_surface(wm, surf);
    xdg_surface_add_listener(xsurf, &xsl, NULL);
    struct xdg_toplevel *top = xdg_surface_get_toplevel(xsurf);
    xdg_toplevel_add_listener(top, &tll, NULL);
    xdg_toplevel_set_title(top, "shortcut-probe");
    xdg_toplevel_set_app_id(top, "shortcut-probe");
    wl_surface_commit(surf);  // the compositor answers with the first configure

    // dispatch until SIGTERM; poll with a timeout so the signal flag is seen
    while (!quit) {
        while (wl_display_prepare_read(dpy) != 0) wl_display_dispatch_pending(dpy);
        wl_display_flush(dpy);
        struct pollfd pfd = {wl_display_get_fd(dpy), POLLIN, 0};
        int n = poll(&pfd, 1, 200);
        if (n > 0) wl_display_read_events(dpy);
        else wl_display_cancel_read(dpy);
        if (n < 0 && errno != EINTR) break;
        if (wl_display_dispatch_pending(dpy) < 0) break;
    }
    return 0;
}

// ================================================================================================ chord mode
static struct xkb_keymap *km;

static void keymap_upload(void) {
    struct xkb_context *ctx = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_rule_names names = {"evdev", "pc105", "us", "", ""};  // the defaults, spelled out
    km = xkb_keymap_new_from_names(ctx, &names, XKB_KEYMAP_COMPILE_NO_FLAGS);
    if (!km) {
        fprintf(stderr, "shortcut-probe: cannot compile a us keymap\n");
        exit(1);
    }
    char *s = xkb_keymap_get_as_string(km, XKB_KEYMAP_FORMAT_TEXT_V1);
    size_t len = strlen(s) + 1;
    int fd = memfd_create("probe-keymap", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, (off_t)len) < 0) exit(1);
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    memcpy(p, s, len);
    munmap(p, len);
    zwp_virtual_keyboard_v1_keymap(vkb, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)len);
    close(fd);
    free(s);
}

// mask of a named real modifier in THIS keymap (never hardcoded)
static uint32_t mod_mask(const char *xkb_name) {
    xkb_mod_index_t i = xkb_keymap_mod_get_index(km, xkb_name);
    if (i == XKB_MOD_INVALID) {
        fprintf(stderr, "shortcut-probe: keymap has no modifier %s\n", xkb_name);
        exit(1);
    }
    return 1u << i;
}

struct modinfo { const char *name, *alt, *xkb; uint32_t code; };
static const struct modinfo mods[] = {
    {"SUPER", "SUPER", "Mod4", KEY_LEFTMETA},
    {"CONTROL", "CTRL", "Control", KEY_LEFTCTRL},
    {"ALT", "ALT", "Mod1", KEY_LEFTALT},
    {"SHIFT", "SHIFT", "Shift", KEY_LEFTSHIFT},
};

static const struct modinfo *find_mod(const char *tok) {
    for (size_t i = 0; i < sizeof mods / sizeof *mods; i++)
        if (!strcasecmp(tok, mods[i].name) || !strcasecmp(tok, mods[i].alt)) return &mods[i];
    return NULL;
}

// evdev code of a key name, found by looking the keysym up in the keymap (level 0 = the unshifted symbol)
static bool find_key(const char *tok, uint32_t *evdev) {
    char name[32];
    snprintf(name, sizeof name, "%s", tok);
    if (name[1] == '\0') name[0] = (char)tolower((unsigned char)name[0]);  // "B" -> the keysym "b"
    xkb_keysym_t want = xkb_keysym_from_name(name, XKB_KEYSYM_CASE_INSENSITIVE);
    if (want == XKB_KEY_NoSymbol) return false;
    for (xkb_keycode_t k = xkb_keymap_min_keycode(km); k <= xkb_keymap_max_keycode(km); k++) {
        const xkb_keysym_t *syms;
        int n = xkb_keymap_key_get_syms_by_level(km, k, 0, 0, &syms);
        if (n > 0 && syms[0] == want) {
            *evdev = k - 8;  // xkb keycodes are evdev + 8
            return true;
        }
    }
    return false;
}

static void step(void) {
    wl_display_roundtrip(dpy);
    usleep(15000);
}

static int run_chord(const char *chord, int hold_ms) {
    if (!vkb_mgr || !seat) {
        fprintf(stderr, "shortcut-probe: compositor lacks virtual keyboard or seat\n");
        return 1;
    }
    vkb = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(vkb_mgr, seat);
    keymap_upload();

    // split "A+B+C" on '+': every token but the last is a modifier, the last is the key
    char buf[128];
    snprintf(buf, sizeof buf, "%s", chord);
    const struct modinfo *held[8];
    int nheld = 0;
    uint32_t key = 0;
    bool have_key = false;
    for (char *tok = strtok(buf, "+"); tok; tok = strtok(NULL, "+")) {
        const struct modinfo *m = find_mod(tok);
        if (m && nheld < 8) {
            held[nheld++] = m;
        } else if (!m) {
            if (have_key || !find_key(tok, &key)) {
                fprintf(stderr, "shortcut-probe: cannot use '%s' in the chord\n", tok);
                return 64;
            }
            have_key = true;
        }
    }
    if (!have_key) {
        fprintf(stderr, "shortcut-probe: the chord has no key\n");
        return 64;
    }

    uint32_t depressed = 0;
    for (int i = 0; i < nheld; i++) {  // modifier keys down, each followed by the state that includes it
        zwp_virtual_keyboard_v1_key(vkb, ms(), held[i]->code, WL_KEYBOARD_KEY_STATE_PRESSED);
        depressed |= mod_mask(held[i]->xkb);
        zwp_virtual_keyboard_v1_modifiers(vkb, depressed, 0, 0, 0);
        step();
    }
    zwp_virtual_keyboard_v1_key(vkb, ms(), key, WL_KEYBOARD_KEY_STATE_PRESSED);
    step();
    usleep((useconds_t)hold_ms * 1000);
    zwp_virtual_keyboard_v1_key(vkb, ms(), key, WL_KEYBOARD_KEY_STATE_RELEASED);
    step();
    for (int i = nheld - 1; i >= 0; i--) {  // modifiers up in reverse
        zwp_virtual_keyboard_v1_key(vkb, ms(), held[i]->code, WL_KEYBOARD_KEY_STATE_RELEASED);
        depressed &= ~mod_mask(held[i]->xkb);
        zwp_virtual_keyboard_v1_modifiers(vkb, depressed, 0, 0, 0);
        step();
    }
    wl_display_roundtrip(dpy);
    return 0;
}

// ================================================================================================ main
int main(int argc, char **argv) {
    const char *allow = getenv("SHORTCUT_PROBE_ALLOW");
    const char *wld = getenv("WAYLAND_DISPLAY");
    if (!allow || strcmp(allow, "1") || !wld || !*wld) {
        fprintf(stderr, "shortcut-probe: test tool; needs SHORTCUT_PROBE_ALLOW=1 and an explicit (nested) WAYLAND_DISPLAY\n");
        return 64;
    }
    // Never against a live session: `chord` would press real shortcuts (Bail!) on it. Only inside tools/testguard
    // (a sandbox is set), with a private runtime dir (never /run/user/...), and never on the bed's parent socket.
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (!getenv("HYPRBRO_TEST_SANDBOX") || !rt || !*rt || !strncmp(rt, "/run/user/", 10) ||
        strstr(wld, "parent-wayland") || (wld[0] == '/' && !strncmp(wld, "/run/user/", 10))) {
        fprintf(stderr, "shortcut-probe: refusing: not inside a tools/testguard bed with a private runtime dir\n");
        return 64;
    }
    if (argc < 2) {
        fprintf(stderr, "usage: shortcut-probe inhibit | chord CHORD [--hold MS]\n");
        return 64;
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    struct sigaction sa = {.sa_handler = on_term};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    if (!strcmp(argv[1], "inhibit")) {
        connect_and_bind();
        return run_inhibit();
    }
    if (!strcmp(argv[1], "chord") && argc >= 3) {
        int hold = 30;
        if (argc >= 5 && !strcmp(argv[3], "--hold")) hold = atoi(argv[4]);
        connect_and_bind();
        return run_chord(argv[2], hold);
    }
    fprintf(stderr, "usage: shortcut-probe inhibit | chord CHORD [--hold MS]\n");
    return 64;
}
