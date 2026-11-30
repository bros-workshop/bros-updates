#!/usr/bin/env bash
# topshelf/test/testbed.sh - a NESTED Hyprland + a second, fully isolated Noctalia for Top Shelf tests.
#
#   testbed.sh start [--profile P] [--two] [--force]   P = current | hud | island | cockpit (default cockpit)
#                                 env TS_PLUGIN=DIR: run that plugin tree instead of ../plugin (e.g. a HEAD export)
#                                 env TS_NOCTALIA_BIN=PATH: run a candidate shell instead of the installed binary
#   testbed.sh profile P          swap the test bar layout (hot reload, no restart)
#   testbed.sh shot NAME [OUT]    grim the headless output OUT (default TS-1) -> $SHOTS/NAME.png (+ NAME-bar.png crop)
#   testbed.sh msg ARGS...        `noctalia msg` against the TEST instance only
#   testbed.sh hc ARGS...         hyprctl against the NESTED instance only
#   testbed.sh run CMD...         run CMD inside the test session (private D-Bus, nested Wayland, sandbox HOME)
#   testbed.sh log [N]            tail the test Noctalia log
#   testbed.sh status | stop
#
# Isolation (see RESEARCH.md section 7): the bed uses a private D-Bus session, throwaway HOME ($TS_SANDBOX),
# and private XDG_RUNTIME_DIR, with an explicit environment. This isolates Noctalia IPC, PipeWire and Boombox
# even when the nested compositor reuses the live display's socket basename. Nothing is sent
# to the live Hyprland, not even a hyprctl read: the nested compositor connects to the parent display as a plain
# Wayland client (the parent socket is passed explicitly; HYPRLAND_INSTANCE_SIGNATURE never is) and its own output
# on the parent (WAYLAND-1) is disabled before it draws, so it maps no window there (Lift's method, lift/NOTES.md);
# everything renders on headless outputs inside it. Refuses to start while a Steam game or a measurement runs,
# unless --force.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TS_ROOT="$(dirname "$HERE")"
TS_SANDBOX="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
TS_OUT="${TS_OUT:-$HOME/.cache/hyprbro/tmp/topshelf/out}"
SHOTS="${SHOTS:-$TS_OUT/shots}"
STATE="${XDG_RUNTIME_DIR:?}/topshelf-testbed.env"
LIVE_WL="${WAYLAND_DISPLAY:-}"
LIVE_SIG="${HYPRLAND_INSTANCE_SIGNATURE:-}"
mkdir -p "$TS_OUT" "$SHOTS"

log() { printf '[%(%H:%M:%S)T] testbed: %s\n' -1 "$*" >&2; }
die() { log "$*"; exit 1; }

load_state() { [ -r "$STATE" ] || die "not running (no $STATE)"; # shellcheck disable=SC1090
    . "$STATE"; }

# Environment for anything that runs inside the test session.
test_env() { # [extra VAR=VAL ...]
    env -i PATH="/usr/local/bin:/usr/bin:/bin" LANG="${LANG:-C.UTF-8}" TERM="${TERM:-xterm-256color}" \
        HOME="$TS_SANDBOX" USER="${USER:-tester}" \
        XDG_CONFIG_HOME="$TS_SANDBOX/.config" XDG_DATA_HOME="$TS_SANDBOX/.local/share" \
        XDG_STATE_HOME="$TS_SANDBOX/.local/state" XDG_CACHE_HOME="$TS_SANDBOX/.cache" \
        XDG_RUNTIME_DIR="$TB_RUNTIME" XDG_DATA_DIRS="/usr/local/share:/usr/share" \
        XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=Hyprland \
        DBUS_SESSION_BUS_ADDRESS="$TB_BUS" WAYLAND_DISPLAY="$TB_WL" HYPRLAND_INSTANCE_SIGNATURE="$TB_SIG" \
        TOPSHELF_TESTBED=1 TOPSHELF_ISLAND_OUTPUT=TS-1 TOPSHELF_FAKE_BATTERY="$TS_OUT/fake-bat/uevent" \
        NOCTALIA_IDLE_PROFILE="${TB_IDLE_PROFILE:-0}" "$@"
}

