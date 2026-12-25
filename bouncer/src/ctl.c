// ctl.c - control socket $XDG_RUNTIME_DIR/hyprbro/bouncer.sock (directory 0700, peer uid checked).
// Commands: status, ping, sleep, resume, send <level>, held, calm. Nothing here can unlock the session.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

const char *ctl_socket_path(void) {
    static char p[PATH_MAX];
    if (!p[0]) snprintf(p, sizeof p, "%s/bouncer.sock", bro_runtime_dir());
    return p;
}

int ctl_listen(void) {
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    if (snprintf(sa.sun_path, sizeof sa.sun_path, "%s", ctl_socket_path()) >= (int)sizeof sa.sun_path) return -1;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return -1;
    unlink(sa.sun_path);  // single instance is guaranteed by the supervisor's flock
    mode_t old = umask(0077);
    int r = bind(fd, (struct sockaddr *)&sa, sizeof sa);
    umask(old);
    if (r < 0 || listen(fd, 4) < 0) {
        LOGW("control socket: %s", strerror(errno));
        close(fd);
        return -1;
    }
    return fd;
}

int ctl_request(const char *cmd, char *reply, size_t n, int timeout_ms) {
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    const char *path = ctl_socket_path();
    if (strlen(path) >= sizeof sa.sun_path) return -1;
    memcpy(sa.sun_path, path, strlen(path) + 1);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    if (connect(fd, (struct sockaddr *)&sa, sizeof sa) < 0) {
        close(fd);
        return -1;
    }
    // The locker replies after one read. Send the whole short command together.
    char line[64];
    int request_len = snprintf(line, sizeof line, "%s\n", cmd);
    if (request_len < 0 || (size_t)request_len >= sizeof line || send(fd, line, (size_t)request_len, MSG_NOSIGNAL) != request_len) {
        close(fd);
        return -1;
    }
    size_t len = 0;
    double deadline = now_s() + timeout_ms / 1000.0;
    while (len + 1 < n) {
        int left = (int)((deadline - now_s()) * 1000);
        if (left <= 0) break;
        struct pollfd p = {fd, POLLIN, 0};
        if (poll(&p, 1, left) <= 0) break;
        ssize_t r = read(fd, reply + len, n - 1 - len);
        if (r <= 0) break;
        len += (size_t)r;
        if (memchr(reply, '\n', len)) break;
    }
    close(fd);
    if (n) reply[len] = 0;
    char *nl = n ? strchr(reply, '\n') : NULL;
    if (nl) *nl = 0;
    return len > 0 ? 0 : -1;
}
