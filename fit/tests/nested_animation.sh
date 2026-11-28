#!/usr/bin/env bash
# Studio's production setter and cursor pixels from an isolated Hyprland.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
FIT="$ROOT/fit"
mkdir -p "$HOME/.cache/hyprbro/tmp/fit"
OUT=$(mktemp -d "$HOME/.cache/hyprbro/tmp/fit/animation.XXXXXX")
H="$OUT/home"
mkdir -p "$H" "$OUT/tmp"
exec > >(tee "$OUT/results.txt") 2>&1
printf 'Evidence %s\n' "$OUT"
. "$FIT/tests/canary.sh"
canary=$(fit_canary)

parent=${HYPRLAND_INSTANCE_SIGNATURE:?A parent Hyprland is needed for the hidden test instance}
runtime=${XDG_RUNTIME_DIR:?}
base=(env -i PATH=/usr/bin:/bin HOME="$H" XDG_CONFIG_HOME="$H/.config"
      XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache"
      XDG_RUNTIME_DIR="$runtime" TMPDIR="$OUT/tmp" HYPRBRO_ROOT="$ROOT"
      STUDIO_BRO="$ROOT/bin/bro" GSETTINGS_BACKEND=keyfile PYTHONDONTWRITEBYTECODE=1)
off() { "${base[@]}" HYPRBRO_NO_LIVE=1 "$@"; }
off "$ROOT/bin/bro" deck ride golden-era --no-hooks
# Optional seed is a previous sandbox from this test. Fit still checks the build stamps at install.
if [[ -n "${FIT_TEST_SEED:-}" ]]; then
    mkdir -p "$H/.local/share/icons"
    cp -a --reflink=auto "$FIT_TEST_SEED"/HyprBro-* "$H/.local/share/icons/"
fi
off "$FIT/hooks/install"
off bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_register fit'
fragment="$H/.config/hypr/hyprbro/30-fit.lua"
cat >"$OUT/nested.lua" <<LUA
hl.monitor({ output = "WAYLAND-1", disabled = true })
hl.monitor({ output = "FIT", mode = "1920x1080@60", position = "0x0", scale = 1.5 })
hl.monitor({ output = "FIT2", mode = "1280x720@60", position = "1280x0", scale = 1 })
hl.config({
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = 1 },
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true,
             force_default_wallpaper = 0, background_color = "rgb(141924)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    animations = { enabled = false }, xwayland = { enabled = false },
    debug = { disable_logs = false },
})
pcall(require, "$H/.local/state/hyprbro/reload/*.hyprbro-watch")
dofile("$fragment")
LUA
cat >"$OUT/start" <<START
#!/usr/bin/env bash
. "$H/.config/uwsm/env.d/50-hyprbro-fit"
exec >"$OUT/hyprland.stdout" 2>&1
exec $(printf '%q ' "${base[@]}") WAYLAND_DISPLAY="\$WAYLAND_DISPLAY" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \\
    HYPRCURSOR_THEME="\$HYPRCURSOR_THEME" HYPRCURSOR_SIZE="\$HYPRCURSOR_SIZE" \\
    XCURSOR_THEME="\$XCURSOR_THEME" XCURSOR_SIZE="\$XCURSOR_SIZE" nice -n 10 Hyprland -c "$OUT/nested.lua"
START
chmod +x "$OUT/start"
pid='' sig='' sock='' client=''
cleanup() {
    if [[ -n "$client" ]]; then kill "$client" 2>/dev/null || true; fi
    if [[ -n "$sig" ]]; then
        hyprctl -i "$sig" rollinglog >"$OUT/hyprland-rolling.log" 2>/dev/null || true
        cp "$runtime/hypr/$sig/hyprland.log" "$OUT/hyprland.log" 2>/dev/null || true
    fi
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
    [[ "$(fit_canary)" = "$canary" ]] || { echo "Live Fit canary changed"; return 1; }
}
trap cleanup EXIT
trap 'exit 130' INT TERM
hyprctl -i "$parent" eval "hl.exec_cmd('$OUT/start', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:fit-animation silent', size = { 480, 270 } })" >/dev/null
for _ in {1..100}; do
    pid=$(pgrep -f -x "Hyprland -c $OUT/nested.lua" || true)
    if [[ -n "$pid" ]]; then
        read -r sig sock < <(hyprctl instances -j | jq -r --argjson pid "$pid" '.[] | select(.pid == $pid) | [.instance, .wl_socket] | @tsv') || true
        [[ -z "$sock" ]] || break
    fi
    sleep .1
