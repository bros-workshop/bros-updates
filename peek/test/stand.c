// stand.c - the desktop's side of the conversation and nothing else: no screen, no GPU, no windows. The real peek connects to it, so
// its window code runs, gets keys and is held to the protocol's rules.
//   stand WxH SCALE NAME      then words on stdin: key CODE 0|1 · held CODE · move X Y · press · wheel PX · shot FILE.ppm · quit
// It says on stdout what happened, with the milliseconds since the last "clock" word.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "alpha-modifier-v1-server-protocol.h"
#include "cursor-shape-v1-server-protocol.h"
#include "fractional-scale-v1-server-protocol.h"
#include "viewporter-server-protocol.h"
#include "wlr-layer-shell-unstable-v1-server-protocol.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-server.h>
#include <xkbcommon/xkbcommon.h>

struct state { struct wl_resource *buf; bool fresh; uint32_t *px; int pw, ph, x, y, vw, vh, sw, sh; double a; };   // px: read out of the buffer at commit
struct surf {
    struct wl_resource *r, *frame[8];
    struct surf *under;             // a subsurface's parent
    struct state next, kept, up;    // asked for, waiting for the parent, on the screen
    int order, nframe;
    bool used;
};
static struct surf all[16];
static struct wl_display *dpy;
static struct wl_resource *layer, *keys, *mouse, *frac;
static struct surf *top;
static int W, H, orders;
static double SCALE, zero;
static bool told, acked, shown;
static uint32_t serial = 1;

static double ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6 - zero;
}
static void say(const char *f, ...) {
    va_list a;
    va_start(a, f);
    printf("%.1f ", ms());
    vprintf(f, a);
    printf("\n");
    fflush(stdout);
    va_end(a);
}
static void gone(struct wl_client *c, struct wl_resource *r) { wl_resource_destroy(r); }
static void nothing() {}
#define MAKE(iface, impl, data, die) ({ struct wl_resource *r_ = wl_resource_create(c, &iface, wl_resource_get_version(from), id); wl_resource_set_implementation(r_, impl, data, die); r_; })

