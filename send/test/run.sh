#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Send tests: unit tests + CLI + bro-sendd against FAKE event sources (fake sysfs, fake uevent socket,
# fake Hyprland IPC in a fake XDG_RUNTIME_DIR, no D-Bus). Sandbox HOME; never touches the live session.
#   send/test/run.sh            all
#   send/test/run.sh unit|cli|install|edit|daemon|walls|thermal|idle
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
send="$(dirname "$here")"
repo="$(dirname "$send")"
export TMPDIR="${TMPDIR_SEND:-$HOME/.cache/hyprbro/tmp/send}"
mkdir -p "$TMPDIR"
W="$(mktemp -d "$TMPDIR/run.XXXXXX")"
pass=0 fail=0 PIDS=()
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
check() { local d="$1"; shift; if "$@"; then ok "$d"; else no "$d"; fi; }
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done; wait 2>/dev/null; }
trap cleanup EXIT

# --- sandbox: fake HOME, fake runtime dir, a test HYPRBRO_ROOT with only core + longboard + send + a probe
# sandbox: HOME and all four XDG dirs together (a split env once wrote the live ~/.config)
# Keep the fake Hyprland and uevent sockets under the guard's short
# runtime directory. The scratch path can exceed AF_UNIX's 107 bytes.
export HOME="$W/home" XDG_RUNTIME_DIR="$HYPRBRO_TEST_RUNTIME/send" XDG_CONFIG_HOME="$W/home/.config" XDG_DATA_HOME="$W/home/.local/share" \
       XDG_STATE_HOME="$W/home/.local/state" XDG_CACHE_HOME="$W/home/.cache"
mkdir -p "$HOME" "$XDG_RUNTIME_DIR/hypr" "$W/root/probe/hooks"
chmod 700 "$XDG_RUNTIME_DIR"
unset HYPRBRO_CONFIG HYPRBRO_STATE HYPRBRO_DECK HYPRBRO_SEND HYPRBRO_HYPR HYPRBRO_LIB HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS
export HYPRBRO_NO_LIVE=1 HYPRBRO_SEND_DBUS=0 HYPRBRO_NO_SYSTEMCTL=1 HYPRBRO_TEST=1
for c in core longboard send; do ln -s "$repo/$c" "$W/root/$c"; done
echo '{"name":"probe","order":50}' >"$W/root/probe/component.json"
cat >"$W/root/probe/hooks/send" <<EOF
#!/bin/sh
echo "\$1 \$HYPRBRO_SEND" >>"$W/probe.log"
[ ! -e "$W/fail-probe" ] || exit 23
[ ! -e "$W/fail-chill" ] || [ "\$1" != chill ] || exit 24
EOF
chmod +x "$W/root/probe/hooks/send"
export HYPRBRO_ROOT="$W/root"
# runtime hooks only run for registered components (core's registry; send asks bro_hook_targets)
mkdir -p "$HOME/.local/state/hyprbro/installed"
for c in core longboard send probe; do echo "time=test" >"$HOME/.local/state/hyprbro/installed/$c"; done
BS="$W/root/send/bin/bro-send"
st() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$HOME/.local/state/hyprbro/send.json" "$1" 2>/dev/null; }
desktop_power() {
    python3 -c 'import json, sys
data = json.load(open(sys.argv[1]))
assert set(data) == {"on_ac", "level", "mode", "game", "power_saver"}
assert data["on_ac"] is (sys.argv[2] == "connected")
assert data["power_saver"] is (sys.argv[3] == "saver")
' "$HOME/.local/state/hyprbro/send-desktop.json" "$1" "${2:-normal}"
}
wait_level() { # LEVEL TIMEOUT_S
    local i
    for i in $(seq 1 "$(python3 -c "print(int($2*20))")"); do [ "$(st level)" = "$1" ] && return 0; sleep 0.05; done
    return 1
}

t_unit() {
    echo "== unit"
    if python3 -I "$here/test_unit.py" >"$W/unit.log" 2>&1; then ok "unit tests ($(grep -o 'Ran [0-9]* tests' "$W/unit.log"))"
    else no "unit tests"; tail -30 "$W/unit.log"; fi
}

