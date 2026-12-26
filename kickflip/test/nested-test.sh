#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# kickflip/test/nested-test.sh - exercise hypr-kickflip.so in a NESTED Hyprland.
#
#   test/nested-test.sh [--so PATH] [--keep] SCENARIO...      (default: basic)
#   scenarios: see sc_* below (basic jump rapid swipe flick flickmodes reverse openclose special unload reload
#              multimon hidpi rotated createdestroy fullscreen pinned ride backdrops perf)
#
# Safety (CHARTER rule 1): talks ONLY to the instance it starts (hyprctl -i <its signature>,
# WAYLAND_DISPLAY=<its socket>), disables the nested window's output, never exports environment to
# systemd/dbus (HYPRLAND_NO_SD_*), no Xwayland, no autostart, cursor:sync_gsettings_theme=false, every
# client gets a scratch XDG_* environment, and only PIDs it started are killed. One nested compositor at a time.
# Frames: plugin:kickflip:debug_dump writes every cube frame as PPM; they are turned into PNG strips in
# $OUTROOT/<scenario>/ (contact sheets: strip-*.png).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
SO="$ROOT/build/hypr-kickflip.so"
KEEP=0
while [ $# -gt 0 ]; do
    case "$1" in
        --so) SO=$(realpath "$2"); shift 2 ;;
        --keep) KEEP=1; shift ;;
        *) break ;;
    esac
done
SCENARIOS=("$@")
[ ${#SCENARIOS[@]} -eq 0 ] && SCENARIOS=(basic)
CFG="$ROOT/test/nested.lua"
export TMPDIR="${TMPDIR:-$HOME/.cache/hyprbro/tmp/kickflip}"
mkdir -p "$TMPDIR"
OUTROOT="${KF_OUT:-$TMPDIR/nested}"
WALLPAPER="${KF_WALLPAPER:-$ROOT/../longboard/decks/golden-era/wallpaper.jpg}"
# Every process this harness starts gets a sandbox HOME and ALL FOUR XDG dirs inside it (CHARTER incident
# 2026-11-25: agent shells export XDG_* pointing at the real home, so HOME alone is not a sandbox).
# XDG_RUNTIME_DIR stays real: that is where Hyprland's per-instance sockets live.
SANDBOX="$TMPDIR/sandbox"
mkdir -p "$OUTROOT" "$SANDBOX"/{.config,.cache,.local/share,.local/state} "$SANDBOX/state"
# an array, not a function: `"${SBX[@]}" cmd &` makes $! the command itself (env execs it), so the
# harness can wait for / stop exactly the process it started
SBX=(env -u DISPLAY HOME="$SANDBOX" XDG_CONFIG_HOME="$SANDBOX/.config" XDG_CACHE_HOME="$SANDBOX/.cache"
     XDG_DATA_HOME="$SANDBOX/.local/share" XDG_STATE_HOME="$SANDBOX/.local/state")

LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
NPID=""; NSIG=""; NSOCK=""; OUT=""
CLIENT_PIDS=()

log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

preflight() {
    [ -f "$SO" ] || { log "missing $SO (make build)"; exit 1; }
    if pgrep -u "$(id -u)" -f "Hyprland -c $CFG" >/dev/null; then log "another kickflip nested Hyprland is running"; exit 3; fi
}

hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }
kf() { hyprctl -i "$NSIG" kickflip "$@"; }
kset() { hc eval "hl.config({ plugin = { kickflip = { $1 } } })" >/dev/null; }

start_nested() { # [extra plugin settings as a Lua table literal]
    "${SBX[@]}" env -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
        KICKFLIP_SO="$SO" GLIBC_TUNABLES="${KF_TUNABLES:-}" KF_PERSIST="${KF_PERSIST:-4}" HYPRDRIP_FRAME_LOG="${HYPRDRIP_FRAME_LOG:-}" KICKFLIP_TEST=1 HYPRBRO_SENTINEL=off HYPRBRO_KICKFLIP_SENTINEL=off HYPRBRO_KICKFLIP_STATE_DIR="$SANDBOX/state" HYPRBRO_STATE="$SANDBOX/state" HYPR_BURN_SENTINEL=off \
        KICKFLIP_EXTRA="${1:-}" HYPRBRO_HYPR="$SANDBOX/.config/hypr" HYPRBRO_GUARD=off HYPRBRO_NO_LIVE=1 \
        nice -n 10 Hyprland -c "$CFG" >"$OUT/hyprland.stdout" 2>&1 &
    NPID=$!
    for _ in $(seq 1 400); do # a fresh sandbox builds its font/shader caches first: allow 40 s
        read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
for i in json.load(sys.stdin):
    if i['pid']==$NPID: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
        [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
        kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died at startup"; tail -20 "$OUT/hyprland.stdout"; exit 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { log "nested instance never appeared"; stop_nested; exit 1; }
    hc output create headless HKICK >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK " && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HKICK" })'
    log "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
    hc dismissnotify >/dev/null 2>&1
    start_shell
    sleep 0.6
}

start_shell() { # wallpaper + bar (Quickshell) inside the sandbox
    "${SBX[@]}" WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" QT_QPA_PLATFORM=wayland \
        KF_WALLPAPER="$WALLPAPER" KF_FAKE_PLASMA="${KF_FAKE_PLASMA:-0}" KF_WS_WALLPAPERS="${KF_WS_WALLPAPERS:-}" \
        KF_WS_DELAY_MS="${KF_WS_DELAY_MS:-0}" KF_WS_FADE_MS="${KF_WS_FADE_MS:-0}" qs -p "$ROOT/test/shell.qml" >"$OUT/shell.log" 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 60); do hc layers 2>/dev/null | grep -q "kf-test-bar" && break; sleep 0.1; done
}

stop_nested() {
    [ -n "$NPID" ] || return 0
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && { log "nested still alive, SIGTERM $NPID"; kill "$NPID"; sleep 1; }
        kill -0 "$NPID" 2>/dev/null && { log "SIGKILL $NPID"; kill -9 "$NPID"; }
    fi
    wait "$NPID" 2>/dev/null
    for p in "${CLIENT_PIDS[@]}"; do wait "$p" 2>/dev/null; done
    CLIENT_PIDS=()
    NPID=""
}

copy_log() {
    local d="${XDG_RUNTIME_DIR}/hypr/$NSIG"
    [ -n "$NSIG" ] && [ -f "$d/hyprland.log" ] && cp "$d/hyprland.log" "$OUT/hyprland.log"
}
trap 'copy_log; stop_nested' EXIT

# kitty with big, colorful, orientation-revealing content
open_term() { # class [workspace]
    local cls=$1 ws=${2:-}
    [ -n "$ws" ] && dsp "hl.dsp.focus({ workspace = $ws })" && sleep 0.15
    "${SBX[@]}" WAYLAND_DISPLAY="$NSOCK" \
        kitty --class "$cls" --title "$cls" -o font_size=15 -o confirm_os_window_close=0 -o background_opacity=0.9 \
        sh -c "printf '\e[1;30;43m  ▲ TOP  $cls  ▲  \e[0m\n\n'; for i in \$(seq 1 40); do printf '\e[3%dm%02d ██████ $cls ██████ line\e[0m\n' \$((i%7+1)) \$i; done; exec sleep 900" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.4
}

dump_on() { mkdir -p "$OUT/frames/$1"; kset "debug_dump = \"$OUT/frames/$1\""; }
dump_off() { kset 'debug_dump = ""'; }
shot() { "${SBX[@]}" WAYLAND_DISPLAY="$NSOCK" grim -o "${2:-HKICK}" "$OUT/$1.png" 2>>"$OUT/grim.err"; }

# PPM frames -> PNGs + a contact sheet (every Nth frame, small)
strip() { # dumpname [every]
    local d="$OUT/frames/$1" every=${2:-2}
    [ -d "$d" ] || return 0
    local files=() i=0
    for f in "$d"/frame-*.ppm; do
        [ -f "$f" ] || continue
        if [ $((i % every)) -eq 0 ]; then files+=("$f"); fi
        i=$((i+1))
    done
    [ ${#files[@]} -gt 0 ] || { log "strip $1: no frames"; return 0; }
    magick montage "${files[@]}" -resize 320x -tile 6x -geometry +2+2 -background '#222' "$OUT/strip-$1.png" 2>/dev/null
    for f in "$d"/frame-*.ppm; do magick "$f" -resize 50% "${f%.ppm}.png" 2>/dev/null && rm -f "$f"; done
    log "strip $1: $i frames -> $OUT/strip-$1.png"
}

# real-time capture (no dump slowdown): wf-recorder on the headless output, then 60 fps PNG frames + sheet
REC_PID=""
rec_start() { # name [output]
    mkdir -p "$OUT/rec"
    "${SBX[@]}" WAYLAND_DISPLAY="$NSOCK" nice -n 10 wf-recorder -y -o "${2:-HKICK}" -r 60 -c libx264rgb -p preset=ultrafast -p crf=10 -f "$OUT/rec/$1.mkv" >"$OUT/rec/$1.log" 2>&1 &
    REC_PID=$!
    sleep 0.6
}
rec_stop() { # name [every] [count]
    [ -n "$REC_PID" ] || return 0
    kill -INT "$REC_PID" 2>/dev/null; wait "$REC_PID" 2>/dev/null; REC_PID=""
    local d="$OUT/rec/$1" every=${2:-2} count=${3:-36}
    mkdir -p "$d"
    ffmpeg -loglevel error -y -i "$OUT/rec/$1.mkv" -vf "fps=60,scale=640:-1" "$d/%04d.png" 2>>"$OUT/rec/$1.log"
    # motion window: from 2 frames before the first big change to 6 frames after the last one
    python3 -I - "$d" "$every" "$count" "$OUT/rec-$1.png" <<'PY'
import sys, subprocess, glob, os
d, every, count, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
fs = sorted(glob.glob(d + "/*.png"))
def diff(a, b):
    r = subprocess.run(["magick", "compare", "-metric", "AE", "-fuzz", "3%", a, b, "null:"], capture_output=True, text=True)
    try: return float(r.stderr.split()[0])
    except Exception: return 0.0
moving = [i for i in range(1, len(fs)) if diff(fs[i-1], fs[i]) > 0.01 * 640 * 360]
if not moving:
    print("no motion"); sys.exit(0)
lo, hi = max(0, moving[0] - 2), min(len(fs) - 1, moving[-1] + 6)
sel = fs[lo:hi + 1][::every][:count]
subprocess.run(["magick", "montage", *sel, "-resize", "320x", "-tile", "6x", "-geometry", "+2+2", "-background", "#222", out])
print(f"motion frames {lo}..{hi} ({hi - lo + 1} frames = {(hi - lo + 1) / 60 * 1000:.0f} ms), sheet of {len(sel)}")
PY
    log "rec $1 -> $OUT/rec-$1.png"
}

alive() {
    if kill -0 "$NPID" 2>/dev/null; then log "OK: nested Hyprland alive"; else log "FAIL: nested Hyprland DIED"; return 1; fi
}
status() { kf > "$OUT/status-$1.txt" 2>&1; cat "$OUT/status-$1.txt" | sed 's/^/    /'; }
wait_idle() { # wait until no transition runs (max 5 s); the switch is picked up at the next frame
    sleep 0.1
    for _ in $(seq 1 50); do kf | grep -q "^running on" || return 0; sleep 0.1; done
    log "WARN: transition still running after 5 s"
}
active_ws() { hc activeworkspace -j | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'; }

setup_ws() { # four workspaces with distinct content on HKICK
    open_term kfA 1; open_term kfB 2; open_term kfC 3; open_term kfD 4
    open_term kfA2 1
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.8
}

# ------------------------------------------------------------------------------------------ scenarios

sc_studio() {
    setup_ws
    local key val name gesture
    for name in tight soft pop current calmer calmest; do
        case "$name" in
            tight|soft|pop) kset "settle = \"$name\", bar = \"fixed\"";;
            *) kset "settle = \"tight\", flick_mode = \"momentum\", flick_preset = \"$name\"";;
        esac
        for gesture in 240:160 240:114; do
            dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
            dump_on "$name-$gesture"
            kf test swipe 3 "m$gesture" >/dev/null
            wait_idle
            dump_off
            shot "$name-$gesture-end"
            # The second flick disambiguates calmer from calmest.
            case "$name" in current|calmer|calmest) ;; *) break;; esac
        done
    done
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    for key in zoom fov edge_glow shine holo rays reflection rays_mix; do
        local low high default
        read -r low high default < <(jq -r --arg key "$key" '.sections[].options[]|select(.key==$key)|[.min,.max,.default]|@tsv' "$ROOT/customize/kickflip.json")
        for val in "$low" "$high"; do
            kset "$key = $val"
            kf test pose 0.45 1 >/dev/null; sleep 0.35
            shot "$key-$val"
            kf test pose off >/dev/null; kf test drop >/dev/null; wait_idle
        done
        kset "$key = $default"
    done
}

