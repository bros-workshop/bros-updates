#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Asking for an app while Apps is already open must search for it and bring the window forward.
# The launcher and the window are the real ones; the app manager and hyprctl are stand-ins.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'qs kill -p "$tmp/apps/ui/shell.qml" >/dev/null 2>&1 || true; rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/apps/bin" "$tmp/apps/lib" "$tmp/core/lib" "$tmp/bin"
cp -r "$here/../ui" "$tmp/apps/"
cp "$here/../bin/bro-apps" "$tmp/apps/bin/"
cp "$here/../../core/lib/run.py" "$tmp/core/lib/"
cat >"$tmp/apps/lib/manager.py" <<PY
import json, sys, time
words = [a for a in sys.argv[1:] if a not in ("--json", "--", "--reload-catalog")]
if words[0] == "browse":
    time.sleep(1.5)  # the first list is still loading when the second request comes
print(json.dumps(dict(rows=[], message="")), flush=True)
open("$tmp/asked", "a").write(" ".join(words) + "\n")
PY
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >>"%s/focus"\necho ok\n' "$tmp" >"$tmp/bin/hyprctl"
chmod +x "$tmp/bin/hyprctl"
touch "$tmp/asked" "$tmp/focus"
export PATH=$tmp/bin:$PATH HYPRBRO_ROOT=$tmp HYPRBRO_NO_LIVE=0 QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
fail=0
check() {
    for _ in $(seq 40); do [ "$(cat "$tmp/asked")" != "$2" ] || break; sleep .1; done
    if [ "$(cat "$tmp/asked")" = "$2" ] && [ "$(wc -l <"$tmp/focus")" = "$3" ]; then echo "PASS $1"
    else echo "FAIL $1: asked [$(tr '\n' ',' <"$tmp/asked")] brought forward $(wc -l <"$tmp/focus")"; fail=1; fi
}
open_apps() { timeout 10 env HYPRBRO_APPS_QUERY="$1" "$tmp/apps/bin/bro-apps" || true; }
open_apps ""
open_apps "Steam"
check "Get Steam while the first list loads" $'browse\nsearch Steam' 1
open_apps ""
sleep .5
check "the icon again keeps the page" $'browse\nsearch Steam' 2
open_apps "-odd words"
check "another app" $'browse\nsearch Steam\nsearch -odd words' 3
exit "$fail"
