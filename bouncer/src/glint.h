// glint.h - the opt-in arrival glint (bouncer.notify_glint): which Notify calls count as an arrival, how urgent
// they are, and when the light runs. Privacy contract: from a Notify call only `replaces_id` and the `urgency`
// hint byte are read. App name, icon, summary, body, actions and every other hint value are skipped by type
// (sd_bus_message_skip), never copied into a buffer, logged or handed to the UI.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "bouncer.h"

#define GLINT_LEN 0.6   // seconds the light runs (then the facet is static)
#define GLINT_GAP 0.6   // at most one glint per this many seconds: arrivals inside it coalesce

enum arrival_urgency { URG_LOW = 0, URG_NORMAL = 1, URG_CRITICAL = 2 };

struct glint {
    double t0;          // start of the latest glint (0: none yet)
    bool seen;          // an arrival was glinted: the settled facet shows
    bool urgent;        // a critical arrival (urgent mode): the Error facet stays until unlock
    bool closed;        // the frame after the light went out was requested
    int last_urgency;   // the urgency of the latest arrival (tests)
    unsigned glints;    // glints started (tests: coalescing)
};

typedef struct sd_bus_message sd_bus_message;
// A Notify method call: true when it reads as one (`replaces_id` sets *replaces, the urgency hint *urgency:
// low, normal or critical; missing or anything else is normal). Strings are skipped, never read out.
bool arrival_parse(sd_bus_message *m, uint32_t *replaces, int *urgency);
// A new arrival at `now`. Returns true when the static look changed (re-render the facet sprite).
bool glint_arrive(struct glint *g, enum notify_glint mode, int urgency, double now);
bool glint_running(const struct glint *g, double now);
// 0..1 through the light, or -1 when none runs
float glint_progress(const struct glint *g, double now);
// Seconds until the light goes out (a frame is wanted then), 0 when that frame is due now (it is marked as
// requested), -1 when nothing is pending.
double glint_wake(struct glint *g, double now);
