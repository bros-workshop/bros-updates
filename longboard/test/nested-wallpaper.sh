#!/usr/bin/env bash
# Wallpaper library, end to end, in a NESTED Hyprland (spawned hidden by the live session, renders the headless
# output HBRO) with its own ISOLATED Noctalia (sandbox HOME, NOCTALIA_*_HOME, private D-Bus, socket keyed on the
# nested display) running Top Shelf's plugin, so HyprBro Customize's Wallpapers page renders from the sandbox.
# Fixture: Golden Era, infinite wallpapers, and the bundled photograph as the deck's single picture.
#   longboard/test/nested-wallpaper.sh            checks + shots (longboard/shots/wallpaper-*.webp)
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lb="$(dirname "$here")"
repo="$(dirname "$lb")"
export TMPDIR="${TMPDIR_LB:-$HOME/.cache/hyprbro/tmp/longboard}"
OUT="$TMPDIR/nested-wall-$(date +%H%M%S)"
mkdir -p "$OUT" "$lb/shots"
. "$here/nested-lib.sh"
. "$here/canary.sh"
canary_start "$OUT/canary"
pass=0 fail=0 NOCT_PID=""
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
cleanup() {
    [ -n "$NOCT_PID" ] && { "${senv[@]}" noctalia msg quit >/dev/null 2>&1; sleep 0.5; kill "$NOCT_PID" 2>/dev/null; }
    nested_stop
}
trap cleanup EXIT

SB="$OUT/home"
mkdir -p "$SB/.config/noctalia" "$SB/.local/state/noctalia" "$SB/.local/share/noctalia/plugins" "$SB/.cache" \
         "$SB/.local/state/hyprbro/installed" "$SB/.local/bin" "$SB/Pictures/Wallpapers" "$SB/.config/hyprbro"
for c in core longboard send topshelf; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
# "Yours": Mike's photo (his own, also shipped) + two pictures made here (no third-party images in shots)
cp "$lb/wallpapers/mikes-shot.jpg" "$SB/Pictures/Wallpapers/Sample wallpaper.jpg"
python3 -I - "$SB/Pictures/Wallpapers" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFilter
d = sys.argv[1]
W, H = 1920, 1080
a = Image.linear_gradient("L").resize((W, H))
im = Image.merge("RGB", (a.point(lambda v: 20 + v // 5), a.point(lambda v: 10 + v // 9), a.point(lambda v: 60 + v // 3)))
dr = ImageDraw.Draw(im)
for i in range(14):
    dr.line([(0, 820 + i * 22), (W, 640 + i * 34)], fill=(255, 60 + i * 12, 200 - i * 9), width=3)
im.filter(ImageFilter.GaussianBlur(1)).save(f"{d}/Night Drive.jpg", quality=90)
im2 = Image.new("RGB", (W, H), (12, 30, 44))
dr = ImageDraw.Draw(im2)
for i in range(9):
    dr.polygon([(i * 260 - 200, H), (i * 260 + 60, 380 + (i * 97) % 220), (i * 260 + 320, H)], fill=(70 + i * 12, 150 + i * 8, 190 + i * 6))
im2.filter(ImageFilter.GaussianBlur(2)).save(f"{d}/Glacier.jpg", quality=90)
PY
printf '{"version":1,"all":{},"decks":{"golden-era":{"wallpaper":"%s","wallpapers":{"mode":"continuation"}}}}\n' \
    "$SB/Pictures/Wallpapers/Sample wallpaper.jpg" >"$SB/.config/hyprbro/deck-overrides.json"
cat >"$SB/.config/noctalia/config.toml" <<'EOF'
[shell]
setup_wizard_enabled = false
telemetry_enabled = false
polkit_agent = false
    [shell.greeter_sync]
    auto_sync = false
[theme]
mode = "dark"
sync_color_scheme = false
    [theme.templates]
    enable_builtin_templates = false
    builtin_ids = []
[bar.default]
thickness = 34
start = [ "launcher", "clock" ]
center = [ "workspaces" ]
end = [ "battery", "session" ]
EOF
printf 'config_version = 20\n\n[plugins]\nenabled = [ "hyprbro/topshelf" ]\nsource = [ ]\n' >"$SB/.local/state/noctalia/settings.toml"
ln -sfn "$repo/topshelf/plugin" "$SB/.local/share/noctalia/plugins/topshelf"
mkdir -p "$SB/.local/share/hyprbro/customize"     # what hooks/install puts there (bro_put)
cp "$lb/customize/"*.json "$SB/.local/share/hyprbro/customize/"

export HYPRBRO_TEST_FRAGMENTS="$SB/.config/hypr/hyprbro" HYPRBRO_TEST_RELOAD_DIR="$SB/.local/state/hyprbro/reload"
mkdir -p "$HYPRBRO_TEST_RELOAD_DIR"; date +%s.%N >"$HYPRBRO_TEST_RELOAD_DIR/stamp"
nested_start "$OUT" || exit 1
[ "$NSOCK" != "${WAYLAND_DISPLAY:-wayland-1}" ] || { echo "nested socket equals the live one; refusing"; exit 1; }

TR="$OUT/root"; mkdir -p "$TR"
for c in core longboard send; do ln -s "$repo/$c" "$TR/$c"; done
cat >"$SB/.local/bin/bro" <<EOF
#!/bin/sh
# the sandbox's bro (HyprBro Customize runs it): only longboard's moves
case "\$1" in
  wallpaper) shift; exec "$TR/longboard/bin/bro-wallpaper" "\$@" ;;
  deck|longboard) shift; exec "$TR/longboard/bin/bro-longboard" "\$@" ;;
  *) echo "sandbox bro: \$1 is not here" >&2; exit 64 ;;
