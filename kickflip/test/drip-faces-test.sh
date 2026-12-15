#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# kickflip/test/drip-faces-test.sh — does Drip's burn keep playing on the cube face that turns away?
# Builds drip from the repo with patches/drip-burn-on-cube-faces.patch applied (in $TMPDIR, the repo is untouched),
# then runs the nested `dripfaces` scenario once with the live drip build and once with the patched one: the closed
# window's region on the turning face must show the burning window (detail) only with the patch.
set -uo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$here/.." && pwd)
export TMPDIR="${TMPDIR:-$HOME/.cache/hyprbro/tmp/kickflip}"
W="$TMPDIR/drip-faces"
mkdir -p "$W"
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
live="$HOME/.local/lib/hyprbro/drip/$(head -n1 "$HOME/.local/lib/hyprbro/drip/current" 2>/dev/null)"
[ -f "$live" ] || { log "no live drip build to compare with ($live)"; exit 3; }
src="$W/src"
if [ ! -f "$src/drip/build/hypr-drip.so" ]; then
    mkdir -p "$src" && (cd "$REPO" && git archive HEAD drip) | tar -x -C "$src"
    patch -p1 -d "$src" <"$here/patches/drip-burn-on-cube-faces.patch" >"$W/patch.log" 2>&1 || { log "patch failed: $(cat "$W/patch.log")"; exit 1; }
    log "building the patched drip (~1 min)..."
    nice -n 10 make -C "$src/drip" -j3 build >"$W/build.log" 2>&1 || { log "drip build failed (log: $W/build.log)"; exit 1; }
fi
score() { # drip.so outdir
    DRIP_SO="$1" KF_OUT="$2" nice -n 10 "$here/test/nested-test.sh" dripfaces >"$2.log" 2>&1
    cat "$2/dripfaces/fire-score.txt" 2>/dev/null || echo 0
}
score "$live" "$W/live" >/dev/null
score "$src/drip/build/hypr-drip.so" "$W/patched" >/dev/null
# the same frames of both runs, the closed window's region on face 1 while it turns away: the live build shows the
# wallpaper there (the window just vanished), the patched one the burning window
d=$(python3 -I - "$W/live/dripfaces/frames/drip-faces" "$W/patched/dripfaces/frames/drip-faces" <<'PY'
import glob, sys
from PIL import Image, ImageChops, ImageStat
a = sorted(glob.glob(sys.argv[1] + "/frame-*.png"))
b = sorted(glob.glob(sys.argv[2] + "/frame-*.png"))
vals = []
for fa, fb in list(zip(a, b))[1:7]:
    x, y = Image.open(fa).convert("L"), Image.open(fb).convert("L")
    w, h = x.size
    box = (int(w * 0.56), int(h * 0.08), int(w * 0.92), int(h * 0.42))
    vals.append(ImageStat.Stat(ImageChops.difference(x.crop(box), y.crop(box))).mean[0])
print(f"{sum(vals) / max(len(vals), 1):.1f}")
PY
)
log "live vs patched drip, the closed window's region on the turning face: mean difference $d/255 (frames 1-6)"
if python3 -c "import sys; sys.exit(0 if float('$d') > 8 else 1)"; then
    log "RESULT drip-faces: ok (only the patched drip keeps burning the window on the face that turns away; strips: $W/*/dripfaces/strip-drip-faces.png)"
else
    log "RESULT drip-faces: FAIL (difference $d/255)"; exit 1
fi
