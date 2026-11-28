#!/usr/bin/env bash
# arcade/test/nested.sh - the arcade windowed, in a HIDDEN nested Hyprland (docs/perf/lift-method.md §3):
# the nested compositor is spawned on special:arcadetest (silent, no focus) and renders a headless output
# ARC1 (1920x1080 @ 1.5). Everything inside runs from `env -i` with a sandbox HOME + XDG dirs; a canary
# reports any change under the real ~/.config / ~/.local/state/hyprbro. Captures go to $OUT.
#   test/nested.sh [OUT]          stills + clips + stats + the focus-pause check
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
bin="$here/build/hyprbro-arcade"
[ -x "$bin" ] || { echo "build first"; exit 1; }
OUT="${1:-$HOME/.cache/hyprbro/tmp/arcade/nested-$(date +%H%M%S)}"
SB="$OUT/home"
mkdir -p "$SB/.config" "$SB/.local/state" "$SB/.local/share" "$SB/.cache" "$OUT"
LIVE="${HYPRLAND_INSTANCE_SIGNATURE:?run from a Hyprland session}"
REALWL="${WAYLAND_DISPLAY:?}"
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*" | tee -a "$OUT/log.txt"; }
touch "$OUT/.canary"
if hyprctl -i "$LIVE" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then log "a game is running - not starting"; exit 3; fi

