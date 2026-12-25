// wl.c - wayland connection, outputs, layer-shell / xdg surfaces, EGL, input, screencopy, DPMS.
// SPDX-License-Identifier: MIT
#include "bro.h"
#include "../../../core/lib/offscreen_egl.h"

#include "cursor-shape-v1-client-protocol.h"
#include "ext-idle-notify-v1-client-protocol.h"
#include "fractional-scale-v1-client-protocol.h"
#include "hyprland-lock-notify-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"
#include "wlr-output-power-management-unstable-v1-client-protocol.h"
#include "wlr-screencopy-unstable-v1-client-protocol.h"
#include "xdg-shell-client-protocol.h"

#include <errno.h>
#include <fcntl.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-egl.h>
#include <xkbcommon/xkbcommon.h>

// ------------------------------------------------------------------------------------------ outputs
static void o_geometry(void *d, struct wl_output *w, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sp,
                       const char *mk, const char *md, int32_t tr) {
    ((struct bro_out *)d)->transform = tr;
}
static void o_mode(void *d, struct wl_output *w, uint32_t f, int32_t wd, int32_t h, int32_t r) {
    struct bro_out *o = d;
    if (f & WL_OUTPUT_MODE_CURRENT) {
        o->mode_w = wd;
        o->mode_h = h;
    }
}
static void o_done(void *d, struct wl_output *w) { ((struct bro_out *)d)->done = true; }
static void o_scale(void *d, struct wl_output *w, int32_t s) {
    struct bro_out *o = d;
    o->scale = s > 0 ? s : 1;
    if (!o->frac) o->pscale = o->scale;
}
static void o_name(void *d, struct wl_output *w, const char *n) { snprintf(((struct bro_out *)d)->name, 64, "%s", n); }
static void o_desc(void *d, struct wl_output *w, const char *n) {}
static const struct wl_output_listener output_listener = {o_geometry, o_mode, o_done, o_scale, o_name, o_desc};

// ------------------------------------------------------------------------------------------ input
static struct bro_out *out_for_surface(struct bro_app *a, struct wl_surface *s) {
    for (int i = 0; i < a->nouts; i++)
        if (a->outs[i].surf == s) return &a->outs[i];
    return NULL;
}

