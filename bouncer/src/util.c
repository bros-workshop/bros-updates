// util.c - time, logging, paths, small I/O and easing helpers.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <pwd.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

bool log_verbose = false;
static const char *log_tag = "bouncer";
static FILE *log_file;

double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

double boot_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_BOOTTIME, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

double wall_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static int mkdir_p(const char *path, mode_t mode) {
    char tmp[PATH_MAX];
    if (snprintf(tmp, sizeof tmp, "%s", path) >= (int)sizeof tmp) return -1;
    for (char *p = tmp + 1; *p; p++) {
        if (*p != '/') continue;
        *p = 0;
        if (mkdir(tmp, mode) < 0 && errno != EEXIST) return -1;
        *p = '/';
    }
    if (mkdir(tmp, mode) < 0 && errno != EEXIST) return -1;
    return 0;
}

// Choices about when the lock screen asks for a password live apart from the deck and bouncer.toml, each in a file
// that starts with "<kind> <uid> <user>". A restored file must still belong to this account, even when a backup tool
// copied the contents under a new UID.
static bool private_paths(const char *kind, char *dir, char *head, bool create) {
    const char *cfg = getenv("HYPRBRO_CONFIG"), *xdg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    int n;
    if (cfg && *cfg) n = snprintf(dir, PATH_MAX, "%s", cfg);
    else if (xdg && *xdg == '/') n = snprintf(dir, PATH_MAX, "%s/hyprbro", xdg);
    else if (home && *home == '/') n = snprintf(dir, PATH_MAX, "%s/.config/hyprbro", home);
    else return false;
    if (n <= 0 || n >= PATH_MAX - 32 || *dir != '/') return false;
    if (create && mkdir_p(dir, 0700)) return false;
    struct stat st;
    if (lstat(dir, &st) || !S_ISDIR(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 0022)) return false;
    struct passwd *pw = getpwuid(getuid());
    if (!pw) return false;
    n = snprintf(head, 128, "%s %u %s\n", kind, (unsigned)getuid(), pw->pw_name);
    return n > 0 && n < 128;
}

// What follows the first line. False unless the file is this account's own, private and whole.
bool private_read(const char *kind, const char *name, char *body, size_t max) {
    char path[PATH_MAX], head[128], data[2048];
    if (!private_paths(kind, path, head, false)) return false;
    strcat(strcat(path, "/"), name);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return false;
    struct stat st;
    size_t n = strlen(head);
    bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == getuid() &&
              st.st_nlink == 1 && (st.st_mode & 07777) == 0600 && st.st_size >= (off_t)n &&
              st.st_size < (off_t)sizeof data && (size_t)st.st_size - n < max &&
              read(fd, data, sizeof data) == (ssize_t)st.st_size && !memcmp(data, head, n) &&
              !memchr(data, 0, (size_t)st.st_size);
    close(fd);
    if (!ok) return false;
    memcpy(body, data + n, (size_t)st.st_size - n);
    body[(size_t)st.st_size - n] = 0;
    return true;
}

bool private_write(const char *kind, const char *name, const char *body) {   // NULL: remove it
    char path[PATH_MAX], head[128], tmp[PATH_MAX];
    if (!private_paths(kind, path, head, true)) return false;
    strcpy(tmp, path);
    strcat(tmp, "/.private-XXXXXX");
    strcat(strcat(path, "/"), name);
    if (!body) return !unlink(path) || errno == ENOENT;
    int fd = mkostemp(tmp, O_CLOEXEC);
    if (fd < 0) return false;
    bool ok = !fchmod(fd, 0600) && write_full(fd, head, strlen(head)) && write_full(fd, body, strlen(body)) && !fsync(fd);
    if (close(fd) || !ok || rename(tmp, path)) {
        unlink(tmp);
        return false;
    }
    return true;
}

bool swipe_enabled(void) {
    char body[8];
    return private_read("swipe", "swipe-unlock", body, sizeof body) && !body[0];
}

bool set_swipe(bool enable) {
    return private_write("swipe", "swipe-unlock", enable ? "" : NULL) && swipe_enabled() == enable;
}

const char *bro_state_dir(void) {
    static char buf[PATH_MAX];
    if (buf[0]) return buf;
    const char *s = getenv("HYPRBRO_STATE");
    if (s && s[0] == '/') snprintf(buf, sizeof buf, "%s", s);
    else {
        const char *x = getenv("XDG_STATE_HOME");
        if (x && x[0] == '/') snprintf(buf, sizeof buf, "%s/hyprbro", x);
        else snprintf(buf, sizeof buf, "%s/.local/state/hyprbro", getenv("HOME") ? getenv("HOME") : "/tmp");
    }
    return buf;
}

