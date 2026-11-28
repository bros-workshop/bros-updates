#!/usr/bin/env bash
# run.sh OUTDIR "SHOT_TIMES" CMD... — start a nested Hyprland (tools/nested/nested.lua), create the headless
# output DROPIN (1920x1080), run CMD with WAYLAND_DISPLAY pointing at the nested instance, grab DROPIN with
# grim at each time in SHOT_TIMES (seconds after CMD starts, e.g. "0.1 0.5 1 2"), then tear everything down.
# Talks only to the instance it started (hyprctl -i <sig>); never touches the live session.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
out=$1 times=$2; shift 2
mkdir -p "$out"
# canary (CHARTER incident 2026-11-25): report anything the run changes in the real ~/.config
touch "$out/.canary"
canary() { local c; c=$(find "${XDG_CONFIG_HOME:-$HOME/.config}" -newer "$out/.canary" -type f -not -path "*/t3code*" 2>/dev/null | head -5)
           [ -z "$c" ] || { echo "WARNING: files in ~/.config changed during this test (another process, or this test):"; echo "$c"; }; }
before=$(hyprctl instances -j | jq -r '.[].instance' | tr '\n' ' ')
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$here/${NESTED_CFG:-nested.lua}" >"$out/hyprland.stdout" 2>&1 &
npid=$!
sig="" sock=""
for _ in $(seq 100); do
    read -r sig sock < <(hyprctl instances -j 2>/dev/null | jq -r --argjson p $npid --arg b "$before" \
        '.[] | .instance as $i | select(.pid == $p and (($b | split(" ")) | index($i) | not)) | "\($i) \(.wl_socket)"') || true
    [ -n "$sig" ] && [ -n "$sock" ] && break
    kill -0 $npid 2>/dev/null || { echo "nested Hyprland died"; tail "$out/hyprland.stdout"; exit 1; }
    sleep 0.1
done
[ -n "$sig" ] || { echo "nested instance not found"; kill $npid; exit 1; }
hc() { hyprctl -i "$sig" "$@"; }
cleanup() {
    [ -n "${cpid:-}" ] && kill "$cpid" 2>/dev/null
    hc dispatch 'hl.dsp.exit()' >/dev/null 2>&1
    for _ in $(seq 30); do kill -0 $npid 2>/dev/null || break; sleep 0.1; done
    kill $npid 2>/dev/null; sleep 0.5; kill -9 $npid 2>/dev/null
    return 0
}
trap cleanup EXIT
for _ in $(seq 50); do hc monitors 2>/dev/null | grep -q '^Monitor' && break; sleep 0.1; done
hc output create headless DROPIN >/dev/null
for _ in $(seq 50); do hc monitors 2>/dev/null | grep -q '^Monitor DROPIN' && break; sleep 0.1; done
hc dispatch 'hl.dsp.focus({ monitor = "DROPIN" })' >/dev/null
sleep 0.3
env -u DISPLAY WAYLAND_DISPLAY="$sock" HYPRLAND_INSTANCE_SIGNATURE="$sig" QT_QPA_PLATFORM=wayland "$@" >"$out/client.log" 2>&1 &
cpid=$!
t0=$(date +%s%3N)
# optional timed input, e.g. RUN_ACTIONS="1.5:type:hunter2 2.4:key:BackSpace" — sent with bouncer's test-only
# virtual keyboard (it refuses to run unless pointed at an explicit nested WAYLAND_DISPLAY)
vin=${VINPUT:-$(dirname "$(dirname "$(dirname "$here")")")/bouncer/build/test/vinput}
if [ -n "${RUN_ACTIONS:-}" ] && [ -x "$vin" ]; then
    ( for a in $RUN_ACTIONS; do
          at=${a%%:*}; act=${a#*:}
          target=$(awk -v t="$at" 'BEGIN { printf "%d", t * 1000 }')
          while (( $(date +%s%3N) - t0 < target )); do sleep 0.01; done
          WAYLAND_DISPLAY="$sock" BOUNCER_TEST_ALLOW=1 "$vin" "$act" >>"$out/vinput.log" 2>&1
      done ) &
fi
i=0
for t in $times; do
    target=$(awk -v t="$t" 'BEGIN { printf "%d", t * 1000 }')
    while (( $(date +%s%3N) - t0 < target )); do sleep 0.01; done
    WAYLAND_DISPLAY="$sock" grim -o DROPIN "$out/$(printf '%02d' $i)-${t}s.png" 2>>"$out/grim.err" &
    i=$((i + 1))
done
# shellcheck disable=SC2046  # a list of pids
wait $(jobs -p | grep -v "^$cpid$" | grep -v "^$npid$") 2>/dev/null
sleep 0.3
echo "shots: $(ls "$out"/*.png 2>/dev/null | wc -l)"
canary
