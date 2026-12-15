#!/usr/bin/env bash
# topshelf/tools/compose-r2.sh - round-2 boards in topshelf/shots/ from the test-bed captures (test/r2-proof.sh, since retired; test/testbed.sh is the current test bed,
# test/shoot.sh r2bar r2charge r2notify r2panels vizstill). Every pixel is a real test-bed screenshot.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${TS_OUT:-$HOME/.cache/hyprbro/tmp/topshelf/out}"
SRC="$OUT/shots"
DST="$(dirname "$HERE")/shots"
TMP="${TMPDIR:-$HOME/.cache/hyprbro/tmp/topshelf}/compose2"
FONT=/usr/share/fonts/noto/NotoSans-Bold.ttf
FONTR=/usr/share/fonts/noto/NotoSans-Regular.ttf
BG='#0b0d12'
mkdir -p "$DST" "$TMP"

label() { magick -background "$BG" -fill "${3:-#e8ecf4}" -font "${4:-$FONT}" -pointsize "${2:-30}" label:"$1" \
    -bordercolor "$BG" -border 18x10 "$TMP/l-$5.png"; echo "$TMP/l-$5.png"; }
crop() { # src WxH+X+Y scale name
    magick "$SRC/$1.png" -crop "$2" +repage -filter point -resize "${3:-100}%" "$TMP/c-$4.png"; echo "$TMP/c-$4.png"; }
board() { local name=$1 title=$2 sub=$3; shift 3
    magick "$(label "$title" 40 '#e8ecf4' "$FONT" "$name-t")" "$(label "$sub" 22 '#8b93a7' "$FONTR" "$name-s")" "$@" \
        -background "$BG" -gravity west -append -bordercolor "$BG" -border 0x14 -resize '1600x>' -quality 90 "$DST/$name.webp"
    echo "$DST/$name.webp $(du -k "$DST/$name.webp" | cut -f1) KiB"; }
row() { magick "$@" -background "$BG" -gravity west -splice 16x0 -gravity center +append "$TMP/r-$RANDOM.png" && ls -t "$TMP"/r-*.png | head -1; }

# ---- jitter proof
if [ -f "$OUT/jitter-before.png" ] && [ -f "$OUT/jitter-after.png" ]; then
    python3 "$HERE/jitter-check.py" "$OUT/jitter-before.mp4" > "$TMP/jb.txt" || true
    python3 "$HERE/jitter-check.py" "$OUT/jitter-after.mp4" > "$TMP/ja.txt" || true
    board 50-island-jitter-proof "Island jitter: before / after" \
        "Same test bed, same burst: 30 volume events 40 ms apart (incl. 9%% and 100%%), then 30 brightness events. Frames spread over both bursts." \
        "$(label "BEFORE (round 1): $(grep -c JITTER "$TMP/jb.txt") of $(grep -c 'open run' "$TMP/jb.txt") open runs moved" 22 '#ff4545' "$FONT" jb)" \
        "$(magick "$OUT/jitter-before.png" -crop 800x640+0+0 +repage "$TMP/jbs.png"; echo "$TMP/jbs.png")" \
        "$(label "AFTER: $(grep -c steady "$TMP/ja.txt") of $(grep -c 'open run' "$TMP/ja.txt") open runs steady - geometry identical in every frame" 22 '#45da72' "$FONT" ja)" \
        "$(magick "$OUT/jitter-after.png" -crop 800x640+0+0 +repage "$TMP/jas.png"; echo "$TMP/jas.png")"
fi
[ -f "$OUT/jitter-after.mp4" ] && ffmpeg -v error -y -i "$OUT/jitter-after.mp4" \
    -vf "crop=900:64:510:0,fps=30,scale=900:-1:flags=lanczos" -loop 0 -quality 85 "$DST/51-island-steady.webp" && echo "$DST/51-island-steady.webp"

# ---- power button + battery skins (right end of the laptop bar, 2x)
R='780x56+1140+0'
if [ -f "$SRC/r2-power-full-send.png" ]; then
    parts=()
    for lv in full-send chill locked-in; do parts+=("$(label "$lv" 20 '#38d9de' "$FONT" "p$lv")" "$(crop "r2-power-$lv" "$R" 200 "p$lv")"); done
    board 60-power-button "Power button = Send level" "Bright with a neon halo at full-send, dim at chill, amber at locked-in. Click opens bro peace (Peace Out) when it exists, else Noctalia's session panel." "${parts[@]}"
fi
if [ -f "$SRC/r2-skin-segments-47.png" ]; then
    parts=()
    for skin in segments hearts potion; do
        parts+=("$(label "$skin: 47%% on battery · charging 82%% · 19%%" 20 '#38d9de' "$FONT" "s$skin")")
        for st in 47 chg 19; do parts+=("$(crop "r2-skin-$skin-$st" "$R" 200 "s$skin$st")"); done
    done
    board 61-battery-skins "Battery skins" "Glyph (battery / haloed bolt / plug) + skin + time left or time to full. 10%% per LED (the last one lit for the remainder); hearts in quarters; potion liquid = charge." "${parts[@]}"
