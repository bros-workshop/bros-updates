// speakeasy - hold a key, talk, and the words are in the box. One press, one run of this program.
// It draws the sign and puts the words in. The microphone and the speech model belong to ears.py, which outlives a
// press by a short while. The two talk in lines over a socket in the runtime folder.
//   to the ears:   warm | hold | release KIND TAIL | drop
//   from the ears: open | level 0..100 | words TEXT | full | final TEXT | none | sorry TEXT | kit TEXT | getting TEXT
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "desk.h"
#include "sign.h"

#include "cursor-shape-v1-client-protocol.h"
#include "fractional-scale-v1-client-protocol.h"
#include "input-method-unstable-v2-client-protocol.h"
#include "text-input-unstable-v3-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "virtual-keyboard-unstable-v1-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

#define KEY "bro-speakeasy-key"
#define ESCAPE "bro-speakeasy-escape"
enum { BUFFERS = 3, KEYS_WAITING = 256, WORDS = 1 << 16 };
static const double ASK_FOR = 120, TAP = .35, LINGER = 2.6;

struct picture { struct wl_buffer *buffer; void *pixels; size_t size; int w, h; bool busy; };

static struct {
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct wl_seat *seat;
    struct wl_pointer *pointer;
    struct zwlr_layer_shell_v1 *shell;
    struct zwp_input_method_manager_v2 *methods;
    struct zwp_virtual_keyboard_manager_v1 *keyboards;
    struct wp_viewporter *viewporter;
    struct wp_fractional_scale_manager_v1 *scales;
    struct wp_cursor_shape_manager_v1 *shapes;

    // the box in focus, as its app describes it
    struct zwp_input_method_v2 *method;
    bool taken;             // another input method has the desk
    bool active, activating;
    uint32_t dones, purpose, hint, purpose_next, hint_next;
    char before[64], before_next[64];   // the last few letters in front of the cursor
    bool had_box;           // there was one when the key went down

    // the sign
    struct wl_surface *surface;
    struct zwlr_layer_surface_v1 *layer;
    struct zwp_input_popup_surface_v2 *popup;
    struct wp_viewport *viewport;
    struct wp_fractional_scale_v1 *fraction;
    struct wl_callback *frame;
    struct picture pictures[BUFFERS];
    double scale, caret;    // where the text cursor is on our surface
    bool ready, seen;
    struct sign sign;
    struct sign_theme theme;
    double level, drawn_at;
    double px, py;

    // the press
    struct window window;
    bool moved, down, asked, forced, leaving, held;
    double pressed_at, state_at, leave_at;
    int events, ears, watch;
    bool said_hold, full;    // full: a minute is up and the microphone is closed, but the key is still down
    double ears_at;         // when to try them again
    bool ears_started;
    char heard[1 << 17];    // from the ears, up to the last whole line
    size_t have;
    char *text;             // the words, until they have a place
    char *shown_words;
    char line[256];
    double getting;         // since when it shows the speech kit coming in
    const char *why;
    bool kit;               // the question is about the speech kit, not about a place
    const char *key;        // the key's name, as this desktop has it
} a;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
static const char *runtime_path(const char *name) {
    static char path[2][512];
    static int turn;
    turn ^= 1;
    snprintf(path[turn], sizeof path[turn], "%s/%s", getenv("XDG_RUNTIME_DIR"), name);
    return path[turn];
}

// ------------------------------------------------------------------------------------------------ the ears

static void tell(const char *format, ...) {
    char line[512];
    va_list v;
    va_start(v, format);
    int n = vsnprintf(line, sizeof line - 1, format, v);
    va_end(v);
    if (a.ears < 0 || n < 0 || n >= (int)sizeof line - 1) return;
    line[n++] = '\n';
    if (send(a.ears, line, n, MSG_NOSIGNAL | MSG_DONTWAIT) != n) close(a.ears), a.ears = -1;
}

static bool ears_reach(void) {
    struct sockaddr_un to = {.sun_family = AF_UNIX};
    snprintf(to.sun_path, sizeof to.sun_path, "%s", runtime_path("bro-speakeasy.sock"));
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (s < 0 || connect(s, (struct sockaddr *)&to, sizeof to)) {
        if (s >= 0) close(s);
        return false;
    }
    a.ears = s;
    tell("warm");
    return true;
}

static void ears_start(void) {
    a.ears_started = true;
    if (fork()) return;     // our own children are nobody's business after this
    setsid();
    const char *test = getenv("SPEAKEASY_EARS"), *root = getenv("HYPRBRO_ROOT"), *home = getenv("HOME");
    char base[512], run[600], program[600];
    if (root && *root) snprintf(base, sizeof base, "%s", root);
    else snprintf(base, sizeof base, "%s/.local/lib/hyprbro/release/current", home ? home : "/nowhere");
    setenv("HYPRBRO_ROOT", base, 1);
    snprintf(run, sizeof run, "%s/core/lib/run.py", base), snprintf(program, sizeof program, "%s/speakeasy/ears.py", base);
    int none = open("/dev/null", O_RDWR);
    dup2(none, 0), dup2(none, 1), dup2(none, 2);
    if (test) execl(test, test, (char *)NULL);
    else execlp("python3", "python3", "-ISB", run, program, (char *)NULL);
    _exit(127);
}