sbenv() { local wd=$1; shift
    env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" \
        XDG_STATE_HOME="$SB/.local/state" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH=/usr/bin:/bin LANG=C.UTF-8 \
        HYPRBRO_NO_LIVE=1 WAYLAND_DISPLAY="$wd" "$@"; }

before=$(hyprctl instances -j | python3 -I -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
CMD="env -i HOME=$SB XDG_CONFIG_HOME=$SB/.config XDG_DATA_HOME=$SB/.local/share XDG_CACHE_HOME=$SB/.cache XDG_STATE_HOME=$SB/.local/state XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR WAYLAND_DISPLAY=$REALWL PATH=/usr/bin:/bin HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 /usr/bin/Hyprland -c $here/test/nested.lua"
hyprctl --instance "$LIVE" eval "hl.exec_cmd('$CMD', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:arcadetest silent', size = { 640, 360 } })" >/dev/null
NSIG=""; NSOCK=""
for _ in $(seq 1 100); do
    sleep 0.1
    read -r NSIG NSOCK NPID < <(hyprctl instances -j | python3 -I -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['instance'] not in before: print(i['instance'], i['wl_socket'], i['pid']); break
else: print('')") || true
    [ -n "$NSIG" ] && break
done
[ -n "$NSIG" ] || { log "nested instance did not come up"; exit 1; }
nn() { hyprctl -i "$NSIG" "$@"; }
APID=""
cleanup() {
    [ -n "$APID" ] && kill "$APID" 2>/dev/null || true
    nn dispatch 'hl.dsp.exit()' >/dev/null 2>&1 || true
    sleep 1
    kill "$NPID" 2>/dev/null || true
    hits=$(find "$HOME/.config" "$HOME/.local/state/hyprbro" \( -path "$HOME/.config/T3*" -o -path "$HOME/.config/t3*" -o -path "$HOME/.config/pulse*" \) -prune -o -newer "$OUT/.canary" -print 2>/dev/null | head)
    if [ -n "$hits" ]; then log "canary: files under the real home changed (check they're not ours):"; echo "$hits" | tee -a "$OUT/log.txt"
    else log "canary: real ~/.config and ~/.local/state/hyprbro untouched"; fi
}
trap cleanup EXIT
log "nested up: sig=$NSIG socket=$NSOCK pid=$NPID (hidden on special:arcadetest)"
sleep 1
nn output create headless ARC1 >/dev/null
sleep 0.8
nn dispatch 'hl.dsp.focus({ monitor = "ARC1" })' >/dev/null

run_app() {   # name seconds args...
    local name=$1 secs=$2; shift 2
    sbenv "$NSOCK" ARCADE_STATS=1 "$@" >"$OUT/$name.stdout" 2>"$OUT/$name.stderr" &
    APID=$!
    sleep "$secs"
}
stop_app() { kill "$APID" 2>/dev/null || true; wait "$APID" 2>/dev/null || true; APID=""; sleep 0.5; }
clip() {      # name seconds
    sbenv "$NSOCK" timeout -s INT "$2" wf-recorder -y -o ARC1 -r 30 -c libx264 -x yuv420p -f "$OUT/$1.mkv" >/dev/null 2>&1 || true
}
cpu_ticks() { awk '{ print $14 + $15 }' "/proc/$1/stat"; }

gpu_busy_ns() {   # drm-engine-render of the app's DRM clients (ns), each client counted once (dup'ed fds share one)
    awk '/^drm-client-id:/ { id = $2 } /^drm-engine-render:/ { if (!(id in seen)) { seen[id] = 1; t += $2 } } END { print t + 0 }' \
        /proc/"$1"/fdinfo/* 2>/dev/null
}
gpu_window() {    # label: GPU busy ms per second over 5 s
    local a b; a=$(gpu_busy_ns "$APID"); sleep 5; b=$(gpu_busy_ns "$APID")
    log "$1: GPU busy $(( (b - a) / 5000000 )) ms/s (fdinfo drm-engine-render)"
}
if [ "${CONTENT:-0}" = 1 ]; then   # what Send would see: class, contentType, fullscreen, tearing (windowed + fullscreen)
    for args in "" "--fullscreen"; do
        # shellcheck disable=SC2086
        run_app content 3 "$bin" $args
        nn clients -j | python3 -I -c 'import json,sys
for c in json.load(sys.stdin): print("send-view", c["class"], "contentType=%s" % c.get("contentType"), "fullscreen=%s" % c.get("fullscreen"), "tearing=%s" % c.get("tearingHint"))' | tee -a "$OUT/log.txt"
        stop_app
    done
    exit 0
fi
if [ -n "${PROBE:-}" ]; then   # run a probe command inside the nested session, print its output
    # shellcheck disable=SC2086
    sbenv "$NSOCK" $PROBE 2>&1 | tee -a "$OUT/log.txt"
    nn clients -j | python3 -I -c 'import json,sys; [print("client", c["class"], c["floating"], c["size"]) for c in json.load(sys.stdin)]'
    exit 0
fi
if [ "${QUICK:-0}" = 1 ]; then
    run_app launcher 6 "$bin"
    gpu_window "launcher"
    stop_app
    run_app night 6 env ARCADE_DEMO=1 "$bin" night
    gpu_window "night"
    stop_app
    cat "$OUT"/launcher.stderr "$OUT"/night.stderr | tee -a "$OUT/log.txt"
    exit 0
fi

# 1. launcher, opened by the signature sentence (--greet), then the attract screen settles
run_app launcher 1.2 "$bin" --greet
sbenv "$NSOCK" grim -o ARC1 "$OUT/launcher-greet.png"
sleep 4
sbenv "$NSOCK" grim -o ARC1 "$OUT/launcher.png"
clip launcher 5
nn clients -j | python3 -I -c 'import json,sys; [print("client", c["class"], c["monitor"], c["size"]) for c in json.load(sys.stdin)]' | tee -a "$OUT/log.txt"
# focus-pause: move focus to the other (empty) output; the arcade should stop drawing
nn dispatch 'hl.dsp.focus({ monitor = "WAYLAND-1" })' >/dev/null
sleep 1
t0=$(cpu_ticks "$APID"); sleep 4; t1=$(cpu_ticks "$APID")
log "unfocused launcher: $((t1 - t0)) CPU ticks in 4 s (100 ticks = 1 s of CPU)"
nn dispatch 'hl.dsp.focus({ monitor = "ARC1" })' >/dev/null
nn dispatch 'hl.dsp.focus({ window = "class:^(hyprbro-arcade)$" })' >/dev/null || true
sleep 1
t0=$(cpu_ticks "$APID"); sleep 4; t1=$(cpu_ticks "$APID")
log "focused launcher: $((t1 - t0)) CPU ticks in 4 s"
stop_app
grep arcade-stats "$OUT/launcher.stderr" | tail -3 | tee -a "$OUT/log.txt"

for g in "grind" "grind --mode infinite" "night" "shatter" "skate"; do
    name=${g// --mode /-}
    # shellcheck disable=SC2086
    run_app "$name" 9 env ARCADE_DEMO=1 ARCADE_DEMO_PADS="${PADS:-}" "$bin" $g
    sbenv "$NSOCK" grim -o ARC1 "$OUT/$name.png"
    clip "$name" 6
    stop_app
    grep arcade-stats "$OUT/$name.stderr" | tail -2 | tee -a "$OUT/log.txt"
done
log "done: $OUT"
