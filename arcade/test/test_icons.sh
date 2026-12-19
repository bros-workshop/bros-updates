#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The launchers use NAMED theme icons (never absolute paths) so Fit tiles them (`bro fit icons`). Sandbox install
# (env -i, every XDG dir in a throwaway HOME), then: Icon= is a bare name, the PNGs are in hicolor, and Fit's own
# planner (fit/icons/build.py plan_apps) lists all seven to tile. Uninstalls again.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
root="$(dirname "$here")"
base="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/arcade"
mkdir -p "$base"
T="$(mktemp -d "$base/icons.XXXXXX")"
jail() { env -i HOME="$T" PATH=/usr/bin:/bin HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 XDG_CONFIG_HOME="$T/.config" \
         XDG_STATE_HOME="$T/.local/state" XDG_DATA_HOME="$T/.local/share" XDG_CACHE_HOME="$T/.cache" "$@"; }
cleanup() { jail bash "$here/hooks/install" --uninstall >/dev/null 2>&1 || true; rm -rf "$T"; }
trap cleanup EXIT
jail bash "$here/hooks/install" >/dev/null
lib="$T/.local/lib/hyprbro/arcade"
entry="$T/.local/share/applications/hyprbro-arcade-cartridges.desktop"
grep -Fxq 'Name=Cartridges' "$entry"
grep -Fxq "Exec=$lib/hyprbro-arcade --cartridges" "$entry"
grep -Fxq "Exec=$lib/hyprbro-arcade --cartridges" "$T/.local/share/applications/hyprbro-arcade.desktop"
jail bash "$here/hooks/doctor" | grep -F "Cartridges is ready"
for f in Arcade.md mGBA-MPL-2.0.txt blip_buf-LGPL-2.1.txt; do test -s "$lib/licenses/$f"; done
for f in catalog.json patch.py session.py library.py; do cmp "$here/cartridges/$f" "$lib/cartridges/$f"; done
fail=0
for d in "$T"/.local/share/applications/hyprbro-arcade*.desktop; do
    icon=$(sed -n 's/^Icon=//p' "$d")
    case "$icon" in */* | "") echo "FAIL $(basename "$d"): Icon=$icon is not a theme name"; fail=1; continue ;; esac
    for s in 48 64 128 256; do
        [ -s "$T/.local/share/icons/hicolor/${s}x${s}/apps/$icon.png" ] || { echo "FAIL $icon: no ${s}px icon"; fail=1; }
    done
    echo "ok   $(basename "$d"): Icon=$icon"
done
if [ -r "$root/fit/icons/build.py" ]; then
    n=$(jail python3 -I -c '
import sys; sys.path[:0] = [sys.argv[1] + "/fit/icons", sys.argv[1] + "/fit/lib"]
import build
todo, rep = build.plan_apps(set())
print(sum(1 for t in todo if str(t[0]).startswith("hyprbro-arcade")))' "$root")
    if [ "$n" = 7 ]; then echo "ok   Fit's planner tiles all 7 arcade icons"; else echo "FAIL Fit's planner tiles $n of 7"; fail=1; fi
fi
saves="$T/Documents/BrOS Arcade/Saves"
mkdir -p "$saves"
echo progress > "$saves/test.sav"
jail bash "$here/hooks/install" --uninstall
[[ ! -e $entry && ! -e $lib ]]
grep -Fxq progress "$saves/test.sav"
echo "ok   uninstall kept saves and removed the player and shelf"
exit $fail
