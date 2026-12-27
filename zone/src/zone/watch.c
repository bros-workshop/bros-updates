// watch.c - `hyprbro-zone watch`: the one thing that owns idle in a HyprBro session.
//
// Blocks in a single poll() on: the Wayland fd (ext-idle-notify v2, hyprland lock-notify, output power),
// a signalfd, the control socket, the system bus (logind BlockInhibited changes, PrepareForSleep) and a
// session-bus monitor that only sees org.freedesktop.ScreenSaver Inhibit/UnInhibit calls (they go to
// Noctalia, which owns the name; nothing else would ever learn about them). Hyprland does the counting:
// every stage is its own idle notification, so the daemon sleeps until something actually happens.
//
// Stages (profile = AC or battery at the moment the stage is armed):
//   idle s (obeys idle inhibitors)    -> gate -> saver process (it locks at its hand-off) or straight lock
//   locked (anyone's lock) + screen_off s of no input (input-idle: ignores inhibitors) -> DPMS off
//   suspend s (obeys inhibitors)      -> gate -> lock if needed -> logind Suspend(false) (logind's own blocks win)
// gate() is the one place that decides who can hold which stage back.
// SPDX-License-Identifier: MIT
#include "zconf.h"
#include "zone.h"

#include "ext-idle-notify-v1-client-protocol.h"
#include "hyprland-lock-notify-v1-client-protocol.h"

#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <json-c/json.h>
#include <limits.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <systemd/sd-bus.h>
#include <time.h>
#include <unistd.h>

#define MAX_SENDERS 64

struct watch {
    struct bro_app app;
    struct zconf conf;
    struct zprofile prof;
    bool on_ac;
    struct ext_idle_notification_v1 *n_saver, *n_screen, *n_suspend;
    struct ext_idle_notification_v1 *n_again;   // a game held the saver and says nothing when it ends: look again
    bool saver_idle, screen_idle, suspend_idle;
    bool blocked_idle;          // went idle while a gate held: re-arm when the gate clears
    char blocked_why[128];
    struct hyprland_lock_notification_v1 *lockn;
    bool locked, dpms_off;
    bool lid_closed, lid_battery, power_known, covered;
    int lid_told;                // what the compositor knows of the lid: 0 not told, 1 open, 2 shut
    pid_t saver_pid;
    double saver_started;
    char saver_name[24];
    int saver_last_rc;
    // inhibitors
    double user_inhibit_until;   // 0 none, <0 forever, else a deadline (see inhibit_now)
    unsigned long long inhibit_revision, inhibit_ticket;
    struct { char name[64]; int count; } senders[MAX_SENDERS];
    int nsenders;
    char logind_block[128];
    bool caffeine, program_block, root_block, copying;   // who holds logind's "idle" or "sleep" (see read_inhibitors)
    uint32_t caffeine_pid;                      // the shell that holds Caffeine, or held it last
    double caffeine_off_at;                     // it let go: switched off, or on its way out? decided then (0: not asked)
    // sleep
    bool asleep;                 // between logind's two PrepareForSleep signals
    double woke_at, nap_at;      // the tap that wakes the computer must not put it back to sleep
    // fds
    int sfd, ctl_fd, lock_fd, pk_fd;
    sd_bus *sys, *mon;
    char self[1024];
    char state[32];
    double state_since;
    unsigned saver_runs, locks, dpms_offs;
};

static struct watch W;

static void set_state(struct watch *w, const char *s) {
    if (strcmp(w->state, s)) {
        snprintf(w->state, sizeof w->state, "%s", s);
        w->state_since = bro_now();
        LOGI("state: %s", s);
    }
}

static int dbus_inhibits(struct watch *w) {
    int n = 0;
    for (int i = 0; i < w->nsenders; i++) n += w->senders[i].count;
    return n;
}