nested_ctl() { XDG_RUNTIME_DIR="$TB_RUNTIME" hyprctl -i "$TB_SIG" "$@"; }

guard_test_display() {
    [ -n "${TB_WL:-}" ] || die "no nested display recorded"
    [[ ${TB_RUNTIME:-} == "$XDG_RUNTIME_DIR"/ts.?????? && -d "$TB_RUNTIME" && ! -L "$TB_RUNTIME" ]] ||
        die "refusing: missing private test runtime"
    [ "$TB_SIG" != "$LIVE_SIG" ] || die "refusing: nested signature == live signature"
}

preflight() {
    local force=$1
    command -v dbus-run-session >/dev/null || die "dbus-run-session missing"
    [ -n "$LIVE_WL" ] || die "no parent Wayland display"
    if [ "$force" != 1 ]; then
        # a game (Steam's reaper / SteamLaunch) - read from /proc, never from the live compositor
        if grep -qs -e 'SteamLaunch' -e 'steam_app_' /proc/[0-9]*/cmdline 2>/dev/null; then
            die "a Steam game seems to be running - not starting (use --force)"
        fi
        if pgrep -f 'glass-lab/media|live-ab\.sh|gpusample\.py|bro-lift|lift/bin' >/dev/null; then
            die "a measurement seems to be running in the live session - not starting (use --force)"
        fi
    fi
    hidden_config
    Hyprland --verify-config -c "$TS_OUT/nested-hidden.lua" 2>&1 | grep -q "config ok" || die "nested config does not verify"
}

# nested.lua with its window on the parent display disabled: the instance draws only on its headless outputs
hidden_config() {
    sed -E 's|^hl\.monitor\(\{ output = "WAYLAND-1".*$|hl.monitor({ output = "WAYLAND-1", disabled = true })|' \
        "$HERE/nested.lua" > "$TS_OUT/nested-hidden.lua"
    grep -q 'output = "WAYLAND-1", disabled = true' "$TS_OUT/nested-hidden.lua" || die "could not disable WAYLAND-1 in the nested config"
}

