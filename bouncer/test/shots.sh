#!/bin/bash
# test/shots.sh RENDER_DIR [NESTED_DIR] - builds bouncer/shots/*.webp from render-test frames (production
# binary: no TEST banner) and, if given, the nested real-compositor recordings. Small, a handful.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
R=${1:?render dir}
N=${2:-}
S=shots
mkdir -p "$S"
q=(-quality 82 -define webp:method=6)
grid() { # out cols tile_w frames...
    local out=$1 cols=$2 w=$3; shift 3
    magick montage "$@" -tile "${cols}x" -geometry "${w}x+3+3" -background '#101114' miff:- | magick - "${q[@]}" "$S/$out"
}
grid 01-crt-lock-strip.webp 4 480 "$R"/lock-crt-{0000,0120,0220,0280,0400,0500,0800,1140}.png
grid 02-crt-unlock-strip.webp 4 480 "$R"/unlock-fade-crt-120.png "$R"/reveal-crt-{0050,0160,0280,0400,0460,0620,1000}.png
magick "$R/scene-crt-shimmer1.png" -resize 1280x "${q[@]}" "$S/03-scene-crt.webp"
magick "$R/password-crt.png" -resize 1280x "${q[@]}" "$S/04-password-gems.webp"
crop() { magick "$1" -crop 900x190+510+870 +repage miff:-; }
strip() { # out frames...
    local out=$1; shift
    local f tmp=()
    for f in "$@"; do crop "$f" >"$S/.c$(( ${#tmp[@]} )).miff"; tmp+=("$S/.c$(( ${#tmp[@]} )).miff"); done
    magick "${tmp[@]}" -append -resize 70% "${q[@]}" "$S/$out"
    rm -f "${tmp[@]}"
}
strip_wide() { # out frames... (the slider area, a little taller for the snap ring)
    local out=$1; shift
    local f tmp=() i=0
    for f in "$@"; do magick "$f" -crop 1100x260+410+830 +repage "$S/.w$i.miff"; tmp+=("$S/.w$i.miff"); i=$((i + 1)); done
    magick "${tmp[@]}" -append -resize 60% "${q[@]}" "$S/$out"
    rm -f "${tmp[@]}"
}
strip_wide 13-neon-slider-idle-drag-snap.webp "$R"/scene-crt-shimmer{0,1,2}.png "$R"/slide-crt-{25,60,95}.png "$R"/snap-crt-{020,160,280}.png
[ -f "$R/classic/slide-crt-60.png" ] && strip_wide 14-slider-classic-vs-neon.webp "$R/classic/slide-crt-60.png" "$R/slide-crt-60.png"
strip 05-gems-typing.webp "$R"/gems-crt-hex-{0030,0100,0200,0300,0500,1600}.png
strip 06-gems-backspace-clear-wrong-success.webp "$R"/gems-crt-hex-{2120,3140,5660,8080,8200}.png
strip 07-glyph-styles-hex-diamond-dot.webp "$R"/gems-crt-hex-1600.png "$R"/gems-crt-diamonds-1600.png "$R"/gems-crt-dots-1600.png
grid 08-glass-lock-strip.webp 4 480 "$R"/lock-glass-{0000,0120,0250,0400,0600}.png "$R"/scene-glass-shimmer1.png "$R"/password-glass.png "$R"/reveal-glass-0160.png
magick "$R/clockonly-crt.png" -resize 960x "${q[@]}" "$S/09-clock-only-monitor.webp"
if [ -n "$N" ]; then
    # real compositor (nested Hyprland, test build - hence the red TEST banner): CRT unlock, recorded at 30 fps
    # shellcheck disable=SC2046  # the frame list is meant to split
    [ -d "$N/revealrec/rec-crt" ] && grid 10-real-hyprland-crt-unlock.webp 4 400 $(ls "$N"/revealrec/rec-crt/f0{18,20,22,24,26,28,30,32,34,36,38,42}.png 2>/dev/null)
    [ -f "$N/multi/10-main.png" ] && grid 11-real-hyprland-multimonitor.webp 3 480 "$N/multi/10-main.png" "$N/multi/11-other.png" "$N/multi/20-hotplugged.png"
    [ -f "$N/plain/10-plain.png" ] && magick "$N/plain/10-plain.png" -resize 960x "${q[@]}" "$S/12-real-hyprland-plain-bail.webp"
fi
ls -la "$S"
