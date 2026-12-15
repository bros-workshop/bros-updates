#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# zone/test/nested.sh - Zone in a NESTED Hyprland: savers on real outputs, dismissal, the idle pipeline,
# inhibitors (Wayland window rule, D-Bus ScreenSaver on a private bus, Send locked-in), DPMS, suspend stub.
#
#   test/nested.sh [SCENARIO...]     saver glitch burnout plasma nightmarket dismiss watch inhibit dbus lockedin now battery suspend
#                                    (default: all)
# Frames + logs: $OUTROOT/<scenario>/ (default ~/.cache/hyprbro/tmp/zone/nested). The lock is test/testlock
# (refuses any compositor but the nested one). Never touches the live session.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
BIN="${ZONE_BIN:-$ROOT/build/hyprbro-zone}"   # ZONE_BIN: run a scenario against another build (e.g. the live one)
VIN="$ROOT/build/test/vinput"
TLOCK="$ROOT/build/test/testlock"
OUTROOT="${OUTROOT:-$HOME/.cache/hyprbro/tmp/zone/nested}"
mkdir -p "$OUTROOT"
# shellcheck source=lib-nested.sh
. "$ROOT/test/lib-nested.sh"
trap 'stop_nested' EXIT

[ -x "$BIN" ] && [ -x "$VIN" ] && [ -x "$TLOCK" ] || { echo "build first: make all test-tools"; exit 1; }
NESTED_OUTPUTS="ZN1 ZN2"

forbid_pids() { pgrep -x Hyprland | grep -vx "$NPID" | paste -sd, -; }

# the lock command Zone runs at the hand-off: a test lock client, guarded against the live session
make_lockstub() {
    cat >"$OUT/bin/lockstub" <<EOF
#!/bin/sh
echo "\$(date +%s.%N) lock requested" >>"$OUT/lock.calls"
ZONE_TEST_LOCK_ALLOW=1 ZONE_TEST_FORBID_PID="$(forbid_pids)" exec "$TLOCK" >>"$OUT/testlock.out" 2>&1
EOF
    chmod +x "$OUT/bin/lockstub"
}
unlock_test() { pkill -USR1 -f "^$TLOCK" 2>/dev/null; sleep 0.4; }

zenv() { sbenv "$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" ZONE_NO_SYSTEM_BUS=1 BRO_ON_AC="${ON_AC:-1}" ZONE_TEST_ONLY_OUTPUTS="ZN1 ZN2" "$@"; }