static double inhibit_now(const struct watch *w) {
    if (!w->inhibit_ticket) return bro_now();
    // An announced end time includes time spent asleep after a manual suspend.
    struct timespec ts;
    clock_gettime(CLOCK_BOOTTIME, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static bool user_inhibited(const struct watch *w) {
    return w->user_inhibit_until < 0 || (w->user_inhibit_until > 0 && inhibit_now(w) < w->user_inhibit_until);
}

// ------------------------------------------------------------------------------------------ notifications
static void n_idled(void *data, struct ext_idle_notification_v1 *n);
static void n_resumed(void *data, struct ext_idle_notification_v1 *n);
static const struct ext_idle_notification_v1_listener n_listener = {n_idled, n_resumed};

static struct ext_idle_notification_v1 *make_notification(struct watch *w, double secs, bool input_only) {
    if (secs <= 0 || !w->app.idle || !w->app.seat) return NULL;
    uint32_t ms = secs * 1000 > 4e9 ? 4000000000u : (uint32_t)(secs * 1000);
    struct ext_idle_notification_v1 *n;
    if (input_only && w->app.idle_version >= 2)
        n = ext_idle_notifier_v1_get_input_idle_notification(w->app.idle, ms, w->app.seat);
    else
        n = ext_idle_notifier_v1_get_idle_notification(w->app.idle, ms, w->app.seat);
    ext_idle_notification_v1_add_listener(n, &n_listener, w);
    return n;
}

static void drop(struct ext_idle_notification_v1 **n) {
    if (*n) ext_idle_notification_v1_destroy(*n);
    *n = NULL;
}

static void arm(struct watch *w, const char *why) {
    w->on_ac = w->power_known ? !w->lid_battery : bro_on_ac() != 0;
    w->prof = w->on_ac ? w->conf.ac : w->conf.battery;
    drop(&w->n_saver);
    drop(&w->n_again);
    drop(&w->n_suspend);
    w->saver_idle = w->suspend_idle = false;
    w->blocked_idle = false;
    w->n_saver = make_notification(w, w->prof.idle, false);
    w->n_suspend = make_notification(w, w->prof.suspend, false);
    // While the screens are dark, the old notification is the one that hears the next touch. A new one says nothing
    // until it has gone idle itself, so the screens would stay dark under someone's hands.
    if (w->locked && !(w->dpms_off && w->screen_idle)) {
        drop(&w->n_screen);
        w->screen_idle = false;
        w->n_screen = make_notification(w, w->prof.screen_off, true);
    }
    wl_display_flush(w->app.dpy);
    LOGI("armed (%s): %s profile, idle %.0fs, saver %.0fs, screen off %.0fs after lock, suspend %s", why,
         w->on_ac ? "AC" : "battery", w->prof.idle, w->prof.saver, w->prof.screen_off,
         w->prof.suspend > 0 ? "on" : "off");
    if (!w->saver_pid && !w->locked) set_state(w, "active");
}

static void dpms(struct watch *w, bool on) {
    if ((on && w->covered) || on == !w->dpms_off) return;
    if (bro_power_set_all(&w->app, on)) {
        w->dpms_off = !on;
        if (!on) w->dpms_offs++;
        LOGI("screens %s", on ? "on" : "off");
    }
}

// ------------------------------------------------------------------------------------------ actions
static void spawn_detached(const char *cmd) {
    pid_t p = fork();
    if (p == 0) {
        setsid();
        if (fork() == 0) {
            signal(SIGPIPE, SIG_DFL);
            int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
            if (fd >= 0) dup2(fd, 0), dup2(fd, 1);
            execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
            _exit(127);
        }
        _exit(0);
    }
    if (p > 0) waitpid(p, NULL, 0);
}

// An update, an undo or an install must finish before the computer sleeps, and none of them asks logind. pacman holds
// its database lock; `bro update` and Apps hold theirs for the whole run. A pacman lock from before this start is stale.
static bool locked_by_someone(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return false;
    bool busy = flock(fd, LOCK_SH | LOCK_NB) < 0 && errno == EWOULDBLOCK;
    close(fd);
    return busy;
}
static bool installing(void) {
    struct stat st;
    struct timespec up;
    clock_gettime(CLOCK_BOOTTIME, &up);
    if (stat("/var/lib/pacman/db.lck", &st) == 0 && st.st_mtime >= time(NULL) - up.tv_sec) return true;
    const char *home = getenv("HOME");
    char apps[PATH_MAX];
    snprintf(apps, sizeof apps, "%s/apps/operation.lock", bro_state_dir());
    return (home && *home && locked_by_someone(home)) || locked_by_someone(apps);
}

// The shelf's Caffeine tile is a person's own hold, like `bro keep the screen on`: it holds everything.
// false makes it hold back sleep only, and leaves the saver, the lock and the dark screens alone.
static const bool caffeine_holds_the_screen = true;

// One question to the compositor. NULL: no answer.
static char *compositor(const char *ask) {
    const char *run = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (!run || !sig || snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/%s/.socket.sock", run, sig) >= (int)sizeof a.sun_path)
        return NULL;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return NULL;
    struct timeval wait = {.tv_sec = 1};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &wait, sizeof wait);
    char *reply = NULL, part[4096];
    size_t n = 0;
    FILE *all = open_memstream(&reply, &n);
    ssize_t r = -1;
    if (all && connect(fd, (struct sockaddr *)&a, sizeof a) == 0 && write(fd, ask, strlen(ask)) == (ssize_t)strlen(ask))
        while ((r = read(fd, part, sizeof part)) > 0) fwrite(part, 1, (size_t)r, all);
    if (all) fclose(all);
    close(fd);
    if (r == 0 && n) return reply;
    free(reply);
    return NULL;
}

static struct json_object *compositor_json(const char *ask) {
    char *s = compositor(ask);
    struct json_object *j = s ? json_tokener_parse(s) : NULL;
    free(s);
    return j;
}
static const char *text(struct json_object *o, const char *key) {
    const char *s = json_object_get_string(json_object_object_get(o, key));
    return s ? s : "";
}
static int64_t workspace(struct json_object *o, const char *key) {
    return json_object_get_int64(json_object_object_get(json_object_object_get(o, key), "id"));
}

// A game counts while someone can be playing it: its window is focused, or full screen on a display that shows it. A
// launcher does not count, nor a game left open on another workspace. Send knows which windows are games, and the
// compositor knows where they are. 1 yes, 0 no, -1 the compositor did not answer.
static int game_in_front(struct json_object *games) {
    struct json_object *windows = compositor_json("j/clients"), *screens = compositor_json("j/monitors"),
                       *active = compositor_json("j/activewindow");
    int found = json_object_is_type(windows, json_type_array) && json_object_is_type(screens, json_type_array) ? 0 : -1;
    for (size_t i = 0; found == 0 && i < json_object_array_length(windows); i++) {
        struct json_object *win = json_object_array_get_idx(windows, i);
        const char *address = text(win, "address");
        if (strcasestr(text(win, "title"), "launcher") || strcasestr(text(win, "class"), "launcher")) continue;
        bool full = false;
        if (json_object_get_int(json_object_object_get(win, "fullscreen")) & 2)
            for (size_t k = 0; k < json_object_array_length(screens); k++) {
                struct json_object *scr = json_object_array_get_idx(screens, k);
                int64_t at = workspace(win, "workspace");
                full |= at == workspace(scr, "activeWorkspace") || at == workspace(scr, "specialWorkspace");
            }
        if (!full && (!*address || strcmp(address, text(active, "address")))) continue;
        for (size_t k = 0; !found && k < json_object_array_length(games); k++) {
            const char *game = text(json_object_array_get_idx(games, k), "address");
            found = *game ? !strcmp(game, address) : full;   // GameMode names no window: the full screen one is it
        }
    }
    json_object_put(windows);
    json_object_put(screens);
    json_object_put(active);
    return found;
}

// Whatever level Send rides at: a level that a person pinned must not let the lock come down over their game.
static const char *playing(struct watch *w) {
    char p[PATH_MAX];
    snprintf(p, sizeof p, "%s/send.json", bro_state_dir());
    enum bro_level l = bro_send_level("zone");
    struct json_object *send = json_object_from_file(p), *in = json_object_object_get(send, "inputs"),
                       *games = json_object_object_get(in, "games");
    const char *why = NULL;
    if (!json_object_is_type(games, json_type_array) || !json_object_array_length(games) || !strcmp(text(send, "mode"), "pinned"))
        why = l == BRO_LOCKEDIN ? "Send says locked-in" : NULL;
    bool kept = l != BRO_LOCKEDIN && !strcmp(text(send, "level"), "locked-in");   // `bro send keep zone --in locked-in`
    if (!why && !kept && !w->locked && json_object_is_type(games, json_type_array) && json_object_array_length(games)) {
        int front = game_in_front(games);
        if (front > 0 || (front < 0 && l == BRO_LOCKEDIN)) why = "a game is in front";
    }
    json_object_put(send);
    return why;
}

// Who can hold back what (Mike, December 23, 2026). NULL: go ahead.
//   a person's own hold, a film or a game (they ask the desktop)   everything, on any power
//   an update, an undo, an install, Big Bro copying files, root    sleep, on any power
//   a program that asks the system to stay awake                   sleep, and only on power
// logind still refuses to sleep while a program holds a "sleep" block, on battery too. Then n_idled() knocks for the
// battery-sleep helper (peaceout/root/battery-sleep), which checks everything again for itself.
static const char *gate(struct watch *w, bool for_suspend) {
    static char why[sizeof w->blocked_why];
    if (user_inhibited(w)) return "bro zone inhibit";
    if (w->caffeine && (for_suspend || caffeine_holds_the_screen)) return "Caffeine";
    int d = dbus_inhibits(w);
    if (d > 0) {
        snprintf(why, sizeof why, "%d ScreenSaver inhibit(s) (%s)", d, w->nsenders ? w->senders[0].name : "?");
        return why;
    }
    const char *game = playing(w);
    if (game || !for_suspend) return game;
    if (installing()) return "an update or an install";
    if (w->root_block) return "the system";
    if (w->copying) return "a copy or a backup";
    if (w->program_block && w->on_ac) return "a program, while on power";
    return NULL;
}

static void start_saver(struct watch *w, bool manual) {
    if (w->saver_pid || w->lid_closed) return;
    enum bro_level l = bro_send_level("zone");
    double dur = w->prof.saver;
    // at locked-in the graphics belong to a game, even one that waits on another workspace
    bool skip = dur <= 0 || bro_bailed() || l == BRO_LOCKEDIN || (l == BRO_CHILL && !strcmp(w->conf.chill, "skip") && !manual);
    if (manual && dur <= 0) dur = 60;
    if (skip && !manual) {
        LOGI("idle: straight to the lock (%s)", bro_bailed() ? "bailed: plain lock" : dur <= 0 ? "no saver in this profile" : "chill = skip");
        spawn_detached(w->conf.lock_cmd);
        w->locks++;
        set_state(w, "locking");
        return;
    }
    char dur_s[32];
    snprintf(dur_s, sizeof dur_s, "%.1f", dur);
    pid_t p = fork();
    if (p == 0) {
        sigset_t all;
        sigemptyset(&all);
        sigprocmask(SIG_SETMASK, &all, NULL);
        signal(SIGPIPE, SIG_DFL);
        const char *argv[16];
        int n = 0;
        argv[n++] = w->self;
        argv[n++] = "saver";
        argv[n++] = "--saver";
        argv[n++] = w->conf.saver;
        argv[n++] = "--duration";
        argv[n++] = dur_s;
        argv[n++] = "--lock-cmd";
        argv[n++] = w->conf.lock_cmd;
        if (manual) argv[n++] = "--manual";
        argv[n] = NULL;
        execv(w->self, (char **)argv);
        _exit(127);
    }
    if (p < 0) {
        LOGE("fork: %s", strerror(errno));
        return;
    }
    w->saver_pid = p;
    w->saver_started = bro_now();
    w->saver_runs++;
    snprintf(w->saver_name, sizeof w->saver_name, "%s", w->conf.saver);
    set_state(w, "saver");
    LOGI("saver started (pid %d, %s, %.0fs%s)", p, w->conf.saver, dur, manual ? ", manual" : "");
}

static void stop_saver(struct watch *w, const char *why) {
    if (!w->saver_pid) return;
    LOGI("dismissing the saver (%s)", why);
    kill(w->saver_pid, SIGUSR1);
}

static bool do_suspend(struct watch *w) {
    const char *stub = getenv("ZONE_SUSPEND_CMD");
    if (stub && *stub) {
        LOGI("suspend (stub): %s", stub);
        spawn_detached(stub);
        return true;
    }
    if (getenv("HYPRBRO_TEST") || getenv("ZONE_TEST")) {
        LOGW("test mode without ZONE_SUSPEND_CMD: refusing to suspend for real");
        return false;
    }
    if (!w->sys) return false;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                               "Suspend", &err, NULL, "b", 0);
    if (r < 0) LOGW("suspend refused: %s", err.message ? err.message : strerror(-r));
    else LOGI("suspend requested");
    sd_bus_error_free(&err);
    if (r >= 0) w->nap_at = bro_now();
    return r >= 0;
}

// Sleep on battery past a program's block. The helper reads nothing and trusts nothing: connecting is the whole message.
// It is not there on a computer without a battery or before the system step ran, and then the program's block stands.
static void knock(void) {
    const char *path = getenv("ZONE_KNOCK");   // tests
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", path && *path ? path : "/run/bros-battery-sleep.sock");
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return;
    LOGI("asked for sleep past a program's block: %s", connect(fd, (struct sockaddr *)&a, sizeof a) == 0 ? "knocked" : strerror(errno));
    close(fd);
}

// Sleep came due and something holds it. Not every hold says when it ends, so it comes due again after another full
// wait. A hold that does say starts that wait itself (gate_cleared).
static void suspend_again(struct watch *w) {
    drop(&w->n_suspend);
    w->n_suspend = make_notification(w, w->prof.suspend, false);
}

// The power key on a locked screen. Returns what the caller should do: "menu" opens Peace Out, "held" says on the lock
// that the computer cannot sleep yet, anything else is done.
#define WAKE_TAP 2.0   // s: the tap that woke the computer can arrive just after it
static const char *power_tap(struct watch *w) {
    if (strcmp(w->conf.power_key, "menu")) return "system";
    if (!w->locked) return "menu";
    if (!w->conf.tap_to_sleep) return "off";
    if (w->sys) while (sd_bus_process(w->sys, NULL) > 0) {}   // a wake-up that is still in the queue comes first
    double now = bro_now();   // stands still while the computer sleeps
    if (w->asleep || (w->woke_at > 0 && now - w->woke_at < WAKE_TAP) || (w->nap_at > 0 && now - w->nap_at < 2 * WAKE_TAP)) return "woke";
    if (installing() || w->root_block || w->copying) return "held";
    return do_suspend(w) ? "sleep" : "held";
}

// ------------------------------------------------------------------------------------------ idle events
static void n_idled(void *data, struct ext_idle_notification_v1 *n) {
    struct watch *w = data;
    if (n == w->n_again) {
        drop(&w->n_again);
        n = w->n_saver;
    }
    if (w->covered && (n != w->n_saver || w->locked || w->lid_battery)) return;
    if (n == w->n_saver) {
        w->saver_idle = true;
        if (w->locked) {
            LOGI("idle while locked: nothing to start");
            return;
        }
        const char *g = gate(w, false);
        if (g) {
            w->blocked_idle = true;
            snprintf(w->blocked_why, sizeof w->blocked_why, "%s", g);
            set_state(w, "idle-blocked");
            LOGI("idle, but held: %s", g);
            drop(&w->n_again);
            w->n_again = make_notification(w, w->prof.idle, false);
            return;
        }
        // Big Bro rechecks Zone, AC power and memory before doing any work.
        if (w->on_ac && !bro_bailed() && !getenv("ZONE_TEST") && !getenv("HYPRBRO_TEST") &&
            (!getenv("HYPRBRO_NO_LIVE") || strcmp(getenv("HYPRBRO_NO_LIVE"), "1")) &&
            (!getenv("HYPRBRO_NO_SYSTEMCTL") || strcmp(getenv("HYPRBRO_NO_SYSTEMCTL"), "1"))) {
            char marker[PATH_MAX];
            snprintf(marker, sizeof marker, "%s/installed/bigbro", bro_state_dir());
            if (access(marker, F_OK) == 0)
                spawn_detached("systemctl --user start --no-block bros-bigbro-prepare.service");
        }
        // Keep normal idle locking on an external display, without a saver.
        if (w->lid_closed) {
            spawn_detached(w->conf.lock_cmd);
            w->locks++;
        } else start_saver(w, false);
    } else if (n == w->n_screen) {
        w->screen_idle = true;
        if (w->locked) dpms(w, false);
    } else if (n == w->n_suspend) {
        w->suspend_idle = true;
        const char *g = gate(w, true);
        if (g) {
            LOGI("suspend held: %s", g);
            suspend_again(w);
            return;
        }
        if (!w->locked) spawn_detached(w->conf.lock_cmd);
        if (!do_suspend(w)) {
            if (!w->on_ac && w->locked && w->program_block && !w->root_block && !w->copying) knock();
            suspend_again(w);
        }
    }
}

static void n_resumed(void *data, struct ext_idle_notification_v1 *n) {
    struct watch *w = data;
    if (n == w->n_saver) {
        w->saver_idle = false;
        w->blocked_idle = false;
        drop(&w->n_again);
        if (w->saver_pid) stop_saver(w, "input");
        else if (!w->locked) set_state(w, "active");
    } else if (n == w->n_screen) {
        w->screen_idle = false;
        dpms(w, true);
        if (w->locked) {   // the times may have changed while it was dark
            drop(&w->n_screen);
            w->n_screen = make_notification(w, w->prof.screen_off, true);
        }
    } else if (n == w->n_suspend)
        w->suspend_idle = false;
}

static void gate_cleared(struct watch *w, const char *what) {
    // Suspend can come due even while locked, with no saver countdown to restart.
    if (!(w->blocked_idle && !gate(w, false)) && !(w->suspend_idle && !gate(w, true))) return;
    LOGI("%s cleared while idle: restarting the countdown", what);
    arm(w, what);
}

// ------------------------------------------------------------------------------------------ lock notify
static void lk_locked(void *data, struct hyprland_lock_notification_v1 *n) {
    struct watch *w = data;
    w->locked = true;
    if (w->covered && !w->lid_battery) dpms(w, false);
    set_state(w, "locked");
    drop(&w->n_screen);
    w->screen_idle = false;
    w->n_screen = make_notification(w, w->prof.screen_off, true);
}
static void lk_unlocked(void *data, struct hyprland_lock_notification_v1 *n) {
    struct watch *w = data;
    w->locked = false;
    drop(&w->n_screen);
    dpms(w, true);
    set_state(w, "active");
    arm(w, "unlocked");
}
static const struct hyprland_lock_notification_v1_listener lock_listener = {lk_locked, lk_unlocked};

// ------------------------------------------------------------------------------------------ D-Bus
static int sender_idx(struct watch *w, const char *name, bool create) {
    for (int i = 0; i < w->nsenders; i++)
        if (!strcmp(w->senders[i].name, name)) return i;
    if (!create || w->nsenders >= MAX_SENDERS) return -1;
    snprintf(w->senders[w->nsenders].name, 64, "%s", name);
    w->senders[w->nsenders].count = 0;
    return w->nsenders++;
}
static void sender_drop(struct watch *w, int i) {
    w->senders[i] = w->senders[--w->nsenders];
}

static void caffeine_restore(struct watch *w);

static int on_monitor_msg(sd_bus_message *m, void *ud, sd_bus_error *e) {
    struct watch *w = ud;
    const char *iface = sd_bus_message_get_interface(m), *member = sd_bus_message_get_member(m);
    const char *sender = sd_bus_message_get_sender(m);
    if (!iface || !member) return 1;
    if (!strcmp(iface, "org.freedesktop.ScreenSaver") && sender) {
        if (!strcmp(member, "Inhibit")) {
            const char *app = "", *reason = "";
            sd_bus_message_read(m, "ss", &app, &reason);
            int i = sender_idx(w, sender, true);
            if (i >= 0) w->senders[i].count++;
            LOGI("ScreenSaver inhibit from %s (%s: %s), total %d", sender, app, reason, dbus_inhibits(w));
            if (w->saver_pid) stop_saver(w, "a ScreenSaver inhibit arrived");
        } else if (!strcmp(member, "UnInhibit")) {
            int i = sender_idx(w, sender, false);
            if (i >= 0 && --w->senders[i].count <= 0) sender_drop(w, i);
            LOGI("ScreenSaver uninhibit from %s, total %d", sender, dbus_inhibits(w));
            if (!dbus_inhibits(w)) gate_cleared(w, "ScreenSaver inhibit");
        }
    } else if (!strcmp(iface, "org.freedesktop.DBus") && !strcmp(member, "NameOwnerChanged")) {
        const char *name = "", *old = "", *new_ = "";
        sd_bus_message_read(m, "sss", &name, &old, &new_);
        if (!strcmp(name, "org.freedesktop.ScreenSaver") && *new_) caffeine_restore(w);
        if (name[0] == ':' && !*new_) {
            int i = sender_idx(w, name, false);
            if (i >= 0) {
                sender_drop(w, i);
                LOGI("inhibiting client %s left the bus, total %d", name, dbus_inhibits(w));
                if (!dbus_inhibits(w)) gate_cleared(w, "ScreenSaver inhibit");
            }
        }
    }
    return 1;   // always handled: a monitor connection must never send a reply
}

static sd_bus *open_monitor(struct watch *w) {
    sd_bus *b = NULL;
    const char *addr = getenv("ZONE_MONITOR_BUS");
    int r;
    if (addr && *addr) {
        if (sd_bus_new(&b) < 0) return NULL;
        sd_bus_set_address(b, addr);
        sd_bus_set_bus_client(b, 1);
        r = sd_bus_start(b);
    } else
        r = sd_bus_open_user(&b);
    if (r < 0) {
        LOGW("session bus: %s (ScreenSaver inhibits not tracked)", strerror(-r));
        sd_bus_unref(b);
        return NULL;
    }
    sd_bus_message *m = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    r = sd_bus_message_new_method_call(b, &m, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                                       "org.freedesktop.DBus.Monitoring", "BecomeMonitor");
    if (r >= 0) r = sd_bus_message_open_container(m, 'a', "s");
    static const char *rules[] = {
        "type='method_call',interface='org.freedesktop.ScreenSaver',member='Inhibit'",
        "type='method_call',interface='org.freedesktop.ScreenSaver',member='UnInhibit'",
        "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged'",
    };
    for (size_t i = 0; r >= 0 && i < 3; i++) r = sd_bus_message_append(m, "s", rules[i]);
    if (r >= 0) r = sd_bus_message_close_container(m);
    if (r >= 0) r = sd_bus_message_append(m, "u", 0);
    if (r >= 0) r = sd_bus_call(b, m, 0, &err, NULL);
    sd_bus_message_unref(m);
    if (r < 0) {
        LOGW("BecomeMonitor: %s (ScreenSaver inhibits not tracked)", err.message ? err.message : strerror(-r));
        sd_bus_error_free(&err);
        sd_bus_unref(b);
        return NULL;
    }
    sd_bus_add_filter(b, NULL, on_monitor_msg, w);
    LOGI("watching org.freedesktop.ScreenSaver inhibits");
    return b;
}

// The Caffeine tile takes its hold in the shell's own process. Any program can use the same words.
static bool is_shell(uint32_t pid) {
    char p[64], exe[PATH_MAX];
    snprintf(p, sizeof p, "/proc/%u/exe", pid);
    ssize_t n = readlink(p, exe, sizeof exe - 1);
    if (n <= 0) return false;
    exe[n] = 0;
    char *old = strstr(exe, " (deleted)");   // the shell outlives its own update until it restarts
    if (old && !old[10]) *old = 0;
    const char *name = strrchr(exe, '/');
    return name && !strcmp(name + 1, "noctalia");
}

static void read_inhibitors(struct watch *w) {
    w->caffeine = w->program_block = w->root_block = w->copying = false;
    if (!strstr(w->logind_block, "idle") && !strstr(w->logind_block, "sleep")) return;
    sd_bus_message *m = NULL;
    const char *what, *who, *why, *mode;
    uint32_t uid, pid;
    if (sd_bus_call_method(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                           "ListInhibitors", NULL, &m, "") < 0 || sd_bus_message_enter_container(m, 'a', "(ssssuu)") < 0)
        w->program_block = true;   // someone holds it and logind did not say who
    else
        while (sd_bus_message_read(m, "(ssssuu)", &what, &who, &why, &mode, &uid, &pid) > 0) {
            if (strncmp(mode, "block", 5) || (!strstr(what, "idle") && !strstr(what, "sleep"))) continue;
            if (!uid) w->root_block = true;
            else if (uid == getuid() && !strcmp(what, "idle") && !strcmp(who, "noctalia") && !strcmp(why, "Caffeine") && is_shell(pid))
                w->caffeine = true, w->caffeine_pid = pid;
            else if (uid == getuid() && !strcmp(who, "Big Bro")) w->copying = true;   // bigbro/job_power.py
            else w->program_block = true;
        }
    sd_bus_message_unref(m);
}

// ------------------------------------------------------------------------------------------ the Caffeine tile
// The shell forgets the tile when it restarts (an update, a crash). One line in the runtime folder remembers it for
// this session: "SIGNATURE on|off". The first look in a session follows the person's sign-in choice.
static void caffeine_path(char *p, size_t n) { snprintf(p, n, "%s/caffeine", bro_runtime_dir()); }

static void caffeine_note(bool on) {
    char p[PATH_MAX], line[256];
    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    caffeine_path(p, sizeof p);
    int n = snprintf(line, sizeof line, "%s %s\n", sig ? sig : "-", on ? "on" : "off");
    if (n > 0 && n < (int)sizeof line) bro_write_file_atomic(p, line, (size_t)n);
}

// At our start, and whenever the shell takes org.freedesktop.ScreenSaver (it has just started).
static void caffeine_restore(struct watch *w) {
    char p[PATH_MAX], sig[200] = "", state[8] = "";
    const char *now = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    caffeine_path(p, sizeof p);
    char *line = bro_read_file(p, NULL);
    bool known = line && sscanf(line, "%199s %7s", sig, state) == 2 && !strcmp(sig, now ? now : "-");
    bool on = known ? !strcmp(state, "on") : w->conf.caffeine_at_sign_in || w->caffeine;
    free(line);
    if (!known) caffeine_note(on);
    if (!on || w->caffeine || getenv("ZONE_TEST") || getenv("HYPRBRO_TEST")) return;
    LOGI("Caffeine was on: switching it back on");
    // the shell takes its name a moment before it listens
    spawn_detached("i=0; while [ $i -lt 20 ]; do [ \"$(noctalia msg caffeine-enable 2>/dev/null)\" = ok ] && exit; i=$((i+1)); sleep 0.5; done");
}

static void caffeine_moved(struct watch *w) {
    if (w->caffeine) w->caffeine_off_at = 0, caffeine_note(true);
    else w->caffeine_off_at = bro_now() + 3;   // a shell that leaves lets go first, and is gone by then
}

static void caffeine_settle(struct watch *w) {
    if (w->caffeine_off_at <= 0 || bro_now() < w->caffeine_off_at) return;
    w->caffeine_off_at = 0;
    if (is_shell(w->caffeine_pid)) caffeine_note(false);
}

static void read_block_inhibited(struct watch *w) {
    char *v = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (sd_bus_get_property_string(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1",
                                   "org.freedesktop.login1.Manager", "BlockInhibited", &err, &v) >= 0) {
        bool caffeine = w->caffeine, program = w->program_block, root = w->root_block, copying = w->copying;
        snprintf(w->logind_block, sizeof w->logind_block, "%s", v);
        read_inhibitors(w);
        if (caffeine != w->caffeine || program != w->program_block || root != w->root_block || copying != w->copying)
            LOGI("held awake by:%s%s%s%s%s", w->caffeine ? " Caffeine" : "", w->program_block ? " a program" : "",
                 w->root_block ? " the system" : "", w->copying ? " a copy" : "",
                 w->caffeine || w->program_block || w->root_block || w->copying ? "" : " nobody");
        if (caffeine != w->caffeine) caffeine_moved(w);
        // logind refused our sleep while a program blocked it, and will not come back to it. Count down again.
        if ((caffeine && !w->caffeine) || (program && !w->program_block) || (root && !w->root_block) || (copying && !w->copying))
            gate_cleared(w, "a hold");
        free(v);
    }
    sd_bus_error_free(&err);
}

// UPower sends lid edges even when the user has replaced the compositor config.
// Only blank after lock-notify confirms a frame. A late lock after a quick reopen
// must never blank the open panel.
static bool panel_only(const struct bro_app *a) {
    bool panel = false;
    for (int i = 0; i < a->nouts; i++) {
        const struct bro_out *o = &a->outs[i];
        if (o->closed) continue;
        if (strncmp(o->name, "eDP", 3) && strncmp(o->name, "LVDS", 4) && strncmp(o->name, "DSI", 3))
            return false;
        panel = true;
    }
    return panel;
}

static void reconcile_lid(struct watch *w, bool plugged) {
    bool covered = w->lid_closed && panel_only(&w->app);
    if (covered == w->covered && !(covered && plugged)) return;
    w->covered = covered;
    if (!covered) {
        dpms(w, true);
        arm(w, "lid open or external display");
    } else if (!w->lid_battery) {
        if (w->locked) dpms(w, false);
        else {
            struct zconf defaults;
            zconf_defaults(&defaults);
            spawn_detached(strcmp(w->conf.lock_cmd, defaults.lock_cmd) ? w->conf.lock_cmd :
                           "bro lock -d --no-anim || loginctl lock-session");
            w->locks++;
        }
    }
}

// The compositor takes the laptop's own screen off the desktop while the lid is shut next to another display
// (hypr/config/lid.lua), and brings it back by itself. All it needs from here is the lid. Shut takes two witnesses,
// UPower and the kernel, so a sensor that sticks can not take the screen from a person who is looking at it.
static bool kernel_says_open(void) {
    const char *at = getenv("ZONE_LID_STATE");   // tests
    glob_t g = {0};
    bool open = false;
    if (!glob(at ? at : "/proc/acpi/button/lid/*/state", 0, NULL, &g))
        for (size_t i = 0; i < g.gl_pathc; i++) {
            char *s = bro_read_file(g.gl_pathv[i], NULL);
            open |= s && strstr(s, "open");
            free(s);
        }
    globfree(&g);
    return open;
}

static void tell_lid(struct watch *w) {
    int now = w->lid_closed && !kernel_says_open() ? 2 : 1;
    if (now == w->lid_told) return;
    if (getenv("ZONE_TEST")) return;
    char ask[96];
    snprintf(ask, sizeof ask, "eval if HyprBroLid then HyprBroLid(%s) end", now == 2 ? "true" : "false");
    char *reply = compositor(ask);
    if (!reply) LOGW("the compositor did not hear about the lid");
    else {
        w->lid_told = now;
        LOGI("lid %s, told the compositor: %.40s", now == 2 ? "shut" : "open", reply);
    }
    free(reply);
}

static void update_lid(struct watch *w, bool closed, bool battery) {
    bool unplugged = w->lid_closed && closed && battery && !w->lid_battery;
    bool plugged = w->lid_closed && closed && !battery && w->lid_battery;
    w->lid_closed = closed;
    w->lid_battery = battery;
    w->power_known = true;
    if (closed) stop_saver(w, "lid closed");
    tell_lid(w);
    reconcile_lid(w, plugged);
    // Send only calls when its level changes. A pinned level must not keep the other power source's times.
    if (w->on_ac == battery) arm(w, battery ? "charger out" : "charger in");
    // logind 262's button_recheck is an sd-event post source. Give it an
    // event after the AC change even on an otherwise quiet bus. It alone
    // decides whether to suspend (including docking and low-level inhibitors).
    if (unplugged) read_block_inhibited(w);
}

#define UPOWER "org.freedesktop.UPower"
#define UPATH "/org/freedesktop/UPower"

static void read_lid(struct watch *w) {
    int closed, battery;
    if (sd_bus_get_property_trivial(w->sys, UPOWER, UPATH, UPOWER, "LidIsClosed", NULL, 'b', &closed) < 0)
        return;
    if (sd_bus_get_property_trivial(w->sys, UPOWER, UPATH, UPOWER, "OnBattery", NULL, 'b', &battery) < 0)
        battery = bro_on_ac() == 0;
    update_lid(w, closed, battery);
}

static int on_power_props(sd_bus_message *m, void *ud, sd_bus_error *e) {
    struct watch *w = ud;
    const char *iface, *key;
    int closed = w->lid_closed, battery = w->lid_battery;
    // Consume the values on the signal itself. A fresh Get could lose both
    // edges if the lid was already reopened by the time we ran.
    if (sd_bus_message_read(m, "s", &iface) <= 0 || strcmp(iface, UPOWER) ||
        sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) return 0;
    while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
        if (sd_bus_message_read(m, "s", &key) <= 0) return 0;
        if (!strcmp(key, "LidIsClosed") || !strcmp(key, "OnBattery")) {
            if (sd_bus_message_read(m, "v", "b", !strcmp(key, "OnBattery") ? &battery : &closed) <= 0) return 0;
        } else if (sd_bus_message_skip(m, "v") < 0) return 0;
        if (sd_bus_message_exit_container(m) < 0) return 0;
    }
    update_lid(w, closed, battery);
    if (sd_bus_message_exit_container(m) >= 0 && sd_bus_message_enter_container(m, 'a', "s") > 0)
        while (sd_bus_message_read(m, "s", &key) > 0)
            if (!strcmp(key, "LidIsClosed") || !strcmp(key, "OnBattery")) {
                read_lid(w);
                break;
            }
    return 0;
}

