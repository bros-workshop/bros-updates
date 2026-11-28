#!/usr/bin/env bash
# fit/tests/nested_flip.sh — prove the lefty flip (and the looks) live, in a HIDDEN nested Hyprland.
#
# What it does, all against a throwaway HOME (env -i, every XDG_* inside it):
#   1. setup (no compositor): ride sunset-cruise, `bro cursor regular` builds the animated rainbow set.
#   2. login: a nested Hyprland whose environment comes from the sandbox's uwsm drop-in (like a real login),
#      on a special workspace of the live session, silent and without focus (the one live call: exec_cmd);
#      it renders to a headless output FIT (1920x1080 @ 1.5). The nested pointer is moved, never the real one.
#   3. `bro cursor goofy` exactly as Welcome runs it (`bro fit cursors --goofy --save`), timed; screenshots
#      with and without the cursor -> which way the arrow points (body left or right of the hotspot); the
#      theme the compositor loaded (hyprcursor's "found <path>" in the nested log); gsettings (keyfile).
#   4. waits for the background build, checks the switch to the animated goofy set (two frames differ).
#   5. GTK3 window (draws its own cursor from gsettings) and kitty (cursor-shape protocol): hover each, flipped?
#   6. back to regular; then neon @ 64; then "relogin": a fresh nested Hyprland from the drop-in alone.
# Output: tests/out/flip/*.png, results.txt, the nested logs. Exit 1 if a check fails.
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
OUT="$FIT/tests/out/flip"
T="$HOME/.cache/hyprbro/tmp/fit/flip"
rm -rf "$OUT" "$T"; mkdir -p "$OUT" "$T/home" "$T/tmp"
H="$T/home"
. "$FIT/tests/canary.sh"
CANARY=$(fit_canary)
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
LIVE_GS=$(gsettings get org.gnome.desktop.interface cursor-theme 2>/dev/null; gsettings get org.gnome.desktop.interface cursor-size 2>/dev/null)
NPID="" NSIG="" NSOCK="" CLIENTS=() FAILS=0
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*" | tee -a "$OUT/results.txt"; }
pass() { log "PASS $*"; }
fail() { log "FAIL $*"; FAILS=$((FAILS + 1)); }

if [ -n "$LIVE_SIG" ] && hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    log "a Steam game is running - not starting a nested Hyprland"; exit 3
fi
[ -n "$LIVE_SIG" ] || { log "no live Hyprland to host the hidden nested one"; exit 3; }

BASE=(env -i PATH="/usr/bin:/bin" HOME="$H" LANG="${LANG:-C.UTF-8}" TMPDIR="$T/tmp" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR"
      XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state"
      XDG_CACHE_HOME="$H/.cache" HYPRBRO_ROOT="$ROOT" GSETTINGS_BACKEND=keyfile)
OFF=("${BASE[@]}" HYPRBRO_NO_LIVE=1)
bro() { "${ON[@]}" "$ROOT/fit/bin/bro-fit" "$@"; }
gs_cursor() { "${BASE[@]}" gsettings get org.gnome.desktop.interface cursor-theme 2>/dev/null; }

# ---- 1. setup
log "setup: sandbox $H"
"${OFF[@]}" "$ROOT/longboard/bin/bro-longboard" ride sunset-cruise --no-hooks >/dev/null
s=$(date +%s)
"${OFF[@]}" "$ROOT/fit/lib/cursorcli" regular >"$OUT/setup.log" 2>&1 || { log "setup failed"; cat "$OUT/setup.log"; exit 1; }
log "setup: built the rainbow regular set in $(( $(date +%s) - s )) s ($(tail -1 "$OUT/setup.log"))"