sc_studio_poses() {
    setup_ws
    local backdrop pose bar
    for backdrop in starfield grid embers aurora rain wallpaper solid; do
        kset "backdrop = \"$backdrop\""
        for pose in 0.12 0.19 0.26 0.33 0.40 0.47 0.54 0.61 0.68 0.75 0.82 0.89; do
            kf test pose "$pose" 1 >/dev/null
            sleep 0.1
            shot "$backdrop-$pose"
        done
        kf test pose off >/dev/null; kf test drop >/dev/null; wait_idle
    done
    for bar in fixed ride; do
        kset "bar = \"$bar\""
        for pose in 0.12 0.22 0.32 0.42 0.52 0.62 0.72 0.82 0.92; do
            kf test pose "$pose" 1 >/dev/null
            sleep 0.1
            shot "$bar-$pose"
        done
        kf test pose off >/dev/null; kf test drop >/dev/null; wait_idle
    done
}

sc_studio_motion() {
    setup_ws
    local val frame
    for val in 0 2; do
        kset "rays_ambient = $val, rays = 2, rays_mix = 1, backdrop = \"solid\""
        kf test pose 0.45 1 >/dev/null; sleep 0.2
        for frame in {01..16}; do
            shot "ambient-$val-$frame"
            sleep 0.06
        done
        kf test pose off >/dev/null; kf test drop >/dev/null; wait_idle
    done
    for val in 0.2 3; do
        dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
        kset "spin_speed = $val"
        dump_on "spin_speed-$val"
        dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle
        dump_off
        shot "spin_speed-$val-end"
    done
}

sc_basic() { # keyboard next / prev, frame strips
    setup_ws
    shot before
    dump_on next; dsp 'hl.dsp.focus({ workspace = "m+1" })'; wait_idle; dump_off
    log "after next: ws $(active_ws)"
    dump_on prev; dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; dump_off
    log "after prev: ws $(active_ws)"
    shot after
    status basic
    strip next 2; strip prev 2
}

sc_speed() { # real-time recordings: keyboard spin at spin_speed 1.0 / 0.6, jump by 3
    setup_ws
    rec_start next1; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; sleep 0.2; rec_stop next1 1 36
    kset 'spin_speed = 0.6'
    rec_start next06; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; sleep 0.2; rec_stop next06 1 48
    kset 'spin_speed = 1.0'
    rec_start jump3; dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.05; dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle; sleep 0.2; rec_stop jump3 1 48
    status speed
}

sc_pace() { # an unpaced output (no refresh in its mode, like evdi): captures must stay near the refresh rate
    hc output create headless HKICK4 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK4" && break; sleep 0.1; done
    hc monitors -j | python3 -c 'import json,sys; [print("  ", m["name"], m["width"], m["height"], m["refreshRate"]) for m in json.load(sys.stdin)]'
    dsp 'hl.dsp.focus({ monitor = "HKICK4" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 41 })'; sleep 0.3; open_term kfP1
    dsp 'hl.dsp.focus({ workspace = 42 })'; wait_idle; open_term kfP2
    kf test reset-stats >/dev/null
    for _ in 1 2; do dsp 'hl.dsp.focus({ workspace = 41 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 42 })'; wait_idle; done
    status pace-refresh
    # force 20 Hz pacing on the 60 Hz output: early frames must be skipped, timer wakeups must keep it going
    kf test pace-hz 20 >/dev/null; kf test reset-stats >/dev/null
    for _ in 1 2; do dsp 'hl.dsp.focus({ workspace = 41 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 42 })'; wait_idle; done
    status pace-20hz
    kf test pace-hz 0 >/dev/null
}

sc_jump() { # jump by 3 faces (1 -> 4) and back
    setup_ws
    dump_on jump3; dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle; dump_off
    log "after jump: ws $(active_ws)"
    dump_on jumpback; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off
    status jump
    strip jump3 2; strip jumpback 2
}

sc_rapid() { # alternating switches mid-flip
    setup_ws
    dump_on rapid
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.08
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.06
    dsp 'hl.dsp.focus({ workspace = "m-1" })'; sleep 0.10
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.05
    dsp 'hl.dsp.focus({ workspace = "m+1" })'
    wait_idle; dump_off
    log "after rapid: ws $(active_ws) (expect 4)"
    status rapid
    strip rapid 2
}

sc_swipe() { # synthetic 3-finger swipes: slow commit, slow revert, reverse mid-swipe
    setup_ws
    kset 'debug = 2'
    dump_on commit; kf test swipe 3 m200:350:60 ; sleep 1.2; wait_idle; dump_off
    log "after slow 66% swipe: ws $(active_ws) (expect 2)"
    dump_on revert; kf test swipe 3 m110:350:120 ; sleep 1.2; wait_idle; dump_off
    log "after slow 37% swipe: ws $(active_ws) (expect 2)"
    dump_on reverse; kf test swipe 3 m260:250,200:250:80 ; sleep 1.4; wait_idle; dump_off
    log "after reverse swipe: ws $(active_ws) (expect 2)"
    status swipe
    strip commit 2; strip revert 2; strip reverse 2
}

sc_hold() { # 4-finger hold: stays pulled back while held, spins across faces, drops on the face under the fingers
    setup_ws
    dump_on hold; kf test swipe 4 m700:900:250 ; sleep 2.0; wait_idle; dump_off
    log "after 4-finger hold across 2.3 faces: ws $(active_ws) (expect 3)"
    dump_on hold3; kf test swipe 3 m700:900:250 ; sleep 2.0; wait_idle; dump_off
    log "after the same drag with 3 fingers: ws $(active_ws) (expect 5 = new, or 4)"
    status hold
    strip hold 3; strip hold3 3
}

sc_coexist() { # with the plugins that are live on this machine (private copies), wobble and motion blur
    local pdir="$SANDBOX/plugins"; rm -f "$pdir"/*.so; mkdir -p "$pdir"
    local pacer burn drip
    pacer="$HOME/.local/lib/hypr-pacer/$(cat "$HOME/.local/lib/hypr-pacer/current" 2>/dev/null)"
    burn="$HOME/.local/lib/hypr-burn/hypr-burn.so"
    # drip (HyprBro's successor of hypr-burn) replaced hypr-burn on the live desktop: test that pair when it exists
    drip="$HOME/.local/lib/hyprbro/drip/$(head -n1 "$HOME/.local/lib/hyprbro/drip/current" 2>/dev/null)"
    [ -f "$drip" ] && burn=""
    for f in "$pacer" "$burn" "$drip"; do [ -n "$f" ] && [ -f "$f" ] && cp -f "$f" "$pdir/"; done
    for f in "$pdir"/*.so; do log "load $(basename "$f"): $(hc plugin load "$f" 2>&1)"; done
    sleep 0.8
    hc plugin list > "$OUT/plugins-loaded.txt" 2>&1
    hc eval 'hl.config({ decoration = { wobble = { enabled = true }, motion_blur = { enabled = true, samples = 7 } } })' >/dev/null
    setup_ws
    dump_on coexist-next; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off; expect_ws coexist-next 2
    kf test swipe 3 m220:300 >/dev/null; sleep 1.2; wait_idle; expect_ws coexist-swipe 3
    # burn a window while flipping away from its workspace
    dump_on coexist-burn; dsp 'hl.dsp.window.close({ window = "class:^(kfC)$" })'; sleep 0.05; dsp 'hl.dsp.focus({ workspace = 4 })'; sleep 1.5; wait_idle; dump_off
    expect_ws coexist-burn 4
    # wobble: float + move a window, switch right away
    dsp 'hl.dsp.window.float({ action = "set", window = "class:^(kfD)$" })'; sleep 0.2
    dsp 'hl.dsp.window.move({ x = 300, y = 200, window = "class:^(kfD)$" })'; sleep 0.03
    dump_on coexist-wobble; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off; expect_ws coexist-wobble 1
    kill -0 "$NPID" 2>/dev/null && res coexist-alive "ok" || res coexist-alive "FAIL (compositor died)"
    kf | head -1 | grep -q INERT && res coexist-inert "FAIL (kickflip went inert)" || res coexist-inert "ok (still active)"
    grep -a "pacer\|burn\|drip" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" | grep -ai "error\|inert\|fail" | head -5 > "$OUT/other-plugin-errors.txt"
    status coexist
    for d in coexist-next coexist-burn coexist-wobble; do strip "$d" 2; done
}

sc_plasma() { # the fake plasma (animated bottom layer "cursor-fluid") never shows on faces, never forces re-renders
    setup_ws
    hc layers > "$OUT/layers.txt"
    dsp 'hl.dsp.focus({ workspace = 9 })'; wait_idle; sleep 0.3
    shot plasma-empty-desktop
    kf test pose 0.35 1 >/dev/null; sleep 0.5; shot plasma-empty-pose; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    shot plasma-desktop
    kf test pose 0.5 1 >/dev/null; sleep 0.5; shot plasma-pose; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    kf test reset-stats >/dev/null
    dump_on plasma; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    status plasma
    strip plasma 3
}

sc_blur() { # pre-blur reuse (perf review): one background blur per spin, reused for every later face capture; the
            # negative control: the same animated bottom layer NOT excluded must invalidate the blur on its commits
    [ "${KF_FAKE_PLASMA:-0}" = 1 ] || log "WARN: run with KF_FAKE_PLASMA=1 (the animated bottom layer is the control)"
    setup_ws
    local c1 r1 c2 r2
    kf test reset-stats >/dev/null
    dump_on blur-excluded; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    status blur-excluded
    read -r c1 r1 < <(sed -n 's/^background blur: \([0-9]*\) computed, \([0-9]*\) reused.*/\1 \2/p' "$OUT/status-blur-excluded.txt")
    kset 'exclude_layers = "^$"'   # the plasma now lands on the faces (and in the blur): every commit invalidates it
    sleep 0.3; kf test reset-stats >/dev/null
    dump_on blur-control; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    status blur-included
    read -r c2 r2 < <(sed -n 's/^background blur: \([0-9]*\) computed, \([0-9]*\) reused.*/\1 \2/p' "$OUT/status-blur-included.txt")
    kset 'exclude_layers = "^(cursor-fluid)$"'
    if [ "${c1:-99}" -le 4 ] && [ "${r1:-0}" -ge 4 ]; then res blur-reuse "ok ($c1 computed, $r1 reused in 2 spins)"
    else res blur-reuse "FAIL ($c1 computed, $r1 reused in 2 spins)"; fi
    if [ "${c2:-0}" -ge $(( ${c1:-0} * 3 + 6 )) ]; then res blur-invalidate "ok (animated bottom layer on faces: $c2 computed, $r2 reused)"
    else res blur-invalidate "FAIL (animated bottom layer on faces: $c2 computed, $r2 reused)"; fi
    strip blur-excluded 3; strip blur-control 3
}

sc_scanaxis() { # full-resolution frozen poses on the 1.5x and the rotated output: the neon line width and the
                # halo's scanlines (3 logical px pitch, along the user's rows) must hold on every output
    local o n=0
    for o in HKICK2 HKICK3; do
        hc output create headless "$o" >/dev/null
        for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor $o" && break; sleep 0.1; done
    done
    for o in HKICK2 HKICK3; do
        n=$((n + 1))
        dsp "hl.dsp.focus({ monitor = \"$o\" })"; sleep 0.3
        open_term "kfX$n"; sleep 0.4; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.4; open_term "kfY$n"; sleep 0.4
        dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; sleep 0.3
        kf test pose 0.35 1 >/dev/null; sleep 0.6; shot "pose-$o" "$o"
        kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    done
    hc monitors > "$OUT/monitors.txt"
}