static int on_power_owner(sd_bus_message *m, void *ud, sd_bus_error *e) {
    const char *name, *old, *owner;
    if (sd_bus_message_read(m, "sss", &name, &old, &owner) > 0 && *owner) read_lid(ud);
    return 0;
}

static void watch_lid(struct watch *w) {
    if (!w->sys) return;
    sd_bus_match_signal(w->sys, NULL, UPOWER, UPATH, "org.freedesktop.DBus.Properties",
                        "PropertiesChanged", on_power_props, w);
    sd_bus_add_match(w->sys, NULL, "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',"
                     "member='NameOwnerChanged',arg0='" UPOWER "'", on_power_owner, w);
    read_lid(w);
}

static int on_logind_props(sd_bus_message *m, void *ud, sd_bus_error *e) {
    read_block_inhibited(ud);
    return 0;
}

static int on_prepare_sleep(sd_bus_message *m, void *ud, sd_bus_error *e) {
    struct watch *w = ud;
    int going = 0;
    sd_bus_message_read(m, "b", &going);
    w->asleep = going;
    if (!going) {
        w->woke_at = bro_now();
        LOGI("resumed from sleep");
        dpms(w, true);
        arm(w, "resume");
        if (w->power_known) read_lid(w);   // it can have moved while the computer slept
    }
    return 0;
}