esac
EOF
chmod +x "$SB/.local/bin/bro"
senv=(env -i HYPRBRO_TEST=1 PATH="$SB/.local/bin:/usr/bin:/bin" LANG=C.UTF-8 HOME="$SB" USER="${USER:-tester}"
      XDG_CONFIG_HOME="$SB/.config" XDG_STATE_HOME="$SB/.local/state" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache"
      XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" XDG_DATA_DIRS=/usr/local/share:/usr/share
      NOCTALIA_CONFIG_HOME="$SB/.config" NOCTALIA_STATE_HOME="$SB/.local/state" NOCTALIA_DATA_HOME="$SB/.local/share"
      WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 HYPRBRO_ROOT="$TR"
      HYPRBRO_SEND_DBUS=0 DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent NOCTALIA_DUMMY_BATTERY=1
      TOPSHELF_TESTBED=1)    # Top Shelf's test hooks: `plugin … customize all page <id>` switches pages
"${senv[@]}" dbus-run-session -- nice -n 10 noctalia >"$OUT/noctalia.log" 2>&1 &
NOCT_PID=$!
for _ in $(seq 1 100); do "${senv[@]}" noctalia msg status 2>/dev/null | grep -q barVisible && break; sleep 0.1; done
"${senv[@]}" noctalia msg status 2>/dev/null | grep -q barVisible && ok "isolated Noctalia up on $NSOCK" || { no "Noctalia did not start"; tail "$OUT/noctalia.log"; exit 1; }
BW=(  "${senv[@]}" "$TR/longboard/bin/bro-wallpaper")
BL=(  "${senv[@]}" "$TR/longboard/bin/bro-longboard")
nm() { "${senv[@]}" noctalia msg "$@" 2>/dev/null; }
store="$SB/.local/share/hyprbro/wallpapers/files"

echo "== sample setup: golden-era, infinite, the bundled photo as the single picture"
"${BL[@]}" ride golden-era >"$OUT/ride.log" 2>&1
grep -q "riding Golden Era" "$OUT/ride.log" && ok "ride golden-era" || { no "ride"; cat "$OUT/ride.log"; }
"${BW[@]}" refresh >"$OUT/refresh.log" 2>&1 && ok "thumbnails made once ($(cat "$OUT/refresh.log"))" || no "refresh"
"${BW[@]}" >"$OUT/status.log" 2>&1
grep -q "infinite" "$OUT/status.log" && ok "status: infinite set showing" || no "status: $(head -1 "$OUT/status.log")"
"${BL[@]}" set wallpapers.mode single >/dev/null 2>&1
want=$(python3 -c "import json; print(json.load(open('$SB/.local/state/hyprbro/deck.json'))['wallpaper'])")
got=$(nm wallpaper-get)
[ "$got" = "$want" ] && cmp -s "$got" "$SB/Pictures/Wallpapers/Sample wallpaper.jpg" \
    && ok "bro make wallpapers one picture -> his photo (the store copy) in Noctalia" || no "one picture: noctalia shows $got, deck says $want"
"${BW[@]}" mode infinite >/dev/null 2>&1
[ "$(python3 -c "import json; print(json.load(open('$SB/.local/state/hyprbro/wallpapers.json'))['mode'])")" = continuation ] \
    && ok "bro wallpaper mode infinite -> back to the set" || no "mode infinite"
