// desk.c - see desk.h. Small questions over the compositor's own sockets, each with a deadline.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "desk.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static int reach(const char *name) {
    const char *run = getenv("XDG_RUNTIME_DIR"), *me = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    struct sockaddr_un to = {.sun_family = AF_UNIX};
    if (!run || !me || !*me || strchr(me, '/')) return -1;
    if (snprintf(to.sun_path, sizeof to.sun_path, "%s/hypr/%s/%s", run, me, name) >= (int)sizeof to.sun_path) return -1;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct timeval patience = {.tv_usec = 250000};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof patience);
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &patience, sizeof patience);
    if (s >= 0 && connect(s, (struct sockaddr *)&to, sizeof to) == 0) return s;
    if (s >= 0) close(s);
    return -1;
}

static struct json_object *ask(const char *what) {
    static char text[1 << 18];
    size_t have = 0;
    ssize_t n = -1;
    int s = reach(".socket.sock");
    if (s < 0) return NULL;
    if (send(s, what, strlen(what), MSG_NOSIGNAL) == (ssize_t)strlen(what))
        while (have < sizeof text - 1 && (n = recv(s, text + have, sizeof text - 1 - have, 0)) > 0) have += n;
    close(s);
    text[have] = 0;
    return n < 0 || !have ? NULL : json_tokener_parse(text);  // an older desktop's "unknown request" is not JSON
}

static struct json_object *get(struct json_object *o, const char *key) {
    struct json_object *v = NULL;
    if (o && json_object_is_type(o, json_type_object)) json_object_object_get_ex(o, key, &v);
    return v;
}
static double number(struct json_object *o, const char *key) { return json_object_get_double(get(o, key)); }
static double item(struct json_object *o, const char *key, int i) {
    struct json_object *v = get(o, key);
    return v && json_object_is_type(v, json_type_array) ? json_object_get_double(json_object_array_get_idx(v, i)) : 0;
}

bool desk_window(struct window *w) {
    memset(w, 0, sizeof *w), w->scale = 1;
    struct json_object *o = ask("j/activewindow"), *screens;
    const char *at = json_object_get_string(get(o, "address")), *class = json_object_get_string(get(o, "class"));
    if (!o) return false;
    if (at) {
        snprintf(w->at, sizeof w->at, "%s", at), snprintf(w->class, sizeof w->class, "%s", class ? class : "");
        w->pid = json_object_get_int(get(o, "pid")), w->x11 = json_object_get_boolean(get(o, "xwayland"));
        w->x = item(o, "at", 0), w->y = item(o, "at", 1), w->w = item(o, "size", 0), w->h = item(o, "size", 1);
        int screen = json_object_get_int(get(o, "monitor"));
        if ((screens = ask("j/monitors")) && json_object_is_type(screens, json_type_array))
            for (size_t i = 0; i < json_object_array_length(screens); i++) {
                struct json_object *m = json_object_array_get_idx(screens, i);
                double scale = number(m, "scale"), a = number(m, "width"), b = number(m, "height");
                if (json_object_get_int(get(m, "id")) != screen || scale <= 0) continue;
                w->scale = scale;
                bool turned = json_object_get_int(get(m, "transform")) & 1;
                w->screen_w = (turned ? b : a) / scale, w->screen_h = (turned ? a : b) / scale;
                w->x -= number(m, "x"), w->y -= number(m, "y");
            }
        json_object_put(screens);
    }
    json_object_put(o);
    return true;
}

bool desk_locked(void) {
    struct json_object *o = ask("j/locked"), *v = get(o, "locked");
    bool locked = !v || json_object_get_boolean(v);
    json_object_put(o);
    return locked;
}

void desk_gone(void) { json_object_put(ask("/eval if BroSpeakEasyGone then BroSpeakEasyGone() end")); }

int desk_box(void) {
    struct json_object *o = ask("j/textinput"), *reports = get(o, "reports");
    int box = !reports || !json_object_get_boolean(reports) ? -1 : json_object_get_boolean(get(o, "enabled"));
    json_object_put(o);
    return box;
}

// Whoever keeps a terminal's master side open is a terminal. Editors keep theirs in a child, so look there too.
static bool master(int pid) {
    char path[64], to[64];
    snprintf(path, sizeof path, "/proc/%d/fd", pid);
    DIR *d = opendir(path);
    struct dirent *e;
    bool yes = false;
    while (d && !yes && (e = readdir(d))) {
        ssize_t n = readlinkat(dirfd(d), e->d_name, to, sizeof to - 1);
        if (n > 0) to[n] = 0, yes = !strcmp(to, "/dev/ptmx") || !strcmp(to, "/dev/pts/ptmx");
    }
    if (d) closedir(d);
    return yes;
}
static bool family(int pid, int depth, int *left) {
    if (pid <= 1 || --*left < 0) return false;
    if (master(pid)) return true;
    char path[64], text[4096];
    snprintf(path, sizeof path, "/proc/%d/task/%d/children", pid, pid);
    int fd = depth ? open(path, O_RDONLY | O_CLOEXEC) : -1;
    ssize_t n = fd < 0 ? 0 : read(fd, text, sizeof text - 1);
    if (fd >= 0) close(fd);
    text[n > 0 ? n : 0] = 0;
    for (char *at = text, *end; *at; at = end) {
        long child = strtol(at, &end, 10);
        if (end == at) break;
        if (family(child, depth - 1, left)) return true;
    }
    return false;
}
bool desk_terminal(const struct window *w) {
    int left = 160;
    return family(w->pid, 4, &left);
}

// They say when a box is in focus, but go silent on a password box, the same as with no box at all.
bool desk_silent(const struct window *w) {
    static const char *const say[] = {"firefox", "librewolf", "zen", "waterfox", "floorp", "thunderbird", "tor browser"};
    for (size_t i = 0; i < sizeof say / sizeof *say; i++)
        if (strcasestr(w->class, say[i])) return true;
    return false;
}

int desk_events(void) {
    int s = reach(".socket2.sock");
    if (s >= 0) fcntl(s, F_SETFL, O_NONBLOCK);
    return s;
}

void desk_watch(int events, const struct window *w, bool *moved) {
    static char text[8192];
    static size_t have;
    ssize_t n;
    while (events >= 0 && (n = read(events, text + have, sizeof text - 1 - have)) > 0) {
        have += n, text[have] = 0;
        char *at = text, *end;
        for (; (end = strchr(at, '\n')); at = end + 1) {
            *end = 0;
            // The event leaves out the 0x that the question's answer has.
            if (!strncmp(at, "activewindowv2>>", 16)) *moved = strcmp(at + 16, strncmp(w->at, "0x", 2) ? w->at : w->at + 2) != 0;
        }
        have = strlen(at), memmove(text, at, have + 1);
        if (have > sizeof text / 2) have = 0;
    }
}
