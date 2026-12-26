#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The menu in Studio's page can never act: with peace_show_only set, no pick reaches a command, the compositor or logind.
# The same calls without it do run the stub, so a silent trap means something.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d "${TMPDIR:-/tmp}/peace-shown.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
make -s -C "$here" BUILD="$t/build" "$t/build/hyprbro-peace" > "$t/make.log" 2>&1 || { tail -20 "$t/make.log"; exit 1; }
cat > "$t/shown.c" <<'C'
#include "peace.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int peace_lock_fd = -1;   // ui.c has it
int main(int argc, char **argv) {
    peace_show_only = !strcmp(argv[1], "shown");
    struct items I;
    items_init(&I);
    items_detect(&I);
    int ran = 0, fd = -1;
    for (int k = 0; k < A_N; k++) {
        I.it[k].available = true;
        I.it[k].disabled = false;
        if (peace_run_action(&I.it[k], true) == 0) ran++;
    }
    if (peace_show_only) {   // these have no stub: only the shown menu may call them here
        unsetenv("PEACEOUT_TEST");
        for (int k = 0; k < A_N; k++) ran += peace_run_action(&I.it[k], true) == 0;
        peace_lock_now();
        peace_freeze(true);
        ran += hypr_close_all() > 0;
        ran += watchdog_start(&I.it[A_SHUTDOWN], 0, &fd) > 0;
    }
    printf("%d\n", ran);
    if (!strcmp(argv[1], "leave")) {   // what the next sign-in reads
        unsetenv("PEACEOUT_TEST");
        peace_start_fresh(true);
        peace_freeze(true);
    }
    return 0;
}
C
flags=$(pkg-config --cflags --libs wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo libsystemd json-c libpng libturbojpeg)
# shellcheck disable=SC2086
cc -std=gnu11 -I"$here/src" -I"$here/../zone/src/common" -I"$t/build/proto" -o "$t/shown" "$t/shown.c" "$t/build/peace/act.o" \
    "$t"/build/common/*.o "$t"/build/proto/*.o $flags -lm
mkdir -p "$t/bin" "$t/run/hypr/bench"
for c in systemctl loginctl pkexec bro stub; do
    printf '#!/bin/sh\necho "%s $*" >> "%s/log"\n' "$c" "$t" > "$t/bin/$c"
    chmod +x "$t/bin/$c"
done
run() {
    : > "$t/log"
    env PATH="$t/bin:$PATH" PEACEOUT_TEST=1 PEACEOUT_ACTION_STUB="$t/bin/stub" PEACEOUT_TEST_WINDOWS=auto-windows \
        HYPRBRO_STATE="$t/state" XDG_RUNTIME_DIR="$t/run" HYPRLAND_INSTANCE_SIGNATURE=bench DBUS_SYSTEM_BUS_ADDRESS="unix:path=$t/none" "$t/shown" "$1"
}
[ "$(run real)" = 9 ] && [ "$(grep -c '^stub' "$t/log")" = 9 ] || { echo "FAIL the control did not run its nine actions"; cat "$t/log"; exit 1; }
[ "$(run shown)" = 0 ] && [ ! -s "$t/log" ] && [ ! -e "$t/run/hypr/bench/.bros-frozen" ] || { echo "FAIL the shown menu reached the machine:"; cat "$t/log"; exit 1; }
echo "ok the menu in Studio never acts"
[ ! -e "$t/state/reopen" ] || { echo "FAIL the shown menu left a mark for the next sign-in"; exit 1; }
run leave >/dev/null
[ -e "$t/state/reopen/left" ] && [ -e "$t/state/reopen/skip" ] && [ -e "$t/run/hypr/bench/.bros-frozen" ] ||
    { echo "FAIL leaving did not say so"; exit 1; }
echo "ok leaving on purpose leaves its mark"
