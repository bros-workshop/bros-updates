#!/usr/bin/env bash
# topshelf/tools/compose-shots.sh - build the concept boards in topshelf/shots/ from a test-bed capture run
# (test/shoot.sh). Every pixel in the boards is a real screenshot of the nested test bed; only the labels and the
# layout of the board are added here.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${1:-$HOME/.cache/hyprbro/tmp/topshelf/out/shots}"
VID="${2:-$HOME/.cache/hyprbro/tmp/topshelf/out/morph.mp4}"
DST="$(dirname "$HERE")/shots"
TMP="${TMPDIR:-$HOME/.cache/hyprbro/tmp/topshelf}/compose"
FONT=/usr/share/fonts/noto/NotoSans-Bold.ttf
FONTR=/usr/share/fonts/noto/NotoSans-Regular.ttf
mkdir -p "$DST" "$TMP"
BG='#0b0d12'

label() { # text size color -> png on stdout path
    magick -background "$BG" -fill "${3:-#e8ecf4}" -font "${4:-$FONT}" -pointsize "${2:-30}" label:"$1" \
        -bordercolor "$BG" -border 18x10 "$TMP/l-$5.png"
    echo "$TMP/l-$5.png"
}
strip() { # src height -> cropped top strip
    magick "$SRC/$1.png" -crop "1920x$2+0+0" +repage "$TMP/s-$1.png"; echo "$TMP/s-$1.png"
}
# whole-screen context shots: everything below the bar is blurred (the test terminals show machine details)
thumb() {
    magick "$SRC/$1.png" \( +clone -crop 1920x1010+0+70 +repage -blur 0x18 \) -geometry +0+70 -composite \
        -resize 50% "$TMP/t-$1.png"
    echo "$TMP/t-$1.png"
}

board() { # name title subtitle parts...
    local name=$1 title=$2 sub=$3; shift 3
    magick "$(label "$title" 40 '#e8ecf4' "$FONT" "$name-t")" "$(label "$sub" 22 '#8b93a7' "$FONTR" "$name-s")" "$@" \
        -background "$BG" -gravity west -append -bordercolor "$BG" -border 0x14 \
        -resize '1600x>' -quality 88 "$DST/$name.webp"
    echo "$DST/$name.webp $(du -k "$DST/$name.webp" | cut -f1) KiB"
}

# ---- baseline: stock Noctalia bar on the laptop panel and a 1920 px monitor
board 00-today "The stock Noctalia bar" \
    "Stock configuration in the same test bed. Laptop panel (1280 px logical at 1.5x) on top, 1920 px monitor below. Media title and active window collide on the laptop." \
    "$(strip profile-current 62)" "$(strip profile-current-wide 42)"

# ---- concept A: HUD
board 10-concept-a-hud "A · HUD meters" \
    "Always-on instrument rack: LED meters for CPU/GPU/RAM/temp/disk/swap, net + real watts sparklines, battery with time left, Send level chip. No island." \
    "$(label 'laptop panel - compact stack style' 20 '#38d9de' "$FONT" a1)" "$(strip profile-hud 62)" \
    "$(label '1920 px monitor - inline LED style with sparklines' 20 '#38d9de' "$FONT" a2)" "$(strip profile-hud-wide 42)" \
    "$(label 'whole screen (laptop panel)' 20 '#38d9de' "$FONT" a3)" "$(thumb profile-hud)"

# ---- concept B: island
board 20-concept-b-island "B · The island" \
    "Minimal bar; the center pill morphs for volume, brightness, tracks, notifications, charging, recording, timers, Send and deck changes, then folds back. (Cards below were captured over the Cockpit layout - same island.)" \
    "$(strip profile-island 62)" \
    "$(label 'volume - mid-morph (90 ms) and open' 20 '#38d9de' "$FONT" b1)" "$(strip isl-volume-mid 62)" "$(strip isl-volume 62)" \
    "$(label 'brightness / mute / charging' 20 '#38d9de' "$FONT" b2)" "$(strip isl-brightness 62)" "$(strip isl-mute 62)" "$(strip isl-plugged 62)" \
    "$(label 'track change, notification (drop below the bar)' 20 '#38d9de' "$FONT" b3)" "$(strip isl-media 165)" "$(strip isl-notify 165)" \
    "$(label 'recording, Send level, deck, timer' 20 '#38d9de' "$FONT" b4)" "$(strip isl-rec 62)" "$(strip isl-send 62)" "$(strip isl-deck 62)" "$(strip isl-timer 62)"

# ---- concept C: cockpit (recommended)
board 30-concept-c-cockpit "C · Cockpit (recommended default)" \
    "HUD meters on the flanks + the island in the middle (OSD and toasts drop out of the shelf). Compact stack on the laptop, roomy LEDs on big monitors." \
    "$(label 'laptop panel' 20 '#38d9de' "$FONT" c1)" "$(strip profile-cockpit 62)" \
    "$(label '1920 px monitor' 20 '#38d9de' "$FONT" c2)" "$(strip profile-cockpit-wide 42)" \
    "$(label 'an event: the center morphs (volume, track change)' 20 '#38d9de' "$FONT" c3)" "$(strip isl-volume 62)" "$(strip isl-media 165)" \
    "$(label 'deck follows: blue Spirit Fire deck / Send locked-in (meters frozen + dimmed)' 20 '#38d9de' "$FONT" c4)" \
    "$(strip variant-spirit 62)" "$(strip variant-locked-in 62)" \
    "$(label 'whole screen (laptop panel)' 20 '#38d9de' "$FONT" c5)" "$(thumb profile-cockpit)"

# ---- the morph in motion (animated WebP, top strip of the recording)
if [ -f "$VID" ]; then
    ffmpeg -v error -y -i "$VID" -vf "crop=1920:190:0:0,fps=15,scale=1280:-1:flags=lanczos" -loop 0 -quality 80 \
        "$DST/40-island-morph.webp"
    echo "$DST/40-island-morph.webp $(du -k "$DST/40-island-morph.webp" | cut -f1) KiB"
fi
