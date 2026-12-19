#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# For a software-only session, run under sway-bed.sh inside the default guard. It supplies
# a private HEADLESS-1, no parent socket, no physical devices and an empty /sys. The other
# backend below requires an explicitly supplied private Wayland test parent inside the guard.
# The shell has its own system bus and fake rfkill tree. TS_SYSTEM_BUS=FILE publishes the
# bus address and FILE.rfkill the fake root for the private mock. Without that isolation,
# the shell can register as the host's default pairing agent and change real radio state.
# The base configuration and plugins come from this checkout. PipeWire uses an empty graph.
#   testbed.sh start [--profile P] [--two]   P = current | hud | island | cockpit (default cockpit)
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
# everything renders on headless outputs inside it.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TS_ROOT="$(dirname "$HERE")"
TS_SANDBOX="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
TS_OUT="${TS_OUT:-$HOME/.cache/hyprbro/tmp/topshelf/out}"
SHOTS="${SHOTS:-$TS_OUT/shots}"
STATE="${XDG_RUNTIME_DIR:?}/topshelf-testbed.env"
LIVE_WL="${WAYLAND_DISPLAY:-}"
LIVE_SIG="${HYPRLAND_INSTANCE_SIGNATURE:-}"
REAL_HOME="$HOME"
LIVE_SESSION_BUS="${DBUS_SESSION_BUS_ADDRESS:-}"
LIVE_SYSTEM_BUS="${DBUS_SYSTEM_BUS_ADDRESS:-}"
mkdir -p "$TS_OUT" "$SHOTS"

log() { printf '[%(%H:%M:%S)T] testbed: %s\n' -1 "$*" >&2; }
die() { log "$*"; exit 1; }

load_state() { [ -r "$STATE" ] || die "not running (no $STATE)"; # shellcheck disable=SC1090
    . "$STATE"; }

# Environment for anything that runs inside the test session.
test_env() { # [extra VAR=VAL ...]
    local extra=() mode=() desktop=Hyprland
    if [[ ${1:-} == --exec ]]; then mode=(exec); shift; fi
    # a candidate shell built outside the source tree finds its assets through these (resource_paths.cpp)
    [ -n "${TB_NOCTALIA_BIN:-}" ] && extra=(NOCTALIA_APP_ASSETS_DIR="$TS_ROOT/../qoopa/assets" NOCTALIA_LIBRARY_ASSETS_DIR="$TS_ROOT/../qoopa/lib/assets")
    if [[ -n ${TB_SWAY:-} ]]; then
        desktop=sway
        extra+=(SWAYSOCK="$TB_SWAY" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2)
    fi
    "${mode[@]}" env -i "${extra[@]}" PATH="$TB_RUNTIME/bin:/usr/bin:/bin" LANG="${LANG:-C.UTF-8}" TERM="${TERM:-xterm-256color}" \
        HOME="$TS_SANDBOX" USER="${USER:-tester}" \
        XDG_CONFIG_HOME="$TS_SANDBOX/.config" XDG_DATA_HOME="$TS_SANDBOX/.local/share" \
        XDG_STATE_HOME="$TS_SANDBOX/.local/state" XDG_CACHE_HOME="$TS_SANDBOX/.cache" \
        XDG_RUNTIME_DIR="$TB_RUNTIME" XDG_DATA_DIRS="/usr/local/share:/usr/share" \
        XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP="$desktop" \
        DBUS_SESSION_BUS_ADDRESS="$TB_BUS" DBUS_SYSTEM_BUS_ADDRESS="$TB_SYSBUS" NOCTALIA_RFKILL_ROOT="$TB_RFKILL" \
        PIPEWIRE_RUNTIME_DIR="$TB_RUNTIME" PIPEWIRE_REMOTE=pipewire-0 PULSE_RUNTIME_PATH="$TB_RUNTIME/pulse" \
        PULSE_SERVER="unix:$TB_RUNTIME/pulse/native" \
        WAYLAND_DISPLAY="$TB_WL" HYPRLAND_INSTANCE_SIGNATURE="$TB_SIG" \
        TOPSHELF_TESTBED=1 TOPSHELF_ISLAND_OUTPUT="${TS_SWAY_OUTPUT:-TS-1}" TOPSHELF_FAKE_BATTERY="$TS_OUT/fake-bat/uevent" \
        NOCTALIA_IDLE_PROFILE="${TB_IDLE_PROFILE:-0}" "$@"
}

