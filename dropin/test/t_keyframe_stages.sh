#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_keyframe_stages.sh [WORKDIR]: every stage hands over on the same picture, the shared keyframe (ring +
# bloom + "BrOS", tools/keyframe.py). Compares, at 1920x1080 in the house palette:
#   splash   the final ring before Plymouth quits (plyshot, real engine, `hyprbro:handover` message)
#   entrance its first frame (offscreen self-test with the wordmark PGM hooks/deck would write)
#   greeter  its first frame (NESTED=1: sddm-greeter-qt6 --test-mode in nested Hyprland, the keyframe held,
#            the idle pointer hidden)
#   peaceout its send-off end frame, if its own test left one (read only; PEACEOUT_FRAME=... to point at it)
# Metrics over the center square (ring + bloom, 0.5 S) and the word box; zone's thresholds: center mean
# <= 2/255 and p99 <= 20/255; word box mean <= 3/255. Plus splash <-> greeter and splash <-> entrance pairs.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
dropin=$(dirname "$here")
W=${1:-${TMPDIR:-/var/tmp}/dropin-t-keyframes}
mkdir -p "$W"; W=$(readlink -f "$W")
H=$W/home; mkdir -p "$H"/{.config/hyprbro,.cache,.local/share,.local/state}
printf '{}\n' > "$W/deck.json"                       # house palette, no user overrides
run() { env -i PATH=/usr/bin HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_CACHE_HOME="$H/.cache" \
        XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" HYPRBRO_CONFIG="$H/.config/hyprbro" \
        TMPDIR="$W" "$@"; }
fails=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }

run python3 "$dropin/tools/keyframe.py" 1920x1080 "$W/ref.png" >/dev/null || { bad "reference"; exit 1; }

# splash: the real engine, the handover message, the final frame before the normal quit (in exact time: on a
# busy computer the message came two seconds late, and the last frame was halfway)
make -s -C "$dropin/tools/plyshot" >/dev/null
rm -rf "$W/theme" "$W/ply"
run python3 "$dropin/plymouth/gen_plymouth.py" "$W/theme" --deck "$W/deck.json" --size 1920x1080 \
    --install-dir /usr/share/plymouth/themes/hyprbro >/dev/null
run PLYSHOT_EXACT=1 "$dropin/tools/plyshot/render.sh" "$W/theme" "$W/ply" orbit boot 1920x1080 5 4 "2.5:message:hyprbro:handover" >/dev/null
n=$(wc -l < "$W/ply/frames.txt")
ffmpeg -loglevel error -y -f rawvideo -pixel_format bgra -video_size 1920x1080 -i "$W/ply/frames.rgba" \
    -vf "select=eq(n\,$((n - 1)))" -frames:v 1 "$W/splash.png"

# entrance: frame 0 with the PGM the deck hook writes
make -s -C "$dropin/entrance" >/dev/null
run python3 "$dropin/lib/dropin_common.py" entrance-conf "$W/deck.json" "$W/wordmark.pgm" > "$W/entrance.conf"
rm -rf "$W/ent"
run "$dropin/entrance/build/hyprbro-entrance" --config "$W/entrance.conf" --selftest "$W/ent" --size 1920x1080 \
    --fps 10 --mode iris --send full-send >/dev/null
magick "$W/ent/000.ppm" "$W/entrance.png"

frames=(splash entrance)
if [ "${NESTED:-0}" = 1 ] && command -v sddm-greeter-qt6 >/dev/null; then
    rm -rf "$W/greeter" "$W/g"
    run python3 "$dropin/greeter/gen_greeter.py" "$W/greeter" --deck "$W/deck.json" --size 1920x1080 >/dev/null
    sed -i 's/^hold_ms=.*/hold_ms=8000/; s/^ambient=.*/ambient="false"/' "$W/greeter/theme.conf"
    NESTED_CFG=nested-nocursor.lua TMPDIR="$W" timeout 60 "$dropin/tools/nested/greeter-test.sh" \
        "$W/greeter" "$W/g" "3.5" >/dev/null 2>&1
    if [ -f "$W/g/00-3.5s.png" ]; then cp "$W/g/00-3.5s.png" "$W/greeter.png"; frames+=(greeter); else bad "greeter shot"; fi
fi
po=${PEACEOUT_FRAME:-${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/peaceout/render-test/sendoff-1600ms.png}
if [ -f "$po" ]; then cp "$po" "$W/peaceout.png"; frames+=(peaceout); else echo "skip peaceout (no $po)"; fi

python3 -I - "$W" "${frames[@]}" <<'PY' || fails=$((fails + $?))
import sys, numpy as np
from PIL import Image
W, names = sys.argv[1], sys.argv[2:]
ld = lambda n: np.asarray(Image.open("%s/%s.png" % (W, n)).convert("RGB")).astype(np.float64)
ref = ld("ref")
h, w = ref.shape[:2]; S = min(w, h); cy, cx = h // 2, w // 2
c = int(0.25 * S)
center = (slice(cy - c, cy + c), slice(cx - c, cx + c))
word = (slice(cy - int(0.035 * S), cy + int(0.035 * S)), slice(cx - int(0.07 * S), cx + int(0.07 * S)))
bad = 0
imgs = {n: ld(n) for n in names}
for n, im in imgs.items():
    if im.shape != ref.shape:
        print("FAIL %s: size %s" % (n, im.shape)); bad += 1; continue
    d = np.abs(im - ref)
    m, p99, wm = d[center].mean(), np.percentile(d[center], 99), d[word].mean()
    good = m <= 2.0 and p99 <= 20.0 and wm <= 3.0
    if n == "peaceout" and not good:
        print("note %s vs keyframe: center mean %.2f p99 %.1f, word box %.2f /255 (not dropin's: see REQUESTS)" % (n, m, p99, wm))
        continue
    bad += not good
    print("%s %s vs keyframe: center mean %.2f p99 %.1f, word box %.2f /255" % ("ok  " if good else "FAIL", n, m, p99, wm))
for a, b in (("splash", "greeter"), ("splash", "entrance")):
    if a in imgs and b in imgs:
        d = np.abs(imgs[a] - imgs[b])
        m, p99, wm = d[center].mean(), np.percentile(d[center], 99), d[word].mean()
        good = m <= 2.0 and p99 <= 20.0 and wm <= 3.0
        bad += not good
        print("%s %s <-> %s: center mean %.2f p99 %.1f, word box %.2f /255" % ("ok  " if good else "FAIL", a, b, m, p99, wm))
sys.exit(bad)
PY
crops=()
for f in ref "${frames[@]}"; do
    magick "$W/$f.png" -gravity center -crop 480x300+0+0 +repage -gravity south -background '#14161c' -splice 0x22 \
        -fill '#e8ecf4' -pointsize 14 -annotate +0+3 "$f" "$W/crop-$f.png"
    crops+=("$W/crop-$f.png")
done
magick "${crops[@]}" +append "$W/compare.png" && echo "     side by side: $W/compare.png (ref ${frames[*]})"
echo "$fails failure(s)"
exit $fails
