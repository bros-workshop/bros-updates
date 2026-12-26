// boxes.c - starts a box for a file and listens to it. The peek itself never opens the file: a drive that has gone quiet or a
// file made to do harm meets the box, and the box can only send back pixels, sizes and a line of words. Every number is checked.
// SPDX-License-Identifier: MIT
#include "peek.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static const char *parts_dir(void) {
    static char d[1024];
    ssize_t n = readlink("/proc/self/exe", d, sizeof d - 1);
    if (n <= 0) return "/nonexistent";
    d[n] = 0;
    char *s = strrchr(d, '/');
    if (s) *s = 0;
    return d;
}

static void limit(int what, rlim_t v) {
    struct rlimit r = {v, v};
    setrlimit(what, &r);
}

// In the child: open the file, say what it is, and become the box.
_Noreturn static void become(const char *path, const char *name, int sock, int mem, int sound, const char *colors, const char *font) {
    prctl(PR_SET_PDEATHSIG, SIGKILL);
    if (getppid() == 1) _exit(0);
    signal(SIGPIPE, SIG_DFL);
    signal(SIGCHLD, SIG_DFL);
    struct msg m = {.type = B_STAT};
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY | O_NOATIME);
    if (fd < 0 && errno == EPERM) fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);
    struct stat st = {0};
    int why = fd < 0 ? errno : 0;
    if (fd < 0 ? stat(path, &st) == 0 : fstat(fd, &st) == 0) {
        m.a = S_ISREG(st.st_mode) ? 1 : S_ISDIR(st.st_mode) ? 2 : 3;
        m.b = (int32_t)(uint32_t)st.st_size, m.c = (int32_t)(st.st_size >> 32);
        m.d = (int32_t)(uint32_t)st.st_mtime, m.e = (int32_t)(st.st_mtime >> 32);
    }
    send(sock, &m, sizeof m, MSG_NOSIGNAL);
    if (fd < 0 || (m.a != 1 && m.a != 2)) {
        struct msg f = {.type = B_FAIL};
        snprintf(f.text, sizeof f.text, "%s", why == EACCES || why == EPERM ? "You can't open this one" : m.a == 3 ? "" : "It's gone");
        send(sock, &f, sizeof f, MSG_NOSIGNAL);
        _exit(0);
    }
    bool folder = m.a == 2;
    fcntl(fd, F_SETFL, 0);
    // out of each other's way first, then to the numbers the box expects
    int from[4] = {fd, sock, mem, sound};
    for (int i = 0; i < 4; i++) from[i] = fcntl(from[i], F_DUPFD_CLOEXEC, 100);
    for (int i = 0; i < 4; i++) dup2(from[i], FD_FILE + i);
    if (folder) close(FD_FILE);
    limit(RLIMIT_CORE, 0);
    limit(RLIMIT_DATA, (rlim_t)1536 << 20);
    limit(RLIMIT_FSIZE, 0);
    limit(RLIMIT_NOFILE, 256);
    int o = open("/proc/self/oom_score_adj", O_WRONLY | O_CLOEXEC);      // if memory runs out, this goes first
    if (o >= 0) {
        if (write(o, "1000", 4) < 0) {}
        close(o);
    }
    const char *a[64];
    int n = 0;