// The power key opens Peace Out: while this process lives, logind leaves the key to the session (a
// "handle-power-key" block inhibitor, allowed for the active session without a password - what GNOME and
// KDE do). If the watcher dies the fd closes and logind handles the key again: never worse than stock.
static void power_key_inhibit(struct watch *w) {
    // while bailed the fragments (and so the XF86PowerOff bind) are skipped: give the key back to logind
    if (w->pk_fd >= 0 && (bro_bailed() || strcmp(w->conf.power_key, "menu"))) {
        close(w->pk_fd);
        w->pk_fd = -1;
        LOGI("power key handed back to logind (%s)", bro_bailed() ? "bailed" : "power_key = logind");
        return;
    }
    if (w->pk_fd >= 0 || strcmp(w->conf.power_key, "menu") || !w->sys || bro_bailed()) return;
    char p[1100];
    const char *lib = getenv("HYPRBRO_LIB"), *home = getenv("HOME");
    if (lib && *lib == '/') snprintf(p, sizeof p, "%s/peaceout/hyprbro-peace", lib);
    else snprintf(p, sizeof p, "%s/.local/lib/hyprbro/peaceout/hyprbro-peace", home ? home : "");
    if (access(p, X_OK) != 0) return;   // no Peace Out: leave the key to logind
    sd_bus_message *reply = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (sd_bus_call_method(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                           "Inhibit", &err, &reply, "ssss", "handle-power-key", "HyprBro Zone",
                           "The power key opens Peace Out", "block") >= 0) {
        int fd = -1;
        if (sd_bus_message_read(reply, "h", &fd) >= 0 && fd >= 0) w->pk_fd = fcntl(fd, F_DUPFD_CLOEXEC, 3);
        LOGI("power key -> Peace Out (logind handle-power-key inhibitor held)");
    } else
        LOGW("power key inhibitor refused: %s", err.message ? err.message : "?");
    sd_bus_message_unref(reply);
    sd_bus_error_free(&err);
}

