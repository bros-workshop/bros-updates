#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Start a nested Hyprland test instance as a floating, never-focused window on a live
# output (default DVI-I-1, an evdi/DisplayLink output). The spawn goes through a one-shot
# exec rule (float + no_initial_focus) so the live session's focus, cursor and tiling
# are left alone. Nothing in ~/.config is read or written.
#
# usage: start-nested.sh [monitor] [WxH] [X,Y]   extra env (PACER_*) is passed through
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
MON="${1:-DVI-I-1}"; SIZE="${2:-960x540}"; POS="${3:-950,530}"
W="${SIZE%x*}"; H="${SIZE#*x}"; X="${POS%,*}"; Y="${POS#*,}"
STATE="${PACER_TEST_STATE:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/hypr-pacer-test.env}"
LIVE_SIG="${HYPRLAND_INSTANCE_SIGNATURE:?run from inside the live session}"
LIVE_PID="$(hyprctl -j instances | python3 -I -c 'import json,sys,os; s=os.environ["HYPRLAND_INSTANCE_SIGNATURE"]; print(next(i["pid"] for i in json.load(sys.stdin) if i["instance"]==s))')"

if [[ -r "$STATE" ]]; then
    # shellcheck disable=SC1090
    source "$STATE"
    if [[ -n "${NESTED_PID:-}" && "$(cat /proc/"$NESTED_PID"/comm 2>/dev/null)" == "Hyprland" ]]; then
        echo "a test instance is already running (pid $NESTED_PID); stop it first" >&2; exit 1
    fi
fi

ENVS="PACER_BUILTIN=${PACER_BUILTIN:-0} PACER_SO=${PACER_SO:-} PACER_FPS=${PACER_FPS:-15} PACER_CAP=${PACER_CAP:-0} PACER_CAP_MONITORS=${PACER_CAP_MONITORS:-auto,WAYLAND-1}"
if [[ -n "${PACER_LOADER:-}" ]]; then
    # loader tests: never let a test instance see the real ~/.local/state/hypr-pacer marker
    : "${PACER_STATE_HOME:?set PACER_STATE_HOME to a scratch dir for loader tests}"
    ENVS="$ENVS PACER_LOADER=$PACER_LOADER PACER_PREFIX=${PACER_PREFIX:?set PACER_PREFIX} PACER_FALLBACK=${PACER_FALLBACK:-0} XDG_STATE_HOME=$PACER_STATE_HOME"
fi
CMD="env $ENVS /usr/bin/Hyprland -c $HERE/nested.lua"

# test instances already running (a second one may be started with another PACER_TEST_STATE)
BEFORE=" $(python3 -I "$HERE/findnested.py" "$HERE/nested.lua" "$LIVE_SIG" | awk '{printf "%s ", $1}')"

# one-shot exec rule in the live session: floating, unfocused, fixed size/position
hyprctl --instance "$LIVE_SIG" eval "hl.exec_cmd('$CMD', { float = true, no_initial_focus = true, no_focus = true, monitor = '$MON', size = { $W, $H }, move = { $X, $Y } })" >/dev/null

for _ in $(seq 1 100); do
    sleep 0.1
    LINE="$(python3 -I "$HERE/findnested.py" "$HERE/nested.lua" "$LIVE_SIG" | while read -r P REST; do [[ "$BEFORE" == *" $P "* ]] || echo "$P $REST"; done | tail -n1)"
    [[ -n "$LINE" ]] && break
done
[[ -n "$LINE" ]] || { echo "nested instance did not come up" >&2; exit 1; }
read -r NPID NSIG NWL <<<"$LINE"
cat > "$STATE" <<EOS
NESTED_PID=$NPID
NESTED_SIG=$NSIG
NESTED_WL=$NWL
LIVE_SIG=$LIVE_SIG
LIVE_PID=$LIVE_PID
EOS
echo "nested: pid=$NPID sig=$NSIG wl=$NWL (state $STATE)"