# ------------------------------------------------------------------------------------------ round 2

active_on() { hc -j monitors 2>/dev/null | python3 -c "import json,sys; [print(m['activeWorkspace']['id']) for m in json.load(sys.stdin) if m['name']=='$1']"; }
running_dir() { # "<pos> <target>" of the transition on HKICK right now -> +1 forward / -1 backward / 0
    kf | python3 -c '
import re,sys
for l in sys.stdin:
    m = re.match(r"running on (\S+): pos (-?[0-9.]+) vel -?[0-9.]+ target (-?[0-9]+)", l)
    if m:
        p, t = float(m.group(2)), int(m.group(3))
        print(1 if t > p + 0.01 else (-1 if t < p - 0.01 else 0)); break
else:
    print("none")'
}

sc_flickmodes() { # compare identical gestures with the real plugin's release decisions and renderer
    setup_ws
    kset 'swipe_distance = 300, settle = "tight"'
    if [[ -n "${KF_WS_WALLPAPERS:-}" ]]; then
        kset "wallpapers = \"$KF_WS_WALLPAPERS\", wallpaper_layers = \"^kf-test-wallpaper$\""
    fi
    local table="$OUT/flick-modes.tsv" mode label start gesture expected actual failed=0
    printf 'mode\tgesture\tfrom\tto\tfaces\texpected\n' >"$table"
    for mode in one momentum; do
        # The first pass verifies the plugin's default.
        if [[ "$mode" == momentum ]]; then kset 'flick_mode = "momentum"'; fi
        while IFS=' ' read -r label start gesture expected; do
            dsp "hl.dsp.focus({ workspace = $start })"; wait_idle
            if [[ "$label" == hard ]]; then
                shot "$mode-start" || return 1
                dump_on "$mode"
            fi
            kf test swipe 3 "$gesture" >/dev/null
            sleep 0.2; wait_idle
            actual=$(active_ws) || return 1
            printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$mode" "$label" "$start" "$actual" "$((actual-start))" "$expected" >>"$table"
            kf | grep -m1 '^swipe ' >>"$OUT/flick-swipes.log"
            if [[ "$label" == hard ]]; then
                dump_off
                shot "$mode-end" || return 1
            fi
            if [[ "$((actual-start))" != "$expected" ]]; then failed=1; fi
        done <<CASES
slow-short 1 m135:700 0
slow-commit 1 m165:850 1
slow-multi 1 m765:2200 3
held 1 m120:60:300 0
normal 1 m120:100 1
hard 1 m330:64 $([[ "$mode" == one ]] && echo 1 || echo 3)
hard-back 4 330:64 $([[ "$mode" == one ]] && echo -1 || echo -3)
CASES
    done
    cat "$table"
    return "$failed"
}

sc_flickpresets() { # synthetic swipes at several speeds x the three flick presets: how many faces each one carries
    setup_ws
    kset 'flick_mode = "momentum"'
    local dist; dist=$(hc -j getoption gestures:workspace_swipe_distance | python3 -c 'import json,sys; print(json.load(sys.stdin).get("int",300))')
    local table="$OUT/flick-table.txt"
    printf '%-34s %8s %8s %8s\n' "swipe (travel faces @ faces/s)" current calmer calmest >"$table"
    # travel:speed:tail  (tail: a slow last 16 ms, like fingers easing off before lifting)
    local cases=("0.30:1.0:" "0.30:1.8:" "0.30:3.0:" "0.20:4.5:" "0.45:0.6:" "0.55:0.6:" "0.80:5.0:" "0.80:7.0:" "1.20:12.0:" "0.40:4.0:tail" "0.80:6.0:tail")
    local c preset row moved
    for c in "${cases[@]}"; do
        IFS=: read -r tr sp tail <<<"$c"
        row=$(printf '%.2f @ %4.1f f/s%s' "$tr" "$sp" "${tail:+ (+ slow tail)}")
        local cols=()
        for preset in current calmer calmest; do
            kset "flick_preset = \"$preset\""
            dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; sleep 0.15
            local dx ms seg
            dx=$(python3 -c "print(round($tr*$dist))"); ms=$(python3 -c "print(max(16,round($tr/$sp*1000)))")
            seg="m$dx:$ms"
            [ -n "$tail" ] && seg="$seg,m$(python3 -c "print(max(1,round(0.15*$sp*$dist*0.016)))"):16"
            kf test swipe 3 "$seg" >/dev/null; sleep 0.25; wait_idle
            moved=$(( $(active_on HKICK) - 1 ))
            cols+=("$moved")
            kf | grep -m1 '^swipe ' >>"$OUT/flick-swipes.log"
        done
        printf '%-34s %8s %8s %8s\n' "$row" "${cols[0]}" "${cols[1]}" "${cols[2]}" >>"$table"
    done
    kset 'flick_preset = ""'
    sed 's/^/    /' "$table"
    # the calmer presets never carry further than round 1
    if awk 'NR>1 { if ($(NF-1) > $(NF-2) || $NF > $(NF-1)) bad=1 } END { exit bad }' "$table"; then res flick-presets "ok (calmer <= current, calmest <= calmer on every swipe)"
    else res flick-presets "FAIL (a calmer preset carried further: see $table)"; fi
}

sc_wrap() { # wrap: past the last workspace the cube continues onto the first - keyboard (m+1/m-1) and swipes agree
    setup_ws
    kset 'wrap = true'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle
    local d
    dump_on wrap-next; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.06; d=$(running_dir); wait_idle; dump_off
    expect_ws wrap-key-next 1
    [ "$d" = 1 ] && res wrap-key-next-dir "ok (4 -> 1 turns forward)" || res wrap-key-next-dir "FAIL (direction $d)"
    dump_on wrap-prev; dsp 'hl.dsp.focus({ workspace = "m-1" })'; sleep 0.06; d=$(running_dir); wait_idle; dump_off
    expect_ws wrap-key-prev 4
    [ "$d" = -1 ] && res wrap-key-prev-dir "ok (1 -> 4 turns backward)" || res wrap-key-prev-dir "FAIL (direction $d)"
    # absolute jump 4 -> 2 takes the short way round (forward 2 = backward 2: tie goes Hyprland's way)
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    dsp 'hl.dsp.focus({ workspace = 4 })'; sleep 0.06; d=$(running_dir); wait_idle
    [ "$d" = -1 ] && res wrap-jump-short "ok (1 -> 4 is one step back)" || res wrap-jump-short "FAIL (direction $d)"
    # swipes through the seam
    dump_on wrap-swipe-next; kf test swipe 3 m220:300 >/dev/null; sleep 0.25; wait_idle; dump_off; expect_ws wrap-swipe-next 1
    kf test swipe 3 220:300 >/dev/null; sleep 0.25; wait_idle; expect_ws wrap-swipe-prev 4
    # hold mode spins freely across the seam: 2.3 faces forward from 4 -> 2
    kf test swipe 4 m700:900:250 >/dev/null; sleep 2.2; wait_idle; expect_ws wrap-hold 2
    kset 'wrap = false'
    dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle
    dump_on nowrap-next; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.06; d=$(running_dir); wait_idle; dump_off
    [ "$d" = -1 ] && res nowrap-rewinds "ok (wrap off: 4 -> 1 rewinds backwards)" || res nowrap-rewinds "FAIL (direction $d)"
    strip wrap-next 2; strip nowrap-next 2; strip wrap-swipe-next 2
}

sc_prism() { # wrap + prism: a true N-sided prism (2 = a card flip, 3 = triangular) next to the 90-degree cube
    hc output create headless HKICK2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK2" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; sleep 0.3
    local base; base=$(active_on HKICK2)
    open_term kfP1; sleep 0.5
    dsp "hl.dsp.focus({ workspace = $((base + 20)) })"; sleep 0.3; open_term kfP2; sleep 0.6
    dsp "hl.dsp.focus({ workspace = $base })"; wait_idle
    kset 'wrap = true, prism = true'; sleep 0.2
    local p
    for p in 0.2 0.5 0.8; do kf test pose $p 1 >/dev/null; sleep 0.5; shot "prism2-at-$p" HKICK2; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3; done
    dsp "hl.dsp.focus({ workspace = $((base + 21)) })"; sleep 0.3; open_term kfP3; sleep 0.6
    dsp "hl.dsp.focus({ workspace = $base })"; wait_idle
    for p in 0.25 0.5; do kf test pose $p 1 >/dev/null; sleep 0.5; shot "prism3-at-$p" HKICK2; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3; done
    dump_on prism3-spin; dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; dump_off
    kset 'prism = false'
    for p in 0.25 0.5; do kf test pose $p 1 >/dev/null; sleep 0.5; shot "cube3-at-$p" HKICK2; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3; done
    kset 'wrap = false, prism = false'
    strip prism3-spin 2
}

sc_look2() { # round-2 look: holo foil at several angles, light A/B/C, embers + rain backdrops, GPU cost
    setup_ws
    local h p r b
    for h in 0 0.7 1.4; do
        kset "holo = $h"
        for p in 0.12 0.3 0.5; do kf test pose $p 1 >/dev/null; sleep 0.45; shot "holo-$h-at-$p"; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.25; done
    done
    kset 'holo = 0.7'
    for r in "0:0.6" "0.7:0" "0.7:1" "0.7:0.6" "1.4:0.6"; do
        kset "rays = ${r%%:*}, rays_mix = ${r##*:}"
        kf test pose 0.35 1 >/dev/null; sleep 0.45; shot "rays-${r%%:*}-mix-${r##*:}"; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.25
    done
    kset 'rays = 0.7, rays_mix = 0.6'
    kset 'backdrop = "embers", accent = "#ff3b1f", accent2 = "#3dff7a", bg = "#0c0606", palette = "#ff3b1f #ff8a1f #ffd21f #3dff7a"'
    kf test pose 0.4 1 >/dev/null; sleep 0.5; shot backdrop-embers; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    kset 'backdrop = "rain", accent = "#00ff66", accent2 = "#9dffcb", bg = "#020a04", palette = "#00ff66 #9dffcb #3dffb0 #00c853"'
    kf test pose 0.4 1 >/dev/null; sleep 0.5; shot backdrop-rain; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    kset 'backdrop = "starfield", accent = "#38d9de", accent2 = "#b669ff", bg = "#0b0d12", palette = "#ff4545 #ff922b #ffdf44 #45da72 #38d9de #5185ff #b669ff"'
    # GPU cost of the cube pass: everything on vs holo + rays off
    for b in on off; do
        if [ "$b" = off ]; then kset 'holo = 0, rays = 0'; fi
        kf test reset-stats >/dev/null
        for _ in 1 2 3; do dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; done
        status "look2-gpu-$b"
    done
    kset 'holo = 0.7, rays = 0.7'
    dump_on look2-spin; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    strip look2-spin 2
}