"${BL[@]}" set wallpapers.mode single >/dev/null 2>&1

echo "== preview with the colors held, then go back"
scheme0=$(nm color-scheme-get)
wp0=$(nm wallpaper-get)
"${BW[@]}" try hellfire >"$OUT/try.log" 2>&1
sleep 0.5
[ "$(nm color-scheme-get)" = "custom hyprbro-hold" ] && ok "try: colors held (custom hyprbro-hold, not regenerated per click)" || no "try: scheme $(nm color-scheme-get)"
case "$(nm wallpaper-get)" in "$store"/*) ok "try: the picture shows (a store path)";; *) no "try: wallpaper $(nm wallpaper-get)";; esac
"${BW[@]}" try "Night Drive" >/dev/null 2>&1
[ "$(nm color-scheme-get)" = "custom hyprbro-hold" ] && ok "a second try keeps the hold" || no "second try scheme $(nm color-scheme-get)"
"${BW[@]}" undo >/dev/null 2>&1
sleep 0.5
[ "$(nm wallpaper-get)" = "$wp0" ] && ok "undo: the picture you had" || no "undo: $(nm wallpaper-get) != $wp0"
[ "$(nm color-scheme-get)" = "$scheme0" ] && ok "undo: the color source you had ($scheme0)" || no "undo: scheme $(nm color-scheme-get) != $scheme0"
"${BW[@]}" set "mikes shot" >/dev/null 2>&1
case "$(nm wallpaper-get)" in "$store"/*.jpg) cmp -s "$(nm wallpaper-get)" "$lb/wallpapers/mikes-shot.jpg" && ok "set Mike's Shot (BrOS pick) -> Noctalia" || no "set: wrong bytes";; *) no "set: $(nm wallpaper-get)";; esac
[ "$(nm color-scheme-get | cut -d' ' -f1)" = wallpaper ] && ok "set: colors follow the picture again" || no "set: scheme $(nm color-scheme-get)"

echo "== the window (bro wallpaper pick --window) and the HyprBro Customize page"
nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
"${senv[@]}" BRO_SHOT_OUTPUT=HBRO BRO_SHOT_DELAY_MS=2600 "$TR/longboard/bin/bro-wallpaper" pick --window --screenshot "$OUT/window.png" >"$OUT/window.log" 2>&1
[ -s "$OUT/window.png" ] && ok "picker window rendered" || { no "picker window: $(tail -3 "$OUT/window.log")"; }
nm panel-open "hyprbro/topshelf:customize" >/dev/null; sleep 1.8
shots=0
for spec in wallpapers:1 wallpapers:2 wallpapers:3 wallpapers:4 wallpapers:5 longboard:2; do
    nm plugin hyprbro/topshelf:customize all page "${spec%%:*}" >/dev/null; sleep 1.0
    nm plugin hyprbro/topshelf:customize all section "${spec#*:}" >/dev/null; sleep 2.2
    WAYLAND_DISPLAY="$NSOCK" grim -o HBRO "$OUT/page-${spec/:/-}.png" 2>/dev/null && shots=$((shots + 1))
done
nm panel-close >/dev/null
[ "$shots" = 6 ] && ok "Customize pages shot (Wallpapers sections 1-5, Decks: wallpapers)" || no "Customize shots: $shots/6"
python3 -I -c "import json,sys; [json.load(open(f)) for f in sys.argv[1:]]" "$SB/.local/share/hyprbro/customize/"*.json \
    && ok "installed Customize pages are valid JSON (Wallpapers, Decks)" || no "a Customize page does not parse"
python3 -I - "$OUT" "$lb/shots" <<'PY'
import sys, os
from PIL import Image
out, shots = sys.argv[1], sys.argv[2]
for name in ("window", "page-wallpapers-1", "page-wallpapers-2", "page-wallpapers-3", "page-wallpapers-4", "page-wallpapers-5", "page-longboard-2"):
    p = f"{out}/{name}.png"
    if os.path.isfile(p):
        im = Image.open(p).convert("RGB")
        im.thumbnail((1600, 1000))
        im.save(f"{shots}/wallpaper-{name}.webp", quality=88)
PY

kill -0 "$NPID" 2>/dev/null && ok "nested Hyprland alive" || no "nested Hyprland died"
canary_check "$OUT/canary" && ok "canary: real home + live Noctalia untouched" || no "canary: real home changed"
echo "nested wallpaper: $pass passed, $fail failed  (artifacts: $OUT)"
[ "$fail" -eq 0 ]
