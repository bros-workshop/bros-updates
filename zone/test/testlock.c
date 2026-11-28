// test/testlock.c - TEST TOOL: a minimal ext-session-lock client for NESTED tests (stands in for `bro lock`).
// Locks, shows a flat color on every output, unlocks on SIGUSR1 (or after --hold SECONDS), writes
// "locked"/"unlocked" lines to stdout. Refuses unless ZONE_TEST_LOCK_ALLOW=1, WAYLAND_DISPLAY is set, and the
// compositor at the other end of the socket is not one of ZONE_TEST_FORBID_PID (every Hyprland that is not
// the nested one: the live session must never be locked by a test).
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>

#include "ext-session-lock-v1-client-protocol.h"

static struct wl_compositor *comp;
static struct wl_shm *shm;
static struct ext_session_lock_manager_v1 *mgr;
static struct wl_output *outs[8];
static int nouts;
static volatile sig_atomic_t want_unlock;
static int locked, finished;
static uint32_t color = 0xff141822;

struct ls { struct wl_surface *s; struct ext_session_lock_surface_v1 *l; };
static struct ls lss[8];

static void reg(void *d, struct wl_registry *r, uint32_t n, const char *i, uint32_t v) {
    if (!strcmp(i, wl_compositor_interface.name)) comp = wl_registry_bind(r, n, &wl_compositor_interface, 4);
    else if (!strcmp(i, wl_shm_interface.name)) shm = wl_registry_bind(r, n, &wl_shm_interface, 1);
    else if (!strcmp(i, ext_session_lock_manager_v1_interface.name)) mgr = wl_registry_bind(r, n, &ext_session_lock_manager_v1_interface, 1);
    else if (!strcmp(i, wl_output_interface.name) && nouts < 8) outs[nouts++] = wl_registry_bind(r, n, &wl_output_interface, 1);
}
static void reg_rm(void *d, struct wl_registry *r, uint32_t n) {}
static const struct wl_registry_listener rl = {reg, reg_rm};

static void l_locked(void *d, struct ext_session_lock_v1 *l) {
    locked = 1;
    printf("locked\n");
    fflush(stdout);
}
static void l_finished(void *d, struct ext_session_lock_v1 *l) { finished = 1; }
static const struct ext_session_lock_v1_listener ll = {l_locked, l_finished};

static void s_configure(void *d, struct ext_session_lock_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    struct ls *x = d;
    ext_session_lock_surface_v1_ack_configure(l, serial);
    int stride = (int)w * 4;
    size_t size = (size_t)stride * h;
    int fd = memfd_create("testlock", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, (off_t)size) < 0) return;
    uint32_t *px = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    for (size_t i = 0; i < size / 4; i++) px[i] = color;
    // a white bar in the middle, so captures show the lock is ours
    for (uint32_t y = h / 2 - 4; y < h / 2 + 4; y++)
        for (uint32_t xx = w / 3; xx < 2 * w / 3; xx++) px[y * w + xx] = 0xffe8ecf4;
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)size);
    struct wl_buffer *b = wl_shm_pool_create_buffer(pool, 0, (int)w, (int)h, stride, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    munmap(px, size);
    close(fd);
    wl_surface_attach(x->s, b, 0, 0);
    wl_surface_damage_buffer(x->s, 0, 0, (int)w, (int)h);
    wl_surface_commit(x->s);
}
static const struct ext_session_lock_surface_v1_listener sl = {s_configure};

static void on_usr1(int s) { want_unlock = 1; }

int main(int argc, char **argv) {
    double hold = -1;
    for (int i = 1; i < argc; i++)
        if (!strcmp(argv[i], "--hold") && i + 1 < argc) hold = atof(argv[++i]);
        else if (!strcmp(argv[i], "--color") && i + 1 < argc) color = 0xff000000u | (uint32_t)strtoul(argv[++i], NULL, 16);
    if (!getenv("ZONE_TEST_LOCK_ALLOW") || !getenv("WAYLAND_DISPLAY")) {
        fprintf(stderr, "testlock: test tool; needs ZONE_TEST_LOCK_ALLOW=1 and an explicit (nested) WAYLAND_DISPLAY\n");
        return 64;
    }
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return 1;
    struct ucred cr;
    socklen_t crl = sizeof cr;
    if (getsockopt(wl_display_get_fd(dpy), SOL_SOCKET, SO_PEERCRED, &cr, &crl) == 0) {
        const char *forbid = getenv("ZONE_TEST_FORBID_PID");
        char buf[512];
        snprintf(buf, sizeof buf, "%s", forbid ? forbid : "");
        for (char *sv = NULL, *t = strtok_r(buf, ",", &sv); t; t = strtok_r(NULL, ",", &sv))
            if (atoi(t) == cr.pid) {
                fprintf(stderr, "testlock: REFUSING: the compositor (pid %d) is not the nested test instance\n", cr.pid);
                return 65;
            }
    } else {
        fprintf(stderr, "testlock: cannot identify the compositor: refusing\n");
        return 65;
    }
    struct wl_registry *r = wl_display_get_registry(dpy);
    wl_registry_add_listener(r, &rl, NULL);
    wl_display_roundtrip(dpy);
    if (!mgr || !comp || !shm) return 1;
    signal(SIGUSR1, on_usr1);
    struct ext_session_lock_v1 *lock = ext_session_lock_manager_v1_lock(mgr);
    ext_session_lock_v1_add_listener(lock, &ll, NULL);
    for (int i = 0; i < nouts; i++) {
        lss[i].s = wl_compositor_create_surface(comp);
        lss[i].l = ext_session_lock_v1_get_lock_surface(lock, lss[i].s, outs[i]);
        ext_session_lock_surface_v1_add_listener(lss[i].l, &sl, &lss[i]);
    }
    struct timespec t0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    while (!finished) {
        wl_display_flush(dpy);
        struct pollfd p = {.fd = wl_display_get_fd(dpy), .events = POLLIN};
        if (poll(&p, 1, 50) > 0) {
            if (wl_display_dispatch(dpy) < 0) break;
        } else
            wl_display_dispatch_pending(dpy);
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        double el = (t.tv_sec - t0.tv_sec) + (t.tv_nsec - t0.tv_nsec) / 1e9;
        if (want_unlock || (hold > 0 && el > hold)) {
            if (locked) {
                ext_session_lock_v1_unlock_and_destroy(lock);
                wl_display_roundtrip(dpy);
                printf("unlocked\n");
                fflush(stdout);
            }
            break;
        }
    }
    if (finished) {
        printf("finished (denied)\n");
        return 2;
    }
    wl_display_disconnect(dpy);
    return 0;
}
