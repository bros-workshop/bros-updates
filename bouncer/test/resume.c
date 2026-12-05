// SPDX-License-Identifier: MIT
// The real control handler and first frame state, without starting a compositor.
#include "../src/locker.c"
#include <assert.h>

static time_t wall = 1800000000;

time_t __wrap_time(time_t *out) {
    if (out) *out = wall;
    return wall;
}

static void expect_wake(struct locker *L, time_t elapsed, const char *message) {
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) o->dirty = false;
    wall += elapsed;

    // Signal the driver only after stepping time. Only the watcher's D-Bus
    // notification can reach the handler here: there is no timer or input loop.
    puts("step");
    fflush(stdout);
    struct pollfd ctl = {.fd = L->ctl_fd, .events = POLLIN};
    assert(poll(&ctl, 1, 3000) == 1 && (ctl.revents & POLLIN));
    handle_ctl(L);
    assert(L->ui.cooldown_checked == wall);
    assert(!strcmp(L->ui.message, message));
    wl_list_for_each(o, &L->outputs, link) {
        assert(o->dirty);
        ui_update_sprites(L, o, now_s());
        assert(o->spr->built_msg == L->ui.msg_version && o->spr->s[SPR_MESSAGE].surf);
        struct frame frame;
        lk_frame_params(L, o, now_s(), false, &frame);
        assert(frame.lockout_notice);
        if (L->ui.cooldown_until)
            assert(frame.slider_alpha == 0 && frame.pw_alpha == 0);
        else
            assert(frame.slider_alpha == 1);
    }
}

int main(void) {
    const char *path = getenv("BOUNCER_TEST_TALLY");
    assert(path && getenv("BOUNCER_RUNTIME_DIR"));
    FILE *tally = fopen(path, "wb");
    assert(tally);
    const struct {
        char source[52];
        uint16_t reserved, status;
        uint64_t time;
    } entry = {.status = 1, .time = wall};
    for (int i = 0; i < 6; i++) assert(fwrite(&entry, sizeof entry, 1, tally) == 1);
    assert(fclose(tally) == 0);

    char password[PW_MAX + 1] = {0};
    struct locker L = {.state = LS_LOCKED, .pw = password};
    config_defaults(&L.cfg);
    L.cfg.others = OTHERS_BLANK;
    L.ctl_fd = ctl_listen();
    assert(L.ctl_fd >= 0);
    wl_list_init(&L.outputs);
    struct output main = {.main = true, .scale = 1, .lw = 1280, .lh = 720};
    struct output secondary = {.scale = 1, .lw = 1280, .lh = 720};
    wl_list_insert(&L.outputs, &main.link);
    wl_list_insert(&L.outputs, &secondary.link);
    assert(refresh_lockout(&L) == 0);
    assert(strstr(L.ui.message, "0:17"));
    ui_update_sprites(&L, &main, now_s());
    ui_update_sprites(&L, &secondary, now_s());

    expect_wake(&L, 8, "Too many tries. Try again in 0:09.");
    expect_wake(&L, 9, "You can try again now.");
    assert(L.ui.cooldown_until == 0);
    ui_free_sprites(main.spr);
    ui_free_sprites(secondary.spr);
    close(L.ctl_fd);
    puts("PASS logind resume refreshes both outputs mid-lockout and at expiry");
}
