#!/bin/bash
# zone/tools/make-shots.sh - offscreen strips of every saver (+ Peace Out) for zone/shots and peaceout/shots.
# Runs from `env -i` with a throwaway HOME; needs python3 + PIL. Usage: tools/make-shots.sh [--peace-only]
# Peace Out also gets the dial sweep (one circle at 60 fps): shots/dial-sweep-60fps.webp + dial-sweep-strip.webp.
set -euo pipefail
cd "$(dirname "$0")/../.."
REPO=$PWD
W="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/zone/shots-src"
mkdir -p "$W"
run() { env -i HOME="$W/home" XDG_STATE_HOME="$W/home/.local/state" XDG_CONFIG_HOME="$W/home/.config" PATH=/usr/bin LANG=C.UTF-8 nice -n 10 "$@"; }
declare -A TIMES=(
    [starfield]="1.2,20,54.5,56.5,58.2,60.1"
    [plasma]="1.5,12,35,55,57.5,60.1"
    [burnout]="3,14,26,38,57.8,60.1"
    [nightmarket]="1.2,3,20,45,59,60.1"
    [glitch]="3,24,42,52,55.5,60.1"
)
SAVERS="starfield plasma burnout nightmarket glitch"
[ "${1:-}" = --peace-only ] && SAVERS=""
for s in $SAVERS; do
    mkdir -p "$W/$s"
    run "$REPO/zone/build/hyprbro-zone" render "$s" --out "$W/$s" --size 1280x720 --times "${TIMES[$s]}" | tee "$W/$s.txt"
done
mkdir -p "$W/peace"
# Peace Out's send-off ends on Drop In's keyframe with the word: give the sandbox Drop In's wordmark, as its
# hooks/deck writes it (boot panel 1920x1080)
DS="$W/home/.local/state/hyprbro/dropin"
mkdir -p "$DS"
printf '{}\n' >"$W/deck.json"
printf '{"panel": {"width": 1920, "height": 1080}}\n' >"$W/rig.json"
run env HYPRBRO_RIG="$W/rig.json" python3 "$REPO/dropin/lib/dropin_common.py" entrance-conf "$W/deck.json" "$DS/wordmark.pgm" >"$DS/entrance.conf"
rm -rf "$W/peace/hover"
run env PEACEOUT_RENDER_HOVER=1 "$REPO/peaceout/build/hyprbro-peace" render --out "$W/peace" --size 1920x1080 | tee "$W/peace.txt"
python3 "$REPO/peaceout/tools/hover-webp.py" "$W/peace/hover" "$REPO/peaceout/shots/dial-sweep-60fps.webp" "$REPO/peaceout/shots/dial-sweep-strip.webp"
python3 - "$W" "$REPO" "$SAVERS" <<'PY'
import os, sys
from PIL import Image, ImageDraw
W, REPO, SAVERS = sys.argv[1], sys.argv[2], sys.argv[3].split()
def strip(files, out, w=320, cols=6, labels=None):
    ims = [Image.open(f).convert("RGB") for f in files]
    h = int(w * ims[0].size[1] / ims[0].size[0])
    rows = (len(ims) + cols - 1) // cols
    S = Image.new("RGB", (cols * w, rows * (h + 16)), (12, 13, 18))
    D = ImageDraw.Draw(S)
    for i, im in enumerate(ims):
        x, y = (i % cols) * w, (i // cols) * (h + 16)
        S.paste(im.resize((w, h), Image.LANCZOS), (x, y))
        D.text((x + 4, y + h + 2), labels[i] if labels else os.path.basename(files[i]), fill=(170, 176, 190))
    S.save(out, "WEBP", quality=82)
    print("shot:", out, os.path.getsize(out) // 1024, "KB")
for s in SAVERS:
    fs = sorted(os.path.join(W, s, f) for f in os.listdir(os.path.join(W, s)) if f.endswith(".png"))
    strip(fs, os.path.join(REPO, "zone/shots", f"{s}-strip.webp"), labels=[f"t = {os.path.basename(f)[len(s)+1:-4].lstrip('0') or '0'} s" for f in fs])
P = os.path.join(W, "peace")
Image.open(os.path.join(P, "menu-select-500ms.png")).convert("RGB").save(os.path.join(REPO, "peaceout/shots/menu.webp"), "WEBP", quality=86)
strip([os.path.join(P, f) for f in ["menu-in-050ms.png", "menu-in-100ms.png", "menu-in-160ms.png", "menu-in-240ms.png", "menu-in-340ms.png", "menu-in-900ms.png"]],
      os.path.join(REPO, "peaceout/shots/entrance-strip.webp"), labels=["50 ms", "100 ms", "160 ms", "240 ms", "340 ms", "settled"])
strip([os.path.join(P, f) for f in ["menu-hold-48.png", "menu-hold-96.png", "menu-holdout.png", "menu-closing.png", "menu-plain-bailed.png", "menu-select-058ms.png"]],
      os.path.join(REPO, "peaceout/shots/states-strip.webp"), labels=["hold 48%", "hold 96%", "holdout banner", "closing apps", "bailed (plain)", "selection spring"])
sl = ["sleep-0360ms.png", "sleep-0620ms.png", "sleep-1150ms.png"]
strip([os.path.join(P, f) for f in sl], os.path.join(REPO, "peaceout/shots/sleep-strip.webp"), w=640, cols=3,
      labels=[f[6:-6].lstrip("0") + " ms" for f in sl])
so = sorted(f for f in os.listdir(P) if f.startswith("sendoff"))
strip([os.path.join(P, f) for f in so], os.path.join(REPO, "peaceout/shots/sendoff-strip.webp"), cols=6,
      labels=[f[8:-6].lstrip("0") + " ms" if f[8:-6].lstrip("0") else "0 ms" for f in so])
PY