nested_ctl() {
    [[ -z ${TB_SWAY:-} ]] || die "Hyprland commands are unavailable on the software bed"
    XDG_RUNTIME_DIR="$TB_RUNTIME" hyprctl -i "$TB_SIG" "$@"; }

guard_test_display() {
    [ -n "${TB_WL:-}" ] || die "no nested display recorded"
    [[ ${TB_RUNTIME:-} == "$XDG_RUNTIME_DIR"/tb.???? && -d "$TB_RUNTIME" && ! -L "$TB_RUNTIME" ]] ||
        die "refusing: missing private test runtime"
    if [[ -n ${TB_SWAY:-} ]]; then
        [[ $TB_SWAY == "$XDG_RUNTIME_DIR"/sway-ipc.*.sock && -S $TB_SWAY &&
            $TB_WL == wayland-* && -S $TB_RUNTIME/$TB_WL && $TB_RUNTIME/$TB_WL -ef $XDG_RUNTIME_DIR/$TB_WL ]] ||
            die "refusing: missing private Sway display"
    else
        [ "$TB_SIG" != "$LIVE_SIG" ] || die "refusing: nested signature == live signature"
    fi
}

# ---- environment preflight: refuse to go on unless everything handed to the nested processes is the bed's own.
real_bus() { # ADDR: true when it is empty, the host's own bus, or a /run/dbus or /run/user/UID/bus socket
    [ -z "$1" ] && return 0
    [[ $1 =~ (/run/dbus|/var/run/dbus) ]] && return 0
    [[ $1 =~ /run/user/[0-9]+/bus($|,) ]] && return 0
    { [ -n "$LIVE_SESSION_BUS" ] && [ "$1" = "$LIVE_SESSION_BUS" ]; } && return 0
    { [ -n "$LIVE_SYSTEM_BUS" ] && [ "$1" = "$LIVE_SYSTEM_BUS" ]; } && return 0
    return 1
}
env_violations() { # WHO(launcher|shell): reads NAME=VALUE lines; prints each broken rule, fails if any
    local who=$1 line k v bad=() p
    declare -A E=()
    while IFS= read -r line; do k=${line%%=*}; v=${line#*=}; [[ $k =~ ^[A-Z_][A-Z0-9_]*$ ]] && E[$k]=$v; done
    real_bus "${E[DBUS_SYSTEM_BUS_ADDRESS]:-}" && bad+=("system bus is missing or the host's: ${E[DBUS_SYSTEM_BUS_ADDRESS]:-unset}")
    [[ ${E[DBUS_SYSTEM_BUS_ADDRESS]:-} == "$TB_SYSBUS" && $TB_SYSBUS == unix:path="$XDG_RUNTIME_DIR"/sysbus.??????/bus ]] ||
        bad+=("system bus is not the bed's own socket under $XDG_RUNTIME_DIR")
    real_bus "${E[DBUS_SESSION_BUS_ADDRESS]:-}" && bad+=("session bus is missing or the host's: ${E[DBUS_SESSION_BUS_ADDRESS]:-unset}")
    [ -n "$TB_BUS" ] && [ "${E[DBUS_SESSION_BUS_ADDRESS]:-}" = "$TB_BUS" ] || bad+=("session bus is not the bed's private one")
    [[ ${E[NOCTALIA_RFKILL_ROOT]:-} == "$TB_RFKILL" && $TB_RFKILL == "$XDG_RUNTIME_DIR"/sysbus.??????/rfkill ]] ||
        bad+=("NOCTALIA_RFKILL_ROOT is not the bed's fake tree: ${E[NOCTALIA_RFKILL_ROOT]:-unset}")
    [ "$TS_SANDBOX" != "$REAL_HOME" ] && [ "${E[HOME]:-}" = "$TS_SANDBOX" ] || bad+=("HOME is not the sandbox")
    [ "${E[XDG_RUNTIME_DIR]:-}" = "$TB_RUNTIME" ] && [[ $TB_RUNTIME == "$XDG_RUNTIME_DIR"/tb.???? ]] || bad+=("XDG_RUNTIME_DIR is not the bed's private runtime")
    for k in XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME; do
        [[ ${E[$k]:-} == "$TS_SANDBOX"/* ]] || bad+=("$k is outside the sandbox")
    done
    for k in PIPEWIRE_REMOTE PULSE_SERVER PIPEWIRE_RUNTIME_DIR PULSE_RUNTIME_PATH; do
        [ -z "${E[$k]:-}" ] || [[ ${E[$k]} == *"$TB_RUNTIME"* || ( $k == PIPEWIRE_REMOTE && ${E[$k]} != */* ) ]] || bad+=("$k points outside the bed: ${E[$k]}")
    done
    if [ "$who" = shell ]; then
        [ "${E[WAYLAND_DISPLAY]:-}" = "$TB_WL" ] && [ -n "$TB_WL" ] || bad+=("WAYLAND_DISPLAY is not the nested compositor's")
        if [[ -n ${TB_SWAY:-} ]]; then
            [[ ${E[SWAYSOCK]:-} == "$TB_SWAY" && -z ${E[HYPRLAND_INSTANCE_SIGNATURE]:-} ]] || bad+=("wrong Sway socket or signature")
        else
            [ "${E[HYPRLAND_INSTANCE_SIGNATURE]:-}" = "$TB_SIG" ] && [ -n "$TB_SIG" ] || bad+=("HYPRLAND_INSTANCE_SIGNATURE is not the nested compositor's")
            [ -z "$LIVE_SIG" ] || [ "${E[HYPRLAND_INSTANCE_SIGNATURE]:-}" != "$LIVE_SIG" ] || bad+=("HYPRLAND_INSTANCE_SIGNATURE is the host's")
        fi
    fi
    for p in "${bad[@]}"; do log "environment check ($who): $p"; done
    [ ${#bad[@]} -eq 0 ]
}
bed_abort() { # MSG: tear down whatever exists and leave non-zero
    log "refusing to run: $*"
    [ -r "$STATE" ] && stop
    # shellcheck disable=SC2086
    [ -n "${EARLY_PIDS:-}" ] && kill $EARLY_PIDS 2>/dev/null
    [[ ${TB_RUNTIME:-} == "$XDG_RUNTIME_DIR"/tb.???? ]] && rm -rf -- "$TB_RUNTIME"
    exit 1
}

preflight() {
    command -v dbus-run-session >/dev/null || die "dbus-run-session missing"
    [ -n "$LIVE_WL" ] || die "no parent Wayland display"
    [[ -z ${TB_SWAY:-} ]] || return 0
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
    # the Top Shelf plugin from this worktree (symlink -> hot reload while editing); nothing else is installed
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
EOF
}

write_profile() { # current | hud | island | cockpit | FILE
    local p=$1 cfg="$TS_SANDBOX/.config/noctalia"
    cp -f "$TS_ROOT/../core/base/noctalia/config.toml" "$cfg/config.toml" || die "public baseline config missing"
    if [[ -n ${TB_SWAY:-} ]]; then
        # A software bed has one explicitly sized output, independent of the private and public rig fixtures.
        local mode="${TS_SCREEN%@*}" scale="${TS_SCREEN#*@}" battery="${TS_TEST_BATTERY:-true}"
        [[ $mode =~ ^[0-9]+x[0-9]+$ && $scale =~ ^[0-9]+([.][0-9]+)?$ && $battery =~ ^(true|false)$ ]] ||
            die "bad software display or battery fixture"
        cat > "$TS_OUT/sway-rig.json" <<RIG || die "cannot configure the software output"
{"schema":1,"power":{"battery":$battery},"rapl":{"readable":true},"monitors":[
 {"connector":"HEADLESS-1","internal":true,"preferred_mode":"$mode","scale":$scale}]}
RIG
        TB_RIG="$TS_OUT/sway-rig.json"
    fi
    rm -f "$cfg/topshelf.toml"
    case "$p" in
        current) ;;
        hud|island|cockpit|arcade|neon)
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
# The private-parent backend uses a second jail. Its first user namespace maps us to
# root so we may mount, the second maps us back to our own uid, so files and sockets keep their owner.
jail_enter() { # ARGS of `start`: re-exec this script inside the jail
    command -v unshare >/dev/null || die "unshare is missing; the bed will not run without its jail"
    local parent=$LIVE_WL uid gid
    uid=$(id -u); gid=$(id -g)
    [[ $parent == "$HYPRBRO_TEST_RUNTIME"/* ]] || die "requires a private test parent"
    [ -S "$parent" ] || die "no parent Wayland socket ($parent)"
    : > "$XDG_RUNTIME_DIR/parent-wayland"
    # user + mount + NET namespace. Order matters: a fresh sysfs is mounted FIRST (the host's /sys lists the host's NICs;
    # one mounted inside the new net namespace lists only its own), then everything else is masked over it. ALL of /run is
    # a fresh tmpfs: besides the system bus and the owner's runtime dir it holds host service sockets that work across a
    # network namespace (systemd-resolved does real DNS lookups for the jail; NetworkManager, wpa_supplicant, avahi,
    # cups, udev, sshd). Only /run/dbus and /run/user/UID are recreated, empty. Display card nodes are masked (render
    # nodes stay: they cannot change what a screen shows).
    exec unshare --user --map-root-user --mount --net sh -c '
        set -e
        uid=$1 gid=$2 script=$3 parent=$4 target=$5; shift 5
        mount -t sysfs sysfs /sys
        mount --bind "$parent" "$target"
        mount -t tmpfs -o mode=755 none /run
        mkdir -p /run/dbus "/run/user/$uid"
        [ -d /tmp/.X11-unix ] && mount -t tmpfs -o ro none /tmp/.X11-unix
        for d in /dev/snd /dev/input /dev/bus/usb /sys/class/rfkill /sys/class/backlight /sys/class/leds; do
            [ -d "$d" ] && { mount -t tmpfs -o ro none "$d" || exit 3; }
        done
        for f in /dev/rfkill /dev/uinput /dev/hidraw* /dev/video* /dev/dri/card*; do
            [ -e "$f" ] && { mount --bind /dev/null "$f" || exit 3; }
        done
        exec unshare --user --map-user="$uid" --map-group="$gid" env TB_JAILED=1 TB_JAIL_UID="$uid" bash "$script" start "$@"
    ' _ "$uid" "$gid" "$HERE/testbed.sh" "$parent" "$XDG_RUNTIME_DIR/parent-wayland" "$@"
}
jail_checks() { # inside the jail: what the host would have offered must be gone; one line per group that passes
    local uid d f i leak
    uid=$(id -u)
    [ "$uid" = "${TB_JAIL_UID:-x}" ] || die "uid mapping inside the jail is wrong ($uid)"
    log "jail: uid mapping ok (uid $uid is our own inside the user namespaces)"
    if [[ -n ${TB_SWAY:-} ]]; then
        [[ -f /run/.hyprbro-test-jail && -z $(head -1 /run/.hyprbro-test-jail) &&
            $(stat -f -c %T /sys) == tmpfs && -z $(ls -A /sys) && ! -e /dev/dri ]] ||
            die "software session requires default guard and empty sysfs"
        [[ $XDG_RUNTIME_DIR == "$HYPRBRO_TEST_RUNTIME"/sw.???? &&
            $LIVE_WL == "$XDG_RUNTIME_DIR"/wayland-* && -S $LIVE_WL &&
            $TB_SWAY == "$XDG_RUNTIME_DIR"/sway-ipc.*.sock && -S $TB_SWAY ]] ||
            die "missing private software compositor"
        [[ $(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) == lo ]] || die "expected only loopback"
    else
        for i in $(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) $(ls /sys/class/net 2>/dev/null); do
            [ "$i" = lo ] || die "network interface '$i' exists inside the jail (only lo allowed)"
        done
        [ -e /sys/class/net/lo ] || die "/sys/class/net does not show the jail's own network namespace"
    fi
    log "jail: network interfaces: only lo"
    for f in /dev/dri/card*; do
        [ -e "$f" ] || continue
        [ "$(stat -Lc '%t:%T' "$f")" = "1:3" ] || die "display node $f is not masked inside the jail"
    done
    for f in /dev/dri/by-path/*; do
        [ -e "$f" ] || continue
        case $(readlink -f "$f") in /dev/dri/card*) [ "$(stat -Lc '%t:%T' "$f")" = "1:3" ] || die "$f reaches an unmasked display node" ;; esac
    done
    log "jail: /dev/dri/card* masked ($(ls /dev/dri/card* 2>/dev/null | wc -l) nodes)"
    [ ! -e /run/dbus/system_bus_socket ] || die "/run/dbus/system_bus_socket is visible inside the jail"
    leak=$(find /run -type s -print -quit) || die "cannot verify /run"
    [ -z "$leak" ] || die "host sockets visible under /run inside the jail: $leak"
    log "jail: no host sockets under /run (0 found)"
    [ ! -e /run/systemd/resolve/io.systemd.Resolve ] || die "the host resolver socket is visible inside the jail"
    log "jail: no resolver socket (/run/systemd/resolve/io.systemd.Resolve absent)"
    for f in wayland-0 wayland-1 pipewire-0 bus; do
        [ ! -e "/run/user/$uid/$f" ] || die "/run/user/$uid/$f is visible inside the jail"
    done
    [ -z "$(ls -A "/run/user/$uid" 2>/dev/null)" ] || die "/run/user/$uid is not empty inside the jail"
    log "jail: /run/user/$uid empty at start"
    if [ -d /tmp/.X11-unix ]; then [ -z "$(ls -A /tmp/.X11-unix 2>/dev/null)" ] || die "host X11 sockets visible"; fi
    for d in /dev/snd /dev/input /dev/bus/usb /sys/class/rfkill /sys/class/backlight /sys/class/leds; do
        [ ! -d "$d" ] || [ -z "$(ls -A "$d" 2>/dev/null)" ] || die "host $d is visible inside the jail"
    done
    for f in /dev/rfkill /dev/uinput /dev/hidraw* /dev/video*; do
        [ -e "$f" ] || continue
        [ "$(stat -Lc '%t:%T' "$f")" = "1:3" ] || die "host $f is not masked inside the jail"
    done
    log "jail: devices masked (rfkill, uinput, hidraw*, video*) and snd/input/usb/backlight/leds/rfkill empty"
    if [[ -n ${TB_SWAY:-} ]]; then
        log "jail: software output only, no parent, empty sysfs and no DRM devices"
        return
    fi
    [ -S "$XDG_RUNTIME_DIR/parent-wayland" ] || die "the parent Wayland socket mount is missing"
    log "jail: only display carried in: the private Wayland parent (bind mount)"
}

start() {
    local profile=cockpit two=0
    TB_SWAY=""
    if [[ ${TS_SWAY_OUTPUT:-} == HEADLESS-1 ]]; then
        TB_SWAY=${SWAYSOCK:?missing private compositor}
        TB_JAIL_UID=$UID
    else
        [ -n "${TB_JAILED:-}" ] || jail_enter "$@"
    fi
    jail_checks
    TB_NOCTALIA_BIN="${TS_NOCTALIA_BIN:-}"
    while [ $# -gt 0 ]; do case "$1" in
        --profile) profile=$2; shift ;; --two) two=1 ;; *) die "unknown arg $1" ;; esac; shift; done
    [ -e "$STATE" ] && die "already running? ($STATE) - run: $0 stop"
    [[ -z $TB_SWAY || $two == 0 ]] || die "software bed has one output"
    preflight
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

    # 1b. private SYSTEM bus: its own dbus-daemon and socket in the short private runtime, so nothing the bed starts can
    # reach the host's BlueZ, NetworkManager or UPower. TS_SYSTEM_BUS=FILE receives the address.
    local sysdir sysconf syspid
    sysdir=$(mktemp -d "$XDG_RUNTIME_DIR/sysbus.XXXXXX") || die "cannot create the system bus dir"
    sysconf="$sysdir/bus.conf"
    cat > "$sysconf" <<CONF
<busconfig><type>session</type><listen>unix:path=$sysdir/bus</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>
CONF
    setsid dbus-daemon --config-file "$sysconf" --nofork --nopidfile >/dev/null 2>&1 < /dev/null &
    syspid=$!
    for _ in $(seq 50); do [ -S "$sysdir/bus" ] && break; sleep 0.1; done
    [ -S "$sysdir/bus" ] || { kill "$syspid" "$buspid" 2>/dev/null; die "private system bus did not come up"; }
    TB_SYSBUS="unix:path=$sysdir/bus"; TB_SYSDIR=$sysdir; TB_SYSPID=$syspid; EARLY_PIDS="$buspid $syspid"
    # fake rfkill tree: <root>/class/rfkill/rfkill0/{index,type,soft,hard}; the shell appends its requests to <root>/dev-rfkill.log
    TB_RFKILL="$sysdir/rfkill"
    mkdir -p "$TB_RFKILL/class/rfkill/rfkill0"
    printf '0\n' > "$TB_RFKILL/class/rfkill/rfkill0/index"; printf 'bluetooth\n' > "$TB_RFKILL/class/rfkill/rfkill0/type"
    printf '0\n' > "$TB_RFKILL/class/rfkill/rfkill0/soft"; printf '0\n' > "$TB_RFKILL/class/rfkill/rfkill0/hard"
    : > "$TB_RFKILL/dev-rfkill.log"
    if [ -n "${TS_SYSTEM_BUS:-}" ]; then
        printf '%s' "$TB_RFKILL" > "$TS_SYSTEM_BUS.rfkill" || bed_abort "cannot write fake rfkill path"
        printf '%s' "$TB_SYSBUS" > "$TS_SYSTEM_BUS" || bed_abort "cannot write system bus address"
    fi

    # 2. nested Hyprland: a Wayland client of the parent display with its window output disabled (no window, no
    # live hyprctl); started from env -i with the sandbox HOME, its PID recorded before exec
    TB_RUNTIME=$(mktemp -d "$XDG_RUNTIME_DIR/tb.XXXX") || { kill "$buspid" "$syspid" 2>/dev/null; die "cannot create test runtime"; }
    if [[ -n $TB_NOCTALIA_BIN ]]; then
        [[ $TB_NOCTALIA_BIN == /* && -x $TB_NOCTALIA_BIN ]] || bed_abort "candidate shell must be an absolute executable"
        mkdir "$TB_RUNTIME/bin" && ln -s "$TB_NOCTALIA_BIN" "$TB_RUNTIME/bin/noctalia" || bed_abort "cannot pin the panel's msg client"
    fi
    local hpid=""
    if [[ -n $TB_SWAY ]]; then
        TB_WL=${LIVE_WL##*/}; TB_SIG=""
        ln -s "$LIVE_WL" "$TB_RUNTIME/$TB_WL" || bed_abort "cannot link private display"
    else
        local parent_display="$XDG_RUNTIME_DIR/parent-wayland"   # the jail's private parent socket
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
    DBUS_SYSTEM_BUS_ADDRESS="$TB_SYSBUS" NOCTALIA_RFKILL_ROOT="$TB_RFKILL" \\
    HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \\
    nice -n 10 Hyprland -c "$TS_OUT/nested-hidden.lua" > "$TS_OUT/hyprland.stdout" 2>&1 < /dev/null
LAUNCH
        chmod 700 "$launcher"
        env_violations launcher < <(grep -oE '\b[A-Z_]+="[^"]*"' "$launcher" | tr -d '"') || bed_abort "the nested launcher's environment is not private"
        setsid "$launcher" >/dev/null 2>&1 < /dev/null &
        for _ in $(seq 50); do [ -s "$pidfile" ] && break; sleep 0.1; done
        hpid=$(cat "$pidfile" 2>/dev/null)
        [ -n "$hpid" ] || { kill "$buspid" "$syspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested launcher did not start"; }
        local line=""
        for _ in $(seq 100); do
            line=$(instances | awk -v pid="$hpid" '$2 == pid { print $1, $3 }')
            [ -n "$line" ] && break
            kill -0 "$hpid" 2>/dev/null || { kill "$buspid" "$syspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested Hyprland died: $(tail -5 "$TS_OUT/hyprland.stdout")"; }
            sleep 0.1
        done
        read -r TB_SIG TB_WL <<<"$line"
        [ -n "$TB_SIG" ] || { kill "$hpid" "$buspid" "$syspid" 2>/dev/null; rm -rf -- "$TB_RUNTIME"; die "nested instance never appeared"; }
    fi
    printf 'TB_NOCTALIA_BIN=%q\nTB_SYSBUS=%q\nTB_RFKILL=%q\nTB_SYSDIR=%q\nTB_SYSPID=%s\nTB_BUS=%q\nTB_BUSPID=%s\nTB_HPID=%s\nTB_SIG=%s\nTB_WL=%s\nTB_PROFILE=%s\nTB_RUNTIME=%q\n' \
        "$TB_NOCTALIA_BIN" "$TB_SYSBUS" "$TB_RFKILL" "$TB_SYSDIR" "$TB_SYSPID" "$TB_BUS" "$buspid" "$hpid" "$TB_SIG" "$TB_WL" "$profile" "$TB_RUNTIME" > "$STATE"
    printf 'TB_SWAY=%q\n' "$TB_SWAY" >> "$STATE"
    guard_test_display
    tag_record "$buspid" "$TB_SYSPID" ${hpid:+"$hpid"}
    EARLY_PIDS="$hpid $buspid $TB_SYSPID"
    test_env env | env_violations shell || bed_abort "the shell's environment is not private"
    if [[ -z $TB_SWAY ]]; then
        for _ in $(seq 50); do nested_ctl monitors 2>/dev/null | grep -q '^Monitor' && break; sleep 0.1; done
        nested_ctl output create headless TS-1 >/dev/null
        [ "$two" = 1 ] && nested_ctl output create headless TS-2 >/dev/null
        sleep 0.4
        nested_ctl dispatch 'hl.dsp.focus({ monitor = "TS-1" })' >/dev/null
    fi

    # 2b. the private PipeWire graph (no ALSA or Bluetooth monitors: wireplumber's policy profile only)
    mkdir -p "$TB_RUNTIME/pulse"; chmod 700 "$TB_RUNTIME/pulse"
    local apids=""
    for c in "pipewire" "wireplumber --profile=policy" "pipewire-pulse"; do
        # shellcheck disable=SC2086
        test_env --exec setsid nice -n 10 $c > "$TS_OUT/${c%% *}.log" 2>&1 < /dev/null &
        apids="$apids $!"
        [ "$c" = pipewire ] && for _ in $(seq 50); do [ -S "$TB_RUNTIME/pipewire-0" ] && break; sleep 0.1; done
    done
    for _ in $(seq 50); do [ -S "$TB_RUNTIME/pulse/native" ] && break; sleep 0.1; done
    echo "TB_AUDIO_PIDS=\"$apids\"" >> "$STATE"
    # shellcheck disable=SC2086
    tag_record $apids
    EARLY_PIDS="$EARLY_PIDS $apids"
    [ -S "$TB_RUNTIME/pulse/native" ] || bed_abort "the private PipeWire graph did not come up"

    # 3. the test Noctalia
    test_env --exec setsid nice -n 10 "${TS_NOCTALIA_BIN:-noctalia}" > "$TS_OUT/noctalia.stdout" 2>&1 < /dev/null &
    echo "TB_NPID=$!" >> "$STATE"
    tag_record "$!"
    sleep 0.7   # exec done: what the running shell really received
    [ -r "/proc/$!/environ" ] || bed_abort "cannot verify the running shell environment"
    tr '\0' '\n' < "/proc/$!/environ" | env_violations shell || bed_abort "the running shell's /proc environment is not private"
    for _ in $(seq 80); do [ -S "$TB_RUNTIME/noctalia-$TB_WL.sock" ] && break; sleep 0.1; done
    [ -S "$TB_RUNTIME/noctalia-$TB_WL.sock" ] || bed_abort "missing private test shell socket"
    log "up: ${TB_SIG:-HEADLESS-1} on $TB_WL, private bus pid $buspid, profile $profile"
}

stop() {
    [ -r "$STATE" ] || { log "not running"; return 0; }
    load_state
    if [ -n "${TB_RUNTIME:-}" ]; then guard_test_display; fi
    # graceful first: Noctalia's shutdown stops plugin streams; give it up to 5 s before the compositor goes away
    if [ -n "${TB_NPID:-}" ] && tagged_alive "$TB_NPID" && kill "$TB_NPID" 2>/dev/null; then
        for _ in $(seq 50); do tagged_alive "$TB_NPID" || break; sleep 0.1; done
    fi
    if [[ -n $TB_HPID ]] && tagged_alive "$TB_HPID"; then
        nested_ctl dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 30); do tagged_alive "$TB_HPID" || break; sleep 0.1; done
    fi
    # Include the dbus-run-session holder and all its children in the group sweep.
    local rc=0
    sweep_orphans
    reap_tagged || rc=1
    if [[ ${TB_SYSDIR:-} == "$XDG_RUNTIME_DIR"/sysbus.?????? ]]; then
        sleep 0.2
        rm -f -- "$TB_SYSDIR/bus" "$TB_SYSDIR/bus.conf" "$TB_SYSDIR/rfkill/dev-rfkill.log" \
            "$TB_SYSDIR"/rfkill/class/rfkill/rfkill0/{index,type,soft,hard}
        rmdir -- "$TB_SYSDIR"/rfkill/class/rfkill/rfkill0 "$TB_SYSDIR"/rfkill/class/rfkill "$TB_SYSDIR"/rfkill/class \
            "$TB_SYSDIR/rfkill" "$TB_SYSDIR" 2>/dev/null
    fi
    local d="${TB_RUNTIME:-$XDG_RUNTIME_DIR}/hypr/$TB_SIG"; [ -f "$d/hyprland.log" ] && cp -f "$d/hyprland.log" "$TS_OUT/hyprland.log"
    if [[ ${TB_RUNTIME:-} == "$XDG_RUNTIME_DIR"/tb.???? ]]; then
        rm -rf -- "$TB_RUNTIME"
    fi
    rm -f "$STATE"
    [ "$rc" -eq 0 ] && log "stopped" || log "stopped, but see the FAIL above"
    return "$rc"
}

# Every long-lived process the bed starts is recorded as PID:STARTTIME in $STATE (TB_TAGS) and runs as its own session
# leader (setsid), so its whole process group is the bed's. stop kills exactly those groups (never a reused PID: the
# start time must match) and then verifies none is left; anything left is a FAIL.
tag_record() { # PID...
    local p st
    for p in "$@"; do
        st=$(sed 's/^.*) //' "/proc/$p/stat" 2>/dev/null | awk '{print $20}')
        [ -n "$st" ] && printf 'TB_TAGS="${TB_TAGS:-} %s:%s"\n' "$p" "$st" >> "$STATE"
    done
}
tag_alive() { # TAG
    local cur
    # Like the shared subreaper, count only live processes. A zombie cannot own a socket or run code.
    cur=$(sed 's/^.*) //' "/proc/${1%%:*}/stat" 2>/dev/null | awk '$1 != "Z" {print $20}')
    [ -n "$cur" ] && [ "$cur" = "${1#*:}" ]
}
tagged_alive() {
    local t
    for t in ${TB_TAGS:-}; do
        [[ ${t%%:*} == "$1" ]] || continue
        tag_alive "$t"
        return
    done
    return 1
}
reap_tagged() {
    local t sig left="" groups
    for sig in TERM KILL; do
        for t in ${TB_TAGS:-}; do
            tag_alive "$t" || continue
            kill -"$sig" -- "-${t%%:*}" 2>/dev/null; kill -"$sig" "${t%%:*}" 2>/dev/null
        done
        sleep 0.8
    done
    for t in ${TB_TAGS:-}; do tag_alive "$t" && left="$left $t"; done
    [ -z "$left" ] || { log "FAIL: bed processes left over (pid:start):$left"; return 1; }
    # A group can outlive its leader. Verify all members in the private PID namespace.
    groups=$(python3 -I - "${TB_TAGS:-}" <<'PYTHON'
from pathlib import Path
import sys
leaders = {tag.split(":")[0] for tag in sys.argv[1].split()}
for stat in Path("/proc").glob("[0-9]*/stat"):
    try:
        state, parent, group, *_ = stat.read_bytes().rsplit(b") ", 1)[1].split()
    except (FileNotFoundError, ProcessLookupError):
        continue
    if state != b"Z" and group.decode() in leaders:
        print(stat.parent.name, "in group", group.decode())
PYTHON
    ) || { log "FAIL: could not verify the bed's process groups"; return 1; }
    [[ -z $groups ]] || { log "FAIL: live group members $groups"; return 1; }
    return 0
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
    if [[ -n ${TB_SWAY:-} && $out == TS-1 ]]; then out=HEADLESS-1; fi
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
    msg) load_state; guard_test_display; test_env "${TB_NOCTALIA_BIN:-noctalia}" msg "$@" ;;
    focus) load_state; guard_test_display
        if [[ -n ${TB_SWAY:-} ]]; then
            [[ ${1:-TS-1} == TS-1 || $1 == HEADLESS-1 ]] || die "only HEADLESS-1 exists"
            exit 0
        fi
        nested_ctl dispatch "hl.dsp.focus({ monitor = \"${1:-TS-1}\" })" >/dev/null ;;
    hc) load_state; guard_test_display; nested_ctl "$@" ;;
    run) load_state; guard_test_display; test_env "$@" ;;
    bg) load_state; guard_test_display; test_env --exec setsid "$@" >/dev/null 2>&1 < /dev/null &
        echo "TB_EXTRA_PIDS=\"${TB_EXTRA_PIDS:-} $!\"" >> "$STATE"; tag_record "$!" ;;
    log) tail -n "${1:-40}" "$TS_SANDBOX/.cache/noctalia/noctalia.log" ;;
    *) die "unknown command $cmd" ;;
esac
