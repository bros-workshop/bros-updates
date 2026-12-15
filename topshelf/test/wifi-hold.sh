#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# wifi-hold.sh - the round-4 live bug "the Wi-Fi menu doesn't hold the connected network": open the Wi-Fi panel with
# the REAL nmcli (read-only queries; probe "real"), refresh it every 0.4 s for 12 s, and count how often the
# connected row appears/disappears (panel log; no SSIDs are logged). Needs test/testbed.sh start. Never shoots in this
# mode (real network names).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
LOG="$SB/.cache/noctalia/noctalia.log"
trap 'rm -f "$SB/.topshelf-probe"' EXIT
echo real > "$SB/.topshelf-probe"
"$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1
from=$(wc -l < "$LOG")
"$T" focus TS-1; "$T" msg panel-open hyprbro/topshelf:wifi >/dev/null; sleep 1.5
for _ in $(seq 30); do "$T" msg plugin hyprbro/topshelf:wifi all refresh >/dev/null 2>&1; sleep 0.4; done
"$T" msg panel-close >/dev/null
changes=$(tail -n +"$from" "$LOG" | grep -a -c "topshelf wifi connected-row")
nos=$(tail -n +"$from" "$LOG" | grep -a -c "topshelf wifi connected-row no")
connected=$(nmcli -t -f ACTIVE,TYPE connection show --active 2>/dev/null | grep -c '802-11-wireless')
echo "machine has an active Wi-Fi connection: $connected; connected-row state changes over 30 refreshes: $changes (to 'no': $nos)"
if [ "$connected" -ge 1 ] && [ "$nos" -gt 0 ]; then echo "FAIL the connected network dropped out of the panel"; exit 1; fi
echo "ok   the connected network stayed connected in the panel"