t_cli() {
    echo "== cli"
    rm -f "$W/probe.log"
    "$BS" chill >/dev/null 2>&1
    check "pin chill writes state" [ "$(cat "$HOME/.local/state/hyprbro/send")" = chill ]
    check "pin file" [ "$(cat "$HOME/.local/state/hyprbro/send.pin")" = chill ]
    if "$BS" hold locked-in 1 >/dev/null 2>&1; then no "timer without a watcher"; else ok "no timer without a watcher"; fi
    check "failed timer keeps the pin" [ "$(st level)" = chill ]
    check "probe hook got chill" grep -q '^chill chill$' "$W/probe.log"
    check "send fragment written: chill = deck blur at 3 passes (5x3)" grep -q '"decoration.blur.passes", 3' "$HOME/.config/hypr/hyprbro/80-send.lua"
    check "chill keeps the deck's blur size, glow range, motion blur" bash -c "grep -q '\"decoration.blur.size\", 5' '$HOME/.config/hypr/hyprbro/80-send.lua' && grep -q '\"decoration.glow.range\", 14' '$HOME/.config/hypr/hyprbro/80-send.lua' && grep -q '\"decoration.motion_blur.enabled\", true' '$HOME/.config/hypr/hyprbro/80-send.lua'"
    local rl0; rl0=$(wc -l <"$HOME/.local/state/hyprbro/reload.log" 2>/dev/null || echo 0)
    "$BS" locked-in >/dev/null 2>&1
    check "locked-in fragment" grep -q '"animations.enabled", false' "$HOME/.config/hypr/hyprbro/80-send.lua"
    check "one level change = one batch entry (one reload or one eval round)" \
        bash -c "[ \$(wc -l <'$HOME/.local/state/hyprbro/reload.log') -eq $((rl0 + 1)) ]"
    mkdir -p "$HOME/.config/hyprbro"
    printf '[locked-in]\nkeep = ["probe"]\n[chill]\nkeep = ["probe"]\n' >"$HOME/.config/hyprbro/send.toml"
    "$BS" locked-in --force >/dev/null 2>&1
    check "keep list: probe stays full-send while locked-in" [ "$(tail -n1 "$W/probe.log")" = "full-send locked-in" ]
    check "level-for probe" [ "$("$BS" level-for probe)" = full-send ]
    check "level-for send" [ "$("$BS" level-for send)" = locked-in ]
    rm -f "$HOME/.config/hyprbro/send.toml"
    n=$(wc -l <"$W/probe.log")
    "$BS" locked-in >/dev/null 2>&1
    "$BS" locked-in >/dev/null 2>&1
    check "same level again runs no hooks (idempotent)" [ "$(wc -l <"$W/probe.log")" -le $((n + 1)) ]
    printf '[chill]\nkeep = 5\n[auto]\non_ac = "warp"\n' >"$HOME/.config/hyprbro/send.toml"
    check "config --check flags problems" bash -c "! '$BS' config --check >/dev/null 2>&1"
    rm -f "$HOME/.config/hyprbro/send.toml"
    check "config --check ok without file" "$BS" config --check
    mkdir -p "$W/sysfs/ADP0" "$W/sysfs/BAT0"
    echo Mains >"$W/sysfs/ADP0/type"; echo 0 >"$W/sysfs/ADP0/online"; echo Battery >"$W/sysfs/BAT0/type"; echo Discharging >"$W/sysfs/BAT0/status"
    HYPRBRO_SEND_SYSFS="$W/sysfs" "$BS" predict >"$W/prediction.json"
    check "predict explains Auto with a pin in place" python3 -c         'import json,sys; assert json.load(open(sys.argv[1])) == {"level":"chill","reasons":["on battery"]}' "$W/prediction.json"
    check "predict leaves the pin and active level in place"         [ "$(cat "$HOME/.local/state/hyprbro/send.pin")/$(st level)" = "locked-in/locked-in" ]
    HYPRBRO_SEND_SYSFS="$W/sysfs" "$BS" auto >/dev/null 2>&1
    check "auto without daemon decides once (battery -> chill)" [ "$(st level)" = chill ]
    check "auto removed the pin" [ ! -e "$HOME/.local/state/hyprbro/send.pin" ]
    HYPRBRO_SEND_SYSFS="$W/sysfs" "$BS" why >"$W/why.txt" 2>&1
    check "why explains battery" grep -q "because   on battery" "$W/why.txt"
    check "status prints level" bash -c "'$BS' status | grep -q chill"
    # bail: state recorded, hooks not run
    mkdir -p "$HOME/.local/state/hyprbro"; touch "$HOME/.local/state/hyprbro/bailed"
    n=$(wc -l <"$W/probe.log")
    "$BS" full-send >/dev/null 2>&1
    check "bailed: level recorded" [ "$(st level)" = full-send ]
    check "pinned full-send on battery allows small desktop animations" desktop_power disconnected
    check "bailed: no hooks run" [ "$(wc -l <"$W/probe.log")" -eq "$n" ]
    rm -f "$HOME/.local/state/hyprbro/bailed"
    "$BS" auto >/dev/null 2>&1
}

t_install() {
    echo "== installer reconciliation"
    local sd="$HOME/.local/state/hyprbro" config="$HOME/.config/hyprbro/send.toml"
    local fragment="$HOME/.config/hypr/hyprbro/80-send.lua" reconcile="$send/libexec/reconcile"
    local logs="$W/reconcile.log" rc n
    mkdir -p "$HOME/.config/hyprbro" "$W/sysfs/ADP0" "$W/sysfs/BAT0"
    mkdir -p "$W/systemd-spy"
    cat >"$W/systemd-spy/systemctl" <<'EOF'
#!/bin/sh
echo "$*" >>"$HOME/systemctl.log"
case "$2" in
    is-enabled|is-active) test -f "$HOME/activated";;
    enable) touch "$HOME/activated";;