// ------------------------------------------------------------------------------------------------ states

static void enter(enum sign_state state, const char *say) {
    a.sign.state = state, a.state_at = now();
    a.sign.say = say;
}
static void leave_after(double wait) { a.leaving = true, a.leave_at = now() + wait; }
static void sorry(const char *say) {
    tell("drop");
    a.sign.words = NULL;
    snprintf(a.line, sizeof a.line, "%s", say);
    enter(SIGN_SORRY, a.line), leave_after(LINGER);
}
static void hint(const char *say) {
    a.sign.words = NULL;
    enter(SIGN_READY, say), leave_after(LINGER);
}
static bool password(void) {
    return a.active && (a.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_PASSWORD || a.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_PIN ||
                        a.hint & (ZWP_TEXT_INPUT_V3_CONTENT_HINT_HIDDEN_TEXT | ZWP_TEXT_INPUT_V3_CONTENT_HINT_SENSITIVE_DATA));
}
#define NO_SECRETS "That’s a password box. Fingers only."

// ------------------------------------------------------------------------------------------------ the box in focus

static void m_activate(void *d, struct zwp_input_method_v2 *m) {
    a.activating = true, a.purpose_next = a.hint_next = 0, a.before_next[0] = 0;
}
static void m_deactivate(void *d, struct zwp_input_method_v2 *m) { a.activating = false; }
static void m_surrounding(void *d, struct zwp_input_method_v2 *m, const char *text, uint32_t cursor, uint32_t anchor) {
    size_t end = strnlen(text, cursor < anchor ? cursor : anchor), from = end > 24 ? end - 24 : 0;
    while (from < end && (text[from] & 0xc0) == 0x80) from++;
    snprintf(a.before_next, sizeof a.before_next, "%.*s", (int)(end - from), text + from);
}
static void m_cause(void *d, struct zwp_input_method_v2 *m, uint32_t cause) {}
static void m_content(void *d, struct zwp_input_method_v2 *m, uint32_t hint, uint32_t purpose) { a.hint_next = hint, a.purpose_next = purpose; }
static void m_done(void *d, struct zwp_input_method_v2 *m) {
    a.dones++, a.active = a.activating, a.purpose = a.purpose_next, a.hint = a.hint_next;
    memcpy(a.before, a.before_next, sizeof a.before);
}
static void m_unavailable(void *d, struct zwp_input_method_v2 *m) { a.taken = true; }
static const struct zwp_input_method_v2_listener method_events = {m_activate, m_deactivate, m_surrounding, m_cause, m_content, m_done, m_unavailable};

// ------------------------------------------------------------------------------------------------ typing by keys

struct waiting { uint32_t time, key, state; };
static struct {
    struct zwp_virtual_keyboard_v1 *yours;      // a keyboard with your own layout, for keys you press meanwhile
    struct waiting keys[KEYS_WAITING];
    int n;
    uint32_t mods[4];
} g;

static void g_keymap(void *d, struct zwp_input_method_keyboard_grab_v2 *k, uint32_t format, int32_t fd, uint32_t size) {
    if (g.yours) zwp_virtual_keyboard_v1_keymap(g.yours, format, fd, size), wl_display_flush(a.display);
    close(fd);
}
static void g_key(void *d, struct zwp_input_method_keyboard_grab_v2 *k, uint32_t serial, uint32_t time, uint32_t key, uint32_t state) {
    if (g.n < KEYS_WAITING) g.keys[g.n++] = (struct waiting){time, key, state};
}
static void g_mods(void *d, struct zwp_input_method_keyboard_grab_v2 *k, uint32_t serial, uint32_t held, uint32_t latched, uint32_t locked, uint32_t group) {
    memcpy(g.mods, (uint32_t[]){held, latched, locked, group}, sizeof g.mods);
}
static void g_repeat(void *d, struct zwp_input_method_keyboard_grab_v2 *k, int32_t rate, int32_t delay) {}
static const struct zwp_input_method_keyboard_grab_v2_listener grab_events = {g_keymap, g_key, g_mods, g_repeat};

struct stroke { uint32_t key; bool shift; };
static struct stroke strokes[128];

