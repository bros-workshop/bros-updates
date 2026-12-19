// wl.c - Wayland plumbing: globals, outputs, seat/input, ext-session-lock, screencopy, reveal overlay, shm.
// Policy lives in locker.c; this file only translates protocol events into lk_* calls.
// SPDX-License-Identifier: MIT
#include "locker.h"

#include "cursor-shape-v1-client-protocol.h"
#include "ext-session-lock-v1-client-protocol.h"
#include "fractional-scale-v1-client-protocol.h"
#include "hyprland-lock-notify-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"
#include "wlr-output-power-management-unstable-v1-client-protocol.h"
#include "wlr-screencopy-unstable-v1-client-protocol.h"
#include "xdg-shell-client-protocol.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

// ------------------------------------------------------------------------------------------ shm buffers
static void buffer_release(void *data, struct wl_buffer *b) {
    struct shm_buffer *sb = data;
    sb->busy = false;
}
static const struct wl_buffer_listener buffer_listener = {.release = buffer_release};

bool shm_buffer_create(struct locker *L, struct shm_buffer *b, int w, int h, int stride, uint32_t format) {
    memset(b, 0, sizeof *b);
    size_t size = (size_t)stride * h;
    int fd = memfd_create("bouncer-shm", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0) return false;
    if (ftruncate(fd, (off_t)size) < 0) {
        close(fd);
        return false;
    }
    void *data = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (data == MAP_FAILED) {
        close(fd);
        return false;
    }
    struct wl_shm_pool *pool = wl_shm_create_pool(L->shm, fd, (int32_t)size);
    b->buffer = wl_shm_pool_create_buffer(pool, 0, w, h, stride, format);
    wl_shm_pool_destroy(pool);
    close(fd);
    wl_buffer_add_listener(b->buffer, &buffer_listener, b);
    b->data = data;
    b->size = size;
    b->w = w;
    b->h = h;
    b->stride = stride;
    b->format = format;
    return true;
}

void shm_buffer_destroy(struct shm_buffer *b) {
    if (b->cairo) cairo_surface_destroy(b->cairo);
    if (b->buffer) wl_buffer_destroy(b->buffer);
    if (b->data) {
        secure_wipe(b->data, b->size);  // captures hold desktop pixels: do not leave them in freed memory
        munmap(b->data, b->size);
    }
    memset(b, 0, sizeof *b);
}

// ------------------------------------------------------------------------------------------ outputs
static void out_geometry(void *d, struct wl_output *w, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sp,
                         const char *make, const char *model, int32_t tr) {}
static void out_mode(void *d, struct wl_output *w, uint32_t f, int32_t wd, int32_t h, int32_t r) {
    struct output *o = d;
    if (f & WL_OUTPUT_MODE_CURRENT) {
        o->mode_w = wd;
        o->mode_h = h;
    }
}
static void out_done(void *d, struct wl_output *w) {}
static void out_scale(void *d, struct wl_output *w, int32_t s) {
    struct output *o = d;
    o->int_scale = s;
    if (!o->fscale && o->scale != s) {
        o->scale = s;
        o->needs_resize = true;
        o->dirty = true;
    }
}
static void out_name(void *d, struct wl_output *w, const char *name) {
    struct output *o = d;
    snprintf(o->name, sizeof o->name, "%s", name);
}
static void out_desc(void *d, struct wl_output *w, const char *s) {}
static const struct wl_output_listener output_listener = {
    .geometry = out_geometry, .mode = out_mode, .done = out_done, .scale = out_scale, .name = out_name, .description = out_desc};

static void power_mode(void *d, struct zwlr_output_power_v1 *p, uint32_t mode) {
    struct output *o = d;
    bool off = mode == ZWLR_OUTPUT_POWER_V1_MODE_OFF;
    if (off != o->power_off) LOGD("output %s power %s", o->name, off ? "off" : "on");
    o->power_off = off;
    if (!off) {
        o->L->ui.cooldown_checked = 0;
        o->dirty = true;
    }
}
static void power_failed(void *d, struct zwlr_output_power_v1 *p) {
    struct output *o = d;
    zwlr_output_power_v1_destroy(o->power);
    o->power = NULL;
}
static const struct zwlr_output_power_v1_listener power_listener = {.mode = power_mode, .failed = power_failed};

static void fscale_preferred(void *d, struct wp_fractional_scale_v1 *f, uint32_t scale120) {
    struct output *o = d;
    double s = scale120 / 120.0;
    if (fabs(s - o->scale) > 1e-6) {
        o->scale = s;
        o->needs_resize = true;
        o->dirty = true;
    }
}
static const struct wp_fractional_scale_v1_listener fscale_listener = {.preferred_scale = fscale_preferred};

