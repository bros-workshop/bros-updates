// pretend.c - the few parts of a compositor the program talks to, with one app in front. It draws nothing.
//   stdin:  box PURPOSE HINT TEXT-BEFORE | nobox | press KEYCODE | go   (go: answer the first input method now)
//   stdout: sign layer|popup | box TEXT | keys TEXT | yours KEYCODE STATE | grab on|off | shortcut KEYCODE
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "input-method-unstable-v2-server-protocol.h"
#include "viewporter-server-protocol.h"
#include "virtual-keyboard-unstable-v1-server-protocol.h"
#include "wlr-layer-shell-unstable-v1-server-protocol.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-server.h>
#include <xkbcommon/xkbcommon.h>

static struct wl_display *display;
static struct wl_resource *method, *grab;
static struct { bool on; int purpose, hint; char before[256]; } box;
static struct wl_list callbacks;
static int serial;

static void gone(struct wl_client *c, struct wl_resource *r) { wl_resource_destroy(r); }
static void none() {}
static struct wl_resource *make(struct wl_client *c, const struct wl_interface *i, int v, uint32_t id, const void *does, void *data, wl_resource_destroy_func_t end) {
    struct wl_resource *r = wl_resource_create(c, i, v, id);
    wl_resource_set_implementation(r, does, data, end);
    return r;
}

// surfaces: attach and commit are enough to say a sign was shown
struct surface { struct wl_resource *buffer; const char *role; bool told; };
static void s_attach(struct wl_client *c, struct wl_resource *r, struct wl_resource *b, int x, int y) { ((struct surface *)wl_resource_get_user_data(r))->buffer = b; }
static void cb_end(struct wl_resource *r) { wl_list_remove(wl_resource_get_link(r)); }
static void s_frame(struct wl_client *c, struct wl_resource *r, uint32_t id) {
    struct wl_resource *cb = wl_resource_create(c, &wl_callback_interface, 1, id);
    wl_resource_set_implementation(cb, NULL, NULL, cb_end), wl_list_insert(&callbacks, wl_resource_get_link(cb));
}
static void s_commit(struct wl_client *c, struct wl_resource *r) {
    struct surface *s = wl_resource_get_user_data(r);
    if (!s->buffer) return;
    if (!s->told) printf("sign %s\n", s->role), s->told = true;
    wl_buffer_send_release(s->buffer), s->buffer = NULL;
}
static const struct wl_surface_interface surface_does = {gone, s_attach, (void *)none, s_frame, (void *)none, (void *)none, s_commit, (void *)none, (void *)none, (void *)none, (void *)none, (void *)none};
static void s_end(struct wl_resource *r) { free(wl_resource_get_user_data(r)); }
static void c_surface(struct wl_client *c, struct wl_resource *r, uint32_t id) {
    struct surface *s = calloc(1, sizeof *s);
    s->role = "nothing", make(c, &wl_surface_interface, 4, id, &surface_does, s, s_end);
}
static const struct wl_region_interface region_does = {gone, (void *)none, (void *)none};
static void c_region(struct wl_client *c, struct wl_resource *r, uint32_t id) { make(c, &wl_region_interface, 1, id, &region_does, NULL, NULL); }
static const struct wl_compositor_interface compositor_does = {c_surface, c_region};

static const struct wp_viewport_interface viewport_does = {gone, (void *)none, (void *)none};
static void v_get(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *s) { make(c, &wp_viewport_interface, 1, id, &viewport_does, NULL, NULL); }
static const struct wp_viewporter_interface viewporter_does = {gone, v_get};

static const struct zwlr_layer_surface_v1_interface layer_does = {(void *)none, (void *)none, (void *)none, (void *)none, (void *)none, (void *)none, (void *)none, gone, (void *)none};
static void l_get(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *s, struct wl_resource *o, uint32_t layer, const char *name) {
    ((struct surface *)wl_resource_get_user_data(s))->role = "layer";
    zwlr_layer_surface_v1_send_configure(make(c, &zwlr_layer_surface_v1_interface, 1, id, &layer_does, NULL, NULL), ++serial, 540, 100);
}
static const struct zwlr_layer_shell_v1_interface shell_does = {l_get, gone};

