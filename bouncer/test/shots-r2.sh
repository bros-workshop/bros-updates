#!/bin/bash
# test/shots-r2.sh - round 2 shots (scenes, CRT stack, HUD, clocks, emblems, fonts, presets) rendered offscreen
# with the production binary (no test banner), assembled into shots/*.webp. Needs: make build/bouncer,
# test/make-assets.sh assets, ImageMagick. Writes only to $W (scratch) and shots/.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
COMP=$PWD
W=${W:-$HOME/.cache/hyprbro/tmp/bouncer/shots-r2}
A=${A:-$HOME/.cache/hyprbro/tmp/bouncer/assets}
S=$COMP/shots
mkdir -p "$W" "$S"
B=$COMP/build/bouncer
export HYPRBRO_DECK=${HYPRBRO_DECK:-$HOME/.local/state/hyprbro/deck.json}
export XDG_CACHE_HOME=$W/cache
MEDIA="Midnight City|M83|$A/art.png"
rt() { "$B" render-test --out "$W" "$@" >/dev/null 2>&1; }
webp() { magick "$1" -quality "${3:-78}" "$S/$2"; }

# --- scenes: a strip of each (bare), the entrance and later moments
for s in monolith plasma rainglass oilslick prism shadows bokeh lavalamp; do
    case $s in shadows | bokeh | lavalamp) amb=--ambient ;; *) amb= ;; esac
    rt --background $s $amb --only scenes --times 1.2,9,30
    q=1
    pre="bg-$s-q$q${amb:+-amb}"
    magick "$W/$pre-t01200.png" "$W/$pre-t09000.png" "$W/$pre-t30000.png" -resize 640x +append "$W/strip-$s.png"
done
magick "$W/strip-monolith.png" "$W/strip-plasma.png" "$W/strip-rainglass.png" -append "$W/heroes1.png"
magick "$W/strip-oilslick.png" "$W/strip-prism.png" -append "$W/heroes2.png"
magick "$W/strip-shadows.png" "$W/strip-bokeh.png" "$W/strip-lavalamp.png" -append "$W/ambient.png"
webp "$W/heroes1.png" 15-scenes-monolith-plasma-rainglass.webp 72
webp "$W/heroes2.png" 16-scenes-oilslick-prism.webp 72
webp "$W/ambient.png" 17-ambient-shadows-bokeh-lavalamp.webp 72

# --- the default look: each hero under the lock screen (CRT subtle)
for s in monolith plasma rainglass oilslick prism; do
    rt --background $s --crt subtle --media "$MEDIA" --only hud --name ui-$s
done
magick "$W/ui-monolith.png" "$W/ui-plasma.png" -resize 960x +append "$W/u1.png"
magick "$W/ui-rainglass.png" "$W/ui-oilslick.png" -resize 960x +append "$W/u2.png"
magick "$W/u1.png" "$W/u2.png" -append "$W/ui-grid.png"
webp "$W/ui-grid.png" 18-lock-screen-over-scenes.webp 80
webp "$W/ui-monolith.png" 19-default-monolith-crt-subtle.webp 82

# --- CRT post stack A/B on the default scene, and the event kicks
for c in off subtle full; do rt --background monolith --crt $c --media "$MEDIA" --only hud --name crt-$c; done
magick "$W/crt-off.png" "$W/crt-subtle.png" "$W/crt-full.png" -resize 640x +append "$W/crt-ab.png"
magick "$W/crt-off.png" -crop 900x420+510+0 +repage "$W/c-off.png"
magick "$W/crt-full.png" -crop 900x420+510+0 +repage "$W/c-full.png"
magick "$W/c-off.png" "$W/c-full.png" +append -resize 1400x "$W/crt-zoom.png"
webp "$W/crt-ab.png" 20-crt-off-subtle-full.webp 80
webp "$W/crt-zoom.png" 21-crt-off-vs-full-detail.webp 82
BOUNCER_TEST_KICK=key rt --background monolith --crt subtle --only hud --name kick-key
BOUNCER_TEST_KICK=alarm rt --background monolith --crt subtle --only hud --name kick-alarm
magick "$W/crt-subtle.png" "$W/kick-key.png" "$W/kick-alarm.png" -resize 640x +append "$W/kicks.png"
webp "$W/kicks.png" 22-crt-kicks-rest-keypress-wrongpassword.webp 80

# --- bands
for b in scanlines glass classic none; do rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --media "$MEDIA" --bands $b --only hud --name bands-$b; done
magick "$W/bands-scanlines.png" "$W/bands-glass.png" -resize 960x +append "$W/b1.png"
magick "$W/bands-classic.png" "$W/bands-none.png" -resize 960x +append "$W/b2.png"
magick "$W/b1.png" "$W/b2.png" -append "$W/bands.png"
webp "$W/bands.png" 23-bands-scanlines-glass-classic-none.webp 80