#define A(...) do { const char *v[] = {__VA_ARGS__}; for (size_t i = 0; i < sizeof v / sizeof *v; i++) a[n++] = v[i]; } while (0)
    A("/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-all", "--cap-drop", "ALL", "--clearenv", "--hostname", "peek");
    A("--ro-bind", "/usr/lib", "/usr/lib", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64");
    A("--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache", "--ro-bind", "/etc/fonts", "/etc/fonts");
    A("--ro-bind", "/usr/share", "/usr/share", "--ro-bind-try", "/var/cache/fontconfig", "/var/cache/fontconfig");
    A("--ro-bind-try", "/usr/bin/bat", "/bat", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", parts_dir(), "/peek");
    if (folder) A("--ro-bind", path, "/folder");
    if (getenv("PEEK_SLOW")) A("--setenv", "PEEK_SLOW", getenv("PEEK_SLOW"));
    A("--", "/peek/hyprbro-peek-box", name, folder ? "folder" : "file", colors, font, NULL);
#undef A
    char *none[] = {NULL};
    execve(a[0], (char **)a, none);
    struct msg f = {.type = B_FAIL};
    send(FD_SOCK, &f, sizeof f, MSG_NOSIGNAL);
    _exit(1);
}

struct view *view_open(const char *path, const struct room *r, const struct bro_deck *d) {
    struct view *v = calloc(1, sizeof *v);
    if (!v || !(v->path = strdup(path))) abort();
    size_t len = strlen(v->path);
    while (len > 1 && v->path[len - 1] == '/') v->path[--len] = 0;
    char *slash = strrchr(v->path, '/');
    v->name = slash && slash[1] ? slash + 1 : v->path;
    v->slot = -1;
    v->sock = v->mem = v->sound_fd = -1;
    v->born = bro_now();
    char colors[160] = "";
    const bro_rgb *c[] = {&d->bg, &d->surface, &d->fg, &d->muted, &d->accent, &d->accent2, &d->good, &d->warn, &d->bad};
    size_t at = 0;
    for (int i = 0; i < 9 + d->nrainbow; i++) {
        const bro_rgb *q = i < 9 ? c[i] : &d->rainbow[i - 9];
        at += (size_t)snprintf(colors + at, sizeof colors - at, "%s%02x%02x%02x", i ? "," : "", (int)(q->r * 255 + .5f), (int)(q->g * 255 + .5f), (int)(q->b * 255 + .5f));
    }
    int s[2] = {-1, -1}, p[2] = {-1, -1};
    v->state = V_CARD;
    v->mem = memfd_create("peek", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (v->mem < 0 || ftruncate(v->mem, SLOT_BYTES * SLOTS) < 0 ||
        fcntl(v->mem, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL) < 0) return v;    // it can never shrink under a reader
    v->px = mmap(NULL, SLOT_BYTES * SLOTS, PROT_READ, MAP_SHARED, v->mem, 0);
    if (v->px == MAP_FAILED) {
        v->px = NULL;
        return v;
    }
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, s) < 0 || pipe2(p, O_CLOEXEC) < 0) return v;
    v->pid = fork();
    if (v->pid == 0) become(v->path, v->name, s[1], v->mem, p[1], colors, d->font);
    close(s[1]), close(p[1]);
    v->sock = s[0], v->sound_fd = p[0];
    if (v->pid < 0) {
        v->pid = 0;
        return v;
    }
    fcntl(v->sock, F_SETFL, O_NONBLOCK);
    v->state = V_READING;
    view_say(v, P_FIT, r->w, r->h, (int)(r->scale * 120 + .5));
    return v;
}

static void stop(struct view *v) {
    view_sound(v, false);
    if (v->pid > 0) {
        // bwrap; its box goes with it. Nobody waits for it here (peek.c ignores SIGCHLD): it may be stuck on a drive that's gone quiet.
        kill(v->pid, SIGKILL);
    }
    v->pid = 0;
    if (v->sock >= 0) close(v->sock);
    v->sock = -1;
    v->playing = false;
}
void view_close(struct view *v) {
    if (!v) return;
    stop(v);
    view_forget(v);
    own_free(&v->small);
    if (v->px) munmap(v->px, SLOT_BYTES * SLOTS);
    if (v->mem >= 0) close(v->mem);
    if (v->sound_fd >= 0) close(v->sound_fd);
    free(v->path);
    free(v);
}
// No more from this box. What it already showed stays up; with nothing shown, the card takes its place.
static void lost(struct view *v, const char *why) {
    stop(v);
    if (v->slot < 0) {
        v->state = V_CARD;
        v->nw = v->nh = 0;
        v->flags = 0;
        v->facts[0] = 0;
        if (why && !v->why[0]) snprintf(v->why, sizeof v->why, "%s", why);
    } else v->state = V_SHARP;
    v->flags &= ~(F_PLAYS | F_SOUND);
    v->fresh++;
}

void view_say(struct view *v, uint32_t type, int a, int b, int c) {
    if (v->sock < 0) return;
    struct msg m = {.type = type, .a = a, .b = b, .c = c};
    send(v->sock, &m, sizeof m, MSG_NOSIGNAL | MSG_DONTWAIT);
}

