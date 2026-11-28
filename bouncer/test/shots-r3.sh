#!/bin/bash
# test/shots-r3.sh - round 3 shots, rendered offscreen with the production binary (no test banner) and assembled
# into shots/30-*.webp. Before/after rows need the round-2 binary: R2BIN=path/to/round-2/build/bouncer (build it
# from `git archive 3c0192e bouncer` in a scratch dir). Needs test/make-assets.sh assets and ImageMagick.
# Writes only to $W (scratch) and shots/.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
COMP=$PWD
W=${W:-$HOME/.cache/hyprbro/tmp/bouncer/shots-r3}
A=${A:-$HOME/.cache/hyprbro/tmp/bouncer/assets}
S=$COMP/shots
mkdir -p "$W" "$S"
B=$COMP/build/bouncer
R2BIN=${R2BIN:-}
export HYPRBRO_DECK=${HYPRBRO_DECK:-$HOME/.local/state/hyprbro/deck.json}
export XDG_CACHE_HOME=$W/cache BOUNCER_CONFIG=/dev/null
MEDIA="Midnight City|M83|$A/art.png"
rt() { "$B" render-test --out "$W" "$@" >/dev/null 2>&1; }
rt2() { "$R2BIN" render-test --out "$W" "$@" >/dev/null 2>&1; }
webp() { magick "$1" -quality "${3:-80}" "$S/$2"; }
# a caption bar on top of one column (in place)
cap() { magick "$1" -gravity northwest -background '#0b0d12' -fill '#c9d3e6' -font DejaVu-Sans -pointsize "${3:-22}" \
    -splice 0x36 -annotate +14+6 "$2" "$1"; }

# --- 30: the password step in both voices (rows: each state; left bro, right plain)
rt --only copy --background monolith --capture "$A/desk.png" --name bro
rt --only copy --background monolith --capture "$A/desk.png" --name plain --copy plain
rows=() prow=()
for st in prompt checking caps empty wrong tries cooldown; do
    magick "$W/bro-$st.png" -crop 1240x250+340+830 +repage "$W/cb-$st.png"
    magick "$W/plain-$st.png" -crop 1240x250+340+830 +repage "$W/cp-$st.png"
    rows+=("$W/cb-$st.png")
    prow+=("$W/cp-$st.png")
done
magick "${rows[@]}" -append "$W/copy-bro.png"
magick "${prow[@]}" -append "$W/copy-plain.png"
cap "$W/copy-bro.png" 'copy = "bro" (the default; provisional lines)' 30
cap "$W/copy-plain.png" 'copy = "plain"' 30
magick "$W/copy-bro.png" "$W/copy-plain.png" +append -resize 1600x "$W/copy.png"
webp "$W/copy.png" 30-copy-bro-vs-plain-every-state.webp 82

# --- 31: the success line on the warm-up (the desktop coming back)
rt --only unlock --background monolith --capture "$A/desk.png"
strip=()
for t in 0220 0280 0340 0460 0620 0840; do
    f=$(ls "$W"/reveal-crt-"$t"*.png 2>/dev/null | head -1) || true
    [ -n "$f" ] && strip+=("$f")
done
magick "${strip[@]}" -resize 640x +append "$W/success.png"
webp "$W/success.png" 31-success-line-welcome-home-bro.webp 80

# --- 32: CRT subtle / medium (the new default) / full, and the same corner at 2x
for l in subtle medium full; do
    rt --only hud --background monolith --crt "$l" --media "$MEDIA" --name crt-$l
    magick "$W/crt-$l.png" -crop 360x200+330+130 +repage -filter point -resize 200% "$W/crtz-$l.png"
done
for l in subtle medium full; do
    magick "$W/crt-$l.png" -resize 720x "$W/crtz-$l.png" -resize 720x -append "$W/crtc-$l.png"
done
cap "$W/crtc-subtle.png" "crt.level = subtle"
cap "$W/crtc-medium.png" "medium (the new default)"
cap "$W/crtc-full.png" "full"
magick "$W/crtc-subtle.png" "$W/crtc-medium.png" "$W/crtc-full.png" +append "$W/crt.png"
webp "$W/crt.png" 32-crt-subtle-medium-full.webp 82

# --- 33: before (round 2) / after: media card, notifications, battery, slide text, password step
if [ -n "$R2BIN" ] && [ -x "$R2BIN" ]; then
    rt2 --only hud --background monolith --crt subtle --media "$MEDIA" --name r2-hud
    rt --only hud --background monolith --crt subtle --media "$MEDIA" --name r3-hud
    rt2 --only password --background monolith --crt subtle --media "$MEDIA"
    cp "$W/wrong-crt-1.png" "$W/r2-wrong.png"
    rt --only password --background monolith --crt subtle --media "$MEDIA"
    cp "$W/wrong-crt-1.png" "$W/r3-wrong.png"
    for v in r2 r3; do
        magick "$W/$v-hud.png" -crop 900x300+510+430 +repage "$W/$v-card.png"
        magick "$W/$v-hud.png" -crop 600x70+660+255 +repage "$W/$v-notif.png"
        magick "$W/$v-hud.png" -crop 200x40+1720+0 +repage -filter point -resize 300% "$W/$v-bat.png"
        magick "$W/$v-hud.png" -crop 820x110+550+940 +repage "$W/$v-slide.png"
        magick "$W/$v-wrong.png" -crop 1100x240+410+840 +repage "$W/$v-pw.png"
        magick "$W/$v-card.png" "$W/$v-notif.png" "$W/$v-bat.png" "$W/$v-slide.png" "$W/$v-pw.png" -background '#0b0d12' -gravity center -append "$W/$v-col.png"
    done
    cap "$W/r2-col.png" "before (round 2)" 30
    cap "$W/r3-col.png" "after (round 3)" 30
    magick "$W/r2-col.png" "$W/r3-col.png" -background '#0b0d12' +append -resize 1600x "$W/ba.png"
    webp "$W/ba.png" 33-before-after-media-notifications-battery-slide-password.webp 82
fi

# --- 34: what HyprBro Customize gets: a thumbnail per choice
"$B" customize --thumbs "$W/thumbs" --page "$W/thumbs/bouncer.json" >/dev/null 2>&1
(cd "$W/thumbs" && magick montage ./*.jpg -tile 8x -geometry 240x135+3+3 -background '#0b0d12' "$W/thumbs.png")
webp "$W/thumbs.png" 34-customize-thumbnails.webp 80
echo "shots: $(ls "$S"/3[0-4]-*.webp | wc -l) written to $S"