const char *bro_cache_dir(void) {
    static char buf[PATH_MAX];
    if (buf[0]) return buf;
    const char *x = getenv("XDG_CACHE_HOME");
    if (x && x[0] == '/') snprintf(buf, sizeof buf, "%s/hyprbro/bouncer", x);
    else snprintf(buf, sizeof buf, "%s/.cache/hyprbro/bouncer", getenv("HOME") ? getenv("HOME") : "/tmp");
    mkdir_p(buf, 0700);
    return buf;
}

const char *bro_runtime_dir(void) {
    static char buf[PATH_MAX];
    if (buf[0]) return buf;
    const char *o = getenv("BOUNCER_RUNTIME_DIR");  // tests: keep lock files/sockets apart from a real lock
    if (o && o[0] == '/') {
        snprintf(buf, sizeof buf, "%s", o);
        if (mkdir_p(buf, 0700) == 0) chmod(buf, 0700);
        return buf;
    }
    const char *r = getenv("XDG_RUNTIME_DIR");
    if (r && r[0] == '/') snprintf(buf, sizeof buf, "%s/hyprbro", r);
    else snprintf(buf, sizeof buf, "/run/user/%u/hyprbro", (unsigned)getuid());
    if (mkdir_p(buf, 0700) == 0) chmod(buf, 0700);
    return buf;
}

void log_open(const char *tag) {
    log_tag = tag;
    if (getenv("BOUNCER_DEBUG")) log_verbose = true;
    if (log_file) return;
    // The test build never writes into a real state dir: only into one a harness set explicitly.
    if (is_test_build() && !getenv("HYPRBRO_STATE")) return;
    char dir[PATH_MAX], path[PATH_MAX + 16];
    if (strlen(bro_state_dir()) > PATH_MAX - 64) return;
    snprintf(dir, sizeof dir, "%s/bouncer", bro_state_dir());
    if (mkdir_p(dir, 0700) < 0) return;
    snprintf(path, sizeof path, "%s/bouncer.log", dir);
    struct stat st;
    if (stat(path, &st) == 0 && st.st_size > 512 * 1024) {
        char old[PATH_MAX + 32];
        snprintf(old, sizeof old, "%s.1", path);
        rename(path, old);
    }
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd >= 0) log_file = fdopen(fd, "a");
    if (log_file) setvbuf(log_file, NULL, _IOLBF, 0);
}

void log_msg(char lvl, const char *fmt, ...) {
    if (lvl == 'D' && !log_verbose) return;
    char msg[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    struct tm tm;
    localtime_r(&ts.tv_sec, &tm);
    char stamp[32];
    strftime(stamp, sizeof stamp, "%Y-%m-%d %H:%M:%S", &tm);
    if (lvl != 'L') fprintf(stderr, "%s[%d] %c %s\n", log_tag, (int)getpid(), lvl, msg);   // L: the log only
    if (log_file) fprintf(log_file, "%s.%03ld %s[%d] %c %s\n", stamp, ts.tv_nsec / 1000000, log_tag, (int)getpid(), lvl, msg);
}

char *read_file(const char *path, size_t max, size_t *len_out) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NULL;
    size_t cap = 4096, len = 0;
    char *buf = malloc(cap + 1);
    while (buf) {
        if (len == cap) {
            if (cap >= max) break;
            cap = cap * 2 > max ? max : cap * 2;
            char *nb = realloc(buf, cap + 1);
            if (!nb) { free(buf); buf = NULL; break; }
            buf = nb;
        }
        ssize_t r = read(fd, buf + len, cap - len);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        len += (size_t)r;
    }
    close(fd);
    if (!buf) return NULL;
    buf[len] = 0;
    if (len_out) *len_out = len;
    return buf;
}

bool write_full(int fd, const void *buf, size_t len) {
    const char *p = buf;
    while (len) {
        ssize_t w = write(fd, p, len);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return false;
        p += w;
        len -= (size_t)w;
    }
    return true;
}

ssize_t read_full(int fd, void *buf, size_t len) {
    char *p = buf;
    size_t got = 0;
    while (got < len) {
        ssize_t r = read(fd, p + got, len - got);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0) return -1;
        if (r == 0) break;
        got += (size_t)r;
    }
    return (ssize_t)got;
}

