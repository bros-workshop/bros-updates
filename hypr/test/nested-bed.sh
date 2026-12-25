#!/usr/bin/env bash
# testguard: not-an-entry-point (a library; source it from a guarded test)
# nested-bed.sh - a sourceable library: a NESTED Hyprland "bed" for testing the BrOS desktop config.
#
# A test uses it like this (the guard line first, as docs/TEST-GUARD.md says):
#     . "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
#     . "$(dirname "$0")/nested-bed.sh"
#     bed_init "$@"      # re-runs the test inside the namespace jail; returns only inside it
#     bed_home           # sandbox HOME with what a FRESH `bro install` leaves in ~/.config/hypr, plus stubs
#     bed_start          # Hyprland -c on that config, one headless output BED-1, focused
#     bed_ctl binds      # hyprctl scoped to the nested instance only
#     bed_probe chord SUPER+P
#     bed_stop
# Run it only through:
#     nested-run --limit 600 -- nice -n 15 ionice -c3 \
#         tools/testguard run bash hypr/test/<test>.sh
#
# Safety, in layers:
#   1. tools/testguard: HOME, XDG_* and the runtime dir are a disposable sandbox (bed_init re-checks).
#   2. A user+mount+network namespace jail: a fresh tmpfs over ALL of /run (only an empty /run/dbus and
#      /run/user/<uid> rebuilt), so no host socket exists for anything in the bed: not the system bus, the owner's
#      live Wayland socket, session bus or PipeWire, nor host services such as systemd-resolved (bed_init fails the
#      run if any socket is found under /run). Network is lo only; display card nodes are /dev/null.
#      The one exception is the parent Wayland socket, bind-mounted as $RT/parent-wayland and given to the nested
#      Hyprland process ONLY (it must have a parent to start); its window output on it is disabled.
#   3. Every process of the bed starts under `env -i` with sandbox values only (never the inherited
#      WAYLAND_DISPLAY / HYPRLAND_INSTANCE_SIGNATURE / DBUS_* / XDG_RUNTIME_DIR from the live session).
#   4. Every system tool (bro, systemctl, sudo, pacman, notify-send, ...) is a logging stub first on PATH.
#   5. hyprctl is only ever called as `hyprctl -i <nested signature>` with the private runtime dir.
#   6. A trap kills everything the bed started; a canary reports real config files modified during the run.

BED_LIB_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BED_REPO=$(cd "$BED_LIB_DIR/../.." && pwd)

BED_PIDS=()      # pids this bed started (compositor and probes), reaped by the trap
BED_HPID=""      # the nested compositor
BED_SIG=""       # its instance signature
BED_WL=""        # its Wayland socket name (inside $BED_RT)
BED_LAST_PID=""  # pid of the last bed_probe_bg
BED_NSTART=0

bed_log() { printf '[%(%H:%M:%S)T] bed: %s\n' -1 "$*" >&2; }
bed_die() { printf 'bed: FATAL: %s\n' "$*" >&2; exit 3; }

# bed_wait SECONDS cmd...: poll every 0.1 s until cmd succeeds
bed_wait() {
    local n=$(( $1 * 10 )) i
    shift
    for ((i = 0; i < n; i++)); do
        "$@" && return 0
        sleep 0.1
    done
    return 1
}

