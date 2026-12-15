#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# mode.sh static|builtin|plugin [fps] [cap 0|1] : switch the NESTED test instance's border mode
set -euo pipefail
NH="$(dirname "$0")/nh"
MODE="$1"; FPS="${2:-15}"; CAP="${3:-0}"
CAPB=$([[ $CAP == 1 ]] && echo true || echo false)
case "$MODE" in
  static)  BUILTIN=false; PLUGIN=false ;;
  builtin) BUILTIN=true;  PLUGIN=false ;;
  plugin)  BUILTIN=false; PLUGIN=true ;;
  *) echo "bad mode"; exit 1 ;;
esac
"$NH" eval "hl.animation({ leaf = 'borderangle', enabled = $BUILTIN, speed = 80, bezier = 'linear', style = 'loop' })" >/dev/null
if "$NH" getoption plugin:pacer:enabled >/dev/null 2>&1; then
  "$NH" eval "hl.config({ plugin = { pacer = { enabled = $PLUGIN, border_fps = $FPS, frame_cap = $CAPB } } })" >/dev/null
fi
# a focus round-trip restarts the built-in angle animation on the focused window
"$NH" eval "hl.dispatch(hl.dsp.focus({ direction = 'left' }))" >/dev/null
sleep 0.4
"$NH" eval "hl.dispatch(hl.dsp.focus({ direction = 'right' }))" >/dev/null
sleep 1.5