static void lock_surface_configure(void *d, struct ext_session_lock_surface_v1 *ls, uint32_t serial, uint32_t w, uint32_t h) {
    struct output *o = d;
    ext_session_lock_surface_v1_ack_configure(ls, serial);
    if ((int)w != o->lw || (int)h != o->lh) o->needs_resize = true;
    o->lw = (int)w;
    o->lh = (int)h;
    o->configured = true;
    o->dirty = true;
    struct wl_region *r = wl_compositor_create_region(o->L->compositor);
    wl_region_add(r, 0, 0, (int32_t)w, (int32_t)h);
    wl_surface_set_opaque_region(o->surface, r);
    wl_region_destroy(r);
    // Until this surface has a frame the compositor keeps drawing the desktop under the new lock (its
    // "lock pending" grace). With no capture to show, commit an opaque black pixel right now: that window
    // shrinks to one roundtrip (matters most when a crashed locker is replaced in a locked session).
    if (!o->committed && o->cap_state != CAP_READY && o->viewport) {
        if (!o->black.buffer && shm_buffer_create(o->L, &o->black, 1, 1, 4, WL_SHM_FORMAT_XRGB8888)) *(uint32_t *)o->black.data = 0xff000000;
        if (o->black.buffer) {
            wp_viewport_set_destination(o->viewport, (int)w, (int)h);
            wl_surface_attach(o->surface, o->black.buffer, 0, 0);
            wl_surface_damage_buffer(o->surface, 0, 0, 1, 1);
            wl_surface_commit(o->surface);
            wl_display_flush(o->L->display);
            o->committed = true;
        }
    }
    lk_output_configured(o->L, o);
}
static const struct ext_session_lock_surface_v1_listener lock_surface_listener = {.configure = lock_surface_configure};

void wl_create_lock_surface(struct locker *L, struct output *o) {
    if (!L->lock || o->lock_surface) return;
    if (!o->scale) o->scale = o->int_scale > 0 ? o->int_scale : 1;
    o->surface = wl_compositor_create_surface(L->compositor);
    if (L->viewporter) o->viewport = wp_viewporter_get_viewport(L->viewporter, o->surface);
    if (L->fractional) {
        o->fscale = wp_fractional_scale_manager_v1_get_fractional_scale(L->fractional, o->surface);
        wp_fractional_scale_v1_add_listener(o->fscale, &fscale_listener, o);
    }
    o->lock_surface = ext_session_lock_v1_get_lock_surface(L->lock, o->surface, o->wl_output);
    ext_session_lock_surface_v1_add_listener(o->lock_surface, &lock_surface_listener, o);
}

static void registry_output(struct locker *L, uint32_t name, uint32_t version) {
    struct output *o = calloc(1, sizeof *o);
    if (!o) return;
    o->L = L;
    o->global_name = name;
    o->int_scale = 1;
    o->wl_output = wl_registry_bind(L->registry, name, &wl_output_interface, version < 4 ? version : 4);
    wl_output_add_listener(o->wl_output, &output_listener, o);
    snprintf(o->name, sizeof o->name, "output-%u", name);
    if (L->power_mgr) {
        o->power = zwlr_output_power_manager_v1_get_output_power(L->power_mgr, o->wl_output);
        zwlr_output_power_v1_add_listener(o->power, &power_listener, o);
    }
    wl_list_insert(L->outputs.prev, &o->link);
    L->n_outputs++;
    lk_output_added(L, o);
}

void output_free_capture(struct locker *L, struct output *o) {
    if (o->cap_frame) zwlr_screencopy_frame_v1_destroy(o->cap_frame);
    o->cap_frame = NULL;
    shm_buffer_destroy(&o->cap);
    if (o->cap_tex && L->gl) gl_delete_texture(L->gl, &o->cap_tex);
    if (o->cap_blur_tex && L->gl) gl_delete_texture(L->gl, &o->cap_blur_tex);
    o->cap_tex = o->cap_blur_tex = 0;
    if (o->cap_state == CAP_READY || o->cap_state == CAP_PENDING) o->cap_state = CAP_NONE;
}

void wl_overlay_destroy(struct output *o) {
    if (o->ov_frame_cb) wl_callback_destroy(o->ov_frame_cb);
    o->ov_frame_cb = NULL;
    if (o->L->gl) gl_overlay_release(o->L->gl, o);
    if (o->ov_layer) zwlr_layer_surface_v1_destroy(o->ov_layer);
    if (o->ov_viewport) wp_viewport_destroy(o->ov_viewport);
    if (o->ov_fscale) wp_fractional_scale_v1_destroy(o->ov_fscale);
    if (o->ov_surface) wl_surface_destroy(o->ov_surface);
    shm_buffer_destroy(&o->ov_black);
    shm_buffer_destroy(&o->ov_first);
    o->ov_layer = NULL;
    o->ov_viewport = NULL;
    o->ov_fscale = NULL;
    o->ov_surface = NULL;
    o->ov_configured = o->ov_live = false;
}

