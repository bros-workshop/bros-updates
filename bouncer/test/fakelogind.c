// test/fakelogind.c - TEST TOOL: a tiny stand-in for org.freedesktop.login1 on a PRIVATE bus, to test
// `bouncer watch` (sleep-delay inhibitor, PrepareForSleep ordering, Session.Lock) without touching logind.
//   fakelogind BUS_ADDRESS      then commands on stdin, one per line:
//     sleep   emit PrepareForSleep(true), report how long until the watcher released its delay inhibitor
//     wake    emit PrepareForSleep(false) (the watcher takes a new inhibitor)
//     lock    emit Session.Lock on the fake session
//     state   print the number of inhibitors held
// Output lines: "ready", "inhibit <who>", "released <ms>", "timeout", ...
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <systemd/sd-bus.h>
#include <time.h>
#include <unistd.h>

#define SESSION_PATH "/org/freedesktop/login1/session/_3142"
static int inhib_rd[8];
static int ninhib;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static int m_inhibit(sd_bus_message *m, void *u, sd_bus_error *e) {
    const char *what, *who, *why, *mode;
    if (sd_bus_message_read(m, "ssss", &what, &who, &why, &mode) < 0) return -EINVAL;
    int p[2];
    if (pipe2(p, O_CLOEXEC) < 0 || ninhib >= 8) return -ENOMEM;
    fcntl(p[0], F_SETFL, O_NONBLOCK);
    inhib_rd[ninhib++] = p[0];
    printf("inhibit %s %s %s\n", what, mode, who);
    fflush(stdout);
    int r = sd_bus_reply_method_return(m, "h", p[1]);
    close(p[1]);  // the watcher holds the only write end now: EOF on p[0] == released
    return r;
}

static int m_get_session(sd_bus_message *m, void *u, sd_bus_error *e) {
    return sd_bus_reply_method_return(m, "o", SESSION_PATH);
}

static const sd_bus_vtable manager_vt[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_METHOD("Inhibit", "ssss", "h", m_inhibit, 0),
    SD_BUS_METHOD("GetSession", "s", "o", m_get_session, 0),
    SD_BUS_SIGNAL("PrepareForSleep", "b", 0),
    SD_BUS_VTABLE_END};
static const sd_bus_vtable session_vt[] = {
    SD_BUS_VTABLE_START(0), SD_BUS_SIGNAL("Lock", "", 0), SD_BUS_SIGNAL("Unlock", "", 0), SD_BUS_VTABLE_END};

static void pump(sd_bus *b, int ms) {
    double end = now_ms() + ms;
    while (now_ms() < end) {
        while (sd_bus_process(b, NULL) > 0) {}
        sd_bus_wait(b, 10000);
    }
}

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    sd_bus *b = NULL;
    if (sd_bus_new(&b) < 0 || sd_bus_set_address(b, argv[1]) < 0 || sd_bus_set_bus_client(b, 1) < 0 || sd_bus_start(b) < 0) {
        fprintf(stderr, "fakelogind: cannot connect to %s\n", argv[1]);
        return 1;
    }
    sd_bus_add_object_vtable(b, NULL, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", manager_vt, NULL);
    sd_bus_add_object_vtable(b, NULL, SESSION_PATH, "org.freedesktop.login1.Session", session_vt, NULL);
    if (sd_bus_request_name(b, "org.freedesktop.login1", 0) < 0) {
        fprintf(stderr, "fakelogind: name taken\n");
        return 1;
    }
    printf("ready\n");
    fflush(stdout);
    char line[64];
    struct pollfd in = {0, POLLIN, 0};
    for (;;) {
        pump(b, 20);
        if (poll(&in, 1, 0) <= 0) continue;
        if (!fgets(line, sizeof line, stdin)) break;
        line[strcspn(line, "\n")] = 0;
        if (!strcmp(line, "sleep")) {
            if (!ninhib) {
                printf("no-inhibitor\n");
                fflush(stdout);
            }
            double t0 = now_ms();
            sd_bus_emit_signal(b, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", "b", 1);
            sd_bus_flush(b);
            bool released = !ninhib;
            while (!released && now_ms() - t0 < 5000) {  // logind's default InhibitDelayMaxSec
                pump(b, 10);
                char c;
                ssize_t r = read(inhib_rd[ninhib - 1], &c, 1);
                if (r == 0) released = true;
                else if (r < 0 && errno != EAGAIN) released = true;
            }
            if (released && ninhib) {
                close(inhib_rd[--ninhib]);
                printf("released %.0f\n", now_ms() - t0);
            } else printf("timeout\n");
            fflush(stdout);
        } else if (!strcmp(line, "wake")) {
            sd_bus_emit_signal(b, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", "b", 0);
            sd_bus_flush(b);
            printf("woke\n");
            fflush(stdout);
        } else if (!strcmp(line, "lock")) {
            sd_bus_emit_signal(b, SESSION_PATH, "org.freedesktop.login1.Session", "Lock", "");
            sd_bus_flush(b);
            printf("lock-signaled\n");
            fflush(stdout);
        } else if (!strcmp(line, "state")) {
            printf("inhibitors %d\n", ninhib);
            fflush(stdout);
        } else if (!strcmp(line, "quit")) break;
    }
    return 0;
}
