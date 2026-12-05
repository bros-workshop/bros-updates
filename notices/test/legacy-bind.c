// Sends Super+Shift+Left to the explicitly selected private test compositor.
#define _GNU_SOURCE
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>
#include "test-keyboard.h"

static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *keyboard_manager;

static void global(void *data, struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
    (void)data;
    (void)version;
    if (!strcmp(interface, wl_seat_interface.name))
        seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
    if (!strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name))
        keyboard_manager = wl_registry_bind(registry, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}

static void remove_global(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data;
    (void)registry;
    (void)name;
}

int main(void)
{
    const char *runtime = getenv("XDG_RUNTIME_DIR");
    const char *display_name = getenv("WAYLAND_DISPLAY");
    if (!runtime || !display_name || strncmp(runtime, "/proc/", 6) || strchr(display_name, '/'))
        return 1;

    struct wl_display *display = wl_display_connect(display_name);
    if (!display)
        return 1;

    const struct wl_registry_listener listener = {.global = global, .global_remove = remove_global};
    wl_registry_add_listener(wl_display_get_registry(display), &listener, NULL);
    if (wl_display_roundtrip(display) < 0 || !seat || !keyboard_manager)
        return 1;

    struct xkb_context *context = xkb_context_new(0);
    const struct xkb_rule_names names = {.layout = "us"};
    struct xkb_keymap *keymap = context ? xkb_keymap_new_from_names(context, &names, 0) : NULL;
    if (!keymap)
        return 1;

    char *serialized = xkb_keymap_get_as_string(keymap, XKB_KEYMAP_FORMAT_TEXT_V1);
    if (!serialized)
        return 1;

    const size_t len = strlen(serialized) + 1;
    const int fd = memfd_create("notices-test-keymap", MFD_CLOEXEC);
    if (fd < 0 || write(fd, serialized, len) != (ssize_t)len)
        return 1;

    struct zwp_virtual_keyboard_v1 *keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(keyboard_manager, seat);
    zwp_virtual_keyboard_v1_keymap(keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, len);
    close(fd);
    const uint32_t mods = (1u << xkb_keymap_mod_get_index(keymap, XKB_MOD_NAME_LOGO)) |
                          (1u << xkb_keymap_mod_get_index(keymap, XKB_MOD_NAME_SHIFT));
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    const uint32_t timestamp = now.tv_sec * 1000 + now.tv_nsec / 1000000;
    zwp_virtual_keyboard_v1_modifiers(keyboard, mods, 0, 0, 0);
    zwp_virtual_keyboard_v1_key(keyboard, timestamp, KEY_LEFT, WL_KEYBOARD_KEY_STATE_PRESSED);
    wl_display_roundtrip(display);
    zwp_virtual_keyboard_v1_key(keyboard, timestamp + 25, KEY_LEFT, WL_KEYBOARD_KEY_STATE_RELEASED);
    zwp_virtual_keyboard_v1_modifiers(keyboard, 0, 0, 0, 0);
    wl_display_roundtrip(display);
    free(serialized);
    xkb_keymap_unref(keymap);
    xkb_context_unref(context);
    wl_display_disconnect(display);
    return 0;
}