static void destroy_lock_surface(struct output *o) {
    if (o->frame_cb) wl_callback_destroy(o->frame_cb);
    o->frame_cb = NULL;
    if (o->L->gl) gl_output_release(o->L->gl, o);
    for (int i = 0; i < 2; i++) shm_buffer_destroy(&o->plain[i]);
    shm_buffer_destroy(&o->black);
    if (o->lock_surface) ext_session_lock_surface_v1_destroy(o->lock_surface);
    if (o->viewport) wp_viewport_destroy(o->viewport);
    if (o->fscale) wp_fractional_scale_v1_destroy(o->fscale);
    if (o->surface) wl_surface_destroy(o->surface);
    o->lock_surface = NULL;
    o->viewport = NULL;
    o->fscale = NULL;
    o->surface = NULL;
    o->configured = o->committed = false;
}

void output_destroy(struct locker *L, struct output *o) {
    lk_output_removed(L, o);
    output_free_capture(L, o);
    wl_overlay_destroy(o);
    destroy_lock_surface(o);
    if (o->spr) {
        ui_free_sprites(o->spr);
        free(o->spr);
    }
    if (o->bg_tex && L->gl) gl_delete_texture(L->gl, &o->bg_tex);
    if (o->bg_surf) cairo_surface_destroy(o->bg_surf);
    if (o->power) zwlr_output_power_v1_destroy(o->power);
    if (o->wl_output) wl_output_release(o->wl_output);
    wl_list_remove(&o->link);
    L->n_outputs--;
    free(o);
}

