#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# showoff/test/run.sh [--quick]  -  the whole Show Off suite. Never touches the live desktop:
#   1. unit tests (planner, refusals, CLI, assets, sentence routing; no compositor), then the guards of stagehand
#      and the presenter
#   2. headless stage, full reel, real Drip/Kickflip/Zone/Bouncer, a key press at 9 s must end it (skipped by --quick)
#   3. headless stage, less motion, short cut
#   4. Zalgo showcase through the outro, with a deck and opt-in state canary
#   5. the window path on a HOST compositor of the test's own: fullscreen + focus, focus loss ends it
#   6. the NEW show (lib/showoff/live.py), bars 1-22 on a test host with muted sound, including the first wipe between Decks,
#      a key during warm-up, and bars 1-12 with no deck stage able to start (it must still reach its end)
#   + a settings canary: the throwaway HOME's config is hashed before/after, and nothing may appear outside
#     ~/.cache/hyprbro/showoff.
# Every compositor run takes ~/.cache/hyprbro/qemu/vm.lock (shared with the other components' nested tests).
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; comp="${here%/*}"; root="${comp%/*}"
quick=0; [ "${1:-}" = --quick ] && quick=1
base="${SHOWOFF_TEST_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/showoff-XXXXXX")}" || exit 1
mkdir -p "$base" || exit 1
lock="$HOME/.cache/hyprbro/qemu/vm.lock"; mkdir -p "${lock%/*}"
fail=0
say() { printf '\n== %s\n' "$*"; }
jail() { # HOME + all four XDG dirs in the sandbox (CHARTER incident 2026-11-25); runtime dir + parent display real
    local h="$1"; shift
    mkdir -p "$h/.config/hyprbro" "$h/.config/hypr"
    env -i HOME="$h" PATH=/usr/bin:/bin LANG=C.UTF-8 HYPRBRO_ROOT="$root" HYPRBRO_LIB="${HYPRBRO_LIB:-$HOME/.local/lib/hyprbro}" \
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
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR="$base" python3 -I "$here/test_unit.py" 2>&1 | tail -3 | sed 's/^/  /'
[ "${PIPESTATUS[0]}" = 0 ] || fail=1

say "stagehand guard"
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR="$base" python3 -I "$here/test_stagehand.py" 2>&1 | tail -3 | sed 's/^/  /'
[ "${PIPESTATUS[0]}" = 0 ] || fail=1

say "presenter guard"
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR="$base" python3 -I "$here/test_presenter.py" 2>&1 | tail -3 | sed 's/^/  /'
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

if [ "$quick" = 0 ]; then
    say "Zalgo showcase and outro, headless 1280x720"
    h="$base/zalgo/home"; prep "$h"
    state="$h/.local/state/hyprbro"
    mkdir -p "$state/longboard"
    printf '{"name":"brain-freeze"}\n' > "$state/deck.json"
    printf '{"version":2,"acknowledged":{"zalgo":{"classes":["glitch"]}},"session":null}\n' > "$state/longboard/opt-in.json"
    (cd "$state" && sha256sum deck.json longboard/opt-in.json) > "$h.state"
    touch "$h.canary"
    jail "$h" flock "$lock" nice -n 10 timeout 120 python3 -I "$here/stage_run.py" "$base/zalgo/out" \
        --size 1280x720 --motion full --short --only zalgo --no-frames > "$base/zalgo/show.txt" 2>&1
    check_json "$base/zalgo/out/result.json" done
    log="$base/zalgo/out/log/ui.log"
    if grep -q "act zalgo" "$log" && grep -q "cue deck zalgo" "$log" && grep -q "act outro" "$log" &&
        grep -Fxq "That's BrOS. (bro show me around for the guided tour)" "$base/zalgo/show.txt"; then
        echo "  ✓ Zalgo played through the final page"
    else
        echo "  ✗ missing Zalgo or the final page"; fail=1
    fi
    if (cd "$state" && sha256sum --check --status "$h.state"); then
        echo "  ✓ active deck and opt-in state untouched"
    else
        echo "  ✗ active deck or opt-in state changed"; fail=1
    fi
    canary "$h"
fi

say "window path on a test host compositor"
h="$base/host/home"; prep "$h"
if jail "$h" flock "$lock" nice -n 10 timeout 150 python3 -I "$here/host_run.py" "$base/host/out" > "$base/host/result.txt" 2>&1; then
    echo "  ✓ $(tail -1 "$base/host/result.txt")"
else
    echo "  ✗ $(tail -3 "$base/host/result.txt")"; fail=1
fi
canary "$h"

say "the new show, short, on a test host compositor (and with no deck stage able to start)"
h="$base/live/home"; prep "$h"
if jail "$h" flock "$lock" nice -n 10 timeout 900 python3 -I "$here/live_run.py" "$base/live/out" > "$base/live/result.txt" 2>&1; then
    echo "  ✓ $(tail -1 "$base/live/result.txt")"
else
    echo "  ✗ $(tail -3 "$base/live/result.txt")"; fail=1
fi
canary "$h"

[ -e "$XDG_RUNTIME_DIR/hyprbro-showoff.json" ] && { echo "  ✗ run file left behind"; fail=1; }
echo; [ $fail = 0 ] && echo "showoff suite: ok ($base)" || echo "showoff suite: FAILED ($base)"
exit $fail
