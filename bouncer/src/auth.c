// auth.c - client side of one authentication attempt + the faillock "tries left" hint.
// The PAM conversation itself runs in `bouncer auth-helper` (auth_helper_pam.c), a fresh process spawned
// per attempt with posix_spawn: the locker has GPU driver threads, so no PAM code may run in a forked copy
// of it. The password crosses one pipe and is wiped from our side right after it was written.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

bool auth_forbidden;  // set by `bouncer preview`: no authentication can start in that process

bool auth_start(struct auth *a, const char *service, const char *password, size_t len) {
    if (auth_forbidden) {
        LOGE("auth: refused (preview mode never checks passwords)");
        return false;
    }
    memset(a, 0, sizeof *a);
    a->fd = -1;
    a->pid = -1;
    int in[2], out[2];
    if (pipe2(in, O_CLOEXEC) < 0) return false;
    if (pipe2(out, O_CLOEXEC) < 0) {
        close(in[0]);
        close(in[1]);
        return false;
    }
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, in[0], 0);
    posix_spawn_file_actions_adddup2(&fa, out[1], 1);
    char *argv[] = {"bouncer", "auth-helper", (char *)service, NULL};
    pid_t pid;
    int rc = posix_spawn(&pid, self_exe(), &fa, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    close(in[0]);
    close(out[1]);
    if (rc != 0) {
        LOGE("auth: cannot spawn helper: %s", strerror(rc));
        close(in[1]);
        close(out[0]);
        return false;
    }
    // The pipe buffer (64 KiB) is far larger than any password (capped by the caller), so this never blocks.
    bool ok = write_full(in[1], password, len);
    close(in[1]);
    if (!ok) {
        kill(pid, SIGKILL);
        waitpid(pid, NULL, 0);
        close(out[0]);
        return false;
    }
    set_nonblock(out[0]);
    a->pid = pid;
    a->fd = out[0];
    a->started = now_s();
    return true;
}

static void reap(struct auth *a) {
    if (a->fd >= 0) close(a->fd);
    a->fd = -1;
    if (a->pid > 0) {
        int st;
        if (waitpid(a->pid, &st, WNOHANG) == 0) {
            kill(a->pid, SIGKILL);
            waitpid(a->pid, &st, 0);
        }
    }
    a->pid = -1;
}

void auth_cancel(struct auth *a) { reap(a); }

// Keep PAM text displayable: printable ASCII/UTF-8, one line, bounded.
static void sanitize(char *dst, size_t n, const char *src) {
    size_t j = 0;
    for (size_t i = 0; src[i] && j + 1 < n; i++) {
        unsigned char ch = (unsigned char)src[i];
        if (ch == '\n' || ch == '\r' || ch == '\t') ch = ' ';
        if (ch < 0x20 || ch == 0x7f) continue;
        dst[j++] = (char)ch;
    }
    dst[j] = 0;
}

enum auth_result auth_poll(struct auth *a, char *msg, size_t msgsz) {
    if (a->fd < 0) return AUTH_ERROR;
    for (;;) {
        if (a->len >= sizeof a->buf - 1) break;
        ssize_t r = read(a->fd, a->buf + a->len, sizeof a->buf - 1 - a->len);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0 && errno == EAGAIN) return AUTH_PENDING;
        if (r <= 0) break;
        a->len += (size_t)r;
    }
    a->buf[a->len] = 0;
    // EOF (or buffer full): parse lines; the last result line wins, INFO lines become the message
    enum auth_result res = AUTH_ERROR;
    if (msg && msgsz) msg[0] = 0;
    char failmsg[192] = "";
    char *save = NULL;
    for (char *line = strtok_r(a->buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        if (!strcmp(line, "OK")) res = AUTH_OK;
        else if (!strncmp(line, "DENIED ", 7)) {
            res = AUTH_DENIED;
            sanitize(failmsg, sizeof failmsg, line + 7);
        } else if (!strncmp(line, "FAIL", 4)) {
            res = AUTH_FAIL;
            if (line[4] == ' ') sanitize(failmsg, sizeof failmsg, line + 5);
        } else if (!strncmp(line, "ERR", 3)) {
            res = AUTH_ERROR;
            if (msg && line[3] == ' ') sanitize(msg, msgsz, line + 4);
        } else if (!strncmp(line, "INFO ", 5) && msg) {
            // PAM's own words (e.g. faillock's two lines) beat our generic text: join them
            char part[256];
            sanitize(part, sizeof part, line + 5);
            size_t have = strlen(msg);
            if (have && have + 1 < msgsz) {
                msg[have++] = ' ';
                msg[have] = 0;
            }
            if (have < msgsz) snprintf(msg + have, msgsz - have, "%s", part);
        }
    }
    if (msg && msgsz && !msg[0] && failmsg[0]) snprintf(msg, msgsz, "%s", failmsg);
    secure_wipe(a->buf, sizeof a->buf);
    a->len = 0;
    reap(a);
    return res;
}

