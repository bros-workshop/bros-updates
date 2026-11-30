// test/glint_privacy.c - the arrival glint never carries notification content (run by test/glint.sh under
// dbus-run-session, so the bus is private). Crafted Notify calls with secret app name, icon, summary, body,
// action and hint strings go through Bouncer's real monitor path (services_start -> open_monitor ->
// monitor_dispatch -> arrival_parse -> glint_arrive); then the whole locker state and the log are searched
// for the secret bytes. Also: urgency parsing (low / normal / critical / missing / garbage), replacements not
// counted, burst coalescing, urgent only in urgent mode, and nothing at all with the glint off.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "locker.h"
#include "services.h"

#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <systemd/sd-bus.h>

static int fails;
#define CHECK(c, ...) do { if (c) printf("PASS " __VA_ARGS__); else { printf("FAIL " __VA_ARGS__); fails++; } printf("\n"); } while (0)

// built at run time so the test's own messages and output never contain them whole
static char SEC_TITLE[32], SEC_BODY[32], SEC_APP[32], SEC_ICON[32], SEC_HINT[32];

enum hint { H_MISSING, H_LOW, H_NORMAL, H_CRITICAL, H_STR, H_BYTE7, H_U32, H_SHORT };

static int send_notify(sd_bus *b, uint32_t replaces, enum hint h) {
    sd_bus_message *m = NULL;
    int r = sd_bus_message_new_method_call(b, &m, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                           "org.freedesktop.Notifications", "Notify");
    if (r < 0) return r;
    sd_bus_message_set_expect_reply(m, 0);
    if (h == H_SHORT) {   // a malformed call: only the first two arguments
        r = sd_bus_message_append(m, "su", SEC_APP, replaces);
    } else {
        r = sd_bus_message_append(m, "susss", SEC_APP, replaces, SEC_ICON, SEC_TITLE, SEC_BODY);
        if (r >= 0) r = sd_bus_message_append(m, "as", 2, "default", SEC_TITLE);
        if (r >= 0) r = sd_bus_message_open_container(m, 'a', "{sv}");
        // a secret string hint before and after the urgency, so skipping has to work on both sides
        if (r >= 0) r = sd_bus_message_append(m, "{sv}", "x-secret", "s", SEC_HINT);
        if (r >= 0) {
            switch (h) {
            case H_LOW: r = sd_bus_message_append(m, "{sv}", "urgency", "y", (uint8_t)0); break;
            case H_NORMAL: r = sd_bus_message_append(m, "{sv}", "urgency", "y", (uint8_t)1); break;
            case H_CRITICAL: r = sd_bus_message_append(m, "{sv}", "urgency", "y", (uint8_t)2); break;
            case H_STR: r = sd_bus_message_append(m, "{sv}", "urgency", "s", "critical"); break;
            case H_BYTE7: r = sd_bus_message_append(m, "{sv}", "urgency", "y", (uint8_t)7); break;
            case H_U32: r = sd_bus_message_append(m, "{sv}", "urgency", "u", (uint32_t)2); break;
            default: break;
            }
        }
        if (r >= 0) r = sd_bus_message_append(m, "{sv}", "image-path", "s", SEC_ICON);
        if (r >= 0) r = sd_bus_message_close_container(m);
        if (r >= 0) r = sd_bus_message_append(m, "i", (int32_t)-1);
    }
    if (r >= 0) r = sd_bus_send(b, m, NULL);
    sd_bus_message_unref(m);
    if (r >= 0) r = sd_bus_flush(b);
    return r;
}

// pump the lock screen's services until the count reaches `want` (or 3 s pass)
static void pump(struct locker *L, sd_bus *snd, int want) {
    double end = now_s() + 3.0;
    while (L->ui.notif_count < want && now_s() < end) {
        struct pollfd pfd[8];
        int n = services_pollfds(L->svc, pfd, 8);
        poll(pfd, (nfds_t)n, 50);
        services_dispatch(L->svc);
        while (sd_bus_process(snd, NULL) > 0) {}   // drain anything for the sender (it never answers)
    }
}

static bool has_secret(const void *mem, size_t len) {
    return memmem(mem, len, "SECRET-", 7) != NULL;
}

static struct locker *new_locker(enum notify_glint mode) {
    struct locker *L = calloc(1, sizeof *L);
    config_defaults(&L->cfg);
    L->cfg.notifications = true;
    L->cfg.notify_glint = mode;
    L->cfg.media = false;
    L->cfg.battery = false;
    L->use_gl = true;
    wl_list_init(&L->outputs);
    L->svc = services_start(L);
    return L;
}

