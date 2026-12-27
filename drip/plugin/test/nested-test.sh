#!/bin/bash
. "$(dirname "$0")/../../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# plugin/test/nested-test.sh - test hypr-drip in a NESTED Hyprland (a window on your screen).
#
#   plugin/test/nested-test.sh [--so PATH] SCENARIO...     (default SCENARIO: basic)
#   scenarios: basic open-stardust open-weave open-liquid open-portal open-glitch close-scatter close-glitch-out close-burn-spirit
#              openclose rapid wsswitch perapp reload unload floatfs monitor excluded liquid-float keep-popin silent
#              inert-shader inert-symbol damageprobe slowopen slowopen2 pace xray shuffle hot-swap fire-presets decks
#
# Safety: talks to the nested instance ONLY (hyprctl -i <its signature>, WAYLAND_DISPLAY=<its socket>).
# It never loads/dispatches anything into your real session, never exports environment to systemd/dbus
# (a nested Hyprland has no seat session, and HYPRLAND_NO_SD_VARS is set on top), runs no autostart,
# and only ever kills the Hyprland PID it started itself.
# Frames land in out/plugin-nested/<scenario>/*.png, the nested Hyprland log next to them.
# The nested instance runs with HYPRBRO_SENTINEL=off and a scratch HYPRBRO_DRIP_STATE_DIR, so a crash of the
# test instance can never trip the real session's crash guard.
set -uo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD
SO="$ROOT/build/hypr-drip.so"
if [ "${1:-}" = "--so" ]; then SO=$(realpath "$2"); shift 2; fi
SCENARIOS=("$@")
[ ${#SCENARIOS[@]} -eq 0 ] && SCENARIOS=(basic)
CFG="$ROOT/plugin/test/nested.lua"
OUTROOT="$ROOT/out/plugin-nested"
mkdir -p "$OUTROOT"

LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
# The nested compositor and its test clients get a throwaway HOME and XDG dirs.
# XDG_RUNTIME_DIR stays real so hyprctl and grim can find the
# nested instance's sockets there, and the nested instance only ever creates its own hypr/<sig> dir in it.
NH="${TMPDIR:-/tmp}/drip-nested-home"
mkdir -p "$NH/.config" "$NH/.local/share" "$NH/.cache" "$NH/.local/state"
JAIL=(HOME="$NH" XDG_CONFIG_HOME="$NH/.config" XDG_DATA_HOME="$NH/.local/share" XDG_CACHE_HOME="$NH/.cache" XDG_STATE_HOME="$NH/.local/state")
NPID=""; NSIG=""; NSOCK=""
GRIM_PIDS=(); CLIENT_PIDS=()

log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

preflight() {
    [ -f "$SO" ] || { log "missing $SO (run make plugin)"; exit 1; }
    env -u DISPLAY "${JAIL[@]}" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 Hyprland --verify-config -c "$CFG" 2>&1 | grep -q "^config ok" \
        || { log "nested config does not verify"; exit 1; }
}

start_nested() {
    # env -u DISPLAY: never fall back to X11; HYPRLAND_NO_SD_*: never touch systemd/dbus activation env
    env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE "${JAIL[@]}" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
        HYPRBRO_HYPR="$NH/.config/hypr" HYPRBRO_GUARD=off HYPRBRO_SENTINEL=off HYPRBRO_DRIP_STATE_DIR="${TMPDIR:-/tmp}/drip-nested-state" ${HYPRDRIP_FRAME_LOG:+HYPRDRIP_FRAME_LOG=1} \
        Hyprland -c "${CFG_RUN:-$CFG}" >"$OUT/hyprland.stdout" 2>&1 &
    NPID=$!
    for _ in $(seq 1 100); do
        read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
for i in json.load(sys.stdin):
    if i['pid']==$NPID: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
        [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
        kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died at startup"; tail -20 "$OUT/hyprland.stdout"; exit 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { log "nested instance never appeared"; stop_nested; exit 1; }
    log "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
    # draw the tests on an offscreen headless output of exact size/scale (see nested.lua)
    hc output create headless HDRIP >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HDRIP" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HDRIP" })'
    sleep 0.3
}

stop_nested() {
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && { log "nested still alive, SIGTERM $NPID"; kill "$NPID"; sleep 1; }
        kill -0 "$NPID" 2>/dev/null && { log "SIGKILL $NPID"; kill -9 "$NPID"; }
    fi
    NPID=""
    # test clients die with their compositor; make sure (only the ones this script started)
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENT_PIDS=()
}

copy_log() {
    local d="${XDG_RUNTIME_DIR}/hypr/$NSIG"
    [ -f "$d/hyprland.log" ] && cp "$d/hyprland.log" "$OUT/hyprland.log"
}

trap 'copy_log; stop_nested' EXIT

hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }

# kitty with recognizable, orientation-revealing content
open_term() { # class [extra kitty args...]
    local cls=$1; shift
    dsp "hl.dsp.focus({ monitor = \"${SHOT_OUT:-HDRIP}\" })"
    env -u DISPLAY "${JAIL[@]}" WAYLAND_DISPLAY="$NSOCK" kitty --class "$cls" --title "$cls" --start-as normal -o font_size=13 -o confirm_os_window_close=0 -o cursor_blink_interval=0 "$@" \
        sh -c "printf '\e[1;30;43m  ▲ TOP OF WINDOW $cls  ▲  \e[0m\n\n'; for i in \$(seq 1 40); do printf '\e[3%dm%02d ████ $cls line %s ████\e[0m\n' \$((i%7+1)) \$i \"\$(date +%N)\"; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.35 # first frame + open animation
}

# like open_term, but returns the moment the window is mapped (20 ms polling) so open-effect shots can be timed
open_term_fast() { # class [extra kitty args...]
    local cls=$1; shift
    dsp "hl.dsp.focus({ monitor = \"${SHOT_OUT:-HDRIP}\" })"
    env -u DISPLAY "${JAIL[@]}" WAYLAND_DISPLAY="$NSOCK" kitty --class "$cls" --title "$cls" --start-as normal -o font_size=13 -o confirm_os_window_close=0 -o cursor_blink_interval=0 "$@" \
        sh -c "printf '\e[1;30;43m  ▲ TOP OF WINDOW $cls  ▲  \e[0m\n\n'; for i in \$(seq 1 40); do printf '\e[3%dm%02d ████ $cls line %s ████\e[0m\n' \$((i%7+1)) \$i \"\$(date +%N)\"; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 400); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.02; done
}

# like open_term, with fixed content (no timestamps): two launches render the same pixels (A/B captures)
open_static() { # class
    local cls=$1
    dsp "hl.dsp.focus({ monitor = \"${SHOT_OUT:-HDRIP}\" })"
    env -u DISPLAY "${JAIL[@]}" WAYLAND_DISPLAY="$NSOCK" kitty --class "$cls" --title "$cls" --start-as normal -o font_size=13 -o confirm_os_window_close=0 \
        -o cursor_blink_interval=0 sh -c "printf '\e[1;30;43m  ▲ TOP OF WINDOW $cls  ▲  \e[0m\n\n'; for i in \$(seq 1 40); do printf '\e[3%dm%02d ████ $cls line ████ the quick brown fox\e[0m\n' \$((i%7+1)) \$i; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.35
}

cfg() { hc eval "hl.config({ plugin = { drip = { $1 } } })" >/dev/null; }

shot() { # name [output]  (async; ppm is fast to grab, converted at the end)
    local o=${2:-${SHOT_OUT:-HDRIP}}
    WAYLAND_DISPLAY="$NSOCK" grim -o "$o" -t ppm "$OUT/$1.ppm" 2>>"$OUT/grim.err" &
    GRIM_PIDS+=($!)
}

shot_sync() { # name [output]: like shot, but returns once the frame is captured (timed A/B captures)
    local o=${2:-${SHOT_OUT:-HDRIP}}
    WAYLAND_DISPLAY="$NSOCK" grim -o "$o" -t ppm "$OUT/$1.ppm" 2>>"$OUT/grim.err"
}

close_cls() { dsp "hl.dsp.window.close({ window = \"class:^($1)\$\" })"; }

