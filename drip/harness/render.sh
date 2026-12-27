#!/bin/bash
# Render the burn effect offscreen and produce images you can look at.
#
#   harness/render.sh [options]
#     --window terminal|contract   test window (default terminal)
#     --only surface|flames|particles   render a single pass (default: all)
#     --seed S        per-window randomness (default 0.37)
#     --frames N      frames in the contact sheet (default 12)
#     --effect E      burn (default) scatter glitch-out stardust liquid portal glitch spiral smoke slime shatter unravel eclipse daybreak silk sleeve pour nightcap weave
#     --force F       Shatter force 0..1 (0 calm, 0.5 punchy, 1 violent)
#     --combo N       Slime cut count, 1–3
#     --fire F        burn colors: inferno (default) spirit hellfire palette rainbow or quoted hex stops
#     --quality Q     1 = full-send, 0.5 = chill;  --opacity/--radius/--power: window look for drop-ins
#     --noglass       drop-ins: skip the blurred-glass background emulation
#     --name NAME     output folder name under out/ (default: <window>-<only>-<seed>)
#     --video         also render 54 frames to out/NAME/burn.mp4 and burn.gif (1.8 s at 30 fps)
#     --bench         print GPU+CPU ms per pass on this machine (Iris Xe) and exit
#     --progress P    render one frame at progress P to out/NAME/single.png (full resolution)
#
# Outputs: out/NAME/sheet.png (contact sheet with progress labels, 1920x1080 frames scaled down),
#          out/NAME/f_XX.png (each frame at 960x540), plus single.png / burn.mp4 when asked.
set -euo pipefail
cd "$(dirname "$0")/.."
WIN=terminal; ONLY=all; SEED=0.37; FRAMES=12; NAME=""; VIDEO=0; BENCH=0; PROG=""; EFFECT=burn; FIRE=inferno; EXTRA=()
while [ $# -gt 0 ]; do
    case "$1" in
        --window) WIN=$2; shift 2;; --only) ONLY=$2; shift 2;; --seed) SEED=$2; shift 2;;
        --frames) FRAMES=$2; shift 2;; --name) NAME=$2; shift 2;; --video) VIDEO=1; shift;;
        --bench) BENCH=1; shift;; --progress) PROG=$2; shift 2;;
        --effect) EFFECT=$2; shift 2;; --fire) FIRE=$2; shift 2;;
        --quality|--opacity|--radius|--power|--duration|--smoke-theme|--combo|--force|--impact|--camera-angle) EXTRA+=("$1" "$2"); shift 2;; --noglass|--less-motion) EXTRA+=("$1"); shift;;
        *) echo "unknown option $1"; exit 1;;
    esac
done
case "$EFFECT" in pebbles) EFFECT=spiral ;; ink) EFFECT=smoke ;; esac
# The installed desktop already has this exact renderer. Keep raw inputs
# in the preview cache alongside the result, outside the read-only release.
renderer=${XDG_DATA_HOME:-$HOME/.local/share}/hyprbro/drip/preview-harness
if [[ -n ${DRIP_OUT_DIR:-} && -x $renderer ]]; then
    mkdir -p "$DRIP_OUT_DIR"
    raw=$(mktemp -d "$DRIP_OUT_DIR/.inputs.XXXXXXXX")
    trap 'rm -rf -- "$raw"' EXIT
else
    make -s harness >&2
    renderer=build/harness
    raw=build/assets
    mkdir -p "$raw"
fi
case "$WIN" in
    terminal) WPNG=assets/window-terminal.png; BOX=410,300,1100,660;;
    contract) WPNG=assets/window-contract.png; BOX=460,250,1000,720;;
    *) echo "unknown window $WIN"; exit 1;;