static void pure_tests(void) {
    struct glint g = {0};
    CHECK(!glint_arrive(&g, NG_OFF, URG_CRITICAL, 10.0) && g.glints == 0 && !g.seen && !g.urgent, "off: an arrival changes nothing");
    CHECK(glint_arrive(&g, NG_GLINT, URG_CRITICAL, 10.0) && g.glints == 1 && g.seen && !g.urgent, "glint: first arrival lights, no urgent facet");
    glint_arrive(&g, NG_GLINT, URG_NORMAL, 10.2);
    glint_arrive(&g, NG_GLINT, URG_NORMAL, 10.59);
    CHECK(g.glints == 1 && g.t0 == 10.0, "burst inside 600 ms coalesces into one glint");
    glint_arrive(&g, NG_GLINT, URG_NORMAL, 10.6);
    CHECK(g.glints == 2, "an arrival 600 ms later glints again");
    CHECK(glint_running(&g, 10.9) && !glint_running(&g, 11.21), "the light runs 600 ms, then the facet is static");
    CHECK(glint_progress(&g, 10.9) > 0.49f && glint_progress(&g, 10.9) < 0.51f && glint_progress(&g, 12) < 0, "progress");
    double w = glint_wake(&g, 11.0);
    CHECK(w > 0.19 && w < 0.21, "wake: one frame wanted when the light goes out");
    CHECK(glint_wake(&g, 11.3) == 0 && glint_wake(&g, 11.4) < 0, "wake: the off frame is requested once, then idle");
    struct glint u = {0};
    glint_arrive(&u, NG_URGENT, URG_NORMAL, 5.0);
    CHECK(!u.urgent, "urgent: a normal arrival adds no Error facet");
    glint_arrive(&u, NG_URGENT, URG_CRITICAL, 5.1);
    CHECK(u.urgent && u.glints == 1, "urgent: a coalesced critical arrival still raises the Error facet");
}

int main(void) {
    snprintf(SEC_TITLE, sizeof SEC_TITLE, "%s-%s", "SECRET", "TITLE-7Q");
    snprintf(SEC_BODY, sizeof SEC_BODY, "%s-%s", "SECRET", "BODY-7Q");
    snprintf(SEC_APP, sizeof SEC_APP, "%s-%s", "SECRET", "APP-7Q");
    snprintf(SEC_ICON, sizeof SEC_ICON, "%s-%s", "SECRET", "ICON-7Q");
    snprintf(SEC_HINT, sizeof SEC_HINT, "%s-%s", "SECRET", "HINT-7Q");
    log_verbose = true;   // every LOGD line is written too: the log is part of what is searched
    log_open("bouncer");
    pure_tests();

    sd_bus *snd = NULL;
    if (sd_bus_open_user(&snd) < 0) {
        printf("FAIL no private session bus (run under dbus-run-session)\n");
        return 1;
    }
    // own the name so every Notify is delivered (and seen by the monitor) rather than refused by the bus
    sd_bus_request_name(snd, "org.freedesktop.Notifications", 0);

    struct locker *L = new_locker(NG_URGENT);
    CHECK(L->svc != NULL, "services started with the glint on");
    static const struct { enum hint h; uint32_t replaces; int urg; const char *name; } cases[] = {
        {H_LOW, 0, URG_LOW, "low"}, {H_NORMAL, 0, URG_NORMAL, "normal"}, {H_MISSING, 0, URG_NORMAL, "missing"},
        {H_STR, 0, URG_NORMAL, "garbage: a string"}, {H_BYTE7, 0, URG_NORMAL, "garbage: byte 7"},
        {H_U32, 0, URG_NORMAL, "garbage: uint32 2"}, {H_SHORT, 0, URG_NORMAL, "malformed: two arguments"},
    };
    double t_first = now_s();
    int want = 0;
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        send_notify(snd, cases[i].replaces, cases[i].h);
        pump(L, snd, ++want);
        CHECK(L->ui.notif_count == want && L->ui.glint.last_urgency == cases[i].urg && !L->ui.glint.urgent,
              "urgency %s -> %d (count %d)", cases[i].name, L->ui.glint.last_urgency, L->ui.notif_count);
    }
    double burst = now_s() - t_first;
    if (burst < GLINT_GAP) CHECK(L->ui.glint.glints == 1, "a burst of %d arrivals in %.0f ms: one glint", want, burst * 1000);
    else printf("SKIP burst took %.0f ms (slow machine): coalescing covered by the pure test\n", burst * 1000);
    send_notify(snd, 41, H_CRITICAL);   // a replacement: not an arrival
    send_notify(snd, 0, H_CRITICAL);
    pump(L, snd, want + 1);
    CHECK(L->ui.notif_count == want + 1, "a replacement is not counted (count %d)", L->ui.notif_count);
    CHECK(L->ui.glint.urgent && L->ui.glint.last_urgency == URG_CRITICAL, "urgency critical -> the Error facet");
    CHECK(!has_secret(L, sizeof *L), "no secret bytes anywhere in the lock screen state (%zu bytes)", sizeof *L);

    struct locker *G = new_locker(NG_GLINT);
    send_notify(snd, 0, H_CRITICAL);
    pump(G, snd, 1);
    CHECK(G->ui.notif_count == 1 && G->ui.glint.seen && !G->ui.glint.urgent, "glint mode: a critical arrival glints, no Error facet");
    CHECK(!has_secret(G, sizeof *G), "no secret bytes in the glint-mode state");

    struct locker *O = new_locker(NG_OFF);
    send_notify(snd, 0, H_CRITICAL);
    pump(O, snd, 1);
    CHECK(O->ui.notif_count == 1 && !O->ui.glint.seen && O->ui.glint.glints == 0 && O->ui.glint.t0 == 0,
          "off (default): counted as before, no glint state at all");
    struct config dflt;
    config_defaults(&dflt);
    CHECK(dflt.notify_glint == NG_OFF, "config_defaults: notify_glint = off");

    services_stop(L->svc);
    services_stop(G->svc);
    services_stop(O->svc);
    free(L);
    free(G);
    free(O);
    sd_bus_flush_close_unref(snd);
    printf("%s (%d failed)\n", fails ? "FAILED" : "ok", fails);
    return fails ? 1 : 0;
}