esac
EOF
    chmod +x "$W/systemd-spy/systemctl"
    echo Mains >"$W/sysfs/ADP0/type"; echo Battery >"$W/sysfs/BAT0/type"; set_ac 0
    local -x HYPRBRO_SEND_SYSFS="$W/sysfs"
    "$BS" locked-in >/dev/null 2>&1
    printf '[locked-in]\nkeep = ["send", "probe"]\n' >"$config"
    rm -f "$sd/installed/send" "$fragment"
    cp "$sd/send.json" "$W/policy.before"
    check "adopt installs the unit" env HYPRBRO_ADOPT=1 HYPRBRO_NO_SYSTEMCTL=0 PATH="$W/systemd-spy:$PATH" "$send/hooks/install"
    check "adopt preserves saved decision" cmp -s "$sd/send.json" "$W/policy.before"
    check "adopt preserves pin" grep -qx locked-in "$sd/send.pin"
    check "adopt leaves existing look in place" [ ! -e "$fragment" ]
    check "adopt leaves service activation for this and future logins unchanged" \
        [ "$(cat "$HOME/systemctl.log")" = "--user daemon-reload" ]
    check "unit available for opt-in" test -f "$HOME/.config/systemd/user/hyprbro-sendd.service"
    touch "$W/fail-probe"
    rc=0; "$send/hooks/install" >"$logs" 2>&1 || rc=$?
    check "install reports component failure" [ "$rc" -ne 0 ]
    check "failure names the component and its exit status" grep -Fq 'probe (exit 23)' "$logs"
    check "install retains pin" grep -qx locked-in "$sd/send.pin"
    check "install uses actual battery state under pin" [ "$(st power_level)" = chill ]
    check "pre-registration Send fragment honors keep" grep -q '"decoration.blur.passes", 3' "$fragment"
    rm "$W/fail-probe"
    check "retry succeeds at the same level" env HYPRBRO_NO_SYSTEMCTL=0 PATH="$W/systemd-spy:$PATH" "$send/hooks/install"
    check "normal install enables Send for graphical logins and starts it" grep -qx -- '--user enable --now hyprbro-sendd.service' "$HOME/systemctl.log"
    check "retry sends probe its effective level" [ "$(tail -n1 "$W/probe.log")" = "chill locked-in" ]
    check "retry clears hook failures" [ "$(st hook_failures)" = '[]' ]
    cp "$sd/send.json" "$W/policy.before"
    : >"$HOME/systemctl.log"
    check "repeat install succeeds" env HYPRBRO_NO_SYSTEMCTL=0 PATH="$W/systemd-spy:$PATH" "$send/hooks/install"
    check "repeat preserves decision metadata" cmp -s "$sd/send.json" "$W/policy.before"
    check "repeat only queries the service" bash -c '! grep -vE " is-(active|enabled) " "$HOME/systemctl.log" | grep -q .'
    echo time=test >"$sd/installed/send"
    n=$(wc -l <"$W/probe.log")
    printf '[locked-in]\nkeep = ["send"]\n' >"$config"
    check "partial reconciliation succeeds" env HYPRBRO_ONLY=send "$reconcile"
    check "partial reconciliation retains other component levels" \
        python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["components"]["probe"] == "chill"' "$sd/send.json"
    check "partial reconciliation limits hooks to selection" [ "$(wc -l <"$W/probe.log")" -eq "$n" ]
    check "unrestricted apply picks up the deferred probe change" "$BS" locked-in
    check "probe received the newly configured level" [ "$(tail -n1 "$W/probe.log")" = "locked-in locked-in" ]
    "$BS" auto >/dev/null 2>&1
    set_ac 1
    check "automatic reconciliation succeeds" "$reconcile"
    check "automatic mode re-evaluates power" [ "$(st level)" = full-send ]
    check "automatic mode has no pin" [ ! -e "$sd/send.pin" ]
    printf '{"inputs":{"on_ac":false,"games":[]}}' >"$W/power.json"
    check "dry run uses power inputs captured before isolation" env HYPRBRO_IN_JAIL=1 HYPRBRO_DRY_SEND_INPUTS="$W/power.json" "$reconcile"
    check "captured battery policy wins over fixture AC" [ "$(st level)" = chill ]
    set_ac 0
    rm -f "$config"
}

