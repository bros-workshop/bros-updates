# shellcheck shell=bash
# Nested Hyprland helpers for longboard/send live-apply tests. Source me.
# Safety (charter rule 1): talks ONLY to the instance it starts (hyprctl -i <its sig>), never exports env
# to systemd/dbus (HYPRLAND_NO_SD_*), no Xwayland, no autostart, cursor:sync_gsettings_theme=false,
# kills only its own PIDs. Refuses to start while a Steam game runs in the live session.
NPID="" NSIG="" NSOCK="" CLIENT_PIDS=()
_nl_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
nlog() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

nested_start() { # OUTDIR [CONFIG]
    local out="$1" cfg="${2:-$_nl_dir/nested.lua}" before
    mkdir -p "$out"
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
        nlog "a Steam game is running in the live session - not starting a nested Hyprland"; return 3
    fi
    before=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
    NHOME="${NESTED_HOME:-$out/nested-home}"
    mkdir -p "$NHOME/.config" "$NHOME/.local/share" "$NHOME/.local/state" "$NHOME/.cache"
    # CHARTER 2026-11-25 07:25: nested windows stay hidden and never take focus. The live session spawns the nested
    # compositor on a special workspace (silent, no focus) - docs/perf/lift-method.md section 3 - and it renders
    # the headless output HBRO below. Its config is copied to a unique path so its pid can be found.
    cp "$cfg" "$out/nested.lua"
    local cmd="env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_GUARD=off"
    cmd+=" HOME=$NHOME XDG_CONFIG_HOME=$NHOME/.config XDG_DATA_HOME=$NHOME/.local/share XDG_STATE_HOME=$NHOME/.local/state"
    cmd+=" XDG_CACHE_HOME=$NHOME/.cache HYPRBRO_TEST_FRAGMENTS=${HYPRBRO_TEST_FRAGMENTS:-} HYPRBRO_TEST_RELOAD_DIR=${HYPRBRO_TEST_RELOAD_DIR:-}"
    cmd+=" nice -n 10 Hyprland -c $out/nested.lua >$out/hyprland.stdout 2>&1"
    case "$cmd" in *"'"*) nlog "a path contains a quote; refusing"; return 1 ;; esac
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && [ "${NESTED_DIRECT:-0}" != 1 ]; then
        hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" eval "hl.exec_cmd('$cmd', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:hbtest silent', size = { 640, 360 } })" >/dev/null
        NPID=""
        for _ in $(seq 1 100); do
            for p in $(pgrep -f -- "Hyprland -c $out/nested.lua"); do   # the compositor, not the sh -c around it
                [ "$(cat "/proc/$p/comm" 2>/dev/null)" = Hyprland ] && NPID=$p
            done
            [ -n "$NPID" ] && break
            sleep 0.1
        done
        [ -n "$NPID" ] || { nlog "nested Hyprland was not spawned (live exec_cmd)"; return 1; }
    else
        # no live session to hide it in (or NESTED_DIRECT=1): plain child of this shell
        bash -c "exec $cmd" &
        NPID=$!
    fi
    for _ in $(seq 1 100); do
        read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
        [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
        kill -0 "$NPID" 2>/dev/null || { nlog "nested Hyprland died at startup"; tail -20 "$out/hyprland.stdout"; return 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { nlog "nested instance never appeared"; nested_stop; return 1; }
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
    nhc output create headless HBRO >/dev/null
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor HBRO" && break; sleep 0.1; done
    nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
    sleep 0.3
    nlog "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
}

nested_stop() {
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID" 2>/dev/null; sleep 0.5
        kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID" 2>/dev/null
    fi
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENT_PIDS=(); NPID=""
}

nhc() { hyprctl -i "$NSIG" "$@"; }

nested_term() { # CLASS [title]: kitty with recognizable content in the nested instance
    local cls=$1
    env -u DISPLAY WAYLAND_DISPLAY="$NSOCK" HOME="$NHOME" XDG_CONFIG_HOME="$NHOME/.config" XDG_DATA_HOME="$NHOME/.local/share" \
        XDG_STATE_HOME="$NHOME/.local/state" XDG_CACHE_HOME="$NHOME/.cache" kitty --class "$cls" --title "${2:-$cls}" -o font_size=12 -o confirm_os_window_close=0 \
        -o background_opacity=1 sh -c "printf '\e[1m$cls\e[0m  ~/hyprbro\n\n'; for i in \$(seq 1 30); do printf '\e[3%dm████\e[0m line %02d  the quick brown fox\n' \$((i%7+1)) \$i; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do nhc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.4
}

nested_shot() { # FILE.png
    WAYLAND_DISPLAY="$NSOCK" grim -o HBRO "$1" 2>/dev/null
}

nested_opt() { # option -> value json
    nhc -j getoption "$1" 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("int", d.get("float", d.get("str", d.get("custom", d)))))'
}
