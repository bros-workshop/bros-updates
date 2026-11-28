// supervisor.c - `bouncer lock`: single instance (flock), runs the locker, reports readiness, restarts a
// crashed locker into the still-locked session (needs misc:allow_session_lock_restore, set by our Hyprland
// fragment), falls back to plain rendering, then to another locker, when ours cannot even start.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <systemd/sd-bus.h>
#include <unistd.h>

extern char **environ;

struct sup {
    bool no_anim, plain, sleep, suspend, daemonize, verbose, recover;
    bool safe;               // fell back to the built-in look once: every later locker too
    const char *style;
    int ready_fd;            // to the waiting parent (daemonize), -1 if none
    bool locked, ready, unlocked;
};

static void tell_parent(struct sup *s, char c) {
    if (s->ready_fd < 0) return;
    write_full(s->ready_fd, &c, 1);
    close(s->ready_fd);
    s->ready_fd = -1;
}

static bool have(const char *prog) {
    const char *path = getenv("PATH");
    if (!path) return false;
    char buf[PATH_MAX];
    const char *p = path;
    while (*p) {
        const char *e = strchr(p, ':');
        size_t n = e ? (size_t)(e - p) : strlen(p);
        if (n && snprintf(buf, sizeof buf, "%.*s/%s", (int)n, p, prog) < (int)sizeof buf && access(buf, X_OK) == 0) return true;
        if (!e) break;
        p = e + 1;
    }
    return false;
}

static void suspend_now(void) {
    sd_bus *bus = NULL;
    if (sd_bus_open_system(&bus) < 0) return;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(bus, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Suspend", &err, NULL, "b", 0);
    if (r < 0) LOGW("suspend failed: %s", err.message ? err.message : strerror(-r));
    sd_bus_error_free(&err);
    sd_bus_flush_close_unref(bus);
}

static bool emit_denied(void) {
    const char *home = getenv("HOME");
    char bro[PATH_MAX];
    if (!home || !*home || snprintf(bro, sizeof bro, "%s/.local/bin/bro", home) >= (int)sizeof bro)
        return false;
    char *argv[] = {bro, "boombox", "@emit", "denied", NULL};
    pid_t pid;
    return posix_spawn(&pid, bro, NULL, NULL, argv, environ) == 0;
}

// Runs one locker; returns its exit status (or 128+signal).
static int run_locker(struct sup *s, bool recover, bool plain, bool safe) {
    int p[2];
    if (pipe2(p, O_CLOEXEC) < 0) return EXIT_FAIL;
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, p[1], 3);
    posix_spawnattr_t at;
    posix_spawnattr_init(&at);
    posix_spawnattr_setflags(&at, POSIX_SPAWN_SETPGROUP);  // keep terminal signals away from the locker
    posix_spawnattr_setpgroup(&at, 0);
    char *argv[16];
    int n = 0;
    argv[n++] = "bouncer";
    argv[n++] = "locker";
    argv[n++] = "--status-fd";
    argv[n++] = "3";
    if (s->no_anim || recover) argv[n++] = "--no-anim";
    if (plain || s->plain) argv[n++] = "--plain";
    if (recover) argv[n++] = "--recover";
    if (safe) argv[n++] = "--safe";
    if (s->sleep) argv[n++] = "--sleep";
    if (s->verbose) argv[n++] = "--verbose";
    if (s->style && !plain) {
        argv[n++] = "--style";
        argv[n++] = (char *)s->style;
    }
    argv[n] = NULL;
    pid_t pid;
    int rc = posix_spawn(&pid, self_exe(), &fa, &at, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&at);
    close(p[1]);
    if (rc != 0) {
        close(p[0]);
        LOGE("cannot start the locker: %s", strerror(rc));
        return EXIT_INIT;
    }
    char buf[256];
    size_t len = 0;
    unsigned cues = 0;
    int st = 0;
    bool locker_reaped = false;
    for (;;) {
        if (cues) {
            struct pollfd status = {p[0], POLLIN, 0};
            int events = poll(&status, 1, 100);
            if (events < 0 && errno != EINTR) break;
            int child_status;
            pid_t child;
            while ((child = waitpid(-1, &child_status, WNOHANG)) > 0) {
                if (child == pid) {
                    st = child_status;
                    locker_reaped = true;
                } else {
                    cues--;
                }
            }
            if (events <= 0) continue;
        }
        ssize_t r = read(p[0], buf + len, sizeof buf - 1 - len);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        len += (size_t)r;
        buf[len] = 0;
        char *nl;
        while ((nl = strchr(buf, '\n'))) {
            *nl = 0;
            if (!strcmp(buf, "locked")) s->locked = true;
            else if (!strcmp(buf, "ready")) {
                s->ready = true;
                tell_parent(s, 'R');
                if (s->suspend) {
                    s->suspend = false;
                    suspend_now();
                }
            } else if (!strcmp(buf, "unlocked")) s->unlocked = true;
            else if (!strcmp(buf, "denied") && emit_denied()) cues++;
            size_t rest = len - (size_t)(nl + 1 - buf);
            memmove(buf, nl + 1, rest);
            len = rest;
            buf[len] = 0;
        }
        if (len >= sizeof buf - 1) len = 0;
    }
    close(p[0]);
    if (!locker_reaped) {
        while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    }
    if (WIFEXITED(st)) return WEXITSTATUS(st);
    if (WIFSIGNALED(st)) {
        LOGE("locker died from signal %d", WTERMSIG(st));
        return 128 + WTERMSIG(st);
    }
    return EXIT_FAIL;
}