# ---- 2. hidden nested Hyprland, environment from the sandbox's uwsm drop-in (= what a login gives Hyprland)
CFG="$OUT/nested.lua"
cat >"$CFG" <<'EOF'
-- fit nested_flip.sh: NESTED test instance only. No autostart, no Xwayland, no gsettings sync.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "FIT", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.config({
    general = { gaps_in = 6, gaps_out = 14, border_size = 2 },
    decoration = { rounding = 14, blur = { enabled = false }, shadow = { enabled = false } },
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = 1 },
    animations = { enabled = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgb(14,16,24)", disable_watchdog_warning = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    debug = { disable_logs = false },
})
hl.window_rule({ name = "on-fit", match = { class = ".*" }, monitor = "FIT" })
EOF
START="$T/start-nested.sh"
cat >"$START" <<EOF
#!/bin/sh
# drop the live session's environment; keep only the parent display (the hidden window) and the runtime dir
. "$H/.config/uwsm/env.d/50-hyprbro-fit"
exec env -i PATH="/usr/bin:/bin" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \\
    WAYLAND_DISPLAY="\$WAYLAND_DISPLAY" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" \\
    XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache" GSETTINGS_BACKEND=keyfile \\
    HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \\
    XCURSOR_THEME="\$XCURSOR_THEME" XCURSOR_SIZE="\$XCURSOR_SIZE" HYPRCURSOR_THEME="\$HYPRCURSOR_THEME" \\
    HYPRCURSOR_SIZE="\$HYPRCURSOR_SIZE" nice -n 10 Hyprland -c "$CFG"
EOF
chmod +x "$START"

nhc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }
nested_start() {
    local before p
    before=$(hyprctl instances -j | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
    hyprctl -i "$LIVE_SIG" eval "hl.exec_cmd('$START', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:fitflip silent', size = { 480, 270 } })" >/dev/null
    NPID="" NSIG=""
    for _ in $(seq 1 100); do
        for p in $(pgrep -f -- "Hyprland -c $CFG"); do [ "$(cat "/proc/$p/comm" 2>/dev/null)" = Hyprland ] && NPID=$p; done
        [ -n "$NPID" ] && break; sleep 0.1
    done
    [ -n "$NPID" ] || { log "nested Hyprland did not start"; return 1; }
    for _ in $(seq 1 100); do
        read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
        [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break; sleep 0.1
    done
    [ -n "$NSIG" ] || { log "nested instance never appeared"; return 1; }
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
    nhc output create headless FIT >/dev/null
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor FIT" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "FIT" })'
    ON=("${BASE[@]}" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0)
    log "nested Hyprland pid $NPID sig $NSIG (hidden: special:fitflip, headless FIT)"
}
nested_stop() {
    local p
    for p in "${CLIENTS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done; CLIENTS=()
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"; sleep 0.5; kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    [ -f "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" ] && cp "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" "$OUT/hyprland-$1.log"
    NPID=""
}
trap 'nested_stop exit' EXIT

# the nested cursor sits at a fixed spot on FIT (logical 1280x720 at 3000,0)
CX=3400 CY=260
point() { dsp "hl.dsp.cursor.move({ x = $1, y = $2 })"; sleep 0.35; }
# shot NAME: FIT with and without the cursor, then where the cursor's pixels lie relative to the hotspot
# (a headless output composites the software cursor into its frame, so the bare shot parks the nested pointer on
# the other output first)
shot() {
    dsp "hl.dsp.cursor.move({ x = 100, y = 100 })"; sleep 0.4
    WAYLAND_DISPLAY="$NSOCK" grim -o FIT "$OUT/$1-bare.png" 2>/dev/null
    point "$((CX + 2))" "$CY"; point "$CX" "$CY"
    WAYLAND_DISPLAY="$NSOCK" grim -c -o FIT "$OUT/$1.png" 2>/dev/null
    python3 - "$OUT/$1-bare.png" "$OUT/$1.png" "$2" "$3" <<'EOF'
import sys
from PIL import Image, ImageChops
a, b = Image.open(sys.argv[1]).convert("RGB"), Image.open(sys.argv[2]).convert("RGB")
hx, hy = (int(round(float(v) * 1.5)) for v in sys.argv[3:5])     # logical -> FIT pixels (scale 1.5)
box = (max(0, hx - 160), max(0, hy - 60), min(a.width, hx + 160), min(a.height, hy + 160))
d = ImageChops.difference(a.crop(box), b.crop(box)).convert("L").point(lambda v: 255 if v > 24 else 0)
bb = d.getbbox()
if not bb:
    print("none 0 0 0"); sys.exit(0)
xs = [x for y in range(d.height) for x in range(d.width) if d.getpixel((x, y))]
cx = sum(xs) / len(xs) + box[0] - hx
w = bb[2] - bb[0]; h = bb[3] - bb[1]
b.crop((box[0] + bb[0] - 8, box[1] + bb[1] - 8, box[0] + bb[2] + 8, box[1] + bb[3] + 8)).save(sys.argv[2][:-4] + "-crop.png")
print("%s %.1f %d %d" % ("goofy" if cx < -3 else ("regular" if cx > 3 else "unclear"), cx, w, h))
EOF
}
# the hyprcursor theme the compositor loaded last (its own log line)
# (the in-memory log: hyprland.log on disk is written behind the compositor)
loaded() {
    { cat "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" 2>/dev/null; hyprctl -i "$NSIG" rollinglog 2>/dev/null; } |
        grep -a 'getFullPathForThemeName: found' | tail -1 | sed 's/.*found //'
}
# wait (up to 4 s) for the theme ending in $1
wait_loaded() { for _ in $(seq 1 20); do case "$(loaded)" in */"$1") return 0 ;; esac; sleep 0.2; done; return 1; }
expect_shot() { # NAME WANT
    local r; r=$(shot "$1" "$((CX - 3000))" "$CY")
    set -- "$1" "$2" ${r:-none 0 0 0} 0 0 0
    if [ "$2" = beam ]; then   # the text beam is symmetric (never mirrored): it must just be there, from our theme
        [ "$3" = unclear ] && [ "${5:-0}" -gt 0 ] && pass "$1: the compositor draws the theme's text beam (${5}x${6} px)" \
            || fail "$1: no text beam ($3)"
        return
    fi
    [ "$3" = "$2" ] && pass "$1: on screen the arrow is $3 (body ${4} px from the hotspot, ${5}x${6} px)" \
        || fail "$1: wanted $2, the screen shows $3 ($4)"
}

nested_start || exit 1
sleep 1.5
point "$CX" "$CY"
log "compositor loaded at login: $(loaded)"
expect_shot 01-login-regular regular

# ---- 3. the flip, as Welcome runs it
s=$(date +%s%N)
bro cursors --goofy --save >"$OUT/flip.log" 2>&1; rc=$?
ms=$(( ($(date +%s%N) - s) / 1000000 ))
log "bro fit cursors --goofy --save: rc $rc in $ms ms: $(tail -1 "$OUT/flip.log")"
[ "$rc" = 0 ] && [ "$ms" -lt 15000 ] && pass "flip returned in $ms ms" || fail "flip took $ms ms (rc $rc)"
point "$((CX + 2))" "$CY"; point "$CX" "$CY"
wait_loaded HyprBro-Rainbow-Goofy-Still && pass "compositor loaded the goofy stand-in: $(loaded)" || fail "compositor theme $(loaded)"
expect_shot 02-goofy-standin goofy
log "gsettings (sandbox keyfile) cursor-theme: $(gs_cursor)"
case "$(gs_cursor)" in *Goofy*) pass "gsettings follows";; *) fail "gsettings $(gs_cursor)";; esac
grep -h 'THEME' "$H/.config/uwsm/env.d/50-hyprbro-fit" | tee -a "$OUT/results.txt" | grep -q 'Goofy' && pass "uwsm drop-in (next login) says goofy" || fail "uwsm drop-in"
grep -q 'HyprBro-Rainbow-Goofy' "$H/.config/hypr/hyprbro/30-fit.lua" && pass "Hyprland fragment (new apps) says goofy" || fail "fragment"
grep -q 'Inherits=HyprBro-Rainbow-Goofy' "$H/.icons/default/index.theme" && pass "X11 fallback says goofy" || fail "index.theme"