// ---- surfaces
static void read_out(struct state *s) {
    struct wl_shm_buffer *b = s->buf ? wl_shm_buffer_get(s->buf) : NULL;
    s->px = NULL;
    if (!b) return;
    s->pw = wl_shm_buffer_get_width(b), s->ph = wl_shm_buffer_get_height(b);
    int stride = wl_shm_buffer_get_stride(b);
    bool solid = wl_shm_buffer_get_format(b) == WL_SHM_FORMAT_XRGB8888;
    s->px = malloc((size_t)s->pw * s->ph * 4);
    wl_shm_buffer_begin_access(b);
    for (int y = 0; y < s->ph; y++) memcpy(s->px + (size_t)y * s->pw, (char *)wl_shm_buffer_get_data(b) + (size_t)y * stride, (size_t)s->pw * 4);
    wl_shm_buffer_end_access(b);
    if (solid)
        for (size_t i = 0; i < (size_t)s->pw * s->ph; i++) s->px[i] |= 0xff000000;
    wl_buffer_send_release(s->buf);
    s->buf = NULL;
}
static void land(struct state *to, struct state *from) {      // to takes over what from asked for; the picture moves along once
    struct state was = *to;
    *to = *from;
    if (from->fresh) free(was.px);
    else to->px = was.px, to->pw = was.pw, to->ph = was.ph, to->fresh = was.fresh;
    from->fresh = false, from->px = NULL;
}
static int by_order(const void *a, const void *b) { return (*(struct surf *const *)a)->order - (*(struct surf *const *)b)->order; }
static int tick(void *d) {                       // the screen's own beat: 60 a second
    for (int i = 0; i < 16; i++) {
        for (int k = 0; k < all[i].nframe; k++) wl_callback_send_done(all[i].frame[k], (uint32_t)ms()), wl_resource_destroy(all[i].frame[k]);
        all[i].nframe = 0;
    }
    wl_event_source_timer_update(*(struct wl_event_source **)d, 16);
    return 0;
}
static void s_attach(struct wl_client *c, struct wl_resource *r, struct wl_resource *b, int32_t x, int32_t y) {
    struct surf *s = wl_resource_get_user_data(r);
    if (b && !wl_shm_buffer_get(b)) say("RULE a buffer that isn't shared memory");
    s->next.buf = b, s->next.fresh = true;
}
static void s_frame(struct wl_client *c, struct wl_resource *from, uint32_t id) {
    struct surf *s = wl_resource_get_user_data(from);
    struct wl_resource *r = wl_resource_create(c, &wl_callback_interface, 1, id);
    if (s->nframe < 8) s->frame[s->nframe++] = r;
    else say("RULE more frames asked for than shown");
}
static void s_commit(struct wl_client *c, struct wl_resource *r) {
    struct surf *s = wl_resource_get_user_data(r);
    // Halfpipe takes a new size only along with a buffer
    if (s->next.fresh) s->next.sw = s->next.vw, s->next.sh = s->next.vh, read_out(&s->next);
    else if (s->next.sw != s->next.vw || s->next.sh != s->next.vh) say("RULE a new size without its buffer");
    if (s->under) {
        land(&s->kept, &s->next);
        return;
    }
    if (s == top && !told) {
        if (s->next.px) wl_resource_post_error(layer, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE, "a picture before the first size");
        told = true;
        if (frac) wp_fractional_scale_v1_send_preferred_scale(frac, (uint32_t)lround(SCALE * 120));
        zwlr_layer_surface_v1_send_configure(layer, serial++, (uint32_t)W, (uint32_t)H);
        if (keys) {
            struct wl_array none;
            wl_array_init(&none);
            wl_keyboard_send_enter(keys, serial++, r, &none);
            wl_keyboard_send_modifiers(keys, serial++, 0, 0, 0, 0);
        }
        say("asked");
        return;
    }
    if (s == top && !acked && s->next.px) wl_resource_post_error(layer, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE, "a picture before the size was taken in");
    land(&s->up, &s->next);
    int up = 0, big = 0;
    for (int i = 0; i < 16; i++)
        if (all[i].used && all[i].under == s) {
            land(&all[i].up, &all[i].kept);
            if (all[i].up.px && all[i].up.a > 0) up++, big = all[i].up.pw > big ? all[i].up.pw : big;
        }
    if (up > 1 && !shown) shown = true, say("shown %d", big);
}
static const struct wl_surface_interface surface = {
    .destroy = gone, .attach = s_attach, .damage = nothing, .frame = s_frame, .set_opaque_region = nothing, .set_input_region = nothing, .commit = s_commit,
    .set_buffer_transform = nothing, .set_buffer_scale = nothing, .damage_buffer = nothing, .offset = nothing};
static void s_die(struct wl_resource *r) {
    struct surf *s = wl_resource_get_user_data(r);
    if (s == top) top = NULL;
    free(s->next.px), free(s->kept.px), free(s->up.px);
    memset(s, 0, sizeof *s);
}
static const struct wl_region_interface region = {gone, nothing, nothing};
static void c_surface(struct wl_client *c, struct wl_resource *from, uint32_t id) {
    int i = 0;
    while (all[i].used) i++;
    all[i] = (struct surf){.used = true, .order = orders++, .next.a = 1};
    all[i].r = MAKE(wl_surface_interface, &surface, &all[i], s_die);
}
static void c_region(struct wl_client *c, struct wl_resource *from, uint32_t id) { MAKE(wl_region_interface, &region, NULL, NULL); }
static const struct wl_compositor_interface compositor = {.create_surface = c_surface, .create_region = c_region};