static int keymap_file(size_t *size) {
    struct xkb_context *x = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_rule_names names = {.rules = "evdev", .model = "pc105", .layout = "us", .options = ""};
    struct xkb_keymap *map = x ? xkb_keymap_new_from_names(x, &names, XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
    char *text = map ? xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1) : NULL;
    int fd = text ? memfd_create("speakeasy-keys", MFD_CLOEXEC) : -1;
    if (fd >= 0) {
        *size = strlen(text) + 1;
        if (write(fd, text, *size) != (ssize_t)*size) close(fd), fd = -1;
        // Only the main block: a key there never means Escape, Enter, Tab or a media button.
        for (xkb_keycode_t code = 8 + KEY_1; code <= 8 + KEY_SPACE; code++)
            for (int shift = 1; shift >= 0; shift--) {
                const xkb_keysym_t *syms;
                if (xkb_keymap_key_get_syms_by_level(map, code, 0, shift, &syms) != 1) continue;
                uint32_t letter = xkb_keysym_to_utf32(syms[0]);
                if (letter >= 32 && letter < 127) strokes[letter] = (struct stroke){code - 8, shift};
            }
    }
    free(text), xkb_keymap_unref(map), xkb_context_unref(x);
    return fd;
}

// Returns how many bytes went in. It stops the moment another window comes to the front.
static size_t type_keys(const char *text) {
    size_t size = 0, at = 0, length = strlen(text);
    int fd = keymap_file(&size);
    if (fd < 0) return 0;
    alarm(6);   // while this runs your keys wait for us. If it ever hangs, the system ends it and the keys are yours.
    memset(&g, 0, sizeof g);
    struct zwp_virtual_keyboard_v1 *ours = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(a.keyboards, a.seat);
    g.yours = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(a.keyboards, a.seat);
    zwp_virtual_keyboard_v1_keymap(ours, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, size);
    struct zwp_input_method_keyboard_grab_v2 *grab = zwp_input_method_v2_grab_keyboard(a.method);
    zwp_input_method_keyboard_grab_v2_add_listener(grab, &grab_events, NULL);
    wl_display_roundtrip(a.display);
    close(fd);
    zwp_virtual_keyboard_v1_modifiers(ours, 0, 0, 0, 0);
    bool shift = false;
    uint32_t time = 0;
    while (at < length) {
        desk_watch(a.events, &a.window, &a.moved);
        if (a.moved) break;
        // A few at a time: a game reads its keys once a frame, and a full pipe would cost it its connection.
        for (int i = 0; i < 6 && at < length; i++, at++) {
            unsigned char letter = text[at];
            struct stroke s = letter < 128 ? strokes[letter] : (struct stroke){0};
            if (!s.key) continue;
            if (s.shift != shift) {
                zwp_virtual_keyboard_v1_key(ours, time++, KEY_LEFTSHIFT, s.shift);
                zwp_virtual_keyboard_v1_modifiers(ours, s.shift ? 1 : 0, 0, 0, 0), shift = s.shift;
            }
            zwp_virtual_keyboard_v1_key(ours, time++, s.key, WL_KEYBOARD_KEY_STATE_PRESSED);
            zwp_virtual_keyboard_v1_key(ours, time++, s.key, WL_KEYBOARD_KEY_STATE_RELEASED);
        }
        if (wl_display_roundtrip(a.display) < 0) break;
        usleep(2000);
    }
    if (shift) zwp_virtual_keyboard_v1_key(ours, time++, KEY_LEFTSHIFT, 0);
    zwp_virtual_keyboard_v1_modifiers(ours, 0, 0, 0, 0);
    // What you pressed in the meantime comes after, in your own layout and in order.
    for (int i = 0; i < g.n; i++) zwp_virtual_keyboard_v1_key(g.yours, g.keys[i].time, g.keys[i].key, g.keys[i].state);
    zwp_virtual_keyboard_v1_modifiers(g.yours, g.mods[0], g.mods[1], g.mods[2], g.mods[3]);
    g.n = 0;
    wl_display_roundtrip(a.display);
    for (int i = 0; i < g.n; i++) zwp_virtual_keyboard_v1_key(g.yours, g.keys[i].time, g.keys[i].key, g.keys[i].state);
    zwp_input_method_keyboard_grab_v2_release(grab);
    zwp_virtual_keyboard_v1_destroy(ours), zwp_virtual_keyboard_v1_destroy(g.yours), g.yours = NULL;
    wl_display_roundtrip(a.display);
    alarm(0);
    return at;
}

// ------------------------------------------------------------------------------------------------ putting the words in

static void type_box(const char *text) {
    size_t length = strlen(text);
    char part[3600];
    for (size_t at = 0; at < length;) {
        size_t n = length - at < sizeof part - 1 ? length - at : sizeof part - 1;
        while (n && at + n < length && (text[at + n] & 0xc0) == 0x80) n--;
        memcpy(part, text + at, n), part[n] = 0, at += n;
        zwp_input_method_v2_commit_string(a.method, part);
        zwp_input_method_v2_commit(a.method, a.dones);
        wl_display_roundtrip(a.display);
    }
}