static void p_enter(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
    struct bro_app *a = data;
    a->pointer_serial = serial;
    a->ptr_out = out_for_surface(a, s);
    if (a->hide_cursor) wl_pointer_set_cursor(p, serial, NULL, 0, 0);
    else if (a->cursor_dev) wp_cursor_shape_device_v1_set_shape(a->cursor_dev, serial, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
    if (a->in.pointer)
        a->in.pointer(a, BRO_PTR_ENTER, a->ptr_out, wl_fixed_to_double(x), wl_fixed_to_double(y), 0, false, a->in.ud);
}
static void p_leave(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) {
    struct bro_app *a = data;
    if (a->in.pointer) a->in.pointer(a, BRO_PTR_LEAVE, a->ptr_out, 0, 0, 0, false, a->in.ud);
    a->ptr_out = NULL;
}
static void p_motion(void *data, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y) {
    struct bro_app *a = data;
    if (a->in.pointer)
        a->in.pointer(a, BRO_PTR_MOTION, a->ptr_out, wl_fixed_to_double(x), wl_fixed_to_double(y), 0, false, a->in.ud);
}
static void p_button(void *data, struct wl_pointer *p, uint32_t serial, uint32_t t, uint32_t button, uint32_t state) {
    struct bro_app *a = data;
    if (a->in.any && state == WL_POINTER_BUTTON_STATE_PRESSED) a->in.any(a, "button", a->in.ud);
    if (a->in.pointer)
        a->in.pointer(a, BRO_PTR_BUTTON, a->ptr_out, 0, 0, button, state == WL_POINTER_BUTTON_STATE_PRESSED, a->in.ud);
}
static void p_axis(void *data, struct wl_pointer *p, uint32_t t, uint32_t axis, wl_fixed_t v) {
    struct bro_app *a = data;
    if (a->in.any) a->in.any(a, "axis", a->in.ud);
    if (a->in.pointer) a->in.pointer(a, BRO_PTR_AXIS, a->ptr_out, axis, wl_fixed_to_double(v), 0, false, a->in.ud);
}
static void p_frame(void *d, struct wl_pointer *p) {}
static void p_axis_source(void *d, struct wl_pointer *p, uint32_t s) {}
static void p_axis_stop(void *d, struct wl_pointer *p, uint32_t t, uint32_t a) {}
static void p_axis_discrete(void *d, struct wl_pointer *p, uint32_t a, int32_t v) {}
static void p_axis_value120(void *d, struct wl_pointer *p, uint32_t a, int32_t v) {}
static void p_axis_rel(void *d, struct wl_pointer *p, uint32_t a, uint32_t dir) {}
static const struct wl_pointer_listener pointer_listener = {p_enter,       p_leave,     p_motion,        p_button,
                                                            p_axis,        p_frame,     p_axis_source,   p_axis_stop,
                                                            p_axis_discrete, p_axis_value120, p_axis_rel};

static void k_keymap(void *data, struct wl_keyboard *k, uint32_t fmt, int32_t fd, uint32_t size) {
    struct bro_app *a = data;
    if (fmt != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1) {
        close(fd);
        return;
    }
    char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (map == MAP_FAILED) return;
    if (!a->xkb) a->xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_keymap *km = xkb_keymap_new_from_string(a->xkb, map, XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
    munmap(map, size);
    if (!km) return;
    if (a->xkb_state) xkb_state_unref(a->xkb_state);
    if (a->keymap) xkb_keymap_unref(a->keymap);
    a->keymap = km;
    a->xkb_state = xkb_state_new(km);
}
static void k_enter(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {}
static void k_leave(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) {}
static void k_key(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t t, uint32_t key, uint32_t state) {
    struct bro_app *a = data;
    bool pressed = state == WL_KEYBOARD_KEY_STATE_PRESSED;
    if (pressed && a->in.any) a->in.any(a, "key", a->in.ud);
    if (!a->in.key) return;
    uint32_t sym = 0, cp = 0, mods = 0;
    if (a->xkb_state) {
        sym = xkb_state_key_get_one_sym(a->xkb_state, key + 8);
        cp = xkb_state_key_get_utf32(a->xkb_state, key + 8);
        if (xkb_state_mod_name_is_active(a->xkb_state, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE) > 0) mods |= 1;
        if (xkb_state_mod_name_is_active(a->xkb_state, XKB_MOD_NAME_SHIFT, XKB_STATE_MODS_EFFECTIVE) > 0) mods |= 2;
        if (xkb_state_mod_name_is_active(a->xkb_state, XKB_MOD_NAME_ALT, XKB_STATE_MODS_EFFECTIVE) > 0) mods |= 4;
        if (xkb_state_mod_name_is_active(a->xkb_state, XKB_MOD_NAME_LOGO, XKB_STATE_MODS_EFFECTIVE) > 0) mods |= 8;
    }
    a->in.key(a, sym, cp, pressed, mods, a->in.ud);
}
static void k_mods(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t dep, uint32_t lat, uint32_t lock,
                   uint32_t group) {
    struct bro_app *a = data;
    if (a->xkb_state) xkb_state_update_mask(a->xkb_state, dep, lat, lock, 0, 0, group);
}
static void k_repeat(void *d, struct wl_keyboard *k, int32_t rate, int32_t delay) {}
static const struct wl_keyboard_listener keyboard_listener = {k_keymap, k_enter, k_leave, k_key, k_mods, k_repeat};

static void seat_caps(void *data, struct wl_seat *s, uint32_t caps) {
    struct bro_app *a = data;
    if (!a->want_input) return;
    if ((caps & WL_SEAT_CAPABILITY_POINTER) && !a->pointer) {
        a->pointer = wl_seat_get_pointer(s);
        wl_pointer_add_listener(a->pointer, &pointer_listener, a);
        if (a->cursor_shape) a->cursor_dev = wp_cursor_shape_manager_v1_get_pointer(a->cursor_shape, a->pointer);
    }
    if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !a->keyboard) {
        a->keyboard = wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(a->keyboard, &keyboard_listener, a);
    }
}
static void seat_name(void *d, struct wl_seat *s, const char *n) {}
static const struct wl_seat_listener seat_listener = {seat_caps, seat_name};

// ------------------------------------------------------------------------------------------ registry
static void reg_global(void *data, struct wl_registry *r, uint32_t name, const char *iface, uint32_t ver) {
    struct bro_app *a = data;
#define IS(x) (!strcmp(iface, x##_interface.name))
#define MIN(x, y) ((x) < (y) ? (x) : (y))
    if (IS(wl_compositor)) a->comp = wl_registry_bind(r, name, &wl_compositor_interface, MIN(ver, 4));
    else if (IS(wl_shm)) a->shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (IS(wl_seat) && !a->seat) {
        a->seat = wl_registry_bind(r, name, &wl_seat_interface, MIN(ver, 5));
        wl_seat_add_listener(a->seat, &seat_listener, a);
    } else if (IS(zwlr_layer_shell_v1)) a->layer_shell = wl_registry_bind(r, name, &zwlr_layer_shell_v1_interface, MIN(ver, 4));
    else if (IS(zwlr_screencopy_manager_v1))
        a->screencopy = wl_registry_bind(r, name, &zwlr_screencopy_manager_v1_interface, MIN(ver, 3));
    else if (IS(ext_idle_notifier_v1)) {
        a->idle_version = MIN(ver, 2);
        a->idle = wl_registry_bind(r, name, &ext_idle_notifier_v1_interface, a->idle_version);
    } else if (IS(hyprland_lock_notifier_v1))
        a->lock_notifier = wl_registry_bind(r, name, &hyprland_lock_notifier_v1_interface, 1);
    else if (IS(zwlr_output_power_manager_v1))
        a->opower = wl_registry_bind(r, name, &zwlr_output_power_manager_v1_interface, 1);
    else if (IS(wp_viewporter)) a->viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
    else if (IS(wp_fractional_scale_manager_v1))
        a->fracmgr = wl_registry_bind(r, name, &wp_fractional_scale_manager_v1_interface, 1);
    else if (IS(wp_cursor_shape_manager_v1)) a->cursor_shape = wl_registry_bind(r, name, &wp_cursor_shape_manager_v1_interface, 1);
    else if (IS(xdg_wm_base)) a->wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
    else if (IS(wl_output)) {
        int slot = a->nouts;
        if (a->reuse_outputs) {
            for (int i = 0; i < a->nouts; i++)
                if (a->outs[i].closed) { slot = i; break; }
        }
        if (slot == BRO_MAX_OUT) return;
        struct bro_out *o = &a->outs[slot];
        if (slot == a->nouts) a->nouts++;
        else {
            if (o->power) zwlr_output_power_v1_destroy(o->power);
            wl_output_release(o->wo);
        }
        memset(o, 0, sizeof *o);
        o->app = a;
        o->index = slot;
        o->gname = name;
        o->scale = 1;
        o->pscale = 1;
        o->rscale = 1;
        o->power_mode = -1;
        o->wo = wl_registry_bind(r, name, &wl_output_interface, MIN(ver, 4));
        wl_output_add_listener(o->wo, &output_listener, o);
    }
#undef IS
#undef MIN
}
static void reg_remove(void *data, struct wl_registry *r, uint32_t name) {
    struct bro_app *a = data;
    for (int i = 0; i < a->nouts; i++)
        if (a->outs[i].gname == name) a->outs[i].closed = true;
}
static const struct wl_registry_listener reg_listener = {reg_global, reg_remove};

static void wm_ping(void *d, struct xdg_wm_base *wm, uint32_t serial) { xdg_wm_base_pong(wm, serial); }
static const struct xdg_wm_base_listener wm_listener = {wm_ping};

bool bro_wl_connect(struct bro_app *a, bool want_input) {
    a->want_input = want_input;
    a->dpy = wl_display_connect(NULL);
    if (!a->dpy) return false;
    a->reg = wl_display_get_registry(a->dpy);
    wl_registry_add_listener(a->reg, &reg_listener, a);
    wl_display_roundtrip(a->dpy);
    if (a->wm) xdg_wm_base_add_listener(a->wm, &wm_listener, a);
    wl_display_roundtrip(a->dpy);   // output + seat events
    return true;
}

void bro_wl_disconnect(struct bro_app *a) {
    if (!a->dpy) return;
    for (int i = 0; i < a->nouts; i++) {
        bro_surface_destroy(a, &a->outs[i]);
        bro_capture_free(&a->outs[i].cap);
        if (a->outs[i].power) zwlr_output_power_v1_destroy(a->outs[i].power);
        if (a->outs[i].wo) wl_output_release(a->outs[i].wo);
    }
    wl_display_flush(a->dpy);
    wl_display_disconnect(a->dpy);
    a->dpy = NULL;
}

int bro_wl_dispatch_timeout(struct bro_app *a, int ms) {
    while (wl_display_prepare_read(a->dpy) != 0)
        if (wl_display_dispatch_pending(a->dpy) < 0) return -1;
    if (wl_display_flush(a->dpy) < 0 && errno != EAGAIN) {
        wl_display_cancel_read(a->dpy);
        return -1;
    }
    struct pollfd pfd[2] = {{.fd = wl_display_get_fd(a->dpy), .events = POLLIN}, {.fd = STDIN_FILENO, .events = POLLIN}};
    poll(pfd, a->follow ? 2 : 1, ms);
    if (pfd[0].revents) {
        if (wl_display_read_events(a->dpy) < 0) return -1;
    } else
        wl_display_cancel_read(a->dpy);
    return wl_display_dispatch_pending(a->dpy);
}

// ------------------------------------------------------------------------------------------ EGL
bool bro_egl_init(struct bro_app *a, bool surfaceless) {
    a->surfaceless = surfaceless;
    PFNEGLGETPLATFORMDISPLAYEXTPROC gpd = (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (surfaceless) {
        a->edpy = bros_offscreen_display();
        if (a->edpy == EGL_NO_DISPLAY) return false;
    } else {
        a->edpy = gpd ? gpd(EGL_PLATFORM_WAYLAND_KHR, a->dpy, NULL) : eglGetDisplay((EGLNativeDisplayType)a->dpy);
        if (a->edpy == EGL_NO_DISPLAY || !eglInitialize(a->edpy, NULL, NULL)) return false;
    }
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint attrs[] = {EGL_SURFACE_TYPE, surfaceless ? EGL_PBUFFER_BIT : EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE,
                            EGL_OPENGL_ES3_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
    EGLint n = 0;
    if (!eglChooseConfig(a->edpy, attrs, &a->ecfg, 1, &n) || n < 1) {
        const EGLint any[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};
        if (!eglChooseConfig(a->edpy, any, &a->ecfg, 1, &n) || n < 1) return false;
    }
    const EGLint cattrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE};
    a->ectx = eglCreateContext(a->edpy, a->ecfg, EGL_NO_CONTEXT, cattrs);
    if (a->ectx == EGL_NO_CONTEXT) return false;
    if (surfaceless) return eglMakeCurrent(a->edpy, EGL_NO_SURFACE, EGL_NO_SURFACE, a->ectx);
    return true;
}

void bro_egl_fini(struct bro_app *a) {
    if (a->edpy == EGL_NO_DISPLAY || !a->edpy) return;
    eglMakeCurrent(a->edpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    if (a->ectx) eglDestroyContext(a->edpy, a->ectx);
    eglTerminate(a->edpy);
    a->edpy = NULL;
}

// ------------------------------------------------------------------------------------------ surfaces
static void layer_configure(void *data, struct zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    struct bro_out *o = data;
    zwlr_layer_surface_v1_ack_configure(l, serial);
    o->lw = (int)w;
    o->lh = (int)h;
    o->configured = true;
}
static void layer_closed(void *data, struct zwlr_layer_surface_v1 *l) { ((struct bro_out *)data)->closed = true; }
static const struct zwlr_layer_surface_v1_listener layer_listener = {layer_configure, layer_closed};

static void frac_pref(void *data, struct wp_fractional_scale_v1 *f, uint32_t scale120) {
    struct bro_out *o = data;
    if (scale120 > 0) o->pscale = scale120 / 120.0;
}
static const struct wp_fractional_scale_v1_listener frac_listener = {frac_pref};

static void surface_common(struct bro_app *a, struct bro_out *o, bool input) {
    o->surf = wl_compositor_create_surface(a->comp);
    if (!input) {
        struct wl_region *empty = wl_compositor_create_region(a->comp);
        wl_surface_set_input_region(o->surf, empty);
        wl_region_destroy(empty);
    }
    if (a->viewporter) o->vp = wp_viewporter_get_viewport(a->viewporter, o->surf);
    if (a->fracmgr) {
        o->frac = wp_fractional_scale_manager_v1_get_fractional_scale(a->fracmgr, o->surf);
        wp_fractional_scale_v1_add_listener(o->frac, &frac_listener, o);
    }
    if (!o->pscale) o->pscale = o->scale > 0 ? o->scale : 1;
}

bool bro_layer_create(struct bro_app *a, struct bro_out *o, const char *ns, int layer, enum bro_layer_kbd kbd, bool input) {
    if (!a->layer_shell || !a->comp) return false;
    surface_common(a, o, input);
    o->layer = zwlr_layer_shell_v1_get_layer_surface(a->layer_shell, o->surf, o->wo, (uint32_t)layer, ns);
    zwlr_layer_surface_v1_add_listener(o->layer, &layer_listener, o);
    zwlr_layer_surface_v1_set_anchor(o->layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM |
                                                   ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT | ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_size(o->layer, 0, 0);
    zwlr_layer_surface_v1_set_exclusive_zone(o->layer, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(o->layer, (uint32_t)kbd);
    wl_surface_commit(o->surf);
    return true;
}

static void xs_configure(void *data, struct xdg_surface *s, uint32_t serial) {
    struct bro_out *o = data;
    xdg_surface_ack_configure(s, serial);
    o->configured = true;
}
static const struct xdg_surface_listener xs_listener = {xs_configure};
static void tl_configure(void *data, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *st) {
    struct bro_out *o = data;
    if (w > 0 && h > 0) {
        o->lw = w;
        o->lh = h;
    }
}
static void tl_close(void *data, struct xdg_toplevel *t) { ((struct bro_out *)data)->closed = true; }
static void tl_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) {}
static void tl_caps(void *d, struct xdg_toplevel *t, struct wl_array *c) {}
static const struct xdg_toplevel_listener tl_listener = {tl_configure, tl_close, tl_bounds, tl_caps};

bool bro_toplevel_create(struct bro_app *a, struct bro_out *o, const char *title, const char *app_id, int w, int h) {
    if (!a->wm || !a->comp) return false;
    surface_common(a, o, true);
    o->lw = w;
    o->lh = h;
    o->xsurf = xdg_wm_base_get_xdg_surface(a->wm, o->surf);
    xdg_surface_add_listener(o->xsurf, &xs_listener, o);
    o->toplevel = xdg_surface_get_toplevel(o->xsurf);
    xdg_toplevel_add_listener(o->toplevel, &tl_listener, o);
    xdg_toplevel_set_title(o->toplevel, title);
    xdg_toplevel_set_app_id(o->toplevel, app_id);
    wl_surface_commit(o->surf);
    return true;
}

void bro_surface_destroy(struct bro_app *a, struct bro_out *o) {
    if (o->es && a->edpy) {
        eglMakeCurrent(a->edpy, EGL_NO_SURFACE, EGL_NO_SURFACE, a->surfaceless ? a->ectx : EGL_NO_CONTEXT);
        eglDestroySurface(a->edpy, o->es);
    }
    o->es = NULL;
    if (o->ew) wl_egl_window_destroy(o->ew);
    o->ew = NULL;
    if (o->vp) wp_viewport_destroy(o->vp);
    o->vp = NULL;
    if (o->frac) wp_fractional_scale_v1_destroy(o->frac);
    o->frac = NULL;
    if (o->layer) zwlr_layer_surface_v1_destroy(o->layer);
    o->layer = NULL;
    if (o->toplevel) xdg_toplevel_destroy(o->toplevel);
    o->toplevel = NULL;
    if (o->xsurf) xdg_surface_destroy(o->xsurf);
    o->xsurf = NULL;
    if (o->surf) wl_surface_destroy(o->surf);
    o->surf = NULL;
    o->configured = false;
    o->frame_pending = false;
    o->opaque_set = false;
}

static void frame_done(void *data, struct wl_callback *cb, uint32_t t) {
    ((struct bro_out *)data)->frame_pending = false;
    wl_callback_destroy(cb);
}
static const struct wl_callback_listener frame_listener = {frame_done};

bool bro_out_begin(struct bro_app *a, struct bro_out *o) {
    if (!o->configured || o->closed || o->lw <= 0 || o->lh <= 0) return false;
    double s = (o->pscale > 0 ? o->pscale : 1) * (o->rscale > 0 ? o->rscale : 1);
    if (!o->vp) s = o->scale;   // no viewporter: integer buffer scale only
    int bw = (int)(o->lw * s + 0.5), bh = (int)(o->lh * s + 0.5);
    if (bw < 1) bw = 1;
    if (bh < 1) bh = 1;
    if (!o->ew) {
        o->ew = wl_egl_window_create(o->surf, bw, bh);
        o->es = eglCreateWindowSurface(a->edpy, a->ecfg, (EGLNativeWindowType)o->ew, NULL);
        if (o->es == EGL_NO_SURFACE) {
            LOGE("eglCreateWindowSurface failed on %s", o->name);
            return false;
        }
    } else if (bw != o->bw || bh != o->bh)
        wl_egl_window_resize(o->ew, bw, bh, 0, 0);
    if (bw != o->bw || bh != o->bh || !o->opaque_set) {
        if (o->vp) wp_viewport_set_destination(o->vp, o->lw, o->lh);
        else wl_surface_set_buffer_scale(o->surf, o->scale);
    }
    o->bw = bw;
    o->bh = bh;
    if (!eglMakeCurrent(a->edpy, o->es, o->es, a->ectx)) return false;
    eglSwapInterval(a->edpy, 0);
    return true;
}

void bro_out_end(struct bro_app *a, struct bro_out *o, bool request_frame) {
    if (request_frame) {
        struct wl_callback *cb = wl_surface_frame(o->surf);
        wl_callback_add_listener(cb, &frame_listener, o);
        o->frame_pending = true;
    }
    eglSwapBuffers(a->edpy, o->es);
    o->last_frame = bro_now();
}

void bro_out_set_opaque(struct bro_app *a, struct bro_out *o, bool opaque) {
    if (!o->surf) return;
    if (opaque) {
        struct wl_region *r = wl_compositor_create_region(a->comp);
        wl_region_add(r, 0, 0, o->lw, o->lh);
        wl_surface_set_opaque_region(o->surf, r);
        wl_region_destroy(r);
    } else
        wl_surface_set_opaque_region(o->surf, NULL);
    o->opaque_set = true;
}

// ------------------------------------------------------------------------------------------ screencopy
static int shm_fd(size_t size) {
    int fd = memfd_create("bro-capture", MFD_CLOEXEC);
    if (fd < 0) return -1;
    if (ftruncate(fd, (off_t)size) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static void sc_buffer(void *data, struct zwlr_screencopy_frame_v1 *f, uint32_t format, uint32_t w, uint32_t h, uint32_t stride) {
    struct bro_capture *c = data;
    if (c->got_buffer) return;
    // prefer 8-bit formats; take whatever comes first otherwise
    c->format = format;
    c->w = (int)w;
    c->h = (int)h;
    c->stride = (int)stride;
    c->got_buffer = true;
}
static void sc_flags(void *data, struct zwlr_screencopy_frame_v1 *f, uint32_t flags) {
    ((struct bro_capture *)data)->y_invert = flags & ZWLR_SCREENCOPY_FRAME_V1_FLAGS_Y_INVERT;
}
static void sc_ready(void *data, struct zwlr_screencopy_frame_v1 *f, uint32_t hi, uint32_t lo, uint32_t ns) {
    ((struct bro_capture *)data)->ready = true;
}
static void sc_failed(void *data, struct zwlr_screencopy_frame_v1 *f) { ((struct bro_capture *)data)->failed = true; }
static void sc_damage(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t x, uint32_t y, uint32_t w, uint32_t h) {}
static void sc_dmabuf(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h) {}
static void sc_buffer_done(void *data, struct zwlr_screencopy_frame_v1 *f) {
    struct bro_capture *c = data;
    struct bro_out *o = (struct bro_out *)((char *)c - offsetof(struct bro_out, cap));
    struct bro_app *a = o->app;
    if (!c->got_buffer || c->buf) return;
    c->size = (size_t)c->stride * c->h;
    c->fd = shm_fd(c->size);
    if (c->fd < 0) {
        c->failed = true;
        return;
    }
    c->data = mmap(NULL, c->size, PROT_READ | PROT_WRITE, MAP_SHARED, c->fd, 0);
    if (c->data == MAP_FAILED) {
        c->data = NULL;
        c->failed = true;
        return;
    }
    struct wl_shm_pool *pool = wl_shm_create_pool(a->shm, c->fd, (int32_t)c->size);
    c->buf = wl_shm_pool_create_buffer(pool, 0, c->w, c->h, c->stride, c->format);
    wl_shm_pool_destroy(pool);
    zwlr_screencopy_frame_v1_copy(f, c->buf);
}
static const struct zwlr_screencopy_frame_v1_listener sc_listener = {sc_buffer, sc_flags,  sc_ready,      sc_failed,
                                                                     sc_damage, sc_dmabuf, sc_buffer_done};

bool bro_capture_request(struct bro_app *a, struct bro_out *o) {
    if (!a->screencopy || !a->shm || o->closed) return false;
    bro_capture_free(&o->cap);
    o->cap.fd = -1;
    o->cap.frame = zwlr_screencopy_manager_v1_capture_output(a->screencopy, 0, o->wo);
    zwlr_screencopy_frame_v1_add_listener(o->cap.frame, &sc_listener, &o->cap);
    wl_display_flush(a->dpy);
    return true;
}

int bro_capture_all(struct bro_app *a, int timeout_ms) {
    if (!a->screencopy || !a->shm) return 0;
    for (int i = 0; i < a->nouts; i++) bro_capture_request(a, &a->outs[i]);
    double end = bro_now() + timeout_ms / 1000.0;
    for (;;) {
        bool pending = false;
        for (int i = 0; i < a->nouts; i++)
            if (a->outs[i].cap.frame && !a->outs[i].cap.ready && !a->outs[i].cap.failed) pending = true;
        double left = end - bro_now();
        if (!pending || left <= 0) break;
        if (bro_wl_dispatch_timeout(a, (int)(left * 1000) + 1) < 0) break;
    }
    int n = 0;
    for (int i = 0; i < a->nouts; i++) {
        struct bro_capture *c = &a->outs[i].cap;
        if (c->frame) {
            zwlr_screencopy_frame_v1_destroy(c->frame);
            c->frame = NULL;
        }
        if (c->ready) n++;
        else bro_capture_free(c);
    }
    return n;
}

void bro_capture_free(struct bro_capture *c) {
    if (c->frame) zwlr_screencopy_frame_v1_destroy(c->frame);
    if (c->buf) wl_buffer_destroy(c->buf);
    if (c->data) {
        explicit_bzero(c->data, c->size);   // the desktop may hold private things
        munmap(c->data, c->size);
    }
    if (c->fd > 0) close(c->fd);
    memset(c, 0, sizeof *c);
    c->fd = -1;
}

GLuint bro_capture_texture(struct bro_capture *c, bool *swizzle, bool *yflip) {
    if (!c->ready || !c->data) return 0;
    int w = c->w, h = c->h;
    uint8_t *tmp = NULL;
    const uint8_t *src = c->data;
    bool bgra = false;
    switch (c->format) {
    case WL_SHM_FORMAT_ARGB8888:
    case WL_SHM_FORMAT_XRGB8888: bgra = true; break;   // little-endian: B G R A in memory
    case WL_SHM_FORMAT_ABGR8888:
    case WL_SHM_FORMAT_XBGR8888: bgra = false; break;
    case WL_SHM_FORMAT_XRGB2101010:
    case WL_SHM_FORMAT_ARGB2101010:
    case WL_SHM_FORMAT_XBGR2101010:
    case WL_SHM_FORMAT_ABGR2101010: {
        bool rfirst = c->format == WL_SHM_FORMAT_XBGR2101010 || c->format == WL_SHM_FORMAT_ABGR2101010;
        tmp = malloc((size_t)w * h * 4);
        for (int y = 0; y < h; y++) {
            const uint32_t *row = (const uint32_t *)(src + (size_t)y * c->stride);
            for (int x = 0; x < w; x++) {
                uint32_t v = row[x];
                uint8_t c0 = (v >> 2) & 255, c1 = (v >> 12) & 255, c2 = (v >> 22) & 255;
                uint8_t *d = tmp + ((size_t)y * w + x) * 4;
                d[0] = rfirst ? c0 : c2;
                d[1] = c1;
                d[2] = rfirst ? c2 : c0;
                d[3] = 255;
            }
        }
        src = tmp;
        break;
    }
    default: LOGW("capture: unsupported shm format 0x%x", c->format); return 0;
    }
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    if (!tmp) glPixelStorei(GL_UNPACK_ROW_LENGTH, c->stride / 4);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, src);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    if (tmp) {
        explicit_bzero(tmp, (size_t)w * h * 4);
        free(tmp);
    }
    if (swizzle) *swizzle = bgra;
    if (yflip) *yflip = c->y_invert;
    return tex;
}

// ------------------------------------------------------------------------------------------ DPMS
static void pw_mode(void *data, struct zwlr_output_power_v1 *p, uint32_t mode) { ((struct bro_out *)data)->power_mode = (int)mode; }
static void pw_failed(void *data, struct zwlr_output_power_v1 *p) {
    struct bro_out *o = data;
    zwlr_output_power_v1_destroy(o->power);
    o->power = NULL;
}
static const struct zwlr_output_power_v1_listener pw_listener = {pw_mode, pw_failed};

bool bro_power_set_all(struct bro_app *a, bool on) {
    if (!a->opower) return false;
    bool any = false;
    for (int i = 0; i < a->nouts; i++) {
        struct bro_out *o = &a->outs[i];
        if (o->closed) continue;
        if (!o->power) {
            o->power = zwlr_output_power_manager_v1_get_output_power(a->opower, o->wo);
            zwlr_output_power_v1_add_listener(o->power, &pw_listener, o);
        }
        if (o->power) {
            zwlr_output_power_v1_set_mode(o->power, on ? ZWLR_OUTPUT_POWER_V1_MODE_ON : ZWLR_OUTPUT_POWER_V1_MODE_OFF);
            any = true;
        }
    }
    wl_display_flush(a->dpy);
    return any;
}