t_edit() {
    echo "== edit (bro send set / unset / get / keep / unkeep / thermal)"
    local T="$HOME/.config/hyprbro/send.toml" F="$HOME/.config/hypr/hyprbro/80-send.lua"
    mkdir -p "$HOME/.config/hyprbro"
    printf '# my send settings\n[timing]\nmin_dwell_s = 3.0   # my dwell\n' >"$T"
    "$BS" set thermal.hot_c 85 >"$W/set.txt" 2>&1
    check "set writes the key in its section" grep -qx 'hot_c = 85' "$T"
    check "set keeps the user's comments" bash -c "grep -qx '# my send settings' '$T' && grep -qx 'min_dwell_s = 3.0   # my dwell' '$T'"
    check "get reads it back" [ "$("$BS" get thermal.hot_c)" = 85 ]
    check "set says what changed" grep -q 'thermal.hot_c = 85   (was 90.0)' "$W/set.txt"
    cp "$T" "$W/before.toml"
    check "set refuses a bad level (exit 2)" bash -c "'$BS' set auto.on_battery warp >/dev/null 2>&1; [ \$? = 2 ]"
    check "set refuses a non-boolean switch" bash -c "! '$BS' set thermal.enabled maybe >/dev/null 2>&1"
    check "set refuses an unknown key" bash -c "! '$BS' set auto.on_moon chill >/dev/null 2>&1"
    check "set refuses cool >= hot (validator)" bash -c "! '$BS' set thermal.cool_c 95 >/dev/null 2>&1"
    check "a refused edit leaves send.toml byte-identical" cmp -s "$T" "$W/before.toml"
    "$BS" thermal on --hot 88 --cool 70 --hold 45 >"$W/th.txt" 2>&1
    check "thermal on --hot/--cool/--hold" bash -c "grep -qx 'enabled = true' '$T' && grep -qx 'hot_c = 88.0' '$T' && grep -qx 'cool_c = 70.0' '$T' && grep -qx 'hold_s = 45.0' '$T'"
    check "thermal shows the rule" grep -q 'thermal rule: on' "$W/th.txt"
    "$BS" thermal off >/dev/null 2>&1
    check "thermal off" grep -qx 'enabled = false' "$T"
    check "config --check still ok after edits" "$BS" config --check
    # keep lists take effect right away (no daemon: the pin is re-applied with the new lists)
    "$BS" chill >/dev/null 2>&1
    "$BS" keep probe >"$W/keep.txt" 2>&1
    check "keep probe: chill.keep in send.toml" grep -qx 'keep = \["probe"\]' "$T"
    check "keep probe: probe back at full-send while chill" [ "$(tail -n1 "$W/probe.log")" = "full-send chill" ]
    check "keep refuses an unknown component" bash -c "! '$BS' keep warpdrive >/dev/null 2>&1"
    "$BS" keep probe --in locked-in >/dev/null 2>&1
    check "keep --in locked-in" bash -c "python3 -c 'import tomllib,sys; d=tomllib.load(open(sys.argv[1],\"rb\")); sys.exit(d[\"locked-in\"][\"keep\"] != [\"probe\"])' '$T'"
    "$BS" unkeep probe >/dev/null 2>&1
    check "unkeep probe: probe chills again" [ "$(tail -n1 "$W/probe.log")" = "chill chill" ]
    # [<level>.hypr] knobs re-apply Send's own fragment at once
    "$BS" set chill.hypr.blur_passes 2 >/dev/null 2>&1
    check "set chill.hypr.blur_passes 2 rewrites 80-send.lua" grep -q '"decoration.blur.passes", 2' "$F"
    check "get chill.hypr.blur_passes = effective value" [ "$("$BS" get chill.hypr.blur_passes)" = 2 ]
    check "set refuses an out-of-range knob" bash -c "! '$BS' set chill.hypr.blur_passes 99 >/dev/null 2>&1"
    "$BS" unset chill.hypr.blur_passes >/dev/null 2>&1
    check "unset: back to chill's 3 passes" grep -q '"decoration.blur.passes", 3' "$F"
    check "get after unset = chill's own value" [ "$("$BS" get chill.hypr.blur_passes)" = 3 ]
    # why: what chill changed vs full-send, with the measured reason
    "$BS" why >"$W/why-chill.txt" 2>&1
    check "why: chill changes on the deck" grep -q 'chill changes on' "$W/why-chill.txt"
    check "why: blur 5x4 -> 5x3 with widths" grep -q 'blur size×passes  5×4 → 5×3 (σ 43 → 21 px)' "$W/why-chill.txt"
    check "why: measured saving cited" grep -q 'window drag −74' "$W/why-chill.txt"
    check "why: kept knobs listed" grep -q 'kept as the deck has them: blur size, glow + range, shadow, motion blur, wobble' "$W/why-chill.txt"
    check "status: one-line look" bash -c "'$BS' status | grep -q 'look:   blur 5×3 · special blur off · animations trimmed'"
    # lists, multi-line arrays, auto levels
    printf '[games]\nclasses = [\n  "^a$",\n  "^b$",\n]\n' >>"$T"
    "$BS" set games.workspaces gaming >/dev/null 2>&1
    "$BS" set games.classes '["^x$"]' >/dev/null 2>&1
    check "lists: a word becomes a list; a multi-line array is replaced whole" \
        bash -c "python3 -c 'import tomllib,sys; g=tomllib.load(open(sys.argv[1],\"rb\"))[\"games\"]; sys.exit(not (g[\"workspaces\"] == [\"gaming\"] and g[\"classes\"] == [\"^x$\"]))' '$T'"
    "$BS" auto >/dev/null 2>&1
    HYPRBRO_SEND_SYSFS="$W/sysfs" "$BS" set auto.on_battery full-send >/dev/null 2>&1
    check "set auto.on_battery full-send: decided again (on battery -> full-send)" [ "$(st level)" = full-send ]
    HYPRBRO_SEND_SYSFS="$W/sysfs" "$BS" unset auto.on_battery >/dev/null 2>&1
    check "unset auto.on_battery: back to chill" [ "$(st level)" = chill ]
    rm -f "$T"
    "$BS" auto >/dev/null 2>&1
}

