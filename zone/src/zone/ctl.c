// ctl.c - control-socket clients: status, now, inhibit, reload, dismiss.
// SPDX-License-Identifier: MIT
#include "zone.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

// One request = one connection: "cmd\n" in ONE send (the watcher answers as soon as it has the line; two writes
// let it answer and hang up between them, and the second write died of SIGPIPE: "isn't running" while it was),
// then read until it hangs up. Returns 0, -1 = no watcher (no socket / nobody listening), -2 = other error.
static int request(const char *cmd, char *reply, size_t n) {
    char line[300];
    reply[0] = 0;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (!zone_ctl_address(&a, bro_runtime_dir())) {
        fprintf(stderr, "zone: control socket: %s\n", strerror(ENAMETOOLONG));
        return -2;
    }
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -2;
    if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0) {
        int e = errno;
        close(fd);
        if (e == ENOENT || e == ECONNREFUSED) return -1;
        fprintf(stderr, "zone: control socket %s: %s\n", a.sun_path, strerror(e));
        return -2;
    }
    int len = snprintf(line, sizeof line, "%s\n", cmd);
    for (int off = 0; off < len;) {
        ssize_t w = send(fd, line + off, (size_t)(len - off), MSG_NOSIGNAL);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) {
            fprintf(stderr, "zone: control socket %s: %s\n", a.sun_path, strerror(errno));
            close(fd);
            return -2;
        }
        off += (int)w;
    }
    size_t got = 0;
    struct pollfd pf = {.fd = fd, .events = POLLIN};
    while (got < n - 1) {
        int r = poll(&pf, 1, 2000);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        ssize_t rd = read(fd, reply + got, n - 1 - got);
        if (rd < 0 && errno == EINTR) continue;
        if (rd <= 0) break;
        got += (size_t)rd;
    }
    reply[got] = 0;
    close(fd);
    return 0;
}

int zone_ctl_main(int argc, char **argv) {
    const char *cmd = argv[1];
    char line[256], reply[4096];
    if (!strcmp(cmd, "inhibit")) snprintf(line, sizeof line, "inhibit %s", argc > 2 ? argv[2] : "toggle");
    else snprintf(line, sizeof line, "%s", cmd);
    int rc = -1;
    for (int attempt = 0; attempt < 3; attempt++) {   // an empty answer (watcher mid-transition): ask again
        rc = request(line, reply, sizeof reply);
        if (rc < 0 || reply[0]) break;
        usleep(100000);
    }
    if (rc == -2) {   // there is a watcher (or something) but we could not talk to it: say so, not "not running"
        if (!strcmp(cmd, "status")) printf("{\"state\":\"unreachable\"}\n");
        return 2;
    }
    if (rc == 0 && !reply[0]) {
        fprintf(stderr, "zone: the idle watcher did not answer (busy?)\n");
        if (!strcmp(cmd, "status")) printf("{\"state\":\"no-answer\"}\n");
        return 2;
    }
    if (rc < 0) {
        if (!strcmp(cmd, "now")) {
            // no watcher: run the saver ourselves (it locks at the end like always)
            char *av[] = {argv[0], "saver", "--manual", NULL};
            extern int zone_saver_main(int, char **);
            return zone_saver_main(3, av);
        }
        if (!strcmp(cmd, "status")) {
            printf("{\"state\":\"no-watcher\"}\n");
            return 1;
        }
        fprintf(stderr, "zone: the idle watcher is not running (systemctl --user start hyprbro-zone)\n");
        return 1;
    }
    fputs(reply, stdout);
    if (!strcmp(reply, "inhibit declined\n")) return 1;
    return strncmp(reply, "unknown", 7) ? 0 : 64;
}
