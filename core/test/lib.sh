# shellcheck shell=bash
# Test helpers. Every test runs against a throwaway world: HOME, XDG_RUNTIME_DIR, a copy of the repo and
# a PATH whose hyprctl/systemctl/sudo/pacman/notify-send are stubs that only log. Nothing here can reach
# the live desktop: the live Hyprland socket lives in the real /run/user/<uid>, which tests never see.
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
export TMPDIR="${TMPDIR_TESTS:-$HOME/.cache/hyprbro/tmp/core}"
mkdir -p "$TMPDIR"
T_PASS=0 T_FAIL=0
T_NAME="${T_NAME:-test}"

ok() { T_PASS=$((T_PASS + 1)); }
no() { T_FAIL=$((T_FAIL + 1)); echo "FAIL [$T_NAME]: $*" >&2; }
check() { # check "description" command...
    local d="$1"; shift
    if "$@" >/dev/null 2>&1; then ok; else no "$d"; fi
}
check_not() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then no "$d"; else ok; fi; }
contains() { grep -q -- "$2" "$1" 2>/dev/null; }
t_done() {
    echo "$T_NAME: $T_PASS passed, $T_FAIL failed"
    [ "$T_FAIL" -eq 0 ]
}

t_require_dry_run_world() {
    if [[ "$W" == /tmp/* || "$(realpath -- "$W")" == /tmp/* ]]; then
        echo "FAIL [$T_NAME]: The dry-run jail hides $W under its private /tmp. Run the tests with HOME outside /tmp." >&2
        exit 1
    fi
}

# t_world NAME: sets W (world root), HOME, XDG_*, PATH with stubs, R (repo copy) and exports HYPRBRO_ROOT=$R.
t_world() {
    W=$(mktemp -d "$TMPDIR/world-$1-XXXX")
    mkdir -p "$W/home" "$W/run" "$W/stubs" "$W/repo"
    export HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/home/.config" \
        XDG_STATE_HOME="$W/home/.local/state" XDG_CACHE_HOME="$W/home/.cache" XDG_DATA_HOME="$W/home/.local/share"
    unset HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DISPLAY DBUS_SESSION_BUS_ADDRESS HYPRBRO_CONFIG HYPRBRO_STATE \
        HYPRBRO_LIB HYPRBRO_RIG HYPRBRO_DECK HYPRBRO_SEND HYPRBRO_HYPR HYPRBRO_ONLY HYPRBRO_DRY_RUN SSH_CONNECTION
    export HYPRBRO_NO_LIVE=1   # components' own guard: never touch the live session from a test
    export HYPRBRO_HALFPIPE_DIR="$W/no-halfpipe"   # a test sees stock Hyprland, also on a PC that runs Halfpipe
    export CALLS="$W/calls.log"
    : >"$CALLS"
    local s
    for s in hyprctl systemctl sudo pacman notify-send paru yay makepkg loginctl gsettings dconf; do
        cat >"$W/stubs/$s" <<EOF
#!/usr/bin/env bash
echo "$s \$*" >>"$CALLS"
case "$s \$1" in
    "systemctl --user") [ "\${2:-}" = list-units ] && cat "$W/active-units" 2>/dev/null ;;
    "hyprctl --instance") [ "\${3:-}" = plugin ] && [ "\${4:-}" = list ] && echo "[]" ;;
esac
[ -f "$W/fail-$s" ] && exit 1
exit 0
EOF
        chmod +x "$W/stubs/$s"
    done
    export PATH="$W/stubs:$PATH"
    # repo copy (so tests can add fake components and break things)
    cp -a "$REPO/bin" "$REPO/core" "$REPO/hypr" "$W/repo/"
    # Core installs the print path and service even in a core-only world.
    mkdir -p "$W/repo/hardware/print" "$W/repo/hardware/lib"
    cp -a "$REPO/hardware/lib/print_portal.py" "$W/repo/hardware/lib/"
    cp -a "$REPO/hardware/print/org.freedesktop.impl.portal.desktop.bros.service.in" "$W/repo/hardware/print/"
    cp -a "$REPO/hardware/print/"{bros-print,bros-printer-ready,bros-printer-network}.{path,service} "$W/repo/hardware/print/"
    [ -f "$REPO/VERSION" ] && cp "$REPO/VERSION" "$W/repo/"
    for c in pacer fluid; do [ -d "$REPO/$c" ] && cp -a "$REPO/$c" "$W/repo/"; done
    R="$W/repo"
    export HYPRBRO_ROOT="$R"
}

# t_fake_component NAME ORDER [noreg]: a component whose hooks log to $CALLS. It is registered as installed
# (runtime hooks only run for registered components) unless the third argument is "noreg".
FIXTURES="$REPO/core/test/fixtures"
t_fake_component() {
    local name="$1" order="$2" h
    [ "${3:-}" = noreg ] || { mkdir -p "$XDG_STATE_HOME/hyprbro/installed" && echo "time=test" >"$XDG_STATE_HOME/hyprbro/installed/$name"; }
    mkdir -p "$R/$name/hooks"
    printf '{"name":"%s","title":"%s","order":%s,"pacman":["pkg-%s"],"aur":[]}\n' "$name" "$name" "$order" "$name" >"$R/$name/component.json"
    for h in install install-root deck send bail unbail doctor; do
        printf '#!/usr/bin/env bash\necho "hook %s %s $*" >>"$CALLS"\n' "$name" "$h" >"$R/$name/hooks/$h"
        chmod +x "$R/$name/hooks/$h"
    done
}

# t_fake_hyprland: a live process whose comm is "Hyprland" + an instance dir with its lock file.
# Sets HSIG and HPID. The stub hyprctl answers for it.
t_fake_hyprland() {
    cp "$(command -v sleep)" "$W/Hyprland"
    "$W/Hyprland" 300 &
    HPID=$!
    HSIG="deadbeef_$(date +%s)_1"
    mkdir -p "$XDG_RUNTIME_DIR/hypr/$HSIG"
    printf '%s\nwayland-9\n' "$HPID" >"$XDG_RUNTIME_DIR/hypr/$HSIG/hyprland.lock"
    : >"$XDG_RUNTIME_DIR/hypr/$HSIG/.socket.sock"
}
t_kill_hyprland() { [ -n "${HPID:-}" ] && kill "$HPID" 2>/dev/null; wait "$HPID" 2>/dev/null; HPID=""; }

# t_adopt_home DIR: DIR/.config/hypr = the frozen pre-HyprBro config fixture, the original cursor-fluid
# unit, and his cursor-fluid binary (or a stub when it isn't there).
t_adopt_home() {
    local d="$1"
    mkdir -p "$d/.config/systemd/user" "$d/.local/bin"
    cp -a "$FIXTURES/adopt-src/hypr" "$d/.config/"
    cp "$FIXTURES/adopt-src/cursor-fluid.service" "$d/.config/systemd/user/"
    printf '#!/bin/sh\nexit 0\n' >"$d/.local/bin/cursor-fluid"
    chmod +x "$d/.local/bin/cursor-fluid"
}