# ---- 4. the animated set lands in the background
for _ in $(seq 1 240); do grep -q 'cursor-finish: switched\|not switching\|already on screen' "$H/.local/state/hyprbro/fit/cursor-build.log" 2>/dev/null && break; sleep 1; done
log "background: $(grep -a 'cursor-finish' "$H/.local/state/hyprbro/fit/cursor-build.log" | tail -1)"
point "$((CX + 2))" "$CY"; point "$CX" "$CY"
wait_loaded HyprBro-Rainbow-Goofy && pass "animated goofy set loaded: $(loaded)" || fail "after background: $(loaded)"
expect_shot 03-goofy-animated goofy
sleep 0.2; WAYLAND_DISPLAY="$NSOCK" grim -c -o FIT "$OUT/03b.png"
cmp -s "$OUT/03-goofy-animated.png" "$OUT/03b.png" && fail "goofy cursor is not animating" || pass "goofy cursor animates (frames differ)"
python3 "$FIT/tests/check_stance.py" "$H/.local/share/icons/HyprBro-Rainbow-Goofy" --expect goofy | tee -a "$OUT/results.txt" | tail -1 | grep -q OK \
    && pass "decoded installed theme: mirrored hotspot" || fail "decoded theme"

# ---- 5. over app windows: GTK3 draws its own cursor (from gsettings), kitty asks the compositor (cursor-shape)
app() { # class cmd...
    local cls=$1; shift
    env -i PATH="/usr/bin:/bin" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$NSOCK" \
        XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" GDK_BACKEND=wayland GSETTINGS_BACKEND=keyfile \
        XCURSOR_THEME=HyprBro-Rainbow XCURSOR_SIZE=48 GTK_A11Y=none NO_AT_BRIDGE=1 "$@" >>"$OUT/apps.log" 2>&1 &
    CLIENTS+=($!)
    for _ in $(seq 1 100); do nhc clients 2>/dev/null | grep -qiE "class: .*($cls)" && break; sleep 0.1; done
    sleep 1.5
}
app "fit_demo|python|FitDemo" python3 "$FIT/tests/fit_demo.py" 3
point "$((CX + 2))" "$CY"; point "$CX" "$CY"
expect_shot 04-over-gtk3 goofy
# flip back while the pointer rests on the open GTK3 window: the app redraws its own cursor from gsettings
s=$(date +%s%N); bro cursors regular >>"$OUT/flip.log" 2>&1; ms=$(( ($(date +%s%N) - s) / 1000000 ))
log "bro cursor regular (built already): $ms ms, compositor: $(loaded)"
[ "$ms" -lt 8000 ] && pass "switching back took $ms ms" || fail "switching back took $ms ms"
point "$((CX + 2))" "$CY"; point "$CX" "$CY"
expect_shot 05-gtk3-live-regular regular
dsp 'hl.dsp.window.close({ window = "activewindow" })'; sleep 0.8
if command -v kitty >/dev/null; then
    app kitty kitty --class kitty -o confirm_os_window_close=0 sh -c 'exec sleep 120'
    point "$((CX + 2))" "$CY"; point "$CX" "$CY"
    expect_shot 06-over-kitty beam
    bro cursors goofy >>"$OUT/flip.log" 2>&1
    point "$((CX + 2))" "$CY"; point "$CX" "$CY"
    expect_shot 06b-kitty-live-goofy beam
    wait_loaded HyprBro-Rainbow-Goofy && pass "kitty open: the compositor switched to $(loaded)" || fail "kitty: $(loaded)"
    dsp 'hl.dsp.window.close({ window = "activewindow" })'; sleep 0.8