start_daemon() {
    SIG="fake_$$_$RANDOM"
    echo '[]' >"$W/clients.json"
    rm -f "$W/ctl"; mkfifo "$W/ctl"
    python3 -I "$here/fakehypr.py" "$XDG_RUNTIME_DIR" "$SIG" "$W/clients.json" "$W/ctl" >"$W/fake.log" 2>&1 &
    PIDS+=($!)
    # Never wait for a FIFO reader if the fake server failed during startup.
    for _ in $(seq 1 50); do
        grep -qx 'fakehypr ready' "$W/fake.log" && break
        kill -0 "$!" 2>/dev/null || break
        sleep 0.05
    done
    if ! grep -qx 'fakehypr ready' "$W/fake.log"; then
        no "fake Hyprland failed to start"
        cat "$W/fake.log" >&2
        exit 1
    fi
    exec 7<>"$W/ctl"
    mkdir -p "$HOME/.config/hyprbro"
    cat >"$HOME/.config/hyprbro/send.toml" <<'EOF'
[timing]
ac_debounce_s = 0.6
game_settle_s = 0.1
game_exit_s = 1.2
recheck_after_open_s = 0.4
min_dwell_s = 0.3
EOF
    HYPRBRO_HYPR_SIG="$SIG" HYPRBRO_SEND_SYSFS="$W/sysfs" HYPRBRO_SEND_UEVENT="$XDG_RUNTIME_DIR/uevent.sock" \
        "$W/root/send/bin/bro-sendd" >"$W/sendd.log" 2>&1 &
    DPID=$!
    PIDS+=($DPID)
    for _ in $(seq 1 60); do grep -q "following Hyprland" "$W/sendd.log" && break; sleep 0.05; done
}
ev() { echo "event $1" >&7; }
uevent() { python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM); s.sendto(b"change@/devices/LNXSYSTM:00/ACPI0003:00/power_supply/ADP0\0ACTION=change\0SUBSYSTEM=power_supply\0POWER_SUPPLY_NAME=ADP0\0", sys.argv[1])' "$XDG_RUNTIME_DIR/uevent.sock"; }
set_ac() { echo "$1" >"$W/sysfs/ADP0/online"; [ "$1" = 1 ] && echo Charging >"$W/sysfs/BAT0/status" || echo Discharging >"$W/sysfs/BAT0/status"; }