done
[[ -n "$sig" && "$sig" != "$parent" && -n "$sock" ]]
hc() { hyprctl -i "$sig" "$@"; }
nested=("${base[@]}" HYPRBRO_HYPR_SIG="$sig" HYPRLAND_INSTANCE_SIGNATURE="$sig" WAYLAND_DISPLAY="$sock")
on() { "${nested[@]}" "$@"; }
hc output create headless FIT
hc output create headless FIT2
hc dispatch 'hl.dsp.cursor.move({ x = 500, y = 330 })'
sleep .4
studio() { on python "$ROOT/studio/model.py" "$@"; }
sample() {
    on python - "$OUT/$1" "${2:-420,305 165x120}" <<'PY'
import hashlib
from pathlib import Path
import subprocess
import sys
import time
frames = {}
end = time.monotonic() + 1.8
while time.monotonic() < end:
    frame = subprocess.check_output(["grim", "-c", "-g", sys.argv[2], "-"], timeout=5)
    frames.setdefault(hashlib.sha256(frame).digest(), frame)
    time.sleep(.035)
for i, frame in enumerate(frames.values()):
    Path(f"{sys.argv[1]}-{i:02}.png").write_bytes(frame)
print(len(frames))
PY
}
wait_theme() {
    local want="$1" found
    for _ in {1..180}; do
        found=$({ cat "$runtime/hypr/$sig/hyprland.log"; hc rollinglog; } | sed -n 's/.*getFullPathForThemeName: found .*\///p' | tail -1)
        [[ "$found" != "$want" ]] || return 0
        sleep 1
    done
    echo "Expected compositor theme $want, loaded $found" >&2
    return 1
}
current() {
    studio choices fit "$1" | jq -er .current
}
name() {
    on "$ROOT/bin/bro" cursor get theme
}
check_frames() {
    local label="$1" min="$2" max="$3" frames
    frames=$(sample "$label" "${4:-}")
    printf '%s distinct captured frames: %s\n' "$label" "$frames"
    (( frames >= min && frames <= max ))
}
look_modes() {
    local look="$1" step=0 mode
    [[ "$(current look)" = "$look" ]]
    for mode in full still chill full; do
        step=$((step + 1))
        studio set fit animation "\"$mode\""
        [[ "$(current animation)" = "$mode" ]]
        wait_theme "$(name)"
        sleep .25
        case "$mode" in
            full) check_frames "$look-$step-$mode" 6 30 ;;
            chill) check_frames "$look-$step-$mode" 3 15 ;;
            still) check_frames "$look-$step-$mode" 1 1 ;;
        esac
    done
}
check_frames rainbow-login 6 30
# A per-deck value wins over LongBoard's every-deck layer. Studio's explicit
# cursor choice should replace it, just as the look and stance choices do.
off "$ROOT/bin/bro" deck set cursor.animation still --no-apply
look_modes rainbow
for look in brimstone neon; do
    studio set fit look "\"$look\""
    look_modes "$look"
done
du -sb "$H"/.local/share/icons/HyprBro-{Rainbow,Brimstone,Neon}{,-Chill,-Still}
printf 'locked-in\n' >"$H/.local/state/hyprbro/send"
on "$FIT/hooks/send" locked-in
wait_theme HyprBro-Neon-Still
check_frames neon-locked-in 1 1
printf 'full-send\n' >"$H/.local/state/hyprbro/send"
on "$FIT/hooks/send" full-send
wait_theme HyprBro-Neon
check_frames neon-full-send 6 30

studio set fit stance '"goofy"'
studio set fit buttons '"lefty"'
[[ "$(current stance)" = goofy && "$(current buttons)" = lefty ]]
wait_theme HyprBro-Neon-Goofy

# The cursor check starts here so it can also be resumed on an existing
# throwaway compositor without repeating the animation samples.
hc -j getoption input:left_handed | tee "$OUT/lefty-option.json" |
    jq -e '(.int // .bool) == 1 or (.int // .bool) == true'