begin() { # scenario
    setup_sandbox "$OUTROOT/$1"
    rm -f "$OUT"/*.png "$OUT"/lock.calls "$OUT"/*.log 2>/dev/null
    start_nested "$ROOT/test/nested.lua" ZONE_TEST_FRAGMENT_FILE="$ROOT/test/fragment-test.lua"
    make_lockstub
}
end() { finish_shots; stop_nested; }

status_field() { # retries: a status taken while the watcher is mid-transition is simply asked again
    local out v
    for _ in 1 2 3; do
        out=$(zenv "$BIN" status 2>&1)
        v=$(printf '%s' "$out" | python3 -c "import json,sys; print(json.load(sys.stdin).get('$1'))" 2>/dev/null) && { echo "$v"; return 0; }
        echo "status_field: unparsable: $out" >>"$OUT/status-errors.log"
        sleep 0.1
    done
}
wait_state() { # state timeout_s
    local s
    for _ in $(seq 1 $(( $2 * 10 ))); do
        s=$(status_field state)
        [ "$s" = "$1" ] && return 0
        sleep 0.1
    done
    log "  (state is '$s', wanted '$1')"
    return 1
}

run_saver() { # name duration extra-args... ; runs in background, sets SPID
    # shellcheck disable=SC2086
    zenv ${ZONE_EXTRA:-} "$BIN" saver --saver "$1" --duration "$2" --lock-cmd "${LOCK_CMD:-$OUT/bin/lockstub}" "${@:3}" >>"$OUT/saver.log" 2>&1 &
    SPID=$!
    BG_PIDS+=("$SPID")
}

# ------------------------------------------------------------------------------------------ scenarios
sc_saver() { # one saver end to end: fade in, animate, hand-off still, lock, exit 2
    local name=${1:-starfield} dur=${2:-12}
    begin "saver-$name"
    open_term termA; open_term termB; open_term termC ZN2
    shot 00-desktop
    sleep 0.3
    local t0; t0=$(now_s)
    run_saver "$name" "$dur"
    shots_at a "$t0" 0.4 1.2 2.5 4 7 $(python3 -c "print($dur-3, $dur-1.5, $dur-0.6, $dur+0.4)")
    shot zn2-mid ZN2
    local rc=timeout
    for _ in $(seq 1 120); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    sleep 0.3; shot z-locked
    check "$name: saver exits 2 (locked) after the hand-off" "$([ "$rc" = 2 ] && echo ok || echo "rc=$rc")"
    check "$name: lock command ran once" "$([ "$(wc -l <"$OUT/lock.calls" 2>/dev/null)" = 1 ] && echo ok || echo "calls=$(cat "$OUT/lock.calls" 2>/dev/null | wc -l)")"
    check "$name: no zone layer left" "$(layers_ns | grep -q hyprbro-zone && echo 'layer still mapped' || echo ok)"
    grep -h "GPU\|saver " "$OUT/saver.log" | tail -3
    unlock_test
    end
}

sc_stuck() { # an output that never presents (DPMS off: no frame callbacks) must not hold up the lock
    begin stuck
    local t0; t0=$(now_s)
    ZONE_EXTRA="ZONE_TEST_STALL_OUTPUT=ZN2" run_saver starfield 6
    local rc=timeout
    for _ in $(seq 1 120); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    local dt; dt=$(python3 -c "import time; print(round(time.time()-$t0,1))")
    check "ZN2 stops presenting after its first frame: still hands off and locks (rc 2, ${dt}s for T=6)" "$([ "$rc" = 2 ] && echo ok || echo "rc=$rc")"
    check "lock command ran" "$([ -s "$OUT/lock.calls" ] && echo ok || echo 'never')"
    grep -h "not waiting\|by the clock\|hand-off" "$OUT/saver.log"
    unlock_test
    end
}

sc_preview() { # bro zone preview: the saver in a window (loops), input does not dismiss it
    begin preview
    local sig rc
    for sig in TERM INT; do
        zenv timeout --preserve-status -s "$sig" -k 1s 4s "$BIN" preview plasma --size 800x450 \
            >"$OUT/preview-$sig.log" 2>&1 &
        local p=$!
        BG_PIDS+=("$p")
        for _ in $(seq 1 40); do
            hc clients 2>/dev/null | grep -q "class: hyprbro-zone-preview" && break
            sleep 0.1
        done
        check "preview window maps before SIG$sig" "$(hc clients | grep -q 'class: hyprbro-zone-preview' && echo ok || echo missing)"
        if [ "$sig" = TERM ]; then shot 10-preview; fi
        rc=0
        wait "$p" || rc=$?
        check "preview exits cleanly within a second of SIG$sig" \
            "$([ "$rc" -eq 0 ] && grep -q 'dismissed by signal' "$OUT/preview-$sig.log" && echo ok || echo "status $rc")"
    done
    check "preview never locks" "$([ ! -s "$OUT/lock.calls" ] && echo ok || echo locked)"
    end
}

sc_dismiss() {
    begin dismiss
    open_term termA
    run_saver starfield 30
    sleep 3
    local nmon=2   # ZN1 + ZN2 (ZONE_TEST_ONLY_OUTPUTS keeps it off the nested window's own output)
    check "saver layer mapped on every output ($nmon)" "$([ "$(layers_ns | tr ' ' '\n' | grep -c hyprbro-zone)" = "$nmon" ] && echo ok || echo "$(layers_ns)")"
    shot 10-before
    local t0; t0=$(now_s)
    vin move:0.30,0.40 sleep:30 move:0.36,0.46
    for _ in $(seq 1 30); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.02; done
    local dt; dt=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    local rc=alive; kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    check "pointer motion dismisses (exit 0) in ${dt} ms" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
    check "no lock after a dismissal" "$([ -s "$OUT/lock.calls" ] && echo locked || echo ok)"
    check "layers gone" "$(layers_ns | grep -q hyprbro-zone && echo 'still mapped' || echo ok)"
    shot 20-after
    # a key press dismisses too
    run_saver plasma 30
    sleep 2
    vin key:a
    for _ in $(seq 1 30); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.02; done
    rc=alive; kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    check "a key press dismisses (exit 0)" "$([ "$rc" = 0 ] && echo ok || echo "rc=$rc")"
    end
}

start_watch() { # extra env...
    zenv "$@" "$BIN" watch >>"$OUT/watch.log" 2>&1 &
    WPID=$!
    BG_PIDS+=("$WPID")
    for _ in $(seq 1 30); do [ -S "$OUT/run/zone.sock" ] && break; sleep 0.1; done
}

write_conf() { # idle saver screen_off suspend
    cat >"$SB/.config/hyprbro/zone.toml" <<EOF
[zone]
lock = "${LOCK_CMD:-$OUT/bin/lockstub}"
saver = "starfield"
[ac]
idle = $1
saver = $2
screen_off = $3
suspend = $4
[battery]
idle = $1
saver = 0
screen_off = $3
suspend = $4
EOF
}

sc_watch() { # idle -> saver -> lock -> screens off -> input -> screens on -> unlock
    begin watch
    open_term termA
    write_conf 2 5 2 0
    start_watch
    expect "watcher answers status" wait_state active 3
    expect "idle 2 s -> saver" wait_state saver 5
    sleep 1.5; shot 10-saver
    expect "saver hands off -> locked" wait_state locked 10
    check "lock requested once" "$([ "$(wc -l <"$OUT/lock.calls" 2>/dev/null)" = 1 ] && echo ok || echo no)"
    sleep 2.8
    check "2 s idle while locked -> ZN1 off" "$([ "$(dpms_of ZN1)" = 0 ] && echo ok || echo on)"
    check "-> ZN2 off" "$([ "$(dpms_of ZN2)" = 0 ] && echo ok || echo on)"
    vin move:0.5,0.5 sleep:20 move:0.55,0.55
    sleep 0.5
    check "input -> screens back on" "$([ "$(dpms_of ZN1)" = 1 ] && [ "$(dpms_of ZN2)" = 1 ] && echo ok || echo off)"
    unlock_test
    expect "unlock -> active" wait_state active 3
    zenv "$BIN" status >"$OUT/status.json"
    kill "$WPID"; sleep 0.3
    check "watcher exits on SIGTERM" "$(kill -0 "$WPID" 2>/dev/null && echo alive || echo ok)"
    end
}

sc_ctl() { # the control socket: `bro zone` right after `bro zone reload` (seen live: "isn't running" while it was),
           # a command that arrives in two pieces, clients that hang up before the answer
    begin ctl
    write_conf 300 60 15 0
    start_watch
    local fails=0 i rc rp
    for i in $(seq 1 120); do
        zenv timeout 5 "$BIN" reload >/dev/null 2>&1 &
        rp=$!
        zenv timeout 8 "$BIN" status >/dev/null 2>>"$OUT/ctl.err"; rc=$?
        [ "$rc" = 0 ] || { fails=$((fails + 1)); echo "iteration $i: status rc=$rc" >>"$OUT/ctl.err"; }
        wait "$rp"   # (a bare `wait` would wait for the watcher too: forever)
    done
    check "120 x reload + status at once: status always reaches the watcher" "$([ $fails = 0 ] && echo ok || echo "$fails failed: $(sort "$OUT/ctl.err" | uniq -c | sort -rn | head -3 | tr '\n' ' ')")"
    check "split command (\"status\", 0.3 s, \"\\n\"): full answer" "$(python3 - "$OUT/run/zone.sock" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect(sys.argv[1])
s.sendall(b"status")
time.sleep(0.3)
try:
    s.sendall(b"\n")
    r = b""
    while True:
        d = s.recv(4096)
        if not d:
            break
        r += d
    print("ok" if r.startswith(b"{") else "reply %r" % r[:60])
except OSError as e:
    print("%s: the watcher answered half a command and hung up" % e.__class__.__name__)
PY
)"
    python3 - "$OUT/run/zone.sock" <<'PY'
import socket, sys
for _ in range(20):   # ask, then hang up before the answer
    s = socket.socket(socket.AF_UNIX)
    s.connect(sys.argv[1])
    s.sendall(b"status\n")
    s.close()
PY
    sleep 0.5
    check "watcher survives 20 clients that hang up early" "$(kill -0 "$WPID" 2>/dev/null && zenv timeout 8 "$BIN" status >/dev/null && echo ok || echo "watcher gone: $(tail -2 "$OUT/watch.log" | tr '\n' ' ')")"
    # what `bro zone` says: the summary while it runs, "isn't running" only when it really isn't
    local said; said=$(zenv HYPRBRO_ROOT="$ROOT/.." bash "$ROOT/bin/bro-zone" 2>&1)
    check "bro zone with the watcher up: the summary" "$(grep -q '^zoned: active' <<<"$said" && echo ok || echo "said: $said")"
    pkill -TERM -P "$WPID"; wait "$WPID" 2>/dev/null   # (WPID is the sandbox wrapper; the watcher is its child)
    said=$(zenv HYPRBRO_ROOT="$ROOT/.." bash "$ROOT/bin/bro-zone" 2>&1)
    check "bro zone with no watcher: isn't running" "$(grep -q "isn't running" <<<"$said" && echo ok || echo "said: $said")"
    end
}

sc_inhibit() { # a Wayland idle inhibitor (window rule idle_inhibit = always) holds everything
    begin inhibit
    write_conf 2 5 2 0
    open_term zone-inhibitor
    start_watch
    sleep 4.5
    check "inhibitor window: no saver after 4.5 s (idle = 2 s)" "$([ "$(status_field state)" = active ] && echo ok || echo "$(status_field state)")"
    dsp 'hl.dsp.window.close({ window = "class:^zone-inhibitor$" })'
    # Hyprland 0.57 quirk: a closed window that inhibited through a window RULE keeps inhibiting until the
    # next recheck (focus change, map, fullscreen). Real protocol inhibitors (mpv, browsers) are re-checked.
    sleep 0.3; open_term other
    expect "inhibitor gone -> countdown restarts -> saver" wait_state saver 5
    zenv "$BIN" dismiss >/dev/null
    expect "dismiss request -> active" wait_state active 3
    # bro zone inhibit (user toggle)
    zenv "$BIN" inhibit on >>"$OUT/ctl.log" 2>&1
    sleep 3
    check "bro zone inhibit on: held" "$([ "$(status_field state)" = idle-blocked ] && echo ok || echo "$(status_field state)")"
    zenv "$BIN" inhibit off >/dev/null
    expect "inhibit off while idle -> saver" wait_state saver 4
    end
}

sc_dbus() { # org.freedesktop.ScreenSaver inhibit on a private session bus (Noctalia's role played by a fake)
    begin dbus
    write_conf 2 5 2 0
    dbus-daemon --session --nofork --print-address=3 --address="unix:path=$OUT/run/bus" 3>"$OUT/bus.addr" >/dev/null 2>&1 &
    BG_PIDS+=($!)
    for _ in $(seq 1 30); do [ -S "$OUT/run/bus" ] && break; sleep 0.1; done
    TEST_BUS="unix:path=$OUT/run/bus"
    # every D-Bus process runs through sbenv: DBUS_SESSION_BUS_ADDRESS = the private bus, never the real one
    sbenv "$NSOCK" python3 -I "$ROOT/test/fake_screensaver.py" serve >"$OUT/fake.log" 2>&1 &
    BG_PIDS+=($!)
    sleep 0.5
    start_watch ZONE_MONITOR_BUS="$TEST_BUS"
    check "fake ScreenSaver is on the PRIVATE bus" "$(grep -q 'cookie 1337' "$OUT/client.log" 2>/dev/null && echo 'real bus!' || echo ok)"
    sbenv "$NSOCK" python3 -I "$ROOT/test/fake_screensaver.py" client "$OUT/run/inhibit.go" >"$OUT/client.log" 2>&1 &
    local cpid=$!
    BG_PIDS+=("$cpid")
    sleep 4
    check "D-Bus ScreenSaver inhibit holds the saver" "$([ "$(status_field state)" = idle-blocked ] && echo ok || echo "$(status_field state)")"
    zenv "$BIN" status >"$OUT/status-inhibited.json"
    touch "$OUT/run/inhibit.go"     # the client calls UnInhibit and stays connected
    expect "UnInhibit -> countdown restarts -> saver" wait_state saver 5
    zenv "$BIN" dismiss >/dev/null; wait_state active 3 >/dev/null
    rm -f "$OUT/run/inhibit.go"
    sbenv "$NSOCK" python3 -I "$ROOT/test/fake_screensaver.py" client "$OUT/run/never" >>"$OUT/client.log" 2>&1 &
    local c2=$!
    sleep 1.0
    kill "$c2"; sleep 1.0
    check "a client that leaves the bus drops its inhibit" "$(zenv "$BIN" status | grep -q '"dbus":0' && echo ok || echo held)"
    grep -E "ScreenSaver|inhibit" "$OUT/watch.log" | tail -6
    TEST_BUS=""
    end
}

sc_lockedin() {
    begin lockedin
    write_conf 2 5 2 0
    printf '{"level":"locked-in","components":{"zone":"locked-in"},"inputs":{"on_ac":true}}\n' >"$SB/.local/state/hyprbro/send.json"
    start_watch
    sleep 3.5
    check "Send locked-in: no saver (held)" "$([ "$(status_field state)" = idle-blocked ] && echo ok || echo "$(status_field state)")"
    printf '{"level":"full-send","components":{"zone":"full-send"},"inputs":{"on_ac":true}}\n' >"$SB/.local/state/hyprbro/send.json"
    zenv "$BIN" reload >/dev/null     # what zone/hooks/send does on a level change
    expect "back to full-send -> saver after the idle time" wait_state saver 4
    end
}

sc_now() {
    begin now
    write_conf 300 6 2 0
    start_watch
    zenv "$BIN" now >/dev/null
    expect "bro zone now -> saver at once" wait_state saver 2
    sleep 1; shot 10-now
    expect "now: hands off to the lock" wait_state locked 10
    unlock_test
    end
}

sc_battery() {
    begin battery
    write_conf 2 5 2 0
    ON_AC=0 start_watch
    expect "battery: idle -> straight to the lock (no saver)" wait_state locked 5
    check "no saver ran" "$(zenv "$BIN" status | grep -q '"savers":0' && echo ok || echo ran)"
    unlock_test
    end
}

sc_suspend() {
    begin suspend
    write_conf 300 5 2 3
    start_watch ZONE_SUSPEND_CMD="touch $OUT/suspend.called"
    sleep 4.5
    check "suspend stage: stub called after 3 s" "$([ -f "$OUT/suspend.called" ] && echo ok || echo 'not called')"
    check "locked before suspend" "$([ -s "$OUT/lock.calls" ] && echo ok || echo 'no lock')"
    unlock_test
    end
}

# ------------------------------------------------------------------------------------------ with the REAL locker
# Bouncer's TEST build (password hunter2; refuses every compositor but the nested one), built from a snapshot of
# the repo's committed bouncer/ into the cache (zone never builds inside bouncer/). `bro lock -d` stand-in.
BSNAP="${BOUNCER_SNAP:-$HOME/.cache/hyprbro/tmp/zone/bouncer-snap/bouncer/build/bouncer-test}"
make_bouncer_lock() {
    cat >"$OUT/bin/bro-lock-test" <<EOF
#!/bin/sh
echo "\$(date +%s.%N) bro lock -d" >>"$OUT/lock.calls"
exec env BOUNCER_TEST_ALLOW=1 BOUNCER_TEST_FORBID_PID="$(forbid_pids)" BOUNCER_RUNTIME_DIR="$OUT/brun" BOUNCER_DEBUG=1 \
    BOUNCER_MAIN_OUTPUT=ZN1 HYPRBRO_DECK="$OUT/none.json" "$BSNAP" lock -d >>"$OUT/bouncer.log" 2>&1
EOF
    chmod +x "$OUT/bin/bro-lock-test"
    mkdir -p "$OUT/brun"
    LOCK_CMD="$OUT/bin/bro-lock-test"
}
bstatus() { sbenv "$NSOCK" BOUNCER_TEST_ALLOW=1 BOUNCER_RUNTIME_DIR="$OUT/brun" "$BSNAP" status 2>/dev/null | head -n1; }
bunlock() { # type the test password like a person would
    vin type:hunter2 sleep:80 key:Return
    for _ in $(seq 1 60); do [ "$(bstatus)" = locked ] || return 0; sleep 0.1; done
    return 1
}
wait_bstatus() { for _ in $(seq 1 $(( $2 * 10 ))); do [ "$(bstatus)" = "$1" ] && return 0; sleep 0.1; done; return 1; }

sc_bouncer() { # saver -> `bro lock -d` -> Bouncer's CRT collapse of the ring still -> password -> unlocked
    [ -x "$BSNAP" ] || { log "no Bouncer test snapshot at $BSNAP: skipped"; return 0; }
    begin bouncer
    make_bouncer_lock
    open_term termA
    local t0; t0=$(now_s)
    run_saver starfield 6
    shots_at h "$t0" 5.5 6.25 6.45 6.65 6.9 7.3 8.2
    local rc=timeout
    for _ in $(seq 1 100); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    check "saver -> bro lock -d (Bouncer test build): saver exits 2 once Bouncer holds the lock" "$([ "$rc" = 2 ] && echo ok || echo "rc=$rc")"
    expect "Bouncer reports locked" wait_bstatus locked 3
    check "no zone layer under the lock" "$(layers_ns | grep -q hyprbro-zone && echo mapped || echo ok)"
    sleep 1.0; shot l-lockscreen
    expect "password unlocks (Bouncer)" bunlock
    sleep 0.8; shot u-unlocked
    check "after unlock: the desktop, no saver left" "$(layers_ns | grep -q hyprbro-zone && echo 'saver still there' || echo ok)"
    grep -h "hand-off\|locked " "$OUT/saver.log"
    end
}

sc_bouncer_stall() { # an output that never presents + the real locker: still locks on the clock
    [ -x "$BSNAP" ] || return 0
    begin bouncer-stall
    make_bouncer_lock
    ZONE_EXTRA="ZONE_TEST_STALL_OUTPUT=ZN2" run_saver starfield 5
    local rc=timeout
    for _ in $(seq 1 100); do kill -0 "$SPID" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$SPID" 2>/dev/null || { wait "$SPID"; rc=$?; }
    check "stalled ZN2 + Bouncer: still locked (rc 2)" "$([ "$rc" = 2 ] && echo ok || echo "rc=$rc")"
    expect "Bouncer reports locked" wait_bstatus locked 3
    expect "password unlocks" bunlock
    grep -h "not waiting\|hand-off" "$OUT/saver.log"
    end
}

sc_bouncer_battery() { # battery profile: idle -> straight to Bouncer, no saver; screens off; input; unlock
    [ -x "$BSNAP" ] || return 0
    begin bouncer-battery
    make_bouncer_lock
    write_conf 2 5 2 0
    ON_AC=0 start_watch
    expect "battery: idle 2 s -> Bouncer locked (no saver)" wait_bstatus locked 6
    expect "watcher saw the lock (lock-notify)" wait_state locked 3
    check "no saver ran" "$(zenv "$BIN" status | grep -q '"savers":0' && echo ok || echo ran)"
    sleep 2.8
    check "2 s idle while locked -> screens off" "$([ "$(dpms_of ZN1)" = 0 ] && echo ok || echo on)"
    vin move:0.5,0.5 sleep:20 move:0.55,0.55; sleep 0.5
    check "input -> screens on" "$([ "$(dpms_of ZN1)" = 1 ] && echo ok || echo off)"
    expect "password unlocks" bunlock
    expect "watcher back to active" wait_state active 3
    end
}

sc_lift() { # zone/hooks/lift + peaceout/hooks/lift driven the way Lift drives them (list/start/stop/restore)
    begin lift
    open_term termA
    local LS="$OUT/liftstate" R
    mkdir -p "$LS"
    lenv() { sbenv "$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_ROOT="$ROOT/.." HYPRBRO_LIB="$OUT/nolib" \
        LIFT_TARGET=nested LIFT_MONITOR=ZN1 LIFT_LEVEL=full-send LIFT_STATE_DIR="$LS" "$@"; }
    R="$ROOT/../zone/hooks/lift"
    check "zone lift list: 4 scenarios (valid JSON)" "$(lenv "$R" list | python3 -c 'import json,sys; d=json.load(sys.stdin); print("ok" if d["lift"]==1 and len(d["scenarios"])==4 else d)')"
    lenv "$R" start zone.burnout baseline; sleep 1.5
    hc layers -j | python3 -c "
import json,sys
for m,v in json.load(sys.stdin).items():
    for lv in v['levels'].values():
        for l in lv:
            if 'zone' in l['namespace']: print('  layer', l['namespace'], 'on', m, l['w'], 'x', l['h'])"
    check "baseline: one overlay on ZN1 only (blank)" "$([ "$(layers_ns | tr ' ' '\n' | grep -c '^hyprbro-zone$')" = 1 ] && echo ok || echo "$(layers_ns)")"
    shot 10-baseline; finish_shots   # grim runs in the background: let it land before the overlay goes
    lenv "$R" stop zone.burnout
    check "stop: overlay gone" "$(layers_ns | grep -q hyprbro-zone && echo mapped || echo ok)"
    lenv "$R" start zone.burnout effect; sleep 2.0; shot 20-effect; finish_shots
    check "effect: saver running mid-burn on ZN1" "$(layers_ns | grep -q hyprbro-zone && grep -q 'saver burnout' "$LS/zone.saver.log" && echo ok || echo missing)"
    lenv "$R" restore
    check "restore: nothing left" "$(layers_ns | grep -q hyprbro-zone && echo mapped || echo ok)"
    check "never locked (no lock call)" "$([ -s "$OUT/lock.calls" ] && echo locked || echo ok)"
    R="$ROOT/../peaceout/hooks/lift"
    check "peaceout lift list (valid JSON)" "$(lenv "$R" list | python3 -c 'import json,sys; d=json.load(sys.stdin); print("ok" if d["scenarios"][0]["kind"]=="event" else d)')"
    lenv "$R" start peaceout.menu effect; sleep 7.2
    lenv "$R" stop peaceout.menu; sleep 0.4
    local nev nopen; nev=$(wc -l <"$LS/peaceout.menu.events" 2>/dev/null || echo 0); nopen=$(grep -c "first frame" "$LS/peaceout.log" 2>/dev/null || echo 0)
    check "peaceout.menu effect: >= 2 events, menu opened each time ($nev events, $nopen opens)" "$([ "$nev" -ge 2 ] && [ "$nopen" -ge 2 ] && echo ok || echo no)"
    check "stop: no menu left" "$(layers_ns | grep -q hyprbro-peace && echo mapped || echo ok)"
    check "the menu never acted (test mode)" "$(grep -q 'refusing the real\|test stub' "$LS/peaceout.log" && echo acted || echo ok)"
    # peaceout.hover (continuous): effect = the dial swept by the internal pointer, baseline = the menu idle (20 fps)
    check "peaceout lift list: hover scenario (continuous)" "$(lenv "$R" list | python3 -c 'import json,sys; d={s["id"]:s for s in json.load(sys.stdin)["scenarios"]}; print("ok" if d.get("peaceout.hover",{}).get("kind")=="continuous" else d)')"
    : >"$LS/peaceout.log"
    lenv "$R" start peaceout.hover effect; sleep 3.5; shot 30-hover-effect; finish_shots
    check "hover effect: menu up on ZN1" "$(layers_ns | grep -q hyprbro-peace && echo ok || echo missing)"
    lenv "$R" stop peaceout.hover; sleep 0.6
    check "hover stop: no menu left" "$(layers_ns | grep -q hyprbro-peace && echo mapped || echo ok)"
    lenv "$R" start peaceout.hover baseline; sleep 3.5; shot 31-hover-baseline; finish_shots
    lenv "$R" restore; sleep 0.6
    check "hover restore: no menu left" "$(layers_ns | grep -q hyprbro-peace && echo mapped || echo ok)"
    grep -h "menu: .* frames" "$LS/peaceout.log"
    check "hover effect animates at full rate, baseline breathes at 20 fps" "$(grep -h 'menu: .* frames' "$LS/peaceout.log" | python3 -c "
import re,sys
r=[tuple(float(x) for x in m) for m in re.findall(r'menu: (\d+) frames in ([\d.]+) s \((\d+) idle', sys.stdin.read())]
if len(r)!=2: print('runs?', r); raise SystemExit
(ef,et,ei),(bf,bt,bi)=r
efps,bfps=ef/et,bf/bt
print('ok' if efps>35 and bfps<efps*0.7 and bi>20 and ei<bi else 'effect %.0f fps (%d idle), baseline %.0f fps (%d idle)'%(efps,ei,bfps,bi))")"
    check "hover: the menu never acted" "$(grep -q 'refusing the real\|test stub' "$LS/peaceout.log" && echo acted || echo ok)"
    finish_shots
    check "effect frame is the burn, baseline is blank" "$(python3 -c "
from PIL import Image; import numpy as np
b=np.asarray(Image.open('$OUT/10-baseline.png').convert('L')).astype(float); e=np.asarray(Image.open('$OUT/20-effect.png').convert('L')).astype(float)
flat=(abs(b-np.median(b))<6).mean()   # the blank overlay is one color (bar the nested instance's own warning banner)
print('ok' if flat>0.9 and e.std()>2*b.std() else 'baseline flat %.0f%% std %.1f, effect std %.1f'%(flat*100,b.std(),e.std()))")"
    end
}

ALL="saver stuck preview dismiss watch ctl inhibit dbus lockedin now battery suspend bouncer bouncer_stall bouncer_battery lift"
for s in ${*:-$ALL}; do
    case "$s" in
        saver) sc_saver starfield 12 ;;
        plasma | glitch | burnout | starfield | nightmarket) sc_saver "$s" 14 ;;
        *) "sc_$s" ;;
    esac
done
cat "$OUTROOT"/*/result.txt 2>/dev/null | sort | uniq -c | sort -rn | head -60
grep -h "^FAIL" "$OUTROOT"/*/result.txt 2>/dev/null && exit 1
exit 0
