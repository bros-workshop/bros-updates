// Exercise the real watcher callbacks without a compositor or a real locker.
#include "../src/zone/watch.c"
#include <assert.h>

static bool lit = true;
bool bro_power_set_all(struct bro_app *a, bool on) {
    lit = on;
    return true;
}
int wl_display_flush(struct wl_display *display) { return 0; }

static void change(bool closed, bool battery) {
    assert(sd_bus_call_method(W.sys, UPOWER, UPATH, "test.Zone", "Set", NULL, NULL,
                              "bb", closed, battery) >= 0);
    while (sd_bus_process(W.sys, NULL) > 0) {}
    assert(W.lid_closed == closed && W.lid_battery == battery);
}

// The shell forgets Caffeine when it restarts; the note for this session does not.
static bool noted(const char *want) {
    char p[PATH_MAX], line[80];
    caffeine_path(p, sizeof p);
    char *is = bro_read_file(p, NULL);
    snprintf(line, sizeof line, "one %s\n", want);
    bool same = is && !strcmp(is, line);
    free(is);
    return same;
}
static void caffeine_is_remembered(void) {
    setenv("HYPRLAND_INSTANCE_SIGNATURE", "one", 1);
    W.conf.caffeine_at_sign_in = true;
    caffeine_restore(&W);
    assert(noted("on"));                       // the first look follows the sign-in choice
    W.caffeine = false;
    W.caffeine_pid = 999999999;                // the shell let go because it left
    caffeine_moved(&W);
    W.caffeine_off_at = bro_now() - 1;
    caffeine_settle(&W);
    assert(noted("on") && !W.caffeine_off_at);
    caffeine_note(false);                      // switched off by hand: the sign-in choice is spent for this session
    caffeine_restore(&W);
    assert(noted("off"));
}

// Mike's rule for what a hold may hold back: the screen (saver, lock, dark) and sleep, on power and on battery.
static void who_holds_what(void) {
    for (int ac = 0; ac < 2; ac++) {
        W.on_ac = ac;
        assert(!gate(&W, false) && !gate(&W, true));
        W.program_block = true;                                   // T3 Code, systemd-inhibit
        assert(!gate(&W, false) && !gate(&W, true) == !ac);
        W.program_block = false;
        W.root_block = true;                                      // the system's own
        assert(!gate(&W, false) && gate(&W, true));
        W.root_block = false;
        W.copying = true;                                         // a backup by Big Bro
        assert(!gate(&W, false) && gate(&W, true));
        W.copying = false;
        W.caffeine = true;                                        // a person's own
        assert(gate(&W, false) && gate(&W, true));
        W.caffeine = false;
        W.user_inhibit_until = -1;                                // bro keep the screen on
        assert(gate(&W, false) && gate(&W, true));
        W.user_inhibit_until = 0;
        int home = open(getenv("HOME"), O_RDONLY | O_DIRECTORY);  // bro update holds the home for the whole run
        assert(home >= 0 && flock(home, LOCK_EX) == 0);
        assert(!gate(&W, false) && gate(&W, true));
        close(home);
    }
    W.nsenders = 1;
    W.senders[0].count = INT_MAX;
    memset(W.senders[0].name, 'x', sizeof W.senders[0].name - 1);
    const char *reason = gate(&W, false);
    assert(strstr(reason, W.senders[0].name) && reason[strlen(reason) - 1] == ')');
    W.nsenders = 0;
    struct sockaddr_un address;
    char dir[sizeof address.sun_path - sizeof "/zone.sock" + 2];
    memset(dir, 'x', sizeof dir);
    dir[sizeof dir - 1] = 0;
    assert(!zone_ctl_address(&address, dir));
    dir[sizeof dir - 2] = 0;
    assert(zone_ctl_address(&address, dir) && strlen(address.sun_path) == sizeof address.sun_path - 1);

    W.on_ac = false;
    // The power key: the menu when unlocked. Locked, it asks for sleep (this private logind takes it once), and the
    // tap that wakes the computer is not a second one.
    snprintf(W.conf.power_key, sizeof W.conf.power_key, "menu");
    bool locked = W.locked;
    W.locked = false;
    assert(!strcmp(power_tap(&W), "menu"));
    W.locked = true;
    assert(!strcmp(power_tap(&W), "off"));
    W.conf.tap_to_sleep = W.root_block = true;
    assert(!strcmp(power_tap(&W), "held"));
    W.root_block = false;
    unsetenv("ZONE_TEST");
    assert(!strcmp(power_tap(&W), "sleep"));
    setenv("ZONE_TEST", "1", 1);
    assert(!strcmp(power_tap(&W), "woke"));
    W.nap_at = 0;
    W.woke_at = bro_now();
    assert(!strcmp(power_tap(&W), "woke"));
    W.locked = locked;
}

