// watch.c - `hyprbro-zone watch`: the one thing that owns idle in a HyprBro session.
//
// Blocks in a single poll() on: the Wayland fd (ext-idle-notify v2, hyprland lock-notify, output power),
// a signalfd, the control socket, the system bus (logind BlockInhibited changes, PrepareForSleep) and a
// session-bus monitor that only sees org.freedesktop.ScreenSaver Inhibit/UnInhibit calls (they go to
// Noctalia, which owns the name; nothing else would ever learn about them). Hyprland does the counting:
// every stage is its own idle notification, so the daemon sleeps until something actually happens.
//
// Stages (profile = AC or battery at the moment the stage is armed):
//   idle s (obeys idle inhibitors)    -> gates -> saver process (it locks at its hand-off) or straight lock
//   locked (anyone's lock) + screen_off s of no input (input-idle: ignores inhibitors) -> DPMS off
//   suspend s (obeys inhibitors)      -> lock if needed -> logind Suspend(false) (logind's own blocks win)
// SPDX-License-Identifier: MIT
#include "zconf.h"
#include "zone.h"

#include "ext-idle-notify-v1-client-protocol.h"
#include "hyprland-lock-notify-v1-client-protocol.h"

#include <errno.h>
#include <fcntl.h>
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
    bool saver_idle, screen_idle, suspend_idle;
    bool blocked_idle;          // went idle while a gate held: re-arm when the gate clears
    char blocked_why[96];
    struct hyprland_lock_notification_v1 *lockn;
    bool locked, dpms_off;
    bool lid_closed, lid_battery, covered;
    pid_t saver_pid;
    double saver_started;
    char saver_name[24];
    int saver_last_rc;
    // inhibitors
    double user_inhibit_until;   // 0 none, <0 forever, else a deadline (see inhibit_now)
    unsigned long long inhibit_revision, inhibit_ticket;
    struct { char name[64]; int count; } senders[MAX_SENDERS];
    int nsenders;
    bool logind_idle_block;
    char logind_block[128];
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
    int ac = bro_on_ac();
    w->on_ac = ac != 0;
    w->prof = w->on_ac ? w->conf.ac : w->conf.battery;
    drop(&w->n_saver);
    drop(&w->n_suspend);
    w->saver_idle = w->suspend_idle = false;
    w->blocked_idle = false;
    w->n_saver = make_notification(w, w->prof.idle, false);
    w->n_suspend = make_notification(w, w->prof.suspend, false);
    if (w->locked) {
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

static const char *gate(struct watch *w, bool for_suspend) {
    static char why[96];
    if (user_inhibited(w)) return "bro zone inhibit";
    int d = dbus_inhibits(w);
    if (d > 0) {
        snprintf(why, sizeof why, "%d ScreenSaver inhibit(s) (%s)", d, w->nsenders ? w->senders[0].name : "?");
        return why;
    }
    if (w->logind_idle_block) return "a logind idle inhibitor";
    enum bro_level l = bro_send_level("zone");
    if (l == BRO_LOCKEDIN) return "Send says locked-in (a game is running)";
    (void)for_suspend;
    return NULL;
}

static void start_saver(struct watch *w, bool manual) {
    if (w->saver_pid || w->lid_closed) return;
    enum bro_level l = bro_send_level("zone");
    double dur = w->prof.saver;
    bool skip = dur <= 0 || bro_bailed() || (l == BRO_CHILL && !strcmp(w->conf.chill, "skip") && !manual);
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

static void do_suspend(struct watch *w) {
    const char *stub = getenv("ZONE_SUSPEND_CMD");
    if (stub && *stub) {
        LOGI("suspend (stub): %s", stub);
        spawn_detached(stub);
        return;
    }
    if (getenv("HYPRBRO_TEST") || getenv("ZONE_TEST")) {
        LOGW("test mode without ZONE_SUSPEND_CMD: refusing to suspend for real");
        return;
    }
    if (!w->sys) return;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                               "Suspend", &err, NULL, "b", 0);
    if (r < 0) LOGW("suspend refused: %s", err.message ? err.message : strerror(-r));
    else LOGI("suspend requested");
    sd_bus_error_free(&err);
}

// ------------------------------------------------------------------------------------------ idle events
static void n_idled(void *data, struct ext_idle_notification_v1 *n) {
    struct watch *w = data;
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
            return;
        }
        if (!w->locked) spawn_detached(w->conf.lock_cmd);
        do_suspend(w);
    }
}

static void n_resumed(void *data, struct ext_idle_notification_v1 *n) {
    struct watch *w = data;
    if (n == w->n_saver) {
        w->saver_idle = false;
        w->blocked_idle = false;
        if (w->saver_pid) stop_saver(w, "input");
        else if (!w->locked) set_state(w, "active");
    } else if (n == w->n_screen) {
        w->screen_idle = false;
        dpms(w, true);
    } else if (n == w->n_suspend)
        w->suspend_idle = false;
}