sc_wallpapers() { # per-face wallpapers: each face shows its own workspace's image; the hand-off does not pop
    # run with KF_WS_WALLPAPERS set (the test shell then switches its wallpaper per workspace at rest, like longboard)
    setup_ws
    local L; L=$(cd "$ROOT/../longboard/decks" && pwd)
    local WPS="$L/golden-era/wallpaper.jpg;$L/hellfire/wallpaper.jpg;$L/hyperborea/wallpaper.jpg;$L/vaporwave/wallpaper.jpg"
    kset "wallpapers = \"$WPS\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    # options set by eval reach the decoder at the next spin start (a config reload does it at once)
    dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    local ready=""
    for _ in $(seq 1 60); do ready=$(kf | sed -n 's/^per-face wallpapers: \([0-9]*\) ready.*/\1/p'); [ "${ready:-0}" -ge 4 ] && break; sleep 0.25; done
    [ "${ready:-0}" -ge 4 ] && res wp-decoded "ok ($ready images decoded ahead)" || res wp-decoded "FAIL ($(kf | grep 'per-face'))"
    local p
    for p in 0.3 0.5 1.5 2.5; do kf test pose $p 1 >/dev/null; sleep 0.5; shot "wp-pose-$p"; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3; done
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; sleep 0.4
    dump_on wp-spin; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; sleep 0.5; dump_off
    shot wp-rest-2
    # the hand-off: the last cube frame vs the screen at rest (same workspace, same image)
    local last; last=$(ls "$OUT/frames/wp-spin"/frame-*.ppm 2>/dev/null | tail -n1)
    if [ -n "$last" ]; then
        python3 -I - "$last" "$OUT/wp-rest-2.png" >"$OUT/handoff-diff.txt" 2>&1 <<'PY'
import sys
from PIL import Image, ImageChops
a = Image.open(sys.argv[1]).convert("RGB")
b = Image.open(sys.argv[2]).convert("RGB").resize(a.size)
d = ImageChops.difference(a, b).convert("L")
w, h = a.size
# below the bar (34 px at scale 1), above the bottom edge: the wallpaper + windows
crop = d.crop((0, int(h * 0.08), w, h))
hist = crop.histogram()
n = sum(hist)
mean = sum(i * c for i, c in enumerate(hist)) / max(n, 1)
big = sum(hist[24:]) / max(n, 1)
print(f"mean {mean:.2f}/255, >24/255 on {big*100:.2f}% of pixels")
PY
        local m; m=$(sed -n 's/^mean \([0-9.]*\).*/\1/p' "$OUT/handoff-diff.txt")
        log "hand-off: $(cat "$OUT/handoff-diff.txt")"
        if python3 -c "import sys; sys.exit(0 if float('${m:-99}') < 4.0 else 1)"; then res wp-handoff "ok ($(cat "$OUT/handoff-diff.txt"))"; else res wp-handoff "FAIL ($(cat "$OUT/handoff-diff.txt"))"; fi
    else
        res wp-handoff "FAIL (no dumped frames)"
    fi
    kset 'wrap = true'; dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle; sleep 0.3
    dump_on wp-wrap; dsp 'hl.dsp.focus({ workspace = "m+1" })'; wait_idle; dump_off
    kset 'wrap = false'
    status wallpapers
    kset 'wallpapers = ""'
    strip wp-spin 2; strip wp-wrap 2
}

sc_holdlong() { # a hold-and-marvel session longer than the watchdog timeout still ends with the spring settle
    setup_ws
    kset 'timeout = 1.5'
    kf test reset-stats >/dev/null
    kf test swipe 4 m250:2600:300 >/dev/null; sleep 3.6; wait_idle
    local last; last=$(kf | sed -n 's/^last: //p')
    if grep -q '^settled' <<<"$last"; then res holdlong "ok (released after 2.9 s > timeout 1.5 s: $last)"; else res holdlong "FAIL ($last)"; fi
    kset 'timeout = 4'
}

# the hand-off with longboard's at-rest switch: last cube frame vs the screen right after the spin ended
handoff_check() { # name frames-dir
    local last shotf="$OUT/$1-rest.png"
    shot "$1-rest"
    last=$(ls "$OUT/frames/$2"/frame-*.ppm 2>/dev/null | tail -n1)
    [ -n "$last" ] || { res "$1" "FAIL (no dumped frames)"; return; }
    local out
    out=$(python3 -I - "$last" "$shotf" <<'PY'
import sys
from PIL import Image, ImageChops
a = Image.open(sys.argv[1]).convert("RGB")
b = Image.open(sys.argv[2]).convert("RGB").resize(a.size)
d = ImageChops.difference(a, b).convert("L")
w, h = a.size
crop = d.crop((0, int(h * 0.08), w, h))
hist = crop.histogram()
n = sum(hist)
mean = sum(i * c for i, c in enumerate(hist)) / max(n, 1)
big = sum(hist[24:]) / max(n, 1)
print(f"{mean:.2f} {big*100:.2f}")
PY
)
    local m=${out%% *} big=${out##* }
    if python3 -c "import sys; sys.exit(0 if float('$m') < 4.0 and float('$big') < 2.0 else 1)"; then res "$1" "ok (mean $m/255, >24/255 on $big% of pixels)"
    else res "$1" "FAIL (mean $m/255, >24/255 on $big% of pixels)"; fi
}

sc_wpdeck() { # a real longboard set (KF_WP_DECK, default golden-era) on the cube, wrap on; at rest the test shell
              # switches like bro-sendd (KF_WS_DELAY_MS / KF_WS_FADE_MS) - run via: KF_WP_DECK=hellfire ...
    # run with KF_PERSIST=3: a ring of exactly three workspaces = the three panels, so the wrap seam is 3 -> 1
    local deck=${KF_WP_DECK:-golden-era}
    local D; D=$(cd "$ROOT/../longboard/decks/$deck" && pwd)
    open_term kfA 1; open_term kfB 2; open_term kfC 3
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.8
    kset "wallpapers = \"$D/wallpaper.jpg;$D/wallpaper-2.jpg;$D/wallpaper-3.jpg\", wallpaper_layers = \"^(kf-test-wallpaper)$\", wallpaper_wait = ${KF_WP_WAIT:-0.45}, wrap = true, debug = ${KF_DEBUG:-0}"
    dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    local ready=""
    for _ in $(seq 1 60); do ready=$(kf | sed -n 's/^per-face wallpapers: \([0-9]*\) ready.*/\1/p'); [ "${ready:-0}" -ge 3 ] && break; sleep 0.25; done
    [ "${ready:-0}" -ge 3 ] && res "$deck-decoded" "ok ($ready panels)" || res "$deck-decoded" "FAIL ($(kf | grep 'per-face'))"
    local p
    for p in 0.5 1.5 2.5; do kf test pose $p 1 >/dev/null; sleep 0.55; shot "$deck-corner-$p"; kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3; done
    # keyboard 1 -> 2: the switch happens before the spin; the crossfade runs under the cube
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; sleep 0.6
    dump_on "$deck-key"; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    handoff_check "$deck-handoff-key" "$deck-key"
    # a swipe released almost on the face: short settle, the crossfade starts at release - the hand-off waits
    sleep 0.6
    dump_on "$deck-swipe"; kf test swipe 3 m255:600 >/dev/null; sleep 0.15; wait_idle; dump_off
    handoff_check "$deck-handoff-swipe" "$deck-swipe"
    # the wrap corner: 3 -> 1 through the seam (panel 3 flows back into panel 1)
    dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; sleep 0.6
    dump_on "$deck-wrap"; dsp 'hl.dsp.focus({ workspace = "m+1" })'; wait_idle; dump_off
    handoff_check "$deck-handoff-wrap" "$deck-wrap"
    status "$deck"
    local waits; waits=$(sed -n 's/.*hand-off waits \([0-9]*\).*/\1/p' "$OUT/status-$deck.txt")
    log "hand-off waits: ${waits:-0} (the client switched late: ${KF_WS_DELAY_MS:-0} ms + ${KF_WS_FADE_MS:-0} ms fade)"
    if [ "${KF_EXPECT_WAIT:-0}" = 1 ]; then
        [ "${waits:-0}" -ge 1 ] && res "$deck-handoff-waited" "ok ($waits hand-offs held the flat frame until the client's crossfade was over)" || res "$deck-handoff-waited" "FAIL (never waited)"
    fi
    kset 'wallpapers = "", wrap = false'
    strip "$deck-key" 2; strip "$deck-wrap" 2
}

# ---------------------------------------------------------------------------------------- round 3: walls
# compare a dumped frame / shot region against a wallpaper panel scaled like a client shows it (cover)
panel_diff() { # image panel [box x0,y0,x1,y1 as fractions]
    python3 -I - "$1" "$2" "${3:-0.55,0.15,0.95,0.85}" <<'PY'
import sys
from PIL import Image, ImageChops, ImageOps
a = Image.open(sys.argv[1]).convert("RGB")
p = ImageOps.fit(Image.open(sys.argv[2]).convert("RGB"), a.size, Image.LANCZOS)
x0, y0, x1, y1 = [float(v) for v in sys.argv[3].split(",")]
w, h = a.size
box = (int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))
d = ImageChops.difference(a.crop(box), p.crop(box)).convert("L")
hist = d.histogram()
n = sum(hist)
print(f"{sum(i * c for i, c in enumerate(hist)) / max(n, 1):.2f}")
PY
}

sc_settle() { # the cube's own settle: synthetic swipes x settle presets; overshoot (deg) and settle time from the swipe log
    setup_ws
    local table="$OUT/settle-table.txt" preset c
    printf '%-30s %22s %22s %22s\n' "swipe (travel @ speed)" pop tight soft >"$table"
    local cases=("0.60:1.5" "0.70:3.0" "0.80:6.0" "0.85:10.0" "1.30:12.0")
    for c in "${cases[@]}"; do
        IFS=: read -r tr sp <<<"$c"
        local cols=()
        for preset in pop tight soft; do
            kset "settle = \"$preset\", flick_preset = \"calmer\""
            dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; sleep 0.15
            local dx ms
            dx=$(python3 -c "print(round($tr*300))"); ms=$(python3 -c "print(max(16,round($tr/$sp*1000)))")
            kf test swipe 3 "m$dx:$ms" >/dev/null; sleep 0.25; wait_idle
            cols+=("$(kf | grep -m1 '^swipe ' | sed -n 's/.*overshoot \([0-9.]*\) deg, settled in \([0-9]*\) ms.*/\1 deg \/ \2 ms/p')")
        done
        printf '%-30s %22s %22s %22s\n' "$(printf '%.2f @ %4.1f f/s' "$tr" "$sp")" "${cols[0]:-?}" "${cols[1]:-?}" "${cols[2]:-?}" >>"$table"
    done
    # chained: a second flick while the first still settles (1 -> 2 -> 3 back to back)
    for preset in pop tight; do
        kset "settle = \"$preset\""
        dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; sleep 0.15
        kf test swipe 3 m240:60 >/dev/null; sleep 0.16; kf test swipe 3 m240:60 >/dev/null; sleep 0.25; wait_idle
        printf '%-30s %s\n' "chained 1->2->3 ($preset)" "$(kf | grep -m1 '^swipe ' | sed -n 's/.*overshoot \([0-9.]*\) deg, settled in \([0-9]*\) ms.*/\1 deg \/ \2 ms/p')" >>"$table"
    done
    local chained; chained=$(sed -n 's/^chained 1->2->3 (tight) *\([0-9.]*\) deg.*/\1/p' "$table")
    if python3 -c "import sys; sys.exit(0 if '$chained' and float('$chained') <= 1.0 else 1)"; then res settle-chained "ok (a flip chained onto a settling one: $chained deg with tight)"
    else res settle-chained "FAIL (tight chained: '${chained}' deg)"; fi
    kset 'settle = "tight"'
    sed 's/^/    /' "$table"
    # tight never rings: every tight cell (the second "deg" of a row) at most 3 degrees
    if python3 -I - "$table" <<'PY'
import re, sys
bad = False
for line in open(sys.argv[1]).read().splitlines()[1:]:
    if "chained" in line:
        continue
    degs = [float(x) for x in re.findall(r"([0-9.]+) deg", line)]
    if len(degs) < 2 or degs[1] > 3.0:
        bad = True
sys.exit(1 if bad else 0)
PY
    then res settle-tight "ok (tight overshoot <= 3 deg on every synthetic swipe)"
    else res settle-tight "FAIL (see $table)"; fi
}