# ----------------------------------------------------------------------------------------------- bed_init
# Must be called as `bed_init "$@"` from the test script itself. The first time it runs it never returns: it
# re-executes that script inside the jail. The second time (BED_INNER=1) it checks the jail and returns.
bed_init() {
    local script
    script=$(realpath -- "${BASH_SOURCE[1]}") || bed_die "cannot resolve the calling script"

    # 1. under tools/testguard (its sandbox and short runtime dir), and the runtime dir is that sandbox's
    [ -n "${HYPRBRO_TEST_SANDBOX:-}" ] && [ -n "${HYPRBRO_TEST_RUNTIME:-}" ] || {
        echo "bed: not running under tools/testguard run" >&2
        exit 3
    }
    BED_RT=${XDG_RUNTIME_DIR:?}
    [ "$(realpath -m "$BED_RT")" = "$(realpath -m "$HYPRBRO_TEST_RUNTIME")" ] || bed_die "XDG_RUNTIME_DIR is not the guarded runtime dir"
    [ "$BED_RT" != "/run/user/$(id -u)" ] || bed_die "refusing the real runtime dir"
    case $(realpath -m "$BED_RT") in
        /run/user/*|/run/dbus*) bed_die "the sandbox runtime dir must not be under /run/user" ;;
    esac
    BED_UID=$(id -u)
    local gid
    gid=$(id -g)

    # 2. the namespace jail: re-exec the calling script inside it. The ONLY host socket carried in is the parent
    # Wayland display, bind-mounted to $BED_RT/parent-wayland: Hyprland 0.57.2 has no headless-only mode (aquamarine's
    # headless backend has no allocator of its own), so the nested compositor needs a parent to start. Its window
    # output is disabled (bed_home) so nothing is ever mapped there. System bus, session bus, PipeWire stay hidden.
    if [ -z "${BED_INNER:-}" ]; then
        command -v unshare >/dev/null || bed_die "unshare missing"
        local parent=${WAYLAND_DISPLAY:-}
        case $parent in /*) ;; ?*) parent=/run/user/$BED_UID/$parent ;; esac
        [ -S "$parent" ] || bed_die "no parent Wayland socket (WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-unset})"
        : > "$BED_RT/parent-wayland"
        # user + mount + NET namespace (the bed needs no network). Order matters: a fresh sysfs first (one mounted inside
        # the new net namespace lists only its own interfaces; the test guard's jail refuses one, and an empty
        # /sys/class/net does the same there), then the parent socket bind (it lives under the private
        # runtime dir /tmp/hbt-*, not under /run), then a fresh tmpfs over ALL of /run: besides the system bus and the
        # owner's runtime dir, /run holds host service sockets that work across a network namespace (systemd-resolved
        # did real DNS lookups for another lane's jail on 2026-12-13; NetworkManager, wpa_supplicant, avahi, cups,
        # udev, sshd). Only /run/dbus and /run/user/<uid> are rebuilt, empty. X11 sockets are masked, and every
        # display card node (/dev/dri/card*) becomes /dev/null; render nodes stay (they cannot change any screen).
        exec unshare --user --map-root-user --mount --net sh -c \
            'u=$1; g=$2; par=$3; tgt=$4; shift 4
             mount -t sysfs sysfs /sys 2>/dev/null || mount -t tmpfs none /sys/class/net || exit 3
             mount --bind "$par" "$tgt" || exit 3
             mount -t tmpfs -o mode=755 none /run || exit 3
             mkdir -p /run/dbus "/run/user/$u" || exit 3
             if [ -d /tmp/.X11-unix ]; then mount -t tmpfs -o ro none /tmp/.X11-unix || exit 3; fi
             for f in /dev/dri/card*; do [ -e "$f" ] && { mount --bind /dev/null "$f" || exit 3; }; done
             exec unshare --user --map-user="$u" --map-group="$g" env BED_INNER=1 BED_UID="$u" "$@"' \
            _ "$BED_UID" "$gid" "$parent" "$BED_RT/parent-wayland" bash "$script" "$@"
        bed_die "could not enter the namespace jail"
    fi

    # 3. inside the jail: what the host would have offered must be gone
    [ "$(id -u)" = "${BED_UID:-x}" ] || bed_die "uid mapping inside the jail is wrong ($(id -u))"
    if test -S /run/dbus/system_bus_socket; then bed_die "/run/dbus/system_bus_socket still exists inside the jail"; fi
    [ ! -e /run/dbus/system_bus_socket ] || bed_die "/run/dbus/system_bus_socket still exists inside the jail"
    for f in wayland-0 wayland-1 pipewire-0 bus; do
        [ ! -e "/run/user/$BED_UID/$f" ] || bed_die "/run/user/$BED_UID/$f still exists inside the jail"
    done
    [ -z "$(ls -A "/run/user/$BED_UID" 2>/dev/null)" ] || bed_die "/run/user/$BED_UID is not empty inside the jail"
    # no socket of any kind under /run (resolved, NetworkManager, wpa_supplicant, avahi, cups, udev, varlink, sshd...)
    local leak
    leak=$(find /run -type s 2>/dev/null | head -3)
    [ -z "$leak" ] || bed_die "host sockets visible under /run inside the jail: $leak"
    [ ! -e /run/systemd/resolve/io.systemd.Resolve ] || bed_die "the host resolver socket is visible inside the jail"
    if [ -d /tmp/.X11-unix ] && [ -n "$(ls -A /tmp/.X11-unix 2>/dev/null)" ]; then bed_die "host X11 sockets visible inside the jail"; fi
    # network: nothing but lo
    local i
    for i in $(awk -F: 'NR > 2 { gsub(/ /, "", $1); print $1 }' /proc/net/dev) $(ls /sys/class/net 2>/dev/null); do
        [ "$i" = lo ] || bed_die "network interface '$i' exists inside the jail (only lo allowed)"
    done
    # display hardware: every card node is /dev/null (1:3)
    for i in /dev/dri/card*; do
        [ -e "$i" ] || continue
        [ "$(stat -Lc '%t:%T' "$i")" = "1:3" ] || bed_die "display node $i is not masked inside the jail"
    done
    bed_log "jail: no socket under /run ($(find /run -type s 2>/dev/null | wc -l) found), network = lo only, card nodes masked"
    [ -S "$BED_RT/parent-wayland" ] || bed_die "the parent Wayland socket was not carried into the jail"
    [ -z "$(ls -A "$BED_RT/hypr" 2>/dev/null)" ] || bed_die "the private runtime dir already holds a Hyprland instance"
    for tool in Hyprland hyprctl jq cc wayland-scanner pkg-config unshare; do
        command -v "$tool" >/dev/null || bed_die "missing tool $tool"
    done

    # nothing of the live session may leak into this shell or its children
    unset WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE DBUS_SESSION_BUS_ADDRESS DISPLAY XDG_SESSION_ID \
        XDG_SESSION_TYPE XDG_CURRENT_DESKTOP XDG_SEAT SWAYSOCK I3SOCK
    export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$BED_RT/no-system-bus"

    # the canary: a marker file now; at the end, `find -newer` lists only real config files changed during the run
    # (nothing is listed or read otherwise)
    BED_REAL_HOME=$(getent passwd "$BED_UID" | cut -d: -f6)
    BED_CANARY_DIR=$HYPRBRO_TEST_SANDBOX/bed-canary
    mkdir -p "$BED_CANARY_DIR"
    : > "$BED_CANARY_DIR/start"

    trap 'rc=$?; bed__cleanup; exit $rc' EXIT
    trap 'exit 130' INT TERM
}

# real paths that nothing in the bed may change (the state dir is left out: the live desktop writes it)
bed__canary_paths() {
    printf '%s\n' "$BED_REAL_HOME/.config/hypr" "$BED_REAL_HOME/.config/hyprbro" "$BED_REAL_HOME/.config/noctalia" \
        "$BED_REAL_HOME/.local/bin" "$BED_REAL_HOME/.local/lib/hyprbro"
}

# bed_canary_check: succeeds when nothing under the real config paths was modified since bed_init
bed_canary_check() {
    local p changed=""
    while IFS= read -r p; do
        [ -e "$p" ] || continue
        changed+=$(find "$p" -newer "$BED_CANARY_DIR/start" -not -path '*/__pycache__*' -print 2>/dev/null | head -5)
    done < <(bed__canary_paths)
    [ -z "$changed" ] && return 0
    printf 'bed: canary: changed during the run (could be the live desktop itself):\n%s\n' "$changed" >&2
    return 1
}

