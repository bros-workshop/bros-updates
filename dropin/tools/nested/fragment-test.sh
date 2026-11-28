#!/usr/bin/env bash
# fragment-test.sh FRAGMENT OUT — start a nested Hyprland whose config is tools/nested/nested.lua plus the
# dropin fragment (as core's loader would include it), grab the headless output DROPIN while the entrance
# runs, and report whether the overlay mapped and exited by itself. Talks only to the instance it started.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
frag=$(readlink -f "$1") out=$2
mkdir -p "$out"
# canary (CHARTER incident 2026-11-25): report anything the run changes in the real ~/.config
touch "$out/.canary"
canary() { local c; c=$(find "${XDG_CONFIG_HOME:-$HOME/.config}" -newer "$out/.canary" -type f -not -path "*/t3code*" 2>/dev/null | head -5)
           [ -z "$c" ] || { echo "WARNING: files in ~/.config changed during this test (another process, or this test):"; echo "$c"; }; }
cfg="$out/nested-with-fragment.lua"
{ cat "$here/nested.lua"; printf '\ndofile([[%s]])\n' "$frag"; } > "$cfg"
before=$(hyprctl instances -j | jq -r '.[].instance' | tr '\n' ' ')
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$cfg" >"$out/hyprland.stdout" 2>&1 &
npid=$!
sig="" sock=""
for _ in $(seq 100); do
    read -r sig sock < <(hyprctl instances -j 2>/dev/null | jq -r --argjson p $npid --arg b "$before" \
        '.[] | .instance as $i | select(.pid == $p and (($b | split(" ")) | index($i) | not)) | "\($i) \(.wl_socket)"') || true
    [ -n "$sig" ] && break; sleep 0.05
done
[ -n "$sig" ] || { echo "nested instance not found"; kill $npid; exit 1; }
t0=$(date +%s%3N)
hc() { hyprctl -i "$sig" "$@"; }
trap 'hc dispatch "hl.dsp.exit()" >/dev/null 2>&1; sleep 1; kill $npid 2>/dev/null' EXIT
hc output create headless DROPIN >/dev/null 2>&1
seen=0 gone_at="" gp=()
for i in $(seq 0 40); do
    now=$(( $(date +%s%3N) - t0 ))
    if hc layers -j 2>/dev/null | grep -q '"namespace": "hyprbro-entrance"'; then
        seen=$((seen + 1)); [ $((i % 4)) = 0 ] && WAYLAND_DISPLAY="$sock" grim -o DROPIN "$out/$(printf '%05d' $now)ms.png" 2>/dev/null & gp+=($!)
    elif [ $seen -gt 0 ] && [ -z "$gone_at" ]; then gone_at=$now; WAYLAND_DISPLAY="$sock" grim -o DROPIN "$out/$(printf '%05d' $now)ms-after.png" 2>/dev/null; fi
    sleep 0.2
done
for p in "${gp[@]}"; do wait "$p" 2>/dev/null; done
grep -i -E 'error|lua' "$out/hyprland.stdout" | grep -v -i 'start-hyprland' | head -5
echo "overlay seen in $seen polls; gone at ${gone_at:-never} ms after start"
[ $seen -gt 0 ] && [ -n "$gone_at" ]
canary
