// hint.c - sends LockedHint false the way the locker does and exits at once (test/hint.py plays logind).
// SPDX-License-Identifier: MIT
#include "hint.h"

#include <stdio.h>
#include <stdlib.h>

int main(void) {
    sd_bus *bus = NULL;
    if (sd_bus_open_system(&bus) < 0) return 2;
    struct locked_hint hint = {0};
    if (locked_hint_send(&hint, bus, false) < 0) return 3;
    bool answered = locked_hint_settle(&hint, bus, 2000000);
    if (hint.error[0]) fprintf(stderr, "%s\n", hint.error);
    sd_bus_flush_close_unref(bus);
    return answered && !hint.error[0] ? 0 : 1;
}
