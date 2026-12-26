// SPDX-License-Identifier: MIT
// Studio shows the lock screen in a named moment: the slider, the third miss, the wait. Only its preview can do that.
// The real locker is asked for the same moments here and has to stay exactly as it was. The preview acts them out, and
// it never reaches the compositor's unlock or the password check.
#include "../src/locker.c"
#include <assert.h>

static int unlocks, checks;
bool __wrap_wl_unlock(struct locker *L) { (void)L; unlocks++; return true; }
bool __wrap_auth_start(struct auth *a, const char *service, const char *password, size_t len) {
    (void)a; (void)service; (void)password; (void)len;
    checks++;
    return false;
}

static struct output screen = {.main = true, .scale = 1, .lw = 1280, .lh = 720};

static void fresh(struct locker *L, char *password, bool preview) {
    if (screen.spr) ui_free_sprites(screen.spr);
    screen.spr = NULL;
    memset(L, 0, sizeof *L);
    L->pw = password;
    password[0] = 0;
    L->preview = L->follow = preview;
    L->preview_tries = 3;
    L->state = LS_LOCKED;
    L->status_fd = L->sleep_client_fd = L->auth.fd = L->ctl_fd = -1;
    L->ui.tries_left = -1;
    config_defaults(&L->cfg);
    L->cfg.others = OTHERS_BLANK;
    L->swipe = swipe_enabled();
    home_load(&L->home);
    wl_list_init(&L->outputs);
    wl_list_insert(&L->outputs, &screen.link);
    ui_update_sprites(L, &screen, now_s());
    notice_sleep(L);
}

static const char *const named[][2] = {
    {"password.lock", "off"}, {"password.lock", "on"}, {"password.home-base", ""}, {"home-base.connected", "a-network"},
    {"home-base.range", "a-network"}, {"password.tries", "3"}, {"password.lockout", "one minute"},
};
#define EACH_MOMENT(i) for (size_t i = 0; i < sizeof named / sizeof named[0]; i++)

static void ask(struct locker *L, const char *key, const char *value) {   // the line Studio writes
    json_object *said = json_object_new_object();
    json_object_object_add(said, "show", json_object_new_string(key));
    json_object_object_add(said, "value", json_object_new_string(value));
    follow_show(L, said);
    json_object_put(said);
}

// Plays the moment: each step at the time it asked for.
static void play(struct locker *L, int steps) {
    for (int i = 0; i < steps && L->state == LS_LOCKED; i++) {
        if (L->preview_auth_at > 0 && L->preview_auth_at < now_s() + 1000) {
            L->preview_auth_at = 0;
            char said[2] = "";
            auth_result(L, L->preview_fail ? AUTH_FAIL : AUTH_OK, said);
        }
        follow_step(L, L->act_at + 0.001);
    }
}

int main(void) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    assert(is_test_build() && getenv("BOUNCER_TEST_TALLY") && !swipe_enabled());
    static struct locker Ls;
    static char password[PW_MAX + 1];
    struct locker *L = &Ls;

    // The real locker. Every moment is refused, and it goes on asking for the password.
    EACH_MOMENT(i) {
        fresh(L, password, false);
        assert(!preview_moment(L, named[i][0], named[i][1]) && L->moment == MOMENT_NONE && !L->swipe);
        ask(L, named[i][0], named[i][1]);
        assert(L->moment == MOMENT_NONE && !L->swipe && !L->ui.cooldown_until && L->state == LS_LOCKED);
        finish_gesture(L, true);
        assert(L->state == LS_LOCKED && L->ui.mode == UM_PASSWORD);
    }
    // Even with the slider's moment forced into its memory, a swipe is judged by the saved setting.
    fresh(L, password, false);
    L->moment = MOMENT_SWIPE;
    L->swipe = true;
    finish_gesture(L, true);
    assert(L->state == LS_LOCKED && L->ui.mode == UM_PASSWORD && !unlocks);
    puts("PASS the real lock screen refuses every named moment");

    // The preview: a swipe opens for show, then it's the lock screen again.
    EACH_MOMENT(i) {
        fresh(L, password, true);
        ask(L, named[i][0], named[i][1]);
        assert(L->moment != MOMENT_NONE);
    }
    fresh(L, password, true);
    ask(L, "password.lock", "off");
    follow_stage(L);
    assert(L->swipe && L->ui.mode == UM_SLIDE);
    play(L, 60);
    assert(L->state != LS_LOCKED);
    for (int i = 0; i < 3 && L->state != LS_LOCKED; i++) {
        if (L->preview_reveal_t0 > 0) L->preview_reveal_t0 -= 60;
        do_unlock(L);
    }
    assert(L->state == LS_LOCKED && !unlocks && !checks);
    puts("PASS the preview's swipe ends at the lock screen");

    // As many misses as the tile says, then the wait.
    for (int tries = 2; tries <= 5; tries++) {
        char n[8];
        snprintf(n, sizeof n, "%d", tries);
        fresh(L, password, true);
        ask(L, "password.tries", n);
        follow_stage(L);
        int misses = 0;
        for (int i = 0; i < 200 && !L->ui.cooldown_until; i++) {
            int before = L->preview_tries;
            play(L, 1);
            misses += L->preview_tries < before;
        }
        assert(misses == tries && L->ui.cooldown_until && L->state == LS_LOCKED);
    }
    assert(!unlocks && !checks);
    puts("PASS the preview locks out after the number of tries on the tile, without asking PAM");
    return 0;
}