static void open_system(struct watch *w) {
    if (getenv("ZONE_NO_SYSTEM_BUS")) return;
    if (sd_bus_open_system(&w->sys) < 0) {
        w->sys = NULL;
        LOGW("no system bus: logind inhibitors / suspend unavailable");
        return;
    }
    sd_bus_match_signal(w->sys, NULL, "org.freedesktop.login1", "/org/freedesktop/login1",
                        "org.freedesktop.DBus.Properties", "PropertiesChanged", on_logind_props, w);
    sd_bus_match_signal(w->sys, NULL, "org.freedesktop.login1", "/org/freedesktop/login1",
                        "org.freedesktop.login1.Manager", "PrepareForSleep", on_prepare_sleep, w);
    read_block_inhibited(w);
    power_key_inhibit(w);
}

// ------------------------------------------------------------------------------------------ control socket
static void expire_inhibit(struct watch *w) {
    if (w->user_inhibit_until <= 0 || user_inhibited(w)) return;
    w->user_inhibit_until = 0;
    w->inhibit_ticket = 0;
    w->inhibit_revision++;
    LOGI("timed inhibit over");
    gate_cleared(w, "timed inhibit");
}

static bool field(const char **s, char separator, unsigned long long *out) {
    if (**s < '0' || **s > '9') return false;
    char *end;
    errno = 0;
    *out = strtoull(*s, &end, 10);
    if (errno || *end != separator) return false;
    *s = end + (separator != 0);
    return true;
}

