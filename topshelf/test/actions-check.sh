#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# actions-check.sh - the panels' real actions against the real pactl / nmcli, read-only (needs test/testbed.sh start).
# The "real" probe makes the bed's panels run their READ-ONLY queries against the machine (real sinks, sources,
# apps, saved connections, the cached Wi-Fi scan); every action stays dry (logged, not run). Then every control of
# every panel and mode is pressed, the Wi-Fi panel loads a test password internally, and
# tools/actions-validate.py checks each logged argv against the machine (and nmcli --offline). No shots are taken
# in this mode (they would show the real network names).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS_ROOT="$(dirname "$HERE")"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
LOG="$SB/.cache/noctalia/noctalia.log"
STDOUT="${TS_OUT:-$HOME/.cache/hyprbro/tmp/topshelf/out}/noctalia.stdout"
runtime=$("$T" run printenv XDG_RUNTIME_DIR) || exit 1
log_from=$(wc -l < "$LOG") || exit 1
stdout_from=$(wc -l < "$STDOUT") || exit 1
trap 'rm -f "$SB/.topshelf-probe"' EXIT
echo real > "$SB/.topshelf-probe"
m() { "$T" msg plugin "hyprbro/topshelf:$1" all "${@:2}" >/dev/null 2>&1; }
openp() { "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1; "$T" focus TS-1; sleep 0.3
          "$T" msg panel-open "hyprbro/topshelf:$1" >/dev/null; sleep 1.6; }
closep() { "$T" msg panel-close >/dev/null; sleep 0.8; }

openp audio;  sleep 1; m audio press-all; sleep 2; m audio press "Details"; sleep 0.8
m audio press-all; sleep 2.5; m audio press "Patch bay"; sleep 0.6; m audio press-all; sleep 2.5; closep
openp wifi;   sleep 1.5; m wifi press-all; sleep 4; closep
# Open a secured network's prompt with the local fixture, then join (dry).
openp wifi;   sleep 1.5; m wifi ask; sleep 0.5; m wifi press join; sleep 1.5; closep
openp wifi;   sleep 1.0; m wifi press "network settings"; sleep 1.8; m wifi press-all; sleep 4; closep
openp shelf;  m shelf press-all; sleep 2.5; closep
openp media;  m media press-all; sleep 0.5; closep
openp notifications; m notifications press-all; sleep 0.5; closep
openp calendar; m calendar press-all; sleep 0.5; closep
openp bluetooth; m bluetooth press-all; sleep 1.5; closep

python3 -I "$TS_ROOT/tools/actions-validate.py" "$runtime" \
    <(tail -n "+$((log_from + 1))" "$LOG") <(tail -n "+$((stdout_from + 1))" "$STDOUT")
