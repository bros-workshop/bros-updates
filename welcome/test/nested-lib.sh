# shellcheck shell=bash
# Hidden nested Hyprland for Welcome's tests. Source me.
# Safety (CHARTER rule 1 + 2026-11-25 07:25): the live session only gets ONE call - an exec_cmd that spawns the
# nested compositor on a special workspace, silent, without focus (docs/perf/lift-method.md section 3). Everything
# else talks to the nested instance by its signature. The nested instance renders a headless output WLC (the
# scene the tests drive and capture). No Xwayland, no systemd/dbus env export, no gsettings cursor sync.
# Refuses to start while a Steam game runs live. Kills only what it started.
NPID="" NSIG="" NSOCK="" CLIENT_PIDS=()
_wl_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
wlog() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

nested_start() { # OUTDIR NHOME [CONFIG] [WxH] [SCALE]
    local out="$1" nhome="$2" cfg="${3:-$_wl_dir/nested.lua}" size="${4:-1920x1080}" scale="${5:-1}" before
    mkdir -p "$out"
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
        wlog "a Steam game is running in the live session - not starting a nested Hyprland"; return 3
    fi
    before=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))' 2>/dev/null)
    mkdir -p "$nhome/.config" "$nhome/.local/share" "$nhome/.local/state" "$nhome/.cache" "$nhome/.local/bin"
    sed -e "s/@SIZE@/$size/" -e "s/@SCALE@/$scale/" "$cfg" >"$out/nested-welcome.lua"
    local cmd="env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_GUARD=off"
    cmd+=" HOME=$nhome XDG_CONFIG_HOME=$nhome/.config XDG_DATA_HOME=$nhome/.local/share XDG_STATE_HOME=$nhome/.local/state"
    cmd+=" XDG_CACHE_HOME=$nhome/.cache XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    cmd+=" nice -n 10 Hyprland -c $out/nested-welcome.lua >$out/hyprland.stdout 2>&1"
    case "$cmd" in *"'"*) wlog "a path contains a quote; refusing"; return 1 ;; esac
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && [ "${NESTED_DIRECT:-0}" != 1 ]; then
        hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" eval "hl.exec_cmd('$cmd', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:welcometest silent', size = { 640, 360 } })" >/dev/null
        for _ in $(seq 1 100); do
            for p in $(pgrep -f -- "Hyprland -c $out/nested-welcome.lua"); do
                [ "$(cat "/proc/$p/comm" 2>/dev/null)" = Hyprland ] && NPID=$p
            done
            [ -n "$NPID" ] && break
            sleep 0.1
        done
        [ -n "$NPID" ] || { wlog "nested Hyprland was not spawned"; return 1; }
    else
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
        kill -0 "$NPID" 2>/dev/null || { wlog "nested Hyprland died at startup"; tail -20 "$out/hyprland.stdout"; return 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { wlog "nested instance never appeared"; nested_stop; return 1; }
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
    nhc output create headless WLC >/dev/null
    for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor WLC" && break; sleep 0.1; done
    nhc dispatch 'hl.dsp.focus({ monitor = "WLC" })' >/dev/null
    sleep 0.3
    wlog "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
}

nested_stop() {
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENT_PIDS=()
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID" 2>/dev/null; sleep 0.5
        kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID" 2>/dev/null
    fi
    NPID=""
}

nhc() { hyprctl -i "$NSIG" "$@"; }

nested_shot() { # FILE.png [OUTPUT]
    WAYLAND_DISPLAY="$NSOCK" grim -o "${2:-WLC}" "$1" 2>/dev/null
}
