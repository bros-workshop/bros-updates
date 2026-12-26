// SPDX-License-Identifier: MIT
// The real control handler and first frame state, without starting a compositor.
#define wl_unlock stalled_unlock
#include "../src/locker.c"
#undef wl_unlock

// A compositor that never answers the authenticated unlock's sync.
bool stalled_unlock(struct locker *L) {
    (void)L;
    for (;;) pause();
    return false;
}
#include <assert.h>
#include <sys/stat.h>

// Change only the owner of the open marker, preserving the expected bytes,
// mode and account. No second system account or privileged chown is needed.
static bool foreign;
static ino_t marker;
int __real_fstat(int fd, struct stat *info);
int __wrap_fstat(int fd, struct stat *info) {
    int rc = __real_fstat(fd, info);
    if (!rc && foreign && info->st_ino == marker) info->st_uid++;
    return rc;
}

static void check_preference(void) {
    char path[PATH_MAX];
    snprintf(path, sizeof path, "%s/.config/hyprbro/swipe-unlock", getenv("HOME"));
    assert(!swipe_enabled());
    assert(set_swipe(true) && swipe_enabled());
    struct stat info;
    assert(!stat(path, &info));
    marker = info.st_ino;
    foreign = true;
    assert(!swipe_enabled());
    foreign = false;
    assert(!chmod(path, 0000) && !swipe_enabled());
    assert(!chmod(path, 0600) && swipe_enabled());
    FILE *file = fopen(path, "ab");
    assert(file && fputc(0, file) == 0 && fclose(file) == 0);
    assert(!swipe_enabled());  // a valid prefix with trailing bytes
    file = fopen(path, "wb");
    assert(file && fprintf(file, "swipe %u someone-else\n", (unsigned)getuid()) > 0 && fclose(file) == 0);
    assert(!swipe_enabled());
    assert(set_swipe(false) && !swipe_enabled());
    assert(!mkfifo(path, 0600) && !swipe_enabled());
    assert(!unlink(path) && !symlink("/dev/null", path) && !swipe_enabled());
    assert(set_swipe(true) && swipe_enabled());
}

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

// No compositor or password. Exercise the real supervisor with a child
// that reports an established lock, then dies or explicitly reports unlock.
static int scripted_locker(int argc, char **argv) {
    FILE *trace = fopen(getenv("BOUNCER_TRACE"), "a");
    assert(trace);
    for (int i = 2; i < argc; ++i) fprintf(trace, "%s ", argv[i]);
    fprintf(trace, "\n");
    assert(!fclose(trace));
    assert(dprintf(3, "pam custom\nlocking\nlocked\nready\n") > 0);
    if (getenv("BOUNCER_DIE")) raise(SIGKILL);
    if (getenv("BOUNCER_REFUSED")) return EXIT_ALREADY;
    if (getenv("BOUNCER_ONCE")) {
        bool recovering = false;
        for (int i = 2; i < argc; ++i) if (!strcmp(argv[i], "--recover")) recovering = true;
        if (!recovering) {
            struct locker L = {.state = LS_UNLOCKING, .status_fd = 3};
            wl_list_init(&L.outputs);
            do_unlock(&L);
            _exit(99);  // the watchdog should have terminated this child
        }
    }
    if (getenv("BOUNCER_DONE")) assert(dprintf(3, "unlocked\n") > 0);
    return 0;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "locker")) return scripted_locker(argc, argv);
    if (argc > 1 && !strcmp(argv[1], "lock")) {
        if (getenv("BOUNCER_ONCE")) {
            sigset_t blocked;
            sigemptyset(&blocked);
            sigaddset(&blocked, SIGALRM);
            sigprocmask(SIG_BLOCK, &blocked, NULL);
            signal(SIGALRM, SIG_IGN);
        }
        return supervisor_main(argc, argv);
    }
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

    check_preference();
    char password[PW_MAX + 1] = {0};
    struct locker L = {.state = LS_LOCKED, .pw = password, .swipe = true, .status_fd = -1};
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
    finish_gesture(&L, true);
    assert(L.state == LS_LOCKED && L.ui.cooldown_until);
    ui_update_sprites(&L, &main, now_s());
    ui_update_sprites(&L, &secondary, now_s());

    expect_wake(&L, 8, "Too many tries. Try again in 0:09.");
    expect_wake(&L, 9, "You can try again now.");
    assert(L.ui.cooldown_until == 0);
    assert(set_swipe(false));  // revoked while locked
    finish_gesture(&L, true);
    assert(L.state == LS_LOCKED && L.ui.mode == UM_PASSWORD);
    leave_password_mode(&L);
    assert(set_swipe(true));
    L.ui.authenticating = true;
    finish_gesture(&L, true);
    assert(L.state == LS_LOCKED);
    L.ui.authenticating = false;
    finish_gesture(&L, true);
    assert(L.state == LS_UNLOCKING && L.ui.gems.fuse_t0 > 0);
    ui_free_sprites(main.spr);
    ui_free_sprites(secondary.spr);
    close(L.ctl_fd);
    puts("PASS logind resume refreshes both outputs mid-lockout and at expiry");
}
