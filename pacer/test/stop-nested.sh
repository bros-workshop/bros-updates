#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Stop the nested test instance (SIGTERM = clean shutdown, plugins unloaded gracefully).
set -uo pipefail
STATE="${PACER_TEST_STATE:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/hypr-pacer-test.env}"
[[ -r "$STATE" ]] || { echo "no state"; exit 0; }
# shellcheck disable=SC1090
source "$STATE"
if [[ "$(cat /proc/"$NESTED_PID"/comm 2>/dev/null)" == "Hyprland" && "$NESTED_PID" != "${LIVE_PID:-931}" ]]; then
    kill -TERM "$NESTED_PID"
    for _ in $(seq 1 50); do [[ -e /proc/$NESTED_PID ]] || break; sleep 0.1; done
    [[ -e /proc/$NESTED_PID ]] && { echo "still alive, SIGKILL"; kill -KILL "$NESTED_PID"; }
fi
rm -f "$STATE"
echo "stopped $NESTED_PID"