static const struct wl_seat_interface seat_does = {(void *)none, (void *)none, (void *)none, gone};

// the input method
static char committing[8192];
static void tell_box(void) {
    if (!method) return;
    if (box.on) {
        zwp_input_method_v2_send_activate(method);
        zwp_input_method_v2_send_surrounding_text(method, box.before, strlen(box.before), strlen(box.before));
        zwp_input_method_v2_send_content_type(method, box.hint, box.purpose);
    } else
        zwp_input_method_v2_send_deactivate(method);
    zwp_input_method_v2_send_done(method);
}
static void m_string(struct wl_client *c, struct wl_resource *r, const char *text) { snprintf(committing, sizeof committing, "%s", text); }
static void m_commit(struct wl_client *c, struct wl_resource *r, uint32_t n) {
    printf("box ");
    for (char *p = committing; *p; p++) if (*p == '\n') printf("\\n"); else putchar(*p);
    printf("\n"), committing[0] = 0;
}
static const struct zwp_input_popup_surface_v2_interface popup_does = {gone};
static void m_popup(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *s) {
    ((struct surface *)wl_resource_get_user_data(s))->role = "popup";
    zwp_input_popup_surface_v2_send_text_input_rectangle(make(c, &zwp_input_popup_surface_v2_interface, 1, id, &popup_does, NULL, NULL), 0, -18, 2, 18);
}
static void g_end(struct wl_resource *r) { grab = NULL, printf("grab off\n"); }
static const struct zwp_input_method_keyboard_grab_v2_interface grab_does = {gone};
static void m_grab(struct wl_client *c, struct wl_resource *r, uint32_t id) {
    grab = make(c, &zwp_input_method_keyboard_grab_v2_interface, 1, id, &grab_does, NULL, g_end), printf("grab on\n");
    struct xkb_context *x = xkb_context_new(0);
    struct xkb_keymap *map = xkb_keymap_new_from_names(x, &(struct xkb_rule_names){.layout = "fr"}, 0);
    char *text = xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1);
    int fd = memfd_create("keys", MFD_CLOEXEC);
    if (write(fd, text, strlen(text) + 1) < 0) abort();
    zwp_input_method_keyboard_grab_v2_send_keymap(grab, 1, fd, strlen(text) + 1), close(fd), free(text);
    zwp_input_method_keyboard_grab_v2_send_modifiers(grab, ++serial, 64, 0, 0, 0);     // Super is still down
}
static void m_end(struct wl_resource *r) { method = NULL; }
static const struct zwp_input_method_v2_interface method_does = {m_string, (void *)none, (void *)none, m_commit, m_popup, m_grab, gone};
static void mm_get(struct wl_client *c, struct wl_resource *r, struct wl_resource *seat, uint32_t id) {
    method = make(c, &zwp_input_method_v2_interface, 1, id, &method_does, NULL, m_end);
    if (box.on) tell_box();
}
static const struct zwp_input_method_manager_v2_interface methods_does = {mm_get, gone};