static void sub_at(struct wl_client *c, struct wl_resource *r, int32_t x, int32_t y) {
    struct surf *s = wl_resource_get_user_data(r);
    s->next.x = x, s->next.y = y;
}
static const struct wl_subsurface_interface subsurface = {gone, sub_at, nothing, nothing, nothing, nothing};
static void sub_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *s, struct wl_resource *under) {
    ((struct surf *)wl_resource_get_user_data(s))->under = wl_resource_get_user_data(under);
    MAKE(wl_subsurface_interface, &subsurface, wl_resource_get_user_data(s), NULL);
}
static const struct wl_subcompositor_interface subcompositor = {gone, sub_get};

static void v_size(struct wl_client *c, struct wl_resource *r, int32_t w, int32_t h) {
    if ((w <= 0 || h <= 0) && (w != -1 || h != -1)) wl_resource_post_error(r, WP_VIEWPORT_ERROR_BAD_VALUE, "size %d x %d", w, h);
    struct surf *s = wl_resource_get_user_data(r);
    s->next.vw = w, s->next.vh = h;
}
static const struct wp_viewport_interface viewport = {gone, nothing, v_size};
static void v_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *s) { MAKE(wp_viewport_interface, &viewport, wl_resource_get_user_data(s), NULL); }
static const struct wp_viewporter_interface viewporter = {gone, v_get};

static void a_set(struct wl_client *c, struct wl_resource *r, uint32_t a) { ((struct surf *)wl_resource_get_user_data(r))->next.a = a / (double)UINT32_MAX; }
static const struct wp_alpha_modifier_surface_v1_interface fade = {gone, a_set};
static void a_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *s) { MAKE(wp_alpha_modifier_surface_v1_interface, &fade, wl_resource_get_user_data(s), NULL); }
static const struct wp_alpha_modifier_v1_interface fades = {gone, a_get};

static const struct wp_fractional_scale_v1_interface fraction = {gone};
static void f_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *s) { frac = MAKE(wp_fractional_scale_v1_interface, &fraction, NULL, NULL); }
static const struct wp_fractional_scale_manager_v1_interface fractions = {gone, f_get};

static void shape_set(struct wl_client *c, struct wl_resource *r, uint32_t n, uint32_t shape) { say("pointer %s", shape == WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_POINTER ? "hand" : "arrow"); }
static const struct wp_cursor_shape_device_v1_interface shaper = {gone, shape_set};
static void shape_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *p) { MAKE(wp_cursor_shape_device_v1_interface, &shaper, NULL, NULL); }
static const struct wp_cursor_shape_manager_v1_interface shapes = {gone, shape_get, nothing};

// ---- the layer
static void l_anchor(struct wl_client *c, struct wl_resource *r, uint32_t a) { if (a != 15) say("RULE not held to all four sides"); }
static void l_keys(struct wl_client *c, struct wl_resource *r, uint32_t k) { if (k != 1) say("RULE keys not asked for"); }
static void l_ack(struct wl_client *c, struct wl_resource *r, uint32_t n) { acked = true; }
static void l_die(struct wl_resource *r) {
    layer = NULL;
    say("closed");
}
static const struct zwlr_layer_surface_v1_interface layer_surface = {
    .set_size = nothing, .set_anchor = l_anchor, .set_exclusive_zone = nothing, .set_margin = nothing, .set_keyboard_interactivity = l_keys,
    .get_popup = nothing, .ack_configure = l_ack, .destroy = gone, .set_layer = nothing, .set_exclusive_edge = nothing};
static void l_get(struct wl_client *c, struct wl_resource *from, uint32_t id, struct wl_resource *s, struct wl_resource *o, uint32_t where, const char *name) {
    top = wl_resource_get_user_data(s);
    told = acked = shown = false;
    layer = MAKE(zwlr_layer_surface_v1_interface, &layer_surface, NULL, l_die);
    if (where != ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY || strcmp(name, "hyprbro-peek")) say("RULE layer %u named %s", where, name);
}
static const struct zwlr_layer_shell_v1_interface shell = {l_get, gone};