static void sign_place(bool by_window);
static void escape_mark(bool on) {
    const char *path = runtime_path(ESCAPE);
    int fd = on ? open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600) : -1;
    if (fd >= 0) dprintf(fd, "%d", getpid()), close(fd);
    else unlink(path);
}
static void ask(const char *why) {
    a.why = why, a.asked = true, a.forced = false;
    a.sign.words = a.text, a.sign.why = why;
    a.sign.here = "Put it here", a.sign.here_key = a.key, a.sign.toss = "Toss it", a.sign.toss_key = "Esc";
    enter(SIGN_ASKING, NULL);
    sign_place(true);
}

static void land(void) {
    struct window front;
    if (desk_locked()) { leave_after(0); return; }
    desk_watch(a.events, &a.window, &a.moved);
    if (!desk_window(&front) || strcmp(front.at, a.window.at)) a.moved = true;
    if (password()) { sorry(NO_SECRETS); return; }
    if (a.moved && !a.forced) { ask("This is a different window."); return; }
    if (a.active) {
        type_box(a.text);
        enter(SIGN_DONE, NULL), leave_after(.28);
        return;
    }
    if (!front.at[0]) { ask("Click a text box first."); return; }
    if (!a.forced) {
        int box = desk_box();
        if (a.had_box || box == 0 || (box < 0 && !front.x11 && desk_silent(&front))) { ask("Click a text box first."); return; }
    }
    if (desk_terminal(&front)) for (char *c = a.text; *c; c++) if (*c == '\n') *c = ' ';
    size_t in = type_keys(a.text);
    if (in < strlen(a.text)) {
        memmove(a.text, a.text + in, strlen(a.text + in) + 1);
        ask("The window changed. Here’s the rest.");
        return;
    }
    enter(SIGN_DONE, NULL), leave_after(.28);
}

// The speech kit is on its way. The sign shows how far for a few seconds; the job goes on without it.
static void coming(void) {
    if (!a.getting) a.getting = now(), enter(SIGN_WORKING, NULL), sign_place(true);
}

// Yes to the question: the window in front now is the place.
static void here(void) {
    if (a.kit) {
        a.kit = a.asked = false, coming(), tell("kit");
        return;
    }
    if (!desk_window(&a.window)) return;
    a.moved = false, a.forced = true, a.had_box = false;
    land();
}

static void key_is(const char *state) {
    if (!strcmp(state, "cancel")) {
        bool answered = a.asked || a.leaving || a.getting;
        tell("drop");
        if (answered) leave_after(0);
        else hint("Stopped. Nothing typed.");
    } else if (!strcmp(state, "down")) {
        if (a.asked && !a.leaving && !a.down) here();      // a yes is a press of its own, never the one that led to the question
        a.down = true;
    } else if (!strcmp(state, "up") && a.down) {
        a.down = false;
        if (a.asked || a.leaving || a.getting) return;
        if (a.sign.state == SIGN_READY && !a.full) {
            tell("drop");
            snprintf(a.line, sizeof a.line, "Hold %s and talk", a.key);
            hint(now() - a.pressed_at < TAP ? a.line : "Wait for the light, then talk");
        } else if (a.sign.state == SIGN_OPEN || a.full) {
            struct window front;
            bool shell = desk_window(&front) && desk_terminal(&front);
            const char *kind = shell || (a.active && a.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_TERMINAL) ? "terminal"
                               : !a.active                                                                    ? "keys"
                               : a.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_NORMAL                        ? "box"
                                                                                                              : "line";
            char tail[sizeof a.before];
            snprintf(tail, sizeof tail, "%s", a.active ? a.before : "");
            for (char *c = tail; *c; c++) if (*c == '\n' || *c == '\r') *c = '\v';
            tell("release %s %s", kind, tail);
            enter(SIGN_WORKING, a.sign.say);
        }
    }
}
static void key_read(void) {
    char state[16] = "";
    int fd = open(runtime_path(KEY), O_RDONLY | O_CLOEXEC);
    ssize_t n = fd < 0 ? 0 : read(fd, state, sizeof state - 1);
    if (fd >= 0) close(fd);
    state[n > 0 ? n : 0] = 0;
    key_is(state);
}

