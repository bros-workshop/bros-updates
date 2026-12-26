// SPDX-License-Identifier: MIT
// The lock screen's own gesture, question and answer without a compositor. homebase.py says what happens, one line at
// a time, and reads the state back. The question itself runs as on a real lock: this program, started again.
#include "../src/locker.c"
#include <assert.h>

// Sleep that has not really happened: only the boot clock moves on.
static double slept;
int __real_clock_gettime(clockid_t id, struct timespec *ts);
int __wrap_clock_gettime(clockid_t id, struct timespec *ts) {
    int rc = __real_clock_gettime(id, ts);
    if (id == CLOCK_BOOTTIME) {
        double t = ts->tv_sec + ts->tv_nsec / 1e9 + slept;
        ts->tv_sec = (time_t)t;
        ts->tv_nsec = (long)((t - (double)ts->tv_sec) * 1e9);
    }
    return rc;
}

static struct output screen = {.main = true, .scale = 1, .lw = 1280, .lh = 720};

static void fresh(struct locker *L, char *password) {   // as locker_main leaves it when the screen has locked
    if (L->pw) home_cancel(&L->asking);
    if (L->ctl_fd > 0) close(L->ctl_fd);
    if (screen.spr) ui_free_sprites(screen.spr);
    screen.spr = NULL;
    memset(L, 0, sizeof *L);
    L->pw = password;
    L->state = LS_LOCKED;
    L->status_fd = L->sleep_client_fd = L->auth.fd = -1;
    L->ui.tries_left = -1;
    config_defaults(&L->cfg);
    config_load(&L->cfg);
    L->cfg.others = OTHERS_BLANK;
    L->swipe = swipe_enabled();
    home_load(&L->home);
    L->ctl_fd = ctl_listen();
    wl_list_init(&L->outputs);
    wl_list_insert(&L->outputs, &screen.link);
    L->xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_rule_names us = {.rules = "evdev", .model = "pc105", .layout = "us"};
    L->keymap = xkb_keymap_new_from_names(L->xkb, &us, XKB_KEYMAP_COMPILE_NO_FLAGS);
    L->xkb_state = xkb_state_new(L->keymap);
    ui_update_sprites(L, &screen, now_s());
    notice_sleep(L);
}

static void swipe(struct locker *L, float from) {   // from: how far along the knob already is
    const struct layout *lay = &screen.spr->lay;
    float travel = lay->knob_travel / lay->s;
    L->ui.knob = travel * from;
    double x = (lay->knob[0] + lay->knob[2] / 2) / lay->s + L->ui.knob, y = (lay->knob[1] + lay->knob[3] / 2) / lay->s;
    lk_pointer_motion(L, &screen, x, y);
    lk_pointer_button(L, BTN_LEFT, true);
    for (int i = 1; i <= 10 && L->ui.dragging; i++) lk_pointer_motion(L, &screen, x + travel * (1 - from) * i / 10, y);
    lk_pointer_button(L, BTN_LEFT, false);
}

static void scroll(struct locker *L) {   // two fingers across the touchpad
    float travel = screen.spr->lay.knob_travel / screen.spr->lay.s;
    for (int i = 0; i < 12; i++) lk_pointer_axis(L, WL_POINTER_AXIS_HORIZONTAL_SCROLL, travel / 10, false);
    lk_pointer_axis(L, WL_POINTER_AXIS_HORIZONTAL_SCROLL, 0, true);
}

static void key(struct locker *L, const char *name) {
    bool ctrl = !strncmp(name, "ctrl+", 5);
    if (ctrl) xkb_state_update_key(L->xkb_state, KEY_LEFTCTRL + 8, XKB_KEY_DOWN);
    name += ctrl ? 5 : 0;
    uint32_t code = !strcmp(name, "enter") ? KEY_ENTER : !strcmp(name, "space") ? KEY_SPACE : !strcmp(name, "esc") ? KEY_ESC : KEY_H;
    process_key(L, code + 8, false);
    if (ctrl) xkb_state_update_key(L->xkb_state, KEY_LEFTCTRL + 8, XKB_KEY_UP);
}

static void tell(struct locker *L) {
    printf("%s|%s|%s|%.0f\n", L->state != LS_LOCKED ? "open" : L->asking.pid ? "asking" : L->ui.mode == UM_PASSWORD ? "password" : "locked",
           L->ui.msg_kind == MSG_INFO ? L->ui.message : "", L->pw_len ? "typed" : "", L->ui.knob);
    fflush(stdout);
}

int main(int argc, char **argv) {
    if (getenv("HOME_TEST_SLEPT")) slept = atof(getenv("HOME_TEST_SLEPT"));
    if (argc > 1 && !strcmp(argv[1], "home-base")) return home_base_main(argc, argv);
    assert(is_test_build() && getenv("BOUNCER_RUNTIME_DIR") && getenv("BOUNCER_TEST_TALLY"));
    static struct locker Ls;
    static char password[PW_MAX + 1];
    struct locker *L = &Ls;
    char line[128];
    size_t len = 0;
    fresh(L, password);
    tell(L);
    for (;;) {
        struct pollfd at[3] = {{STDIN_FILENO, POLLIN, 0}, {L->ctl_fd, POLLIN, 0}, {L->asking.pid ? L->asking.fd : -1, POLLIN, 0}};
        assert(poll(at, 3, 20) >= 0 || errno == EINTR);
        notice_sleep(L);                 // the three calls run() makes on every turn
        if (at[1].revents) handle_ctl(L);
        poll_home(L, now_s());
        if (L->ui.mode == UM_SLIDE && !L->ui.dragging && !L->asking.pid && L->state == LS_LOCKED) L->ui.knob = 0;   // the spring
        if (!at[0].revents) continue;
        ssize_t n = read(STDIN_FILENO, line + len, 1);
        if (n <= 0) return 0;
        if (line[len] != '\n') {
            assert(++len < sizeof line - 1);
            continue;
        }
        line[len] = 0;
        len = 0;
        if (!strcmp(line, "lock")) fresh(L, password);
        else if (!strcmp(line, "recover")) L->swipe = false, L->home.n = 0;
        else if (!strcmp(line, "swipe")) swipe(L, 0);
        else if (!strcmp(line, "nudge")) swipe(L, 0.9f);
        else if (!strcmp(line, "scroll")) scroll(L);
        else if (!strncmp(line, "key ", 4)) key(L, line + 4);
        else if (!strncmp(line, "sleep ", 6)) {
            slept += atof(line + 6);
            char now[32];
            snprintf(now, sizeof now, "%f", slept);
            setenv("HOME_TEST_SLEPT", now, 1);
            notice_sleep(L);
        } else assert(!strcmp(line, "look"));
        tell(L);
    }
}
