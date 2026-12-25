#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# test/nested.sh - run Bouncer (the TEST build, password "hunter2") inside a NESTED Hyprland and capture it.
#
#   test/nested.sh SCENARIO...      basic glass kill double sleep multi lastdisplay plain norule wrongs lockout
#
# Safety: talks to its own nested instance only (hyprctl -i <its signature>, WAYLAND_DISPLAY=<its socket>).
# The test binary itself refuses to lock any compositor whose pid is in BOUNCER_TEST_FORBID_PID: every
# Hyprland that is not ours (the live session, other agents' nested instances). Nothing is exported to
# systemd/dbus, LockedHint and media actions are disabled in the test build, lock files live in $OUT/run.
# Frames land in $OUTROOT/<scenario>/*.png (OUTROOT defaults to ~/.cache/hyprbro/tmp/bouncer/nested).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
BIN="${BIN:-$ROOT/build/bouncer-test}"
VIN="${VIN:-$ROOT/build/test/vinput}"
CFG="$ROOT/test/nested.lua"
OUTROOT="${OUTROOT:-$HOME/.cache/hyprbro/tmp/bouncer/nested}"
ASSETS="${ASSETS:-$HOME/.cache/hyprbro/tmp/bouncer/assets}"
mkdir -p "$OUTROOT"
NPID=""; NSIG=""; NSOCK=""; OUT=""
GRIM_PIDS=(); CLIENT_PIDS=(); LOCK_PIDS=()

log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

# Every process this script starts runs from `env -i` with HOME and all four XDG dirs inside the scenario's
# sandbox to keep writes inside the disposable home. Kept from the
# real environment: XDG_RUNTIME_DIR (sockets), PATH, LANG, the session bus (read-only use; LockedHint and
# media actions are compiled out of test builds), and WAYLAND_DISPLAY as given per call.
REAL_WAYLAND=${WAYLAND_DISPLAY:-}
sbenv() { # WAYLAND_DISPLAY_VALUE cmd... (runs cmd sandboxed)
    local wd=$1; shift
    env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" \
        XDG_STATE_HOME="$SB/.local/state" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH="$PATH" LANG="${LANG:-C.UTF-8}" \
        DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}" TMPDIR="$SB/tmp" \
        WAYLAND_DISPLAY="$wd" "$@"
}

preflight() {
    [ -x "$BIN" ] && [ -x "$VIN" ] || { log "build first: make build/bouncer-test build/test/vinput"; exit 1; }
    "$ROOT/test/make-assets.sh" "$ASSETS" >/dev/null
}