// Big Bro uses one fixed argument, hold:revision:ticket:seconds. Zero ends just
// that hold. A plain inhibit command always wins, even for the same duration.
static bool set_inhibit(struct watch *w, const char *arg) {
    unsigned long long ticket = 0;
    double length;
    if (!strncmp(arg, "hold:", 5)) {
        const char *s = arg + 5;
        unsigned long long revision, seconds;
        if (!field(&s, ':', &revision) || !field(&s, ':', &ticket) || !field(&s, 0, &seconds) ||
            !ticket || seconds > 86400 || revision != w->inhibit_revision) return false;
        if (seconds) {
            if (user_inhibited(w) || w->locked || w->saver_pid || w->dpms_off) return false;
        } else {
            if (w->inhibit_ticket != ticket || !user_inhibited(w)) return false;
            ticket = 0;
        }
        length = (double)seconds;
    } else if (!strcmp(arg, "on")) length = -1;
    else if (!strcmp(arg, "off")) length = 0;
    else if (!strcmp(arg, "toggle")) length = user_inhibited(w) ? 0 : -1;
    else {
        char *end;
        length = strtod(arg, &end);
        if (*end || !(length > 0) || !isfinite(length)) return false;
    }
    w->inhibit_ticket = ticket;
    w->inhibit_revision++;
    w->user_inhibit_until = length > 0 ? inhibit_now(w) + length : length;
    if (length && w->saver_pid) stop_saver(w, "inhibit");
    if (!length) gate_cleared(w, "bro zone inhibit");
    return true;
}