static char *plain(const char *s) {     // "\n" and "\\" as the ears write them
    char *out = strdup(s), *to = out;
    for (; *s; s++) *to++ = *s == '\\' && s[1] ? (*++s == 'n' ? '\n' : *s) : *s;
    *to = 0;
    return out;
}
static void show(char *words) {
    for (char *c = words; *c; c++) if (*c == '\n') *c = ' ';
    free(a.shown_words), a.sign.words = a.shown_words = words;
}
static void heard(char *line) {
    char *rest = strchr(line, ' ');
    if (rest) *rest++ = 0;
    else rest = line + strlen(line);
    if (a.leaving || a.asked) return;
    if (!strcmp(line, "open") && a.down) {
        snprintf(a.line, sizeof a.line, "%s", rest);
        enter(SIGN_OPEN, a.line);
    } else if (!strcmp(line, "level")) a.level = fmin(1, atoi(rest) / 100.);
    else if (!strcmp(line, "full")) a.full = true, a.level = 0, a.sign.words = NULL, enter(SIGN_READY, "That’s a minute. Let go.");
    else if (!strcmp(line, "words")) show(plain(rest));
    else if (!strcmp(line, "final") && a.sign.state == SIGN_WORKING) {
        free(a.text), a.text = plain(rest);
        land();
    } else if (!strcmp(line, "none")) {
        snprintf(a.line, sizeof a.line, "%s", rest);
        hint(a.line);
    }
    else if (!strcmp(line, "sorry")) sorry(rest);
    else if (!strcmp(line, "kit")) {
        tell("drop");
        snprintf(a.line, sizeof a.line, "%s", rest);
        a.kit = a.asked = true, a.sign.why = "";
        a.sign.here = "Get it", a.sign.here_key = a.key, a.sign.toss = "Not now", a.sign.toss_key = "Esc";
        enter(SIGN_ASKING, a.line);
        sign_place(true);
    } else if (!strcmp(line, "getting")) coming(), show(plain(rest));
}
static void ears_read(void) {
    ssize_t n;
    while ((n = recv(a.ears, a.heard + a.have, sizeof a.heard - 1 - a.have, MSG_DONTWAIT)) > 0) {
        a.have += n, a.heard[a.have] = 0;
        char *at = a.heard, *end;
        for (; (end = strchr(at, '\n')); at = end + 1) *end = 0, heard(at);
        a.have = strlen(at), memmove(a.heard, at, a.have + 1);
        if (a.have >= sizeof a.heard - 1) a.have = 0;
        if (a.ears < 0) return;
    }
    if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) {
        close(a.ears), a.ears = -1;
        if (!a.asked && !a.leaving) sorry("Lost the words. Try again.");
    }
}

// ------------------------------------------------------------------------------------------------ drawing

static void draw(void);
static void f_done(void *d, struct wl_callback *c, uint32_t time) {
    wl_callback_destroy(c), a.frame = NULL;
    a.seen = true;      // the sign has been on the screen. Only now may the microphone open.
    draw();
}
static const struct wl_callback_listener frame_events = {f_done};
static void b_release(void *d, struct wl_buffer *b) { ((struct picture *)d)->busy = false; }
static const struct wl_buffer_listener buffer_events = {b_release};

static struct picture *picture(int w, int h) {
    struct picture *p = NULL;
    for (int i = 0; i < BUFFERS && !p; i++) if (!a.pictures[i].busy) p = &a.pictures[i];
    if (!p || (p->buffer && p->w == w && p->h == h)) return p;
    if (p->buffer) wl_buffer_destroy(p->buffer), munmap(p->pixels, p->size);
    memset(p, 0, sizeof *p);
    size_t size = (size_t)w * h * 4;
    int fd = memfd_create("speakeasy-sign", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, size)) { if (fd >= 0) close(fd); return NULL; }
    void *pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) { close(fd); return NULL; }
    struct wl_shm_pool *pool = wl_shm_create_pool(a.shm, fd, size);
    *p = (struct picture){wl_shm_pool_create_buffer(pool, 0, w, h, w * 4, WL_SHM_FORMAT_ARGB8888), pixels, size, w, h, false};
    wl_buffer_add_listener(p->buffer, &buffer_events, p);
    wl_shm_pool_destroy(pool), close(fd);
    return p;
}