start_nested() {
    local before; before=$(hyprctl instances -j | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
    # the nested compositor is a client of the live one (its window): WAYLAND_DISPLAY = the live socket
    sbenv "$REAL_WAYLAND" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
        BOUNCER_TEST_RESTORE="${BOUNCER_TEST_RESTORE:-1}" BOUNCER_TEST_LAYER_RULE="${BOUNCER_TEST_LAYER_RULE:-1}" \
        BOUNCER_TEST_NO_WINDOW="${BOUNCER_TEST_NO_WINDOW:-1}" ${BOUNCER_TEST_FRAGMENT:+BOUNCER_TEST_FRAGMENT=$BOUNCER_TEST_FRAGMENT} \
        Hyprland -c "$CFG" >"$OUT/hyprland.stdout" 2>&1 &
    NPID=$!
    for _ in $(seq 1 100); do
        read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
        [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
        kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died at startup"; tail -20 "$OUT/hyprland.stdout"; exit 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { log "nested instance never appeared"; stop_nested; exit 1; }
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
    log "nested Hyprland pid $NPID sig ${NSIG:0:24}... socket $NSOCK"
    hc output create headless BNC1 >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor BNC1" && break; sleep 0.1; done
    dsp 'hl.dsp.focus({ monitor = "BNC1" })'
    sleep 0.3
}

# our bouncer processes: argv[0] is "bouncer" (spawned via /proc/self/exe), so match on the environment
my_procs() { # [locker|lock]
    local p
    for p in $(pgrep -f "^bouncer ${1:-lock}"); do
        tr '\0' '\n' <"/proc/$p/environ" 2>/dev/null | grep -qx "BOUNCER_RUNTIME_DIR=$OUTROOT/.*" && echo "$p"
    done
}

stop_nested() {
    for p in "${LOCK_PIDS[@]}"; do kill -9 "$p" 2>/dev/null; done
    for p in $(my_procs lock) $(my_procs locker); do kill -9 "$p" 2>/dev/null; done
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"
        sleep 0.5
        kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    NPID=""
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENT_PIDS=()
}

copy_log() {
    [ -n "$NSIG" ] && [ -f "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" ] && cp "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" "$OUT/hyprland.log"
}

trap 'copy_log; stop_nested' EXIT

hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }

# every Hyprland that is not our nested one: the test build refuses to lock these
forbid_pids() { pgrep -x Hyprland | grep -vx "$NPID" | paste -sd, -; }

benv() {
    sbenv "$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" BOUNCER_TEST_ALLOW=1 ${ASAN_OPTIONS:+ASAN_OPTIONS=$ASAN_OPTIONS} \
        BOUNCER_TEST_FORBID_PID="$(forbid_pids)" BOUNCER_RUNTIME_DIR="$OUT/run" HYPRBRO_STATE="$OUT/state" \
        HYPRBRO_DECK="$OUT/none.json" BOUNCER_WALLPAPER="$ASSETS/wall.jpg" BOUNCER_DEBUG=1 BOUNCER_MAIN_OUTPUT="${MAIN:-BNC1}" \
        BOUNCER_TEST_MEDIA="${BOUNCER_TEST_MEDIA-Midnight City|M83|$ASSETS/art.png}" BOUNCER_TEST_BATTERY="73 charging" \
        BOUNCER_TEST_NOTIFS=3 "$@"
}

open_term() { # class [title]
    local cls=$1
    dsp 'hl.dsp.focus({ monitor = "BNC1" })'
    sbenv "$NSOCK" kitty --class "$cls" --title "$cls" -o font_size=12 -o confirm_os_window_close=0 \
        sh -c "printf '\e[1;30;46m  bouncer nested test: $cls  \e[0m\n\n'; for i in \$(seq 1 30); do printf '\e[3%dm%02d ███ $cls line ███\e[0m\n' \$((i%7+1)) \$i; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.4
}

shot() { # name [output]
    local o=${2:-BNC1}
    sbenv "$NSOCK" grim -o "$o" -t ppm "$OUT/$1.ppm" 2>>"$OUT/grim.err" &
    GRIM_PIDS+=($!)
}
finish_shots() {
    for p in "${GRIM_PIDS[@]}"; do wait "$p" 2>/dev/null; done
    GRIM_PIDS=()
    for f in "$OUT"/*.ppm; do [ -f "$f" ] && magick "$f" -resize 50% "${f%.ppm}.png" && rm -f "$f"; done
}
shots_at() { # prefix t0 delays...
    local p=$1 t0=$2; shift 2
    for d in "$@"; do
        local wait; wait=$(python3 -c "import time; print(max(0.0, $t0 + $d - time.time()))")
        sleep "$wait"; shot "${p}_$(printf '%04.0f' "$(python3 -c "print($d*1000)")")ms"
    done
}
vin() { sbenv "$NSOCK" BOUNCER_TEST_ALLOW=1 "$VIN" --output "${VOUT:-BNC1}" "$@"; }

# BNC1 is 1280x720 logical: track center y = 720-62 = 658 (0.914); knob center x = 370+4+40 = 414 (0.323)
KNOB_Y=0.914; KNOB_X=0.323; KNOB_END=0.72

lock_bg() { # extra args... ; starts the supervisor in the background, sets LOCK_PID (= the supervisor itself)
    local notif_env="BOUNCER_TEST_NOTIFS=3"
    [ -n "${BOUNCER_TEST_NOTIFS_REAL:-}" ] && notif_env="BOUNCER_TEST_NOTIFS_REAL=1"
    ( exec env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" \
        XDG_STATE_HOME="$SB/.local/state" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH="$PATH" LANG="${LANG:-C.UTF-8}" \
        DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}" TMPDIR="$SB/tmp" \
        WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" BOUNCER_TEST_ALLOW=1 \
        ${BOUNCER_NO_GL:+BOUNCER_NO_GL=1} ${BOUNCER_STYLE:+BOUNCER_STYLE=$BOUNCER_STYLE} ${BOUNCER_SEND:+BOUNCER_SEND=$BOUNCER_SEND} \
        ${ASAN_OPTIONS:+ASAN_OPTIONS=$ASAN_OPTIONS} ${UBSAN_OPTIONS:+UBSAN_OPTIONS=$UBSAN_OPTIONS} \
        ${BOUNCER_TEST_NO_PRIME:+BOUNCER_TEST_NO_PRIME=1} ${BOUNCER_SLIDER:+BOUNCER_SLIDER=$BOUNCER_SLIDER} ${BOUNCER_DOTS:+BOUNCER_DOTS=$BOUNCER_DOTS} \
        BOUNCER_BACKGROUND="${BOUNCER_BACKGROUND:-wallpaper}" BOUNCER_CRT="${BOUNCER_CRT:-off}" \
        ${BOUNCER_CLOCK:+BOUNCER_CLOCK=$BOUNCER_CLOCK} ${BOUNCER_BANDS:+BOUNCER_BANDS=$BOUNCER_BANDS} \
        ${BOUNCER_EMBLEM:+BOUNCER_EMBLEM=$BOUNCER_EMBLEM} ${BOUNCER_PRESET:+BOUNCER_PRESET=$BOUNCER_PRESET} \
        ${BOUNCER_SECONDS:+BOUNCER_SECONDS=$BOUNCER_SECONDS} ${BOUNCER_CONFIG:+BOUNCER_CONFIG=$BOUNCER_CONFIG} \
        ${BOUNCER_TEST_CRASH_CONFIG:+BOUNCER_TEST_CRASH_CONFIG=1} ${BOUNCER_TIER:+BOUNCER_TIER=$BOUNCER_TIER} \
        ${BOUNCER_QUALITY:+BOUNCER_QUALITY=$BOUNCER_QUALITY} ${BOUNCER_AMBIENT:+BOUNCER_AMBIENT=$BOUNCER_AMBIENT} \
        ${BOUNCER_TEST_DISPLAYLINK:+BOUNCER_TEST_DISPLAYLINK=$BOUNCER_TEST_DISPLAYLINK} ${BOUNCER_ON_AC:+BOUNCER_ON_AC=$BOUNCER_ON_AC} ${BOUNCER_SHIMMER_SECONDS:+BOUNCER_SHIMMER_SECONDS=$BOUNCER_SHIMMER_SECONDS} ${BOUNCER_TEST_UNLOCK_DELAY:+BOUNCER_TEST_UNLOCK_DELAY=$BOUNCER_TEST_UNLOCK_DELAY} \
        BOUNCER_TEST_FORBID_PID="$(forbid_pids)" BOUNCER_RUNTIME_DIR="$OUT/run" HYPRBRO_STATE="$OUT/state" \
        HYPRBRO_DECK="${TEST_DECK:-$OUT/none.json}" BOUNCER_WALLPAPER="${TEST_WALLPAPER:-$ASSETS/wall.jpg}" \
        BOUNCER_DEBUG=1 BOUNCER_MAIN_OUTPUT="${MAIN:-BNC1}" \
        ${BOUNCER_TEST_TALLY:+BOUNCER_TEST_TALLY=$BOUNCER_TEST_TALLY} BOUNCER_TEST_MEDIA="${BOUNCER_TEST_MEDIA-Midnight City|M83|$ASSETS/art.png}" BOUNCER_TEST_BATTERY="73 charging" \
        "$notif_env" "$BIN" lock "$@" >>"$OUT/lock.out" 2>&1 ) &
    LOCK_PID=$!
    LOCK_PIDS+=("$LOCK_PID")
}
wait_lock() { # timeout_s ; sets RC (exit code of the supervisor, or "timeout"). Never call in $(...).
    local t=$1
    RC=timeout
    for _ in $(seq 1 $((t * 10))); do kill -0 "$LOCK_PID" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$LOCK_PID" 2>/dev/null && return 0
    wait "$LOCK_PID"
    RC=$?
}
locker_pid() { my_procs locker | head -1; }

check() { # name condition-result
    if [ "$2" = ok ]; then log "PASS $1"; echo "PASS $1" >>"$OUT/result.txt"; else log "FAIL $1 ($2)"; echo "FAIL $1 ($2)" >>"$OUT/result.txt"; fi
}

# ------------------------------------------------------------------------------------------ scenarios
sc_basic() { # full crt lock -> slide -> wrong -> right -> reveal
    open_term termA; open_term termB
    shot 00-desktop; sleep 0.2
    local t0; t0=$(python3 -c 'import time; print(time.time())')
    lock_bg
    shots_at 10-lock "$t0" 0.05 0.15 0.25 0.32 0.40 0.55 0.75 0.95 1.30
    sleep 1.0; shot 20-idle
    sleep 0.3
    vin move:$KNOB_X,$KNOB_Y sleep:50 down sleep:30 move:0.45,$KNOB_Y sleep:40
    shot 30-dragging; sleep 0.25
    vin move:0.55,$KNOB_Y sleep:30 up        # released early: springs back
    sleep 0.08; shot 31-springback; sleep 0.6; shot 32-home
    vin drag:$KNOB_X,$KNOB_Y,$KNOB_END,$KNOB_Y,350
    sleep 0.5; shot 40-password
    vin type:nope key:Return
    sleep 0.15; shot 41-checking; sleep 1.0; shot 42-wrong
    vin type:hunter2
    shot 43-typed
    local t1; t1=$(python3 -c 'import time; print(time.time())')
    vin key:Return
    shots_at 50-unlock "$t1" 0.10 0.25 0.35 0.45 0.55 0.65 0.80 1.00 1.30 1.70
    wait_lock 5; local rc=$RC
    finish_shots
    check "basic: unlock exit code 0" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
}

sc_glass() {
    open_term termA
    local t0; t0=$(python3 -c 'import time; print(time.time())')
    BOUNCER_STYLE=glass lock_bg --style glass
    shots_at 10-lock "$t0" 0.05 0.15 0.30 0.50 0.80
    sleep 1; shot 20-idle
    vin type:hunter2
    local t1; t1=$(python3 -c 'import time; print(time.time())')
    vin key:Return
    shots_at 50-unlock "$t1" 0.15 0.25 0.35 0.45 0.60
    wait_lock 5; local rc=$RC
    finish_shots
    check "glass: unlock exit code 0" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
}

sc_kill() { # crash recovery (supervisor restarts), then hard death -> lockdead -> clear_crashed_lockscreen
    open_term termA
    lock_bg --no-anim
    sleep 1.5; shot 10-locked
    local lp; lp=$(locker_pid)
    log "killing locker $lp (supervisor $LOCK_PID stays)"
    local tk; tk=$(python3 -c 'import time; print(time.time())')
    kill -9 "$lp"
    shots_at 20-after-kill "$tk" 0.02 0.07 0.12 0.17 0.22 0.27 0.32 0.37 0.42 0.47 0.52 0.60 0.80
    sleep 0.8; shot 21-after-kill-1600ms
    local lp2; lp2=$(locker_pid)
    check "kill: supervisor restarted the locker" "$([ -n "$lp2" ] && [ "$lp2" != "$lp" ] && echo ok || echo "no new locker")"
    vin type:hunter2 key:Return
    wait_lock 5; local rc=$RC
    check "kill: recovered locker unlocks (exit 0)" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
    sleep 0.5; shot 30-unlocked
    # hard death: supervisor and locker both gone
    lock_bg --no-anim
    sleep 1.5
    lp=$(locker_pid)
    kill -9 "$LOCK_PID" "$lp"
    sleep 1.6; shot 40-both-dead-lockdead
    finish_shots  # grim is async: let it capture the lockdead screen before it is cleared
    hc eval 'hl.clear_crashed_lockscreen()' >"$OUT/clear.out" 2>&1
    sleep 0.6; shot 50-after-clear
    finish_shots
}

sc_recover() { # supervisor + locker both die -> lockdead; a plain lock is refused (3); `lock --recover -d` (what
               # `bro lock --recover-help` says to type on a TTY) puts a fresh lock up that unlocks normally
    open_term termA
    lock_bg --no-anim
    sleep 1.5
    local lp; lp=$(locker_pid)
    kill -9 "$LOCK_PID" "$lp"
    sleep 1.6; shot 10-both-dead-lockdead
    benv "$BIN" lock -d --no-anim >>"$OUT/lock.out" 2>&1
    local rc1=$?
    check "recover: a plain lock on the dead lock is refused (3)" "$([ "$rc1" = 3 ] && echo ok || echo "rc=$rc1")"
    benv "$BIN" lock -d --recover >>"$OUT/lock.out" 2>&1
    local rc2=$?
    check "recover: lock --recover -d takes over the dead lock" "$([ "$rc2" = 0 ] && echo ok || echo "rc=$rc2")"
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "recover: status says locked" "$([ "$st" = locked ] && echo ok || echo "status=$st")"
    sleep 0.6; shot 20-recovered
    vin type:hunter2 key:Return
    sleep 1.6
    st=$(benv "$BIN" status 2>/dev/null)
    check "recover: unlocks with the password" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    shot 30-unlocked
    finish_shots
}

sc_double() {
    open_term termA
    local t0; t0=$(python3 -c 'import time; print(time.time())')
    benv "$BIN" lock -d --no-anim >>"$OUT/lock.out" 2>&1
    local rc1=$? t1; t1=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    check "double: lock -d returns 0 once locked (${t1} ms)" "$([ "$rc1" = 0 ] && echo ok || echo "rc=$rc1")"
    benv "$BIN" lock --no-anim >>"$OUT/lock.out" 2>&1
    local rc2=$?
    check "double: second lock refused with 3" "$([ "$rc2" = 3 ] && echo ok || echo "rc=$rc2")"
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "double: status says locked" "$([ "$st" = locked ] && echo ok || echo "status=$st")"
    shot 10-locked
    vin type:hunter2 key:Return
    sleep 1.2
    st=$(benv "$BIN" status 2>/dev/null)
    check "double: unlocked afterwards" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    finish_shots
}

sc_sleep() { # lock-before-sleep path: returns only when a static lock frame is presented
    open_term termA
    local t0; t0=$(python3 -c 'import time; print(time.time())')
    benv "$BIN" lock --sleep >>"$OUT/lock.out" 2>&1
    local rc=$? ms; ms=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    shot 10-at-return
    check "sleep: --sleep returned 0 in ${ms} ms" "$([ "$rc" = 0 ] && [ "$ms" -lt 3000 ] && echo ok || echo "rc=$rc ms=$ms")"
    # a second --sleep while locked (lid closed again): answered by the running locker
    t0=$(python3 -c 'import time; print(time.time())')
    benv "$BIN" lock --sleep >>"$OUT/lock.out" 2>&1
    rc=$?; ms=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    check "sleep: second --sleep while locked returns 0 in ${ms} ms" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
    vin type:hunter2 key:Return
    sleep 1.5
    finish_shots
}

sc_sleepmid() { # sleep request in the middle of the CRT animation: capture must be gone before "ready"
    open_term termA
    lock_bg
    sleep 0.2
    local t0; t0=$(python3 -c 'import time; print(time.time())')
    benv "$BIN" lock --sleep >>"$OUT/lock.out" 2>&1
    local rc=$? ms; ms=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    shot 10-at-ready
    check "sleepmid: sleep during the lock animation ready in ${ms} ms" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
    grep -q "capture of BNC1 freed" "$OUT/state/bouncer/bouncer.log" && check "sleepmid: capture freed" ok || check "sleepmid: capture freed" "no log line"
    vin type:hunter2 key:Return
    wait_lock 5
    finish_shots
}

sc_multi() { # full scene on the focused output, clock-only elsewhere; hot-plug while locked
    hc output create headless BNC2 >/dev/null; sleep 0.5
    dsp 'hl.dsp.focus({ monitor = "BNC1" })'
    open_term termA
    lock_bg --no-anim
    sleep 1.5; shot 10-main BNC1; shot 11-other BNC2
    hc output create headless BNC3 >/dev/null
    sleep 1.8; shot 20-hotplugged BNC3
    VOUT=BNC2 vin click:0.5,0.5
    sleep 0.6; shot 30-moved-main BNC2; shot 31-moved-other BNC1
    VOUT=BNC2 vin type:hunter2 key:Return
    wait_lock 5; local rc=$RC
    finish_shots
    check "multi: unlock exit code 0" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
}

sc_lastdisplay() { # every display goes away and one comes back (a monitor switched off): the slider returns with it
    lock_bg --no-anim
    sleep 1.5
    hc output remove BNC1 >/dev/null; sleep 0.5
    hc output create headless BNC1 >/dev/null
    sleep 1.8; shot 10-back; finish_shots
    # the track's label is near white on a dark field; a clock-only display has nothing down there
    local bright; bright=$(magick "$OUT/10-back.png" -gravity south -crop '30%x10%+0+20' -colorspace gray -format '%[fx:maxima>0.6]' info:)
    check "lastdisplay: the returning display has the slider" "$([ "$bright" = 1 ] && echo ok || echo "nothing at the bottom")"
    vin type:hunter2 key:Return
    wait_lock 5; local rc=$RC
    check "lastdisplay: unlock exit code 0" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
}

sc_plain() {
    open_term termA
    BOUNCER_NO_GL=1 lock_bg
    sleep 1.2; shot 10-plain
    vin drag:$KNOB_X,$KNOB_Y,$KNOB_END,$KNOB_Y,300
    sleep 0.4; vin type:nope key:Return; sleep 1.2; shot 20-wrong
    vin type:hunter2 key:Return
    wait_lock 5; local rc=$RC
    finish_shots
    check "plain: unlock exit code 0" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
}

sc_norule() { # without our layer rule the overlay would fade in; it is mapped at lock time so it is done
    open_term termA
    lock_bg
    sleep 2
    vin type:hunter2
    local t1; t1=$(python3 -c 'import time; print(time.time())')
    vin key:Return
    shots_at 50-unlock "$t1" 0.20 0.24 0.28 0.40
    wait_lock 5
    finish_shots
}

# Continuous recording of the unlock (reliable timeline; background grims can be served late)
rec_start() { # name
    sbenv "$NSOCK" wf-recorder -y -o BNC1 -D -r 30 -c libx264 -p crf=14 -p preset=ultrafast -f "$OUT/$1.mp4" >"$OUT/$1.rec.log" 2>&1 &
    REC_PID=$!
    sleep 0.4
}
rec_stop() { # name
    kill -INT "$REC_PID" 2>/dev/null; wait "$REC_PID" 2>/dev/null
    mkdir -p "$OUT/$1"
    ffmpeg -loglevel error -i "$OUT/$1.mp4" -vf "scale=960:-1" "$OUT/$1/f%03d.png"
}
# mean absolute difference of each frame to a reference (0 = identical): finds desktop frames
frame_diffs() { # dir reference.png
    local f
    for f in "$1"/f*.png; do
        printf '%s %s\n' "${f##*/}" "$(magick "$f" "$2" -resize 480x -compose difference -composite -colorspace gray -format '%[fx:mean]' info: 2>/dev/null)"
    done
}

