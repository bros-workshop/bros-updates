#!/usr/bin/env bash
# kickflip/test/e2e-test.sh — the real install path, end to end, in a throwaway HOME:
#   1. hooks/install (real build -> make install into $HOME/.local/lib/hyprbro/kickflip -> fragment 50-kickflip.lua)
#   2. a NESTED Hyprland whose config is core's real loader (hypr/hyprbro.lua) + that fragment
#   3. checks: plugin loaded through the HyprBro gate, fragment settings applied, a workspace switch spins the
#      cube, the crash sentinel line appears in the sandbox's $HYPRBRO_STATE/armed and is gone after a clean exit
# Safety: everything runs under `env -i` with HOME and all XDG dirs in the sandbox (CHARTER incident
# 2026-11-25); only the runtime dir is real (sockets). Talks only to the instance it starts; kills only its PIDs;
# a canary of the real home is compared before/after. The nested window shows up on your desktop briefly.
# Part 3 is the live-update path: a second build swapped in by one config reload.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
base="${TMPDIR:-$HOME/.cache/hyprbro/tmp/kickflip}"
mkdir -p "$base"
T=$(mktemp -d "$base/e2e-XXXX")
H="$T/home"
REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
NPID="" NSIG=""
pass=0 fail=0
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
ok() { pass=$((pass + 1)); log "ok   $*"; }
no() { fail=$((fail + 1)); log "FAIL $*"; }

if [ -n "$LIVE_SIG" ] && hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    log "a Steam game is running — not opening a nested Hyprland"; exit 3
fi
canary() { find "$REAL_HOME/.config/hypr" "$REAL_HOME/.local/lib/hyprbro" "$REAL_HOME/.local/state/hyprbro" -maxdepth 2 -printf '%p %T@ %s\n' 2>/dev/null | sort; }
before=$(canary)

SANDBOX=(env -i HOME="$H" USER="$USER" LANG=C.UTF-8 PATH="/usr/local/bin:/usr/bin:/bin"
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache"
    XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" HYPRBRO_ROOT="$REPO" HYPRBRO_NO_LIVE=1)
mkdir -p "$H/.config/hypr" "$H/.local/state/hyprbro" "$H/.cache"

# --- 1. install hook (real build; its tests already ran in `make test`)
log "hooks/install (build + install into the sandbox)..."
if "${SANDBOX[@]}" HYPRBRO_KICKFLIP_SKIP_TESTS=1 "$REPO/kickflip/hooks/install" >"$T/install.log" 2>&1; then ok "install hook"; else no "install hook (log: $T/install.log)"; fi
lib="$H/.local/lib/hyprbro/kickflip"
frag="$H/.config/hypr/hyprbro/50-kickflip.lua"
[ -f "$lib/current" ] && [ -f "$lib/$(head -n1 "$lib/current")" ] && ok "build installed: $(cat "$lib/current")" || no "no build in $lib"
grep -q "$(head -n1 "$lib/current" 2>/dev/null)" "$lib/builds" 2>/dev/null && ok "builds index records it: $(cut -c1-60 "$lib/builds" | head -n1)" || no "builds index"
[ -f "$frag" ] && luac -p "$frag" && ok "fragment written and compiles" || no "fragment"

# --- 2. nested Hyprland with core's loader
cp "$REPO/hypr/hyprbro.lua" "$H/.config/hypr/"
cat >"$H/.config/hypr/hyprland.lua" <<'EOF'
hl.config({ cursor = { sync_gsettings_theme = false }, misc = { disable_hyprland_logo = true, force_default_wallpaper = 0 },
            decoration = { blur = { enabled = true } }, xwayland = { enabled = false }, debug = { disable_logs = false },
            ecosystem = { no_update_news = true, no_donation_nag = true } })
hl.monitor({ output = "WAYLAND-1", disabled = true })
hl.monitor({ output = "HE2E", mode = "1280x720@60", position = "0x0", scale = 1 })
hl.curve("pop", { type = "spring", mass = 1, stiffness = 320, dampening = 17 })
hl.animation({ leaf = "windowsIn", enabled = true, speed = 4, spring = "pop", style = "popin 70%" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 5, bezier = "default", style = "slide" })
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })
pcall(require, "hyprbro")
EOF
before_inst=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
"${SANDBOX[@]}" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_GUARD=on \
    nice -n 10 Hyprland >"$T/hyprland.stdout" 2>&1 &
NPID=$!
stop() {
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 40); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"; sleep 0.5
        kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    NPID=""
}
trap stop EXIT
for _ in $(seq 1 400); do
    read -r NSIG _ < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before_inst'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
    [ -n "$NSIG" ] && break
    kill -0 "$NPID" 2>/dev/null || { no "nested Hyprland died at startup"; tail -5 "$T/hyprland.stdout"; break; }
    sleep 0.1
