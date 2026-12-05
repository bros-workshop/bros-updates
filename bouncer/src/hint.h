// hint.h - logind's LockedHint, delivered even when we exit right after saying it.
// logind works out who sent SetLockedHint ("our session", and our user) by asking the bus about the sender
// when it gets to the message. A locker that unlocks without a reveal (Locked In, animations off) exits
// within milliseconds, the question fails, and the session stays marked locked: Boombox then stays silent
// until some later unlock. So the call is tracked, and we do not leave before logind has answered.
// SPDX-License-Identifier: MIT
#ifndef BOUNCER_HINT_H
#define BOUNCER_HINT_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <systemd/sd-bus.h>
#include <time.h>

struct locked_hint {
    sd_bus_slot *slot;
    bool pending;
    char error[160];  // why the last call failed; empty when it did not
};

static int locked_hint_answered(sd_bus_message *m, void *data, sd_bus_error *ret_error) {
    (void)ret_error;
    struct locked_hint *h = data;
    h->pending = false;
    const sd_bus_error *e = sd_bus_message_get_error(m);
    h->error[0] = 0;
    if (e) strncat(h->error, e->message ? e->message : e->name, sizeof h->error - 1);
    return 0;
}

// Never blocks. A newer value replaces the wait for an older one.
static inline int locked_hint_send(struct locked_hint *h, sd_bus *bus, bool locked) {
    h->slot = sd_bus_slot_unref(h->slot);
    int r = sd_bus_call_method_async(bus, &h->slot, "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                                     "org.freedesktop.login1.Session", "SetLockedHint", locked_hint_answered, h, "b",
                                     (int)locked);
    h->pending = r >= 0;
    if (r >= 0) sd_bus_flush(bus);
    return r;
}

// Before leaving: wait, at most `patience_us`, for logind's answer. True when nothing is left unanswered.
static inline bool locked_hint_settle(struct locked_hint *h, sd_bus *bus, uint64_t patience_us) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t deadline = (uint64_t)ts.tv_sec * 1000000 + (uint64_t)ts.tv_nsec / 1000 + patience_us;
    while (h->pending) {
        int r = sd_bus_process(bus, NULL);
        if (r < 0) break;
        if (r > 0) continue;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        uint64_t now = (uint64_t)ts.tv_sec * 1000000 + (uint64_t)ts.tv_nsec / 1000;
        if (now >= deadline || sd_bus_wait(bus, deadline - now) < 0) break;
    }
    h->slot = sd_bus_slot_unref(h->slot);
    return !h->pending;
}

#endif