// ------------------------------------------------------------------------------------------ keyboard
static void kb_keymap(void *d, struct wl_keyboard *k, uint32_t format, int32_t fd, uint32_t size) {
    struct locker *L = d;
    if (format != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1) {
        close(fd);
        return;
    }
    char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (map == MAP_FAILED) return;
    struct xkb_keymap *km = xkb_keymap_new_from_buffer(L->xkb, map, strnlen(map, size), XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
    munmap(map, size);
    if (!km) {
        LOGW("keyboard: cannot compile keymap");
        return;
    }
    struct xkb_state *st = xkb_state_new(km);
    if (!st) {
        xkb_keymap_unref(km);
        return;
    }
    if (L->xkb_state) xkb_state_unref(L->xkb_state);
    if (L->keymap) xkb_keymap_unref(L->keymap);
    L->keymap = km;
    L->xkb_state = st;
    lk_modifiers(L);
}
static void kb_enter(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {}
static void kb_leave(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) {
    struct locker *L = d;
    L->repeat_key = 0;
}
static void kb_key(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t time, uint32_t key, uint32_t state) {
    lk_key(d, key + 8, state == WL_KEYBOARD_KEY_STATE_PRESSED);
}
static void kb_modifiers(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t dep, uint32_t lat, uint32_t lock, uint32_t group) {
    struct locker *L = d;
    if (!L->xkb_state) return;
    xkb_state_update_mask(L->xkb_state, dep, lat, lock, 0, 0, group);
    lk_modifiers(L);
}
static void kb_repeat(void *d, struct wl_keyboard *k, int32_t rate, int32_t delay) {
    struct locker *L = d;
    L->repeat_rate = rate;
    L->repeat_delay = delay;
}
static const struct wl_keyboard_listener kb_listener = {
    .keymap = kb_keymap, .enter = kb_enter, .leave = kb_leave, .key = kb_key, .modifiers = kb_modifiers, .repeat_info = kb_repeat};

// ------------------------------------------------------------------------------------------ pointer
static struct output *output_for_surface(struct locker *L, struct wl_surface *s) {
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) if (o->surface == s) return o;
    return NULL;
}
void wl_set_cursor(struct locker *L, uint32_t shape) {
    if (L->cursor_shape && L->pointer_enter_serial) wp_cursor_shape_device_v1_set_shape(L->cursor_shape, L->pointer_enter_serial, shape);
}
static void ptr_enter(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
    struct locker *L = d;
    L->pointer_enter_serial = serial;
    L->pointer_output = output_for_surface(L, s);
    wl_set_cursor(L, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
    if (L->pointer_output) lk_pointer_motion(L, L->pointer_output, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void ptr_leave(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) {
    struct locker *L = d;
    if (L->pointer_down) lk_pointer_button(L, 0x110, false);  // treat leaving as release
    if (L->ui.hot_btn >= 0) {
        L->ui.hot_btn = -1;
        lk_dirty_all(L);
    }
    L->pointer_output = NULL;
}
static void ptr_motion(void *d, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y) {
    struct locker *L = d;
    if (L->pointer_output) lk_pointer_motion(L, L->pointer_output, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void ptr_button(void *d, struct wl_pointer *p, uint32_t serial, uint32_t t, uint32_t button, uint32_t state) {
    lk_pointer_button(d, button, state == WL_POINTER_BUTTON_STATE_PRESSED);
}
static void ptr_axis(void *d, struct wl_pointer *p, uint32_t t, uint32_t axis, wl_fixed_t value) {
    lk_pointer_axis(d, axis, wl_fixed_to_double(value), false);
}
static void ptr_frame(void *d, struct wl_pointer *p) {}
static void ptr_axis_source(void *d, struct wl_pointer *p, uint32_t src) {}
static void ptr_axis_stop(void *d, struct wl_pointer *p, uint32_t t, uint32_t axis) { lk_pointer_axis(d, axis, 0, true); }
static void ptr_axis_discrete(void *d, struct wl_pointer *p, uint32_t axis, int32_t disc) {}
static const struct wl_pointer_listener ptr_listener = {
    .enter = ptr_enter, .leave = ptr_leave, .motion = ptr_motion, .button = ptr_button, .axis = ptr_axis,
    .frame = ptr_frame, .axis_source = ptr_axis_source, .axis_stop = ptr_axis_stop, .axis_discrete = ptr_axis_discrete};

// ------------------------------------------------------------------------------------------ touch
static void tch_down(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, struct wl_surface *s, int32_t id, wl_fixed_t x, wl_fixed_t y) {
    struct locker *L = d;
    struct output *o = output_for_surface(L, s);
    if (o) lk_touch(L, o, 0, id, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void tch_up(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, int32_t id) {
    struct locker *L = d;
    lk_touch(L, L->touch_output, 2, id, 0, 0);
}
static void tch_motion(void *d, struct wl_touch *t, uint32_t time, int32_t id, wl_fixed_t x, wl_fixed_t y) {
    struct locker *L = d;
    lk_touch(L, L->touch_output, 1, id, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void tch_frame(void *d, struct wl_touch *t) {}
static void tch_cancel(void *d, struct wl_touch *t) {
    struct locker *L = d;
    lk_touch(L, L->touch_output, 3, L->touch_id, 0, 0);
}
static void tch_shape(void *d, struct wl_touch *t, int32_t id, wl_fixed_t a, wl_fixed_t b) {}
static void tch_orient(void *d, struct wl_touch *t, int32_t id, wl_fixed_t o) {}
static const struct wl_touch_listener touch_listener = {
    .down = tch_down, .up = tch_up, .motion = tch_motion, .frame = tch_frame, .cancel = tch_cancel, .shape = tch_shape, .orientation = tch_orient};

// ------------------------------------------------------------------------------------------ seat
static void seat_caps(void *d, struct wl_seat *s, uint32_t caps) {
    struct locker *L = d;
    if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !L->keyboard) {
        L->keyboard = wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(L->keyboard, &kb_listener, L);
    } else if (!(caps & WL_SEAT_CAPABILITY_KEYBOARD) && L->keyboard) {
        wl_keyboard_release(L->keyboard);
        L->keyboard = NULL;
    }
    if ((caps & WL_SEAT_CAPABILITY_POINTER) && !L->pointer) {
        L->pointer = wl_seat_get_pointer(s);
        wl_pointer_add_listener(L->pointer, &ptr_listener, L);
        if (L->cursor_shape_mgr) L->cursor_shape = wp_cursor_shape_manager_v1_get_pointer(L->cursor_shape_mgr, L->pointer);
    } else if (!(caps & WL_SEAT_CAPABILITY_POINTER) && L->pointer) {
        if (L->cursor_shape) wp_cursor_shape_device_v1_destroy(L->cursor_shape);
        L->cursor_shape = NULL;
        wl_pointer_release(L->pointer);
        L->pointer = NULL;
    }
    if ((caps & WL_SEAT_CAPABILITY_TOUCH) && !L->touch) {
        L->touch = wl_seat_get_touch(s);
        wl_touch_add_listener(L->touch, &touch_listener, L);
    } else if (!(caps & WL_SEAT_CAPABILITY_TOUCH) && L->touch) {
        wl_touch_release(L->touch);
        L->touch = NULL;
    }
}
static void seat_name(void *d, struct wl_seat *s, const char *n) {}
static const struct wl_seat_listener seat_listener = {.capabilities = seat_caps, .name = seat_name};

// ------------------------------------------------------------------------------------------ lock notify
static void ln_locked(void *d, struct hyprland_lock_notification_v1 *n) {
    struct locker *L = d;
    L->already_locked = true;
}
static void ln_unlocked(void *d, struct hyprland_lock_notification_v1 *n) {
    struct locker *L = d;
    L->already_locked = false;
}
static const struct hyprland_lock_notification_v1_listener ln_listener = {.locked = ln_locked, .unlocked = ln_unlocked};

static void probe_global(void *data, struct wl_registry *r, uint32_t name, const char *iface, uint32_t version) {
    struct locker *L = data;
    if (strcmp(iface, hyprland_lock_notifier_v1_interface.name)) return;
    L->lock_notifier = wl_registry_bind(r, name, &hyprland_lock_notifier_v1_interface, 1);
    L->lock_notif = hyprland_lock_notifier_v1_get_lock_notification(L->lock_notifier);
    hyprland_lock_notification_v1_add_listener(L->lock_notif, &ln_listener, L);
}
static void probe_remove(void *data, struct wl_registry *r, uint32_t name) {}

bool session_locked(void) {
    struct locker L = {0};
    struct wl_display *d = wl_display_connect(NULL);
    if (!d) return false;
    struct wl_registry *r = wl_display_get_registry(d);
    static const struct wl_registry_listener listener = {probe_global, probe_remove};
    wl_registry_add_listener(r, &listener, &L);
    bool ok = wl_display_roundtrip(d) >= 0 && wl_display_roundtrip(d) >= 0;
    if (L.lock_notif) hyprland_lock_notification_v1_destroy(L.lock_notif);
    if (L.lock_notifier) hyprland_lock_notifier_v1_destroy(L.lock_notifier);
    wl_registry_destroy(r);
    wl_display_disconnect(d);
    return ok && L.already_locked;
}

// ------------------------------------------------------------------------------------------ registry
static void reg_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t version) {
    struct locker *L = d;
#define IS(x) (!strcmp(iface, x.name))
#define VER(v) (version < (v) ? version : (v))
    if (IS(wl_compositor_interface)) L->compositor = wl_registry_bind(r, name, &wl_compositor_interface, VER(4));
    else if (IS(wl_shm_interface)) L->shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (IS(wl_seat_interface) && !L->seat) {
        L->seat = wl_registry_bind(r, name, &wl_seat_interface, VER(7));
        wl_seat_add_listener(L->seat, &seat_listener, L);
    } else if (IS(wl_output_interface)) registry_output(L, name, version);
    // a preview never binds the session-lock manager: no code path in it can lock anything
    else if (IS(ext_session_lock_manager_v1_interface) && !L->preview) L->lock_mgr = wl_registry_bind(r, name, &ext_session_lock_manager_v1_interface, 1);
    else if (IS(xdg_wm_base_interface) && L->preview) L->wm_base = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
    else if (IS(zwlr_screencopy_manager_v1_interface)) L->screencopy = wl_registry_bind(r, name, &zwlr_screencopy_manager_v1_interface, VER(3));
    else if (IS(zwlr_layer_shell_v1_interface)) L->layer_shell = wl_registry_bind(r, name, &zwlr_layer_shell_v1_interface, VER(4));
    else if (IS(wp_viewporter_interface)) L->viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
    else if (IS(wp_fractional_scale_manager_v1_interface)) L->fractional = wl_registry_bind(r, name, &wp_fractional_scale_manager_v1_interface, 1);
    else if (IS(wp_cursor_shape_manager_v1_interface)) L->cursor_shape_mgr = wl_registry_bind(r, name, &wp_cursor_shape_manager_v1_interface, 1);
    else if (IS(zwlr_output_power_manager_v1_interface)) L->power_mgr = wl_registry_bind(r, name, &zwlr_output_power_manager_v1_interface, 1);
    else if (IS(hyprland_lock_notifier_v1_interface) && !L->preview) L->lock_notifier = wl_registry_bind(r, name, &hyprland_lock_notifier_v1_interface, 1);
#undef IS
#undef VER
}
static void reg_remove(void *d, struct wl_registry *r, uint32_t name) {
    struct locker *L = d;
    struct output *o, *tmp;
    wl_list_for_each_safe(o, tmp, &L->outputs, link) {
        if (o->global_name == name) {
            LOGI("output %s removed", o->name);
            output_destroy(L, o);
            return;
        }
    }
}
static const struct wl_registry_listener reg_listener = {.global = reg_global, .global_remove = reg_remove};

bool wl_setup(struct locker *L) {
    wl_list_init(&L->outputs);
    L->display = wl_display_connect(NULL);
    if (!L->display) {
        LOGE("cannot connect to the Wayland display (WAYLAND_DISPLAY=%s)", getenv("WAYLAND_DISPLAY") ? getenv("WAYLAND_DISPLAY") : "unset");
        return false;
    }
    L->xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    L->registry = wl_display_get_registry(L->display);
    wl_registry_add_listener(L->registry, &reg_listener, L);
    // power manager must be bound before outputs ask for it: two roundtrips, then late-bind power for outputs
    if (wl_display_roundtrip(L->display) < 0) return false;
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) {
        if (!o->power && L->power_mgr) {
            o->power = zwlr_output_power_manager_v1_get_output_power(L->power_mgr, o->wl_output);
            zwlr_output_power_v1_add_listener(o->power, &power_listener, o);
        }
    }
    if (L->lock_notifier) {
        L->lock_notif = hyprland_lock_notifier_v1_get_lock_notification(L->lock_notifier);
        hyprland_lock_notification_v1_add_listener(L->lock_notif, &ln_listener, L);
    }
    if (wl_display_roundtrip(L->display) < 0) return false;
    if (L->preview) {
        if (!L->compositor || !L->shm || !L->wm_base) {
            LOGE("compositor lacks %s", !L->wm_base ? "xdg-shell" : "wl_compositor/wl_shm");
            return false;
        }
        return true;
    }
    if (!L->compositor || !L->shm || !L->lock_mgr) {
        LOGE("compositor lacks %s", !L->lock_mgr ? "ext-session-lock-v1" : "wl_compositor/wl_shm");
        return false;
    }
    return true;
}

// ------------------------------------------------------------------------------------------ preview window
// `bouncer preview`: an ordinary window (xdg-shell) that shows the lock screen with the real renderer.
static void wm_ping(void *d, struct xdg_wm_base *b, uint32_t serial) { xdg_wm_base_pong(b, serial); }
static const struct xdg_wm_base_listener wm_listener = {.ping = wm_ping};
static void xs_configure(void *d, struct xdg_surface *xs, uint32_t serial) {
    struct output *o = d;
    xdg_surface_ack_configure(xs, serial);
    if (o->L->preview_w > 0 && o->L->preview_h > 0 && (o->lw != o->L->preview_w || o->lh != o->L->preview_h)) {
        o->lw = o->L->preview_w;
        o->lh = o->L->preview_h;
        o->needs_resize = true;
    }
    o->configured = true;
    o->dirty = true;
    lk_output_configured(o->L, o);
}
static const struct xdg_surface_listener xs_listener = {.configure = xs_configure};
static void xt_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states) {
    struct output *o = d;
    if (w > 0 && h > 0) {
        o->L->preview_w = w;
        o->L->preview_h = h;
    }
}
static void xt_close(void *d, struct xdg_toplevel *t) {
    struct output *o = d;
    o->L->want_exit = true;
}
static void xt_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) {}
static void xt_caps(void *d, struct xdg_toplevel *t, struct wl_array *caps) {}
static const struct xdg_toplevel_listener xt_listener = {.configure = xt_configure, .close = xt_close, .configure_bounds = xt_bounds,
                                                         .wm_capabilities = xt_caps};

struct output *wl_create_preview_window(struct locker *L, int w, int h) {
    xdg_wm_base_add_listener(L->wm_base, &wm_listener, L);
    struct output *o = calloc(1, sizeof *o);
    if (!o) return NULL;
    o->L = L;
    o->scale = 1;
    o->int_scale = 1;
    o->lw = w;
    o->lh = h;
    L->preview_w = w;
    L->preview_h = h;
    snprintf(o->name, sizeof o->name, "preview");
    o->surface = wl_compositor_create_surface(L->compositor);
    if (L->viewporter) o->viewport = wp_viewporter_get_viewport(L->viewporter, o->surface);
    if (L->fractional) {
        o->fscale = wp_fractional_scale_manager_v1_get_fractional_scale(L->fractional, o->surface);
        wp_fractional_scale_v1_add_listener(o->fscale, &fscale_listener, o);
    }
    L->xsurf = xdg_wm_base_get_xdg_surface(L->wm_base, o->surface);
    xdg_surface_add_listener(L->xsurf, &xs_listener, o);
    L->xtop = xdg_surface_get_toplevel(L->xsurf);
    xdg_toplevel_add_listener(L->xtop, &xt_listener, o);
    xdg_toplevel_set_title(L->xtop, "Bouncer preview - nothing is locked");
    xdg_toplevel_set_app_id(L->xtop, "hyprbro-bouncer-preview");
    wl_list_insert(&L->outputs, &o->link);
    wl_surface_commit(o->surface);
    return o;
}

// ------------------------------------------------------------------------------------------ screencopy
static void cap_buffer(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t format, uint32_t w, uint32_t h, uint32_t stride) {
    struct output *o = d;
    if (o->cap.buffer) return;  // first shm offer wins
    if (!shm_buffer_create(o->L, &o->cap, (int)w, (int)h, (int)stride, format)) {
        o->cap_state = CAP_FAILED;
        return;
    }
    o->cap_format = format;
    if (zwlr_screencopy_frame_v1_get_version(f) < 3) zwlr_screencopy_frame_v1_copy(f, o->cap.buffer);
}
static void cap_buffer_done(void *d, struct zwlr_screencopy_frame_v1 *f) {
    struct output *o = d;
    if (o->cap.buffer && o->cap_state == CAP_PENDING) zwlr_screencopy_frame_v1_copy(f, o->cap.buffer);
    else o->cap_state = CAP_FAILED;
}
static void cap_flags(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t flags) {
    struct output *o = d;
    o->cap_yinvert = flags & ZWLR_SCREENCOPY_FRAME_V1_FLAGS_Y_INVERT;
}
static void cap_ready(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t a, uint32_t b, uint32_t c) {
    struct output *o = d;
    o->cap_state = CAP_READY;
    zwlr_screencopy_frame_v1_destroy(f);
    o->cap_frame = NULL;
}
static void cap_failed(void *d, struct zwlr_screencopy_frame_v1 *f) {
    struct output *o = d;
    o->cap_state = CAP_FAILED;
    zwlr_screencopy_frame_v1_destroy(f);
    o->cap_frame = NULL;
    shm_buffer_destroy(&o->cap);
}
static void cap_damage(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t x, uint32_t y, uint32_t w, uint32_t h) {}
static void cap_dmabuf(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h) {}
static const struct zwlr_screencopy_frame_v1_listener cap_listener = {
    .buffer = cap_buffer, .flags = cap_flags, .ready = cap_ready, .failed = cap_failed,
    .damage = cap_damage, .linux_dmabuf = cap_dmabuf, .buffer_done = cap_buffer_done};

// Capture every powered output (cursor excluded). Bounded by timeout_ms; outputs that miss it get no
// capture (their lock animation starts from black).
bool wl_capture_all(struct locker *L, int timeout_ms) {
    if (!L->screencopy) return false;
    struct output *o;
    int pending = 0;
    wl_list_for_each(o, &L->outputs, link) {
        if (o->power_off) continue;
        o->cap_state = CAP_PENDING;
        o->cap_frame = zwlr_screencopy_manager_v1_capture_output(L->screencopy, 0, o->wl_output);
        zwlr_screencopy_frame_v1_add_listener(o->cap_frame, &cap_listener, o);
        pending++;
    }
    if (!pending) return false;
    double deadline = now_s() + timeout_ms / 1000.0;
    for (;;) {
        pending = 0;
        wl_list_for_each(o, &L->outputs, link) if (o->cap_state == CAP_PENDING) pending++;
        if (!pending) break;
        if (wl_display_flush(L->display) < 0 && errno != EAGAIN) return false;
        int left = (int)((deadline - now_s()) * 1000);
        if (left <= 0) break;
        while (wl_display_prepare_read(L->display) != 0) wl_display_dispatch_pending(L->display);
        struct pollfd pfd = {wl_display_get_fd(L->display), POLLIN, 0};
        if (poll(&pfd, 1, left) > 0) {
            if (wl_display_read_events(L->display) < 0) return false;
        } else wl_display_cancel_read(L->display);
        wl_display_dispatch_pending(L->display);
    }
    bool any = false;
    wl_list_for_each(o, &L->outputs, link) {
        if (o->cap_state == CAP_PENDING) {
            LOGW("capture of %s timed out", o->name);
            output_free_capture(L, o);
            o->cap_state = CAP_FAILED;
        }
        if (o->cap_state == CAP_READY) any = true;
    }
    return any;
}

// ------------------------------------------------------------------------------------------ session lock
static void lock_locked(void *d, struct ext_session_lock_v1 *l) { lk_locked(d); }
static void lock_finished(void *d, struct ext_session_lock_v1 *l) { lk_finished(d); }
static const struct ext_session_lock_v1_listener lock_listener = {.locked = lock_locked, .finished = lock_finished};

bool wl_lock(struct locker *L) {
    L->lock = ext_session_lock_manager_v1_lock(L->lock_mgr);
    if (!L->lock) return false;
    ext_session_lock_v1_add_listener(L->lock, &lock_listener, L);
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) wl_create_lock_surface(L, o);
    L->t_lock_requested = now_s();
    return wl_display_flush(L->display) >= 0 || errno == EAGAIN;
}

bool wl_unlock(struct locker *L) {
    if (!L->lock || !L->locked_event) return false;
    ext_session_lock_v1_unlock_and_destroy(L->lock);
    L->lock = NULL;
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) destroy_lock_surface(o);
    // ext-session-lock-v1 requires a sync before exiting. A flush alone
    // can lose the unlock on disconnect, particularly with no reveal.
    return wl_display_roundtrip(L->display) >= 0 && !L->already_locked;
}

// ------------------------------------------------------------------------------------------ frames
static void frame_done(void *d, struct wl_callback *cb, uint32_t t) {
    struct output *o = d;
    wl_callback_destroy(cb);
    o->frame_cb = NULL;
    lk_frame_done(o->L, o);
}
static const struct wl_callback_listener frame_listener = {.done = frame_done};
void wl_request_frame(struct output *o) {
    if (o->frame_cb || !o->surface) return;
    o->frame_cb = wl_surface_frame(o->surface);
    wl_callback_add_listener(o->frame_cb, &frame_listener, o);
}
static void ov_frame_done(void *d, struct wl_callback *cb, uint32_t t) {
    struct output *o = d;
    wl_callback_destroy(cb);
    o->ov_frame_cb = NULL;
    lk_ov_frame_done(o->L, o);
}
static const struct wl_callback_listener ov_frame_listener = {.done = ov_frame_done};
void wl_request_ov_frame(struct output *o) {
    if (o->ov_frame_cb || !o->ov_surface) return;
    o->ov_frame_cb = wl_surface_frame(o->ov_surface);
    wl_callback_add_listener(o->ov_frame_cb, &ov_frame_listener, o);
}

// ------------------------------------------------------------------------------------------ reveal overlay
// While locked it holds one black pixel scaled to the output (never drawn by the compositor while the
// session is locked). At unlock it is already mapped and opaque, so the first unlocked frame is black, and
// the warm-up animation then opens it to the live desktop.
static void ov_configure(void *d, struct zwlr_layer_surface_v1 *ls, uint32_t serial, uint32_t w, uint32_t h) {
    struct output *o = d;
    zwlr_layer_surface_v1_ack_configure(ls, serial);
    o->ov_lw = (int)w;
    o->ov_lh = (int)h;
    if (!o->ov_live && !o->ov_configured && lk_overlay_map_scene(o->L, o)) {
        // glass/chill unlock: mapped straight away with the scene (see lk_overlay_map_scene)
    } else if (!o->ov_live) {
        if (!o->ov_black.buffer) {
            if (!shm_buffer_create(o->L, &o->ov_black, 1, 1, 4, WL_SHM_FORMAT_XRGB8888)) return;
            *(uint32_t *)o->ov_black.data = 0xff000000;
        }
        if (o->ov_viewport) wp_viewport_set_destination(o->ov_viewport, (int)w, (int)h);
        wl_surface_attach(o->ov_surface, o->ov_black.buffer, 0, 0);
        wl_surface_damage_buffer(o->ov_surface, 0, 0, 1, 1);
        struct wl_region *r = wl_compositor_create_region(o->L->compositor);
        wl_region_add(r, 0, 0, (int)w, (int)h);
        wl_surface_set_opaque_region(o->ov_surface, r);
        wl_region_destroy(r);
        wl_surface_commit(o->ov_surface);
    } else {
        o->ov_dirty = true;
    }
    o->ov_configured = true;
}
static void ov_closed(void *d, struct zwlr_layer_surface_v1 *ls) {
    struct output *o = d;
    LOGW("overlay on %s closed by the compositor", o->name);
    wl_overlay_destroy(o);
}
static const struct zwlr_layer_surface_v1_listener ov_listener = {.configure = ov_configure, .closed = ov_closed};
static const struct wp_fractional_scale_v1_listener ov_fscale_listener = {.preferred_scale = fscale_preferred};

void wl_create_overlay(struct locker *L, struct output *o) {
    if (!L->layer_shell || !L->viewporter || o->ov_surface) return;
    o->ov_surface = wl_compositor_create_surface(L->compositor);
    o->ov_viewport = wp_viewporter_get_viewport(L->viewporter, o->ov_surface);
    struct wl_region *empty = wl_compositor_create_region(L->compositor);
    wl_surface_set_input_region(o->ov_surface, empty);
    wl_region_destroy(empty);
    o->ov_layer = zwlr_layer_shell_v1_get_layer_surface(L->layer_shell, o->ov_surface, o->wl_output,
                                                        ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "hyprbro-bouncer");
    zwlr_layer_surface_v1_add_listener(o->ov_layer, &ov_listener, o);
    zwlr_layer_surface_v1_set_anchor(o->ov_layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM |
                                                      ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT | ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_size(o->ov_layer, 0, 0);
    zwlr_layer_surface_v1_set_exclusive_zone(o->ov_layer, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(o->ov_layer, ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE);
    wl_surface_commit(o->ov_surface);
    (void)ov_fscale_listener;
}

void wl_teardown(struct locker *L) {
    if (!L->display) return;
    struct output *o, *tmp;
    wl_list_for_each_safe(o, tmp, &L->outputs, link) output_destroy(L, o);
    if (L->lock_notif) hyprland_lock_notification_v1_destroy(L->lock_notif);
    if (L->cursor_shape) wp_cursor_shape_device_v1_destroy(L->cursor_shape);
    if (L->keyboard) wl_keyboard_release(L->keyboard);
    if (L->pointer) wl_pointer_release(L->pointer);
    if (L->touch) wl_touch_release(L->touch);
    if (L->xkb_state) xkb_state_unref(L->xkb_state);
    if (L->keymap) xkb_keymap_unref(L->keymap);
    if (L->xkb) xkb_context_unref(L->xkb);
    L->xkb_state = NULL;
    L->keymap = NULL;
    L->xkb = NULL;
    wl_display_flush(L->display);
}

// Separate from wl_teardown: EGL must be terminated while the display connection still exists.
void wl_disconnect(struct locker *L) {
    if (!L->display) return;
    wl_display_disconnect(L->display);
    L->display = NULL;
}
