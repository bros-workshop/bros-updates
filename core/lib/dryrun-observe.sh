#!/usr/bin/env bash
# Read the desktop state before the install preview hides the caller's PIDs and sockets.
set -euo pipefail
out=${1:?observation directory}
root=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$out"
if command -v noctalia >/dev/null && timeout 3 noctalia msg status 2>/dev/null | jq -e 'type == "object"' >/dev/null; then
    touch "$out/noctalia-active"
fi
for unit in hyprbro-bouncer-watch.service hyprbro-sendd.service hyprbro-zone.service cursor-fluid.service; do
    for verb in is-enabled is-active; do
        if timeout 3 systemctl --user "$verb" --quiet "$unit" 2>/dev/null; then touch "$out/$verb.$unit"; fi
    done
done
if timeout 3 hyprctl monitors -j >"$out/monitors.tmp" 2>/dev/null && jq -e 'type == "array"' "$out/monitors.tmp" >/dev/null; then
    mv "$out/monitors.tmp" "$out/monitors.json"
fi
if [[ -x $root/send/bin/bro-sendd ]] &&
    HYPRBRO_ROOT="$root" timeout 8 "$root/send/bin/bro-sendd" --once >"$out/power.tmp" 2>/dev/null &&
    jq -e '.inputs | type == "object"' "$out/power.tmp" >/dev/null; then
    mv "$out/power.tmp" "$out/power.json"
fi