esac
WSIZE=$(magick "$WPNG" -format '%wx%h' info:)
WRAW=$raw/$(basename "$WPNG" .png).rgba
[ "$WRAW" -nt "$WPNG" ] || magick "$WPNG" -depth 8 "rgba:$WRAW"
BGRAW=$raw/bg.rgba
[ "$BGRAW" -nt assets/bg.png ] || magick assets/bg.png -depth 8 "rgba:$BGRAW"
ARGS=(--window "$WRAW" --wsize "$WSIZE" --bg "$BGRAW" --fb 1920x1080 --box "$BOX" --seed "$SEED" --scale 1.5 --effect "$EFFECT" --fire "$FIRE" "${EXTRA[@]}")
if [[ $EFFECT == weave && -f ${HYPRBRO_DECK:-} ]]; then
    palette=$(jq -er '.palette.rainbow | select(type == "array" and length >= 2) | .[:8] | join(" ")' "$HYPRBRO_DECK" 2>/dev/null || true)
    [[ -z $palette ]] || ARGS+=(--palette "$palette")
fi
[ "$ONLY" != all ] && ARGS+=(--only "$ONLY")
if [ "$BENCH" = 1 ]; then "$renderer" "${ARGS[@]}" --bench; exit 0; fi
NAME=${NAME:-$EFFECT-$WIN-$ONLY-$SEED}
if [[ ! $NAME =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then echo "invalid preview name" >&2; exit 1; fi
OUT=${DRIP_OUT_DIR:-out}/$NAME
rm -rf "$OUT"; mkdir -p "$OUT/raw"
if [ -n "$PROG" ]; then
    "$renderer" "${ARGS[@]}" --out "$OUT/raw" --progress "$PROG"
    magick -size 1920x1080 -depth 8 "rgba:$OUT/raw/frame_000.rgba" "$OUT/single.png"
    rm -rf "$OUT/raw"; echo "$OUT/single.png"; exit 0
fi
"$renderer" "${ARGS[@]}" --out "$OUT/raw" --frames "$FRAMES"
LABELS=()
for ((i = 0; i < FRAMES; i++)); do
    f=$(printf '%03d' $i)
    p=$(python3 -c "print(f'{$i/max(1,$FRAMES-1):.2f}')")
    magick -size 1920x1080 -depth 8 "rgba:$OUT/raw/frame_$f.rgba" -resize 960x540 "$OUT/f_$(printf '%02d' $i).png"
    LABELS+=(-label "p=$p" "$OUT/f_$(printf '%02d' $i).png")
done
magick montage "${LABELS[@]}" -tile 4x -geometry 480x270+4+4 -background '#222' -fill white -font DejaVu-Sans -pointsize 16 "$OUT/sheet.png"
if [ "$VIDEO" = 1 ]; then
    rm -f "$OUT"/raw/*
    case "$EFFECT" in burn) VF=54 ;; scatter) VF=33 ;; glitch-out) VF=17 ;; stardust) VF=27 ;; liquid) VF=30 ;; portal) VF=26 ;; glitch) VF=15 ;; spiral) VF=29 ;; smoke) VF=26 ;; slime) VF=24 ;; shatter) VF=27 ;; weave) VF=35 ;; unravel) VF=33 ;; eclipse) VF=44 ;; daybreak) VF=33 ;; silk) VF=20 ;; sleeve) VF=42 ;; *) VF=30 ;; esac
    "$renderer" "${ARGS[@]}" --out "$OUT/raw" --frames "${VFRAMES:-$VF}"   # 30 fps, real time
    for f in "$OUT"/raw/frame_*.rgba; do magick -size 1920x1080 -depth 8 "rgba:$f" -resize 960x540 "${f%.rgba}.png"; done
    ffmpeg -loglevel error -y -framerate 30 -i "$OUT/raw/frame_%03d.png" -c:v libx264 -pix_fmt yuv420p -crf 18 "$OUT/$EFFECT.mp4"
    ffmpeg -loglevel error -y -framerate 30 -i "$OUT/raw/frame_%03d.png" -vf "scale=640:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" "$OUT/$EFFECT.gif"
fi
rm -rf "$OUT/raw"
echo "$OUT/sheet.png"
