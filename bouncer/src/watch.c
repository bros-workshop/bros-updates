// watch.c - `bouncer watch`: the one place that turns logind events into locks.
//   PrepareForSleep(true): `bouncer lock --sleep` while holding a sleep *delay* inhibitor; the inhibitor is
//       released only once a static lock frame is on every powered output (or after 4 s), so resume never
//       shows the desktop.
//   PrepareForSleep(false): refresh the active lock screen before rearming the sleep inhibitor.
//   Session.Lock (loginctl lock-session, lid=lock): `bouncer lock -d`.
//   Session.Unlock: logged and ignored (unlocking is the user's job, with a password).
// Idle cost: one process asleep in poll(); no timers.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <systemd/sd-bus.h>
#include <unistd.h>

extern char **environ;

struct watch {
    sd_bus *bus;
    int inhibit_fd;
    char session_path[256];
};

static void take_inhibitor(struct watch *w) {
    if (w->inhibit_fd >= 0) return;
    sd_bus_message *reply = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(w->bus, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit", &err,
                               &reply, "ssss", "sleep", "HyprBro Bouncer", "Lock the screen before sleep", "delay");
    if (r >= 0) {
        int fd;
        if (sd_bus_message_read(reply, "h", &fd) >= 0) w->inhibit_fd = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    } else LOGW("cannot take a sleep inhibitor: %s", err.message ? err.message : strerror(-r));
    sd_bus_error_free(&err);
    sd_bus_message_unref(reply);
}

static void drop_inhibitor(struct watch *w) {
    if (w->inhibit_fd >= 0) close(w->inhibit_fd);
    w->inhibit_fd = -1;
}

static pid_t spawn_lock(const char *a1, const char *a2) {
    bro_discover_session(false);
    char *argv[] = {"bouncer", "lock", (char *)a1, (char *)a2, NULL};
    pid_t pid;
    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    sigset_t empty;
    sigemptyset(&empty);
    posix_spawnattr_setsigmask(&attr, &empty);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK);
    int rc = posix_spawn(&pid, self_exe(), NULL, &attr, argv, environ);
    posix_spawnattr_destroy(&attr);
    if (rc != 0) return -1;
    return pid;
}

static int on_prepare_for_sleep(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct watch *w = data;
    int start = 0;
    if (sd_bus_message_read(m, "b", &start) < 0) return 0;
    if (!start) {
        LOGI("resumed");
        char reply[16];
        ctl_request("resume", reply, sizeof reply, 200);  // no locker is normal on an unlocked session
        take_inhibitor(w);
        return 0;
    }
    double t0 = now_s();
    sigset_t block, old;
    sigemptyset(&block);
    sigaddset(&block, SIGCHLD);
    sigprocmask(SIG_BLOCK, &block, &old);  // don't let reap() steal the handshake
    pid_t pid = spawn_lock("--sleep", NULL);
    bool ready = false;
    if (pid > 0) {
        // `lock --sleep` returns once the lock frame is up (it daemonizes the actual lock)
        for (int i = 0; i < 80; i++) {
            int st;
            pid_t r = waitpid(pid, &st, WNOHANG);
            if (r == pid) {
                ready = WIFEXITED(st) && WEXITSTATUS(st) == 0;
                break;
            }
            if (r < 0 && errno != EINTR) break;
            usleep(50 * 1000);
        }
    }
    sigprocmask(SIG_SETMASK, &old, NULL);
    if (ready) LOGI("going to sleep: locked in %.0f ms, releasing the inhibitor", (now_s() - t0) * 1000);
    else {
        LOGW("no lock readiness acknowledgment before sleep");
        while (now_s() - t0 < 4.0) usleep(50000);
    }
    drop_inhibitor(w);
    return 0;
}

static int on_lock(sd_bus_message *m, void *data, sd_bus_error *err) {
    LOGI("logind asked to lock");
    spawn_lock("-d", NULL);
    return 0;
}

static int on_unlock(sd_bus_message *m, void *data, sd_bus_error *err) {
    LOGI("logind asked to unlock: ignored (only a password unlocks)");
    return 0;
}

static void reap(int sig) {
    (void)sig;
    int saved = errno;
    while (waitpid(-1, NULL, WNOHANG) > 0) {}
    errno = saved;
}

int watch_main(int argc, char **argv) {
    log_open("bouncer-watch");
    char lp[PATH_MAX];
    snprintf(lp, sizeof lp, "%s/bouncer-watch.lock", bro_runtime_dir());
    int lfd = open(lp, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (lfd < 0 || flock(lfd, LOCK_EX | LOCK_NB) < 0) return 0;  // already watching
    struct watch w = {.inhibit_fd = -1};
    if (sd_bus_open_system(&w.bus) < 0) {
        LOGE("no system bus");
        return 1;
    }
    sd_bus_message *reply = NULL;
    const char *sid = getenv("XDG_SESSION_ID");
    int r = sd_bus_call_method(w.bus, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "GetSession", NULL,
                               &reply, "s", sid && sid[0] ? sid : "auto");
    const char *path = NULL;
    if (r >= 0 && sd_bus_message_read(reply, "o", &path) >= 0) snprintf(w.session_path, sizeof w.session_path, "%s", path);
    sd_bus_message_unref(reply);
    sd_bus_match_signal(w.bus, NULL, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                        on_prepare_for_sleep, &w);
    if (w.session_path[0]) {
        sd_bus_match_signal(w.bus, NULL, "org.freedesktop.login1", w.session_path, "org.freedesktop.login1.Session", "Lock", on_lock, &w);
        sd_bus_match_signal(w.bus, NULL, "org.freedesktop.login1", w.session_path, "org.freedesktop.login1.Session", "Unlock", on_unlock, &w);
    } else LOGW("no logind session found: lock-session requests will not reach us");
    take_inhibitor(&w);
    struct sigaction sa = {.sa_handler = reap, .sa_flags = SA_RESTART | SA_NOCLDSTOP};
    sigaction(SIGCHLD, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    // An older updater can stop the previous watcher's entire cgroup.
    // Hyprland retains its lock until a replacement authenticates.
    spawn_lock("--restore-if-locked", NULL);
    LOGI("watching logind (session %s)", w.session_path[0] ? w.session_path : "?");
    for (;;) {
        r = sd_bus_process(w.bus, NULL);
        if (r < 0) {
            LOGE("system bus lost: %s", strerror(-r));
            return 1;
        }
        if (r > 0) continue;
        r = sd_bus_wait(w.bus, UINT64_MAX);
        if (r < 0 && r != -EINTR) {
            LOGE("wait failed: %s", strerror(-r));
            return 1;
        }
    }
}