# Reuse the Bouncer virtual input driver. Its logical BTN_LEFT exercises the
# GTK button. Physical button remapping goes through libinput.
bouncer="$ROOT/bouncer/test"
for proto in "$bouncer"/proto/*.xml; do
    stem=$(basename "$proto" .xml)
    wayland-scanner client-header "$proto" "$OUT/$stem-client-protocol.h"
    wayland-scanner private-code "$proto" "$OUT/$stem-protocol.c"
done
cc -O1 -I"$OUT" "$bouncer/vinput.c" "$OUT"/*-protocol.c -lwayland-client -lxkbcommon -lm -o "$OUT/vinput"

# GTK's named pointer uses wp_cursor_shape_v1, so Hyprland draws the selected
# hand. Keep the click marker in the private output directory.
cat >"$OUT/button.py" <<'PY'
import sys
from pathlib import Path
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk

app = Gtk.Application(application_id="dev.hyprbro.FitCursorClick", flags=Gio.ApplicationFlags.NON_UNIQUE)
def activate(application):
    window = Gtk.ApplicationWindow(application=application, title="Fit click test")
    body = Gtk.CenterBox()
    button = Gtk.Button(label="Open")
    button.set_cursor_from_name("pointer")
    button.connect("clicked", lambda *_: Path(sys.argv[1]).touch())
    body.set_center_widget(button)
    window.set_child(body)
    window.fullscreen()
    window.present()

app.connect("activate", activate)
app.run([sys.argv[0]])
PY
hc dispatch 'hl.dsp.focus({ monitor = "FIT" })'
"${nested[@]}" GTK_A11Y=none GDK_BACKEND=wayland GSK_RENDERER=cairo WAYLAND_DEBUG=1 \
    DBUS_SESSION_BUS_ADDRESS="unix:path=$OUT/no-session-bus" \
    python "$OUT/button.py" "$OUT/clicked" >"$OUT/button.log" 2>&1 &
client=$!
for _ in {1..50}; do
    if hc clients -j | jq -e --argjson pid "$client" 'any(.[]; .pid == $pid and .mapped)' >/dev/null; then break; fi
    sleep .1
done
hc clients -j | jq -e --argjson pid "$client" 'any(.[]; .pid == $pid and .mapped)' >/dev/null
# Grim can include a composited software cursor even when -c is omitted.
# Park it outside this crop for the baseline.
crop='585,310 105x105'
hc dispatch 'hl.dsp.cursor.move({ x = 500, y = 330 })' >/dev/null
on timeout 5 grim -g "$crop" "$OUT/goofy-clickable-bare.png"
on env BOUNCER_TEST_ALLOW=1 "$OUT/vinput" --output FIT move:.5,.5
pointer_shape='wp_cursor_shape_device_v1[@#][0-9]+\.set_shape\([0-9]+, 4\)'
for _ in {1..50}; do
    if grep -Eq "$pointer_shape" "$OUT/button.log"; then break; fi
    sleep .1
done
grep -E "$pointer_shape" "$OUT/button.log"
on timeout 5 grim -c -g "$crop" "$OUT/goofy-clickable.png"
python - "$OUT" <<'PY'
from pathlib import Path
import sys
import numpy as np
from PIL import Image

out = Path(sys.argv[1])
bare = np.asarray(Image.open(out / "goofy-clickable-bare.png").convert("RGB"), dtype=np.int16)
hand = np.asarray(Image.open(out / "goofy-clickable.png").convert("RGB"), dtype=np.int16)
changed = np.abs(hand - bare).max(axis=2) > 20
red, green, blue = hand.transpose(2, 0, 1)
# Ignore the gray hover highlight on the button.
y, x = np.nonzero(changed & (green > red + 35) & (blue > red + 35))
if not x.size:
    sys.exit("No cursor pixels in the GTK button crop")
print(f"Goofy pointing hand difference bounds: ({x.min()}, {y.min()}, {x.max() + 1}, {y.max() + 1})")
PY
on env BOUNCER_TEST_ALLOW=1 "$OUT/vinput" --output FIT click:.5,.5
for _ in {1..30}; do
    if [[ -f "$OUT/clicked" ]]; then break; fi
    sleep .1
done
[[ -f "$OUT/clicked" ]]
printf 'Goofy pointing hand rendered over a GTK button. Logical primary click delivered.\n'
studio set fit buttons '"righty"'
[[ "$(current buttons)" = righty ]]
hc -j getoption input:left_handed | tee "$OUT/righty-option.json" |
    jq -e '(.int // .bool) == 0 or (.int // .bool) == false'
