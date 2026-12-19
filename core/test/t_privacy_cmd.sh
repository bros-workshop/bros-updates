#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro privacy against a stand-in `noctalia` that records its argv and answers config-get from files. Status lists all
# three switches, --json parses, set runs exactly one `noctalia msg config-set KEY VALUE`, a bad value runs nothing,
# a shell that is not running gives one plain line and a non-zero exit, HYPRBRO_NO_LIVE prints and runs nothing.
# Also resolves each new sentence through the grammar (never runs it).
T_NAME=privacy_cmd
. "$(dirname "$0")/lib.sh"
set -u
REPO=$(cd "$(dirname "$0")/../.." && pwd)
t_world privacy_cmd
B="$REPO/core/libexec/bro-privacy"
STATE=$W/shellstate; mkdir -p "$STATE"
LOG=$W/noctalia.log; : >"$LOG"
cat >"$W/stubs/noctalia" <<STUB
#!/usr/bin/env bash
echo "\$*" >>"$LOG"
[ "\$3" = weather.enabled ] && [ -e "$W/timeout" ] && { echo "noctalia is not running" >&2; exit 1; }
[ -e "$W/shell-down" ] && { echo "error: noctalia is not running" >&2; exit 1; }
[ "\$1 \$2" = "msg config-get" ] || [ "\$1 \$2" = "msg config-set" ] || exit 2
if [ "\$2" = config-get ]; then
    [ -f "$STATE/\$3" ] && cat "$STATE/\$3" || { echo "error: no such key" >&2; exit 1; }
fi
exit 0
STUB
chmod +x "$W/stubs/noctalia"
put() { printf '%s\n' "$2" >"$STATE/$1"; }
put shell.remote_images true
put weather.enabled true
put shell.launcher.fetch_exchange_rates false
bro() { env -u HYPRBRO_NO_LIVE python3 -I "$REPO/core/lib/bro_privacy.py" "$@"; }

out=$(bro status)
check "status: exit 0" test $? -eq 0
for n in pictures weather currency; do
    check "status lists $n" grep -q "^$n " <<<"$out"
done
check "status: three switch lines" test "$(grep -c -E ' (on|off|none|official|all) +[A-Z]' <<<"$out")" -eq 3
check "status: reads the shell's values" grep -qE '^weather +on ' <<<"$out"
check "status: footer" grep -q 'docs/PRIVACY.md' <<<"$out"
check "bare bro privacy is status" test "$(bro)" = "$out"

json=$(bro status --json)
check "only active switches are queried" test "$(sort -u "$LOG" | wc -l)" -eq 4
: >"$LOG"
for old in "set public address on" "get location" "set community templates on" "set plugin updates all" "sources"; do
    # shellcheck disable=SC2086
    reply=$(bro $old 2>&1); rc=$?
    check "retired $old returns one explanation" test "$rc:$reply" = "1:BrOS no longer makes that request."
    # shellcheck disable=SC2086
    reply=$(HYPRBRO_ROOT="$REPO" HYPRBRO_NO_LIVE=1 "$REPO/bin/bro" privacy $old 2>&1); rc=$?
    check "bro privacy $old skips unrelated suggestions" test "$rc:$reply" = "1:BrOS no longer makes that request."
done
check "retired switches never reach the shell" test ! -s "$LOG"
for name in pictures weather currency; do
    : >"$LOG"
    bro set "$name" off >/dev/null
    check "$name can be switched off" grep -Eq '^msg config-set [a-z_.]+ false$' "$LOG"
done
check "--json parses with three switches" python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert len(d["switches"])==3 and d["shell_running"] is True and d["values"]["weather"]=="on" and d["saved"]==d["values"] and all(set(s)=={"name","key","value","default","line"} for s in d["switches"])' "$json"

: >"$LOG"
bro set weather off >/dev/null
check "set weather off: one call, exact argv" test "$(cat "$LOG")" = "msg config-set weather.enabled false"
: >"$LOG"; bro set pictures OFF >/dev/null
check "value is normalized" test "$(cat "$LOG")" = "msg config-set shell.remote_images false"
for bad in "weather maybe" "weather official" "plugin updates on" "nosuchswitch on" "weather"; do
    : >"$LOG"
    # shellcheck disable=SC2086
    check_not "bad input '$bad' fails" bro set $bad
    check "bad input '$bad' runs nothing" test ! -s "$LOG"
done

get=$(bro get weather)
check "get prints the value" test "$get" = on

touch "$W/timeout"
check "partial failure never substitutes defaults" grep -qE '^weather +unknown ' <<<"$(bro status)"
check "partial failure blanks only the unreadable saved choice" python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["saved"]["weather"] is None and d["saved"]["pictures"]=="on"' "$(bro status --json)"
rm -f "$W/timeout"
put weather.enabled malformed
check "unreadable weather is not reported as off" grep -qE '^weather +unknown ' <<<"$(bro status)"
check_not "get fails on an unknown value" bro get weather
touch "$W/shell-down"
check_not "get does not mistake a default for a saved preference" bro get weather
: >"$LOG"
err=$(bro set weather on 2>&1 >/dev/null); rc=$?
check "shell down: set exits non-zero" test $rc -ne 0
check "shell down: one plain line" test "$(wc -l <<<"$err")" -eq 1
check "shell down: says the shell is not running" grep -q 'not running' <<<"$err"
check "shell down: set wrote no files" test -z "$(find "$HOME" -type f 2>/dev/null)"
down=$(bro status --json)
check "shell down: defaults and shell_running false" python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["shell_running"] is False and d["values"]["weather"]=="off" and d["values"]["pictures"]=="on"' "$down"
check "shell down: Studio never labels defaults as saved" python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert len(d["saved"])==3 and set(d["saved"].values())=={None}' "$down"
check "shell down: status text says so" grep -q 'not running' <<<"$(bro status)"
rm -f "$W/shell-down"

: >"$LOG"
nl=$(HYPRBRO_NO_LIVE=1 "$B" set weather on)
check "NO_LIVE set: prints the command" grep -qF '(would run: noctalia msg config-set weather.enabled true)' <<<"$nl"
HYPRBRO_NO_LIVE=1 "$B" status >/dev/null
HYPRBRO_NO_LIVE=1 "$B" status --json >/dev/null
HYPRBRO_NO_LIVE=1 "$B" get weather >/dev/null
check "NO_LIVE: noctalia never called" test ! -s "$LOG"

# the sentences: resolved through the grammar, never run
cat >"$W/resolve.py" <<'PY'
import sys
sys.path.insert(0, sys.argv[1] + "/lingo/lib")
from lingo import grammar
want = {
 "load pictures from the internet": "privacy set pictures on",
 "stop loading pictures from the internet": "privacy set pictures off",
 "weather on": "bar set weather true", "weather off": "bar set weather false",
 "turn weather on": "privacy set weather on", "turn weather off": "privacy set weather off",
 "currency rates on": "privacy set currency on", "currency rates off": "privacy set currency off",
 "what does bro send": "privacy status", "privacy": "privacy status", "what goes out": "privacy status",
}
bad = 0
for text, argv in want.items():
    m, st = grammar.resolve(text)
    got = " ".join(m[0].argv) if len(m) == 1 else "%d matches (%s)" % (len(m), st)
    if got != argv:
        bad += 1; print("FAIL %r -> %s, wanted %s" % (text, got, argv))
sys.exit(1 if bad else 0)
PY
res=$(HYPRBRO_ROOT="$REPO" python3 -I "$W/resolve.py" "$REPO" 2>&1); rc=$?
check "every new sentence resolves to its privacy argv: $res" test $rc -eq 0
t_done