# ----------------------------------------------------------------------------------------------- bed_home
# Builds $BED (under the guarded sandbox): a HOME whose ~/.config/hypr is what a fresh install leaves
# (core/hooks/install, "loader + dirs" and "base config"), the XDG dirs, and the stubs.
bed_home() {
    BED=$HYPRBRO_TEST_SANDBOX/bed
    case $(realpath -m "$BED") in "$(realpath -m "$HYPRBRO_TEST_SANDBOX")"/*) ;; *) bed_die "BED is outside the sandbox" ;; esac
    rm -rf -- "${BED:?}"
    BED_HOME=$BED/home
    BED_CFG=$BED_HOME/.config
    BED_HYPR=$BED_CFG/hypr
    BED_STATE=$BED_HOME/.local/state
    BED_BIN=$BED/stubs
    BED_LOG=$BED/stub.log
    mkdir -p "$BED_HYPR/hyprbro" "$BED_HYPR/local" "$BED_HYPR/config" "$BED_HYPR/scripts" "$BED_HYPR/shaders" \
        "$BED_CFG/hyprbro" "$BED_CFG/noctalia" "$BED_STATE/hyprbro/reload" "$BED_HOME/.local/share" \
        "$BED_HOME/.local/bin" "$BED_HOME/.cache" "$BED_BIN" "$BED/logs" "$BED/build"
    : > "$BED_LOG"

    # what core/hooks/install puts there (hypr/ of the worktree is $src)
    local src=$BED_REPO/hypr f
    cp "$src/hyprland.lua" "$src/hyprbro.lua" "$BED_HYPR/"
    for f in "$src"/config/*.lua "$src"/config/*.json; do cp "$f" "$BED_HYPR/config/"; done
    for f in "$src"/scripts/*.py; do cp "$f" "$BED_HYPR/scripts/"; done
    for f in "$src"/shaders/*.frag; do cp "$f" "$BED_HYPR/shaders/"; done
    cp "$src/search.toml" "$src/xdph.conf" "$BED_HYPR/"
    cp "$src/local-template/README.md" "$BED_HYPR/local/README.md"
    # local/monitors.lua: written once from the rig; a fresh machine with no rig gets the no-rig comment
    sed -e "s|@DATE@|$(date +%F)|" "$src/local-template/monitors.lua.in" |
        awk '{ if ($0 == "@MONITORS@") print "-- (no rig yet: Hyprland picks a mode and scale for every screen via config/monitors.lua)"; else print }' \
        > "$BED_HYPR/local/monitors.lua"
    # test-only overlay (the loader runs local/*.lua last): the nested window on the parent display stays disabled,
    # so the instance draws only on its headless outputs
    echo 'hl.monitor({ output = "WAYLAND-1", disabled = true })' > "$BED_HYPR/local/zz-bed-nested.lua"
    grep -qxF 'hl.monitor({ output = "WAYLAND-1", disabled = true })' "$BED_HYPR/local/zz-bed-nested.lua" || bed_die "the WAYLAND-1 disable line is missing"
    cp "$BED_REPO/core/base/noctalia/config.toml" "$BED_CFG/noctalia/config.toml"
    # the reload stamp exists before the loader watches its dir (install does the same)
    date +%s.%N > "$BED_STATE/hyprbro/reload/stamp"
    # $HYPRBRO_CONFIG/env: where bro lives. hyprbro.lua's M.bro_path reads `bro=` from it, else
    # ~/.local/bin/bro; both name the stub, so whichever path the loader takes it runs the stub.
    printf 'root=%s\nrepo=%s\nbro=%s\n' "$BED_REPO" "$BED_REPO" "$BED_HOME/.local/bin/bro" > "$BED_CFG/hyprbro/env"

    bed__stubs

    # the environment of every process of the bed: sandbox values only
    BED_ENV=(PATH="$BED_BIN:/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 TERM=xterm-256color
        HOME="$BED_HOME" USER=bedtest
        XDG_CONFIG_HOME="$BED_CFG" XDG_DATA_HOME="$BED_HOME/.local/share" XDG_STATE_HOME="$BED_STATE"
        XDG_CACHE_HOME="$BED_HOME/.cache" XDG_RUNTIME_DIR="$BED_RT" XDG_DATA_DIRS=/usr/local/share:/usr/share
        DBUS_SYSTEM_BUS_ADDRESS="unix:path=$BED_RT/no-system-bus"
        HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1)
    BED_MARKER=$BED_STATE/hyprbro/bailed
}

# One logging stub per name. Each appends "<name> <args>" to $BED_LOG and exits with the given code.
bed__stub() { # NAME [EXITCODE] [DIR...]
    local name=$1 code=${2:-0} dir
    shift; shift || true
    for dir in "$BED_BIN" "$@"; do
        cat > "$dir/$name" <<EOF
#!/bin/sh
# bed stub: logs the call and does nothing else
echo "$name \$*" >> "$BED_LOG"
exit $code
EOF
        chmod +x "$dir/$name"
    done
}
bed__stubs() {
    local n
    # system tools: nothing may reach the host
    for n in notify-send systemctl loginctl pkexec pacman reboot poweroff shutdown uwsm; do bed__stub "$n"; done
    bed__stub sudo 1
    # the BrOS CLI: on PATH, and at the path hyprbro.lua's bro_path resolves ($HOME/.local/bin/bro)
    bed__stub bro 0 "$BED_HOME/.local/bin"
    # everything hypr/config/autostart.lua launches (and the helpers its binds name)
    for n in noctalia dbus-update-activation-environment hyprpicker; do bed__stub "$n"; done
    # apps the base binds can start (config/variables.lua picks one of each by name), screenshot tools
    for n in kitty ghostty alacritty foot konsole wezterm dolphin nautilus thunar nemo pcmanfm-qt \
        firefox zen-browser chromium brave google-chrome-stable librewolf gnome-text-editor kate mousepad \
        gedit code gnome-calculator kcalc qalculate-gtk galculator missioncenter grim slurp wl-copy hyprshot; do
        bed__stub "$n"
    done
}

# bed_fragment NN NAME FILE: install a component fragment the way its hook does, as $BED_HYPR/hyprbro/NN-NAME.lua.
# The install-time placeholders are filled with stubs (@BRO@ = the bro stub, @BOUNCER@ = a logging stub); the
# loader's fragment list ($HYPRBRO_STATE/fragments.list, when the bed has one) gets the name appended.
bed_fragment() {
    local nn=$1 name=$2 file=$3 dest
    [ -r "$file" ] || bed_die "bed_fragment: cannot read $file"
    dest=$BED_HYPR/hyprbro/$nn-$name.lua
    sed -e "s|@BRO@|$BED_HOME/.local/bin/bro|g" -e "s|@BOUNCER@|$BED_BIN/$name|g" "$file" > "$dest"
    [ -e "$BED_BIN/$name" ] || bed__stub "$name"
    if [ -e "$BED_STATE/hyprbro/fragments.list" ]; then
        grep -qxF "$nn-$name.lua" "$BED_STATE/hyprbro/fragments.list" || echo "$nn-$name.lua" >> "$BED_STATE/hyprbro/fragments.list"
    fi
}

# ----------------------------------------------------------------------------------------------- compositor
# bed_ctl ARGS...: hyprctl for the nested instance ONLY (private runtime dir + explicit signature)
bed_ctl() {
    [ -n "$BED_SIG" ] || bed_die "bed_ctl: no nested instance is running"
    env -i PATH=/usr/bin:/bin HOME="$BED_HOME" XDG_RUNTIME_DIR="$BED_RT" timeout 10 hyprctl -i "$BED_SIG" "$@"
}

# bed_start: Hyprland -c on the sandbox hyprland.lua, one headless output BED-1, focused
bed_start() {
    [ -z "$BED_HPID" ] || bed_die "bed_start: the compositor is already running"
    BED_NSTART=$((BED_NSTART + 1))
    local conf=$BED_HYPR/hyprland.lua log=$BED/logs/hyprland.$BED_NSTART.log d lpid lwl
    grep -qxF 'hl.monitor({ output = "WAYLAND-1", disabled = true })' "$BED_HYPR/local/zz-bed-nested.lua" || bed_die "the WAYLAND-1 disable line is missing"
    env -i "${BED_ENV[@]}" Hyprland --verify-config -c "$conf" 2>&1 | grep -q 'config ok' || bed_die "the nested Hyprland config does not verify"
    # own session (killable as a group); WAYLAND_DISPLAY is the parent socket for THIS process only
    setsid env -i "${BED_ENV[@]}" WAYLAND_DISPLAY="$BED_RT/parent-wayland" nice -n 10 Hyprland -c "$conf" > "$log" 2>&1 < /dev/null &
    BED_HPID=$!
    BED_PIDS+=("$BED_HPID")
    BED_SIG="" BED_WL=""
    local i
    for ((i = 0; i < 300; i++)); do
        for d in "$BED_RT"/hypr/*/; do
            [ -r "$d/hyprland.lock" ] || continue
            { read -r lpid; read -r lwl; } < "$d/hyprland.lock" 2>/dev/null || continue
            if [ "${lpid:-}" = "$BED_HPID" ] && [ -n "${lwl:-}" ]; then
                BED_SIG=$(basename "$d")
                BED_WL=$lwl
            fi
        done
        [ -n "$BED_SIG" ] && break
        kill -0 "$BED_HPID" 2>/dev/null || { tail -n 15 "$log" >&2; bed_die "the nested Hyprland died at startup (log: $log)"; }
        sleep 0.1
    done
    [ -n "$BED_SIG" ] || bed_die "the nested Hyprland instance never appeared"
    [ "$BED_SIG" != "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || bed_die "nested signature equals the inherited one"
    [[ $BED_RT == /tmp/hbt-* && -d $BED_RT/hypr/$BED_SIG ]] || bed_die "nested instance is not in the private runtime dir"
    bed_wait 15 bed_ctl version >/dev/null 2>&1 || bed_die "the nested instance does not answer hyprctl"
    bed_ctl output create headless BED-1 >/dev/null
    sleep 0.5
    bed_ctl dispatch 'hl.dsp.focus({ monitor = "BED-1" })' >/dev/null
    bed_log "nested Hyprland up: sig=$BED_SIG socket=$BED_WL pid=$BED_HPID"
}

# bed_stop: a clean exit (the crash guard counts a killed compositor as a crash)
bed_stop() {
    [ -n "$BED_HPID" ] || return 0
    if kill -0 "$BED_HPID" 2>/dev/null; then
        bed_ctl dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        if ! bed_wait 5 bed__gone "$BED_HPID"; then
            kill -TERM "$BED_HPID" 2>/dev/null
            bed_wait 3 bed__gone "$BED_HPID" || kill -KILL "$BED_HPID" 2>/dev/null
        fi
    fi
    wait "$BED_HPID" 2>/dev/null
    BED_HPID="" BED_SIG="" BED_WL=""
}
bed__gone() { ! kill -0 "$1" 2>/dev/null || [ "$(awk '/^State:/ {print $2}' "/proc/$1/status" 2>/dev/null)" = Z ]; }

# ----------------------------------------------------------------------------------------------- probe
# bed_probe_build: compile hypr/test/shortcut-probe.c once, with wayland-scanner, into $BED/build
bed_probe_build() {
    local out=$BED/build x=/usr/share/wayland-protocols
    [ -x "$out/shortcut-probe" ] && return 0
    local -a xml=("$x/unstable/keyboard-shortcuts-inhibit/keyboard-shortcuts-inhibit-unstable-v1.xml"
        "$BED_REPO/bouncer/test/proto/virtual-keyboard-unstable-v1.xml" "$x/stable/xdg-shell/xdg-shell.xml")
    local -a srcs=() f b
    for f in "${xml[@]}"; do
        [ -r "$f" ] || bed_die "protocol XML missing: $f"
        b=$(basename "$f" .xml)
        wayland-scanner client-header "$f" "$out/$b-client-protocol.h" || bed_die "wayland-scanner failed on $f"
        wayland-scanner private-code "$f" "$out/$b-protocol.c" || bed_die "wayland-scanner failed on $f"
        srcs+=("$out/$b-protocol.c")
    done
    # shellcheck disable=SC2046  # pkg-config prints several flags
    cc -O1 -g -std=gnu11 -Wall -I"$out" $(pkg-config --cflags wayland-client xkbcommon) \
        -o "$out/shortcut-probe" "$BED_LIB_DIR/shortcut-probe.c" "${srcs[@]}" \
        $(pkg-config --libs wayland-client xkbcommon) || bed_die "building shortcut-probe failed"
}

# the probe's environment: the nested socket only
bed__penv() {
    [ -n "$BED_WL" ] || bed_die "no nested compositor socket"
    [ "$BED_WL" != "parent-wayland" ] && [ "$BED_WL" != "$BED_RT/parent-wayland" ] || bed_die "the probe was pointed at the parent socket"
    [ -S "$BED_RT/$BED_WL" ] || bed_die "nested socket $BED_RT/$BED_WL does not exist"
    env -i PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$BED_RT" WAYLAND_DISPLAY="$BED_WL" HYPRBRO_TEST_SANDBOX="$HYPRBRO_TEST_SANDBOX" SHORTCUT_PROBE_ALLOW=1 "$@"
}

# bed_probe ARGS...: run shortcut-probe in the foreground (for `chord`)
bed_probe() {
    bed_probe_build
    bed__penv timeout 20 "$BED/build/shortcut-probe" "$@"
}

# bed_probe_bg NAME ARGS...: run shortcut-probe in the background, stdout+stderr in $BED/logs/NAME.log;
# its pid is left in BED_LAST_PID
bed_probe_bg() {
    local name=$1
    shift
    bed_probe_build
    : > "$BED/logs/$name.log"
    bed__penv setsid "$BED/build/shortcut-probe" "$@" > "$BED/logs/$name.log" 2>&1 < /dev/null &
    BED_LAST_PID=$!
    BED_PIDS+=("$BED_LAST_PID")
}

# bed_kill PID: SIGTERM, then reap
bed_kill() {
    kill -TERM "$1" 2>/dev/null
    bed_wait 3 bed__gone "$1" || kill -KILL "$1" 2>/dev/null
    wait "$1" 2>/dev/null
}

# ----------------------------------------------------------------------------------------------- teardown
# processes of this bed still alive: our compositor and probes, found by name AND the private runtime dir
bed_survivors() {
    local p pid comm
    for p in /proc/[0-9]*; do
        pid=${p#/proc/}
        [ "$pid" != "$$" ] && [ -O "$p" ] || continue
        comm=$(cat "$p/comm" 2>/dev/null) || continue
        case $comm in Hyprland|shortcut-probe|start-hyprland|hyprland-*|Hyprland-*) ;; *) continue ;; esac
        [ "$(awk '/^State:/ {print $2}' "$p/status" 2>/dev/null)" != Z ] || continue
        if { tr '\0' '\n' < "$p/environ"; } 2>/dev/null | grep -qxF "XDG_RUNTIME_DIR=$BED_RT"; then
            echo "$pid $comm"
        fi
    done
}

bed__cleanup() {
    trap - EXIT INT TERM
    set +e
    local i pid
    if [ -n "$BED_HPID" ] && kill -0 "$BED_HPID" 2>/dev/null && [ -n "$BED_SIG" ]; then
        bed_ctl dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 30); do bed__gone "$BED_HPID" && break; sleep 0.1; done
    fi
    for ((i = ${#BED_PIDS[@]} - 1; i >= 0; i--)); do
        pid=${BED_PIDS[i]}
        kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    done
    sleep 0.5
    for ((i = ${#BED_PIDS[@]} - 1; i >= 0; i--)); do
        pid=${BED_PIDS[i]}
        if kill -0 "$pid" 2>/dev/null; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; fi
        wait "$pid" 2>/dev/null
    done
    # anything of ours still carrying the private runtime dir
    while read -r pid _; do [ -n "$pid" ] && kill -KILL "$pid" 2>/dev/null; done < <(bed_survivors)
    return 0
}