sc_dripfaces() { # a window closed right before a switch: Drip's burn keeps playing on the face that turns away
                 # (DRIP_SO = the drip build under test; the score counts bright fire pixels in the cube frames)
    [ -n "${DRIP_SO:-}" ] && [ -f "$DRIP_SO" ] || { res drip-faces "FAIL (set DRIP_SO to a drip build)"; return; }
    local got; got=$(hc plugin load "$DRIP_SO" 2>&1); log "load drip: $got" # from its own place: Halfpipe takes no copy
    [ "$got" = ok ] || { res drip-faces "FAIL (drip did not load: $got)"; return; }
    sleep 0.8
    hc eval 'hl.config({ plugin = { drip = { close = "burn", close_duration = 3.0, open = "none" } } })' 2>&1 | head -1
    setup_ws
    dsp 'hl.dsp.focus({ workspace = 1 })'; open_term kfBurn 1; sleep 1.2
    dump_on drip-faces
    dsp 'hl.dsp.window.close({ window = "class:^(kfBurn)$" })'; sleep 0.06
    dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle
    dump_off
    # the closed window's region on face 1 in the first cube frames (the cube is still nearly flat): with the burn it
    # still shows the window's text and blocks (lots of detail), without it the smooth wallpaper
    python3 -I - "$OUT/frames/drip-faces" >"$OUT/fire-score.txt" <<'PY'
import glob, sys
from PIL import Image, ImageFilter, ImageStat
fr = sorted(glob.glob(sys.argv[1] + "/frame-*.ppm"))[1:5]
vals = []
for f in fr:
    im = Image.open(f).convert("L")
    w, h = im.size
    reg = im.crop((int(w * 0.56), int(h * 0.08), int(w * 0.92), int(h * 0.42)))
    vals.append(ImageStat.Stat(reg.filter(ImageFilter.FIND_EDGES)).mean[0])
print(f"{sum(vals) / max(len(vals), 1):.2f}")
PY
    log "detail in the closed window's region on the turning face: $(cat "$OUT/fire-score.txt")"
    # Drip says when it draws a burn into the picture of a face (mode 2). On a busy PC the log gets there after the turn.
    for _ in $(seq 1 50); do
        got=$(grep -ac 'burn pass HKICK mode 2 ws 1 selected [1-9]' "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log")
        [ "$got" -gt 0 ] && break; sleep 0.1
    done
    if [ "$got" -gt 0 ]; then res drip-faces "ok (the burn is on the turning face in $got pictures)"; else res drip-faces "FAIL (no burn on the turning face)"; fi
    strip drip-faces 2
}