sc_revealrec() { # crt then glass: is there any frame of desktop before the reveal opens it?
    for style in crt glass; do
        open_term "term$style"
        sbenv "$NSOCK" grim -o BNC1 "$OUT/desk-$style.png"
        magick "$OUT/desk-$style.png" -resize 960x "$OUT/desk-$style-small.png"
        BOUNCER_STYLE=$style lock_bg --style "$style"
        sleep 2.2
        vin type:hunter2
        rec_start "rec-$style"
        vin key:Return
        sleep 2.2
        rec_stop "rec-$style"
        wait_lock 5
        check "revealrec $style: exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
        frame_diffs "$OUT/rec-$style" "$OUT/desk-$style-small.png" >"$OUT/rec-$style.diffs"
        sleep 0.5
    done
}

sc_glassrec() { # glass unlock only, recorded (BOUNCER_TEST_UNLOCK_DELAY may stretch the latch window)
    open_term termglass
    lock_bg --style glass
    sleep 2.2
    vin type:hunter2
    rec_start rec-glass
    vin key:Return
    sleep 2.0
    rec_stop rec-glass
    wait_lock 5
    check "glassrec: exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
}

sc_primerec() { # does priming the overlay while locked disturb the lock surface? (wrong password = prime only)
    for v in prime noprime; do
        open_term "term$v"
        if [ $v = noprime ]; then BOUNCER_TEST_NO_PRIME=1 lock_bg --style glass; else lock_bg --style glass; fi
        sleep 2.2
        vin type:wrong
        rec_start "rec-$v"
        vin key:Return
        sleep 1.6
        rec_stop "rec-$v"
        vin type:hunter2 key:Return
        wait_lock 5
        local f n=0 dark=""
        for f in "$OUT/rec-$v"/f*.png; do
            local m; m=$(magick "$f" -colorspace gray -format '%[fx:mean]' info:)
            awk -v m="$m" 'BEGIN { exit !(m < 0.075) }' && { n=$((n + 1)); dark="$dark ${f##*/}"; }
        done
        log "primerec $v: $n dark frames:$dark"
        echo "$v $n$dark" >>"$OUT/dark.txt"
    done
}