// The compositor hears once per move, and only that the lid is shut when the kernel does not say it is open.
static void compositor_hears(void) {
    char p[PATH_MAX], state[PATH_MAX], got[128];
    const char *run = getenv("XDG_RUNTIME_DIR");
    snprintf(state, sizeof state, "%s/lid-state", run);
    setenv("ZONE_LID_STATE", state, 1);
    snprintf(p, sizeof p, "%s/hypr", run);
    mkdir(p, 0700);
    snprintf(p, sizeof p, "%s/hypr/one", run);
    mkdir(p, 0700);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    assert(snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/one/.socket.sock", run) < (int)sizeof a.sun_path);
    unsetenv("ZONE_TEST");
    W.lid_closed = true;
    bro_write_file_atomic(state, "state:      closed\n", strlen("state:      closed\n"));
    tell_lid(&W);
    assert(!W.lid_told);                       // nobody there: it is told the next time
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    assert(!bind(s, (struct sockaddr *)&a, sizeof a) && !listen(s, 4));
    static const struct { bool shut; const char *kernel, *want; } say[] = {
        {true, "state:      closed\n", "HyprBroLid(true)"}, {true, "state:      closed\n", NULL},
        {true, "state:      open\n", "HyprBroLid(false)"}, {false, "state:      open\n", NULL},
        {true, "", "HyprBroLid(true)"}, {false, "state:      closed\n", "HyprBroLid(false)"}};
    for (size_t i = 0; i < sizeof say / sizeof *say; i++) {
        bro_write_file_atomic(state, say[i].kernel, strlen(say[i].kernel));
        W.lid_closed = say[i].shut;
        pid_t child = fork();
        if (!child) {
            struct pollfd wait = {.fd = s, .events = POLLIN};
            if (!poll(&wait, 1, 400)) _exit(say[i].want ? 1 : 0);
            int c = accept(s, NULL, NULL);
            ssize_t n = read(c, got, sizeof got - 1);
            if (n <= 0 || !say[i].want) _exit(1);
            got[n] = 0;
            _exit(write(c, "ok", 2) == 2 && strstr(got, say[i].want) ? 0 : 1);
        }
        int status;
        tell_lid(&W);
        assert(waitpid(child, &status, 0) == child && status == 0);
    }
    close(s);
    setenv("ZONE_TEST", "1", 1);
    W.lid_closed = false;
}

// A stand-in game: Send says which window it is, a stand-in compositor says where. Both are files here.
static void put(const char *dir, const char *name, const char *text_) {
    char p[PATH_MAX];
    snprintf(p, sizeof p, "%s/%s", dir, name);
    if (text_) bro_write_file_atomic(p, text_, strlen(text_));
    else unlink(p);
}
static void send_says(const char *level, const char *mode, const char *zone, const char *games) {
    char line[600];
    snprintf(line, sizeof line, "{\"level\":\"%s\",\"mode\":\"%s\",\"components\":{\"zone\":\"%s\"},\"inputs\":{\"games\":[%s]}}",
             level, mode, zone, games);
    mkdir(bro_state_dir(), 0700);
    put(bro_state_dir(), "send.json", line);
}
static void window(const char *run, const char *title, int full, int at, const char *focused) {
    char line[600];
    snprintf(line, sizeof line, "[{\"address\":\"0xaa\",\"class\":\"steam_app_42\",\"title\":\"%s\",\"fullscreen\":%d,"
             "\"workspace\":{\"id\":%d}},{\"address\":\"0xbb\",\"class\":\"firefox\",\"title\":\"Maps\",\"fullscreen\":0,"
             "\"workspace\":{\"id\":1}}]", title, full, at);
    put(run, "clients", line);
    snprintf(line, sizeof line, "{\"address\":\"%s\"}", focused);
    put(run, "activewindow", *focused ? line : "{}");
}
static void a_game_holds_the_screen(void) {
    const char *run = getenv("XDG_RUNTIME_DIR"), *game = "{\"class\":\"steam_app_42\",\"address\":\"0xaa\"}";
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/one/.socket.sock", run);
    unlink(a.sun_path);
    send_says("locked-in", "auto", "locked-in", game);
    bool locked = W.locked;
    W.locked = false;
    assert(gate(&W, false));                              // no answer: as Send says
    send_says("chill", "pinned", "chill", game);
    assert(!gate(&W, false));
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(!bind(s, (struct sockaddr *)&a, sizeof a) && !listen(s, 4));
    pid_t child = fork();
    if (!child) {
        for (;;) {
            char ask[64] = "", p[PATH_MAX];
            int c = accept(s, NULL, NULL);
            if (read(c, ask, sizeof ask - 1) > 2) {
                snprintf(p, sizeof p, "%s/%s", run, ask + 2);
                char *is = bro_read_file(p, NULL);
                if (is && write(c, is, strlen(is)) < 0) _exit(1);
                free(is);
            }
            close(c);
        }
    }
    put(run, "monitors", "[{\"activeWorkspace\":{\"id\":7},\"specialWorkspace\":{\"id\":0}},{\"activeWorkspace\":{\"id\":1}}]");
    static const struct { const char *level, *mode, *zone; } send[] = {
        {"full-send", "pinned", "full-send"},             // pinned by hand
        {"locked-in", "auto", "locked-in"},               // the usual ride
        {"chill", "auto", "chill"}};                      // Toggles: keep the level while gaming
    for (size_t i = 0; i < sizeof send / sizeof *send; i++) {
        send_says(send[i].level, send[i].mode, send[i].zone, game);
        window(run, "Skate", 2, 7, "0xaa");
        assert(gate(&W, false) && gate(&W, true));        // full screen and focused
        window(run, "Skate", 2, 7, "0xbb");
        assert(gate(&W, false));                          // full screen on the television, a browser here
        window(run, "Skate", 0, 1, "0xaa");
        assert(gate(&W, false));                          // in a window, focused
        window(run, "Skate", 0, 1, "0xbb");
        assert(!gate(&W, false) && !gate(&W, true));      // in a window behind the browser
        window(run, "Skate", 2, 3, "0xbb");
        assert(!gate(&W, false) && !gate(&W, true));      // left open on another workspace
        window(run, "Skate Launcher", 2, 7, "0xaa");
        assert(!gate(&W, false));                         // only its launcher
        window(run, "Skate", 2, 7, "0xaa");
        W.locked = true;
        assert(!gate(&W, true));                          // locked away: a laptop on battery may sleep
        W.locked = false;
        send_says(send[i].level, send[i].mode, send[i].zone, "");
        assert(!!gate(&W, false) == !strcmp(send[i].level, "locked-in"));   // gone; locked-in without a game is a choice
    }
    send_says("locked-in", "auto", "full-send", game);    // bro send keep zone --in locked-in
    assert(!gate(&W, false));
    send_says("locked-in", "pinned", "locked-in", "");    // locked in by hand
    assert(gate(&W, false));
    send_says("full-send", "auto", "full-send", "{\"class\":\"(gamemode)\"}");
    assert(gate(&W, false));                              // GameMode names no window: the full screen one is it
    window(run, "Skate", 0, 1, "0xaa");
    assert(!gate(&W, false));
    // The hold says nothing when it ends, so the saver comes due again after another full wait.
    struct ext_idle_notification_v1 *saver = W.n_saver;
    send_says("full-send", "pinned", "full-send", game);
    W.n_saver = (void *)&W.n_saver;
    bool covered = W.covered;
    W.covered = false;
    int straight = (int)W.locks;
    char lock[sizeof W.conf.lock_cmd];
    snprintf(lock, sizeof lock, "%s", W.conf.lock_cmd);
    snprintf(W.conf.lock_cmd, sizeof W.conf.lock_cmd, "true");
    n_idled(&W, W.n_saver);
    assert(W.blocked_idle && (int)W.locks == straight);
    window(run, "Skate", 2, 3, "0xbb");
    n_idled(&W, W.n_saver);
    assert((int)W.locks == straight + 1);                 // nobody came back: the lock (this profile has no saver)
    snprintf(W.conf.lock_cmd, sizeof W.conf.lock_cmd, "%s", lock);
    W.locks = (unsigned)straight;
    W.blocked_idle = W.saver_idle = false;
    W.covered = covered;
    W.n_saver = saver;
    W.locked = locked;
    kill(child, SIGKILL);
    waitpid(child, NULL, 0);
    close(s);
    unlink(a.sun_path);
    put(bro_state_dir(), "send.json", NULL);
}

int main(void) {
    if (!getenv("HYPRBRO_TEST_SANDBOX") || !getenv("DBUS_SYSTEM_BUS_ADDRESS") ||
        !getenv("DBUS_SESSION_BUS_ADDRESS") ||
        strcmp(getenv("DBUS_SYSTEM_BUS_ADDRESS"), getenv("DBUS_SESSION_BUS_ADDRESS"))) return 3;
    assert(sd_bus_open_system(&W.sys) >= 0);
    // Record the actual detached command, then fail without lock-notify.
    int calls[2];
    assert(pipe(calls) == 0);
    snprintf(W.conf.lock_cmd, sizeof W.conf.lock_cmd, "printf L >&%d; exit 1", calls[1]);
    W.conf.battery.suspend = 900;
    W.app.nouts = 1;
    strcpy(W.app.outs[0].name, "eDP-1");
    watch_lid(&W);
    change(true, false);
    assert(W.locks == 1 && lit);
    lk_locked(&W, NULL);
    assert(!lit);
    // Distinct notification identities without allocating Wayland proxies.
    W.n_saver = (void *)&W.n_saver;
    W.n_suspend = (void *)&W.n_suspend;
    W.n_screen = (void *)&W.n_screen;
    n_idled(&W, W.n_saver);
    n_idled(&W, W.n_suspend);
    W.locked = false; // these identities cannot be replaced, which a locked touch would do
    n_resumed(&W, W.n_screen);
    W.locked = true;
    W.n_saver = W.n_suspend = W.n_screen = NULL;
    assert(!W.suspend_idle);
    assert(!lit && !W.saver_runs);
    change(true, true);
    assert(!lit && !strcmp(W.logind_block, "sleep"));
    assert(!W.on_ac && W.prof.suspend == 900); // the battery times, with no word from Send
    // Sleep came due and a program's block refused it. When the block ends, the countdown starts again.
    assert(W.program_block && !W.root_block && !W.caffeine);
    W.suspend_idle = true;
    read_block_inhibited(&W);
    assert(!W.program_block && !W.suspend_idle);
    who_holds_what();
    caffeine_is_remembered();
    bool shut = W.lid_closed;
    compositor_hears();
    a_game_holds_the_screen();
    W.lid_closed = shut;
    change(false, true);
    assert(lit && W.locked);
    lk_unlocked(&W, NULL);
    change(true, true);
    assert(lit && W.locks == 1);
    change(true, false);
    assert(lit && W.locks == 2 && W.on_ac && W.prof.suspend == 0);
    change(false, false);
    lk_locked(&W, NULL); // late confirmation after quick reopen
    assert(lit);
    lk_unlocked(&W, NULL);
    W.app.nouts++;
    strcpy(W.app.outs[1].name, "HDMI-A-1");
    change(true, false);
    assert(W.locks == 2 && lit);
    start_saver(&W, true);
    assert(!W.saver_runs);
    W.app.outs[1].closed = true;
    reconcile_lid(&W, false);
    assert(W.locks == 3 && lit);
    change(false, false); // no confirmation from failed locker
    assert(lit && !W.locked);
    close(calls[1]);
    char calls_seen[4] = {0};
    for (int i = 0; i < 3; i++) assert(read(calls[0], calls_seen + i, 1) == 1);
    assert(read(calls[0], calls_seen + 3, 1) == 0 && !strcmp(calls_seen, "LLL"));
    close(calls[0]);
    sd_bus_flush_close_unref(W.sys);
    return 0;
}
