// wl.c - one full-size layer over everything. The peek hands over small and large pictures once; Halfpipe scales, blurs and fades
// them, so opening costs this process nothing per frame.
// SPDX-License-Identifier: MIT
#include "peek.h"

#include "alpha-modifier-v1-client-protocol.h"
#include "cursor-shape-v1-client-protocol.h"
#include "fractional-scale-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon.h>
#include <xkbcommon/xkbcommon-keysyms.h>

struct screen S = {.scale = 1, .px = -1, .py = -1};
static struct wl_display *dpy;
static struct wl_compositor *comp;
static struct wl_subcompositor *subs;
static struct wl_shm *shm;
static struct wl_seat *seat;
static struct zwlr_layer_shell_v1 *shell;
static struct zwlr_layer_surface_v1 *layer;
static struct wp_viewporter *porter;
static struct wp_fractional_scale_manager_v1 *fracs;
static struct wp_fractional_scale_v1 *frac;
static struct wp_cursor_shape_manager_v1 *shapes;
static struct wp_cursor_shape_device_v1 *shape;
static struct wp_alpha_modifier_v1 *fades;
static struct wl_pointer *pointer;
static struct wl_keyboard *keyboard;
static uint32_t pointer_serial;
static struct xkb_context *xc;
static struct xkb_state *xs;
static int again_rate = 25, again_delay = 600;
static uint32_t again_code, again_sym;
static double again_at;