static int fallback_locker(void) {
    const char *cands[][3] = {{"hyprlock", NULL, NULL}, {"swaylock", "-f", NULL}};
    for (size_t i = 0; i < 2; i++) {
        if (!have(cands[i][0])) continue;
        LOGW("falling back to %s", cands[i][0]);
        pid_t pid;
        char *argv[] = {(char *)cands[i][0], (char *)cands[i][1], NULL};
        if (posix_spawnp(&pid, cands[i][0], NULL, NULL, argv, environ) != 0) continue;
        int st;
        waitpid(pid, &st, 0);
        return WIFEXITED(st) && WEXITSTATUS(st) == 0 ? EXIT_UNLOCKED : EXIT_FAIL;
    }
    return EXIT_FAIL;
}

static void notify(const char *msg) {
    if (!have("notify-send")) return;
    pid_t pid;
    char *argv[] = {"notify-send", "-u", "critical", "-a", "HyprBro", "Bouncer", (char *)msg, NULL};
    if (posix_spawnp(&pid, "notify-send", NULL, NULL, argv, environ) == 0) waitpid(pid, NULL, 0);
}

static int supervise(int argc, char **argv) {
    struct sup s = {.ready_fd = -1};
    for (int i = 2; i < argc; i++) {
        const char *a = argv[i];
        if (!strcmp(a, "--no-anim")) s.no_anim = true;
        else if (!strcmp(a, "--recover")) s.recover = s.no_anim = true;  // take over a lock whose client died
        else if (!strcmp(a, "--plain")) s.plain = true;
        else if (!strcmp(a, "--sleep")) s.sleep = s.no_anim = s.daemonize = true;
        else if (!strcmp(a, "--suspend")) s.suspend = s.daemonize = true;
        else if (!strcmp(a, "-d") || !strcmp(a, "--daemonize")) s.daemonize = true;
        else if (!strcmp(a, "--verbose") || !strcmp(a, "-v")) s.verbose = log_verbose = true;
        else if (!strcmp(a, "--style") && i + 1 < argc) s.style = argv[++i];
        else if (!strcmp(a, "--status")) {
            char reply[64];
            if (ctl_request("status", reply, sizeof reply, 500) == 0) {
                printf("%s\n", reply);
                return 0;
            }
            printf("unlocked\n");
            return 1;
        } else {
            fprintf(stderr, "bouncer lock: unknown option %s\n", a);
            return EXIT_USAGE;
        }
    }
    log_open("bouncer-lock");
    // typed on a TTY to recover (or run from a unit without the session's environment): find the session
    if (!getenv("WAYLAND_DISPLAY")) bro_discover_session(false);
    char lp[PATH_MAX];
    snprintf(lp, sizeof lp, "%s/bouncer.lock", bro_runtime_dir());
    int lfd = open(lp, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (lfd < 0) {
        LOGE("cannot open %s: %s", lp, strerror(errno));
        return EXIT_FAIL;
    }
    if (flock(lfd, LOCK_EX | LOCK_NB) < 0) {
        close(lfd);
        if (s.sleep) {
            // A lock is up or starting: make sure it is on screen, static, with no desktop capture left,
            // before we answer. A locker that just started may not listen yet: keep asking (within logind's
            // 5 s delay budget) instead of declaring it ready.
            char reply[64] = "";
            int r = -1;
            double deadline = now_s() + 4.0;
            while (now_s() < deadline) {
                r = ctl_request("sleep", reply, sizeof reply, (int)((deadline - now_s()) * 1000));
                if (r == 0) break;
                usleep(50 * 1000);
            }
            LOGI("sleep request to the running locker: %s", r == 0 ? reply : "no answer within 4 s");
            return r == 0 ? 0 : EXIT_FAIL;
        }
        fprintf(stderr, "Already locked, bro.\n");
        return EXIT_ALREADY;
    }
    if (s.daemonize) {
        int p[2];
        if (pipe2(p, O_CLOEXEC) < 0) return EXIT_FAIL;
        pid_t pid = fork();  // single-threaded here: plain fork is fine
        if (pid < 0) return EXIT_FAIL;
        if (pid > 0) {
            close(p[1]);
            close(lfd);
            char c = 0;
            struct pollfd pf = {p[0], POLLIN, 0};
            int r = poll(&pf, 1, s.sleep ? 4500 : 15000);
            if (r > 0 && read(p[0], &c, 1) == 1 && c == 'R') return 0;
            if (r == 0) return 0;  // still locking but taking long: the lock request is out; caller may proceed
            return c == 'A' ? EXIT_ALREADY : EXIT_FAIL;
        }
        close(p[0]);
        setsid();
        int dn = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (dn >= 0) {
            dup2(dn, 0);
            dup2(dn, 1);
            close(dn);
        }
        s.ready_fd = p[1];
    }
    signal(SIGPIPE, SIG_IGN);
    signal(SIGHUP, SIG_IGN);
    char pidline[32];
    int pn = snprintf(pidline, sizeof pidline, "%d\n", (int)getpid());
    if (ftruncate(lfd, 0) == 0) write_full(lfd, pidline, (size_t)pn);

    // --recover: our flock is free, so no live Bouncer holds the lock; a dead client's lock is taken over
    int rc = run_locker(&s, s.recover, false, false);
    if (!s.locked && rc != EXIT_UNLOCKED && rc != EXIT_ALREADY && rc != EXIT_LOST && rc != EXIT_USAGE) {
        // died before the lock was up (a config that crashed or hung it, a broken GPU): once more with the
        // built-in look and plain rendering, before falling back to other lockers
        LOGW("locker exited with %d before locking; retrying in safe mode (built-in look, plain rendering)", rc);
        s.safe = true;
        rc = run_locker(&s, s.recover, true, true);
    }
    int restarts = 0;
    double window_start = now_s();
    while (rc != EXIT_UNLOCKED && rc != EXIT_ALREADY && rc != EXIT_LOST && s.locked && !s.unlocked) {
        // the locker died while the session is locked: the compositor keeps it locked; bring a new one in
        if (now_s() - window_start > 120) {
            window_start = now_s();
            restarts = 0;
        }
        if (++restarts > 5) {
            LOGE("locker keeps crashing; the session stays locked. Recover from a TTY: "
                 "`bro lock --recover-help` or `hyprctl --instance 0 eval 'hl.clear_crashed_lockscreen()'`");
            tell_parent(&s, 'F');
            return 4;
        }
        LOGW("locker exited with %d while locked: restarting it (%d/5)", rc, restarts);
        usleep(restarts == 1 ? 20 * 1000 : 250 * 1000);  // first retry at once; then back off a little
        if (restarts > 1) s.safe = true;  // from the 2nd restart (and once used): no user config
        rc = run_locker(&s, true, restarts > 2 || s.safe, s.safe);
    }
    if (rc == EXIT_INIT || (!s.locked && rc != EXIT_UNLOCKED && rc != EXIT_ALREADY)) {
        LOGE("could not lock with bouncer (exit %d)", rc);
        tell_parent(&s, 'F');
        int f = fallback_locker();
        if (f != EXIT_UNLOCKED) notify("Couldn't lock the screen! Check ~/.local/state/hyprbro/bouncer/bouncer.log");
        return f == EXIT_UNLOCKED ? 0 : EXIT_FAIL;
    }
    if (rc == EXIT_ALREADY) {
        tell_parent(&s, 'A');
        fprintf(stderr, "Already locked, bro.\n");
        return EXIT_ALREADY;
    }
    tell_parent(&s, s.unlocked ? 'R' : 'F');
    if (ftruncate(lfd, 0) < 0) {}
    return rc == EXIT_UNLOCKED ? 0 : rc;
}

int supervisor_main(int argc, char **argv) {
    int rc = supervise(argc, argv);
    LOGI("supervisor exit %d", rc);
    return rc;
}
