#!/usr/bin/env bash
# actions-check.sh - the panels' real actions against the real pactl / nmcli, read-only (needs test/testbed.sh start).
# The "real" probe makes the bed's panels run their READ-ONLY queries against the machine (real sinks, sources,
# apps, saved connections, the cached Wi-Fi scan); every action stays dry (logged, not run). Then every control of
# every panel and mode is pressed, a test password is typed into a new secured network's field, and
# tools/actions-validate.py checks each logged argv against the machine (and nmcli --offline). No shots are taken
# in this mode (they would show the real network names).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS_ROOT="$(dirname "$HERE")"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
LOG="$SB/.cache/noctalia/noctalia.log"
SECRET='SYNTHETIC-WIFI-TEST-ONLY'
from=$(wc -l < "$LOG")
trap 'rm -f "$SB/.topshelf-probe"' EXIT
echo real > "$SB/.topshelf-probe"
m() { "$T" msg plugin "hyprbro/topshelf:$1" all "${@:2}" >/dev/null 2>&1; }
openp() { "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1; "$T" focus TS-1; sleep 0.3
          "$T" msg panel-open "hyprbro/topshelf:$1" >/dev/null; sleep 1.6; }
closep() { "$T" msg panel-close >/dev/null; sleep 0.8; }

openp audio;  sleep 1; m audio press-all; sleep 2; m audio press "full mixer"; sleep 0.8
for tab in Outputs Inputs Apps; do m audio press "$tab"; sleep 0.6; m audio press-all; sleep 2.5; done; closep
openp wifi;   sleep 1.5; m wifi press-all; sleep 4; closep
# a secured network we don't know: ask for its password, type the test secret, join (dry)
openp wifi;   sleep 1.5; m wifi ask; sleep 0.5; m wifi type "$SECRET"; sleep 0.3; m wifi press join; sleep 1.5; closep
openp wifi;   sleep 1.0; m wifi press "network settings"; sleep 1.8; m wifi press-all; sleep 4; closep
openp shelf;  m shelf press-all; sleep 2.5; closep
openp media;  m media press-all; sleep 0.5; closep
openp notifications; m notifications press-all; sleep 0.5; closep
openp calendar; m calendar press-all; sleep 0.5; closep

tail -n +"$from" "$LOG" > "${TMPDIR:-/tmp}/topshelf-actions.log"
left=$(ls /run/user/"$(id -u)"/topshelf-wifi-*.secret 2>/dev/null | wc -l)
python3 -I "$TS_ROOT/tools/actions-validate.py" "${TMPDIR:-/tmp}/topshelf-actions.log" "$SECRET"; rc=$?
if grep -q -- "$SECRET" "$LOG"; then echo "FAIL the test password reached the log"; rc=1; else echo "ok   the test password is in no log line and no argv"; fi
if [ "$left" -eq 0 ]; then echo "ok   no Wi-Fi secret file left in the runtime dir"; else echo "FAIL $left secret file(s) left"; rc=1; fi
exit $rc
