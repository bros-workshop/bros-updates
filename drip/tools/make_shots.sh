#!/usr/bin/env bash
# tools/make_shots.sh - refresh drip/shots/: one strip per effect (6 moments, cropped around the window), plus the
# burn's fire variants side by side. Offscreen (harness), small WebP files for the integrator / README.
#   tools/make_shots.sh [effect...]      (default: all)
set -euo pipefail
cd "$(dirname "$0")/.."
make -s harness >&2
mkdir -p shots build/assets
T=${TMPDIR:-/tmp}/drip-shots.$$
mkdir -p "$T"
trap 'rm -rf "$T"' EXIT
for w in terminal contract; do
    [ "build/assets/window-$w.rgba" -nt "assets/window-$w.png" ] || magick "assets/window-$w.png" -depth 8 "rgba:build/assets/window-$w.rgba"
done
[ build/assets/bg.rgba -nt assets/bg.png ] || magick assets/bg.png -depth 8 "rgba:build/assets/bg.rgba"

strip() { # name effect window seed "p1 p2 ..." [extra harness args...]
    local name=$1 fx=$2 win=$3 seed=$4 ps=$5; shift 5
    local box ws crop
    case $win in
        terminal) box=410,300,1100,660; crop=1500x980+210+90 ;;
        contract) box=460,250,1000,720; crop=1460x1020+230+40 ;;
    esac
    ws=$(magick "assets/window-$win.png" -format '%wx%h' info:)
    local files=() i=0
    for p in $ps; do
        build/harness --window "build/assets/window-$win.rgba" --wsize "$ws" --bg build/assets/bg.rgba --fb 1920x1080 --box "$box" \
            --scale 1.5 --seed "$seed" --effect "$fx" --progress "$p" --out "$T" "$@" >/dev/null 2>&1
        magick -size 1920x1080 -depth 8 "rgba:$T/frame_000.rgba" -crop "$crop" +repage -resize 400x "$T/$name-$i.png"
        files+=(-label "p=$p" "$T/$name-$i.png")
        i=$((i + 1))
    done
    magick montage "${files[@]}" -tile "${i}x1" -geometry +3+3 -background '#15161c' -fill '#cfd3dc' -font DejaVu-Sans -pointsize 13 \
        "$T/$name.png"
    magick "$T/$name.png" -quality 82 "shots/$name.webp"
    echo "shots/$name.webp"
}

want() { [ $# -eq 0 ] || [[ " $* " == *" $1 "* ]]; }
ALL=("$@")
sel() { [ ${#ALL[@]} -eq 0 ] && return 0; local x; for x in "${ALL[@]}"; do [ "$x" = "$1" ] && return 0; done; return 1; }

sel stardust && strip stardust-dark stardust terminal 0.37 "0.06 0.2 0.32 0.45 0.62 0.8"
sel stardust && strip stardust-light stardust contract 0.62 "0.06 0.2 0.32 0.45 0.62 0.8"
sel liquid && strip liquid liquid contract 0.62 "0.08 0.2 0.32 0.45 0.62 0.85"
sel portal && strip portal portal terminal 0.37 "0.07 0.18 0.32 0.5 0.66 0.78"
sel glitch && strip glitch glitch terminal 0.37 "0.06 0.2 0.36 0.5 0.64 0.9"
sel burn && strip burn-inferno burn contract 0.37 "0.05 0.2 0.35 0.5 0.66 0.85"
sel scatter && strip scatter scatter contract 0.5 "0.05 0.2 0.32 0.45 0.6 0.8"
sel glitch-out && strip glitch-out glitch-out terminal 0.37 "0.1 0.3 0.45 0.58 0.7 0.84"
if sel fire; then
    for f in inferno spirit hellfire palette; do
        strip "fire-$f" burn contract 0.37 "0.35" --fire "$f" >/dev/null
    done
    magick montage -label inferno "$T/fire-inferno-0.png" -label spirit "$T/fire-spirit-0.png" -label hellfire "$T/fire-hellfire-0.png" \
        -label palette "$T/fire-palette-0.png" -tile 4x1 -geometry +3+3 -background '#15161c' -fill '#cfd3dc' -font DejaVu-Sans -pointsize 13 "$T/fire.png"
    magick "$T/fire.png" -quality 82 shots/fire-variants.webp
    rm -f shots/fire-inferno.webp shots/fire-spirit.webp shots/fire-hellfire.webp shots/fire-palette.webp
    echo shots/fire-variants.webp
fi