# Instances in the private test runtime only.
instances() {
    local d
    for d in "$TB_RUNTIME"/hypr/*/; do
        [ -r "$d/hyprland.lock" ] || continue
        { read -r pid; read -r wl; } < "$d/hyprland.lock" 2>/dev/null || continue
        [ -n "${pid:-}" ] && [ -n "${wl:-}" ] && printf '%s %s %s\n' "$(basename "$d")" "$pid" "$wl"
    done
}

# ----------------------------------------------------------------------------------------------- sandbox
make_sandbox() {
    local profile=$1
    mkdir -p "$TS_SANDBOX"/.config/noctalia "$TS_SANDBOX"/.local/{share/noctalia/plugins,state/noctalia} \
             "$TS_SANDBOX"/.cache/noctalia "$TS_SANDBOX/.config/dconf"
    : > "$TS_SANDBOX/.local/state/noctalia/.setup-complete"
    ln -sfn "${TS_PLUGIN:-$TS_ROOT/plugin}" "$TS_SANDBOX/.local/share/noctalia/plugins/topshelf"
    write_state_settings
    write_profile "$profile"
}

write_state_settings() {
    # Use the shipped photograph and public configuration for screenshots.
    local wp="$TS_ROOT/../longboard/wallpapers/mikes-shot.jpg"
    cat > "$TS_SANDBOX/.local/state/noctalia/settings.toml" <<EOF
config_version = 20

[plugins]
enabled = [ "hyprbro/topshelf" ]
source = [ ]

[wallpaper.default]
path = "$wp"

[weather]
unit = "imperial"

[widget.battery]
icon_color = "#77B3FF"

[widget.clock]
format = "{:%^a %-I:%M %p %m/%d}"

[widget.network]
icon_color = "secondary"
EOF
}

write_profile() { # current | hud | island | cockpit | FILE
    local p=$1 cfg="$TS_SANDBOX/.config/noctalia"
    cp -f "$TS_ROOT/../core/base/noctalia/config.toml" "$cfg/config.toml" || die "public baseline config missing"
    rm -f "$cfg/topshelf.toml"
    case "$p" in
        current) ;;
        hud|island|cockpit)
            python3 -I "$TS_ROOT/tools/gen-noctalia.py" --profile "$p" --deck "${TB_DECK:-}" \
                --send "${TB_SEND:-full-send}" --rig "${TB_RIG:-$TS_ROOT/../core/test/fixtures/rigs/sample-undocked.json}" --base "$cfg" \
                --state-dir "$TS_SANDBOX/.local/state/hyprbro" > "$cfg/topshelf.toml.new" || die "gen-noctalia failed"
            mv -f "$cfg/topshelf.toml.new" "$cfg/topshelf.toml" ;;
        *) [ -f "$p" ] && cp -f "$p" "$cfg/topshelf.toml" || die "unknown profile $p" ;;
    esac
    # test-only safety layer, sorts last: no network, no polkit, no GNOME color-scheme writes, no templates
    cat > "$cfg/zz-testbed.toml" <<'EOF'
[shell]
offline_mode = true
polkit_agent = false
telemetry_enabled = false
setup_wizard_enabled = false

[theme]
sync_color_scheme = false

[theme.templates]
builtin_ids = [ ]

[storage]
key_source = "file"
key_file = "TS_KEYFILE"
EOF
    sed -i "s|TS_KEYFILE|$TS_SANDBOX/.local/state/noctalia/storage.key|" "$cfg/zz-testbed.toml"
}

# ----------------------------------------------------------------------------------------------- lifecycle
start() {
    local profile=cockpit force=0 two=0
    while [ $# -gt 0 ]; do case "$1" in
        --profile) profile=$2; shift ;; --force) force=1 ;; --two) two=1 ;; *) die "unknown arg $1" ;; esac; shift; done
    [ -e "$STATE" ] && die "already running? ($STATE) - run: $0 stop"
    preflight "$force"
    make_sandbox "$profile"
    mkdir -p "$TS_OUT/fake-bat"
    [ -f "$TS_OUT/fake-bat/uevent" ] || printf 'POWER_SUPPLY_STATUS=Discharging\nPOWER_SUPPLY_CAPACITY=64\nPOWER_SUPPLY_ENERGY_NOW=33000000\nPOWER_SUPPLY_ENERGY_FULL=51000000\nPOWER_SUPPLY_POWER_NOW=9000000\n' > "$TS_OUT/fake-bat/uevent"
    : > "$TS_OUT/noctalia.log"

    # 1. private session bus that outlives this script (killed by stop)
    local busfile="$TS_OUT/bus.addr"; rm -f "$busfile"
    setsid dbus-run-session -- sh -c 'printf %s "$DBUS_SESSION_BUS_ADDRESS" > "$1"; exec sleep infinity' _ "$busfile" \
        >/dev/null 2>&1 < /dev/null &
    local buspid=$!
    for _ in $(seq 50); do [ -s "$busfile" ] && break; sleep 0.1; done
    [ -s "$busfile" ] || die "private bus did not come up"
    TB_BUS=$(cat "$busfile")

    # 2. nested Hyprland: a Wayland client of the parent display with its window output disabled (no window, no
    # live hyprctl); started from env -i with the sandbox HOME, its PID recorded before exec
    TB_RUNTIME=$(mktemp -d "$XDG_RUNTIME_DIR/ts.XXXXXX") || { kill "$buspid" 2>/dev/null; die "cannot create test runtime"; }
    local parent_display="$LIVE_WL"
    [[ $parent_display == /* ]] || parent_display="$XDG_RUNTIME_DIR/$parent_display"
    TB_WL="" TB_SIG=""
    local launcher="$TS_OUT/nested-launch.sh" pidfile="$TS_OUT/nested.pid"
    rm -f "$pidfile"
    cat > "$launcher" <<LAUNCH
#!/bin/sh
echo \$\$ > "$pidfile"
exec env -i PATH="/usr/bin:/bin" LANG="${LANG:-C.UTF-8}" HOME="$TS_SANDBOX" USER="${USER:-tester}" \\
    XDG_CONFIG_HOME="$TS_SANDBOX/.config" XDG_DATA_HOME="$TS_SANDBOX/.local/share" \\
    XDG_STATE_HOME="$TS_SANDBOX/.local/state" XDG_CACHE_HOME="$TS_SANDBOX/.cache" \\
    XDG_RUNTIME_DIR="$TB_RUNTIME" WAYLAND_DISPLAY="$parent_display" DBUS_SESSION_BUS_ADDRESS="$TB_BUS" \\
    HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \\
    nice -n 10 Hyprland -c "$TS_OUT/nested-hidden.lua" > "$TS_OUT/hyprland.stdout" 2>&1 < /dev/null
LAUNCH
    chmod 700 "$launcher"
    setsid "$launcher" >/dev/null 2>&1 < /dev/null &
    for _ in $(seq 50); do [ -s "$pidfile" ] && break; sleep 0.1; done
    local hpid; hpid=$(cat "$pidfile" 2>/dev/null)
    [ -n "$hpid" ] || { kill "$buspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested launcher did not start"; }
    local line=""
    for _ in $(seq 100); do
        line=$(instances | awk -v pid="$hpid" '$2 == pid { print $1, $3 }')
        [ -n "$line" ] && break
        kill -0 "$hpid" 2>/dev/null || { kill "$buspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested Hyprland died: $(tail -5 "$TS_OUT/hyprland.stdout")"; }
        sleep 0.1
    done
    read -r TB_SIG TB_WL <<<"$line"
    [ -n "$TB_SIG" ] || { kill "$hpid" "$buspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested instance never appeared"; }
    printf 'TB_BUS=%q\nTB_BUSPID=%s\nTB_HPID=%s\nTB_SIG=%s\nTB_WL=%s\nTB_PROFILE=%s\nTB_RUNTIME=%q\n' \
        "$TB_BUS" "$buspid" "$hpid" "$TB_SIG" "$TB_WL" "$profile" "$TB_RUNTIME" > "$STATE"
    guard_test_display
    for _ in $(seq 50); do nested_ctl monitors 2>/dev/null | grep -q '^Monitor' && break; sleep 0.1; done
    nested_ctl output create headless TS-1 >/dev/null
    [ "$two" = 1 ] && nested_ctl output create headless TS-2 >/dev/null
    sleep 0.4
    nested_ctl dispatch 'hl.dsp.focus({ monitor = "TS-1" })' >/dev/null

    # 3. the test Noctalia
    test_env setsid nice -n 10 "${TS_NOCTALIA_BIN:-noctalia}" > "$TS_OUT/noctalia.stdout" 2>&1 < /dev/null &
    echo "TB_NPID=$!" >> "$STATE"
    for _ in $(seq 80); do [ -S "$TB_RUNTIME/noctalia-$TB_WL.sock" ] && break; sleep 0.1; done
    [ -S "$TB_RUNTIME/noctalia-$TB_WL.sock" ] || log "warning: test noctalia socket not up yet"
    log "up: nested $TB_SIG on $TB_WL (pid $hpid), private bus pid $buspid, profile $profile"
}

stop() {
    [ -r "$STATE" ] || { log "not running"; return 0; }
    load_state
    if [ -n "${TB_RUNTIME:-}" ]; then guard_test_display; fi
    # graceful first: Noctalia's shutdown stops plugin streams; give it up to 5 s before the compositor goes away
    if [ -n "${TB_NPID:-}" ] && kill "$TB_NPID" 2>/dev/null; then
        for _ in $(seq 50); do kill -0 "$TB_NPID" 2>/dev/null || break; sleep 0.1; done
    fi
    if kill -0 "$TB_HPID" 2>/dev/null; then
        if [ -n "${TB_RUNTIME:-}" ]; then nested_ctl dispatch 'hl.dsp.exit()' >/dev/null 2>&1; fi
        for _ in $(seq 30); do kill -0 "$TB_HPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$TB_HPID" 2>/dev/null && kill "$TB_HPID" 2>/dev/null
        sleep 0.5; kill -0 "$TB_HPID" 2>/dev/null && kill -9 "$TB_HPID" 2>/dev/null
    fi
    [ -n "${TB_NPID:-}" ] && kill -9 "$TB_NPID" 2>/dev/null
    # the bus holder: killing sleep ends dbus-run-session, which tears down its dbus-daemon
    [ -n "${TB_EXTRA_PIDS:-}" ] && kill $TB_EXTRA_PIDS 2>/dev/null
    pkill -P "$TB_BUSPID" 2>/dev/null; kill "$TB_BUSPID" 2>/dev/null
    sweep_orphans
    local d="${TB_RUNTIME:-$XDG_RUNTIME_DIR}/hypr/$TB_SIG"; [ -f "$d/hyprland.log" ] && cp -f "$d/hyprland.log" "$TS_OUT/hyprland.log"
    if [[ ${TB_RUNTIME:-} == "$XDG_RUNTIME_DIR"/ts.?????? ]]; then
        rm -rf -- "$TB_RUNTIME"
    fi
    rm -f "$STATE"
    log "stopped"
}

# Kill any process still carrying this test bed's marker (TOPSHELF_TESTBED=1 + our sandbox HOME) in its environment:
# helper streams (pactl/udevadm/dbus-monitor) of a test Noctalia that did not shut down cleanly. Never touches
# anything else: the live bar's helpers have neither the marker nor this HOME.
sweep_orphans() {
    local p env n=0
    for p in /proc/[0-9]*; do
        [ -O "$p" ] || continue
        env=$( { tr '\0' '\n' < "$p/environ"; } 2>/dev/null ) || continue
        case "$env" in *TOPSHELF_TESTBED=1*) ;; *) continue ;; esac
        grep -qx "HOME=$TS_SANDBOX" <<<"$env" || continue
        kill "${p#/proc/}" 2>/dev/null && n=$((n + 1))
    done
    [ "$n" -gt 0 ] && log "swept $n leftover test-bed process(es)"
    return 0
}

shot() { # NAME [OUTPUT]
    load_state; guard_test_display
    local name=$1 out=${2:-TS-1}
    test_env grim -o "$out" "$SHOTS/$name.png" || die "grim failed"
    # bar strip crop (bar + room for an island card below it): top 210 physical px
    magick "$SHOTS/$name.png" -crop "x${CROP_H:-210}+0+0" +repage "$SHOTS/$name-bar.png" 2>/dev/null
    echo "$SHOTS/$name.png"
}

cmd=${1:-status}; [ $# -gt 0 ] && shift
case "$cmd" in
    start) start "$@" ;;
    stop) stop ;;
    status) if [ -r "$STATE" ]; then cat "$STATE"; else echo "not running"; fi ;;
    sweep) [ -r "$STATE" ] && die "running; stop first"; sweep_orphans ;;
    profile) load_state; guard_test_display; write_profile "$1"; sed -i "s/^TB_PROFILE=.*/TB_PROFILE=$1/" "$STATE"; log "profile $1" ;;
    shot) shot "$@" ;;
    msg) load_state; guard_test_display; test_env noctalia msg "$@" ;;
    focus) load_state; guard_test_display; nested_ctl dispatch "hl.dsp.focus({ monitor = \"${1:-TS-1}\" })" >/dev/null ;;
    hc) load_state; guard_test_display; nested_ctl "$@" ;;
    run) load_state; guard_test_display; test_env "$@" ;;
    bg) load_state; guard_test_display; test_env setsid "$@" >/dev/null 2>&1 < /dev/null &
        echo "TB_EXTRA_PIDS=\"${TB_EXTRA_PIDS:-} $!\"" >> "$STATE" ;;
    log) tail -n "${1:-40}" "$TS_SANDBOX/.cache/noctalia/noctalia.log" ;;
    *) die "unknown command $cmd" ;;
esac
