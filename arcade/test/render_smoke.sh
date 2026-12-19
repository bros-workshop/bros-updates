#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Headless render smoke test: every scene renders through SDL's offscreen driver + EGL, and no frame is
# black or blank. Runs from `env -i` with a throwaway HOME (never touches the live session).
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
bin="${ARCADE_TEST_BIN:-$here/build/hyprbro-arcade}"
[ -x "$bin" ] || { echo "render_smoke: build first (make)"; exit 1; }
base="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/arcade"
mkdir -p "$base"
out="$(mktemp -d "$base/smoke.XXXXXX")"
trap 'rm -rf "$out"' EXIT
run() { env -i HOME="$out/home" PATH=/usr/bin:/bin XDG_CONFIG_HOME="$out/home/.config" XDG_STATE_HOME="$out/home/.local/state" \
        XDG_DATA_HOME="$out/home/.local/share" XDG_CACHE_HOME="$out/home/.cache" HYPRBRO_DECK=/nonexistent "$bin" "$@"; }
fail=0
for scene in launcher launcher:cartridges grind grind:infinite night night:late shatter skate skate:cpu survivors pause:survivors over:survivors pause:night over:grind over:skate settings scores keys lab cartridges; do
    d="$out/${scene//:/-}"
    if ! run --render "$d" --scene "$scene" --frames 2 --warm 4 --size 960x540 --seed 3 >/dev/null 2>"$out/err"; then
        echo "FAIL $scene: render exited non-zero: $(head -c 300 "$out/err")"; fail=1; continue
    fi
    stats=$(python3 -I -c '
import sys
from PIL import Image, ImageStat
im = Image.open(sys.argv[1]).convert("RGB")
s = ImageStat.Stat(im)
print("%.1f %.1f %dx%d" % (sum(s.mean) / 3, sum(s.stddev) / 3, im.width, im.height))' "$d/0001.png")
    read -r mean dev size <<<"$stats"
    if [ "$size" != 960x540 ] || awk -v m="$mean" -v s="$dev" 'BEGIN { exit !(m < 6 || s < 4) }'; then
        echo "FAIL $scene: frame looks blank (mean $mean, stddev $dev, $size)"; fail=1
    else
        echo "ok   $scene (mean $mean, stddev $dev)"
    fi
done
# icons come out with real transparency and real content (every glyph)
for ic in arcade grind night shatter skate survivors cartridges; do
run --icon $ic 64 "$out/g.png"
python3 -I -c '
import sys
from PIL import Image
im = Image.open(sys.argv[1]); a = im.getchannel("A")
assert im.mode == "RGBA" and a.getextrema()[0] == 0 and a.getextrema()[1] > 200, a.getextrema()
print("ok   icon", sys.argv[2], "(alpha", a.getextrema(), ")")' "$out/g.png" "$ic" || fail=1
done
exit $fail