sc_ambient() { # a 3 s hold at an angle: the light shafts drift and shimmer while the cube stands still
    setup_ws
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    dump_on ambient
    kf test swipe 4 m140:300:3200 >/dev/null; sleep 4.2; wait_idle
    dump_off
    # during the hold the cube is still (faces unchanged) but the light moves
    python3 -I - "$OUT/frames/ambient" >"$OUT/ambient.txt" <<'PY'
import glob, sys
from PIL import Image, ImageChops, ImageStat
fr = sorted(glob.glob(sys.argv[1] + "/frame-*.ppm"))
ims = [Image.open(f).convert("L").resize((320, 180)) for f in fr]
# the hold: frames whose middle (the cube) does not change any more
still = [i for i in range(1, len(ims)) if ImageStat.Stat(ImageChops.difference(ims[i].crop((110, 40, 210, 140)), ims[i - 1].crop((110, 40, 210, 140)))).mean[0] < 0.6]
late = still[len(still) // 3:] if len(still) > 9 else still
edge = [ImageStat.Stat(ImageChops.difference(ims[i].crop((0, 20, 60, 160)), ims[i - 1].crop((0, 20, 60, 160)))).mean[0] for i in late]
print(f"{len(fr)} {len(still)} {sum(edge) / max(len(edge), 1):.3f}")
PY
    local n still motion; read -r n still motion <"$OUT/ambient.txt"
    log "hold: $n frames, $still with the cube still; light motion beside the cube during the hold: $motion"
    if python3 -c "import sys; sys.exit(0 if int('$still') > 60 and float('$motion') > 0.05 else 1)"; then res ambient "ok (the light keeps moving while the cube is held still: $motion)"
    else res ambient "FAIL ($n frames, $still still, motion $motion)"; fi
}

sc_walls() { # native per-workspace wallpapers with the cube OFF: the first frame of a new workspace already has its
             # picture, stock slides carry each workspace's picture, glass blurs the right one, unload -> fallback
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    local P1="$D/wallpaper.jpg" P2="$D/wallpaper-2.jpg" P3="$D/wallpaper-3.jpg"
    setup_ws
    kset "enabled = false, wallpapers = \"$P1;$P2;$P3\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    # (the test shell shows panel 1 everywhere: whatever differs per workspace comes from walls)
    local ready=""
    for _ in $(seq 1 80); do ready=$(kf | sed -n 's/^per-face wallpapers: \([0-9]*\) ready.*/\1/p'); [ "${ready:-0}" -ge 3 ] && break; sleep 0.25; done
    kf | grep '^walls' | sed 's/^/    /'
    local flag="$SANDBOX/state/kickflip/walls.json"
    if [ -f "$flag" ] && grep -q "\"instance\": \"$NSIG\"" "$flag"; then res walls-flag "ok (walls.json names this instance)"; else res walls-flag "FAIL ($(cat "$flag" 2>&1))"; fi
    # 1. instant switch (no workspace animation): the very first frame of empty workspace 5 shows panel 2
    hc eval 'hl.animation({ leaf = "workspaces", enabled = false })' >/dev/null
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.5; shot walls-before-ws1
    kset 'debug = 3'; dump_on walls-instant
    dsp 'hl.dsp.focus({ workspace = 5 })'; sleep 0.6
    dump_off; kset 'debug = 0'
    kf | grep '^walls' | sed 's/^/    after the switch: /'
    # the switch frame = the first frame that differs from the screen before the switch (frames are only rendered on
    # damage: the first dumped frame may already be it)
    local first last d1 dlast
    first=$(python3 -I - "$OUT/frames/walls-instant" "$OUT/walls-before-ws1.png" <<'PY'
import glob, sys
from PIL import Image, ImageChops
fr = sorted(glob.glob(sys.argv[1] + "/frame-*.ppm"))
prev = Image.open(sys.argv[2]).convert("L").resize((160, 90))
for f in fr:
    im = Image.open(f).convert("L").resize((160, 90))
    if sum(ImageChops.difference(im, prev).histogram()[40:]) > 800:
        print(f); break
    prev = im
PY
)
    if [ -n "$first" ]; then
        d1=$(panel_diff "$first" "$P2" "0.05,0.15,0.95,0.95"); dlast=$(panel_diff "$first" "$P1" "0.05,0.15,0.95,0.95")
        log "first frame on ws 5: vs panel 2 $d1, vs panel 1 (the fallback) $dlast"
        if python3 -c "import sys; sys.exit(0 if float('$d1') < 6 and float('$dlast') > 2 * float('$d1') else 1)"; then
            res walls-first-frame "ok (the switch frame already shows panel 2: diff $d1 vs $dlast for panel 1)"
        else res walls-first-frame "FAIL (panel 2 diff $d1, panel 1 diff $dlast)"; fi
    else res walls-first-frame "FAIL (no frame after the switch differs from workspace 1: $(ls "$OUT/frames/walls-instant" | wc -l) frames)"; fi
    shot walls-ws5
    # 2. stock slide (cube off): each workspace carries its own picture
    hc eval 'hl.animation({ leaf = "workspaces", enabled = true, speed = 5, bezier = "quick", style = "slide" })' >/dev/null
    dsp 'hl.dsp.focus({ workspace = 6 })'; sleep 0.6
    kset 'debug = 3'; dump_on walls-slide
    dsp 'hl.dsp.focus({ workspace = 5 })'; sleep 0.8
    dump_off; kset 'debug = 0'
    # 3. glass: a translucent window over panel 3 (workspace 3) - compare later against the native-client reference
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 1.0; shot walls-glass-ws3
    # 4. plugin off -> the client's layer (fallback) takes over, the flag goes away: the screen after unload equals the
    #    screen with walls switched off (the wallpaper client's own picture)
    kset 'walls = false'; sleep 0.6; shot walls-off-ws3
    [ ! -f "$flag" ] && res walls-off-flag "ok (walls = false removes the flag)" || res walls-off-flag "FAIL (flag still there)"
    kset 'walls = true'; sleep 0.6
    [ -f "$flag" ] && res walls-on-flag "ok (walls = true writes it again)" || res walls-on-flag "FAIL (no flag)"
    hc plugin unload "$SO" >/dev/null 2>&1; sleep 0.8
    shot walls-unloaded-ws3
    [ ! -f "$flag" ] && res walls-unload-flag "ok (flag removed on unload)" || res walls-unload-flag "FAIL (flag still there)"
    local du; du=$(python3 -I - "$OUT/walls-unloaded-ws3.png" "$OUT/walls-off-ws3.png" <<'PY'
import sys
from PIL import Image, ImageChops
a = Image.open(sys.argv[1]).convert("L"); b = Image.open(sys.argv[2]).convert("L")
w, h = a.size
hist = ImageChops.difference(a.crop((0, int(h * 0.06), w, h)), b.crop((0, int(h * 0.06), w, h))).histogram()
print(f"{sum(i * c for i, c in enumerate(hist)) / sum(hist):.2f}")
PY
)
    if python3 -c "import sys; sys.exit(0 if float('$du') < 2 else 1)"; then res walls-fallback "ok (after unload the client's layer shows: diff $du/255 vs walls off)"
    else res walls-fallback "FAIL (diff $du/255 vs walls off)"; fi
    strip walls-slide 2
}

sc_wallsslide() { # stock slide with the cube off: each workspace carries its own picture through the slide
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    setup_ws
    kset "enabled = false, wallpapers = \"$D/wallpaper.jpg;$D/wallpaper-2.jpg;$D/wallpaper-3.jpg\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.8
    for _ in $(seq 1 60); do kf | grep -q '^per-face wallpapers: 3 ready' && break; sleep 0.25; done
    hc eval 'hl.animation({ leaf = "workspaces", enabled = true, speed = 8, bezier = "quick", style = "slide" })' 2>&1 | head -2
    shot walls-slide-before
    # workspaces 1 -> 2 (both with a glass terminal): panel 1 slides out, panel 2 slides in
    kset 'debug = 3'; dump_on walls-slide
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 1.2
    dump_off; kset 'debug = 0'
    shot walls-slide-after
    local n; n=$(find "$OUT/frames/walls-slide" -name 'frame-*.ppm' | wc -l)
    [ "$n" -ge 10 ] && res walls-slide-frames "ok ($n frames dumped through the slide)" || res walls-slide-frames "FAIL (only $n frames)"
    # mid-slide frame: the left part shows one workspace's panel, the right part the other's
    local mid; mid=$(find "$OUT/frames/walls-slide" -name 'frame-*.ppm' | sort | sed -n "$((n / 2))p")
    [ -n "$mid" ] && cp "$mid" "$OUT/walls-slide-mid.ppm"
    strip walls-slide 1
}

sc_slideframes() { # diagnostic: how many frames does a STOCK slide render here (cube off), walls on vs off
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    setup_ws
    local w n
    for w in false true; do
        kset "enabled = false, walls = $w, wallpapers = \"$D/wallpaper.jpg;$D/wallpaper-2.jpg;$D/wallpaper-3.jpg\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
        dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 1.0
        kset 'debug = 3'; dump_on "sf-$w"
        dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 1.2
        dump_off; kset 'debug = 0'
        n=$(find "$OUT/frames/sf-$w" -name 'frame-*.ppm' | wc -l)
        log "stock slide 1 -> 2 with walls=$w: $n frames"
    done
}

sc_wallsswipe() { # walls with the stock swipe (cube off): peeking at the next workspace shows its own picture beside the
                  # current one at the swipe offset - an existing neighbor (persistent ws 1 -> 2, both empty) and one the
                  # swipe would create (past the last persistent workspace, 4 -> new 5)
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    local P1="$D/wallpaper.jpg" P2="$D/wallpaper-2.jpg" P3="$D/wallpaper-3.jpg"
    kset "enabled = false, wallpapers = \"$P1;$P2;$P3\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    open_term kfS4 4 # Hyprland only swipes past the last workspace into a new one when it has a window
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 1.2
    # half a swipe distance, held: ws 1 moves left, ws 2 peeks in from the right
    kf test swipe 3 m150:300:2200 >/dev/null; sleep 1.0; shot walls-peek-1to2; sleep 2.0; wait_idle
    # on ws 4 (the last one; we come from 3) the same swipe peeks at ws 5, which does not exist yet: Hyprland moves
    # only ws 4, walls shows ws 5's picture (panel 2) where it will come from - not ws 3's (panel 3)
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.8; dsp 'hl.dsp.focus({ workspace = 4 })'; sleep 1.0
    kf test swipe 3 m150:300:2200 >/dev/null; sleep 1.0; shot walls-peek-4tonew; sleep 2.0; wait_idle
    peek() { # shot left right -> "mean shift left-diff right-diff": the best split, ws left slid by s, ws right at W - s
        python3 -I - "$1" "$2" "$3" <<'PY'
import sys
from PIL import Image, ImageChops, ImageOps, ImageStat
a = Image.open(sys.argv[1]).convert("RGB").resize((640, 360)); W, H = a.size
l = ImageOps.fit(Image.open(sys.argv[2]).convert("RGB"), a.size, Image.LANCZOS)
r = ImageOps.fit(Image.open(sys.argv[3]).convert("RGB"), a.size, Image.LANCZOS)
def d(x, y): return sum(ImageStat.Stat(ImageChops.difference(x, y)).mean) / 3
y0, y1 = int(H * .1), int(H * .98) # below the bar
best = None
for s in range(8, W - 8, 2):
    dl = d(a.crop((0, y0, W - s, y1)), l.crop((s, y0, W, y1)))
    dr = d(a.crop((W - s, y0, W, y1)), r.crop((0, y0, s, y1)))
    m = (dl * (W - s) + dr * s) / W
    if best is None or m < best[0]: best = (m, s / W, dl, dr)
# the same split with the WRONG picture on the uncovered side (the one we came from) must be clearly worse
print(f"{best[0]:.2f} {best[1]:.2f} {best[2]:.2f} {best[3]:.2f}")
PY
    }
    local m s dl dr
    read -r m s dl dr < <(peek "$OUT/walls-peek-1to2.png" "$P1" "$P2")
    log "peek 1 -> 2: best split at $s of the width, ws 1 side $dl, ws 2 side $dr (mean $m)"
    if python3 -c "import sys; sys.exit(0 if 0.2 < $s < 0.8 and $dr < 8 else 1)"; then res walls-peek "ok (ws 2's picture peeks in beside ws 1's: $dr/255 on its side, split at $s)"
    else res walls-peek "FAIL (split $s, ws 1 side $dl, ws 2 side $dr)"; fi
    local s2 dl2 dr2 wrong
    read -r _ s2 dl2 dr2 < <(peek "$OUT/walls-peek-4tonew.png" "$P1" "$P2")
    wrong=$(peek "$OUT/walls-peek-4tonew.png" "$P1" "$P3" | awk '{print $4}')
    log "peek 4 -> new 5: split at $s2, ws 4 side $dl2, new side $dr2 (ws 3's picture there instead: $wrong)"
    if python3 -c "import sys; sys.exit(0 if 0.2 < $s2 < 0.8 and $dr2 < 8 and $wrong > 2 * $dr2 else 1)"; then res walls-peek-new "ok (the workspace the swipe would create shows its own picture: $dr2/255, the old one there would be $wrong)"
    else res walls-peek-new "FAIL (split $s2, new side $dr2, previous picture $wrong)"; fi
    kf | grep '^walls' | sed 's/^/    /'
}

sc_wallsmon() { # walls on a fractional-scale output (1920x1080 @ 1.5) and a rotated one (transform 1): every monitor
                # shows its own active workspace's picture at its own size and orientation (cover fit)
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    local P=("$D/wallpaper.jpg" "$D/wallpaper-2.jpg" "$D/wallpaper-3.jpg")
    kset "enabled = false, wallpapers = \"${P[0]};${P[1]};${P[2]}\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    hc output create headless HKICK2 >/dev/null; hc output create headless HKICK3 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK3" && break; sleep 0.1; done
    # new outputs, new sizes: their pictures are decoded first (walls shows the client's layer until then)
    local t0=$SECONDS
    for _ in $(seq 1 100); do kf | grep '^walls' | grep -q "HKICK2: wallpaper.*HKICK3: wallpaper" && break; sleep 0.1; done
    log "walls on the new outputs after $((SECONDS - t0)) s: $(kf | grep '^walls' | sed 's/.*| HKICK2/HKICK2/')"
    sleep 0.3
    local mon id d other ok=1 line=""
    for mon in HKICK HKICK2 HKICK3; do
        id=$(hc monitors -j | python3 -c "import json,sys; print(next(m['activeWorkspace']['id'] for m in json.load(sys.stdin) if m['name'] == '$mon'))")
        shot "wallsmon-$mon" "$mon"
        d=$(panel_diff "$OUT/wallsmon-$mon.png" "${P[$(( (id - 1) % 3 ))]}" "0.05,0.15,0.95,0.95")
        other=$(panel_diff "$OUT/wallsmon-$mon.png" "${P[$(( id % 3 ))]}" "0.05,0.15,0.95,0.95")
        line+="$mon ws $id $(python3 -I -c "from PIL import Image; print('%dx%d' % Image.open('$OUT/wallsmon-$mon.png').size)"): $d (another panel $other); "
        python3 -c "import sys; sys.exit(0 if $d < 6 and $other > 2 * $d else 1)" || ok=0
    done
    log "$line"
    kf | grep '^walls' | sed 's/^/    /'
    [ "$ok" = 1 ] && res walls-monitors "ok (each output shows its workspace's picture: $line)" || res walls-monitors "FAIL ($line)"
}

sc_wallsshow() { # Hyprland's slide (cube off) between two empty persistent workspaces: Hyprland itself repaints only
                 # windows during a slide (none here), walls must keep the whole frame coming so the pictures slide
    local D; D=$(cd "$ROOT/../longboard/decks/golden-era" && pwd)
    kset "enabled = false, wallpapers = \"$D/wallpaper.jpg;$D/wallpaper-2.jpg;$D/wallpaper-3.jpg\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.8
    for _ in $(seq 1 60); do kf | grep -q '^per-face wallpapers: 3 ready' && break; sleep 0.25; done
    hc eval 'hl.animation({ leaf = "workspaces", enabled = true, speed = 8, bezier = "quick", style = "slide" })' >/dev/null
    kset 'debug = 3'; dump_on walls-show
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 1.2
    dump_off; kset 'debug = 0'
    local n; n=$(find "$OUT/frames/walls-show" -name 'frame-*.ppm' | wc -l)
    [ "$n" -ge 10 ] && res walls-slide-empty "ok (the pictures slide between two empty workspaces: $n frames)" ||
        res walls-slide-empty "FAIL (only $n frames: the background did not slide)"
    strip walls-show 2
}

sc_wallsref() { # the reference for the glass check: walls OFF, the test shell itself switches per workspace (no delay,
                # no fade) - what a native client would show; run with KF_WS_WALLPAPERS set to the same three panels
    setup_ws
    kset 'enabled = false, walls = false'
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 1.5; shot wallsref-glass-ws3
}

sc_flick() { # legacy projection may carry past one face
    setup_ws
    kset 'flick_mode = "momentum"'
    dump_on flick1; kf test swipe 3 m120:60 ; sleep 1.2; wait_idle; dump_off
    log "after short fast flick: ws $(active_ws) (expect 2)"
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    dump_on flick3; kf test swipe 3 m330:70 ; sleep 1.4; wait_idle; dump_off
    log "after hard flick: ws $(active_ws) (expect 3 or 4)"
    dump_on flickback; kf test swipe 3 500:90 ; sleep 1.4; wait_idle; dump_off
    log "after hard flick back: ws $(active_ws) (expect 1)"
    status flick
    strip flick1 2; strip flick3 2; strip flickback 2
}

sc_openclose() { # switch while a window opens / closes
    setup_ws
    dump_on open
    dsp 'hl.dsp.focus({ workspace = 2 })'
    open_term kfNew
    wait_idle; dump_off
    dump_on close
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.05
    dsp 'hl.dsp.window.close({ window = "class:^(kfNew)$" })'
    wait_idle; dump_off
    status openclose
    strip open 2; strip close 2
}

sc_special() { # special workspace toggled mid-flip
    setup_ws
    open_term kfS; dsp 'hl.dsp.window.move({ workspace = "special" })'; sleep 0.5
    dsp 'hl.dsp.workspace.toggle_special()'; sleep 0.5   # hide it
    dump_on special
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.12
    dsp 'hl.dsp.workspace.toggle_special()'
    sleep 0.8; wait_idle; dump_off
    shot special-after
    dsp 'hl.dsp.workspace.toggle_special()'; sleep 0.5
    dump_on special2; dsp 'hl.dsp.workspace.toggle_special()'; sleep 0.3; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; dump_off
    status special
    strip special 2; strip special2 2
}

sc_unload() { # unload mid-flip, load again, flip again
    setup_ws
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.12
    hc plugin unload "$SO" > "$OUT/unload.txt" 2>&1; log "unload: $(cat "$OUT/unload.txt")"
    sleep 0.5; shot after-unload
    alive || return 1
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.6; shot stock-slide-done
    hc plugin load "$SO" > "$OUT/load.txt" 2>&1; log "load: $(cat "$OUT/load.txt")"; sleep 0.8
    dump_on again; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off
    kf test swipe 3 m200:300 >/dev/null; sleep 0.1
    hc plugin unload "$SO" >/dev/null 2>&1; log "unloaded mid-swipe"
    sleep 0.8; alive || return 1
    log "ws after unload mid-swipe: $(active_ws)"
    status unload
    strip again 2
}

sc_reload() { # config reload mid-flip + live option change
    setup_ws
    dump_on reload
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.1
    hc reload >/dev/null; log "reloaded mid-flip"
    wait_idle; dump_off
    kset 'backdrop = "grid", bar = "ride"'
    dump_on after; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; dump_off
    kf test swipe 3 m220:300 >/dev/null; sleep 1.2; wait_idle
    log "swipe after reload: ws $(active_ws) (expect 4)"
    status reload
    strip reload 2; strip after 2
}

sc_multimon() { # two outputs: only one turns; remove a monitor mid-flip
    hc output create headless HKICK2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK2" && break; sleep 0.1; done
    setup_ws
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; sleep 0.2
    open_term kfM1; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.6; open_term kfM2
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'
    dump_on m2; dsp 'hl.dsp.focus({ workspace = "m-1" })'; sleep 0.15; shot m2-mid HKICK2; shot m1-mid HKICK; wait_idle; dump_off
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.12
    hc output remove HKICK2 >/dev/null; log "removed HKICK2 mid-flip"; sleep 1.0
    alive || return 1
    dsp 'hl.dsp.focus({ monitor = "HKICK" })'
    dump_on after; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    status multimon
    strip m2 2; strip after 2
}

sc_strays() { # what a turn must live with: its desktop goes to another display, a wallpaper that cannot be read
    hc output create headless HKICK2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK2" && break; sleep 0.1; done
    setup_ws
    dsp 'hl.dsp.focus({ monitor = "HKICK" })'
    # From desktop 3 the hand brings desktop 2 round, and that one leaves for the other display before the hand lets go.
    # A time past now counts as now.
    local round said
    for round in 1 2 3; do
        dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle
        said=$(kf hand pick 1e9); [ "$said" = ok ] || res stray-pick "FAIL ($said)"
        kf hand move 1e9 0.5 >/dev/null; sleep 0.05; kf hand move 1e9 1.0 >/dev/null; sleep 0.05
        dsp 'hl.dsp.workspace.move({ workspace = 2, monitor = "HKICK2" })'
        said=$(kf hand drop 1e9 1.0)
        alive >/dev/null || { res stray-desktop "FAIL (the compositor died in round $round)"; return 1; }
        wait_idle
        dsp 'hl.dsp.focus({ monitor = "HKICK" })'
        expect_ws "stray-desktop-$round" 3
        kf | grep -a "moved to another monitor" >/dev/null || res "stray-end-$round" "FAIL (the turn ended another way: $(kf | grep -a 'aborted on\|settled on' | tail -1))"
        dsp 'hl.dsp.workspace.move({ workspace = 2, monitor = "HKICK" })'; sleep 0.3
    done
    alive || return 1

    # A picture that is damaged and one that is gone: the display comes to rest on the wallpaper program's own.
    printf 'not a picture' > "$OUT/damaged.jpg"
    kset "enabled = false, wallpapers = \"$WALLPAPER;$OUT/damaged.jpg;$OUT/gone.jpg\", wallpaper_layers = \"^(kf-test-wallpaper)$\""
    local frames want
    for want in 2 3 1; do # the good picture last, when it is surely read
        dsp "hl.dsp.focus({ workspace = $want })"; sleep 1.5
        kset 'debug = 3'; sleep 0.3; dump_on "rest-$want"; sleep 2; dump_off; kset 'debug = 0'
        frames=$(find "$OUT/frames/rest-$want" -name 'frame-*' | wc -l)
        if [ "$frames" -le 6 ]; then res "rest-$want" "ok ($frames frames in 2 s)"; else res "rest-$want" "FAIL ($frames frames in 2 s)"; fi
    done
    alive
}

sc_hidpi() { # 1920x1080 @ 1.5 like the laptop panel
    hc output create headless HKICK2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK2" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; sleep 0.3
    open_term kfH1; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.5; open_term kfH2
    dump_on hidpi; dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; dump_off
    hc monitors > "$OUT/monitors.txt"
    status hidpi
    strip hidpi 3
}

sc_rotated() { # transform 1
    hc output create headless HKICK3 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK3" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HKICK3" })'; sleep 0.3
    open_term kfR1; dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.5; open_term kfR2
    dump_on rotated; dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; dump_off
    shot rotated-final HKICK3
    status rotated
    strip rotated 3
}

