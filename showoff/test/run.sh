#!/usr/bin/env bash
# showoff/test/run.sh [--quick]  -  the whole Show Off suite. Never touches the live desktop:
#   1. unit tests (planner, refusals, CLI, sentence routing; no compositor)
#   2. headless stage, full reel, real Drip/Kickflip/Zone/Bouncer, a key press at 9 s must end it (skipped by --quick)
#   3. headless stage, less motion, short cut
#   4. the window path on a HOST compositor of the test's own: fullscreen + focus, focus loss ends it
#   + a settings canary: the throwaway HOME's config is hashed before/after, and nothing may appear outside
#     ~/.cache/hyprbro/showoff; the real home is checked for anything written since the suite started.
# Every compositor run takes ~/.cache/hyprbro/qemu/vm.lock (shared with the other components' nested tests).
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; comp="${here%/*}"; root="${comp%/*}"
quick=0; [ "${1:-}" = --quick ] && quick=1
base="${SHOWOFF_TEST_DIR:-${TMPDIR:-/tmp}/bros-showoff-test-$(date +%H%M%S)}"
[ -d "${base%/*}" ] || base="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/showoff/test-$(date +%H%M%S)"
mkdir -p "$base"
lock="$HOME/.cache/hyprbro/qemu/vm.lock"; mkdir -p "${lock%/*}"
real_home=$(getent passwd "$(id -u)" | cut -d: -f6)
touch "$base/.canary"
fail=0
say() { printf '\n== %s\n' "$*"; }
jail() { # HOME + all four XDG dirs in the sandbox (CHARTER incident 2026-11-25); runtime dir + parent display real
    local h="$1"; shift
    mkdir -p "$h/.config/hyprbro" "$h/.config/hypr"
    env -i HOME="$h" PATH=/usr/bin:/bin LANG=C.UTF-8 HYPRBRO_SHOWOFF_NO_FETCH=1 HYPRBRO_ROOT="$root" HYPRBRO_LIB="${HYPRBRO_LIB:-$real_home/.local/lib/hyprbro}" \
        XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-}" "$@"
}
canary() { # $1 = sandbox home: config unchanged, nothing outside the show's cache
    local h="$1" extra
    (cd "$h" && find .config -type f -exec sha256sum {} + | sort) > "$h.after"
    if ! diff -q "$h.before" "$h.after" >/dev/null; then echo "  ✗ config changed in $h"; fail=1; else echo "  ✓ config untouched"; fi
    extra=$(cd "$h" && find . -type f -newer "$h.canary" ! -path './.cache/hyprbro/showoff/*' | head)
    if [ -n "$extra" ]; then echo "  ✗ written outside the show's cache: $extra"; fail=1; else echo "  ✓ nothing written outside ~/.cache/hyprbro/showoff"; fi
}
prep() { local h="$1"; mkdir -p "$h/.config/hyprbro" "$h/.config/hypr"
    echo '{"all":{"window":{"rounding":7}}}' > "$h/.config/hyprbro/deck-overrides.json"
    echo 'require("hyprbro")' > "$h/.config/hypr/hyprland.lua"
    (cd "$h" && find .config -type f -exec sha256sum {} + | sort) > "$h.before"
    sleep 0.01; touch "$h.canary"; }
check_json() { python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); exp=sys.argv[2]; ok=r["reason"].startswith(exp) and r["rc"]==0
print(("  ✓ " if ok else "  ✗ ")+"ended: %s after %.1f s (want %s), plugins %s" % (r["reason"], r["elapsed"], exp, r.get("plugins") or r)); sys.exit(0 if ok else 1)' "$1" "$2" || fail=1; }

say "unit"
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HYPRBRO_SHOWOFF_NO_FETCH=1 TMPDIR="$base" python3 -I "$here/test_unit.py" 2>&1 | tail -3 | sed 's/^/  /'
[ "${PIPESTATUS[0]}" = 0 ] || fail=1

if [ -z "${WAYLAND_DISPLAY:-}" ] || ! command -v Hyprland >/dev/null; then
    echo "no Wayland session / Hyprland: stage tests skipped"; exit $fail
fi
if [ $quick = 0 ]; then
    say "full reel, headless 1600x900, key press at 9 s"
    h="$base/full/home"; prep "$h"
    jail "$h" flock "$lock" nice -n 10 timeout 120 python3 -I "$here/stage_run.py" "$base/full/out" --interrupt-at 9 --every 1 >/dev/null 2>&1
    check_json "$base/full/out/result.json" interrupt:key; canary "$h"
fi
say "less motion, short cut"
h="$base/less/home"; prep "$h"
jail "$h" flock "$lock" nice -n 10 timeout 120 python3 -I "$here/stage_run.py" "$base/less/out" --motion less --short --every 2 >/dev/null 2>&1
check_json "$base/less/out/result.json" "done"; canary "$h"
grep -q "cue workspace" "$h/../out/log/ui.log" 2>/dev/null && { echo "  ✗ less motion spun the cube"; fail=1; } || echo "  ✓ no cube, no Drip in less motion"

say "window path on a test host compositor"
h="$base/host/home"; prep "$h"
if jail "$h" flock "$lock" nice -n 10 timeout 150 python3 -I "$here/host_run.py" "$base/host/out" > "$base/host/result.txt" 2>&1; then
    echo "  ✓ $(tail -1 "$base/host/result.txt")"
else
    echo "  ✗ $(tail -3 "$base/host/result.txt")"; fail=1
fi
canary "$h"

say "real home"
hits=$(find "$real_home/.config" "$real_home/.local/state/hyprbro" "$real_home/.local/share" -newer "$base/.canary" -type f 2>/dev/null \
       | grep -iE 'showoff|quickshell|bouncer\.toml|zone\.toml|/hypr/' | head)
[ -n "$hits" ] && { echo "  ? written in the real home since the suite started (live session or test?):"; printf '    %s\n' $hits; } || echo "  ✓ nothing show-like written in the real home"
[ -e "$XDG_RUNTIME_DIR/hyprbro-showoff.json" ] && { echo "  ✗ run file left behind"; fail=1; }
echo; [ $fail = 0 ] && echo "showoff suite: ok ($base)" || echo "showoff suite: FAILED ($base)"
exit $fail
