#!/usr/bin/env bash
# t_greeter_fixture.sh [OUT]: generate the greeter for a few bundled decks and panel sizes, render it in the
# offscreen Qt fixture (no SDDM, no compositor, no root) with dummy users, and check what can be checked:
# the keyframe has no backdrop (handover intact), the form shows deck art, a non-bundled deck gets no art,
# and a personal wallpaper path in the deck is never used.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")"); dropin=$(readlink -f "$here/../.."); decks=$(readlink -f "$dropin/../longboard/decks")
out=${1:-$(mktemp -d)}; mkdir -p "$out"; fails=0
ok() { echo "ok   $*"; }; bad() { echo "FAIL $*"; fails=$((fails + 1)); }
gen() { HYPRBRO_CONFIG="$out/nocfg" python3 "$dropin/greeter/gen_greeter.py" "$out/$1" --deck "$2" --size "$3" >/dev/null; }
gen golden "$decks/golden-era/deck.json" 1280x800
grep -q '^backdrop="assets/backdrop.jpg"' "$out/golden/theme.conf" && ok "bundled deck gets its art" || bad "no backdrop for golden-era"
python3 - "$decks/golden-era/deck.json" "$out/personal.json" <<'PY'
import json, sys; d = json.load(open(sys.argv[1])); d["name"] = "my-own"; d["wallpaper"] = "/home/someone/private.jpg"
json.dump(d, open(sys.argv[2], "w"))
PY
gen personal "$out/personal.json" 1280x800
grep -q '^backdrop=""' "$out/personal/theme.conf" && [ ! -e "$out/personal/assets/backdrop.jpg" ] \
    && ok "non-bundled deck: no art, personal wallpaper ignored" || bad "personal deck produced a backdrop"
gen compact "$decks/hellfire/deck.json" 1024x600
for spec in "golden 1280x800 error" "compact 1024x600 typed"; do
    set -- $spec
    python3 "$here/shoot.py" "$out/$1" "$out/$1-$3" "$2" "$3" /usr/share/sddm/faces/.face.icon || bad "fixture run $1 $3"
done
python3 - "$out" <<'PY' && ok "keyframe clean, form has art, error frame drawn" || fails=$((fails + 1))
import sys
from PIL import Image, ImageStat
o = sys.argv[1]
k = Image.open(o + "/golden-error-keyframe.png").convert("RGB"); f = Image.open(o + "/golden-error-error.png").convert("RGB")
corner = lambda im: ImageStat.Stat(im.crop((im.width - 200, 60, im.width - 20, 260))).stddev
assert max(corner(k)) < 1.0, ("keyframe corner not flat", corner(k))
assert max(corner(f)) > 3.0, ("form corner has no art", corner(f))
c = Image.open(o + "/compact-typed-typed.png")
assert c.size == (1024, 600)
PY
echo "$fails failure(s); frames in $out"; [ "$fails" = 0 ]
