#!/usr/bin/env bash
# Per-workspace wallpapers, live in a NESTED Hyprland with an ISOLATED Noctalia (same isolation as nested.sh:
# throwaway HOME + XDG dirs, private session bus, no system bus, its own Wayland socket; hooks only from a
# core+longboard+send test root). Rides DECK in its set mode, runs bro-sendd against the nested instance and
# switches workspaces: checks the panel per workspace, that the shell palette never changes (frozen), that
# Noctalia does no config reload per switch, measures switch latency + Noctalia CPU per switch, and writes
# a strip of the real desktops to longboard/shots/nested-walls-<deck>.webp.
#   longboard/test/nested-walls.sh [DECK]        (default golden-era)
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lb="$(dirname "$here")"
repo="$(dirname "$lb")"
DECK="${1:-golden-era}"
export TMPDIR="${TMPDIR_LONGBOARD:-$HOME/.cache/hyprbro/tmp/longboard}"
OUT="$TMPDIR/nwalls-$DECK-$(date +%H%M%S)"
mkdir -p "$OUT" "$lb/shots"
. "$here/nested-lib.sh"
. "$here/canary.sh"
canary_start "$OUT/canary"
T_START=$(date +%s)
pass=0 fail=0 NOCT_PID="" DPID=""
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
cleanup() { [ -n "$DPID" ] && kill "$DPID" 2>/dev/null; [ -n "$NOCT_PID" ] && kill "$NOCT_PID" 2>/dev/null; nested_stop; }
trap cleanup EXIT

SB="$OUT/home"
mkdir -p "$SB/.config/noctalia" "$SB/.local/state/hyprbro/installed" "$SB/.local/share" "$SB/.cache"
for c in core longboard send; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
export HYPRBRO_TEST_FRAGMENTS="$SB/.config/hypr/hyprbro" HYPRBRO_TEST_RELOAD_DIR="$SB/.local/state/hyprbro/reload"
mkdir -p "$HYPRBRO_TEST_RELOAD_DIR"; date +%s.%N >"$HYPRBRO_TEST_RELOAD_DIR/stamp"   # exists before Hyprland arms the watch
nested_start "$OUT" || exit 1
[ "$NSOCK" != "${WAYLAND_DISPLAY:-wayland-1}" ] || { echo "nested socket equals the live one; refusing"; exit 1; }
cat >"$SB/.config/noctalia/config.toml" <<'EOF'
[shell]
polkit_agent = false
launch_apps_as_systemd_services = false
setup_wizard_enabled = false
telemetry_enabled = false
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
TR="$OUT/root"; mkdir -p "$TR"
for c in core longboard send; do ln -s "$repo/$c" "$TR/$c"; done
senv=(env -u DISPLAY HYPRBRO_TEST=1 HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_STATE_HOME="$SB/.local/state" XDG_DATA_HOME="$SB/.local/share"
      XDG_CACHE_HOME="$SB/.cache" NOCTALIA_CONFIG_HOME="$SB/.config" NOCTALIA_STATE_HOME="$SB/.local/state" NOCTALIA_DATA_HOME="$SB/.local/share"
      WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 HYPRBRO_ROOT="$TR"
      HYPRBRO_SEND_DBUS=0 DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent NOCTALIA_DUMMY_BATTERY=1)
"${senv[@]}" dbus-run-session -- nice -n 10 noctalia >"$OUT/noctalia.log" 2>&1 &
NOCT_PID=$!
for _ in $(seq 1 80); do "${senv[@]}" noctalia msg status 2>/dev/null | grep -q barVisible && break; sleep 0.1; done
"${senv[@]}" noctalia msg status 2>/dev/null | grep -q barVisible && ok "isolated Noctalia up" || { no "Noctalia did not start"; exit 1; }
NPROC=$(pgrep -P "$NOCT_PID" -x noctalia | head -1)
[ -n "$NPROC" ] || NPROC=$(pgrep -f "noctalia$" -n)

BL="$TR/longboard/bin/bro-longboard"
mode=$(HOME="$SB" python3 -I -c "import sys; sys.path.insert(0, '$lb/lib'); from longboard import deck; d = deck.resolve('$DECK')['wallpapers']; print('continuation' if d.get('continuation') else 'variants')")
"${senv[@]}" "$BL" set --deck "$DECK" wallpapers.mode "$mode" --no-apply >/dev/null
if [ "${ORIGINALS_ONLY:-0}" = 1 ]; then   # (kept for comparison; the ride makes output-sized copies itself now)
    mkdir -p "$OUT/scaled"
    list=$(python3 - "$lb/decks/$DECK" "$OUT/scaled" <<'PY'
import json, sys
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
out = []
for n in ("wallpaper.jpg", "wallpaper-2.jpg", "wallpaper-3.jpg"):
    im = Image.open(f"{src}/{n}").convert("RGB").resize((1920, 1080), Image.LANCZOS)
    im.save(f"{dst}/{n}", quality=92, subsampling=0)
    out.append(f"{dst}/{n}")
print(json.dumps(out))
PY
)
    "${senv[@]}" "$BL" set --deck "$DECK" "wallpapers.$mode" "$list" --no-apply >/dev/null
fi
"${senv[@]}" "$BL" ride "$DECK" --only longboard send >"$OUT/ride.log" 2>&1 && ok "ride $DECK in $mode mode" || { no "ride"; cat "$OUT/ride.log"; }
mapfile -t PANELS < <(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print('\n'.join(d.get('display') or d['cycle']))" "$SB/.local/state/hyprbro/wallpapers.json")
[ "${#PANELS[@]}" -ge 3 ] && ok "wallpapers.json: ${#PANELS[@]} panels" || no "wallpapers.json panels: ${#PANELS[@]}"
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get('display') else 1)" "$SB/.local/state/hyprbro/wallpapers.json" \
    && ok "output-sized copies made for the switcher ($(python3 -c "from PIL import Image; print('x'.join(map(str, Image.open('${PANELS[0]}').size)))"))" \
    || no "no output-sized copies (scaler missing?)"