static void draw(void) {
    struct sign *s = &a.sign;
    int w = lround(SIGN_W * a.scale), h = lround(SIGN_H * a.scale);
    struct picture *p = a.ready && a.surface ? picture(w, h) : NULL;
    if (!p || a.frame) return;
    double t = now(), step = fmin(.05, a.drawn_at ? t - a.drawn_at : .016), quick = 1 - exp(-step * 18), easy = 1 - exp(-step * 13);
    a.drawn_at = t;
    if (s->state == SIGN_READY && !s->say && t - a.state_at > .4) s->say = "One second";
    bool going = a.leaving && t >= a.leave_at;
    s->shown = going ? fmax(0, s->shown - step / .12) : fmin(1, s->shown + step / .10);
    s->lit += ((s->state == SIGN_OPEN || s->state == SIGN_DONE || s->state == SIGN_ASKING ? 1 : s->state == SIGN_WORKING ? .7 : 0) - s->lit) * quick;
    s->level += ((s->state == SIGN_OPEN ? a.level : 0) - s->level) * quick;
    memmove(s->trail + 1, s->trail, sizeof s->trail - sizeof *s->trail), s->trail[0] = s->level;
    s->sweep = fmod((t - a.state_at) / .7, 1);
    double wide = sign_width(s), tall = s->state == SIGN_ASKING ? SIGN_ASK : SIGN_ROW;
    s->wide = s->wide ? s->wide + (wide - s->wide) * easy : wide, s->tall = s->tall ? s->tall + (tall - s->tall) * easy : tall;
    s->left = a.popup ? fmax(SIGN_PAD, fmin(SIGN_W - SIGN_PAD - s->wide, a.caret - 18)) : (SIGN_W - s->wide) / 2;
    s->hover = a.py < s->keys_y[0] || a.py > s->keys_y[1] ? 0 : a.px > s->here_x[0] && a.px < s->here_x[1] ? 1 : a.px > s->toss_x[0] && a.px < s->toss_x[1] ? 2 : 0;

    cairo_surface_t *to = cairo_image_surface_create_for_data(p->pixels, CAIRO_FORMAT_ARGB32, w, h, w * 4);
    cairo_t *cr = cairo_create(to);
    cairo_scale(cr, a.scale, a.scale);
    sign_draw(cr, s, &a.theme);
    cairo_destroy(cr), cairo_surface_flush(to), cairo_surface_destroy(to);

    // Clicks go through to your window, except on the two answers.
    struct wl_region *r = wl_compositor_create_region(a.compositor);
    if (s->toss_x[1] > 0) wl_region_add(r, s->here_x[0], s->keys_y[0], s->toss_x[1] - s->here_x[0], 24);
    wl_surface_set_input_region(a.surface, r), wl_region_destroy(r);
    wp_viewport_set_destination(a.viewport, SIGN_W, SIGN_H);
    wl_surface_attach(a.surface, p->buffer, 0, 0), wl_surface_damage_buffer(a.surface, 0, 0, w, h);
    a.frame = wl_surface_frame(a.surface);
    wl_callback_add_listener(a.frame, &frame_events, NULL);
    wl_surface_commit(a.surface);
    p->busy = true;
}

static void s_scale(void *d, struct wp_fractional_scale_v1 *f, uint32_t scale) { if (scale) a.scale = scale / 120.; }
static const struct wp_fractional_scale_v1_listener scale_events = {s_scale};
static void l_configure(void *d, struct zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    zwlr_layer_surface_v1_ack_configure(l, serial);
    a.ready = true;
    draw();
}
static void l_closed(void *d, struct zwlr_layer_surface_v1 *l) { a.held = false, a.leaving = true, a.leave_at = 0, a.sign.shown = 0; }
static const struct zwlr_layer_surface_v1_listener layer_events = {l_configure, l_closed};
static bool lost_caret;
static void p_rectangle(void *d, struct zwp_input_popup_surface_v2 *p, int32_t x, int32_t y, int32_t w, int32_t h) {
    a.caret = x, a.sign.above = y > 0;
    if (w == 500 && h == 500) lost_caret = true;   // the app didn't say where its cursor is
}
static const struct zwp_input_popup_surface_v2_listener popup_events = {p_rectangle};

static void sign_gone(void) {
    if (a.frame) wl_callback_destroy(a.frame), a.frame = NULL;
    if (a.fraction) wp_fractional_scale_v1_destroy(a.fraction), a.fraction = NULL;
    if (a.viewport) wp_viewport_destroy(a.viewport), a.viewport = NULL;
    if (a.popup) zwp_input_popup_surface_v2_destroy(a.popup), a.popup = NULL;
    if (a.layer) zwlr_layer_surface_v1_destroy(a.layer), a.layer = NULL;
    if (a.surface) wl_surface_destroy(a.surface), a.surface = NULL;
    a.ready = false;
}
// At the text cursor when its app says where that is, otherwise low in the middle of the window.
static void sign_place(bool by_window) {
    if (a.surface && by_window && a.layer) return;
    sign_gone();
    a.surface = wl_compositor_create_surface(a.compositor);
    a.viewport = wp_viewporter_get_viewport(a.viewporter, a.surface);
    if (a.scales) {
        a.fraction = wp_fractional_scale_manager_v1_get_fractional_scale(a.scales, a.surface);
        wp_fractional_scale_v1_add_listener(a.fraction, &scale_events, NULL);
    }
    if (!by_window) {
        a.popup = zwp_input_method_v2_get_input_popup_surface(a.method, a.surface);
        zwp_input_popup_surface_v2_add_listener(a.popup, &popup_events, NULL);
        a.ready = true;
        draw();
        return;
    }
    struct window w;
    if (!desk_window(&w) || !w.at[0]) w = a.window;
    double sw = w.screen_w > 0 ? w.screen_w : 1920, sh = w.screen_h > 0 ? w.screen_h : 1080;
    double middle = w.w > 0 ? w.x + w.w / 2 : sw / 2, foot = w.h > 0 ? w.y + w.h : sh;
    double x = fmax(0, fmin(sw - SIGN_W, middle - SIGN_W / 2.)), y = fmax(0, fmin(sh, foot) - SIGN_H - fmax(16, w.h * .07));
    a.sign.above = false;
    a.layer = zwlr_layer_shell_v1_get_layer_surface(a.shell, a.surface, NULL, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "bro-speakeasy");
    zwlr_layer_surface_v1_add_listener(a.layer, &layer_events, NULL);
    zwlr_layer_surface_v1_set_size(a.layer, SIGN_W, SIGN_H);
    zwlr_layer_surface_v1_set_anchor(a.layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT);
    zwlr_layer_surface_v1_set_margin(a.layer, y, 0, 0, x);
    zwlr_layer_surface_v1_set_exclusive_zone(a.layer, -1);
    wl_surface_commit(a.surface);
}

