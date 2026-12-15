#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# test/make-assets.sh OUTDIR - builds a fake "desktop" (for the lock animation's capture) from the
# synthetic drip test assets, and picks a wallpaper. Nothing personal ends up in test renders.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out=${1:?usage: make-assets.sh OUTDIR}
mkdir -p "$out"
a="$root/drip/assets"
if [ ! -f "$out/desk.png" ]; then
    magick "$a/bg.png" -resize 1920x1080^ -gravity center -extent 1920x1080 \
        \( -size 1920x40 xc:'rgba(14,16,22,0.92)' \) -gravity north -geometry +0+0 -composite \
        \( "$a/window-terminal.png" -resize 62% \( +clone -background black -shadow 60x14+0+10 \) +swap -background none -layers merge +repage \) \
            -gravity northwest -geometry +110+120 -composite \
        \( "$a/window-contract.png" -resize 58% \( +clone -background black -shadow 60x14+0+10 \) +swap -background none -layers merge +repage \) \
            -gravity northwest -geometry +930+330 -composite \
        -depth 8 "$out/desk.png"
fi
# Nested tests and capture scripts read wall.jpg from the generated fixture directory.
wallpaper="$root/longboard/decks/golden-era/wallpaper.jpg"
test -r "$wallpaper"
ln -sf -- "$wallpaper" "$out/wall.jpg"
# album art for the now-playing card: a generated gradient "cover"
if [ ! -f "$out/art.png" ]; then
    magick -size 512x512 gradient:'#ff4fd8-#3a1cff' \( -size 512x512 radial-gradient:'rgba(255,240,120,0.9)-none' \) -composite \
        -fill 'rgba(255,255,255,0.85)' -font DejaVu-Sans-Bold -pointsize 64 -gravity center -annotate +0+0 'BRO\nWAVE' -depth 8 "$out/art.png"
fi
echo "$out"