// virtual keyboards: what the app in front would read
struct keyboard { struct xkb_state *state; bool yours; };
static int keyboards;
static void k_keymap(struct wl_client *c, struct wl_resource *r, uint32_t format, int fd, uint32_t size) {
    struct keyboard *k = wl_resource_get_user_data(r);
    char *text = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    struct xkb_keymap *map = xkb_keymap_new_from_string(xkb_context_new(0), text, XKB_KEYMAP_FORMAT_TEXT_V1, 0);
    k->state = xkb_state_new(map), munmap(text, size), close(fd);
}
static void k_key(struct wl_client *c, struct wl_resource *r, uint32_t time, uint32_t key, uint32_t state) {
    struct keyboard *k = wl_resource_get_user_data(r);
    char text[16] = "";
    if (!grab) printf("shortcut %u\n", key);    // without the grab, the desktop's shortcuts would see this key
    if (k->yours) { printf("yours %u %u\n", key, state); return; }
    if (state) xkb_state_key_get_utf8(k->state, key + 8, text, sizeof text);
    if (*text) printf("key %s\n", text);
}
static void k_mods(struct wl_client *c, struct wl_resource *r, uint32_t held, uint32_t latched, uint32_t locked, uint32_t group) {
    struct keyboard *k = wl_resource_get_user_data(r);
    if (k->state) xkb_state_update_mask(k->state, held, latched, locked, 0, 0, group);
}
static const struct zwp_virtual_keyboard_v1_interface keyboard_does = {k_keymap, k_key, k_mods, gone};
static void kk_get(struct wl_client *c, struct wl_resource *r, struct wl_resource *seat, uint32_t id) {
    struct keyboard *k = calloc(1, sizeof *k);
    k->yours = keyboards++ & 1, make(c, &zwp_virtual_keyboard_v1_interface, 1, id, &keyboard_does, k, s_end);
}
static const struct zwp_virtual_keyboard_manager_v1_interface keyboards_does = {kk_get, gone};

static void bind(struct wl_client *c, void *data, uint32_t v, uint32_t id) {
    const struct wl_interface *i = data;
    const void *does = i == &wl_compositor_interface ? (void *)&compositor_does : i == &wp_viewporter_interface ? (void *)&viewporter_does
                       : i == &zwlr_layer_shell_v1_interface ? (void *)&shell_does : i == &wl_seat_interface ? (void *)&seat_does
                       : i == &zwp_input_method_manager_v2_interface ? (void *)&methods_does : (void *)&keyboards_does;
    make(c, i, v, id, does, NULL, NULL);
}
static struct wl_event_source *clock_source;
static int tick(void *data) {
    struct wl_resource *r, *next;
    wl_resource_for_each_safe(r, next, &callbacks) wl_callback_send_done(r, 0), wl_resource_destroy(r);
    wl_event_source_timer_update(clock_source, 16);
    return 0;
}
static int order(int fd, uint32_t mask, void *data) {
    static char text[4096];
    static size_t have;
    ssize_t n = read(fd, text + have, sizeof text - 1 - have);
    if (n <= 0) { wl_display_terminate(display); return 0; }
    have += n, text[have] = 0;
    char *at = text, *end;
    for (; (end = strchr(at, '\n')); at = end + 1) {
        *end = 0;
        int key, used = 0;
        if (sscanf(at, "box %d %d%n", &box.purpose, &box.hint, &used) == 2) box.on = true, snprintf(box.before, sizeof box.before, "%s", at + used + (at[used] == ' ')), tell_box();
        else if (!strcmp(at, "nobox")) box.on = false, tell_box();
        else if (sscanf(at, "press %d", &key) == 1 && grab) zwp_input_method_keyboard_grab_v2_send_key(grab, ++serial, 0, key, 1), zwp_input_method_keyboard_grab_v2_send_key(grab, ++serial, 0, key, 0);
    }
    have = strlen(at), memmove(text, at, have + 1);
    return 0;
}
int main(void) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    display = wl_display_create(), wl_list_init(&callbacks);
    const char *name = wl_display_add_socket_auto(display);
    if (!name) return 1;
    wl_display_init_shm(display);
    static const struct wl_interface *all[] = {&wl_compositor_interface, &wp_viewporter_interface, &zwlr_layer_shell_v1_interface, &wl_seat_interface,
                                               &zwp_input_method_manager_v2_interface, &zwp_virtual_keyboard_manager_v1_interface};
    for (int i = 0; i < 6; i++) wl_global_create(display, all[i], i ? 1 : 4, (void *)all[i], bind);
    struct wl_event_loop *loop = wl_display_get_event_loop(display);
    wl_event_loop_add_fd(loop, 0, WL_EVENT_READABLE, order, NULL);
    clock_source = wl_event_loop_add_timer(loop, tick, NULL), tick(NULL);
    printf("ready %s\n", name);
    wl_display_run(display);
}
