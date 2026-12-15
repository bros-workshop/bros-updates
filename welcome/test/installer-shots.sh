#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Renders the installer design mock (ui/installer-mock.qml) screen by screen in a hidden nested Hyprland -> board.
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/installer"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$here/nested-lib.sh"
. "$here/world.sh"
world_setup "$OUT/world"
nested_start "$OUT" "$SB" "$here/nested.lua" || exit 1
trap 'nested_stop' EXIT
N=(WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" WELCOME_DIR="$REPO/welcome")
QML="$REPO/welcome/ui/installer-mock.qml"
wenv "${N[@]}" qs -p "$QML" >"$OUT/qs.log" 2>&1 &
CLIENT_PIDS+=($!)
sleep 3
for s in welcome wifi where disk you summary installing "done"; do
    wenv "${N[@]}" qs -p "$QML" ipc call installer go "$s" >/dev/null 2>&1; sleep 1.4
    nested_shot "$OUT/$s.png"; echo "$s"
done
grep -iE "error|warn" "$OUT/qs.log" | grep -v "built against" | head -5