// ------------------------------------------------------------------------------------------------ the pointer, for the two answers

static void c_enter(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
    a.px = wl_fixed_to_double(x), a.py = wl_fixed_to_double(y);
    if (!a.shapes) return;
    struct wp_cursor_shape_device_v1 *shape = wp_cursor_shape_manager_v1_get_pointer(a.shapes, p);
    wp_cursor_shape_device_v1_set_shape(shape, serial, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_POINTER);
    wp_cursor_shape_device_v1_destroy(shape);
}
static void c_leave(void *d, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) { a.px = a.py = -1; }
static void c_motion(void *d, struct wl_pointer *p, uint32_t time, wl_fixed_t x, wl_fixed_t y) { a.px = wl_fixed_to_double(x), a.py = wl_fixed_to_double(y); }
static void c_button(void *d, struct wl_pointer *p, uint32_t serial, uint32_t time, uint32_t button, uint32_t state) {
    if (button != BTN_LEFT || state != WL_POINTER_BUTTON_STATE_RELEASED || !a.asked || a.leaving || a.py < a.sign.keys_y[0] || a.py > a.sign.keys_y[1]) return;
    if (a.px > a.sign.here_x[0] && a.px < a.sign.here_x[1]) here();
    else if (a.px > a.sign.toss_x[0] && a.px < a.sign.toss_x[1]) leave_after(0);
}
static void c_axis(void *d, struct wl_pointer *p, uint32_t time, uint32_t axis, wl_fixed_t v) {}
static const struct wl_pointer_listener pointer_events = {.enter = c_enter, .leave = c_leave, .motion = c_motion, .button = c_button, .axis = c_axis};
static void seat_can(void *d, struct wl_seat *seat, uint32_t can) {
    if (can & WL_SEAT_CAPABILITY_POINTER && !a.pointer) a.pointer = wl_seat_get_pointer(seat), wl_pointer_add_listener(a.pointer, &pointer_events, NULL);
}
static void seat_name(void *d, struct wl_seat *seat, const char *name) {}
static const struct wl_seat_listener seat_events = {seat_can, seat_name};