finish_shots() {
    for p in "${GRIM_PIDS[@]}"; do wait "$p" 2>/dev/null; done
    GRIM_PIDS=()
    for f in "$OUT"/*.ppm; do [ -f "$f" ] && magick "$f" "${f%.ppm}.png" && rm -f "$f"; done
}

load_plugin() {
    local r; r=$(hc plugin load "${1:-$SO}" 2>&1)
    log "plugin load: $r"
    sleep 0.6 # Hyprland reloads the config after a load (applies plugin.drip.*)
}

fx_sequence() { burn_sequence "$@"; }

burn_sequence() { # prefix delays... : close happened just before
    local p=$1; shift
    local t0; t0=$(date +%s.%N)
    for d in "$@"; do
        local now; now=$(date +%s.%N)
        local wait; wait=$(python3 -c "print(max(0.0, $t0 + $d - $now))")
        sleep "$wait"; shot "${p}_t$(printf '%04.0f' "$(python3 -c "print($d*1000)")")ms"
    done
}

alive_check() {
    if kill -0 "$NPID" 2>/dev/null; then log "OK: nested Hyprland still alive"; else log "FAIL: nested Hyprland DIED"; fi
    grep -a "hypr-drip" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" 2>/dev/null | tail -30 > "$OUT/drip-log-tail.txt"
}

# ------------------------------------------------------------------------------------------ scenarios

sc_probe() { # sanity: where do windows go, what do monitors look like
    load_plugin
    open_term dripA; open_term dripB
    hc monitors > "$OUT/monitors.txt"; hc clients > "$OUT/clients.txt"; hc workspaces > "$OUT/workspaces.txt"
    shot probe
    finish_shots
}

sc_slowopen() { # diagnostics: a 5 s drop-in, shots every ~0.6 s
    load_plugin
    cfg "open_duration = 5.0"
    open_term_fast dripA
    fx_sequence S 0.1 0.6 1.2 1.8 2.4 3.0 3.6 4.4 5.5
    finish_shots
}

sc_slowopen2() { # diagnostics: second (tiled) window, 4 s drop-in
    load_plugin
    cfg "open_duration = 4.0"
    open_term dripA
    sleep 4.2
    open_term_fast dripB
    fx_sequence S 0.1 0.5 1.0 1.6 2.2 3.0 4.4
    finish_shots
}

sc_damageprobe() { # frame pacing of a drop-in on a damage-driven output (WAYLAND-1), PROBE_SO=<build> to compare
    load_plugin "${PROBE_SO:-$SO}"
    cfg "open_duration = 1.5"
    dsp 'hl.dsp.focus({ monitor = "WAYLAND-1" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 9 })'; sleep 0.3
    SHOT_OUT=WAYLAND-1 open_term_fast dripP
    log "probe window mapped"
    sleep 2.2
    close_cls dripP
    log "probe window closed"
    sleep 2.4
}

# Frame pacing (round 2): every effect steps at its monitor's refresh, never faster. Phases (gaps between them
# split the runs in tools/pace_report.py): 1 drop-in + 2 burn on HDRIP (headless, 60 Hz), 3 max_fps = 30,
# 4 debug_pace_hz = 20 (an output that delivers frames 3x faster than its refresh: the unpaced case),
# 5 HDRIP3 at 240 Hz with debug_pace_hz = 60 (frames available 4x faster than the "refresh", like evdi),
# 6 HDRIP3 at its real 240 Hz, 7 WAYLAND-1 (the nested window: paced by the parent compositor).
# PROBE_SO=<round-1 build> PACE_R1=1 runs the same phases on a build without the pacer (no debug knobs).
pace_phase() { # class duration
    local cls=$1 d=$2
    open_term_fast "$cls"; sleep "$(python3 -c "print($d + 0.6)")"
}
sc_pace() {
    load_plugin "${PROBE_SO:-$SO}"
    local D=2.5 new=1; [ -n "${PACE_R1:-}" ] && new=0
    cfg "open_duration = $D, close_duration = $D"
    pace_phase dripP $D; log "phase 1 done (drop-in, 60 Hz)"
    close_cls dripP; sleep "$(python3 -c "print($D + 0.8)")"; log "phase 2 done (burn, 60 Hz)"
    if [ $new = 1 ]; then
        cfg "max_fps = 30"; pace_phase dripQ $D; cfg "max_fps = 0"; log "phase 3 done (max_fps 30)"
        cfg "debug_pace_hz = 20"; pace_phase dripR $D; cfg "debug_pace_hz = 0"; log "phase 4 done (frames 3x faster than the refresh)"
    fi
    hc output create headless HDRIP3 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HDRIP3" && break; sleep 0.1; done
    hc monitors | grep -A2 "^Monitor HDRIP3" | head -3 > "$OUT/hdrip3.txt"
    dsp 'hl.dsp.focus({ monitor = "HDRIP3" })'; sleep 0.4
    if [ $new = 1 ]; then
        cfg "debug_pace_hz = 60"; SHOT_OUT=HDRIP3 pace_phase dripS $D; cfg "debug_pace_hz = 0"; log "phase 5 done (240 Hz frames, 60 Hz refresh)"
    fi
    SHOT_OUT=HDRIP3 pace_phase dripT $D; log "phase 6 done (240 Hz)"
    dsp 'hl.dsp.focus({ monitor = "WAYLAND-1" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 9 })'; sleep 0.3
    SHOT_OUT=WAYLAND-1 pace_phase dripW $D; log "phase 7 done (nested window output)"
    python3 "$ROOT/tools/pace_report.py" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" HDRIP HDRIP3 WAYLAND-1 | tee "$OUT/pace.txt"
}

# blur_xray A/B (perf review finding 1): the same frozen burn (debug_hold/debug_seed, static window content),
# once with the live blur under it (round 1) and once with the precomputed blur the window showed alive.
# The live look (opacity 0.7/0.5, blur 5x4, glow) over a textured wallpaper, so the frost has something to show.
cfgfor_xray() {
    local f="$OUT/nested-xray.lua"
    { cat "$CFG"; cat <<'LUA'
hl.config({ misc = { force_default_wallpaper = 2, disable_hyprland_logo = false },
            decoration = { active_opacity = 0.7, inactive_opacity = 0.5, blur = { enabled = true, size = 5, passes = 4, new_optimizations = true } } })
LUA
    } >"$f"
    env -u DISPLAY "${JAIL[@]}" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 Hyprland --verify-config -c "$f" 2>&1 | grep -q "^config ok" || return 1
    echo "$f"
}
xray_run() { # TAG LEVEL CLASS... : open the windows, close the first one frozen (debug_hold), shots
    local tag=$1 lvl=$2; shift 2
    cfg "blur_xray = $lvl, debug_hold = -1, close = \"burn\""
    local c; for c in "$@"; do open_static "$c"; done; sleep 1.2
    shot_sync "X_${tag}_0before"
    cfg "debug_hold = 0.2"; close_cls "$1"
    sleep 0.5; shot_sync "X_${tag}_1p20"
    cfg "debug_hold = 0.4"; sleep 0.25; shot_sync "X_${tag}_2p40"
    sleep 0.6; shot_sync "X_${tag}_3p40_slid"   # the neighbor (if any) has slid further in under the frozen burn
    sleep 1.0; shot_sync "X_${tag}_4p40_late"
    cfg "debug_hold = -1"; sleep 0.6
    cfg 'close = "none"'; shift; for c in "$@"; do close_cls "$c"; done; sleep 0.9
}
sc_xray() {
    load_plugin
    cfg 'open = "none", neighbor_delay = 1.2, debug_seed = 0.37'
    # deterministic placement: workspace 1 lives on HDRIP; a warm-up kitty takes the first-start latency
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.4
    cfg 'close = "none"'; open_static dripWarm; close_cls dripWarm; sleep 0.8
    if [ -n "${XRAY_ONLY_TWO0:-}" ]; then xray_run two0 0 dripA dripB; finish_shots; return; fi # diagnostics
    # two tiled windows (the neighbor slides into the freed space under the burn): levels 0, 1, 2
    xray_run two0 0 dripA dripB
    xray_run two1 1 dripA dripB
    xray_run two2 2 dripA dripB
    # one tiled window alone on its workspace (the perf review's case): levels 0, 1
    xray_run one0 0 dripA
    xray_run one1 1 dripA
    finish_shots
    grep -a "hypr-drip\] burn dripA" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" | sed 's/.*\] burn/burn/' >"$OUT/frost.txt"
    local f pair
    for pair in two0:two1 two0:two2 one0:one1; do
        for f in 0before 1p20 2p40 3p40_slid 4p40_late; do
            printf '%-10s %-12s ' "$pair" "$f"
            python3 "$ROOT/tools/img_diff.py" "$OUT/X_${pair%%:*}_$f.png" "$OUT/X_${pair##*:}_$f.png" "$OUT/cmp_${pair%%:*}-${pair##*:}_$f"
        done
    done | tee "$OUT/xray-diff.txt"
}

sc_liquid-float() { # liquid over another window's content: the meniscus lenses what is behind it
    load_plugin
    cfg 'open = "liquid", open_duration = 2.4'
    open_term dripA
    sleep 0.6
    open_term_fast dripFloat
    fx_sequence F 0.2 0.5 0.8 1.1 1.5 2.0 2.6
    finish_shots
}

sc_keep-popin() { # keep_popin = true: the drop-in plays on top of the user's bouncy popin
    load_plugin
    cfg 'keep_popin = true, open_duration = 1.6'
    open_term dripA
    open_term_fast dripB
    fx_sequence K 0.05 0.15 0.3 0.6 1.0 1.8
    finish_shots
}

sc_silent() { # a window opening on an invisible workspace gets no effect (costs nothing), it is just there
    load_plugin
    open_term dripA
    open_term_fast dripSilent
    sleep 0.3
    if grep -aq "no open effect for dripSilent: opened on an invisible workspace" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log"; then
        log "OK: silent spawn on an invisible workspace got no effect"
    else log "FAIL: silent spawn was not skipped"; fi
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.4
    shot S_ws3
    finish_shots
}

sc_basic() { # default open (stardust) + default close (burn)
    load_plugin
    open_term dripA
    open_term_fast dripB
    fx_sequence O 0.05 0.2 0.35 0.5 0.65 0.8 1.0
    sleep 0.3; shot before_close
    close_cls dripA
    burn_sequence C 0.1 0.5 1.0 1.5 2.2
    finish_shots
}

open_effect() { # effect: open one window slowly (2.4 s) and one at the real speed
    load_plugin
    cfg "open = \"$1\", open_duration = 2.4"
    open_term dripA
    open_term_fast dripB
    fx_sequence S 0.1 0.35 0.6 0.9 1.2 1.5 1.8 2.1 2.6
    cfg "open_duration = 0"
    close_cls dripB; sleep 0.4
    open_term_fast dripC
    fx_sequence R 0.05 0.15 0.3 0.45 0.6 0.8 1.0
    finish_shots
}
sc_open-stardust() { open_effect stardust; }
sc_open-liquid() { open_effect liquid; }
sc_open-portal() { open_effect portal; }
sc_open-weave() { open_effect weave; }
sc_open-glitch() { open_effect glitch; }

close_effect() {
    load_plugin
    cfg "close = \"$1\""
    open_term dripA; open_term dripB; sleep 1.0
    shot before
    close_cls dripA
    burn_sequence C 0.05 0.2 0.4 0.6 0.8 1.0 1.3
    finish_shots
}
sc_close-scatter() { close_effect scatter; }
sc_close-glitch-out() { close_effect glitch-out; }
sc_decks() { # Totality's, Abracadabro's and Moonshine's own pairs: the program plays each one, and the screen shows it
    local pair open close f lines bad=0
    differ() { magick "$OUT/$1.png" "$OUT/$2.png" -metric RMSE -compare -format '%[distortion]' info: | awk '{ exit !($1 > .02) }'; }
    load_plugin
    open_static dripBehind
    for pair in daybreak:eclipse silk:sleeve pour:nightcap; do
        open=${pair%:*} close=${pair#*:}
        cfg "open = \"$open\", close = \"$close\""
        shot_sync "$open-1-empty"
        open_term_fast "drip-$open"; sleep 0.25; shot_sync "$open-2-opening"
        sleep 3; shot_sync "$open-3-open"
        close_cls "drip-$open"; sleep 0.35; shot_sync "$open-4-closing"
        sleep 3; shot_sync "$open-5-empty"
        finish_shots
        for f in 1-empty:2-opening 2-opening:3-open 3-open:4-closing 4-closing:5-empty; do
            differ "$open-${f%:*}" "$open-${f#*:}" || { log "FAIL: $open/$close: the pictures ${f/:/ and } look the same"; bad=1; }
        done
    done
    lines=$({ cat "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log"; hc rollinglog; } | grep -aF '[hypr-drip]' | sort -u)
    for pair in daybreak:eclipse silk:sleeve pour:nightcap; do
        grep -F "first ${pair%:*} frame" <<<"$lines" | head -1 || { log "FAIL: ${pair%:*} never opened a window"; bad=1; }
        grep -F "${pair#*:} drip-${pair%:*}: " <<<"$lines" | head -1 || { log "FAIL: ${pair#*:} never closed a window"; bad=1; }
    done
    return "$bad"
}
sc_close-burn-spirit() { load_plugin; cfg 'fire = "spirit"'; open_term dripA; open_term dripB; sleep 1.0; close_cls dripA; burn_sequence C 0.3 0.6 0.9 1.3; finish_shots; }

cfgfor_fire-presets() (
    set -e
    local fire
    fire=$(jq -er '.drip.fire' "$ROOT/../longboard/decks/golden-era/deck.json")
    local path="$NH/fire-presets.lua"
    printf 'dofile([==[%s]==])\n' "$CFG" > "$path"
    printf 'if hl.get_config("plugin.drip.fire") ~= nil then hl.config({plugin={drip={fire="%s",sound=false}}}) end\n' "$fire" >> "$path"
    printf '%s\n' "$path"
)

# Render real closes from a pristine plugin. The immediate close after a
# setting change exercises the Inferno fallback on a cold program cache.
sc_fire-presets() (
    set -e
    load_plugin
    hc plugin list | grep -F 'hypr-drip'
    local golden="$ROOT/../longboard/decks/golden-era/deck.json"
    local zalgo="$ROOT/../longboard/decks/zalgo/deck.json"
    local preset fire variant frame palette custom
    palette=$(jq -er '.palette.rainbow | join(" ")' "$zalgo")
    custom=$(jq -er '.drip.fire | join(" ")' "$zalgo")
    cfg "open = \"none\", close = \"burn\", sound = false, blur = false, close_duration = 1.2, debug_seed = 0.4, palette = \"$palette\""

    capture_close() {
        local label=$1 cls=$2
        shot_sync "$label-before"
        close_cls "$cls"
        # Close is a request to the Wayland client. Begin timing the captures
        # only when Drip actually owns the closing snapshot.
        local started=false
        for _ in {1..70}; do
            if hc rollinglog | grep -F "burn $cls:" >/dev/null; then
                started=true
                break
            fi
            sleep .02
        done
        if ! "$started"; then log "Drip did not adopt $cls before capture"; return 1; fi
        for frame in {1..5}; do
            sleep .12
            shot_sync "$label-burn-$frame"
        done
        sleep .8
        shot_sync "$label-after"
        finish_shots
        python3 -I "$ROOT/plugin/test/fire-frames.py" "$OUT" "$label"
    }

    shot_sync cold-zalgo-backdrop
    open_static dripFireCold -o background='#596773' -o foreground='#ffffff'
    hc clients -j | jq -e 'any(.[]; .class == "dripFireCold" and .mapped)' >/dev/null
    cfg "fire = \"$custom\""
    capture_close cold-zalgo dripFireCold

    for preset in ${DRIP_FIRE_PRESETS:-golden-era zalgo inferno spirit hellfire palette custom}; do
        case "$preset" in
            golden-era) variant=3; fire=$(jq -er '.drip.fire' "$golden") ;;
            rainbow) variant=3; fire=rainbow ;;
            zalgo) variant=4; fire=$custom ;;
            custom)
                variant=4
                fire=$(jq -er '.sections[].options[] | select(.key == "fire_colors") | .default | join(" ")' "$ROOT/customize/drip.json") ;;
            inferno) variant=0; fire=$preset ;;
            spirit) variant=1; fire=$preset ;;
            hellfire) variant=2; fire=$preset ;;
            palette) variant=3; fire=$preset ;;
            *) log "unknown Fire preset $preset"; return 1 ;;
        esac
        cfg "fire = \"$fire\""
        log "close $preset with fire $fire"
        # Query the plugin without needing damage, a new frame, or stderr.
        local fire_status ready=false deadline=$((SECONDS + 7))
        while (( SECONDS < deadline )); do
            fire_status=$(hc -j dripfire)
            if jq -e --argjson variant "$variant" '.variant == $variant and .status == "ready"' <<<"$fire_status" >/dev/null; then
                ready=true
                break
            fi
            if jq -e --argjson variant "$variant" '.variant == $variant and .status == "failed"' <<<"$fire_status" >/dev/null; then
                log "fire $preset failed to prepare ($fire_status)"
                return 1
            fi
            sleep .05
        done
        if ! "$ready"; then log "fire $preset readiness timed out ($fire_status)"; return 1; fi
        shot_sync "$preset-backdrop"
        open_static "dripFire-$preset" -o background='#596773' -o foreground='#ffffff'
        hc clients -j | jq -e --arg cls "dripFire-$preset" 'any(.[]; .class == $cls and .mapped)' >/dev/null
        capture_close "$preset" "dripFire-$preset"
    done
    {
        cat "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log"
        hc rollinglog
    } > "$OUT/fire-events.txt"
    python3 -I "$ROOT/plugin/test/fire-frames.py" --timing "$OUT/fire-events.txt" ${DRIP_FIRE_PRESETS:-golden-era zalgo inferno spirit hellfire palette custom}
)

sc_openclose() { # open, then close while the drop-in still plays; then close another one right after it mapped
    load_plugin
    open_term dripA
    open_term_fast dripB
    sleep 0.25; close_cls dripB
    fx_sequence X 0.05 0.3 0.8 1.5
    open_term_fast dripC
    close_cls dripC
    fx_sequence Y 0.05 0.3 0.8 1.5
    finish_shots
}

sc_rapid() { # 6 windows within ~1 s (max_concurrent 4: the rest pop in normally), then close 5 at once
    load_plugin
    for c in dripA dripB dripC dripD dripE dripF; do open_term_fast "$c"; done
    fx_sequence O 0.1 0.4 0.8
    sleep 0.8; shot before_close
    for c in dripA dripB dripC dripD dripE; do close_cls "$c"; sleep 0.02; done
    burn_sequence R 0.15 0.45 0.8 1.2 1.6 2.2
    finish_shots
}

sc_wsswitch() { # open, switch workspace mid-effect, come back mid-effect; open on an invisible workspace
    load_plugin
    cfg 'open_duration = 1.6'
    open_term dripA
    open_term_fast dripB
    sleep 0.3; dsp 'hl.dsp.focus({ workspace = 2 })'
    fx_sequence W 0.05 0.25
    dsp 'hl.dsp.focus({ workspace = 1 })'
    fx_sequence W2 0.1 0.4 0.9
    # silent spawn onto workspace 3 (invisible): must cost nothing, window just there when we look
    hc dispatch 'hl.dsp.exec_cmd("true")' >/dev/null 2>&1
    finish_shots
}

sc_perapp() { # per_app rules: dripPortal -> portal, dripLiquid -> liquid + scatter close, dripNone -> none
    load_plugin
    open_term dripA
    open_term_fast dripPortal; fx_sequence P 0.15 0.35 0.6
    open_term_fast dripNone;   fx_sequence N 0.05 0.2
    open_term_fast dripLiquid; fx_sequence L 0.15 0.4 0.7
    sleep 0.6; close_cls dripLiquid
    burn_sequence LC 0.1 0.4 0.8
    close_cls dripNone
    burn_sequence NC 0.05 0.2
    finish_shots
}

sc_reload() { # config reload mid-effect (open and close), then a changed setting applies to the next effect
    load_plugin
    cfg 'open_duration = 1.6'
    open_term dripA
    open_term_fast dripB
    sleep 0.3; hc reload >/dev/null; log "reloaded config mid-drop-in"
    fx_sequence L 0.05 0.4 0.9 1.6
    close_cls dripA
    sleep 0.35; hc reload >/dev/null; log "reloaded config mid-burn"
    burn_sequence LB 0.05 0.4 0.9 1.6
    cfg 'open = "portal", open_duration = 0'
    open_term_fast dripC
    fx_sequence S 0.1 0.3 0.5
    finish_shots
}

sc_unload() { # unload mid-drop-in and mid-burn, then load again and play again
    load_plugin
    cfg 'open_duration = 2.0'
    open_term dripA; open_term dripB
    open_term_fast dripC
    sleep 0.3
    close_cls dripA
    sleep 0.3; shot U_before_unload
    hc plugin unload "$SO" >"$OUT/unload.txt" 2>&1; log "unload: $(cat "$OUT/unload.txt")"
    burn_sequence U 0.05 0.3
    load_plugin
    open_term_fast dripD
    fx_sequence U2 0.2 0.5
    close_cls dripB
    burn_sequence U3 0.3 0.9
    finish_shots
}

sc_floatfs() { # floating and fullscreen windows
    load_plugin
    open_term dripA; open_term dripF; open_term dripG
    dsp 'hl.dsp.window.float({ action = "set", window = "class:^(dripF)$" })'
    dsp 'hl.dsp.window.resize({ x = 700, y = 420, window = "class:^(dripF)$" })' ; sleep 0.4
    close_cls dripF
    burn_sequence F 0.3 0.8 1.3
    dsp 'hl.dsp.window.fullscreen({ action = "set", window = "class:^(dripG)$" })'; sleep 0.5
    shot G_before
    close_cls dripG
    burn_sequence G 0.2 0.6 1.0 1.5
    finish_shots
}

sc_monitor() { # second monitor at scale 1 (like the DisplayLink ones); remove it mid-effect
    load_plugin
    hc output create headless HDRIP2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HDRIP2" && break; sleep 0.1; done
    hc monitors | grep -E "^Monitor|scale|at " > "$OUT/monitors.txt"
    dsp 'hl.dsp.focus({ monitor = "HDRIP2" })'; sleep 0.3
    SHOT_OUT=HDRIP2 open_term dripM
    SHOT_OUT=HDRIP2 open_term_fast dripN
    SHOT_OUT=HDRIP2 fx_sequence M 0.2 0.5
    close_cls dripM
    sleep 0.4; shot M_on_scale1 HDRIP2; sleep 0.25
    hc output remove HDRIP2 >/dev/null; log "removed monitor HDRIP2 mid-effect"
    sleep 2.0
    dsp 'hl.dsp.focus({ monitor = "HDRIP" })'; sleep 0.2
    open_term dripA; open_term dripB; close_cls dripA
    burn_sequence M2 0.4 0.9
    finish_shots
}

sc_excluded() { # exclude_class match -> vanilla popin + popout
    load_plugin
    open_term dripA
    open_term_fast dripExcluded
    fx_sequence X 0.05 0.2
    close_cls dripExcluded
    burn_sequence XC 0.08 0.2
    finish_shots
}

sc_inert-shader() { # a build whose shader fails to compile must stay inert + notify once
    load_plugin "$ROOT/build/dev-broken-shader/hypr-drip.so"
    open_term dripA; open_term dripB
    shot I_notification
    close_cls dripA
    burn_sequence I 0.08 0.25 0.6
    finish_shots
}

sc_inert-symbol() { # a build looking for a non-existent hook symbol: close effects off, drop-ins still work
    load_plugin "$ROOT/build/dev-bad-symbol/hypr-drip.so"
    open_term dripA
    open_term_fast dripB
    fx_sequence Y 0.2 0.5
    close_cls dripA
    burn_sequence Y2 0.08 0.25 0.6
    finish_shots
}

shuffle_windows() {
    local stage=$1 count=$2
    for ((i=1; i<=count; ++i)); do
        local cls="drip${stage}$i"
        cfg 'debug_hold = 0.35'
        open_term_fast "$cls"
        hc -j clients | jq -e --arg cls "$cls" 'any(.[]; .class == $cls and .mapped)' >/dev/null
        sleep .2
        shot_sync "$stage-$i-open"
        cfg 'debug_hold = -1'
        sleep .35
        cfg 'debug_hold = 0.35'
        close_cls "$cls"
        sleep .2
        shot_sync "$stage-$i-close"
        cfg 'debug_hold = -1'
        sleep .35
    done
}

sc_shuffle() (
    set -eo pipefail
    load_plugin
    cfg 'open = "shuffle", close = "shuffle", per_app = "", open_duration = 0.25, close_duration = 0.25, debug_seed = 0.4'
    shuffle_windows Safe 4
    cfg 'open = "portal|glitch", close = "burn|glitch-out"'
    shuffle_windows Mixed 2
    cfg 'open = "glitch", close = "glitch-out"'
    shuffle_windows Only 2
    cfg 'open = "none", close = "none", per_app = "dripApp => open=liquid|portal close=burn|scatter"'
    shuffle_windows App 2
    finish_shots
    # The file logger can buffer its last block. The rolling log supplies the tail.
    {
        cat "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log"
        hc rollinglog
    } | python3 -I "$ROOT/plugin/test/shuffle-log.py" | tee "$OUT/results.txt"
)

cfgfor_hot-swap() (
    set -e
    : "${DRIP_SWAP_FROM:?pass the old Drip .so as DRIP_SWAP_FROM}"
    local lib="$NH/.local/lib/hyprbro/drip" cfg="$NH/hot-swap.lua" commit from to
    mkdir -p "$lib"
    commit=$(Hyprland --version-json | jq -r .commit)
    from="hypr-drip-$(sha256sum "$DRIP_SWAP_FROM" | cut -c1-12).so"
    to="hypr-drip-$(sha256sum "$SO" | cut -c1-12).so"
    test "$from" != "$to"
    cp "$DRIP_SWAP_FROM" "$lib/$from"
    cp "$SO" "$lib/$to"
    printf '%s\t%s\n%s\t%s\n' "$from" "$commit" "$to" "$commit" >"$lib/builds"
    echo "$from" >"$lib/current"
    echo "$to" >"$lib/next"
    env "${JAIL[@]}" HYPRBRO_ROOT="$ROOT/.." "$ROOT/hooks/install" --fragment >/dev/null
    printf 'dofile([==[%s]==])\ndofile([==[%s]==])\n' "$CFG" "$ROOT/../hypr/hyprbro.lua" >"$cfg"
    printf '%s\n' "$cfg"
)

sc_hot-swap() (
    set -eo pipefail
    local lib="$NH/.local/lib/hyprbro/drip" st="$NH/.local/state/hyprbro" old new
    old=$(cat "$lib/current")
    new=$(cat "$lib/next")
    jq -e --arg build "$old" 'any(.plugins[]; .loaded and (.path | endswith($build)))' "$st/loader.json"
    mv "$lib/next" "$lib/current"
    env "${JAIL[@]}" "$ROOT/../bin/bro" hooks reload
    for _ in {1..60}; do
        jq -e --arg build "$new" 'any(.plugins[]; .loaded and (.path | endswith($build)))' "$st/loader.json" >/dev/null && break
        sleep .1
    done
    jq -e --arg build "$new" 'any(.plugins[]; .loaded and (.path | endswith($build)))' "$st/loader.json"
    hc plugin list | tee "$OUT/plugins-after-swap.txt"
    test "$(hc plugin list | grep -c 'hypr-drip')" = 1
    cfg 'open = "portal|glitch", close = "none", per_app = "", open_duration = 0.25, debug_seed = 0.4'
    open_term dripSwap1
    close_cls dripSwap1
    sleep .4
    open_term dripSwap2
    {
        cat "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log"
        hc rollinglog
    } | grep -E '\[hypr-drip\] (portal|glitch) for dripSwap' | sort -u | tee "$OUT/effects.txt"
    grep -Fq 'portal for dripSwap' "$OUT/effects.txt"
    grep -Fq 'glitch for dripSwap' "$OUT/effects.txt"
)

for s in "${SCENARIOS[@]}"; do
    if [[ "$s" == shuffle || "$s" == hot-swap || "$s" == fire-presets ]]; then
        if [[ "$(realpath "$XDG_RUNTIME_DIR")" == "/run/user/$(id -u)" ||
              "${WAYLAND_DISPLAY:-}" == */* || ! -S "$XDG_RUNTIME_DIR/${WAYLAND_DISPLAY:-}" || -n "$LIVE_SIG" ]]; then
            log "$s requires a private parent compositor and runtime directory"; exit 1
        fi
    fi
done
preflight
for s in "${SCENARIOS[@]}"; do
    OUT="$OUTROOT/$s"; rm -rf "$OUT"; mkdir -p "$OUT"
    log "=== scenario $s"
    CFG_RUN=$CFG
    if declare -F "cfgfor_$s" >/dev/null; then CFG_RUN=$("cfgfor_$s") || { log "FAIL: no config for $s"; exit 1; }; fi
    start_nested
    "sc_$s"
    scenario_status=$?
    if [[ "$scenario_status" != 0 && "$s" == fire-presets ]]; then
        hc rollinglog > "$OUT/fire-events.txt" || true
        exit "$scenario_status"
    fi
    if [[ "$scenario_status" != 0 && ( "$s" == shuffle || "$s" == hot-swap || "$s" == decks ) ]]; then exit "$scenario_status"; fi
    sleep 0.3
    alive_check
    hc plugin list > "$OUT/plugins.txt" 2>&1
    copy_log
    stop_nested
done
log "done: $OUTROOT"
