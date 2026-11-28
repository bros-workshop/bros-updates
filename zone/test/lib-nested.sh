# shellcheck shell=bash
# zone/test/lib-nested.sh - nested Hyprland helpers shared by zone/test/nested.sh and peaceout/test/nested.sh.
#
# Safety (CHARTER): every process starts from `env -i` with HOME and all four XDG dirs inside the scenario
# sandbox ($SB), HYPRBRO_STATE/CONFIG/RUNTIME inside $OUT; only XDG_RUNTIME_DIR (sockets) and PATH are
# kept. Everything talks to its own nested instance only (hyprctl -i <sig>, WAYLAND_DISPLAY=<its socket>).
# A canary reports any change under the real ~/.config / ~/.local/state/hyprbro during the run.
NPID=""; NSIG=""; NSOCK=""
GRIM_PIDS=(); CLIENT_PIDS=(); BG_PIDS=()
REAL_WAYLAND=${WAYLAND_DISPLAY:-}
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}

log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

sbenv() { # WAYLAND_DISPLAY_VALUE cmd...
    local wd=$1; shift
    env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" \
        XDG_STATE_HOME="$SB/.local/state" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH="$TPATH" LANG="${LANG:-C.UTF-8}" \
        TMPDIR="$SB/tmp" HYPRBRO_STATE="$SB/.local/state/hyprbro" HYPRBRO_CONFIG="$SB/.config/hyprbro" \
        HYPRBRO_RUNTIME="$OUT/run" HYPRBRO_TEST=1 ZONE_TEST=1 PEACEOUT_TEST=1 \
        DBUS_SESSION_BUS_ADDRESS="${TEST_BUS:-unix:path=/nonexistent}" \
        WAYLAND_DISPLAY="$wd" "$@"
}

setup_sandbox() { # OUT dir
    OUT=$1
    mkdir -p "$OUT"
    SB="$OUT/home"
    mkdir -p "$SB/.config/hyprbro" "$SB/.local/state/hyprbro" "$SB/.local/share" "$SB/.cache" "$SB/tmp" "$OUT/run"
    chmod 700 "$OUT/run"
    TPATH="$OUT/bin:/usr/local/bin:/usr/bin"
    mkdir -p "$OUT/bin"
    : >"$OUT/result.txt"
}

canary_start() { touch "$OUTROOT/.canary"; }
canary_check() {
    local hits
    hits=$(find "$HOME/.config" "$HOME/.local/state/hyprbro" "$HOME/.local/share/hyprbro" \
        \( -path "$HOME/.config/T3*" -o -path "$HOME/.config/t3*" -o -path "$HOME/.config/pulse*" \) -prune \
        -o -newer "$OUTROOT/.canary" -print 2>/dev/null | head -20)
    if [ -n "$hits" ]; then log "canary: files under the real home changed during the run (check they are not ours):"; echo "$hits"
    else log "canary: real ~/.config and ~/.local/state/hyprbro untouched"; fi
}

preflight_live() {
    if [ -n "$LIVE_SIG" ] && hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
        log "a Steam game is running in your session - not starting a nested Hyprland"; exit 3
    fi
}

start_nested() { # CONFIG.lua [extra env...]
    local cfg=$1; shift
    local before; before=$(hyprctl instances -j | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
    sbenv "$REAL_WAYLAND" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 "$@" Hyprland -c "$cfg" >"$OUT/hyprland.stdout" 2>&1 &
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
    local o
    for o in ${NESTED_OUTPUTS:-ZN1}; do
        hc output create headless "$o" >/dev/null
        for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor $o" && break; sleep 0.1; done
    done
    dsp 'hl.dsp.focus({ monitor = "ZN1" })'
    sleep 0.3
}

stop_nested() {
    local p
    for p in "${BG_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    BG_PIDS=()
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"
        sleep 0.5
        kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    [ -n "$NSIG" ] && [ -f "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" ] && cp "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" "$OUT/hyprland.log"
    NPID=""
    for p in "${CLIENT_PIDS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENT_PIDS=()
}

hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }

open_term() { # class [output]
    local cls=$1 mon=${2:-ZN1}
    dsp "hl.dsp.focus({ monitor = \"$mon\" })"
    sbenv "$NSOCK" kitty --class "$cls" --title "$cls" -o font_size=12 -o confirm_os_window_close=0 \
        sh -c "printf '\e[1;30;46m  nested test: $cls  \e[0m\n\n'; for i in \$(seq 1 30); do printf '\e[3%dm%02d ███ $cls line ███ the quick brown fox\e[0m\n' \$((i%7+1)) \$i; done; exec sleep 600" \
        >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: $cls\$" && break; sleep 0.1; done
    sleep 0.4
}

shot() { # name [output]
    local o=${2:-ZN1}
    sbenv "$NSOCK" grim -o "$o" -t ppm "$OUT/$1.ppm" 2>>"$OUT/grim.err" &
    GRIM_PIDS+=($!)
}
finish_shots() {
    local p f
    for p in "${GRIM_PIDS[@]}"; do wait "$p" 2>/dev/null; done
    GRIM_PIDS=()
    for f in "$OUT"/*.ppm; do [ -f "$f" ] && magick "$f" -resize 50% "${f%.ppm}.png" && rm -f "$f"; done
}
now_s() { date +%s.%N; }
shots_at() { # prefix t0 delays...
    local p=$1 t0=$2 d w; shift 2
    for d in "$@"; do
        w=$(python3 -c "import time; print(max(0.0, $t0 + $d - time.time()))")
        sleep "$w"; shot "${p}_$(printf '%05.1f' "$d")s"
    done
}
vin() { sbenv "$NSOCK" BOUNCER_TEST_ALLOW=1 "$VIN" --output "${VOUT:-ZN1}" "$@"; }

check() { # name ok|reason
    if [ "$2" = ok ]; then log "PASS $1"; echo "PASS $1" >>"$OUT/result.txt"; else log "FAIL $1 ($2)"; echo "FAIL $1 ($2)" >>"$OUT/result.txt"; fi
}
expect() { # name command... (PASS when it exits 0)
    local n=$1; shift
    if "$@"; then check "$n" ok; else check "$n" "condition false"; fi
}
dpms_of() { # output -> 1/0
    hc monitors -j | python3 -c "import json,sys; print([1 if m['dpmsStatus'] else 0 for m in json.load(sys.stdin) if m['name']=='$1'][0])"
}
layers_ns() { hc layers -j | python3 -c "
import json,sys
d=json.load(sys.stdin); out=[]
for mon in d.values():
    for lv in mon['levels'].values():
        for l in lv: out.append(l['namespace'])
print(' '.join(out))"; }