static void global(void *d, struct wl_registry *r, uint32_t name, const char *what, uint32_t version) {
#define TAKE(slot, interface, v) if (!strcmp(what, interface.name)) { a.slot = wl_registry_bind(r, name, &interface, version < v ? version : v); return; }
    TAKE(compositor, wl_compositor_interface, 4)
    TAKE(shm, wl_shm_interface, 1)
    TAKE(shell, zwlr_layer_shell_v1_interface, 1)
    TAKE(methods, zwp_input_method_manager_v2_interface, 1)
    TAKE(keyboards, zwp_virtual_keyboard_manager_v1_interface, 1)
    TAKE(viewporter, wp_viewporter_interface, 1)
    TAKE(scales, wp_fractional_scale_manager_v1_interface, 1)
    TAKE(shapes, wp_cursor_shape_manager_v1_interface, 1)
    if (!strcmp(what, wl_seat_interface.name) && !a.seat) a.seat = wl_registry_bind(r, name, &wl_seat_interface, 1), wl_seat_add_listener(a.seat, &seat_events, NULL);
}
static void global_gone(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener registry_events = {global, global_gone};

// ------------------------------------------------------------------------------------------------ one press

static bool switched_off(void) {
    const char *config = getenv("HYPRBRO_CONFIG"), *base = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    char path[600];
    if (config && *config) snprintf(path, sizeof path, "%s/speakeasy.json", config);
    else if (base && *base) snprintf(path, sizeof path, "%s/hyprbro/speakeasy.json", base);
    else snprintf(path, sizeof path, "%s/.config/hyprbro/speakeasy.json", home ? home : "/nowhere");
    struct json_object *o = access(path, R_OK) ? NULL : json_object_from_file(path), *v;
    bool off = o && json_object_object_get_ex(o, "on", &v) && !json_object_get_boolean(v);
    json_object_put(o);
    return off;
}
static bool pump(double seconds) {     // wait for anything, and deal with it
    while (wl_display_prepare_read(a.display) != 0) wl_display_dispatch_pending(a.display);
    wl_display_flush(a.display);
    struct pollfd p[] = {{wl_display_get_fd(a.display), POLLIN, 0}, {a.watch, POLLIN, 0}, {a.ears, POLLIN, 0}, {a.events, POLLIN, 0}};
    poll(p, 4, (int)ceil(seconds * 1000));
    if (p[0].revents & POLLIN) wl_display_read_events(a.display);
    else wl_display_cancel_read(a.display);
    if (p[0].revents & (POLLERR | POLLHUP) || wl_display_dispatch_pending(a.display) < 0) return false;
    if (p[1].revents & POLLIN) {
        char text[4096] __attribute__((aligned(__alignof__(struct inotify_event))));
        ssize_t n = read(a.watch, text, sizeof text);
        bool ours = false;
        for (char *at = text; at < text + n; at += sizeof(struct inotify_event) + ((struct inotify_event *)at)->len)
            if (((struct inotify_event *)at)->len && !strcmp(((struct inotify_event *)at)->name, KEY)) ours = true;
        if (ours) key_read();
    }
    if (a.ears >= 0 && p[2].revents) ears_read();
    if (p[3].revents) desk_watch(a.events, &a.window, &a.moved);
    return true;
}

int main(int n, char **said) {
    const char *run = getenv("XDG_RUNTIME_DIR"), *deck = getenv("HYPRBRO_DECK"), *state = getenv("HYPRBRO_STATE"), *home = getenv("HOME");
    if (!run || !*run || switched_off()) return 0;
    setrlimit(RLIMIT_CORE, &(struct rlimit){0, 0});     // no crash report may keep what somebody said
    int lock = open(runtime_path("bro-speakeasy.lock"), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) return 0;   // a sign is up already, and it reads the same key
    a.key = n > 1 && strlen(said[1]) < 60 ? said[1] : "Super+E";
    a.ears = a.events = -1, a.px = a.py = -1, a.down = true, a.pressed_at = a.state_at = now(), a.held = true;
    a.watch = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
    inotify_add_watch(a.watch, run, IN_MOVED_TO | IN_CLOSE_WRITE);
    a.display = wl_display_connect(NULL);
    if (!a.display) return 1;
    struct wl_registry *registry = wl_display_get_registry(a.display);
    wl_registry_add_listener(registry, &registry_events, NULL);
    wl_display_roundtrip(a.display);
    if (!a.compositor || !a.shm || !a.seat || !a.shell || !a.methods || !a.keyboards || !a.viewporter) return 1;
    a.events = desk_events();
    if (!desk_window(&a.window)) return 1;
    a.scale = a.window.scale;
    char path[600];
    if (deck && *deck) snprintf(path, sizeof path, "%s", deck);
    else if (state && *state) snprintf(path, sizeof path, "%s/deck.json", state);
    else snprintf(path, sizeof path, "%s/.local/state/hyprbro/deck.json", home ? home : "/nowhere");
    sign_theme_read(&a.theme, access(path, R_OK) ? NULL : path);

    a.method = zwp_input_method_manager_v2_get_input_method(a.methods, a.seat);
    zwp_input_method_v2_add_listener(a.method, &method_events, NULL);
    if (!ears_reach()) ears_start(), a.ears_at = now() + .1;
    // An app needs a moment to say what box is in focus.
    for (double until = now() + .09; now() < until && !a.dones && !a.taken;) if (!pump(until - now())) return 1;
    a.had_box = a.active;
    escape_mark(true);
    sign_place(!a.active);
    if (a.taken) sorry("Another input method has the keyboard.");
    else if (password()) sorry(NO_SECRETS);
    else if (!a.window.at[0]) sorry("Click a text box first.");
    key_read();

    while (a.held) {
        double t = now();
        if (a.leaving && t >= a.leave_at && (a.sign.shown <= 0 || t > a.leave_at + .5)) break;
        if (!pump(a.ready ? .05 : .02)) break;
        t = now();
        if (!a.frame) draw();
        if (lost_caret) lost_caret = false, sign_place(true);
        if (a.ears < 0 && !a.leaving && !a.asked && t >= a.ears_at) {
            if (ears_reach()) continue;
            a.ears_at = t + .03;
            if (t - a.pressed_at > 6) sorry("Listening didn’t start. Try again.");
        }
        if (a.getting && !a.leaving && t - a.getting > 6) leave_after(0);
        if (a.leaving || a.asked || a.getting) {
            if (a.asked && !a.leaving && t - a.state_at > ASK_FOR) leave_after(0);
            continue;
        }
        // It opens once: the sign is on the screen, the key is down and the box isn't secret.
        if (password()) sorry(NO_SECRETS);
        else if (a.seen && a.down && !a.said_hold && a.ears >= 0) a.said_hold = true, tell("hold");
        else if (a.sign.state == SIGN_READY && !a.full && t - a.state_at > 8) sorry("The microphone didn’t open.");
        else if (a.sign.state == SIGN_WORKING && t - a.state_at > 60) sorry("That took too long. Try again.");
    }
    tell("drop");
    escape_mark(false), desk_gone();
    if (a.text) explicit_bzero(a.text, strlen(a.text));
    sign_gone();
    zwp_input_method_v2_destroy(a.method);
    wl_display_roundtrip(a.display);
    wl_display_disconnect(a.display);
    return 0;
}
