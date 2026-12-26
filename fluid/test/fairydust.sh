#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# fluid/test/fairydust.sh [FXBOOK]: fairy dust's offscreen checks. Nothing live. Exit 0 = all passed.
#
# It comes to rest, a click and a moth do what the settings say, no two runs match, Chill and covering windows cost
# less, nothing flashes, the wallpaper is told about the light and told when it is gone, and Moonshine starts with it.
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
repo=$(dirname "$fluid")
FXB=${1:-$fluid/tools/fxbook}
if [ -z "${1:-}" ]; then nice -n 10 make -s -C "$fluid" fxbook >/dev/null || { echo "fairydust: fxbook build failed"; exit 2; }; fi
W=$(mktemp -d "${TMPDIR:-/tmp}/fairydust-test.XXXXXX")
trap 'rm -rf "$W"' EXIT
pass=0 fail=0
check() { local what=$1; shift; if "$@" >"$W/why" 2>&1; then pass=$((pass + 1)); echo "  ok   $what"; else fail=$((fail + 1)); echo "  FAIL $what"; tail -3 "$W/why"; fi; }
less() { check "$1 ($2 < $3)" awk -v a="$2" -v b="$3" 'BEGIN{exit !(a!="" && b!="" && a+0<b+0)}'; }
h=$W/home
mkdir -p "$h/.config" "$h/.local/state/hyprbro" "$h/.cache" "$h/.local/share" "$h/run"
J() { env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" XDG_CACHE_HOME="$h/.cache" \
      XDG_DATA_HOME="$h/.local/share" XDG_RUNTIME_DIR="$h/run" HYPRBRO_NO_LIVE=1 TMPDIR="$W" ${LIGHTS:+CF_LIGHTS="$LIGHTS" CF_LIGHTS_LOG=1} "$@"; }
# F NAME ARGS: a run at 640 x 360; its summary in NAME.txt
F() { local n=$1; shift; mkdir -p "$W/$n"; J "$FXB" fairydust "$W/$n" --size 640x360 --scale 1 --seed 5 "$@" >"$W/$n.txt" 2>&1; }
said() { grep -o "$2=[0-9.-]*" "$W/$1.txt" | head -1 | cut -d= -f2; }
# how much light there is in a picture, 0 to 255
light() { python3 -I -c 'import sys
from PIL import Image, ImageStat
print("%.3f" % ImageStat.Stat(Image.open(sys.argv[1]).convert("RGBA").getchannel("A")).mean[0])' "$1" 2>/dev/null; }
printf '0 120 80\n.2 120 80\n.7 420 160\n1.1 300 180\n30 300 180\n' >"$W/stroke.path"
printf '0 300 180\n.2 300 180\n.3 304 182\n30 304 182\n' >"$W/rest.path"

LIGHTS=$W/lights.log F stroke --path "$W/stroke.path" --frames 1500 --every 100000 &
F early --path "$W/stroke.path" --frames 73 --from 72 --every 1000 --rgba &
F other --path "$W/stroke.path" --frames 73 --from 72 --every 1000 --rgba --seed 6 &
F chill --path loop --frames 300 --every 100000 --chill &
wait
F full --path loop --frames 300 --every 100000 &
F covered --path loop --frames 300 --every 100000 --covered &
F off --path "$W/rest.path" --frames 61 --from 60 --every 1000 --click .5 --set fairydust.click=off &
F puff --path "$W/rest.path" --frames 61 --from 60 --every 1000 --click .5 --set fairydust.click=puff &
wait
F moth --path "$W/rest.path" --frames 360 --from 20 --every 2 --click .5 --set fairydust.click=moth &
F window --path "$W/rest.path" --frames 61 --from 60 --every 1000 --click .5 --set fairydust.click=moth --window 100,60,400,240 &
wait

echo "fairydust: it hangs, settles and rests"
F early2 --path "$W/stroke.path" --frames 73 --from 72 --every 1000
less "a stroke leaves dust in the air" 0.5 "$(light "$W/early2/f0072.png")"
less "the last grain goes out by itself" "$(said stroke settled_s)" 14
less "never at once" 2 "$(said stroke settled_s)"
check "no two runs are alike" sh -c "test -s '$W/early/f0072.rgba' && ! cmp -s '$W/early/f0072.rgba' '$W/other/f0072.rgba'"
less "Chill draws less" "$(said chill drawn)" "$(said full drawn)"
less "behind windows it draws less" "$(said covered drawn)" "$(said full drawn)"

echo "fairydust: clicks"
less "a click is a puff" "$(light "$W/off/f0060.png")" "$(light "$W/puff/f0060.png")"
less "over a window it stays small, moth or not" "$(light "$W/window/f0060.png")" "$(light "$W/puff/f0060.png")"
check "the moth gathers and falls without a flash" python3 -I - "$W/moth" <<'PY'
import sys
from pathlib import Path
from PIL import Image, ImageStat
light = [ImageStat.Stat(Image.open(f).convert("RGBA").getchannel("A")).mean[0] for f in sorted(Path(sys.argv[1]).glob("f*.png"))]
assert len(light) > 150 and max(light) > 1.5, (len(light), max(light))
# the whole desktop never gets brighter by more than a few of 255 steps from one picture to the next
assert max(abs(b - a) for a, b in zip(light, light[1:])) < 4, light
assert light[-1] < .5 * max(light), light
PY

echo "fairydust: the wallpaper"
check "it is told where the light is, inside the picture, and that it is gone" python3 -I - "$W/lights.log" <<'PY'
import struct, sys
raw = open(sys.argv[1], "rb").read()
size = 8 + 8 + 8 + 64 * 16
records = [raw[i:i + size] for i in range(0, len(raw), size)]
assert len(raw) % size == 0 and len(records) > 60 and all(r[:8] == b"BROSLIT1" for r in records)
counts = [struct.unpack_from("<I", r, 16)[0] for r in records]
assert max(counts) > 8 and max(counts) <= 64 and counts[-1] == 0, counts[-3:]
for r, n in zip(records, counts):
    for i in range(n):
        x, y, glow, soft = struct.unpack_from("<4f", r, 24 + 16 * i)
        assert -.1 <= x <= 1.1 and -.1 <= y <= 1.1 and 0 <= glow <= 1.5 and 0 <= soft < .5, (x, y, glow, soft)
PY

echo "fairydust: bro and Studio"
cp "$repo/longboard/decks/moonshine/deck.json" "$h/.local/state/hyprbro/deck.json"
check "Moonshine starts with it" sh -c "$(declare -f J); h='$h' W='$W'; J python3 -I '$fluid/lib/mouse.py' get --json | grep -q '\"fairydust\"'"
check "every choice has its picture, none of them WebP" python3 -I - "$fluid" <<'PY'
import json, sys, tomllib
from pathlib import Path
fluid = Path(sys.argv[1])
effect = tomllib.loads((fluid / "effects/fairydust.toml").read_text())
want = {f"fairydust-preset-{p['name']}.jpg" for p in effect["preset"]} | {"mouse-fairydust.jpg", "mouse-fairydust.gif"}
want |= {f"fairydust-{p['name']}-{c[0]}.jpg" for p in effect["param"] for c in p.get("choices", [])}
have = {f.name for f in (fluid / "previews").glob("*fairydust*")}
assert want == have, want ^ have
page = (fluid / "customize/mouse.json").read_text()
assert all(f"/{name}" in page for name in want), [name for name in want if f"/{name}" not in page]
PY
if [ -e /dev/dri ]; then
    F cost --path loop --size 1280x720 --scale 1.5 --frames 600 --every 100000 --cost --repeat 9
    echo "  $(grep -o 'gpu_ms[^ ]*=[0-9.]*' "$W/cost.txt" | tr '\n' ' ')"
fi
echo "fairydust: $pass passed, $fail failed"
[ "$fail" = 0 ]
