#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# wait-quiet.sh [SECONDS] - block until keyboard (IRQ i8042) and touchpad/USB-HID interrupt counters have not
# moved for SECONDS (default 300) and the live session shows no fullscreen window. Read-only: /proc/interrupts
# and `hyprctl clients -j`. Used before opening a nested test compositor so it never pops up during an active session.
need=${1:-300}
irqs() { awk '/i8042|i2c_designw|i2c-hid|hid/{s=0; for(i=2;i<=NF;i++) if ($i ~ /^[0-9]+$/) s+=$i; else break; printf "%s:%s ", $1, s}' /proc/interrupts; }
last=$(irqs); quiet=0
while :; do
    sleep 15
    now=$(irqs)
    fs=$(hyprctl clients -j 2>/dev/null | python3 -I -c 'import json,sys; print(sum(1 for c in json.load(sys.stdin) if c.get("fullscreen",0) not in (0,False)))' 2>/dev/null || echo 0)
    if [ "$now" = "$last" ] && [ "$fs" = 0 ]; then quiet=$((quiet + 15)); else quiet=0; fi
    last=$now
    [ "$quiet" -ge "$need" ] && { echo "quiet for ${quiet}s at $(date +%T)"; exit 0; }
done