// ---- keys and pointer
static void key_die(struct wl_resource *r) { keys = NULL; }
static void mouse_die(struct wl_resource *r) { mouse = NULL; }
static const struct wl_keyboard_interface keyboard = {gone};
static const struct wl_pointer_interface pointer = {nothing, gone};
static void seat_keys(struct wl_client *c, struct wl_resource *from, uint32_t id) {
    keys = MAKE(wl_keyboard_interface, &keyboard, NULL, key_die);
    struct xkb_context *x = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_keymap *m = xkb_keymap_new_from_names(x, &(struct xkb_rule_names){.layout = "us"}, XKB_KEYMAP_COMPILE_NO_FLAGS);
    char *t = xkb_keymap_get_as_string(m, XKB_KEYMAP_FORMAT_TEXT_V1);
    int fd = memfd_create("keymap", MFD_CLOEXEC);
    size_t n = strlen(t) + 1;
    if (write(fd, t, n) == (ssize_t)n) wl_keyboard_send_keymap(keys, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)n);
    close(fd), free(t), xkb_keymap_unref(m), xkb_context_unref(x);
    wl_keyboard_send_repeat_info(keys, 25, 300);
}
static void seat_mouse(struct wl_client *c, struct wl_resource *from, uint32_t id) { mouse = MAKE(wl_pointer_interface, &pointer, NULL, mouse_die); }
static const struct wl_seat_interface seat = {seat_mouse, seat_keys, nothing, gone};

static void on_bind(struct wl_client *c, void *d, uint32_t ver, uint32_t id) {
    const struct { const struct wl_interface *i; const void *impl; } *g = d;
    struct wl_resource *r = wl_resource_create(c, g->i, (int)ver, id);
    wl_resource_set_implementation(r, g->impl, NULL, NULL);
    if (g->i == &wl_seat_interface) wl_seat_send_capabilities(r, WL_SEAT_CAPABILITY_KEYBOARD | WL_SEAT_CAPABILITY_POINTER);
}

