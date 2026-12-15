#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# peaceout/test/render.sh (make test) - offscreen frames of the menu and the send-off; the last send-off frame
# must be Drop In's keyframe (the frame Plymouth's shutdown splash and the greeter start from).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
W="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/peaceout/render-test"
mkdir -p "$W"
# Drop In's keyframe word, exactly as its hooks/deck writes it (entrance.conf + wordmark.pgm in the state dir),
# for a 1920x1080 boot panel (fixture rig): the send-off's last beat draws it inside the ring
DS="$W/home/.local/state/hyprbro/dropin"
rm -rf "$DS"; mkdir -p "$DS"
printf '{}\n' >"$W/deck.json"
printf '{"panel": {"width": 1920, "height": 1080}}\n' >"$W/rig.json"
env -i HOME="$W/home" XDG_STATE_HOME="$W/home/.local/state" XDG_CONFIG_HOME="$W/home/.config" PATH=/usr/bin \
    HYPRBRO_RIG="$W/rig.json" python3 ../dropin/lib/dropin_common.py entrance-conf "$W/deck.json" "$DS/wordmark.pgm" \
    >"$DS/entrance.conf" || exit 1
grep -q '^wordmark_ref=1080$' "$DS/entrance.conf" || { echo "FAIL Drop In wrote no wordmark"; cat "$DS/entrance.conf"; exit 1; }
env -i HOME="$W/home" XDG_STATE_HOME="$W/home/.local/state" XDG_CONFIG_HOME="$W/home/.config" PATH=/usr/bin \
    nice -n 10 build/hyprbro-peace render --out "$W" --size 1920x1080 || exit 1
n=$(find "$W" -maxdepth 1 -name '*.png' | wc -l)
[ "$n" -ge 25 ] && echo "PASS $n frames" || { echo "FAIL only $n frames"; exit 1; }
# the last frame = Drop In's keyframe WITH the word (Plymouth's splash and the greeter carry on from it)
python3 ../zone/test/keyframe_match.py "$W/sendoff-1600ms.png" || exit 1
# sleep: the same switch-off ends black (no ring) with "sweet dreams, BrOS." where the dot went out
python3 - "$W/sleep-1150ms.png" <<'PY' || exit 1
import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("L")).astype(float)
h = a.shape[0]
band = a[int(h * .5):int(h * .6)]
text = int((band > 70).sum())
ok = a.mean() < 3 and text > 150 and (a[: int(h * .45)] > 40).sum() == 0
print(("PASS" if ok else "FAIL") + " sleep-1150ms.png: mean %.2f/255, line pixels %d, no ring" % (a.mean(), text))
sys.exit(0 if ok else 1)
PY
# without Drop In's wordmark (Drop In not installed): the send-off ends on the bare ring, nothing missing
N="$W/no-dropin"
rm -rf "$N"; mkdir -p "$N"
env -i HOME="$N/home" XDG_STATE_HOME="$N/home/.local/state" XDG_CONFIG_HOME="$N/home/.config" PATH=/usr/bin \
    nice -n 10 build/hyprbro-peace render --out "$N" --size 1920x1080 >/dev/null 2>&1 || exit 1
python3 ../zone/test/keyframe_match.py --no-word "$N/sendoff-1600ms.png" | sed 's/^\(PASS\|FAIL\) /\1 no Drop In: /' || exit 1