sc_createdestroy() { # empty workspace destroyed / created mid-flip
    setup_ws
    dsp 'hl.dsp.focus({ workspace = 7 })'; sleep 0.6   # new empty workspace
    dump_on destroy; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off   # ws 7 is destroyed on leave
    dump_on create; dsp 'hl.dsp.focus({ workspace = 9 })'; sleep 0.1; dsp 'hl.dsp.focus({ workspace = 8 })'; wait_idle; dump_off
    hc workspaces > "$OUT/workspaces.txt"
    status createdestroy
    strip destroy 2; strip create 2
}

sc_fullscreen() { # target workspace has a fullscreen window (direct-scanout candidate)
    setup_ws
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.6
    dsp 'hl.dsp.window.fullscreen({ action = "set", window = "class:^(kfC)$" })'; sleep 0.6
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    dump_on tofs; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; dump_off
    shot fs-final
    status fullscreen
    strip tofs 2
}

sc_pinned() { # pinned floating window stays on the glass
    setup_ws
    open_term kfPin 1
    dsp 'hl.dsp.window.float({ action = "set", window = "class:^(kfPin)$" })'
    dsp 'hl.dsp.window.resize({ x = 420, y = 260, window = "class:^(kfPin)$" })'
    dsp 'hl.dsp.window.pin({ action = "set", window = "class:^(kfPin)$" })'; sleep 0.5
    dump_on pinned; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    status pinned
    strip pinned 2
}

sc_ride() { # bar rides on the faces
    kset 'bar = "ride"'
    setup_ws
    dump_on ride; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
    kset 'bar = "fixed"'
    dump_on fixed; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; dump_off
    strip ride 2; strip fixed 2
}

sc_backdrops() { # every backdrop at a frozen mid-turn pose
    setup_ws
    for b in starfield aurora grid embers rain wallpaper solid; do
        kset "backdrop = \"$b\""
        kf test pose 0.5 1 >/dev/null; sleep 0.4
        shot "pose-$b"
        kf test pose off >/dev/null; kf test drop >/dev/null; sleep 0.3
    done
    for p in 0.15 0.3 0.5 0.7 0.85; do
        kset 'backdrop = "starfield"'
        kf test pose "$p" 1 >/dev/null; sleep 0.35; shot "pose-at-$p"
    done
    kf test pose off >/dev/null; kf test drop >/dev/null
}

backdrop_bro() {
    "${SBX[@]}" HYPRBRO_STATE="$SANDBOX/state" HYPRBRO_NO_LIVE=1 "$ROOT/../bin/bro" "$@"
}

prepare_backdrop_deck() {
    local lib="$SANDBOX/.local/lib/hyprbro/kickflip" theme="${KF_BACKDROP_THEME:-golden-era}"
    mkdir -p "$lib" "$SANDBOX/state/installed"
    ln -sf "$SO" "$lib/test.so"
    echo test.so >"$lib/current"
    printf "test.so\t%s\n" "$(Hyprland --version-json | jq -r '.commit')" >"$lib/builds"
    touch "$SANDBOX/state/installed/kickflip"
    backdrop_bro deck ride "$theme" --no-hooks
    backdrop_bro deck set --no-apply wallpapers.mode continuation
    backdrop_bro deck set --no-apply kickflip.wrap true
    # Generate the same panels LongBoard passes to Kickflip in infinite mode.
    "${SBX[@]}" HYPRBRO_STATE="$SANDBOX/state" HYPRBRO_NO_LIVE=1 PYTHONPATH="$ROOT/../longboard/lib" python3 -B - "$theme" <<'PYWALL'
import sys
from longboard import deck, walls
walls.write_state(deck.resolve(sys.argv[1]), monitors=[{"width": 1280, "height": 720}])
PYWALL
    backdrop_bro deck ride current --only kickflip
}

sc_backdrop-deck() (
    set -e
    local b expected stamp stage
    local names=(starfield grid embers aurora rain plain wallpaper)
    open_term kfBackdrop 1
    for stage in native stock; do
        [[ "$stage" == native ]] || backdrop_bro kickflip set walls false
        for b in "${names[@]}"; do
            expected=$b
            [[ "$b" != plain ]] || expected=solid
            stamp=$(cat "$SANDBOX/state/reload/stamp")
            if [[ "$stage:$b" == native:aurora ]]; then
                # Exact argv used by the fallback Top Shelf page.
                backdrop_bro deck set kickflip.backdrop '"aurora"'
            else
                backdrop_bro kickflip set backdrop "$b"
            fi
            [[ "$b" == starfield && "$stage" == native ]] || test "$stamp" != "$(cat "$SANDBOX/state/reload/stamp")"
            grep -F "backdrop = [==[$expected]==]," "$SANDBOX/.config/hypr/hyprbro/50-kickflip.lua"
            for _ in {1..100}; do
                hc getoption plugin:kickflip:backdrop | grep -Fxq "str: $expected" && break
                sleep .05
            done
            hc getoption plugin:kickflip:backdrop | tee "$OUT/$stage-$b.option"
            grep -Fxq "str: $expected" "$OUT/$stage-$b.option"
            if [[ "$stage" == native ]]; then
                for _ in {1..100}; do kf -j | jq -e '.walls and .wallpapers.ready == 3' >/dev/null && break; sleep .05; done
                kf -j | jq -e '.walls and .wallpapers.ready == 3' >/dev/null
            else
                kf -j | jq -e '.walls == false' >/dev/null
            fi
            kf test pose 0.5 1
            sleep .45
            shot "$stage-$b"
            kf test pose off
            kf test drop
        done
    done
    python3 -I "$ROOT/test/backdrop-frames.py" "$OUT" "${names[@]}"
)

sc_perf() { # GPU ms per frame, live vs snapshot faces, 1280x720 and 1920x1080@1.5
    setup_ws
    kf test reset-stats >/dev/null
    for _ in 1 2 3; do dsp 'hl.dsp.focus({ workspace = "m+1" })'; wait_idle; done
    status perf-720-live
    kset 'faces = "snapshot"'; kf test reset-stats >/dev/null
    for _ in 1 2 3; do dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; done
    status perf-720-snapshot
    kset 'faces = "live"'
    hc output create headless HKICK2 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK2" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 21 })'; sleep 0.3; open_term kfH1; open_term kfH1b
    dsp 'hl.dsp.focus({ workspace = 22 })'; wait_idle; open_term kfH2
    kf test reset-stats >/dev/null
    for _ in 1 2; do dsp 'hl.dsp.focus({ workspace = 21 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 22 })'; wait_idle; done
    status perf-1080-live
    kset 'faces = "snapshot"'; kf test reset-stats >/dev/null
    for _ in 1 2; do dsp 'hl.dsp.focus({ workspace = 21 })'; wait_idle; dsp 'hl.dsp.focus({ workspace = 22 })'; wait_idle; done
    status perf-1080-snapshot
}

# ------------------------------------------------------------------------------------------ the suite
# Everything in ONE nested instance (the nested window shows up on the live desktop once, not 12 times).
# Results are lines "RESULT name: ok|FAIL detail" in $OUT/results.txt.
res() { echo "RESULT $1: $2" | tee -a "$OUT/results.txt"; }
expect_ws() { # name expected
    local got; got=$(active_ws)
    if [ "$got" = "$2" ]; then res "$1" "ok (ws $got)"; else res "$1" "FAIL (ws $got, expected $2)"; fi
}
plugin_loaded() { hc plugin list 2>/dev/null | grep -q "hypr-kickflip"; }
sub() { log "--- $1"; kill -0 "$NPID" 2>/dev/null || { res "$1" "FAIL (compositor died before)"; return 1; }; }