done
hc() { hyprctl -i "$NSIG" "$@"; }
if [ -n "$NSIG" ]; then
    hc output create headless HE2E >/dev/null
    for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor HE2E" && break; sleep 0.1; done
    sleep 1.5   # the loader loads the plugin, Hyprland re-parses the config with plugin.kickflip.* set
    hc plugin list 2>/dev/null | grep -q "hypr-kickflip" && ok "plugin loaded through the HyprBro loader" || no "plugin not loaded: $(hc plugin list 2>&1 | head -3)"
    hc kickflip 2>/dev/null | head -1 | grep -q "active" && ok "kickflip active: $(hc kickflip | head -1)" || no "kickflip not active: $(hc kickflip 2>&1 | head -1)"
    b=$(hc -j getoption plugin:kickflip:backdrop 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("str",""))' 2>/dev/null)
    [ "$b" = starfield ] && ok "fragment settings applied (backdrop=$b)" || no "backdrop option = '$b'"
    grep -q "$(head -n1 "$lib/current")" "$H/.local/state/hyprbro/armed" 2>/dev/null && ok "crash sentinel armed in the sandbox state" || no "no sentinel line in $H/.local/state/hyprbro/armed"
    hc dispatch 'hl.dsp.focus({ workspace = 2 })' >/dev/null; sleep 1.2
    n=$(hc kickflip | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    [ "${n:-0}" -ge 1 ] && ok "workspace switch spun the cube ($n transition(s))" || no "no transition after a switch"

    # --- 3. live update, the way the integrator does it: a new per-build .so + `current`, then ONE reload swaps
    #        it in (Hyprland unloads the old path first, then loads the new one)
    old=$(head -n1 "$lib/current")
    log "building a second, different build (live-update path, ~1-2 min)..."
    "${SANDBOX[@]}" nice -n 10 make -s -C "$REPO/kickflip" BUILD="$T/build2" VERSION=0.0.0-e2e-swap -j3 install PREFIX="$lib" >"$T/build2.log" 2>&1
    new=$(head -n1 "$lib/current")
    [ "$new" != "$old" ] && [ -f "$lib/$new" ] && ok "second build installed next to the first ($new)" || no "no second build (log: $T/build2.log)"
    hc reload >/dev/null 2>&1; sleep 2.5
    # hyprctl plugin list shows no paths, but the version: exactly one kickflip, and it is the new build
    pl=$(hc plugin list 2>&1)
    [ "$(grep -c '^Plugin hypr-kickflip ' <<<"$pl")" = 1 ] && grep -A3 '^Plugin hypr-kickflip ' <<<"$pl" | grep -q 'Version: 0.0.0-e2e-swap' &&
        ok "one reload swapped the builds (one kickflip loaded, the new version)" || no "swap failed: $(grep -A3 'hypr-kickflip' <<<"$pl" | tr '\n\t' '  ')"
    hc kickflip 2>/dev/null | head -1 | grep -q '0.0.0-e2e-swap.*active' && ok "new build active: $(hc kickflip | head -1)" || no "new build not active: $(hc kickflip 2>&1 | head -1)"
    grep -q "$new" "$H/.local/state/hyprbro/armed" 2>/dev/null && ! grep -q "$old" "$H/.local/state/hyprbro/armed" 2>/dev/null &&
        ok "sentinel moved to the new build" || no "sentinel: $(cat "$H/.local/state/hyprbro/armed" 2>/dev/null | head -3)"
    hc dispatch 'hl.dsp.focus({ workspace = 1 })' >/dev/null; sleep 1.2
    n=$(hc kickflip | sed -n 's/^transitions: \([0-9]*\) total.*/\1/p')
    [ "${n:-0}" -ge 1 ] && ok "the new build spins the cube" || no "no spin after the swap"
    b=$(hc -j getoption plugin:kickflip:flick_preset 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("str",""))' 2>/dev/null)
    [ "$b" = calmer ] && ok "fragment's round-2 options applied after the swap (flick_preset=$b)" || no "flick_preset = '$b'"
    grep -a -i -E "plugin.kickflip.*(error|unknown|invalid)|config error" "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" 2>/dev/null | head -3 >"$T/config-errors.txt"
    [ ! -s "$T/config-errors.txt" ] && ok "no config errors during the swap" || no "config errors: $(head -2 "$T/config-errors.txt")"
    cp "$XDG_RUNTIME_DIR/hypr/$NSIG/hyprland.log" "$T/hyprland.log" 2>/dev/null
    stop
    [ ! -s "$H/.local/state/hyprbro/armed" ] || ! grep -q "hypr-kickflip" "$H/.local/state/hyprbro/armed" && ok "sentinel disarmed after a clean exit" || no "sentinel line left after a clean exit"
fi

after=$(canary)
[ "$before" = "$after" ] && ok "real home untouched (canary)" || no "REAL HOME CHANGED (another agent or the integrator?): $(diff <(echo "$before") <(echo "$after") | head -5)"
log "e2e: $pass ok, $fail failed (sandbox $T)"
[ "$fail" = 0 ]