static void status_json(struct watch *w, char *out, size_t n) {
    char senders[512] = "";
    size_t o = 0;
    for (int i = 0; i < w->nsenders && o < sizeof senders - 80; i++)
        o += (size_t)snprintf(senders + o, sizeof senders - o, "%s\"%s\"", i ? "," : "", w->senders[i].name);
    double uin = w->user_inhibit_until;
    if (uin > 0) uin = ceil(fmax(0, uin - inhibit_now(w)));
    snprintf(out, n,
             "{\"state\":\"%s\",\"since_s\":%.0f,\"profile\":\"%s\",\"idle_s\":%.0f,\"saver_s\":%.0f,\"screen_off_s\":%.0f,"
             "\"suspend_s\":%.0f,\"saver\":\"%s\",\"saver_pid\":%d,\"locked\":%s,\"screens_off\":%s,\"idle\":%s,"
             "\"blocked\":\"%s\",\"level\":\"%s\",\"bailed\":%s,"
             "\"inhibit\":{\"user_s\":%.0f,\"revision\":%llu,\"ticket\":%llu,"
             "\"dbus\":%d,\"dbus_senders\":[%s],\"logind_block\":\"%s\",\"caffeine\":%s,\"program\":%s,\"system\":%s},"
             "\"protocols\":{\"idle_notify\":%u,\"lock_notify\":%s,\"output_power\":%s,\"session_monitor\":%s,\"system_bus\":%s},"
             "\"power_key\":\"%s\",\"counters\":{\"savers\":%u,\"straight_locks\":%u,\"screens_off\":%u,\"last_saver_exit\":%d}}\n",
             w->state, bro_now() - w->state_since, w->on_ac ? "ac" : "battery", w->prof.idle, w->prof.saver,
             w->prof.screen_off, w->prof.suspend, w->conf.saver, (int)w->saver_pid, w->locked ? "true" : "false",
             w->dpms_off ? "true" : "false", w->saver_idle ? "true" : "false", w->blocked_idle ? w->blocked_why : "",
             bro_level_name(bro_send_level("zone")), bro_bailed() ? "true" : "false", uin,
             w->inhibit_revision, w->inhibit_ticket, dbus_inhibits(w), senders,
             w->logind_block, w->caffeine ? "true" : "false", w->program_block ? "true" : "false",
             w->root_block || w->copying ? "true" : "false", w->app.idle_version, w->app.lock_notifier ? "true" : "false",
             w->app.opower ? "true" : "false", w->mon ? "true" : "false", w->sys ? "true" : "false",
             w->pk_fd >= 0 ? "peace-out" : "logind", w->saver_runs,
             w->locks, w->dpms_offs, w->saver_last_rc);
}

static void handle_client(struct watch *w, int fd) {
    // read the whole line (a client may send it in pieces; answering half a command and hanging up made the
    // client's next write die of SIGPIPE), 500 ms at most
    char buf[256];
    size_t n = 0;
    double until = bro_now() + 0.5;
    while (n < sizeof buf - 1 && !memchr(buf, '\n', n)) {
        int left = (int)((until - bro_now()) * 1000);
        struct pollfd p = {.fd = fd, .events = POLLIN};
        if (left <= 0 || poll(&p, 1, left) <= 0) break;
        ssize_t r = read(fd, buf + n, sizeof buf - 1 - n);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        n += (size_t)r;
    }
    if (n == 0) {
        close(fd);
        return;
    }
    buf[n] = 0;
    buf[strcspn(buf, "\r\n")] = 0;
    if (strcmp(buf, "status")) LOGI("control: %s", buf);
    char reply[2048] = "ok\n";
    expire_inhibit(w);
    if (!strcmp(buf, "status")) status_json(w, reply, sizeof reply);
    else if (!strcmp(buf, "now")) {
        if (w->locked) snprintf(reply, sizeof reply, "locked\n");
        else if (w->saver_pid) snprintf(reply, sizeof reply, "running\n");
        else start_saver(w, true);
    } else if (!strcmp(buf, "inhibit") || !strncmp(buf, "inhibit ", 8)) {
        const char *a = buf[7] ? buf + 8 : "toggle";
        if (set_inhibit(w, a))
            snprintf(reply, sizeof reply, "inhibit %s\n", user_inhibited(w) ? "on" : "off");
        else snprintf(reply, sizeof reply, "inhibit declined\n");
    } else if (!strcmp(buf, "reload")) {
        zconf_load(&w->conf, zconf_path());
        power_key_inhibit(w);
        arm(w, "reload");
    } else if (!strcmp(buf, "dismiss")) {
        stop_saver(w, "dismiss request");
        power_key_inhibit(w);   // `bro bail` calls dismiss: release the power key while bailed
    }
    else if (!strcmp(buf, "power-key")) {
        const char *does = power_tap(w);
        LOGI("power key: %s", does);
        snprintf(reply, sizeof reply, "%s\n", does);
    } else snprintf(reply, sizeof reply, "unknown command\n");
    // MSG_NOSIGNAL: a client that hung up before the answer must not take the watcher down with SIGPIPE
    for (size_t off = 0, len = strlen(reply); off < len;) {
        ssize_t wr = send(fd, reply + off, len - off, MSG_NOSIGNAL);
        if (wr < 0 && errno == EINTR) continue;
        if (wr <= 0) break;
        off += (size_t)wr;
    }
    close(fd);
}

bool zone_ctl_address(struct sockaddr_un *address, const char *dir) {
    static const char suffix[] = "/zone.sock";
    size_t len = strlen(dir);
    if (len > sizeof address->sun_path - sizeof suffix) return false;
    memcpy(address->sun_path, dir, len);
    memcpy(address->sun_path + len, suffix, sizeof suffix);
    return true;
}

static int open_ctl(void) {
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (!zone_ctl_address(&a, bro_runtime_dir())) {
        LOGE("control socket: %s", strerror(ENAMETOOLONG));
        return -1;
    }
    unlink(a.sun_path);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0 || bind(fd, (struct sockaddr *)&a, sizeof a) < 0 || listen(fd, 32) < 0) {
        LOGE("control socket %s: %s", a.sun_path, strerror(errno));
        if (fd >= 0) close(fd);
        return -1;
    }
    chmod(a.sun_path, 0600);
    return fd;
}

// ------------------------------------------------------------------------------------------ main
static void reap(struct watch *w) {
    int st;
    pid_t p;
    while ((p = waitpid(-1, &st, WNOHANG)) > 0) {
        if (p != w->saver_pid) continue;
        int rc = WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st);
        w->saver_last_rc = rc;
        LOGI("saver exited: %s (%.1fs)",
             rc == 0 ? "dismissed" : rc == 2 ? "locked" : rc == 3 ? "THE SESSION DID NOT LOCK" : rc == 4 ? "refused (locked-in)" : "error",
             bro_now() - w->saver_started);
        w->saver_pid = 0;
        if (rc == 2) w->locks++;
        if (!w->locked) set_state(w, "active");
        if (rc == 1 && w->saver_idle && !w->locked) {
            LOGW("saver failed: locking without it");
            spawn_detached(w->conf.lock_cmd);
        } else if (w->saver_idle && !w->locked && rc != 2) {
            // ended without input (dismiss request, an inhibitor arrived, refused): Hyprland will not say
            // `idled` again until there is input, so restart the countdown ourselves
            arm(w, "saver ended without input");
        }
    }
}