// ------------------------------------------------------------------------------------------ keys and pointer
static uint32_t mods(void) {
    static const char *n[] = {XKB_MOD_NAME_CTRL, XKB_MOD_NAME_SHIFT, XKB_MOD_NAME_ALT, XKB_MOD_NAME_LOGO};
    uint32_t m = 0;
    for (int i = 0; xs && i < 4; i++)
        if (xkb_state_mod_name_is_active(xs, n[i], XKB_STATE_MODS_EFFECTIVE) > 0) m |= 1u << i;
    return m;
}
static void k_keymap(void *d, struct wl_keyboard *k, uint32_t fmt, int32_t fd, uint32_t size) {
    char *m = fmt == WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 ? mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0) : MAP_FAILED;
    close(fd);
    if (m == MAP_FAILED) return;
    if (!xc) xc = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_keymap *km = xkb_keymap_new_from_buffer(xc, m, strnlen(m, size), XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
    munmap(m, size);
    if (!km) return;
    if (xs) xkb_state_unref(xs);
    xs = xkb_state_new(km);
    xkb_keymap_unref(km);
}
static void k_enter(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {
    uint32_t *c;
    wl_array_for_each(c, keys) if (S.held) S.held(*c);
}
static void k_leave(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) { again_code = 0; }
static void k_key(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t t, uint32_t code, uint32_t state) {
    bool down = state != WL_KEYBOARD_KEY_STATE_RELEASED;
    uint32_t sym = xs ? xkb_state_key_get_one_sym(xs, code + 8) : code == 1 ? XKB_KEY_Escape : code == 57 ? XKB_KEY_space : 0;
    if (down) again_code = code, again_sym = sym, again_at = bro_now() + again_delay / 1000.0;
    else if (code == again_code) again_code = 0;
    if (S.key) S.key(sym, mods(), down ? K_DOWN : K_UP);
}
static void k_mods(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t dep, uint32_t lat, uint32_t lock, uint32_t group) {
    if (xs) xkb_state_update_mask(xs, dep, lat, lock, 0, 0, group);
}
static void k_repeat(void *d, struct wl_keyboard *k, int32_t rate, int32_t delay) { again_rate = rate, again_delay = delay; }
static const struct wl_keyboard_listener on_keys = {k_keymap, k_enter, k_leave, k_key, k_mods, k_repeat};
double wl_again_in(void) { return again_code && again_rate > 0 ? fmax(0, again_at - bro_now()) : -1; }
void wl_again(void) {
    if (!again_code || again_rate <= 0 || bro_now() < again_at) return;
    again_at = bro_now() + 1.0 / again_rate;
    if (S.key) S.key(again_sym, mods(), K_AGAIN);
}

static void hand_now(void) {
    if (shape) wp_cursor_shape_device_v1_set_shape(shape, pointer_serial, S.hand ? WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_POINTER : WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
}
void wl_hand(bool hand) {
    if (hand == S.hand) return;
    S.hand = hand;
    hand_now();
}
static void p_enter(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
    pointer_serial = serial;
    S.px = wl_fixed_to_double(x), S.py = wl_fixed_to_double(y);
    hand_now();
    if (S.point) S.point(0, 0);
}
static void p_leave(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) {
    S.px = S.py = -1;
    if (S.point) S.point(3, 0);
}
static void p_motion(void *d, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y) {
    S.px = wl_fixed_to_double(x), S.py = wl_fixed_to_double(y);
    if (S.point) S.point(0, 0);
}
static void p_button(void *d, struct wl_pointer *p, uint32_t serial, uint32_t t, uint32_t b, uint32_t st) {
    if (st == WL_POINTER_BUTTON_STATE_PRESSED && S.point) S.point(1, b);
}
static void p_axis(void *d, struct wl_pointer *p, uint32_t t, uint32_t axis, wl_fixed_t v) {
    if (axis == WL_POINTER_AXIS_VERTICAL_SCROLL && S.point) S.point(2, wl_fixed_to_double(v));
}
static void p_none(void *d, struct wl_pointer *p) {}
static void p_source(void *d, struct wl_pointer *p, uint32_t s) {}
static void p_stop(void *d, struct wl_pointer *p, uint32_t t, uint32_t a) {}
static void p_step(void *d, struct wl_pointer *p, uint32_t a, int32_t v) {}
static const struct wl_pointer_listener on_pointer = {p_enter, p_leave, p_motion, p_button, p_axis, p_none, p_source, p_stop, p_step};

static void seat_has(void *d, struct wl_seat *s, uint32_t caps) {
    if ((caps & WL_SEAT_CAPABILITY_POINTER) && !pointer) {
        pointer = wl_seat_get_pointer(s);
        wl_pointer_add_listener(pointer, &on_pointer, NULL);
        if (shapes) shape = wp_cursor_shape_manager_v1_get_pointer(shapes, pointer);
    }
    if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !keyboard) {
        keyboard = wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(keyboard, &on_keys, NULL);
    }
}
static void seat_name(void *d, struct wl_seat *s, const char *n) {}
static const struct wl_seat_listener on_seat = {seat_has, seat_name};

// ------------------------------------------------------------------------------------------ the layer
static void reg_add(void *d, struct wl_registry *r, uint32_t name, const char *i, uint32_t ver) {
#define GET(var, iface, most) else if (!strcmp(i, iface##_interface.name)) var = wl_registry_bind(r, name, &iface##_interface, ver < (most) ? ver : (most))
    if (0) {}
    GET(comp, wl_compositor, 4);
    GET(subs, wl_subcompositor, 1);
    GET(shm, wl_shm, 1);
    GET(shell, zwlr_layer_shell_v1, 4);
    GET(porter, wp_viewporter, 1);
    GET(fracs, wp_fractional_scale_manager_v1, 1);
    GET(shapes, wp_cursor_shape_manager_v1, 1);
    GET(fades, wp_alpha_modifier_v1, 1);
    else if (!strcmp(i, "wl_seat") && !seat) seat = wl_registry_bind(r, name, &wl_seat_interface, ver < 5 ? ver : 5);
#undef GET
}
static void reg_del(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener on_reg = {reg_add, reg_del};
static void l_configure(void *d, struct zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    zwlr_layer_surface_v1_ack_configure(l, serial);
    S.lw = (int)w, S.lh = (int)h;
    S.ready = true;
}
static void l_closed(void *d, struct zwlr_layer_surface_v1 *l) { S.gone = true; }
static const struct zwlr_layer_surface_v1_listener on_layer = {l_configure, l_closed};
static void f_scale(void *d, struct wp_fractional_scale_v1 *f, uint32_t s) {
    if (s) S.scale = s / 120.0;
}
static const struct wp_fractional_scale_v1_listener on_frac = {f_scale};

static void sheet_make(struct sheet *s, struct wl_surface *under) {
    s->surf = wl_compositor_create_surface(comp);
    if (under) {
        s->sub = wl_subcompositor_get_subsurface(subs, s->surf, under);      // moves and changes land together with the layer's own commit
        struct wl_region *none = wl_compositor_create_region(comp);
        wl_surface_set_input_region(s->surf, none);
        wl_region_destroy(none);
    }
    s->vp = wp_viewporter_get_viewport(porter, s->surf);
    if (fades) s->alpha = wp_alpha_modifier_v1_get_surface(fades, s->surf);
    s->a = 1;
}
bool wl_open(void) {
    dpy = wl_display_connect(NULL);
    if (!dpy) return false;
    struct wl_registry *r = wl_display_get_registry(dpy);
    wl_registry_add_listener(r, &on_reg, NULL);
    if (wl_display_roundtrip(dpy) < 0 || !comp || !subs || !shm || !shell || !porter) return false;
    if (seat) wl_seat_add_listener(seat, &on_seat, NULL);
    sheet_make(&S.scrim, NULL);
    sheet_make(&S.glass, S.scrim.surf);
    sheet_make(&S.pic[0], S.scrim.surf);
    sheet_make(&S.pic[1], S.scrim.surf);
    if (fracs) {
        frac = wp_fractional_scale_manager_v1_get_fractional_scale(fracs, S.scrim.surf);
        wp_fractional_scale_v1_add_listener(frac, &on_frac, NULL);
    }
    layer = zwlr_layer_shell_v1_get_layer_surface(shell, S.scrim.surf, NULL, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "hyprbro-peek");
    zwlr_layer_surface_v1_add_listener(layer, &on_layer, NULL);
    zwlr_layer_surface_v1_set_anchor(layer, 15);
    zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(layer, ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_EXCLUSIVE);
    wl_surface_commit(S.scrim.surf);
    wl_display_flush(dpy);
    return true;
}
int wl_file(void) { return dpy ? wl_display_get_fd(dpy) : -1; }
void wl_flush(void) {
    if (dpy && wl_display_flush(dpy) < 0 && errno != EAGAIN) S.gone = true;
}
// Call with ready=false before waiting on wl_file(), then with what poll said.
bool wl_pump(bool ready) {
    if (!dpy) return true;
    if (ready) {
        if (wl_display_dispatch(dpy) < 0) S.gone = true;
    } else {
        if (wl_display_dispatch_pending(dpy) < 0) S.gone = true;
        wl_flush();
    }
    return !S.gone;
}

// ------------------------------------------------------------------------------------------ pictures
static void own_free_again(void *d, struct wl_buffer *b) { ((struct own *)d)->busy = false; }
static const struct wl_buffer_listener on_own = {own_free_again};
bool own_make(struct own *o, int w, int h) {
    own_free(o);
    o->w = w, o->h = h;
    o->size = (size_t)w * h * 4;
    o->fd = memfd_create("peek-glass", MFD_CLOEXEC);
    if (o->fd < 0 || ftruncate(o->fd, (off_t)o->size) < 0) return false;
    o->px = mmap(NULL, o->size, PROT_READ | PROT_WRITE, MAP_SHARED, o->fd, 0);
    if (o->px == MAP_FAILED) {
        o->px = NULL;
        return false;
    }
    if (shm) {
        struct wl_shm_pool *p = wl_shm_create_pool(shm, o->fd, (int32_t)o->size);
        o->wb = wl_shm_pool_create_buffer(p, 0, w, h, w * 4, WL_SHM_FORMAT_ARGB8888);
        wl_shm_pool_destroy(p);
        wl_buffer_add_listener(o->wb, &on_own, o);
    } else o->wb = o->px;
    return true;
}
static void buffer_gone(struct wl_buffer *b) {
    struct sheet *all[] = {&S.scrim, &S.glass, &S.pic[0], &S.pic[1]};
    for (int i = 0; i < 4; i++)
        if (all[i]->up == b) all[i]->lost = true;
    wl_buffer_destroy(b);
}
void own_free(struct own *o) {
    if (o->wb && shm) buffer_gone(o->wb);
    if (o->px) munmap(o->px, o->size);
    if (o->px || o->wb) close(o->fd);
    memset(o, 0, sizeof *o);
}
void *view_buffer(struct view *v) {
    int i = v->slot;
    if (i < 0) return NULL;
    if (!shm) return v->px + (size_t)i * SLOT_BYTES;
    if (!v->pool) v->pool = wl_shm_create_pool(shm, v->mem, (int32_t)(SLOT_BYTES * SLOTS));
    if (!v->bufs[i] || v->bw[i] != v->w || v->bh[i] != v->h) {
        if (v->bufs[i]) buffer_gone(v->bufs[i]);
        v->bufs[i] = wl_shm_pool_create_buffer(v->pool, (int32_t)((size_t)i * SLOT_BYTES), v->w, v->h, v->w * 4, WL_SHM_FORMAT_XRGB8888);
        v->bw[i] = v->w, v->bh[i] = v->h;
    }
    return v->bufs[i];
}
void view_forget(struct view *v) {
    if (!shm) return;
    for (int i = 0; i < SLOTS; i++)
        if (v->bufs[i]) buffer_gone(v->bufs[i]);
    if (v->pool) wl_shm_pool_destroy(v->pool);
}

// Without a buffer it keeps the one it has. True when the desktop has the buffer again, until it hands it back.
bool sheet_put(struct sheet *s, void *buffer, int bw, int bh, struct rect at, double alpha, bool changed, const struct rect *damage) {
    if (buffer) changed |= buffer != s->up || s->lost;
    else buffer = (void *)s->up;
    if (changed) s->lost = false;
    if (s->lost) at = s->at;
    s->up = buffer;
    s->bw = bw, s->bh = bh;
    int x = (int)lround(at.x), y = (int)lround(at.y), w = (int)fmax(1, lround(at.x + at.w) - x), h = (int)fmax(1, lround(at.y + at.h) - y);
    at = (struct rect){x, y, w, h};
    // Halfpipe takes a new size only along with a buffer. The same one again, with nothing damaged, copies nothing.
    bool sent = dpy && (changed || w != s->at.w || h != s->at.h);
    if (dpy) {
        if (sent) wl_surface_attach(s->surf, buffer, 0, 0);
        if (changed) {
            if (damage) wl_surface_damage_buffer(s->surf, (int)damage->x, (int)damage->y, (int)damage->w, (int)damage->h);
            else wl_surface_damage_buffer(s->surf, 0, 0, bw, bh);
        }
        if (s->sub) wl_subsurface_set_position(s->sub, x, y);
        wp_viewport_set_destination(s->vp, w, h);
        if (s->alpha) wp_alpha_modifier_surface_v1_set_multiplier(s->alpha, (uint32_t)(fmin(fmax(alpha, 0), 1) * UINT32_MAX));
        if (s->sub) wl_surface_commit(s->surf);
    }
    s->at = at;
    s->a = alpha;
    return sent;
}
void sheet_off(struct sheet *s) {
    if (!s->up) return;
    s->up = NULL;
    if (!dpy) return;
    wl_surface_attach(s->surf, NULL, 0, 0);
    wl_surface_commit(s->surf);
}
static void seen(void *d, struct wl_callback *c, uint32_t t) {
    S.frame_due = false;
    wl_callback_destroy(c);
}
static const struct wl_callback_listener on_seen = {seen};
void wl_present(void) {
    if (!dpy) return;
    wl_callback_add_listener(wl_surface_frame(S.scrim.surf), &on_seen, NULL);
    S.frame_due = true;
    wl_surface_commit(S.scrim.surf);
    wl_flush();
}
void wl_shut(void) {
    if (!dpy) return;
    zwlr_layer_surface_v1_destroy(layer);
    wl_surface_destroy(S.scrim.surf);
    wl_display_flush(dpy);
    wl_display_disconnect(dpy);
    dpy = NULL;
    shm = NULL;
}