sc_suite() {
    setup_ws
    kf test reset-stats >/dev/null

    sub rapid
    dump_on rapid
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.08
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.06
    dsp 'hl.dsp.focus({ workspace = "m-1" })'; sleep 0.10
    dsp 'hl.dsp.focus({ workspace = "m+1" })'; sleep 0.05
    dsp 'hl.dsp.focus({ workspace = "m+1" })'
    wait_idle; dump_off; expect_ws rapid 4

    sub jump3
    dump_on jump3; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off; expect_ws jump3 1

    sub openclose
    dump_on openclose
    dsp 'hl.dsp.focus({ workspace = 2 })'; open_term kfNew
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.05
    dsp 'hl.dsp.window.close({ window = "class:^(kfNew)$" })'
    wait_idle; dump_off; expect_ws openclose 3

    sub special
    open_term kfS 3; dsp 'hl.dsp.window.move({ workspace = "special" })'; sleep 0.4
    dsp 'hl.dsp.workspace.toggle_special()'; sleep 0.5        # hide it again
    dump_on special
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.10
    dsp 'hl.dsp.workspace.toggle_special()'                  # open special mid-flip
    sleep 0.6; wait_idle; dump_off
    shot special-open
    dsp 'hl.dsp.workspace.toggle_special()'; sleep 0.5
    expect_ws special 2

    sub fullscreen
    dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle
    dsp 'hl.dsp.window.fullscreen({ action = "set", window = "class:^(kfD)$" })'; sleep 0.5
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
    dump_on fullscreen; dsp 'hl.dsp.focus({ workspace = 4 })'; wait_idle; dump_off
    shot fullscreen-final; expect_ws fullscreen 4
    dsp 'hl.dsp.window.fullscreen({ action = "unset", window = "class:^(kfD)$" })'; sleep 0.4

    sub pinned
    open_term kfPin 1
    dsp 'hl.dsp.window.float({ action = "set", window = "class:^(kfPin)$" })'
    dsp 'hl.dsp.window.resize({ x = 420, y = 260, window = "class:^(kfPin)$" })'
    dsp 'hl.dsp.window.pin({ action = "set", window = "class:^(kfPin)$" })'; sleep 0.5
    dump_on pinned; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off; expect_ws pinned 2
    dsp 'hl.dsp.window.close({ window = "class:^(kfPin)$" })'; sleep 0.4

    sub ride
    kset 'bar = "ride"'
    dump_on ride; dsp 'hl.dsp.focus({ workspace = 3 })'; wait_idle; dump_off; expect_ws ride 3
    kset 'bar = "fixed"'

    sub createdestroy
    dsp 'hl.dsp.focus({ workspace = 7 })'; wait_idle      # new empty workspace
    dump_on destroy; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off   # 7 is destroyed on leave
    expect_ws destroy 1
    dsp 'hl.dsp.focus({ workspace = 9 })'; sleep 0.08; dsp 'hl.dsp.focus({ workspace = 8 })'; wait_idle
    expect_ws create 8
    dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle

    sub reload
    dump_on reload; dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.08; hc reload >/dev/null; wait_idle; dump_off
    expect_ws reload 2
    kf test swipe 3 m220:300 >/dev/null; sleep 1.0; wait_idle; expect_ws swipe-after-reload 3

    sub swipe-during-spin
    dsp 'hl.dsp.focus({ workspace = 1 })'; sleep 0.06
    kf test swipe 3 400:200 >/dev/null; sleep 1.2; wait_idle   # grab the spinning cube, throw it back
    res swipe-during-spin "ok (ws $(active_ws), no crash)"

    sub outputs
    hc output create headless HKICK2 >/dev/null; hc output create headless HKICK3 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HKICK3" && break; sleep 0.1; done
    hc monitors > "$OUT/monitors.txt"
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 21 })'; sleep 0.3; open_term kfH1
    dsp 'hl.dsp.focus({ workspace = 22 })'; wait_idle; open_term kfH2
    local n0; n0=$(kf | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    dump_on hidpi; dsp 'hl.dsp.focus({ workspace = 21 })'; sleep 0.12; shot hkick-untouched HKICK; wait_idle; dump_off
    local n1; n1=$(kf | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    [ "$n1" -gt "$n0" ] && expect_ws hidpi 21 || res hidpi "FAIL (no transition on HKICK2)"
    dsp 'hl.dsp.focus({ monitor = "HKICK3" })'; sleep 0.2
    dsp 'hl.dsp.focus({ workspace = 31 })'; sleep 0.3; open_term kfR1
    dsp 'hl.dsp.focus({ workspace = 32 })'; wait_idle; open_term kfR2
    n0=$(kf | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    dump_on rotated; dsp 'hl.dsp.focus({ workspace = 31 })'; wait_idle; dump_off
    n1=$(kf | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    shot rotated-final HKICK3
    [ "$n1" -gt "$n0" ] && expect_ws rotated 31 || res rotated "FAIL (no transition on HKICK3)"
    dsp 'hl.dsp.focus({ monitor = "HKICK2" })'; dsp 'hl.dsp.focus({ workspace = 22 })'; sleep 0.1
    hc output remove HKICK2 >/dev/null; log "removed HKICK2 mid-flip"; sleep 1.0
    kill -0 "$NPID" 2>/dev/null && res hotplug "ok (survived output removal mid-flip)" || res hotplug "FAIL (compositor died)"
    hc output remove HKICK3 >/dev/null; sleep 0.5
    dsp 'hl.dsp.focus({ monitor = "HKICK" })'; sleep 0.2

    sub perf
    kf test reset-stats >/dev/null
    for _ in 1 2 3; do dsp 'hl.dsp.focus({ workspace = "m+1" })'; wait_idle; done
    status perf-live
    kset 'faces = "snapshot"'; kf test reset-stats >/dev/null
    for _ in 1 2 3; do dsp 'hl.dsp.focus({ workspace = "m-1" })'; wait_idle; done
    status perf-snapshot
    kset 'faces = "live"'

    sub unload
    dsp 'hl.dsp.focus({ workspace = 2 })'; sleep 0.10
    hc plugin unload "$SO" > "$OUT/unload.txt" 2>&1; log "unload mid-flip: $(cat "$OUT/unload.txt")"
    sleep 0.6; shot after-unload
    plugin_loaded && res unload "FAIL (still listed)" || res unload "ok"
    dsp 'hl.dsp.focus({ workspace = 3 })'; sleep 0.7; expect_ws stock-after-unload 3
    hc plugin load "$SO" > "$OUT/load.txt" 2>&1; sleep 0.8
    plugin_loaded && res reload-plugin "ok" || res reload-plugin "FAIL ($(cat "$OUT/load.txt"))"
    dump_on again; dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle; dump_off; expect_ws spin-after-reload 1
    kf test swipe 3 m200:300 >/dev/null; sleep 0.1
    hc plugin unload "$SO" >/dev/null 2>&1; log "unloaded mid-swipe"; sleep 0.8
    kill -0 "$NPID" 2>/dev/null && res unload-mid-swipe "ok (ws $(active_ws))" || res unload-mid-swipe "FAIL (compositor died)"
    hc plugin load "$SO" >/dev/null 2>&1; sleep 0.6
    status suite
    for d in rapid jump3 openclose special fullscreen pinned ride destroy reload hidpi rotated again; do strip "$d" 2; done
}

emptyfaces_fragment() {
    local mode=$1 deck="$ROOT/../longboard/decks/golden-era"
    "${SBX[@]}" HYPRBRO_STATE="$SANDBOX/state" HYPRBRO_NO_LIVE=1 PYTHONPATH="$ROOT/../longboard/lib" python3 -B - "$mode" <<'PYWALL'
import sys
from longboard import deck, walls
resolved = deck.resolve("golden-era", use_overrides=False)
resolved["wallpapers"]["mode"] = sys.argv[1]
walls.write_state(resolved, monitors=[{"width": 1920, "height": 1080}])
PYWALL
    local lib="$SANDBOX/.local/lib/hyprbro/kickflip"
    mkdir -p "$lib"
    ln -sf "$SO" "$lib/test.so"
    echo test.so > "$lib/current"
    "${SBX[@]}" HYPRBRO_STATE="$SANDBOX/state" HYPRBRO_NO_LIVE=1 HYPRBRO_DECK="$deck/deck.json" \
        HYPRBRO_SEND_NOW="${2:-full-send}" "$ROOT/hooks/install" --fragment
}

sc_emptyfaces() (
    set -e
    local deck="$ROOT/../longboard/decks/golden-era" failed=0
    if [[ -n "${KF_COMPANION_DIR:-}" ]]; then
        for plugin in "$KF_COMPANION_DIR"/{pacer,drip}.so; do
            hc plugin load "$plugin"
        done
        hc plugin list | tee "$OUT/companions.txt"
        grep -q hypr-pacer "$OUT/companions.txt"
        grep -q hypr-drip "$OUT/companions.txt"
    fi
    hc reload; hc reload
    open_term kfOnly 1
    hc -j clients | jq -e 'length == 1 and .[0].workspace.id == 1' >/dev/null
    hc -j monitors | jq -e 'any(.[]; .name == "HKICK" and .scale == 1.5 and .width == 1920)' >/dev/null
    hc -j workspaces | jq -e '[.[] | select(.monitor=="HKICK") | .id] | sort == [1,2,3]' >/dev/null
    for stage in initial continuation walls-off chill single; do
        local picture="$deck/wallpaper-2.jpg"
        case "$stage" in
            initial) picture="$deck/wallpaper.jpg" ;;
            continuation) emptyfaces_fragment continuation; hc reload ;;
            walls-off) kset 'walls = false' ;;
            chill) emptyfaces_fragment continuation chill; hc reload ;;
            single) emptyfaces_fragment single; hc reload; picture="$deck/wallpaper.jpg" ;;
        esac
        dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
        if [[ "$stage" != initial && "$stage" != single ]]; then
            for _ in {1..80}; do kf | grep -q '3 ready' && break; sleep .1; done
            kf | grep -q '3 ready'
        fi
        kf test pose 0.5 1; sleep .4; shot "$stage"
        python3 -I "$ROOT/test/empty-face.py" "$OUT/$stage.png" "$picture" || failed=1
        kf test pose off; kf test drop; sleep .3
        if [[ "$stage" == continuation ]]; then
            kf test pose -0.5 1; sleep .4; shot wrap
            python3 -I "$ROOT/test/empty-face.py" "$OUT/wrap.png" "$deck/wallpaper-3.jpg" left || failed=1
            kf test pose off; kf test drop
            dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle
            kf test pose 0.5 1; sleep .4; shot empty-to-empty
            python3 -I "$ROOT/test/empty-face.py" "$OUT/empty-to-empty.png" "$deck/wallpaper-3.jpg" || failed=1
            kf test pose off; kf test drop
            dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
            dump_on key; dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle; dump_off
            test "$(active_ws)" = 2
            dsp 'hl.dsp.focus({ workspace = 1 })'; wait_idle
            dump_on swipe; kf test swipe 3 m205:400:80; sleep .8; wait_idle; dump_off
            test "$(active_ws)" = 2
            strip key 3; strip swipe 4
            test -s "$OUT/strip-key.png" && test -s "$OUT/strip-swipe.png" || exit 1
        else
            dsp 'hl.dsp.focus({ workspace = 2 })'; wait_idle
            test "$(active_ws)" = 2
            kf test swipe 3 m205:400:80; sleep .8; wait_idle
            test "$(active_ws)" = 3
        fi
        hc -j kickflip > "$OUT/$stage.json"
        status "$stage"
    done
    # Desktop 5 is not kept: Hyprland destroys it, empty, as it is left. Its face still shows its own picture.
    # Desktop 4 would prove nothing: its picture is the one the test shell shows behind everything.
    emptyfaces_fragment continuation; hc reload
    for _ in {1..80}; do kf | grep -q '3 ready' && break; sleep .1; done
    for stage in gone-key gone-swipe; do
        dsp 'hl.dsp.focus({ workspace = 5 })'; wait_idle
        test "$(active_ws)" = 5
        case "$stage" in
            gone-key) dsp 'hl.dsp.focus({ workspace = 3 })'; sleep .1 ;;
            gone-swipe) kf test swipe 3 205:400:80; for _ in {1..80}; do [[ "$(active_ws)" == 3 ]] && break; sleep .02; done ;;
        esac
        kf test pose -0.5 1; sleep .4; shot "$stage"
        hc -j workspaces | jq -e 'all(.[]; .id != 5)' >/dev/null
        python3 -I "$ROOT/test/empty-face.py" "$OUT/$stage.png" "$deck/wallpaper-2.jpg" || failed=1
        kf test pose off; kf test drop; sleep .3
    done
    for stage in initial single; do
        jq -e '.active and .wrap and (.walls | not) and .faces=="live" and .wallpapers.ready==0' "$OUT/$stage.json" >/dev/null
    done
    jq -e '.walls and .wallpapers.ready==3' "$OUT/continuation.json" >/dev/null
    jq -e '(.walls | not) and .wallpapers.ready==3' "$OUT/walls-off.json" >/dev/null
    jq -e '.walls and .faces=="snapshot" and .wallpapers.ready==3 and .wallpapers.failed==0 and (.last | length>0)' "$OUT/chill.json" >/dev/null
    exit "$failed"
)

for s in "${SCENARIOS[@]}"; do
    if [[ "$s" == backdrop-deck ]]; then
        if [[ "$(realpath "$XDG_RUNTIME_DIR")" == "/run/user/$(id -u)" ||
              "${WAYLAND_DISPLAY:-}" == */* || ! -S "$XDG_RUNTIME_DIR/${WAYLAND_DISPLAY:-}" || -n "$LIVE_SIG" ]]; then
            log "backdrop-deck requires a private parent compositor and runtime directory"; exit 1
        fi
    fi
done
preflight
for s in "${SCENARIOS[@]}"; do
    OUT="$OUTROOT/$s"
    case "$OUT" in "$TMPDIR"/?*) [ -d "$OUT" ] && rm -rf -- "$OUT" ;; *) log "refusing to clear $OUT"; exit 1 ;; esac
    mkdir -p "$OUT"
    log "=== scenario $s"
    if [[ "$s" == emptyfaces ]]; then
        export KF_EMPTY_FACES=1
        if [[ "$(realpath "$XDG_RUNTIME_DIR")" == "/run/user/$(id -u)" ]]; then
            log "emptyfaces requires a private parent compositor and runtime directory"; exit 1
        fi
        emptyfaces_fragment single || exit 1
    fi
    if [[ "$s" == backdrop-deck ]]; then
        prepare_backdrop_deck || exit 1
        export KF_BACKDROP_DECK="$ROOT/.."
    fi
    if [[ "$s" == emptyfaces ]]; then
        KF_PERSIST=3 KF_FAKE_PLASMA=1 start_nested ""
    elif [[ "$s" == strays ]]; then
        KF_TUNABLES=glibc.malloc.perturb=85 start_nested "" # freed memory gets junk, so nobody reads it by luck
    else
        start_nested ""
    fi
    "sc_$s"
    scenario_status=$?
    if [[ "$scenario_status" != 0 && ( "$s" == emptyfaces || "$s" == backdrop-deck || "$s" == flickmodes ) ]]; then exit "$scenario_status"; fi
    unset KF_BACKDROP_DECK
    unset KF_EMPTY_FACES
    sleep 0.3
    alive
    hc plugin list > "$OUT/plugins.txt" 2>&1
    grep -a "kickflip" "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" 2>/dev/null | tail -40 > "$OUT/kickflip-log.txt"
    copy_log
    [ "$KEEP" = 1 ] && { log "--keep: nested instance $NSIG left running (pid $NPID)"; trap - EXIT; exit 0; }
    stop_nested
done
log "done: $OUTROOT"