int zone_watch_main(int argc, char **argv) {
    struct watch *w = &W;
    memset(w, 0, sizeof *w);
    w->inhibit_revision = (unsigned long long)(bro_now() * 1e6) + 1;
    w->ctl_fd = w->sfd = w->lock_fd = w->pk_fd = -1;
    ssize_t sl = readlink("/proc/self/exe", w->self, sizeof w->self - 1);
    if (sl <= 0) snprintf(w->self, sizeof w->self, "%s", argv[0]);
    // single instance per runtime dir
    char lp[1200];
    snprintf(lp, sizeof lp, "%s/zone-watch.lock", bro_runtime_dir());
    w->lock_fd = open(lp, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (w->lock_fd < 0 || flock(w->lock_fd, LOCK_EX | LOCK_NB) < 0) {
        LOGI("another watcher is running");
        return 0;
    }
    zconf_load(&w->conf, zconf_path());
    struct bro_app *a = &w->app;
    a->reuse_outputs = true;
    if (!bro_wl_connect(a, false)) {
        LOGE("no wayland display");
        return 1;
    }
    if (!a->idle) {
        LOGE("compositor has no ext-idle-notify: cannot watch idle");
        return 1;
    }
    if (a->lock_notifier) {
        w->lockn = hyprland_lock_notifier_v1_get_lock_notification(a->lock_notifier);
        hyprland_lock_notification_v1_add_listener(w->lockn, &lock_listener, w);
    } else
        LOGW("no hyprland_lock_notifier: screen-off after lock only for our own locks");
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGHUP);
    sigaddset(&mask, SIGTERM);
    sigaddset(&mask, SIGINT);
    sigaddset(&mask, SIGCHLD);
    sigprocmask(SIG_BLOCK, &mask, NULL);
    signal(SIGPIPE, SIG_IGN);   // belt and braces next to MSG_NOSIGNAL (children get the default back)
    w->sfd = signalfd(-1, &mask, SFD_CLOEXEC | SFD_NONBLOCK);
    w->ctl_fd = open_ctl();
    open_system(w);
    w->mon = open_monitor(w);
    snprintf(w->state, sizeof w->state, "starting");
    arm(w, "start");
    wl_display_roundtrip(a->dpy);
    if (w->locked) spawn_detached("bro lock --restore-if-locked");
    caffeine_restore(w);
    watch_lid(w);
    LOGI("watching idle (ext-idle-notify v%u%s%s)", a->idle_version, a->lock_notifier ? ", lock-notify" : "",
         a->opower ? ", output power" : "");
    if (getenv("NOTIFY_SOCKET")) {
        // sd_notify without linking more: systemd's protocol is one datagram
        int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
        struct sockaddr_un sa = {.sun_family = AF_UNIX};
        const char *ns = getenv("NOTIFY_SOCKET");
        snprintf(sa.sun_path, sizeof sa.sun_path, "%s", ns);
        if (ns[0] == '@') sa.sun_path[0] = 0;
        if (fd >= 0) {
            sendto(fd, "READY=1", 7, 0, (struct sockaddr *)&sa, sizeof sa);
            close(fd);
        }
    }
    bool quit = false;
    while (!quit) {
        struct pollfd p[5];
        int n = 0;
        while (wl_display_prepare_read(a->dpy) != 0) wl_display_dispatch_pending(a->dpy);
        wl_display_flush(a->dpy);
        p[n++] = (struct pollfd){.fd = wl_display_get_fd(a->dpy), .events = POLLIN};
        p[n++] = (struct pollfd){.fd = w->sfd, .events = POLLIN};
        p[n++] = (struct pollfd){.fd = w->ctl_fd, .events = POLLIN};
        p[n++] = (struct pollfd){.fd = w->sys ? sd_bus_get_fd(w->sys) : -1, .events = w->sys ? (short)sd_bus_get_events(w->sys) : 0};
        p[n++] = (struct pollfd){.fd = w->mon ? sd_bus_get_fd(w->mon) : -1, .events = w->mon ? (short)sd_bus_get_events(w->mon) : 0};
        // the only timers: a timed `bro zone inhibit SECONDS` running out, and three seconds after Caffeine let go
        int timeout = -1;
        if (w->user_inhibit_until > 0) {
            double left = w->user_inhibit_until - inhibit_now(w);
            timeout = left <= 0 ? 0 : (int)fmin(INT_MAX, left * 1000 + 5);
        }
        if (w->caffeine_off_at > 0) {
            int left = (int)(fmax(0, w->caffeine_off_at - bro_now()) * 1000) + 5;
            if (timeout < 0 || left < timeout) timeout = left;
        }
        // What came in beside an answer waits inside sd-bus, where poll() can't see it. It then asks for no input.
        for (int i = 3; i < n; i++)
            if (p[i].fd >= 0 && !(p[i].events & POLLIN)) timeout = 0;
        int r = poll(p, (nfds_t)n, timeout);
        if (r < 0 && errno != EINTR) {
            wl_display_cancel_read(a->dpy);
            LOGE("poll: %s", strerror(errno));
            break;
        }
        if (r > 0 && (p[0].revents & POLLIN)) {
            if (wl_display_read_events(a->dpy) < 0) {
                LOGE("wayland connection lost");
                break;
            }
        } else
            wl_display_cancel_read(a->dpy);
        if (wl_display_dispatch_pending(a->dpy) < 0) {
            LOGE("wayland dispatch failed");
            break;
        }
        if (w->lid_closed) reconcile_lid(w, false); // output added or removed
        if (p[0].revents & (POLLHUP | POLLERR)) {
            LOGE("compositor went away");
            break;
        }
        if (r > 0 && (p[1].revents & POLLIN)) {
            struct signalfd_siginfo si;
            while (read(w->sfd, &si, sizeof si) == sizeof si) {
                if (si.ssi_signo == SIGCHLD) reap(w);
                else if (si.ssi_signo == SIGHUP) {
                    zconf_load(&w->conf, zconf_path());
                    arm(w, "SIGHUP");
                } else
                    quit = true;
            }
        }
        if (r > 0 && (p[2].revents & POLLIN)) {
            int c;
            while ((c = accept4(w->ctl_fd, NULL, NULL, SOCK_CLOEXEC)) >= 0) handle_client(w, c);
        }
        if (w->sys)
            while (sd_bus_process(w->sys, NULL) > 0) {}
        if (w->mon) {
            int pr;
            while ((pr = sd_bus_process(w->mon, NULL)) > 0) {}
            if (pr < 0) {
                LOGW("session bus monitor lost: %s", strerror(-pr));
                sd_bus_flush_close_unref(w->mon);
                w->mon = NULL;
            }
        }
        expire_inhibit(w);
        caffeine_settle(w);
    }
    LOGI("stopping");
    if (w->saver_pid) kill(w->saver_pid, SIGUSR1);
    w->covered = false;
    dpms(w, true);   // never leave the screens dark behind us
    wl_display_roundtrip(a->dpy);
    struct sockaddr_un ctl;
    if (w->ctl_fd >= 0 && zone_ctl_address(&ctl, bro_runtime_dir())) unlink(ctl.sun_path);
    bro_wl_disconnect(a);
    if (w->sys) sd_bus_flush_close_unref(w->sys);
    if (w->mon) sd_bus_flush_close_unref(w->mon);
    return 0;
}
