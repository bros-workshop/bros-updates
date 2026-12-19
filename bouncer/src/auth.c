// auth.c - client side of one authentication attempt + the faillock "tries left" hint.
// The PAM conversation itself runs in `bouncer auth-helper` (auth_helper_pam.c), a fresh process spawned
// per attempt with posix_spawn: the locker has GPU driver threads, so no PAM code may run in a forked copy
// of it. The password crosses one pipe and is wiped from our side right after it was written.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/file.h>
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

// Linux-PAM's native tally records are readable by the account they track.
struct tally {
    char source[52];
    uint16_t reserved;
    uint16_t status;
    uint64_t time;
};
_Static_assert(sizeof(struct tally) == 64, "Linux-PAM tally record layout");

// Return 1 for a mandatory preauth using the default policy, 0 to keep
// following the stack, and -1 when the stack cannot be predicted safely.
static int stack_faillock(const char *service, int depth) {
    if (depth > 6 || !*service || strchr(service, '/')) return -1;
    char path[PATH_MAX];
    snprintf(path, sizeof path, "/etc/pam.d/%s", service);
    size_t size;
    char *txt = read_file(path, 1 << 16, &size);
    if (!txt && errno == ENOENT) {
        snprintf(path, sizeof path, "/usr/lib/pam.d/%s", service);
        txt = read_file(path, 1 << 16, &size);
    }
    if (!txt) return -1;
    if (size == (1 << 16) || strlen(txt) != size) { free(txt); return -1; }
    int result = 0;
    char *save = NULL;
    for (char *line = strtok_r(txt, "\n", &save); line && !result; line = strtok_r(NULL, "\n", &save)) {
        line[strcspn(line, "#")] = 0;
        char *part = NULL;
        char *type = strtok_r(line, " \t\r", &part);
        if (!type) continue;
        if (!strcmp(type, "@include")) {
            char *name = strtok_r(NULL, " \t\r", &part);
            result = name ? stack_faillock(name, depth + 1) : -1;
            continue;
        }
        if (*type == '-') type++;
        if (strcmp(type, "auth")) continue;
        char *control = strtok_r(NULL, " \t\r", &part);
        char *module = strtok_r(NULL, " \t\r", &part);
        if (!control || !module) { result = -1; break; }
        if (!strcmp(control, "include")) {
            result = stack_faillock(module, depth + 1);
        } else if (!strcmp(control, "required") || !strcmp(control, "requisite")) {
            if (strcmp(module, "pam_faillock.so")) continue;
            char *action = strtok_r(NULL, " \t\r", &part);
            char *arg = strtok_r(NULL, " \t\r", &part);
            result = action && !strcmp(action, "preauth") && !arg ? 1 : -1;
        } else if (strcmp(control, "optional")) {
            // An earlier sufficient module or complex jump may skip preauth.
            result = -1;
        }
    }
    free(txt);
    return result;
}

static char *trim(char *s) {
    while (isspace((unsigned char)*s)) s++;
    char *end = s + strlen(s);
    while (end > s && isspace((unsigned char)end[-1])) *--end = 0;
    return s;
}