fi
for p in "${CLIENTS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done; CLIENTS=()

# ---- 6. a look + size (built on first use), then a relogin
s=$(date +%s%N); bro cursors set neon >>"$OUT/flip.log" 2>&1; ms=$(( ($(date +%s%N) - s) / 1000000 ))
bro cursors goofy >>"$OUT/flip.log" 2>&1
bro cursors size 64 >>"$OUT/flip.log" 2>&1
point "$((CX + 2))" "$CY"; point "$CX" "$CY"
log "neon (built on first use): $ms ms; goofy + 64: compositor: $(loaded)"
wait_loaded HyprBro-Neon-Goofy && pass "neon goofy loaded: $(loaded)" || fail "neon: $(loaded)"
expect_shot 07-neon-goofy-64 goofy
sleep 2
nested_stop session1
log "relogin: a fresh nested Hyprland with only the drop-in's environment ($(grep -h '^export HYPRCURSOR' "$H/.config/uwsm/env.d/50-hyprbro-fit" | xargs))"
nested_start || exit 1
sleep 1.5
point "$CX" "$CY"
wait_loaded HyprBro-Neon-Goofy && pass "after relogin the compositor loads $(loaded)" || fail "after relogin: $(loaded)"
expect_shot 08-relogin goofy
nested_stop session2
trap - EXIT

# the real session was never touched
now_gs=$(gsettings get org.gnome.desktop.interface cursor-theme 2>/dev/null; gsettings get org.gnome.desktop.interface cursor-size 2>/dev/null)
[ "$now_gs" = "$LIVE_GS" ] && pass "live gsettings cursor unchanged ($(echo $LIVE_GS))" || fail "LIVE GSETTINGS CHANGED: $now_gs"
[ "$(fit_canary)" = "$CANARY" ] && pass "real ~/.config untouched (canary)" || fail "REAL HOME CHANGED"
log "done: $FAILS failure(s); shots in $OUT"
exit $(( FAILS > 0 ))