static int64_t wide(int32_t low, int32_t high) { return (int64_t)((uint64_t)(uint32_t)high << 32 | (uint32_t)low); }
// words from a box: printable, one line, whole characters
static void words(char *to, const struct msg *m) {
    char t[sizeof m->text];
    memcpy(t, m->text, sizeof t);
    t[sizeof t - 1] = 0;
    size_t o = 0;
    for (const unsigned char *p = (unsigned char *)t; *p;) {
        int n = *p < 0x80 ? 1 : *p >= 0xc2 && *p < 0xe0 ? 2 : *p >= 0xe0 && *p < 0xf0 ? 3 : *p >= 0xf0 && *p < 0xf5 ? 4 : 0;
        for (int i = 1; i < n; i++)
            if ((p[i] & 0xc0) != 0x80) n = 0;
        if (!n) {
            p++;
            continue;
        }
        if (n > 1 || (*p >= 32 && *p != 127)) memcpy(to + o, p, (size_t)n), o += (size_t)n;
        p += n;
    }
    to[o] = 0;
}

void view_hear(struct view *v, double now) {
    for (int turns = 0; v->sock >= 0 && turns < 64; turns++) {
        struct msg m;
        ssize_t n = recv(v->sock, &m, sizeof m, MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) break;
        if (n != sizeof m) {
            lost(v, "It can't be shown");
            return;
        }
        switch (m.type) {
        case B_STAT:
            v->kind = m.a;
            v->size = wide(m.b, m.c);
            v->mtime = wide(m.d, m.e);
            v->fresh++;
            break;
        case B_SIZE:
            if (m.a < 1 || m.b < 1 || m.a > MAX_W || m.b > MAX_H) return lost(v, "");
            v->nw = m.a, v->nh = m.b;
            v->flags = m.c;
            break;
        case B_FRAME:
            if (m.a < 0 || m.a >= SLOTS || m.b < 1 || m.c < 1 || m.b > MAX_W || m.c > MAX_H) return lost(v, "");
            if (v->slot >= 0 && v->slot != m.a) view_say(v, P_FREE, v->slot, 0, 0);
            v->slot = m.a, v->w = m.b, v->h = m.c;
            if (!v->nw || m.d) v->nw = v->w, v->nh = v->h;
            if (m.d) v->state = V_SHARP;
            else if (v->state == V_READING) v->state = V_ROUGH;
            v->fresh++;
            break;
        case B_FACTS: words(v->facts, &m), v->fresh++; break;
        case B_TITLE: words(v->title, &m), v->fresh++; break;
        case B_WHEN: v->when = wide(m.d, m.e), v->fresh++; break;
        case B_SCROLL: v->top = m.a, v->seen = m.b, v->total = m.c, v->fresh++; break;
        case B_TIME: v->pos = m.a, v->len = m.b, v->playing = m.c, v->pos_at = now; break;
        case B_FAIL:
            words(v->why, &m);
            return lost(v, NULL);
        }
    }
    if ((v->state == V_READING || v->state == V_ROUGH) && now - v->born > 15) lost(v, "It took too long");
}

// ------------------------------------------------------------------------------------------ the line of facts
static void amount(int64_t n, char *o, size_t z) {
    static const char *u[] = {"bytes", "KB", "MB", "GB", "TB", "PB"};
    double x = (double)n;
    int i = 0;
    while (x >= 999.5 && i < 5) x /= 1000, i++;
    if (n == 1) snprintf(o, z, "1 byte");
    else snprintf(o, z, i && x < 9.95 ? "%.1f %s" : "%.0f %s", x, u[i]);
}
static void day(int64_t t, bool utc, char *o, size_t z) {
    time_t now = time(NULL), w = (time_t)t;
    struct tm a, b;
    localtime_r(&now, &a);
    if (utc) gmtime_r(&w, &b);        // a camera's own clock, already the hour where it was
    else localtime_r(&w, &b);
    if (a.tm_year == b.tm_year && a.tm_yday == b.tm_yday) strftime(o, z, "today %-I:%M %p", &b);
    else if (a.tm_year == b.tm_year && a.tm_yday == b.tm_yday + 1) strftime(o, z, "yesterday", &b);
    else if (a.tm_year == b.tm_year) strftime(o, z, "%B %-d", &b);
    else strftime(o, z, "%B %-d, %Y", &b);
}
void view_line(const struct view *v, char *out, size_t n) {
    char s[32] = "", t[64] = "";
    if (v->kind == 1) amount(v->size, s, sizeof s);
    if (v->when > 0) day(v->when, true, t, sizeof t);
    else if (v->mtime > 0) day(v->mtime, false, t, sizeof t);
    const char *p[] = {v->facts, s, t};
    size_t o = 0;
    out[0] = 0;
    for (int i = 0; i < 3; i++)
        if (p[i][0] && o < n) o += (size_t)snprintf(out + o, n - o, "%s%s", o ? " · " : "", p[i]);
}
