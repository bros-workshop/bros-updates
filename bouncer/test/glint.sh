#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# test/glint.sh - the arrival glint's privacy test on a private session bus (dbus-run-session): crafted Notify
# calls with secret strings through the real monitor path; the state, stdout/stderr and the log must not hold
# them. Writes only in a sandbox.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
B=${B:-build}
T="$B/test/glint_privacy"
[ -x "$T" ] || make -s "$T" >/dev/null || { echo "FAIL build $T"; exit 1; }
SB=${SB:-$HOME/.cache/hyprbro/tmp/bouncer/glintsb}
rm -rf "$SB"
mkdir -p "$SB/state" "$SB/run"
chmod 700 "$SB/run"
env -i HOME="$SB" PATH="$PATH" HYPRBRO_STATE="$SB/state" XDG_RUNTIME_DIR="$SB/run" BOUNCER_DEBUG=1 \
    dbus-run-session -- "$T" >"$SB/out.txt" 2>"$SB/err.txt"
rc=$?
cat "$SB/out.txt"
fail=0
[ $rc -eq 0 ] || { echo "FAIL glint_privacy exited $rc"; tail -5 "$SB/err.txt"; fail=1; }
log="$SB/state/bouncer/bouncer.log"
if [ -s "$log" ] && grep -q "notification counted" "$log"; then echo "PASS the log was written ($(wc -l <"$log") lines)"
else echo "FAIL no log to search"; fail=1; fi
if grep -a -q "SECRET-" "$SB/out.txt" "$SB/err.txt" "$log"; then
    echo "FAIL secret bytes reached the output or the log:"; grep -a -n "SECRET-" "$SB/out.txt" "$SB/err.txt" "$log" | head; fail=1
else echo "PASS no secret bytes in stdout, stderr or the log"; fi
exit $fail
