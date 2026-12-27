#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# zone/test/render-all.sh (make test) - offscreen: every saver renders (full-send and chill), GPU ms/frame from
# timer queries, and the hand-off stills of starfield/plasma/burnout ARE Drop In's keyframe without the word: Bouncer captures the bare ring (keyframe_match.py --no-word).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
BIN=$(readlink -f "${ZONE_BIN:-build/hyprbro-zone}")
W="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/zone/render-test"
mkdir -p -m 700 "$W/run"
run() {
    env -i HOME="$W/home" XDG_STATE_HOME="$W/home/.local/state" XDG_CONFIG_HOME="$W/home/.config" \
        XDG_DATA_HOME="$W/home/.local/share" XDG_CACHE_HOME="$W/home/.cache" XDG_RUNTIME_DIR="$W/run" \
        PATH=/usr/bin nice -n 10 "$@"
}
fail=0
for lvl in full-send chill; do
    for s in starfield plasma burnout nightmarket glitch; do
        mkdir -p "$W/$lvl"
        out=$(run "$BIN" render "$s" --out "$W/$lvl" --size 1280x720 --duration 20 --times 2,10,20.1 --level "$lvl" 2>&1) || { echo "FAIL $s $lvl: $out"; fail=1; continue; }
        echo "PASS $out"
    done
done
python3 test/keyframe_match.py --no-word "$W/full-send/starfield-020.10.png" "$W/full-send/plasma-020.10.png" "$W/full-send/burnout-020.10.png" || fail=1
python3 -I test/nightmarket.py "$BIN" || fail=1
exit $fail