fi
if [ -f "$OUT/charge.mp4" ]; then
    # the sweep in motion (every 8 s while charging), and a frame strip of one sweep (frames found by pixel diff)
    ffmpeg -v error -y -i "$OUT/charge.mp4" -vf "crop=260:56:1500:0,fps=20,scale=780:-1:flags=neighbor" -loop 0 -quality 85 \
        "$DST/62-charging-sweep.webp" && echo "$DST/62-charging-sweep.webp"
    rm -rf "$TMP/cf"; mkdir -p "$TMP/cf"
    ffmpeg -v error -i "$OUT/charge.mp4" -vf "crop=260:56:1500:0,fps=15" "$TMP/cf/f%03d.png"
    python3 - "$TMP/cf" "$TMP/sweep.png" <<'PY'
import glob, sys
import numpy as np
from PIL import Image
fs = sorted(glob.glob(sys.argv[1] + "/*.png"))
imgs = [np.asarray(Image.open(f).convert("RGB")).astype(int) for f in fs]
diff = [0] + [int(np.abs(imgs[i] - imgs[i - 1]).sum()) for i in range(1, len(imgs))]
# the longest run of consecutive changing frames after the first second = one sweep
best, cur, start = (0, 0), 0, 0
for i in range(15, len(diff)):
    if diff[i] > 1500:
        if cur == 0: start = i
        cur += 1
        if cur > best[1]: best = (start, cur)
    else:
        cur = 0
s0, n = best
pick = imgs[max(0, s0 - 1): s0 + n + 1][:14]
Image.fromarray(np.concatenate([p.astype(np.uint8) for p in pick], axis=0)).resize((520, 56 * len(pick) * 2), Image.NEAREST).save(sys.argv[2])
PY
    board 63-charging-strip "Charging sweep, frame by frame" "Every 8 s while charging (full-send; 24 s in chill; never in locked-in, idle or fullscreen) a highlight runs across the lit segments: ~12 frames, then the bar is still again." "$TMP/sweep.png"
fi

# ---- notifications
if [ -f "$SRC/r2-notify-queue.png" ]; then
    board 70-notifications "Notifications in the island" "Spring entrance, app icon, rainbow edge sweep, +N queue badge for bursts, CRITICAL stays until dismissed (x) / click opens. Toasts suppressed; Noctalia keeps the history." \
        "$(crop r2-notify-queue 1000x190+460+0 100 nq)" "$(crop r2-notify-critical 1000x190+460+0 100 nc)" "$(crop r2-notify-critical-held 1000x190+460+0 100 nh)"
fi
[ -f "$OUT/notify.mp4" ] && ffmpeg -v error -y -i "$OUT/notify.mp4" \
    -vf "crop=1000:190:460:0,fps=30,scale=1000:-1:flags=lanczos" -loop 0 -quality 80 "$DST/71-notification-spring.webp" && echo "$DST/71-notification-spring.webp"

# ---- panels before / after (only panels without personal data: Noctalia's network/home tabs show the real network
#      list, IP and account in the test bed, so they are left out; Top Shelf's panels show test-bed fixtures)
if [ -f "$SRC/r2-panel-stock-audio.png" ] && [ -f "$SRC/r2-panel-house-audio.png" ]; then
    board 80-panels-config "Noctalia's own panels: stock vs house config" "What config can reach (left stock, right house): sharper corners, smoked glass, a thin neon edge, bordered cards. What it can't: glow, gradients, square sliders, translucent rows, per-panel color." \
        "$(label 'control center, audio tab (zoomed)' 20 '#38d9de' "$FONT" pc1)" \
        "$(row "$(crop r2-panel-stock-audio 760x420+430+60 100 sa)" "$(crop r2-panel-house-audio 760x420+430+60 100 ha)")" \
        "$(label 'session panel' 20 '#38d9de' "$FONT" pc2)" \
        "$(row "$(crop r2-panel-stock-session 1520x240+200+420 50 ss)" "$(crop r2-panel-house-session 1520x240+200+420 50 hs)")"
fi
if [ -f "$SRC/r2-panel-new-audio.png" ]; then
    board 81-panels-replacements "Top Shelf panels (house style)" "Sharp neon-on-glass, LED sliders you click, deck rainbow accents. Audio opens from the volume widget, Wi-Fi from the network widget, the shelf from SUPER+X (one binds.lua line). Test-bed fixture data." \
        "$(row "$(crop r2-panel-new-audio 740x840+590+50 100 na)" "$(crop r2-panel-new-wifi 740x660+590+50 100 nw)" "$(crop r2-panel-new-shelf 740x760+590+50 100 nsh)")"
fi
