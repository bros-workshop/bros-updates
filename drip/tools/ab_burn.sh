#!/usr/bin/env bash
# Compare Burn pixels from a reference harness with this checkout, using the same inputs.
# Usage: tools/ab_burn.sh [REF_TREE]. DRIP_BURN_REF can also select the reference.
# A reference is a separate Drip component tree containing build/harness or its Makefile.
#
# Exit 0 when every frame matches within MAXDIFF (default 0 = bit-identical). Offscreen only.
set -euo pipefail
cd "$(dirname "$0")/.."
REF=${1:-${DRIP_BURN_REF:-$HOME/.cache/hyprbro/tmp/drip/permissive-burn-ref}}
if [ ! -d "$REF" ]; then
    printf 'Burn reference directory is missing: %s\n' "$REF" >&2
    exit 1
fi
REF=$(cd -- "$REF" && pwd -P)
if [ "$REF" = "$(pwd -P)" ]; then
    echo "Choose a separate Burn reference tree for comparison." >&2
    exit 1
fi
printf 'Burn reference: %s\n' "$REF" >&2
MAXDIFF=${MAXDIFF:-0}
T=${TMPDIR:-/tmp}/drip-ab.$$
mkdir -p "$T"
trap 'rm -rf "$T"' EXIT
[ -x "$REF/build/harness" ] || (cd "$REF" && make -s harness)
make -s harness >&2
mkdir -p build/assets
for w in terminal contract; do
    [ "build/assets/window-$w.rgba" -nt "assets/window-$w.png" ] || magick "assets/window-$w.png" -depth 8 "rgba:build/assets/window-$w.rgba"
done
[ build/assets/bg.rgba -nt assets/bg.png ] || magick assets/bg.png -depth 8 "rgba:build/assets/bg.rgba"
fail=0
for w in terminal contract; do
    case $w in terminal) BOX=410,300,1100,660;; contract) BOX=460,250,1000,720;; esac
    WS=$(magick "assets/window-$w.png" -format '%wx%h' info:)
    for seed in 0.37 0.81; do
        for p in 0.03 0.2 0.42 0.6 0.85; do
            A=(--window "build/assets/window-$w.rgba" --wsize "$WS" --bg build/assets/bg.rgba --fb 1920x1080 --box "$BOX"
               --seed "$seed" --duration 1.8 --scale 1.5 --progress "$p")
            mkdir -p "$T/ref" "$T/new"
            "$REF/build/harness" "${A[@]}" --out "$T/ref" >/dev/null
            build/harness "${A[@]}" --effect burn --out "$T/new" >/dev/null 2>&1 || build/harness "${A[@]}" --out "$T/new" >/dev/null
            r=$(python3 -I -c '
import sys, numpy as np
a = np.fromfile(sys.argv[1], np.uint8).astype(np.int16); b = np.fromfile(sys.argv[2], np.uint8).astype(np.int16)
d = np.abs(a - b); print(int(d.max()), int((d > 0).sum()))' "$T/ref/frame_000.rgba" "$T/new/frame_000.rgba")
            read -r maximum differing <<<"$r"
            if [ "$maximum" -le "$MAXDIFF" ]; then st=ok; else st=DIFF; fail=1; fi
            printf '%-4s %-8s seed %s p %-4s  max|d| %3s  differing bytes %s\n' "$st" "$w" "$seed" "$p" "$maximum" "$differing"
        done
    done
done
exit $fail