static bool get_policy(char *conf, int *deny, int *interval, int *wait, char *dir) {
    char *save = NULL;
    for (char *line = strtok_r(conf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        line[strcspn(line, "#")] = 0;
        char *key = trim(line);
        char *value = key + strcspn(key, "= \t");
        if (*value) {
            *value++ = 0;
            value = trim(value);
            if (*value == '=') value = trim(value + 1);
        }
        // These options can exempt the current account. Let PAM decide.
        if (!strcmp(key, "admin_group") || !strcmp(key, "local_users_only")) return false;
        if (!strcmp(key, "dir")) {
            if (*value != '/' || strlen(value) >= PATH_MAX) return false;
            strcpy(dir, value);
        }
        int *out = !strcmp(key, "deny") ? deny : !strcmp(key, "fail_interval") ? interval :
                   !strcmp(key, "unlock_time") ? wait : NULL;
        if (!out) continue;
        if (out == wait && !strcmp(value, "never")) { *wait = 0; continue; }
        char *end;
        long n = strtol(value, &end, 10);
        if (end == value || *end || n < 0 || n > (out == deny ? UINT16_MAX : 604800)) return false;
        *out = (int)n;
    }
    return *interval > 0;
}

static int tally_status(const struct tally *records, size_t n, int deny, int interval, int wait,
                        time_t now, time_t *until) {
    if (now <= 0) return -1;
    uint64_t latest = 0;
    for (size_t i = 0; i < n; i++) {
        if (!(records[i].status & 1)) continue;
        if (!records[i].time || records[i].time > (uint64_t)now) return -1;
        if (records[i].time > latest) latest = records[i].time;
    }
    int recent = 0, current = 0;
    for (size_t i = 0; i < n; i++) {
        if (!(records[i].status & 1)) continue;
        if (latest - records[i].time < (uint64_t)interval) recent++;
        if ((uint64_t)now - records[i].time < (uint64_t)interval) current++;
    }
    if (recent >= deny) {
        if (wait && latest + (uint64_t)wait < (uint64_t)now) return deny;
        *until = wait ? (time_t)(latest + (uint64_t)wait + 1) : -1;
        return 0;
    }
    return deny - current;
}

static int read_tally(const char *path, uid_t uid, int deny, int interval, int wait, time_t *locked_until) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    if (fd < 0) return errno == ENOENT ? deny : -1;
    struct stat sb;
    // A competing PAM transaction holds an exclusive flock. Fall back to PAM
    // while a writer is active, instead of blocking the render thread.
    struct tally records[1024];
    int left = -1;
    if (flock(fd, LOCK_SH | LOCK_NB) == 0 && fstat(fd, &sb) == 0 &&
        S_ISREG(sb.st_mode) && sb.st_uid == uid && sb.st_size >= 0 &&
        sb.st_size <= (off_t)sizeof records && sb.st_size % sizeof records[0] == 0 &&
        read_full(fd, records, (size_t)sb.st_size) == sb.st_size) {
        left = tally_status(records, (size_t)sb.st_size / sizeof records[0], deny, interval, wait,
                            time(NULL), locked_until);
    }
    close(fd);
    return left;
}

int faillock_status(const char *service, time_t *locked_until) {
    *locked_until = 0;
#ifdef BOUNCER_TEST_BUILD
    // The nested fixture writes native tally records in its disposable runtime directory.
    const char *fixture = getenv("BOUNCER_TEST_TALLY");
    return fixture ? read_tally(fixture, getuid(), 6, 40, 16, locked_until) : -1;
#endif
    if (!service || getuid() == 0 || stack_faillock(service, 0) != 1) return -1;
    int deny = 3, interval = 900, wait = 600;
    char dir[PATH_MAX] = "/run/faillock";
    size_t size;
    char *conf = read_file("/etc/security/faillock.conf", 1 << 16, &size);
    if (!conf && errno == ENOENT)
        conf = read_file("/usr/share/pam/security/faillock.conf", 1 << 16, &size);
    if (!conf && errno != ENOENT) return -1;
    bool known = !conf || (size < (1 << 16) && strlen(conf) == size && get_policy(conf, &deny, &interval, &wait, dir));
    free(conf);
    if (!known) return -1;
    if (!deny) return INT_MAX;  // explicit “never lock out”, distinct from unreadable policy

    struct passwd *pw = getpwuid(getuid());
    if (!pw || strchr(pw->pw_name, '/')) return -1;
    char path[PATH_MAX];
    if (snprintf(path, sizeof path, "%s/%s", dir, pw->pw_name) >= (int)sizeof path) return -1;
    return read_tally(path, pw->pw_uid, deny, interval, wait, locked_until);
}