// ---- what is on the screen, put together the way a compositor does it
static void shot(const char *file) {
    int w = (int)lround(W * SCALE), h = (int)lround(H * SCALE);
    float *out = calloc((size_t)w * h * 3, sizeof *out);
    for (size_t i = 0; i < (size_t)w * h; i++) out[i * 3] = .13f, out[i * 3 + 1] = .2f, out[i * 3 + 2] = .33f;
    struct surf *o[16];
    size_t n = 0;
    for (int i = 0; i < 16; i++)
        if (all[i].used && all[i].up.px && (&all[i] == top || all[i].under == top)) o[n++] = &all[i];
    qsort(o, n, sizeof *o, by_order);
    for (size_t k = 0; k < n; k++) {
        struct surf *s = o[k];
        int vw = s->up.vw > 0 ? s->up.vw : s->up.pw, vh = s->up.vh > 0 ? s->up.vh : s->up.ph;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                double u = ((x + .5) / SCALE - s->up.x) / vw, v = ((y + .5) / SCALE - s->up.y) / vh;
                if (u < 0 || v < 0 || u >= 1 || v >= 1) continue;
                uint32_t p = s->up.px[(size_t)(v * s->up.ph) * s->up.pw + (size_t)(u * s->up.pw)];
                float a = (p >> 24) / 255.f * (float)s->up.a, *q = out + ((size_t)y * w + x) * 3;
                for (int i = 0; i < 3; i++) q[i] = q[i] * (1 - a) + ((p >> (16 - 8 * i)) & 255) / 255.f * (float)s->up.a;
            }
    }
    FILE *f = fopen(file, "wb");
    fprintf(f, "P6\n%d %d\n255\n", w, h);
    for (size_t i = 0; i < (size_t)w * h * 3; i++) fputc((int)(fminf(out[i], 1) * 255 + .5f), f);
    fclose(f), free(out);
    say("shot %zu", n);
}
static int on_word(int fd, uint32_t mask, void *d) {
    static char in[4096];
    static size_t have;
    ssize_t n = read(fd, in + have, sizeof in - have - 1);
    if (n <= 0) return wl_display_terminate(dpy), 0;
    have += (size_t)n, in[have] = 0;
    for (char *e; (e = strchr(in, '\n')); memmove(in, e + 1, have + 1 - (size_t)(e + 1 - in)), have -= (size_t)(e + 1 - in)) {
        char file[512];
        int a, b;
        double x, y;
        *e = 0;
        uint32_t t = (uint32_t)ms();
        if (!strcmp(in, "clock")) zero += ms();
        else if (sscanf(in, "shot %511[^\n]", file) == 1) shot(file);
        else if (!strcmp(in, "quit")) wl_display_terminate(dpy);
        else if (!top) say("nobody for: %s", in);
        else if (sscanf(in, "key %d %d", &a, &b) == 2 && keys) wl_keyboard_send_key(keys, serial++, t, (uint32_t)a, (uint32_t)b);
        else if (sscanf(in, "held %d", &a) == 1 && keys) {
            struct wl_array h;
            wl_array_init(&h);
            *(uint32_t *)wl_array_add(&h, 4) = (uint32_t)a;
            wl_keyboard_send_leave(keys, serial++, top->r), wl_keyboard_send_enter(keys, serial++, top->r, &h);
            wl_array_release(&h);
        } else if (sscanf(in, "move %lf %lf", &x, &y) == 2 && mouse) {
            static struct wl_resource *over;
            if (over != mouse) wl_pointer_send_enter(mouse, serial++, top->r, wl_fixed_from_double(x), wl_fixed_from_double(y)), over = mouse;
            else wl_pointer_send_motion(mouse, t, wl_fixed_from_double(x), wl_fixed_from_double(y));
            wl_pointer_send_frame(mouse);
        } else if (!strcmp(in, "press") && mouse) {
            wl_pointer_send_button(mouse, serial++, t, 0x110, 1), wl_pointer_send_button(mouse, serial++, t, 0x110, 0), wl_pointer_send_frame(mouse);
        } else if (sscanf(in, "wheel %lf", &x) == 1 && mouse) wl_pointer_send_axis(mouse, t, WL_POINTER_AXIS_VERTICAL_SCROLL, wl_fixed_from_double(x)), wl_pointer_send_frame(mouse);
        else say("RULE no such word, or no keys and pointer were taken: %s", in);
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 4 || sscanf(argv[1], "%dx%d", &W, &H) != 2) return 64;
    SCALE = atof(argv[2]);
    dpy = wl_display_create();
    if (wl_display_add_socket(dpy, argv[3]) < 0) return 1;
    wl_display_init_shm(dpy);
    static const struct { const struct wl_interface *i; const void *impl; } g[] = {
        {&wl_compositor_interface, &compositor}, {&wl_subcompositor_interface, &subcompositor}, {&wl_seat_interface, &seat},
        {&zwlr_layer_shell_v1_interface, &shell}, {&wp_viewporter_interface, &viewporter}, {&wp_alpha_modifier_v1_interface, &fades},
        {&wp_fractional_scale_manager_v1_interface, &fractions}, {&wp_cursor_shape_manager_v1_interface, &shapes}};
    const int ver[] = {6, 1, 5, 4, 1, 1, 1, 1};
    for (size_t i = 0; i < sizeof g / sizeof *g; i++) wl_global_create(dpy, g[i].i, ver[i], (void *)&g[i], on_bind);
    struct wl_event_loop *l = wl_display_get_event_loop(dpy);
    static struct wl_event_source *beat;
    beat = wl_event_loop_add_timer(l, tick, &beat);
    wl_event_source_timer_update(beat, 16);
    wl_event_loop_add_fd(l, 0, WL_EVENT_READABLE, on_word, NULL);
    say("up");
    wl_display_run(dpy);
    wl_display_destroy_clients(dpy);
    wl_display_destroy(dpy);
    return 0;
}
