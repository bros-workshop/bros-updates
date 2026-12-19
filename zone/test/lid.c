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

int main(void) {
    if (!getenv("HYPRBRO_TEST_SANDBOX") || !getenv("DBUS_SYSTEM_BUS_ADDRESS") ||
        !getenv("DBUS_SESSION_BUS_ADDRESS") ||
        strcmp(getenv("DBUS_SYSTEM_BUS_ADDRESS"), getenv("DBUS_SESSION_BUS_ADDRESS"))) return 3;
    assert(sd_bus_open_system(&W.sys) >= 0);
    // Record the actual detached command, then fail without lock-notify.
    int calls[2];
    assert(pipe(calls) == 0);
    snprintf(W.conf.lock_cmd, sizeof W.conf.lock_cmd, "printf L >&%d; exit 1", calls[1]);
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
    n_resumed(&W, W.n_screen);
    W.n_saver = W.n_suspend = W.n_screen = NULL;
    assert(!W.suspend_idle);
    assert(!lit && !W.saver_runs);
    change(true, true);
    assert(!lit && !strcmp(W.logind_block, "sleep"));
    change(false, true);
    assert(lit && W.locked);
    lk_unlocked(&W, NULL);
    change(true, true);
    assert(lit && W.locks == 1);
    change(true, false);
    assert(lit && W.locks == 2);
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
