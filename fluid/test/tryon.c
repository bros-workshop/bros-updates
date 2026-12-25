// The try-on door of cursor-fluid without its drawing: fluid/effects/tryon.h in the same loop, writing down which
// settings it would draw with. test_tryon.py starts it. argv: the file to write.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "../effects/tryon.h"

// What `bro mouse` looks for in a running build before it asks it to read its settings again.
__attribute__((used)) static const char reads_again[] = "cursor-fluid: config reloaded";
static volatile sig_atomic_t hup = 1;
static void on_hup(int s) { (void)s; hup = 1; }

static void draw(const char *out) {
    static const char *const names[3] = {"config", "config.look", "config.effect"};
    char path[700], next[700];
    snprintf(next, sizeof next, "%s.next", out);
    FILE *to = fopen(next, "w");
    if (!to) exit(1);
    for (int i = 0; i < 3; i++) {
        snprintf(path, sizeof path, "%s/cursor-fluid/%s", getenv("XDG_CONFIG_HOME"), names[i]);
        FILE *f = tryon_open(i, path);
        for (int c; f && (c = fgetc(f)) != EOF;) fputc(c, to);
        if (f) fclose(f);
    }
    fclose(to);
    if (rename(next, out)) exit(1);
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    sigset_t held, open;
    sigemptyset(&held);
    sigaddset(&held, SIGHUP);
    sigprocmask(SIG_BLOCK, &held, &open);
    signal(SIGHUP, on_hup);
    tryon_listen();
    for (;;) {
        bool now = hup;
        hup = 0;
        if (tryon_due(now)) {
            draw(argv[1]);
            tryon_shown();
        }
        struct pollfd fds[2] = {{.fd = tryon.door, .events = POLLIN}, {.fd = tryon.hand, .events = POLLIN}};
        if (!tryon.fresh && ppoll(fds, 2, NULL, &open) > 0) tryon_tend(fds[0].revents, fds[1].revents);
    }
}
