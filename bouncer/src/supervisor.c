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
#include <systemd/sd-daemon.h>
#include <unistd.h>

extern char **environ;

struct sup {
    bool no_anim, plain, sleep, suspend, daemonize, verbose, recover;
    bool owner, orphan, requested, retry, recovered;
    char pam[64];            // pin the original PAM policy through all rendering fallbacks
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
    // A caller may ignore or block SIGALRM. Both locker watchdogs need
    // the default action, including when running without a systemd unit.
    sigset_t defaults, mask;
    sigemptyset(&defaults);
    sigaddset(&defaults, SIGALRM);
    sigprocmask(SIG_SETMASK, NULL, &mask);
    sigdelset(&mask, SIGALRM);
    posix_spawnattr_setsigdefault(&at, &defaults);
    posix_spawnattr_setsigmask(&at, &mask);
    posix_spawnattr_setflags(&at, POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK);
    posix_spawnattr_setpgroup(&at, 0);
    char *argv[18];
    int n = 0;
    argv[n++] = "bouncer";
    argv[n++] = "locker";
    argv[n++] = "--status-fd";
    argv[n++] = "3";
    if (s->no_anim || recover) argv[n++] = "--no-anim";
    if (plain || s->plain) argv[n++] = "--plain";
    if (recover) argv[n++] = "--recover";
    if (safe) argv[n++] = "--safe";
    if (*s->pam) {
        argv[n++] = "--locked-pam";
        argv[n++] = s->pam;
    }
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
            if (!strncmp(buf, "pam ", 4) && strlen(buf + 4) < sizeof s->pam) strcpy(s->pam, buf + 4);
            else if (!strcmp(buf, "locking")) s->requested = true;
            else if (!strcmp(buf, "locked")) s->locked = true;
            else if (!strcmp(buf, "ready")) {
                if (s->owner && !s->ready) sd_notify(0, "READY=1");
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
    const char *cands[][3] = {{"hyprlock", NULL, NULL}, {"swaylock", NULL, NULL}};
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

// A competing request can arrive before the first frame (or before the socket exists).
// Only a static frame acknowledgment satisfies logind. A timeout is never readiness.
static int existing_lock(bool sleep) {
    if (!sleep) return EXIT_ALREADY;
    double deadline = now_s() + 4.0;
    char reply[64];
    while (now_s() < deadline) {
        if (!ctl_request("sleep", reply, sizeof reply, (int)((deadline - now_s()) * 1000)) &&
            !strcmp(reply, "ready")) return 0;
        usleep(50000);
    }
    return EXIT_FAIL;
}

// Transient and deliberately absent from the component's restartable service list.
// The user manager owns both processes. No pipe, terminal or parent service must
// survive for the lock to stay up. Type=notify makes -d wait for the first frame.
// Abnormal death of the supervisor has its own small budget. Ordinary failures
// (including exhaustion of the locker budget) must leave the unit stopped.
static int request_unit(struct sup *s, int argc, char **argv) {
    char path[PATH_MAX];
    ssize_t n = readlink(self_exe(), path, sizeof path - 1);
    if (n <= 0 || n >= (ssize_t)sizeof path - 1) return EXIT_FAIL;
    path[n] = 0;
    char *deleted = strstr(path, " (deleted)");
    if (deleted && !deleted[10]) *deleted = 0;  // a watcher survived an atomic upgrade
    char *cmd[40] = {
        "systemd-run", "--user", "--quiet", "--collect", "--unit=hyprbro-lock.service",
        "--service-type=notify", "--property=Restart=on-abnormal", "--property=RestartSec=200ms",
        "--property=RestartForceExitStatus=SIGTERM SIGINT",
        "--property=StartLimitIntervalSec=120s", "--property=StartLimitBurst=3",
        "--property=TimeoutStartSec=infinity", "--expand-environment=no", NULL
    };
    int i = 0;
    while (cmd[i]) i++;
    if (!s->daemonize) cmd[i++] = "--wait";
    if (getenv("WAYLAND_DISPLAY")) cmd[i++] = "--setenv=WAYLAND_DISPLAY";
    if (getenv("HYPRLAND_INSTANCE_SIGNATURE")) cmd[i++] = "--setenv=HYPRLAND_INSTANCE_SIGNATURE";
    cmd[i++] = "--";
    cmd[i++] = path;
    cmd[i++] = "lock";
    cmd[i++] = "--owner";
    if (argc - 2 >= (int)(sizeof cmd / sizeof cmd[0]) - i) return EXIT_USAGE;
    for (int j = 2; j < argc; j++) cmd[i++] = argv[j];
    cmd[i] = NULL;
    pid_t pid;
    int st;
    if (posix_spawnp(&pid, cmd[0], NULL, NULL, cmd, environ)) return EXIT_FAIL;
    while (waitpid(pid, &st, 0) < 0) if (errno != EINTR) return EXIT_FAIL;
    int rc = WIFEXITED(st) ? WEXITSTATUS(st) : EXIT_FAIL;
    return rc;
}

static int supervise(int argc, char **argv) {
    struct sup s = {.ready_fd = -1};
    for (int i = 2; i < argc; i++) {
        const char *a = argv[i];
        if (!strcmp(a, "--no-anim")) s.no_anim = true;
        else if (!strcmp(a, "--owner")) s.owner = true;
        else if (!strcmp(a, "--retry")) s.orphan = s.retry = s.daemonize = true;
        else if (!strcmp(a, "--restore-if-locked")) s.orphan = s.daemonize = true;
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
            if (session_locked()) {
                puts("locked");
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
    // A concurrent request or the installer's short probe might have
    // opened the marker first. An owner must outwait those probes.
    double deadline = now_s() + (s.owner ? 1.0 : 0.05);
    while (flock(lfd, LOCK_EX | LOCK_NB) < 0) {
        if (errno != EWOULDBLOCK && errno != EINTR) return EXIT_FAIL;
        if (now_s() >= deadline) {
            close(lfd);
            return existing_lock(s.sleep);
        }
        usleep(10000);
    }
    // A previous owner leaves its pid until authenticated unlock. Check the
    // compositor too: an old marker alone (e.g. after logout) must never lock.
    struct stat previous;
    bool interrupted = (s.retry || (!fstat(lfd, &previous) && previous.st_size > 0)) && session_locked();
    if (s.orphan && !interrupted) return EXIT_ALREADY;
    if (interrupted && s.owner) s.suspend = false;
    if (s.retry) s.plain = true;  // manual retry gets a fresh budget, without GPU effects
    if (interrupted) {
        char reply[64];
        if (!ctl_request("ping", reply, sizeof reply, 300) && !strcmp(reply, "pong"))
            return existing_lock(s.sleep);  // the old locker outlived its supervisor
    }
    if (interrupted && (s.owner || s.orphan)) s.recover = s.no_anim = true;
    if (!s.owner && !is_test_build()) {
        // The supervisor can run synchronously until unlock, so retain
        // the descriptor, never its flock, during the service request.
        if (flock(lfd, LOCK_UN)) return EXIT_FAIL;
        int result = request_unit(&s, argc, argv);
        if (!result || s.orphan || result == EXIT_USAGE) return result;
        if (flock(lfd, LOCK_EX | LOCK_NB) < 0) return existing_lock(s.sleep);
        if (session_locked()) return result;  // never renew an exhausted retry budget
        LOGW("user service unavailable, supervising this lock directly");
        s.recover = false;
    }
    if (s.owner) s.daemonize = false;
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
            if (r == 0) return EXIT_FAIL;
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

    int rc = EXIT_FAIL;
    double window = now_s();
    for (int failures = 0; ; failures++) {
        bool recover = s.recover || s.requested || s.locked;
        // First crash: preserve the scene. Second: no GPU. Third: no scene
        // configuration either. The same helper and PAM service check every password.
        if (recover) s.recovered = true;
        bool safe = failures >= 3 || (failures && !recover);
        rc = run_locker(&s, recover, safe || failures >= 2, safe);
        if (s.unlocked || rc == EXIT_USAGE || (rc == EXIT_ALREADY && !recover)) break;
        if (rc == EXIT_ALREADY) LOGW("the compositor refused lock recovery");
        if (rc == EXIT_LOST && !session_locked()) break;
        if (now_s() - window > 120) {
            window = now_s();
            failures = 0;
        }
        if (!s.requested && !s.locked && !s.recover) {
            if (failures) {
                tell_parent(&s, 'F');
                if (fallback_locker() != EXIT_UNLOCKED)
                    notify("BrOS couldn't lock the screen. Please sign out before stepping away.");
                return EXIT_FAIL;
            }
            LOGW("retrying in safe mode after startup failure %d", rc);
        }
        if (failures >= 4) {
            LOGE("lock screen stopped repeatedly. The session stays locked. Retry with bro lock --recover -d");
            tell_parent(&s, 'F');
            return 4;
        }
        LOGW("locker exited with %d; retry %d/4", rc, failures + 1);
        usleep(failures ? 200000 : 20000);
    }
    if (rc == EXIT_ALREADY) {
        tell_parent(&s, 'A');
        fprintf(stderr, "Already locked, bro.\n");
        return EXIT_ALREADY;
    }
    tell_parent(&s, s.unlocked ? 'R' : 'F');
    if (s.unlocked && ftruncate(lfd, 0) < 0) LOGW("could not clear lock marker");
    close(lfd);
    if (s.unlocked && s.recovered && have("notify-send")) {
        // Only this owner sees the authenticated unlock record, regardless
        // of how many times its child had to be replaced.
        char *notice[] = {"notify-send", "-a", "BrOS", "-h", "boolean:suppress-sound:true",
                          "BrOS brought your lock screen back",
                          "Your screen stayed locked and your apps stayed open.", NULL};
        pid_t pid;
        if (!posix_spawnp(&pid, notice[0], NULL, NULL, notice, environ)) waitpid(pid, NULL, 0);
    }
    return s.unlocked ? EXIT_UNLOCKED : (rc ? rc : EXIT_FAIL);
}

int supervisor_main(int argc, char **argv) {
    int rc = supervise(argc, argv);
    log_msg('L', "supervisor exit %d", rc);
    return rc;
}
