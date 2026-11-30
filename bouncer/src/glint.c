// glint.c - arrival parsing and timing for the opt-in lock-screen glint (see glint.h for the privacy contract).
// SPDX-License-Identifier: MIT
#include "glint.h"

#include <string.h>
#include <systemd/sd-bus.h>

// Notify(s app_name, u replaces_id, s app_icon, s summary, s body, as actions, a{sv} hints, i expire_timeout)
bool arrival_parse(sd_bus_message *m, uint32_t *replaces, int *urgency) {
    *replaces = 0;
    *urgency = URG_NORMAL;
    if (!m || !sd_bus_message_is_method_call(m, "org.freedesktop.Notifications", "Notify")) return false;
    if (sd_bus_message_rewind(m, true) < 0) return false;
    // app_name: skipped by type, never read out
    if (sd_bus_message_skip(m, "s") < 0 || sd_bus_message_read_basic(m, 'u', replaces) < 0) return false;
    // app_icon, summary, body, actions: skipped by type
    if (sd_bus_message_skip(m, "sssas") < 0) return true;   // a short call still counts (as before); urgency normal
    if (sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) return true;
    for (int guard = 0; guard < 256; guard++) {
        int r = sd_bus_message_enter_container(m, 'e', "sv");
        if (r <= 0) break;
        const char *key = NULL;   // a hint NAME (metadata such as "urgency"), compared, never kept
        if (sd_bus_message_read_basic(m, 's', &key) < 0) break;
        bool want = key && !strcmp(key, "urgency");
        if (want && sd_bus_message_enter_container(m, 'v', "y") > 0) {
            uint8_t b = 0;
            if (sd_bus_message_read_basic(m, 'y', &b) >= 0) *urgency = b == 0 ? URG_LOW : b == 2 ? URG_CRITICAL : URG_NORMAL;
            sd_bus_message_exit_container(m);
        } else if (sd_bus_message_skip(m, "v") < 0) break;   // any other value (or a non-byte urgency): skipped
        if (sd_bus_message_exit_container(m) < 0) break;
    }
    return true;
}

bool glint_arrive(struct glint *g, enum notify_glint mode, int urgency, double now) {
    if (mode == NG_OFF) return false;
    bool changed = false;
    g->last_urgency = urgency;
    if (mode == NG_URGENT && urgency == URG_CRITICAL && !g->urgent) g->urgent = changed = true;
    if (!g->seen) g->seen = changed = true;
    // one light per GLINT_GAP: a burst rides the one already running
    if (g->t0 <= 0 || now - g->t0 >= GLINT_GAP - 1e-9 || now < g->t0) {
        g->t0 = now > 0 ? now : 1e-6;
        g->closed = false;
        g->glints++;
    }
    return changed;
}

bool glint_running(const struct glint *g, double now) { return g->t0 > 0 && now >= g->t0 && now - g->t0 < GLINT_LEN; }

float glint_progress(const struct glint *g, double now) {
    if (!glint_running(g, now)) return -1.f;
    return (float)((now - g->t0) / GLINT_LEN);
}

double glint_wake(struct glint *g, double now) {
    if (g->t0 <= 0 || g->closed) return -1;
    double rem = g->t0 + GLINT_LEN - now;
    if (rem > 0) return rem;
    g->closed = true;
    return 0;
}