sc_typerec() { # gems in the real compositor: fast typing, backspace, clear, wrong, retype, success
    open_term termA
    lock_bg --no-anim
    sleep 1.5
    vin key:Return
    sleep 0.4
    rec_start rec-type
    vin type:hyprbro sleep:600 key:BackSpace sleep:500 key:Escape sleep:700 type:nope sleep:250 key:Return sleep:1500 type:hunter2 sleep:500 key:Return
    sleep 1.6
    rec_stop rec-type
    wait_lock 5
    check "typerec: exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
}

# `bouncer watch` against a fake logind on a private bus: lock-before-sleep ordering and Session.Lock
sc_watchsleep() {
    open_term termA
    local bus="$OUT/sysbus" fifo="$OUT/fl.in"
    sbenv "$NSOCK" dbus-daemon --session --nofork --address="unix:path=$bus" >"$OUT/dbus.out" 2>&1 &
    local dpid=$!
    for _ in $(seq 1 50); do [ -S "$bus" ] && break; sleep 0.05; done
    mkfifo "$fifo"
    sbenv "$NSOCK" "$ROOT/build/test/fakelogind" "unix:path=$bus" <"$fifo" >"$OUT/fl.out" 2>&1 &
    local fpid=$!
    exec 7>"$fifo"
    for _ in $(seq 1 50); do grep -q ready "$OUT/fl.out" && break; sleep 0.05; done
    ( exec env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" \
        XDG_STATE_HOME="$SB/.local/state" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH="$PATH" LANG="${LANG:-C.UTF-8}" \
        DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}" DBUS_SYSTEM_BUS_ADDRESS="unix:path=$bus" \
        TMPDIR="$SB/tmp" WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" BOUNCER_TEST_ALLOW=1 \
        BOUNCER_TEST_FORBID_PID="$(forbid_pids)" BOUNCER_RUNTIME_DIR="$OUT/run" HYPRBRO_STATE="$OUT/state" \
        HYPRBRO_DECK="$OUT/none.json" BOUNCER_WALLPAPER="$ASSETS/wall.jpg" BOUNCER_DEBUG=1 BOUNCER_MAIN_OUTPUT=BNC1 \
        "$BIN" watch >"$OUT/watch.out" 2>&1 ) &
    local wpid=$!
    for _ in $(seq 1 60); do grep -q "inhibit sleep delay" "$OUT/fl.out" && break; sleep 0.05; done
    grep -q "inhibit sleep delay" "$OUT/fl.out" && check "watchsleep: watcher holds a sleep delay inhibitor" ok || check "watchsleep: watcher holds a sleep delay inhibitor" "none"
    shot 00-desktop
    echo sleep >&7
    for _ in $(seq 1 120); do grep -q "^released\|^timeout" "$OUT/fl.out" && break; sleep 0.02; done
    shot 10-at-release
    local rel; rel=$(grep -m1 "^released\|^timeout" "$OUT/fl.out")
    check "watchsleep: inhibitor released once locked (${rel})" "$(case "$rel" in released*) echo ok ;; *) echo "$rel" ;; esac)"
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "watchsleep: session locked at sleep time" "$([ "$st" = locked ] && echo ok || echo "status=$st")"
    echo wake >&7
    sleep 0.5
    check "watchsleep: inhibitor re-taken after wake" "$([ "$(grep -c "inhibit sleep delay" "$OUT/fl.out")" -ge 2 ] && echo ok || echo no)"
    vin type:hunter2 key:Return
    sleep 1.5
    # loginctl lock-session -> Session.Lock -> animated lock; then lid closes mid-animation
    echo lock >&7
    sleep 0.35
    echo sleep >&7
    for _ in $(seq 1 120); do [ "$(grep -c "^released\|^timeout" "$OUT/fl.out")" -ge 2 ] && break; sleep 0.02; done
    shot 20-sleep-mid-animation
    rel=$(grep "^released\|^timeout" "$OUT/fl.out" | tail -1)
    check "watchsleep: Session.Lock locks, sleep mid-animation released (${rel})" "$(case "$rel" in released*) echo ok ;; *) echo "$rel" ;; esac)"
    echo wake >&7
    sleep 0.3
    vin type:hunter2 key:Return
    sleep 2.6
    st=$(benv "$BIN" status 2>/dev/null)
    check "watchsleep: unlocked at the end" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    echo quit >&7
    exec 7>&-
    kill "$wpid" "$fpid" "$dpid" 2>/dev/null
    finish_shots
}

# CPU + GPU time of the locker while the shimmer runs, then after it stopped (should be ~0)
proc_cpu_ms() { awk '{ print ($14 + $15) * 1000 / '"$(getconf CLK_TCK)"' }' "/proc/$1/stat"; }
proc_gpu_ns() { cat /proc/"$1"/fdinfo/* 2>/dev/null | awk '/^drm-engine-render:/ { s += $2 } END { print s + 0 }'; }
sc_cost() {
    open_term termA
    BOUNCER_SHIMMER_SECONDS=8 lock_bg
    sleep 3
    local lp; lp=$(locker_pid)
    local c0 g0 c1 g1 c2 g2
    local h0 h1
    c0=$(proc_cpu_ms "$lp"); g0=$(proc_gpu_ns "$lp"); h0=$(proc_gpu_ns "$NPID"); sleep 5
    c1=$(proc_cpu_ms "$lp"); g1=$(proc_gpu_ns "$lp"); h1=$(proc_gpu_ns "$NPID")
    log "shimmer on : cpu $(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/5}') ms/s, gpu $(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.2f", (b-a)/5e6}') ms/s (compositor gpu $(awk -v a="$h0" -v b="$h1" 'BEGIN{printf "%.2f", (b-a)/5e6}') ms/s)"
    echo "shimmer_on compositor_gpu_ms_per_s=$(awk -v a="$h0" -v b="$h1" 'BEGIN{printf "%.2f", (b-a)/5e6}')" >>"$OUT/cost.txt"
    echo "shimmer_on cpu_ms_per_s=$(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/5}') gpu_ms_per_s=$(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.2f", (b-a)/5e6}')" >>"$OUT/cost.txt"
    sleep 3
    c1=$(proc_cpu_ms "$lp"); g1=$(proc_gpu_ns "$lp"); sleep 10; c2=$(proc_cpu_ms "$lp"); g2=$(proc_gpu_ns "$lp")
    log "shimmer off: cpu $(awk -v a="$c1" -v b="$c2" 'BEGIN{printf "%.2f", (b-a)/10}') ms/s, gpu $(awk -v a="$g1" -v b="$g2" 'BEGIN{printf "%.3f", (b-a)/10e6}') ms/s"
    echo "shimmer_off cpu_ms_per_s=$(awk -v a="$c1" -v b="$c2" 'BEGIN{printf "%.2f", (b-a)/10}') gpu_ms_per_s=$(awk -v a="$g1" -v b="$g2" 'BEGIN{printf "%.3f", (b-a)/10e6}')" >>"$OUT/cost.txt"
    grep -c . /proc/"$lp"/status >/dev/null && log "rss: $(awk '/VmRSS/ {print $2" "$3}' /proc/"$lp"/status)"
    awk '/VmRSS/ {print "rss_kb=" $2}' /proc/"$lp"/status >>"$OUT/cost.txt"
    check "cost: nothing renders once the shimmer stopped" "$(awk -v a="$c1" -v b="$c2" -v g="$g1" -v h="$g2" 'BEGIN{print ((b-a)/10 < 0.5 && (h-g)/10e6 < 0.05) ? "ok" : "still busy"}')"
    vin type:hunter2 key:Return
    wait_lock 5
    check "cost: unlocked" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
}

sc_dpms() { # outputs off: nothing renders; back on: the scene returns
    lock_bg --no-anim
    sleep 1.5
    local lp; lp=$(locker_pid)
    dsp 'hl.dsp.dpms({ action = "off" })'
    sleep 1.0
    local c0 g0 c1 g1; c0=$(proc_cpu_ms "$lp"); g0=$(proc_gpu_ns "$lp"); sleep 4; c1=$(proc_cpu_ms "$lp"); g1=$(proc_gpu_ns "$lp")
    local cpu gpu; cpu=$(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.2f", (b-a)/4}'); gpu=$(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.3f", (b-a)/4e6}')
    log "dpms off: cpu $cpu ms/s, gpu $gpu ms/s (shimmer would be running)"
    check "dpms: no GPU work while the outputs are off (gpu ${gpu} ms/s)" "$(awk -v g="$gpu" 'BEGIN{print (g < 0.5) ? "ok" : "busy"}')"
    dsp 'hl.dsp.dpms({ action = "on" })'
    sleep 1.0
    shot 10-after-dpms-on
    vin type:hunter2 key:Return
    wait_lock 5
    check "dpms: unlock exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    finish_shots
}

sc_media() { # play/pause/next work while locked (test build logs instead of poking real players)
    lock_bg --no-anim
    sleep 1.5
    # BNC1 is 1280x720 logical, u=1: card 560x176 at x=360, buttons at x0=360+16+144+22=542, y=card_y+116
    local cy; cy=$(awk 'BEGIN{ top=166+18; mid_bot=720-124-56; card_y=top+48+((mid_bot-top-48-176)/2); print (card_y+176-16-22)/720 }')
    vin "click:$(awk 'BEGIN{print (542+64+26)/1280}'),$cy"
    vin "click:$(awk 'BEGIN{print (542+128+26)/1280}'),$cy"
    sleep 0.3
    grep -q "media: PlayPause" "$OUT/state/bouncer/bouncer.log" && check "media: play/pause button works while locked" ok || check "media: play/pause button works while locked" "no PlayPause in log"
    grep -q "media: Next" "$OUT/state/bouncer/bouncer.log" && check "media: next button works while locked" ok || check "media: next button works while locked" "no Next in log"
    vin type:hunter2 key:Return
    wait_lock 5
}

sc_notif() { # count-only notification monitor on a private session bus
    local bus="$OUT/sessbus"
    sbenv "$NSOCK" dbus-daemon --session --nofork --address="unix:path=$bus" >"$OUT/dbus.out" 2>&1 &
    local dpid=$!
    for _ in $(seq 1 50); do [ -S "$bus" ] && break; sleep 0.05; done
    DBUS_SESSION_BUS_ADDRESS="unix:path=$bus" BOUNCER_TEST_NOTIFS_REAL=1 lock_bg --no-anim
    sleep 1.5
    for i in 1 2 3; do
        sbenv "$NSOCK" dbus-send --bus="unix:path=$bus" --type=method_call --dest=org.freedesktop.Notifications /org/freedesktop/Notifications \
            org.freedesktop.Notifications.Notify string:app uint32:0 string: string:"secret summary $i" string:"secret body" array:string: dict:string:string: int32:-1 2>/dev/null
    done
    sbenv "$NSOCK" dbus-send --bus="unix:path=$bus" --type=method_call --dest=org.freedesktop.Notifications /org/freedesktop/Notifications \
        org.freedesktop.Notifications.Notify string:app uint32:7 string: string:"update" string:"" array:string: dict:string:string: int32:-1 2>/dev/null
    sleep 0.5
    local n; n=$(grep -c "notification counted" "$OUT/state/bouncer/bouncer.log")
    check "notif: 3 new notifications counted, the update (replaces_id) not ($n)" "$([ "$n" = 3 ] && echo ok || echo "counted $n")"
    grep -q "secret" "$OUT/state/bouncer/bouncer.log" && check "notif: contents never logged" "leaked" || check "notif: contents never logged" ok
    shot 10-count
    vin type:hunter2 key:Return
    wait_lock 5
    kill "$dpid" 2>/dev/null
    finish_shots
}

sc_configbad() { # a broken bouncer.toml (syntax error), then one with bad values: both still lock and unlock
    open_term termA
    printf '[look]\nbands = "glass"\nthis is not toml\n' >"$OUT/bad1.toml"
    BOUNCER_CONFIG="$OUT/bad1.toml" lock_bg --no-anim
    sleep 1.5; shot 10-syntax-error
    vin type:hunter2 key:Return
    wait_lock 5
    check "configbad: a file with a syntax error still locks and unlocks" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    grep -q "the whole file is ignored" "$OUT/state/bouncer/bouncer.log" && check "configbad: the syntax error is reported" ok || check "configbad: the syntax error is reported" "not in the log"
    printf '[clock]\nstyle = "glich"\nseconds = "yes"\n[background]\nscene = "nosuch"\n[crt]\nbloom = 7\n[fonts]\nclock = "No Such Font"\n' >"$OUT/bad2.toml"
    BOUNCER_CONFIG="$OUT/bad2.toml" lock_bg --no-anim
    sleep 1.5; shot 20-bad-values
    vin type:hunter2 key:Return
    wait_lock 5
    check "configbad: bad values still lock and unlock" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    local np; np=$(grep -c "config: bad2.toml" "$OUT/state/bouncer/bouncer.log")
    check "configbad: each bad value is reported ($np)" "$([ "$np" -ge 4 ] && echo ok || echo "only $np")"
    finish_shots
}

sc_copy() { # [text]: the lock screen says what bouncer.toml says (custom lines, UTF-8, placeholders), then the default voice
    open_term termA
    printf '[text]\nwrong = "nested says nope \u2728"\nempty = "type something, tester"\ncaps = "caps on, no cap"\nprompt = "let yourself in, tester"\n' >"$OUT/copy.toml"
    BOUNCER_CONFIG="$OUT/copy.toml" lock_bg --no-anim
    sleep 1.2
    vin key:Return; sleep 0.3; vin key:Return; sleep 0.6; shot 10-empty
    vin type:nope key:Return; sleep 1.2; shot 20-wrong
    vin type:hunter2 key:Return
    wait_lock 5
    check "copy: custom lines still lock and unlock" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    grep -q "says: type something, tester" "$OUT/state/bouncer/bouncer.log" && check "copy: Enter on an empty field says [text] empty" ok || check "copy: Enter on an empty field says [text] empty" "not in the log"
    grep -q "says: nested says nope ✨" "$OUT/state/bouncer/bouncer.log" && check "copy: a miss says [text] wrong (UTF-8 kept)" ok || check "copy: a miss says [text] wrong (UTF-8 kept)" "$(grep 'says:' "$OUT/state/bouncer/bouncer.log" | tail -2 | tr '\n' ' ')"
    : >"$OUT/state/bouncer/bouncer.log"
    lock_bg --no-anim
    sleep 1.2
    vin key:Return; sleep 0.3; vin type:nope key:Return; sleep 1.2; shot 30-default-wrong
    vin type:hunter2 key:Return
    wait_lock 5
    grep -q "says: not quite. try again." "$OUT/state/bouncer/bouncer.log" && check "copy: the default voice (bro) on a miss" ok || check "copy: the default voice (bro) on a miss" "$(grep 'says:' "$OUT/state/bouncer/bouncer.log" | tail -1)"
    finish_shots
}

sc_marvel() { # On AC, the scene keeps its pace after the idle shimmer stops.
    open_term termA
    BOUNCER_BACKGROUND=monolith BOUNCER_CRT=medium BOUNCER_ON_AC=1 BOUNCER_SHIMMER_SECONDS=8 lock_bg --verbose
    sleep 3; shot 10-shimmering
    sleep "${MARVEL_SECONDS:-21}"; shot 20-after-the-shimmer
    vin type:hunter2 key:Return
    wait_lock 5
    # "render BNC1: N frames in 2.0s (anim=A shimmer=S ...)": the scene's frame rate with and without the shimmer
    local r
    r=$(python3 -I - "$OUT/state/bouncer/bouncer.log" <<'PY'
import re, sys
on, off = [], []
for l in open(sys.argv[1], errors="replace"):
    m = re.search(r"render BNC1: (\d+) frames in ([\d.]+)s \(anim=(\d) shimmer=(\d)", l)
    if not m or float(m.group(2)) < 1.5 or m.group(3) == "1":
        continue
    (on if m.group(4) == "1" else off).append(int(m.group(1)) / float(m.group(2)))
if len(on) < 2 or len(off) < 4:
    print("too few samples on=%d off=%d" % (len(on), len(off)))
else:
    a, b = sum(on) / len(on), sum(off) / len(off)
    print("ok %.1f %.1f %.1f" % (a, b, min(off)))
PY
)
    log "marvel: fps with the shimmer / after it / slowest 2 s after it: $r"
    case "$r" in
    ok\ *) set -- $r
        check "marvel: the scene holds its pace after the shimmer stops (${2} -> ${3} fps, slowest ${4})" \
            "$(awk -v a="$2" -v b="$3" -v m="$4" 'BEGIN{print (b >= 24 && b >= 0.85 * a && m >= 20) ? "ok" : "dropped"}')" ;;
    *) check "marvel: the scene holds its pace after the shimmer stops" "$r" ;;
    esac
    finish_shots
}

pre_fragment() { # the real fragment, filled in like hooks/install does (a fake bro; no watcher)
    printf '#!/bin/sh\necho "$@" >>"%s/bro.args"\n' "$OUT" >"$OUT/fakebro"
    chmod +x "$OUT/fakebro"
    sed -e "s#@BRO@#$OUT/fakebro#g" -e "s#@BOUNCER@#/bin/true#g" "$ROOT/hypr/60-bouncer.lua" >"$OUT/60-bouncer.lua"
    export BOUNCER_TEST_FRAGMENT="$OUT/60-bouncer.lua"
}
sc_fragment() { # hypr/60-bouncer.lua in a real Hyprland: it loads, SUPER+L runs `bro lock`, the preview floats
    local errs; errs=$(hc configerrors -j 2>/dev/null | python3 -I -c 'import json,sys; print(" | ".join(e for e in json.load(sys.stdin) if e.strip()))' 2>/dev/null)
    check "fragment: loads without a config error" "$([ -z "$errs" ] && echo ok || echo "$errs")"
    local b; b=$(hc binds -j 2>/dev/null | python3 -I -c 'import json,sys
for x in json.load(sys.stdin):
    if x.get("key","").lower()=="l" and x.get("modmask")==64: print(x.get("dispatcher",""), x.get("arg",""))' 2>/dev/null)
    # (a Lua bind shows as an opaque dispatcher: the command itself is checked in test/hooks.sh)
    grep -q "exec_cmd" <<<"$b" && check "fragment: SUPER+L is bound to an exec ($b)" ok || check "fragment: SUPER+L is bound to an exec" "bind: ${b:-none}"
    local o; o=$(hc getoption misc:allow_session_lock_restore -j 2>/dev/null | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(d.get("bool", d.get("int")))' 2>/dev/null)
    check "fragment: allow_session_lock_restore on" "$([ "$o" = True ] || [ "$o" = 1 ] && echo ok || echo "got $o")"
    sbenv "$NSOCK" BOUNCER_RUNTIME_DIR="$OUT/run" BOUNCER_CONFIG=/dev/null HYPRBRO_STATE="$OUT/state" HYPRBRO_DECK="$OUT/none.json" \
        "$BIN" preview --size 640x360 >"$OUT/preview.out" 2>&1 &
    local pp=$!
    CLIENT_PIDS+=("$pp")
    for _ in $(seq 1 60); do hc clients 2>/dev/null | grep -q "class: hyprbro-bouncer-preview" && break; sleep 0.1; done
    sleep 0.8; shot 10-preview-floating
    local w; w=$(hc clients -j 2>/dev/null | python3 -I -c 'import json,sys
m = {"w": 1280, "h": 720}
for c in json.load(sys.stdin):
    if c.get("class") == "hyprbro-bouncer-preview":
        sx, sy = c["size"]; print(int(c["floating"]), sx, sy)' 2>/dev/null)
    read -r fl sw sh <<<"${w:-0 0 0}"
    check "fragment: the preview floats at 60 % of the screen ($fl ${sw}x${sh})" \
        "$([ "$fl" = 1 ] && [ "$sw" -ge 740 ] && [ "$sw" -le 800 ] && [ "$sh" -ge 410 ] && [ "$sh" -le 450 ] && echo ok || echo "floating=$fl size=${sw}x${sh}")"
    vin key:Escape
    for _ in $(seq 1 30); do kill -0 "$pp" 2>/dev/null || break; sleep 0.1; done
    finish_shots
}

sc_tour() { # `bouncer preview --tour`: every hero scene in turn, arrows step, nothing is locked
    dsp 'hl.dsp.focus({ monitor = "BNC1" })'
    sbenv "$NSOCK" BOUNCER_RUNTIME_DIR="$OUT/run" BOUNCER_CONFIG=/dev/null HYPRBRO_STATE="$OUT/state" HYPRBRO_DECK="$OUT/none.json" "$BIN" preview --tour --size 1280x720 >"$OUT/tour.out" 2>&1 &
    local pp=$!
    CLIENT_PIDS+=("$pp")
    for _ in $(seq 1 60); do hc clients 2>/dev/null | grep -q "class: hyprbro-bouncer-preview" && break; sleep 0.1; done
    sleep 1.5; shot 10-tour-first
    vin key:Right; sleep 1.5; shot 20-tour-next
    vin key:Right; sleep 1.2; vin key:Left; sleep 1.2; shot 30-tour-back
    grep -Eq "tour 1/[0-9]+: monolith" "$OUT/tour.out" && grep -Eq "tour 2/[0-9]+: nightmarket" "$OUT/tour.out" && check "tour: starts on the first scene and steps with the arrows" ok ||
        check "tour: starts on the first scene and steps with the arrows" "$(grep tour "$OUT/tour.out" | tr '\n' ' ')"
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "tour: nothing is locked" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    vin key:Escape
    for _ in $(seq 1 30); do kill -0 "$pp" 2>/dev/null || break; sleep 0.1; done
    check "tour: Esc closes it" "$(kill -0 "$pp" 2>/dev/null && echo "still running" || echo ok)"
    finish_shots
}

sc_configcrash() { # the locker dies while reading its options: the supervisor retries in safe mode and locks
    open_term termA
    BOUNCER_TEST_CRASH_CONFIG=1 lock_bg --no-anim
    sleep 2.5; shot 10-safe-mode
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "configcrash: locked anyway (safe mode)" "$([ "$st" = locked ] && echo ok || echo "status=$st")"
    grep -q "retrying in safe mode" "$OUT/state/bouncer/bouncer.log" && check "configcrash: the supervisor retried in safe mode" ok || check "configcrash: the supervisor retried in safe mode" "not in the log"
    vin type:hunter2 key:Return
    wait_lock 5
    check "configcrash: unlocks" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    finish_shots
}

sc_scene() { # the default look on a capable rig: a live background scene + the CRT post stack; its cost
    open_term termA
    BOUNCER_BACKGROUND="${SCENE:-monolith}" BOUNCER_CRT="${SCENE_CRT:-medium}" BOUNCER_SHIMMER_SECONDS=2 lock_bg
    sleep 5
    shot 10-scene
    local lp; lp=$(locker_pid)
    grep -q "stage BNC1: ${SCENE:-monolith}" "$OUT/state/bouncer/bouncer.log" && check "scene: ${SCENE:-monolith} runs on the main output" ok || check "scene: ${SCENE:-monolith} runs on the main output" "no stage line"
    local c0 g0 c1 g1
    c0=$(proc_cpu_ms "$lp"); g0=$(proc_gpu_ns "$lp"); sleep 6; c1=$(proc_cpu_ms "$lp"); g1=$(proc_gpu_ns "$lp")
    log "scene ${SCENE:-monolith} (crt ${SCENE_CRT:-medium}): cpu $(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/6}') ms/s, gpu $(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.1f", (b-a)/6e6}') ms/s"
    echo "scene=${SCENE:-monolith} crt=${SCENE_CRT:-medium} cpu_ms_per_s=$(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/6}') gpu_ms_per_s=$(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.1f", (b-a)/6e6}')" >>"$OUT/cost.txt"
    shot 20-scene-later
    vin type:hunter2 key:Return
    wait_lock 6
    check "scene: unlocks (exit 0)" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    finish_shots
}

sc_glitch() { # the opt-in glitch clock: live seconds, a glitch on each tick; what it costs once the shimmer stopped
    open_term termA
    BOUNCER_CLOCK=glitch BOUNCER_SHIMMER_SECONDS=1 lock_bg --no-anim
    sleep 3.4
    local lp; lp=$(locker_pid)
    local c0 g0 c1 g1
    c0=$(proc_cpu_ms "$lp"); g0=$(proc_gpu_ns "$lp"); sleep 6; c1=$(proc_cpu_ms "$lp"); g1=$(proc_gpu_ns "$lp")
    log "glitch clock: cpu $(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/6}') ms/s, gpu $(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.2f", (b-a)/6e6}') ms/s"
    echo "glitch cpu_ms_per_s=$(awk -v a="$c0" -v b="$c1" 'BEGIN{printf "%.1f", (b-a)/6}') gpu_ms_per_s=$(awk -v a="$g0" -v b="$g1" 'BEGIN{printf "%.2f", (b-a)/6e6}')" >>"$OUT/cost.txt"
    rec_start glitchrec
    sleep 2.2
    rec_stop glitchrec
    vin type:hunter2 key:Return
    wait_lock 5
    check "glitch: unlocks (exit 0)" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    finish_shots
}

sc_preview() { # `bouncer preview`: a window, nothing locked, no password checked, live reload, closes on Esc
    dsp 'hl.dsp.focus({ monitor = "BNC1" })'
    printf '[look]\nbands = "scanlines"\n' >"$OUT/preview.toml"
    sbenv "$NSOCK" BOUNCER_RUNTIME_DIR="$OUT/run" BOUNCER_CONFIG="$OUT/preview.toml" HYPRBRO_STATE="$OUT/state" HYPRBRO_DECK="$OUT/none.json" BOUNCER_BACKGROUND=rainglass \
        "$BIN" preview --size 1280x720 >"$OUT/preview.out" 2>&1 &
    local pp=$!
    CLIENT_PIDS+=("$pp")
    for _ in $(seq 1 60); do hc clients 2>/dev/null | grep -q "class: hyprbro-bouncer-preview" && break; sleep 0.1; done
    check "preview: a window opens" "$(hc clients 2>/dev/null | grep -q "class: hyprbro-bouncer-preview" && echo ok || echo "no window")"
    # HyprBro Customize opens it with --single: a second one leaves at once (the open one re-reads the deck)
    sbenv "$NSOCK" BOUNCER_RUNTIME_DIR="$OUT/run" BOUNCER_CONFIG="$OUT/preview.toml" HYPRBRO_STATE="$OUT/state" HYPRBRO_DECK="$OUT/none.json" \
        timeout 5 "$BIN" preview --single --size 640x360 >"$OUT/preview2.out" 2>&1
    local rc2=$? nwin; sleep 0.3
    nwin=$(hc clients 2>/dev/null | grep -c "class: hyprbro-bouncer-preview")
    check "preview: --single leaves when one is open (rc $rc2, $nwin window)" "$([ "$rc2" = 0 ] && [ "$nwin" = 1 ] && echo ok || echo "rc=$rc2 windows=$nwin")"
    sleep 1.5; shot 10-preview
    local st; st=$(benv "$BIN" status 2>/dev/null)
    check "preview: nothing is locked" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    vin type:wrong key:Return
    sleep 1.2; shot 20-preview-miss
    vin type:hunter2 key:Return
    sleep 0.3; shot 30-preview-unlock
    sleep 1.5
    printf '[look]\nbands = "glass"\n[clock]\nstyle = "glitch"\n' >"$OUT/preview.toml"
    sleep 1.0; shot 40-preview-reloaded
    grep -q "options reloaded" "$OUT/preview.out" && check "preview: reloads bouncer.toml when it is saved" ok || check "preview: reloads bouncer.toml when it is saved" "no reload"
    ! grep -qi "auth-helper\|refused" "$OUT/preview.out" && check "preview: no password was checked" ok || check "preview: no password was checked" "auth activity"
    vin key:Escape
    for _ in $(seq 1 30); do kill -0 "$pp" 2>/dev/null || break; sleep 0.1; done
    check "preview: Esc closes it" "$(kill -0 "$pp" 2>/dev/null && echo "still running" || echo ok)"
    finish_shots
}

sc_lifthook() { # hooks/lift on the nested target: start an effect phase (locks it), stop (unlocks it)
    open_term termA
    local le=(env -i HOME="$SB" PATH="$PATH" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG"
        LIFT_TARGET=nested LIFT_STATE_DIR="$OUT/lift" LIFT_MONITOR=BNC1 HYPRBRO_DECK="$OUT/none.json")
    "${le[@]}" "$ROOT/hooks/lift" start bouncer.scene.prism effect >"$OUT/lift.out" 2>&1
    local rc=$?
    check "lifthook: start locks the nested target (rc $rc)" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc $(tail -1 "$OUT/lift.out")")"
    sleep 2; shot 10-lift-effect
    local st; st=$(env -i BOUNCER_RUNTIME_DIR="$OUT/lift/run" "$BIN" status 2>/dev/null)
    check "lifthook: the target is locked during the phase" "$([ "$st" = locked ] && echo ok || echo "status=$st")"
    "${le[@]}" "$ROOT/hooks/lift" stop bouncer.scene.prism >>"$OUT/lift.out" 2>&1
    sleep 1; shot 20-lift-stopped
    st=$(env -i BOUNCER_RUNTIME_DIR="$OUT/lift/run" "$BIN" status 2>/dev/null)
    check "lifthook: stop ends it" "$([ "$st" = unlocked ] && echo ok || echo "status=$st")"
    "${le[@]}" LIFT_TARGET=live "$ROOT/hooks/lift" start bouncer.shimmer effect >/dev/null 2>&1
    check "lifthook: refuses a live target (exit 3)" "$([ $? = 3 ] && echo ok || echo "rc=$?")"
    finish_shots
}

sc_wrongs() { # definitive refusal, PAM error and faillock take different cue paths
    mkdir -p "$SB/.local/bin"
    cat >"$SB/.local/bin/bro" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$HOME/cues"
EOF
    chmod +x "$SB/.local/bin/bro"
    open_term termA
    lock_bg --no-anim
    sleep 1.2
    vin type:lockout key:Return; sleep 0.8; shot 10-lockout
    vin type:helper-error key:Return; sleep 0.3
    check "wrongs: lockout and PAM errors emit no cue" "$([ ! -e "$SB/cues" ] && echo ok || cat "$SB/cues")"
    vin type:nope key:Return; sleep 1.2
    check "wrongs: one definitive rejection emits exactly one denied event" \
        "$([ "$(cat "$SB/cues" 2>/dev/null)" = 'boombox @emit denied' ] && echo ok || echo 'unexpected cue log')"
    vin type:hunter2 key:Return
    wait_lock 5
    check "wrongs: successful unlock emits no extra denied event" \
        "$([ "$RC" = 0 ] && [ "$(wc -l < "$SB/cues")" = 1 ] && echo ok || echo "rc=$RC or extra cue")"
    finish_shots
}

sc_lockout() {
    local logfile="$OUT/state/bouncer/bouncer.log" lp lp2 before after
    local tally="$OUT/run/test-tally"
    local BOUNCER_TEST_TALLY="$tally" BOUNCER_CONFIG="$OUT/lockout.toml"
    local TEST_WALLPAPER="${LOCKOUT_WALLPAPER:-$ROOT/../longboard/decks/hackerman/wallpaper.jpg}"
    local TEST_DECK="${LOCKOUT_DECK:-$ROOT/../longboard/decks/hackerman/deck.json}"
    printf '[behavior]\npassword_seconds = 5\n[monitors]\nothers = "blank"\n[background]\nblur = 0\ndim = 1\n[text]\ncooldown = "Too many attempts. Try again in {time}."\n' >"$BOUNCER_CONFIG"
    hc output create headless BNC2 >/dev/null
    lock_bg --no-anim
    sleep 1.5
    vin key:Return
    sleep 0.4
    # Six failures from another PAM service, while the password field is open.
    # The file outlives the locker, with a 16-second wait and a 5-second idle fold.
    python3 - "$tally" <<'PY_TALLY'
import os, struct, sys, time
path = sys.argv[1]
with open(path + ".new", "wb") as tally:
    tally.write(struct.pack("@52sHHQ", b"fixture", 0, 1, int(time.time())) * 6)
os.replace(path + ".new", path)
PY_TALLY
    sleep 1.3
    shot 10-password
    shot 11-blank-secondary BNC2
    sleep 4.7
    shot 20-folded
    check "lockout: ticks after the idle fold" "$(awk '/password entry folded/{fold=1} fold && /says: Too many attempts.*0:[0-9][0-9]/{ok=1} END{if(ok) print "ok"}' "$logfile")"
    # Input from the folded screen must not open the field or reach the helper.
    vin type:hunter2 key:Return drag:$KNOB_X,$KNOB_Y,$KNOB_END,$KNOB_Y,200
    check "lockout: blocked retry stays out of the auth helper" \
        "$(! rg -q 'authenticated|authentication failed' "$logfile" && kill -0 "$LOCK_PID" && echo ok)"
    lp=$(locker_pid)
    benv "$BIN" lock --sleep >>"$OUT/lock.out" 2>&1
    check "lockout: sleep requests a static locked frame" "$([ $? = 0 ] && echo ok)"
    before=$(sed -n 's/.*says: Too many attempts.*0:\([0-9][0-9]\).*/\1/p' "$logfile" | tail -1)
    dsp 'hl.dsp.dpms({ action = "off" })'
    if [ -n "$lp" ]; then kill -STOP "$lp"; fi
    sleep 2
    if [ -n "$lp" ]; then kill -CONT "$lp"; fi
    dsp 'hl.dsp.dpms({ action = "on" })'
    sleep 0.5
    shot 30-wake
    after=$(sed -n 's/.*says: Too many attempts.*0:\([0-9][0-9]\).*/\1/p' "$logfile" | tail -1)
    check "lockout: wake shows elapsed wall time" \
        "$([[ $before =~ ^[0-9]{2}$ && $after =~ ^[0-9]{2}$ ]] && ((10#$before - 10#$after >= 2)) && echo ok)"
    if [ -n "$lp" ]; then kill -9 "$lp"; fi
    sleep 1.3
    lp2=$(locker_pid)
    check "lockout: replacement locker reads the tally before any input" \
        "$([ -n "$lp2" ] && [ "$lp2" != "$lp" ] && rg -q "bouncer\[$lp2\].*says: Too many attempts" "$logfile" && echo ok)"
    shot 40-restarted
    for _ in {1..100}; do
        rg -q 'says: You can try again now\.' "$logfile" && break
        sleep 0.1
    done
    check "lockout: expiry shows a try-again message" "$(rg -q 'says: You can try again now\.' "$logfile" && echo ok)"
    shot 50-expired
    vin type:hunter2 key:Return
    wait_lock 4
    check "lockout: first correct password after expiry unlocks" "$([ "$RC" = 0 ] && echo ok)"
    finish_shots
    check "lockout: status is visible even on a blank secondary output" \
        "$([ -s "$OUT/11-blank-secondary.png" ] && magick "$OUT/11-blank-secondary.png" -format '%[fx:maxima]' info: | awk '$1 > 0.5 {print "ok"}')"
}

preflight
for sc in "${@:-basic}"; do
    OUT="$OUTROOT/$sc"
    SB="$OUT/home"
    rm -rf "$OUT"; mkdir -p "$OUT/run" "$OUT/state" "$SB/.config" "$SB/.local/share" "$SB/.local/state" "$SB/.cache" "$SB/tmp"
    log "=== $sc"
    unset BOUNCER_TEST_FRAGMENT
    if declare -F "pre_$sc" >/dev/null; then "pre_$sc"; fi
    start_nested
    "sc_$sc"
    copy_log
    stop_nested
    sleep 0.5
done
cat "$OUTROOT"/*/result.txt 2>/dev/null
if [[ " $* " == *" lockout "* ]] && rg -q '^FAIL' "$OUTROOT/lockout/result.txt"; then exit 1; fi