int set_cloexec(int fd) {
    int f = fcntl(fd, F_GETFD);
    return f < 0 ? -1 : fcntl(fd, F_SETFD, f | FD_CLOEXEC);
}

int set_nonblock(int fd) {
    int f = fcntl(fd, F_GETFL);
    return f < 0 ? -1 : fcntl(fd, F_SETFL, f | O_NONBLOCK);
}

const char *self_exe(void) { return "/proc/self/exe"; }

float clampf(float v, float lo, float hi) { return v < lo ? lo : v > hi ? hi : v; }
float mixf(float a, float b, float t) { return a + (b - a) * t; }
float smoothstepf(float e0, float e1, float x) {
    float t = clampf((x - e0) / (e1 - e0), 0.f, 1.f);
    return t * t * (3.f - 2.f * t);
}
float ease_out_cubic(float t) { t = clampf(t, 0, 1) - 1.f; return t * t * t + 1.f; }
float ease_in_cubic(float t) { t = clampf(t, 0, 1); return t * t * t; }
float ease_in_out_cubic(float t) {
    t = clampf(t, 0, 1);
    return t < 0.5f ? 4.f * t * t * t : 1.f - powf(-2.f * t + 2.f, 3.f) / 2.f;
}
float ease_out_back(float t, float s) {
    t = clampf(t, 0, 1) - 1.f;
    return t * t * ((s + 1.f) * t + s) + 1.f;
}
float ease_out_expo(float t) { t = clampf(t, 0, 1); return t >= 1.f ? 1.f : 1.f - powf(2.f, -10.f * t); }

void secure_wipe(void *p, size_t n) {
    if (p && n) explicit_bzero(p, n);
}

// Run as a systemd user service, or typed on a TTY for recovery, the environment may lack the session's
// Wayland variables. Find the live Hyprland: a lock file naming a running Hyprland that is not itself a
// Wayland client (nested test compositors are), newest first. Sets WAYLAND_DISPLAY and
// HYPRLAND_INSTANCE_SIGNATURE; false when none was found (or both were already set).
bool bro_discover_session(bool quiet) {
    if (getenv("WAYLAND_DISPLAY") && getenv("HYPRLAND_INSTANCE_SIGNATURE")) return false;
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (!rt) return false;
    char dir[PATH_MAX];
    snprintf(dir, sizeof dir, "%s/hypr", rt);
    DIR *d = opendir(dir);
    if (!d) return false;
    struct dirent *e;
    time_t best_t = 0;
    char best_sig[256] = "", best_sock[64] = "";
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char p[PATH_MAX + 512];
        snprintf(p, sizeof p, "%s/%s/hyprland.lock", dir, e->d_name);
        char *txt = read_file(p, 256, NULL);
        if (!txt) continue;
        int pid = atoi(txt);
        char *nl = strchr(txt, '\n');
        char sock[64] = "";
        if (nl) sscanf(nl + 1, "%63s", sock);
        free(txt);
        if (pid <= 0 || !sock[0]) continue;
        snprintf(p, sizeof p, "/proc/%d/comm", pid);
        char *comm = read_file(p, 64, NULL);
        bool hypr = comm && !strncmp(comm, "Hyprland", 8);
        free(comm);
        if (!hypr) continue;
        snprintf(p, sizeof p, "/proc/%d/environ", pid);
        size_t len = 0;
        char *env = read_file(p, 1 << 20, &len);
        bool nested = false;
        for (size_t i = 0; env && i < len; i += strlen(env + i) + 1)
            if (!strncmp(env + i, "WAYLAND_DISPLAY=", 16)) nested = true;
        free(env);
        if (nested) continue;
        struct stat st;
        snprintf(p, sizeof p, "%s/%s/hyprland.lock", dir, e->d_name);
        if (stat(p, &st) == 0 && st.st_mtime >= best_t) {
            best_t = st.st_mtime;
            snprintf(best_sig, sizeof best_sig, "%s", e->d_name);
            snprintf(best_sock, sizeof best_sock, "%s", sock);
        }
    }
    closedir(d);
    if (!best_sig[0]) {
        if (!quiet) LOGW("no Wayland session found to lock");
        return false;
    }
    setenv("WAYLAND_DISPLAY", best_sock, 1);
    setenv("HYPRLAND_INSTANCE_SIGNATURE", best_sig, 1);
    if (!quiet) LOGI("session discovered: %s (%s)", best_sock, best_sig);
    return true;
}