// ---------------------------------------------------------------------------------------------- faillock
// pam_faillock counts failures in /run/faillock/<user> (readable by the user). If the service's stack uses
// it, tell the user how many tries are left before the lockout (default deny=3 within 15 min, 10 min ban).
struct tally {
    char source[52];
    uint16_t reserved;
    uint16_t status;
    uint64_t time;
};

static bool stack_uses_faillock(const char *service, int depth) {
    if (depth > 6) return false;
    char path[PATH_MAX];
    snprintf(path, sizeof path, "/etc/pam.d/%s", service);
    char *txt = read_file(path, 1 << 16, NULL);
    if (!txt) {
        snprintf(path, sizeof path, "/usr/lib/pam.d/%s", service);
        txt = read_file(path, 1 << 16, NULL);
    }
    if (!txt) return false;
    bool found = false;
    char *save = NULL;
    for (char *line = strtok_r(txt, "\n", &save); line && !found; line = strtok_r(NULL, "\n", &save)) {
        while (isspace((unsigned char)*line)) line++;
        if (*line == '#' || !*line) continue;
        if (*line == '-') line++;
        if (strncmp(line, "auth", 4) && strncmp(line, "@include", 8)) continue;
        if (strstr(line, "pam_faillock")) { found = true; break; }
        char *inc = strstr(line, "include");
        if (!inc) inc = strstr(line, "substack");
        if (inc) {
            char name[128];
            if (sscanf(inc, "%*s %127s", name) == 1 && !strchr(name, '/')) found = stack_uses_faillock(name, depth + 1);
        }
    }
    free(txt);
    return found;
}

static int conf_int(const char *txt, const char *key, int def) {
    if (!txt) return def;
    const char *p = txt;
    size_t kl = strlen(key);
    while ((p = strstr(p, key))) {
        const char *ls = p;
        while (ls > txt && ls[-1] != '\n') ls--;
        const char *q = ls;
        while (*q == ' ' || *q == '\t') q++;
        if (q == p && (p[kl] == ' ' || p[kl] == '=' || p[kl] == '\t')) {
            const char *v = p + kl;
            while (*v == ' ' || *v == '\t' || *v == '=') v++;
            return atoi(v);
        }
        p += kl;
    }
    return def;
}

int faillock_status(const char *service, time_t *locked_until) {
    if (locked_until) *locked_until = 0;
    if (!service || !stack_uses_faillock(service, 0)) return -1;
    char *conf = read_file("/etc/security/faillock.conf", 1 << 16, NULL);
    int deny = conf_int(conf, "deny", 3);
    int interval = conf_int(conf, "fail_interval", 900);
    int unlock_time = conf_int(conf, "unlock_time", 600);   // pam_faillock: 0 / "never" = only `faillock --reset`
    char dir[256] = "/run/faillock";
    if (conf) {
        const char *d = strstr(conf, "\ndir");
        if (d) sscanf(d + 4, " = %255s", dir);
    }
    free(conf);
    if (deny <= 0) return -1;
    struct passwd *pw = getpwuid(getuid());
    if (!pw) return -1;
    char path[PATH_MAX];
    snprintf(path, sizeof path, "%s/%s", dir, pw->pw_name);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return deny;  // no tally yet
    struct tally t;
    int fails = 0;
    time_t now = time(NULL), last = 0;
    while (read_full(fd, &t, sizeof t) == (ssize_t)sizeof t) {
        if ((t.status & 0x1) && (time_t)t.time + interval >= now) {
            fails++;
            if ((time_t)t.time > last) last = (time_t)t.time;
        }
    }
    close(fd);
    int left = deny - fails;
    if (left <= 0 && locked_until) {
        if (unlock_time <= 0) *locked_until = -1;
        else if (last + unlock_time > now) *locked_until = last + unlock_time;
    }
    return left < 0 ? 0 : left;
}

int faillock_attempts_left(const char *service) { return faillock_status(service, NULL); }