# --- clocks: neon, classic, glitch (and the glitch over two seconds)
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --clock neon --only hud --name clk-neon
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --clock classic --only hud --name clk-classic
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --clock glitch --only hud --name clk-glitch
for c in neon classic glitch; do magick "$W/clk-$c.png" -crop 900x230+510+0 +repage "$W/cc-$c.png"; done
magick "$W/cc-neon.png" "$W/cc-classic.png" "$W/cc-glitch.png" -append -resize 700x "$W/clocks.png"
webp "$W/clocks.png" 24-clocks-neon-classic-glitch.webp 82
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --clock glitch --only glitch --name gl
for f in "$W"/gl-*.png; do magick "$f" -crop 760x170+580+20 +repage "$W/c-$(basename "$f")"; done
magick "$W"/c-gl-0150.png "$W"/c-gl-0210.png "$W"/c-gl-0240.png "$W"/c-gl-0280.png "$W"/c-gl-0320.png "$W"/c-gl-0430.png -append "$W/g1.png"
magick "$W"/c-gl-1210.png "$W"/c-gl-1250.png "$W"/c-gl-1300.png "$W"/c-gl-1360.png "$W"/c-gl-1520.png "$W"/c-gl-2000.png -append "$W/g2.png"
magick "$W/g1.png" "$W/g2.png" +append -resize 1000x "$W/glitch.png"
webp "$W/glitch.png" 25-glitch-clock-two-seconds.webp 82

# --- emblems: none, the neon-glass lock, the holographic bone key (two pointer angles)
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --emblem none --only hud --name em-none
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --emblem lock --only hud --name em-lock
BOUNCER_TEST_PTR=-0.7 rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --emblem key --only hud --name em-key1
BOUNCER_TEST_PTR=0.6 rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --emblem key --only hud --name em-key2
for e in none lock key1 key2; do magick "$W/em-$e.png" -crop 420x60+750+0 +repage -scale 200% "$W/e-$e.png"; done
magick "$W/e-none.png" "$W/e-lock.png" "$W/e-key1.png" "$W/e-key2.png" -append "$W/emblems.png"
webp "$W/emblems.png" 26-emblems-none-lock-key.webp 85

# --- fonts (clock / ui)
i=0
for pair in "Chakra Petch|Inter" "Orbitron|Inter" "Michroma|Inter" "Share Tech Mono|Share Tech Mono"; do
    i=$((i + 1))
    rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --font-clock "${pair%%|*}" --font-ui "${pair##*|}" --only hud --name font$i
    magick "$W/font$i.png" -crop 900x220+510+10 +repage -resize 60% "$W/f$i.png"
done
magick "$W/f1.png" "$W/f2.png" +append "$W/f12.png"
magick "$W/f3.png" "$W/f4.png" +append "$W/f34.png"
magick "$W/f12.png" "$W/f34.png" -append "$W/fonts.png"
webp "$W/fonts.png" 27-fonts-chakra-orbitron-michroma-sharetech.webp 85

# --- presets (each with its own background)
rt --preset neon --background monolith --media "$MEDIA" --only hud --name pre-neon
rt --preset golden-era --wallpaper "$A/wall.jpg" --background wallpaper --media "$MEDIA" --only hud --name pre-golden
rt --preset terminal --background shadows --media "$MEDIA" --only hud --name pre-terminal
rt --preset minimal --wallpaper "$A/wall.jpg" --background wallpaper --only hud --name pre-minimal
magick "$W/pre-neon.png" "$W/pre-golden.png" -resize 960x +append "$W/p1.png"
magick "$W/pre-terminal.png" "$W/pre-minimal.png" -resize 960x +append "$W/p2.png"
magick "$W/p1.png" "$W/p2.png" -append "$W/presets.png"
webp "$W/presets.png" 28-presets-neon-goldenera-terminal-minimal.webp 80

# --- slide text: the presets, a long one, UTF-8
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --slide-text "third-eye" --only hud --name st1
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --slide-text "warrant" --only hud --name st2
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --slide-text "swipe right to whisper the secret word to the bouncer at the door" --only hud --name st3
rt --wallpaper "$A/wall.jpg" --background wallpaper --crt off --slide-text "スライドで解除 ✦ déverrouiller" --only hud --name st4
for i in 1 2 3 4; do magick "$W/st$i.png" -crop 980x130+470+920 +repage -resize 70% "$W/s$i.png"; done
magick "$W/s1.png" "$W/s2.png" "$W/s3.png" "$W/s4.png" -append "$W/slide.png"
webp "$W/slide.png" 29-slide-text-presets-long-utf8.webp 85
ls -la "$S" | tail -20