t_daemon() {
    echo "== daemon (fake sysfs + uevents + Hyprland IPC)"
    mkdir -p "$W/sysfs/ADP0" "$W/sysfs/BAT0"
    echo Mains >"$W/sysfs/ADP0/type"; echo Battery >"$W/sysfs/BAT0/type"; set_ac 0
    rm -f "$HOME/.local/state/hyprbro/send.pin"
    # a battery that reads wrong for a moment at login must not cost two level switches
    echo full-send >"$HOME/.local/state/hyprbro/send"
    start_daemon
    set_ac 1; sleep 1.2
    check "login: a false first reading switches nothing" bash -c "! grep -q 'level ' '$W/sendd.log'"
    kill -TERM "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null
    exec 7>&-
    set_ac 0
    start_daemon
    check "daemon started and follows fake Hyprland" grep -q "following Hyprland" "$W/sendd.log"
    check "start on battery -> chill" wait_level chill 3
    check "desktop reports battery power" desktop_power disconnected saver
    set_ac 1; uevent
    sleep 0.3
    check "AC plug is debounced (still chill at 0.3 s)" [ "$(st level)" = chill ]
    check "AC held -> full-send" wait_level full-send 3
    check "desktop reports external power" desktop_power connected
    check "Chill runs on a real deadline" "$BS" hold chill 2
    check "the timer is separate from the saved pin" test ! -e "$HOME/.local/state/hyprbro/send.pin"
    check "status includes the deadline" test "$(st until)" -gt "$(date +%s)"
    check "end the timer early" "$BS" resume
    check "automatic with no pin returns to the charger" [ "$(st level)/$(st mode)" = full-send/auto ]
    # Studio tries a level on. It is gone the moment Studio's helper is, even when that is killed.
    HYPRBRO_HYPR_SIG="$SIG" HYPRBRO_NO_LIVE=0 python3 -IB - "$BS" "$HOME/.config/hyprbro/send.toml" >"$W/wear.log" 2>&1 <<'PY' &&
import json, os, subprocess, sys, time
from pathlib import Path
bro, toml = sys.argv[1], Path(sys.argv[2])
state = Path.home() / ".local/state/hyprbro/send.json"
AC = "send.auto.on_ac"

class Studio:
    def __init__(self):
        self.it = subprocess.Popen([bro, "wear"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def say(self, **line):
        self.it.stdin.write(json.dumps(line) + "\n"); self.it.stdin.flush()
        return json.loads(self.it.stdout.readline())

def level(want, seconds=4):
    end = time.monotonic() + seconds
    while (now := json.loads(state.read_text())["level"]) != want:
        assert time.monotonic() < end, f"{now}, not {want}"
        time.sleep(.03)

before = toml.read_text()
one = Studio()
assert one.say(hello=True)["live"]
assert not one.say(wear={"send.auto.on_battery": "locked-in"})["ok"], "only the rule in force can be tried on"
level("full-send")
assert one.say(wear={AC: "chill"})["worn"] == {AC: {"saved": "full-send", "now": "chill"}}
level("chill")
assert toml.read_text() == before
one.it.kill()
level("full-send")
print("a killed helper takes the level with it")
two = Studio()
two.say(hello=True); two.say(wear={AC: "chill"}); level("chill")
two.say(off=True); level("full-send")
two.say(wear={AC: "chill"}); level("chill")
kept = two.say(keep=True)
assert kept["ok"] and kept["receipt"] == {AC: None}, kept
assert 'on_ac = "chill"' in toml.read_text()
time.sleep(.3); level("chill")
assert two.say(undo=kept["receipt"])["ok"]
level("full-send")
two.say(wear={AC: "chill"}); level("chill")
two.it.stdin.close(); two.it.wait(10); level("full-send")
assert "on_ac" not in toml.read_text()
PY
        ok "try a level on, put it back, keep it, undo it, and survive a killed helper" || { no "try a level on"; cat "$W/wear.log" >&2; }
    touch "$W/fail-chill"
    if "$BS" hold chill 2 >/dev/null 2>&1; then no "failed hook reported success"; else ok "report the failed hook"; fi
    rm "$W/fail-chill"
    check "failed hook restores the automatic level" [ "$(st level)/$(st mode)/$(st until)" = full-send/auto/None ]
    # flap: unplug and replug inside the debounce window -> no change
    # the previous switch logs its line after its hooks finished: wait for it before starting the flap
    for _ in $(seq 1 60); do grep -q 'level chill -> full-send' "$W/sendd.log" && break; sleep 0.05; done
    local before; before=$(wc -l <"$W/sendd.log")
    set_ac 0; uevent; sleep 0.2; set_ac 1; uevent; sleep 1.0
    check "flap inside debounce: stays full-send" [ "$(st level)" = full-send ]
    check "flap: no level change logged for a blip" bash -c "! tail -n +$((before + 1)) '$W/sendd.log' | grep -q 'level '"
    # a game window opens
    echo '[{"class":"steam_app_1091500","title":"Cyber","mapped":true,"pid":-1,"fullscreen":2,"contentType":"none","workspace":{"id":5,"name":"gaming"}}]' >"$W/clients.json"
    ev "openwindow>>5a5a,5,steam_app_1091500,Cyber"
    check "game opens -> locked-in fast (<1 s)" wait_level locked-in 1
    check "desktop drops game titles and keeps power" desktop_power connected
    check "why names the game" bash -c "'$BS' status | grep -q steam_app_1091500"
    # the game's launcher window closes but the game stays: still locked-in
    ev "closewindow>>1234"
    sleep 0.5
    check "other window closes: still locked-in" [ "$(st level)" = locked-in ]
    # game exits -> hysteresis, then full-send
    echo '[]' >"$W/clients.json"; ev "closewindow>>5a5a"
    sleep 0.6
    check "game gone: hysteresis keeps locked-in for a moment" [ "$(st level)" = locked-in ]
    check "game gone long enough -> full-send" wait_level full-send 3
    # game relaunches inside the exit window -> never left locked-in
    echo '[{"class":"Game.exe","title":"x","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>77,1,Game.exe,x"
    check "exe class -> locked-in" wait_level locked-in 1
    echo '[]' >"$W/clients.json"; ev "closewindow>>77"; sleep 0.4
    echo '[{"class":"Game.exe","title":"x","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>78,1,Game.exe,x"; sleep 1.5
    check "relaunch inside the exit window: stayed locked-in" bash -c "[ \"\$(grep -c 'locked-in -> ' '$W/sendd.log')\" = 1 ]"
    # content type arrives late (recheck after open)
    echo '[]' >"$W/clients.json"; ev "closewindow>>78"
    wait_level full-send 4 >/dev/null
    echo '[{"class":"mygame","title":"late","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>99,1,mygame,late"; sleep 0.25
    echo '[{"class":"mygame","title":"late","mapped":true,"pid":-1,"fullscreen":0,"contentType":"game","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    check "content type set after open is caught by the re-check" wait_level locked-in 1.5
    echo '[]' >"$W/clients.json"; ev "closewindow>>99"; wait_level full-send 4 >/dev/null
    # pin beats the daemon
    "$BS" chill >/dev/null 2>&1
    echo '[{"class":"gamescope","title":"g","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>aa,1,gamescope,g"; sleep 0.6
    check "pinned chill: a game does not override the pin" [ "$(st level)" = chill ]
    check "hold over a saved pin" "$BS" hold full-send 2
    check "a timer leaves the earlier pin on disk" grep -qx chill "$HOME/.local/state/hyprbro/send.pin"
    check "a manual pin wins, even at the same level" "$BS" full-send
    check "timer canceled" [ "$(st until)" = None ]
    check "ending that timer cannot undo the manual choice" "$BS" resume
    check "still pinned" [ "$(st level)/$(st mode)" = full-send/pinned ]
    "$BS" chill >/dev/null 2>&1
    # A short absolute deadline exercises the same request and timerfd as a one-minute hold.
    check "arm a short hold on the live watcher" python3 -IB - "$send/lib" <<'PY'
import sys, time
sys.path.insert(0, sys.argv[1])
from send import choice
end = time.monotonic() + 4
while not choice.ready(choice.current()) and time.monotonic() < end:
    time.sleep(.05)
choice.change(choice.current(), "chill", held="locked-in", until=int(time.time()) + 7)
PY
    check "temporary level applied" [ "$(st level)" = locked-in ]
    check "deadline returns to saved Chill during a game" wait_level chill 9
    : >"$W/probe.log"
    check "installer reconciles with daemon running" "$send/libexec/reconcile"
    check "hooks finished before reconcile returned" grep -qx 'chill chill' "$W/probe.log"
    check "running daemon retained the pin" grep -qx chill "$HOME/.local/state/hyprbro/send.pin"
    "$BS" auto >/dev/null 2>&1
    check "auto: daemon re-evaluates (game -> locked-in)" wait_level locked-in 2
    echo '[]' >"$W/clients.json"; ev "closewindow>>aa"; wait_level full-send 4 >/dev/null
    # Hyprland restart: sockets go away and come back
    echo restart >&7
    sleep 0.2
    for _ in $(seq 1 40); do [ "$(grep -c 'following Hyprland' "$W/sendd.log")" -ge 2 ] && break; sleep 0.05; done
    check "Hyprland restart: reconnected via inotify" [ "$(grep -c 'following Hyprland' "$W/sendd.log")" -ge 2 ]
    echo '[{"class":"steam_app_7","title":"g","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>bb,1,steam_app_7,g"
    check "after restart: events still drive levels" wait_level locked-in 2
    echo '[]' >"$W/clients.json"; ev "closewindow>>bb"; wait_level full-send 4 >/dev/null
    # power while gaming: unplug during a game -> stays locked-in, after the game -> chill
    echo '[{"class":"steam_app_8","title":"g","mapped":true,"pid":-1,"fullscreen":0,"contentType":"none","workspace":{"id":1,"name":"1"}}]' >"$W/clients.json"
    ev "openwindow>>cc,1,steam_app_8,g"; wait_level locked-in 2 >/dev/null
    set_ac 0; uevent; sleep 1.0
    check "unplug while gaming: still locked-in" [ "$(st level)" = locked-in ]
    echo '[]' >"$W/clients.json"; ev "closewindow>>cc"
    check "game over on battery -> chill" wait_level chill 4
    check "per-level probe hook calls logged" grep -q '^locked-in locked-in$' "$W/probe.log"
    kill -TERM "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null
    check "daemon exits cleanly on SIGTERM and removes its pid file" [ ! -e "$XDG_RUNTIME_DIR/hyprbro/sendd.pid" ]
    exec 7>&-
}

t_idle() {
    echo "== idle cost (fake sources, 10 s)"
    set_ac 1
    start_daemon
    sleep 1.5
    local a b rss
    a=$(awk '/^voluntary_ctxt_switches|^nonvoluntary_ctxt_switches/ {s+=$2} END {print s}' "/proc/$DPID/status")
    sleep 10
    b=$(awk '/^voluntary_ctxt_switches|^nonvoluntary_ctxt_switches/ {s+=$2} END {print s}' "/proc/$DPID/status")
    rss=$(awk '/^VmRSS/ {print $2}' "/proc/$DPID/status")
    echo "     context switches in 10 s idle: $((b - a)); RSS ${rss} kB" | tee "$W/idle.txt"
    check "zero wakeups while idle" [ $((b - a)) -eq 0 ]
    check "RSS under 32 MB" [ "$rss" -lt 32768 ]
    kill -TERM "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null
    exec 7>&-
}

t_walls() {
    echo "== per-workspace wallpapers (LongBoard's wallpapers.json, followed by bro-sendd)"
    local P="$W/panels" ST="$HOME/.local/state/hyprbro"
    mkdir -p "$P" "$ST"; for i in 1 2 3; do : >"$P/p$i.jpg"; done
    cat >"$W/bin-noct" <<EOF2
#!/bin/sh
echo "\$*" >>"$W/noct.log"
EOF2
    chmod +x "$W/bin-noct"; : >"$W/noct.log"
    python3 - "$ST/wallpapers.json" "$P" <<'PY'
import json, sys
st, P = sys.argv[1], sys.argv[2]
cyc = [f"{P}/p{i}.jpg" for i in (1, 2, 3)]
json.dump({"version": 1, "deck": "t", "mode": "continuation", "rule": "cycle", "cycle": cyc,
           "by_workspace": {str(k): cyc[(k - 1) % 3] for k in range(1, 11)}, "transition_ms": 300, "fallback": cyc[0]},
          open(st, "w"))
PY
    mkdir -p "$W/sysfs/ADP0" "$W/sysfs/BAT0"; echo Mains >"$W/sysfs/ADP0/type"; echo Battery >"$W/sysfs/BAT0/type"
    set_ac 1
    echo '[{"name":"DP-1","activeWorkspace":{"id":1,"name":"1"}},{"name":"DP-2","activeWorkspace":{"id":4,"name":"4"}}]' >"$W/monitors.json"
    HYPRBRO_NOCTALIA="$W/bin-noct" start_daemon
    for _ in $(seq 1 40); do [ "$(grep -c wallpaper-set "$W/noct.log")" -ge 2 ] && break; sleep 0.05; done
    check "connect: every monitor gets its workspace's panel" bash -c "grep -q 'wallpaper-set DP-1 $P/p1.jpg' '$W/noct.log' && grep -q 'wallpaper-set DP-2 $P/p1.jpg' '$W/noct.log'"
    : >"$W/noct.log"
    echo '[{"name":"DP-1","activeWorkspace":{"id":2,"name":"2"}},{"name":"DP-2","activeWorkspace":{"id":4,"name":"4"}}]' >"$W/monitors.json"
    ev "workspacev2>>2,2"
    for _ in $(seq 1 40); do grep -q wallpaper-set "$W/noct.log" && break; sleep 0.05; done
    sleep 0.2
    check "workspace 2 on DP-1 -> panel 2, DP-2 untouched (one call)" bash -c "[ \"\$(cat '$W/noct.log')\" = 'msg wallpaper-set DP-1 $P/p2.jpg' ]"
    : >"$W/noct.log"
    echo '[{"name":"DP-1","activeWorkspace":{"id":2,"name":"2"}},{"name":"DP-2","activeWorkspace":{"id":6,"name":"6"}}]' >"$W/monitors.json"
    ev "focusedmonv2>>DP-2,6"; ev "workspacev2>>6,6"
    for _ in $(seq 1 40); do grep -q wallpaper-set "$W/noct.log" && break; sleep 0.05; done
    sleep 0.2
    check "workspace 6 -> panel 3 on DP-2 (loop rule), once" bash -c "[ \"\$(cat '$W/noct.log')\" = 'msg wallpaper-set DP-2 $P/p3.jpg' ]"
    : >"$W/noct.log"
    echo '[{"name":"DP-1","activeWorkspace":{"id":-98,"name":"special:scratch"}},{"name":"DP-2","activeWorkspace":{"id":6,"name":"6"}}]' >"$W/monitors.json"
    ev "workspacev2>>-98,special:scratch"; sleep 0.4
    check "special workspace: wallpaper left alone" bash -c "! grep -q wallpaper-set '$W/noct.log'"
    python3 -c "import json,sys; d=json.load(open(sys.argv[1])); d['mode']='single'; json.dump(d, open(sys.argv[1],'w'))" "$ST/wallpapers.json"
    kill -HUP "$DPID"; sleep 0.3; : >"$W/noct.log"
    echo '[{"name":"DP-1","activeWorkspace":{"id":3,"name":"3"}}]' >"$W/monitors.json"
    ev "workspacev2>>3,3"; sleep 0.4
    check "single mode (after SIGHUP): no per-workspace switching" bash -c "! grep -q wallpaper-set '$W/noct.log'"
    kill -TERM "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null
    exec 7>&-
}

t_thermal() {
    echo "== thermal rule (opt-in; fake CPU sensor)"
    mkdir -p "$W/sysfs/ADP0" "$W/sysfs/BAT0"; echo Mains >"$W/sysfs/ADP0/type"; echo Battery >"$W/sysfs/BAT0/type"
    set_ac 1
    rm -f "$HOME/.local/state/hyprbro/send.pin" "$HOME/.local/state/hyprbro/wallpapers.json"
    echo 60000 >"$W/temp"
    mkdir -p "$HOME/.config/hyprbro"
    export HYPRBRO_SEND_THERMAL="$W/temp"
    start_daemon
    printf '[timing]\nmin_dwell_s = 0.2\n[thermal]\nenabled = true\nhot_c = 90\ncool_c = 75\nhold_s = 0.6\ncheck_s = 0.2\n' >"$HOME/.config/hyprbro/send.toml"
    kill -HUP "$DPID"
    check "cool machine on AC -> full-send" wait_level full-send 3
    echo 95000 >"$W/temp"; sleep 0.3
    check "hot for less than hold_s: still full-send" [ "$(st level)" = full-send ]
    check "hot long enough -> chill" wait_level chill 3
    check "why/status names the temperature" bash -c "'$BS' status | grep -q '95 °C'"
    echo 82000 >"$W/temp"; sleep 0.8
    check "between cool_c and hot_c: stays chill (hysteresis)" [ "$(st level)" = chill ]
    echo 70000 >"$W/temp"
    check "cooled down -> full-send" wait_level full-send 3
    kill -TERM "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null
    unset HYPRBRO_SEND_THERMAL
    rm -f "$HOME/.config/hyprbro/send.toml"
    exec 7>&-
}

case "${1:-all}" in
    unit) t_unit ;; cli) t_cli ;; install) t_install ;; edit) t_cli; t_edit ;; daemon) t_daemon ;; idle) t_idle ;; walls) t_walls ;; thermal) t_thermal ;;
    all) t_unit; t_cli; t_install; t_edit; t_daemon; t_walls; t_thermal; t_idle ;;
esac
echo "send tests: $pass passed, $fail failed  (work dir $W)"
[ "$fail" -eq 0 ] && rm -rf "$W"
[ "$fail" -eq 0 ]
