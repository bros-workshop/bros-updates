#!/usr/bin/env bash
# fit/tests/nested.sh — see the Fit for real inside a NESTED Hyprland (a window on your screen) with a
# throwaway HOME. Renders on a headless 1920x1080@1.5 output, so the real pointer is never involved.
#
#   tests/nested.sh [--deck FILE] [--stance regular|goofy]
#
# Safety: the nested instance gets HOME=<throwaway>, HYPRLAND_NO_SD_VARS/TARGET=1 (no systemd/dbus env
# export), cursor:sync_gsettings_theme=false; apps run inside dbus-run-session with GSettings on the
# keyfile backend inside the throwaway HOME, so neither the live dconf nor the live portal is touched.
# Refuses to start while a Steam game runs. Only kills what it started.
# Output: fit/tests/out/nested/*.png (+ hyprland.log).
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
DECK="" STANCE=""
while [ $# -gt 0 ]; do case "$1" in --deck) DECK="$(readlink -f "$2")"; shift ;; --stance) STANCE="$2"; shift ;; esac; shift; done
OUT="$FIT/tests/out/nested"
T="${TMPDIR:-$HOME/.cache/hyprbro/tmp/fit}/nested"
rm -rf "$OUT" "$T"; mkdir -p "$OUT" "$T/home/.config" "$T/tmp"
H="$T/home"
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
NPID="" NSIG="" NSOCK=""
CLIENTS=()
. "$FIT/tests/canary.sh"
CANARY=$(fit_canary)
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

if [ -n "$LIVE_SIG" ] && hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    log "a Steam game is running - not starting a nested Hyprland"; exit 3
fi

# ---- 1. throwaway HOME with the real configs copied in, Fit installed into it
for d in gtk-3.0 gtk-4.0 qt6ct kitty; do [ -d "$HOME/.config/$d" ] && cp -r "$HOME/.config/$d" "$H/.config/"; done
# Noctalia's KDE colors (kdeglobals [Colors:*] + noctalia.colors) so KDE apps see the real stack
[ -f "$HOME/.config/kdeglobals" ] && cp "$HOME/.config/kdeglobals" "$H/.config/"
[ -d "$HOME/.local/share/color-schemes" ] && mkdir -p "$H/.local/share" && cp -r "$HOME/.local/share/color-schemes" "$H/.local/share/"
mkdir -p "$H/.config/uwsm" && : >"$H/.config/uwsm/env"
[ -n "$DECK" ] && cp "$DECK" "$T/deck.json"
if [ -n "$STANCE" ]; then
    python3 - "$T/deck.json" "$STANCE" <<'EOF'
import json, os, sys
p, st = sys.argv[1], sys.argv[2]
d = json.load(open(p)) if os.path.exists(p) else {}
d.setdefault("cursor", {})["stance"] = st
json.dump(d, open(p, "w"))
EOF
fi
henv=(env -i PATH="$PATH" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" TMPDIR="$T/tmp"
      HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 GSETTINGS_BACKEND=keyfile HYPRBRO_DECK="$T/deck.json")
log "installing the Fit into $H"
"${henv[@]}" "$FIT/hooks/install" >"$OUT/install.log" 2>&1 || { log "install failed"; tail "$OUT/install.log"; exit 1; }
read -r CTHEME CSIZE _a _s _y < <("${henv[@]}" python3 "$FIT/toolkit/fitapply.py" cursor-theme)
log "cursor $CTHEME @ $CSIZE"

# ---- 2. nested Hyprland
stop_nested() {
    for p in "${CLIENTS[@]}"; do kill "$p" 2>/dev/null; done
    CLIENTS=()
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"
        sleep 0.5; kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    [ -f "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" ] && cp "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" "$OUT/hyprland.log"
    NPID=""
}
trap stop_nested EXIT
hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }

before=$(hyprctl instances -j | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache" \
    HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 GSETTINGS_BACKEND=keyfile \
    HYPRCURSOR_THEME="$CTHEME" HYPRCURSOR_SIZE="$CSIZE" XCURSOR_THEME="$CTHEME" XCURSOR_SIZE="$CSIZE" \
    Hyprland -c "$FIT/tests/nested.lua" >"$OUT/hyprland.stdout" 2>&1 &
NPID=$!
for _ in $(seq 1 100); do
    read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
    [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
    kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died"; tail "$OUT/hyprland.stdout"; exit 1; }
    sleep 0.1
done
[ -n "$NSIG" ] || { log "nested instance never appeared"; exit 1; }
for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
hc output create headless FIT >/dev/null
for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor FIT" && break; sleep 0.1; done
dsp 'hl.dsp.focus({ monitor = "FIT" })'
log "nested pid $NPID sig $NSIG"
# the nested compositor's own cursor (hyprcursor) — the theme under test
hc setcursor "$CTHEME" "$CSIZE" >/dev/null

app() { # class cmd...
    local cls=$1; shift
    env -i PATH="$PATH" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
        WAYLAND_DISPLAY="$NSOCK" GDK_BACKEND=wayland QT_QPA_PLATFORM=wayland QT_QPA_PLATFORMTHEME=qt6ct \
        GSETTINGS_BACKEND=keyfile XCURSOR_THEME="$CTHEME" XCURSOR_SIZE="$CSIZE" GTK_A11Y=none NO_AT_BRIDGE=1 \
        dbus-run-session -- "$@" >>"$OUT/apps.log" 2>&1 &
    CLIENTS+=($!)
    for _ in $(seq 1 100); do hc clients 2>/dev/null | grep -qiE "class: .*($cls)" && break; sleep 0.1; done
    sleep 1.8
}
shot() { WAYLAND_DISPLAY="$NSOCK" grim ${2:+-c} -o FIT "$OUT/$1.png" 2>>"$OUT/grim.err"; }
mv_cursor() { dsp "hl.dsp.cursor.move({ x = $1, y = $2 })"; sleep 0.25; }
ws() { dsp "hl.dsp.focus({ workspace = $1 })"; sleep 0.3; }
closeall() {
    local a
    for a in $(hc clients -j | python3 -c 'import json,sys; print(" ".join(c["address"] for c in json.load(sys.stdin)))'); do
        dsp "hl.dsp.window.close({ window = \"address:$a\" })"
    done
    sleep 1.0
    for p in "${CLIENTS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done; CLIENTS=(); sleep 0.3
}

# ---- 3. scenes
dsp 'hl.dsp.focus({ monitor = "FIT" })'; sleep 0.2
app FitDemo4 python3 "$FIT/tests/fit_demo.py" 4
app kitty kitty --class kitty -o confirm_os_window_close=0 sh -c 'printf "\e[1mThe Fit\e[0m in kitty\n\n"; for i in 0 1 2 3 4 5 6 7; do printf "\e[3${i}m███ color$i \e[9${i}m███ bright\e[0m\n"; done; printf "\n  0O1lI {} => !== ✓ \n"; exec sleep 600'
shot 01-gtk4-kitty
mv_cursor 3250 650; shot 02-cursor-default cursor
sleep 0.1; shot 02b-cursor-default cursor; sleep 0.1; shot 02c-cursor-default cursor
mv_cursor 3200 360; shot 02d-cursor-text cursor
closeall
# bare desktop: Hyprland's own default arrow, three frames 100 ms apart (animation check)
mv_cursor 3640 360; sleep 0.3
shot 02e-arrow-a cursor; sleep 0.1; shot 02e-arrow-b cursor; sleep 0.1; shot 02e-arrow-c cursor
dsp 'hl.dsp.focus({ monitor = "FIT" })'; sleep 0.2
app "FitDemo3|fit_demo|python" python3 "$FIT/tests/fit_demo.py" 3
shot 03-gtk3
closeall
dsp 'hl.dsp.focus({ monitor = "FIT" })'; sleep 0.2
if command -v dolphin >/dev/null; then app dolphin dolphin --new-window "$H"; shot 04-kde-dolphin; closeall; fi
if command -v qv4l2 >/dev/null; then app qv4l2 qv4l2; shot 04b-qt6-qv4l2; closeall; fi
# resize cursor on the gap between two tiled windows (Hyprland draws it from the theme itself)
dsp 'hl.dsp.focus({ monitor = "FIT" })'; sleep 0.2
app FitDemo4 python3 "$FIT/tests/fit_demo.py" 4
app kitty kitty --class kitty -o confirm_os_window_close=0 sh -c 'exec sleep 600'
fitmon=$(hc monitors -j | python3 -c 'import json,sys; print([m["id"] for m in json.load(sys.stdin) if m["name"]=="FIT"][0])')
geo=$(hc clients -j | FITMON="$fitmon" python3 -c '
import json,os,sys
fitmon=int(os.environ["FITMON"])
cs=[c for c in json.load(sys.stdin) if c["monitor"]==fitmon]
cs.sort(key=lambda c:c["at"][0])
a=cs[0]; print(a["at"][0]+a["size"][0]+3, a["at"][1]+a["size"][1]//2)')
read -r gx gy <<<"$geo"
[ -n "${gx:-}" ] && { mv_cursor "$gx" "$gy"; shot 05-cursor-resize cursor; }
closeall
stop_nested
trap - EXIT
[ "$(fit_canary)" = "$CANARY" ] && log "real ~/.config untouched (canary)" || log "WARNING: REAL HOME CHANGED during the test"
log "shots in $OUT"
ls "$OUT"/*.png
