#!/usr/bin/env bash
# Run Welcome in a hidden nested Hyprland inside the test world and capture chapters.
#   test/shoot.sh [CHAPTER…]      (default: hello)   -> $OUT/<chapter>.png
# Env: OUT (default ~/.cache/hyprbro/tmp/welcome/shoot), SIZE (1920x1080), SCALE (1), WAIT (s per chapter)
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="${OUT:-$TMPDIR/shoot}"; mkdir -p "$OUT"
. "$here/nested-lib.sh"
. "$here/world.sh"
world_setup "$OUT/world"
canary "$OUT/canary.before"
nested_start "$OUT" "$SB" "$here/nested.lua" "${SIZE:-1920x1080}" "${SCALE:-1}" || exit 1
trap 'nested_stop' EXIT
# a wallpaper in the nested session (test-only background layer)
wenv WAYLAND_DISPLAY="$NSOCK" WELCOME_TEST_WALLPAPER="${WALLPAPER:-$REPO/longboard/decks/golden-era/wallpaper.jpg}" \
    qs -p "$here/bg/shell.qml" >"$OUT/bg.log" 2>&1 &
CLIENT_PIDS+=($!)
QML="$REPO/welcome/ui/shell.qml"
wenv WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 \
    WELCOME_CHAPTER="${1:-hello}" "$TR/bin/bro" welcome --chapter "${1:-hello}" >"$OUT/welcome.log" 2>&1 &
CLIENT_PIDS+=($!)
ipc() { wenv WAYLAND_DISPLAY="$NSOCK" qs -p "$QML" ipc call welcome "$@" 2>>"$OUT/ipc.err"; }
for _ in $(seq 1 60); do ipc where >/dev/null 2>&1 && break; sleep 0.25; done
sleep "${WAIT:-3}"
first=1
for c in "${@:-hello}"; do
    [ $first = 1 ] || { ipc go "$c"; sleep "${WAIT:-3}"; }
    first=0
    nested_shot "$OUT/$c.png"
    echo "$c: $(ipc where)"
done
ipc quit >/dev/null 2>&1
sleep 0.5
canary "$OUT/canary.after"
cmp -s "$OUT/canary.before" "$OUT/canary.after" && echo "canary: real home untouched" || { echo "CANARY CHANGED"; diff "$OUT/canary.before" "$OUT/canary.after"; }