scheme0=$("${senv[@]}" noctalia msg color-scheme-get 2>&1)
case "$scheme0" in "custom hyprbro-$DECK"*) ok "static palette: $scheme0" ;; *) no "palette source: $scheme0" ;; esac
palfile=$(ls "$SB/.config/noctalia/palettes/"hyprbro-"$DECK"*.json 2>/dev/null | head -1)
pal_m0=$(stat -c %Y.%s "$palfile" 2>/dev/null)

( exec "${senv[@]}" HYPRBRO_SEND_SYSFS="$OUT/sysfs" HYPRBRO_SEND_UEVENT="$OUT/uevent.sock" "$TR/send/bin/bro-sendd" ) >"$OUT/sendd.log" 2>&1 &
DPID=$!
for _ in $(seq 1 150); do grep -q "following Hyprland" "$OUT/sendd.log" 2>/dev/null && break; sleep 0.1; done
grep -q "following Hyprland" "$OUT/sendd.log" && ok "bro-sendd follows the nested instance" || no "bro-sendd did not connect"
nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
nested_term lbtA "kitty"
reloads0=$(grep -c -a 'config\] .*bar(s) defined\|reloading config' "$OUT/noctalia.log")
cpu() { awk '{print $14 + $15}' "/proc/$NPROC/stat" 2>/dev/null || echo 0; }
lat_sum=0 n=0 cpu0=$(cpu)
# workspace 1 lives on the other nested output, so HBRO walks 2 3 4 7 … (panels 2 3 1 1 …)
for ws in 2 3 4 7 2 3 4; do
    want="${PANELS[$(( (ws - 1) % ${#PANELS[@]} ))]}"
    nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
    t0=$(date +%s%N)
    nhc dispatch "hl.dsp.focus({ workspace = \"$ws\", on_current_monitor = true })" >/dev/null
    got=""
    for _ in $(seq 1 100); do got=$("${senv[@]}" noctalia msg wallpaper-get HBRO 2>/dev/null); [ "$got" = "$want" ] && break; sleep 0.02; done
    t1=$(date +%s%N)
    if [ "$got" = "$want" ]; then
        ok "workspace $ws -> panel $(( (ws - 1) % ${#PANELS[@]} + 1 )) ($(( (t1 - t0) / 1000000 )) ms)"; lat_sum=$((lat_sum + (t1 - t0) / 1000000)); n=$((n + 1))
    else no "workspace $ws: wallpaper is ${got##*/}, want ${want##*/}"; fi
    sleep 0.7
    p=$(( (ws - 1) % ${#PANELS[@]} + 1 ))
    [ ! -e "$OUT/ws$p.png" ] && nested_shot "$OUT/ws$p.png"
done
cpu1=$(cpu)
[ "$n" -gt 0 ] && echo "     mean switch latency $((lat_sum / n)) ms (dispatch -> Noctalia reports the new path); Noctalia CPU $(( (cpu1 - cpu0) * 10 / 7 )) ms per switch (clock ticks x10 / 7 switches)" | tee "$OUT/metrics.txt"
scheme1=$("${senv[@]}" noctalia msg color-scheme-get 2>&1)
[ "$scheme1" = "$scheme0" ] && ok "palette source unchanged after 7 switches" || no "palette changed: $scheme1"
[ "$(stat -c %Y.%s "$palfile" 2>/dev/null)" = "$pal_m0" ] && ok "palette file untouched (no regeneration)" || no "palette file rewritten"
reloads1=$(grep -c -a 'config\] .*bar(s) defined\|reloading config' "$OUT/noctalia.log")
[ "$reloads1" = "$reloads0" ] && ok "no Noctalia config reload / bar rebuild per switch" || no "Noctalia reloaded its config $((reloads1 - reloads0))x"
grep -q "wallpapers:" "$OUT/sendd.log" && ok "follower logged its switches" || no "no follower log lines"
python3 - "$OUT" "$lb/shots/nested-walls-$DECK.webp" <<'PY'
import sys
from PIL import Image
out, dst = sys.argv[1], sys.argv[2]
ims = [Image.open(f"{out}/ws{i}.png").convert("RGB").resize((640, 360), Image.LANCZOS) for i in (1, 2, 3)]
strip = Image.new("RGB", (640 * 3 + 12, 360))
for i, im in enumerate(ims):
    strip.paste(im, (i * 646, 0))
strip.save(dst, quality=86)
PY
[ -s "$lb/shots/nested-walls-$DECK.webp" ] && ok "strip of the three desktops: shots/nested-walls-$DECK.webp" || no "no strip"
canary_check "$OUT/canary" && ok "canary: real home untouched" || no "canary: real home changed"
# what this test could do to the live daemon: signal it or block its start (read-only journal check)
hits=$(journalctl --user -u hyprbro-sendd.service --since "@$T_START" --no-pager 2>/dev/null | grep -c -E 'code=killed|already running' || true)
[ "${hits:-0}" -eq 0 ] && ok "the live bro-sendd was never signaled or blocked by this test" || no "live bro-sendd: $hits kill/blocked lines during the test"
echo "nested walls ($DECK): $pass passed, $fail failed  (artifacts: $OUT)"
[ "$fail" -eq 0 ]