static void gate_cleared(struct watch *w, const char *what) {
    // Suspend can come due even while locked, with no saver countdown to restart.
    if (!w->blocked_idle && !w->suspend_idle) return;
    if (gate(w, false)) return;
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

static void read_block_inhibited(struct watch *w) {
    char *v = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (sd_bus_get_property_string(w->sys, "org.freedesktop.login1", "/org/freedesktop/login1",
                                   "org.freedesktop.login1.Manager", "BlockInhibited", &err, &v) >= 0) {
        bool was = w->logind_idle_block;
        snprintf(w->logind_block, sizeof w->logind_block, "%s", v);
        w->logind_idle_block = false;
        char buf[128];
        snprintf(buf, sizeof buf, "%s", v);
        for (char *sv = NULL, *t = strtok_r(buf, ":", &sv); t; t = strtok_r(NULL, ":", &sv))
            if (!strcmp(t, "idle")) w->logind_idle_block = true;
        if (was != w->logind_idle_block) LOGI("logind idle inhibitor %s", w->logind_idle_block ? "active" : "gone");
        if (was && !w->logind_idle_block) gate_cleared(w, "logind idle inhibitor");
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

static void update_lid(struct watch *w, bool closed, bool battery) {
    bool unplugged = w->lid_closed && closed && battery && !w->lid_battery;
    bool plugged = w->lid_closed && closed && !battery && w->lid_battery;
    w->lid_closed = closed;
    w->lid_battery = battery;
    if (closed) stop_saver(w, "lid closed");
    reconcile_lid(w, plugged);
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
    if (!going) {
        LOGI("resumed from sleep");
        dpms(w, true);
        arm(w, "resume");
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
             "\"dbus\":%d,\"dbus_senders\":[%s],\"logind_block\":\"%s\"},"
             "\"protocols\":{\"idle_notify\":%u,\"lock_notify\":%s,\"output_power\":%s,\"session_monitor\":%s,\"system_bus\":%s},"
             "\"power_key\":\"%s\",\"counters\":{\"savers\":%u,\"straight_locks\":%u,\"screens_off\":%u,\"last_saver_exit\":%d}}\n",
             w->state, bro_now() - w->state_since, w->on_ac ? "ac" : "battery", w->prof.idle, w->prof.saver,
             w->prof.screen_off, w->prof.suspend, w->conf.saver, (int)w->saver_pid, w->locked ? "true" : "false",
             w->dpms_off ? "true" : "false", w->saver_idle ? "true" : "false", w->blocked_idle ? w->blocked_why : "",
             bro_level_name(bro_send_level("zone")), bro_bailed() ? "true" : "false", uin,
             w->inhibit_revision, w->inhibit_ticket, dbus_inhibits(w), senders,
             w->logind_block, w->app.idle_version, w->app.lock_notifier ? "true" : "false",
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
    else snprintf(reply, sizeof reply, "unknown command\n");
    // MSG_NOSIGNAL: a client that hung up before the answer must not take the watcher down with SIGPIPE
    for (size_t off = 0, len = strlen(reply); off < len;) {
        ssize_t wr = send(fd, reply + off, len - off, MSG_NOSIGNAL);
        if (wr < 0 && errno == EINTR) continue;
        if (wr <= 0) break;
        off += (size_t)wr;
    }
    close(fd);
}

static int open_ctl(void) {
    char p[1200];
    snprintf(p, sizeof p, "%s/zone.sock", bro_runtime_dir());
    unlink(p);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", p);
    if (fd < 0 || bind(fd, (struct sockaddr *)&a, sizeof a) < 0 || listen(fd, 32) < 0) {
        LOGE("control socket %s: %s", p, strerror(errno));
        if (fd >= 0) close(fd);
        return -1;
    }
    chmod(p, 0600);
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
        // the only timer: a timed `bro zone inhibit SECONDS` running out
        int timeout = -1;
        if (w->user_inhibit_until > 0) {
            double left = w->user_inhibit_until - inhibit_now(w);
            timeout = left <= 0 ? 0 : (int)fmin(INT_MAX, left * 1000 + 5);
        }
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
    }
    LOGI("stopping");
    if (w->saver_pid) kill(w->saver_pid, SIGUSR1);
    w->covered = false;
    dpms(w, true);   // never leave the screens dark behind us
    wl_display_roundtrip(a->dpy);
    char sp[1200];
    snprintf(sp, sizeof sp, "%s/zone.sock", bro_runtime_dir());
    unlink(sp);
    bro_wl_disconnect(a);
    if (w->sys) sd_bus_flush_close_unref(w->sys);
    if (w->mon) sd_bus_flush_close_unref(w->mon);
    return 0;
}
