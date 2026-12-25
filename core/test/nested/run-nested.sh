#!/usr/bin/env bash
. "$(dirname "$0")/../../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# core/test/nested/run-nested.sh — the HyprBro loader inside a REAL Hyprland (nested: a window on your
# screen), against a sandbox HOME. Checks what unit tests can't: hl.plugin.load gating, the panic key's
# in-process path + bro bail, bro unbail, and the crash ladder with real unclean exits (kill -9).
#
# Safety: talks to the nested instance only (hyprctl -i <its signature>). Its HOME/state/config are a
# throwaway dir; systemctl and notify-send are stubs on its PATH (so `bro bail` inside it can't stop your
# real services); it never touches the live instance and only kills the Hyprland PIDs it started. Needs a built pacer (pacer/build/hypr-pacer.so).
set -uo pipefail
# shellcheck disable=SC2016  # single-quoted snippets run in the nested sandbox shell on purpose
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
SO="$REPO/pacer/build/hypr-pacer.so"
halfpipe=$(Hyprland --version-json | jq -r 'select(.branch == "halfpipe") | .commit')
if [[ $halfpipe =~ ^[0-9a-f]{40}$ ]]; then
    SO=/usr/lib/bros-halfpipe/$halfpipe/hypr-pacer.so
fi
mkdir -p "$HOME/.cache/hyprbro/tmp/core" && T=$(mktemp -d "$HOME/.cache/hyprbro/tmp/core/nested-XXXX")
H="$T/home"
NPID="" NSIG=""
pass=0 fail=0
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
ok() { pass=$((pass + 1)); log "ok   $*"; }
no() { fail=$((fail + 1)); log "FAIL $*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }

[ -f "$SO" ] || { log "build pacer first: make -C $REPO/pacer build"; exit 1; }

# --- sandbox: minimal config = the HyprBro loader + one plugin fragment
mkdir -p "$H/.config/hypr/hyprbro" "$H/.local/bin" "$H/.local/lib/hyprbro/pacer" "$T/stubs"
cp "$REPO/hypr/hyprbro.lua" "$H/.config/hypr/"
cat >"$H/.config/hypr/hyprland.lua" <<'EOF'
hl.config({ cursor = { sync_gsettings_theme = false }, misc = { disable_hyprland_logo = true },
            decoration = { blur = { enabled = true }, glow = { enabled = true } } })
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })
pcall(require, "hyprbro")
EOF
# legacy style on purpose (like adopted hand-built blocks): a direct hl.plugin.load must go through the gate
cat >"$H/.config/hypr/hyprbro/40-pacer.lua" <<EOF
local cur = io.open(os.getenv("HOME") .. "/.local/lib/hyprbro/pacer/current"):read("l")
hl.plugin.load(os.getenv("HOME") .. "/.local/lib/hyprbro/pacer/" .. cur)
EOF
if [[ -n $halfpipe ]]; then
    echo 'HyprBro.load_plugin("pacer")' >"$H/.config/hypr/hyprbro/40-pacer.lua"
fi
V=$(sha256sum "$SO" | cut -c1-12)
cp "$SO" "$H/.local/lib/hyprbro/pacer/hypr-pacer-$V.so"
echo "hypr-pacer-$V.so" >"$H/.local/lib/hyprbro/pacer/current"
cp "$REPO/pacer/install/pacer-loader.lua" "$H/.local/lib/hyprbro/pacer/loader.lua"   # what make install puts there
cp "$REPO/pacer/install/tested-minors" "$H/.local/lib/hyprbro/pacer/"
# the panic key runs `bro bail --from-key` in the compositor's env (hypr/hyprbro.lua bail_now). Its signature
# is only known once Hyprland is up, so this test-only wrapper passes the instance on as HYPRBRO_HYPR_SIG.
printf '#!/bin/sh\nexport HYPRBRO_HYPR_SIG="${HYPRBRO_HYPR_SIG:-${HYPRLAND_INSTANCE_SIGNATURE:-}}"\nexec "%s/bin/bro" "$@"\n' "$REPO" \
    >"$H/.local/bin/bro" && chmod +x "$H/.local/bin/bro"
for s in systemctl notify-send; do printf '#!/bin/sh\necho "%s $*" >>"%s/stub.log"\nexit 0\n' "$s" "$T" >"$T/stubs/$s"; chmod +x "$T/stubs/$s"; done
ST="$H/.local/state/hyprbro"
mkdir -p "$ST/reload" && echo 0 >"$ST/reload/stamp"   # bro install creates it before the loader watches

# Everything this test starts gets a clean environment (env -i) with only sandbox values: an inherited
# XDG_CONFIG_HOME/XDG_DATA_HOME once let other components' unbail hooks write into the real ~/.config.
# The runtime dir stays real (the nested compositor's socket lives there); WAYLAND_DISPLAY only for the
# nested Hyprland itself (it opens its window on your session).
SANDBOX=(env -i HOME="$H" USER="$USER" LANG=C.UTF-8 PATH="$T/stubs:/usr/local/bin:/usr/bin:/bin"
    XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" HYPRBRO_ROOT="$REPO" HYPRBRO_NO_LIVE=1)
sandboxed() { "${SANDBOX[@]}" "$@"; }

start() {
    local before
    before=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))' 2>/dev/null)
    # a plain command (not the function) so $! is the compositor's own pid
    "${SANDBOX[@]}" WAYLAND_DISPLAY="$WAYLAND_DISPLAY" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
        Hyprland -c "$H/.config/hypr/hyprland.lua" >>"$T/hyprland.stdout" 2>&1 &
    NPID=$!
    NSIG=""
    for _ in $(seq 1 100); do
        NSIG=$(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'])" 2>/dev/null)
        [ -n "$NSIG" ] && break
        kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died at startup"; tail -n 20 "$T/hyprland.stdout"; return 1; }
        sleep 0.1
    done
    [ -n "$NSIG" ] || { log "nested instance did not show up"; return 1; }
    sleep 2.5 # plugins load after the first parse, then Hyprland parses again; notes fire after 2.5 s
}
nh() { hyprctl -i "$NSIG" "$@"; }
stop_clean() { nh dispatch exit >/dev/null 2>&1; for _ in $(seq 1 50); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done; kill "$NPID" 2>/dev/null; wait "$NPID" 2>/dev/null; NPID=""; }
crash() { kill -9 "$NPID" 2>/dev/null; wait "$NPID" 2>/dev/null; NPID=""; }
cleanup() { [ -n "$NPID" ] && kill "$NPID" 2>/dev/null; }
trap cleanup EXIT
pacer_loaded() { nh plugin list 2>/dev/null | grep -q hypr-pacer; }
lj() { jq -r "$1" "$ST/loader.json" 2>/dev/null; }

log "sandbox $T"
# 1. clean start: fragment runs, plugin loads through the gate, panic key bound
start || exit 1
check "1: pacer loaded from a fragment" pacer_loaded
check "1: the load went through the gate (attributed to pacer)" test "$(lj '.plugins[0].comp')" = pacer
check "1: loader.json written, decision ok" test "$(lj .guard.decision)" = ok
check "1: fragment recorded ok" test "$(lj '.fragments[0].ok')" = true
check "1: panic key bound (SUPER+CTRL+ALT+B)" bash -c "hyprctl -i '$NSIG' binds -j | jq -e '.[] | select(.key == \"B\" and .modmask == 76)'"

# 2. the panic key path (what the bind's Lua function does), with bro bail running inside the nested session
nh eval 'HyprBro.bail_now(HyprBro.paths_used, hl)' >/dev/null 2>&1
sleep 3
check "2: bailed marker by=key" grep -q "by=key" "$ST/bailed"
check "2: plugin unloaded" bash -c "! hyprctl -i '$NSIG' plugin list | grep -q hypr-pacer"
check "2: loader.json says bailed" test "$(lj .bailed)" = true
check "2: plain look: blur off" bash -c "hyprctl -i '$NSIG' getoption decoration:blur:enabled -j | jq -e '.bool == false or .int == 0'"
check "2: plain look: shader empty" bash -c "hyprctl -i '$NSIG' getoption decoration:screen_shader -j | jq -e '.str == \"\" or .str == \"[[EMPTY]]\"'"
check "2: bro bail ran its hooks/stubs (stub systemctl called)" grep -q "systemctl --user list-units" "$T/stub.log"

# 3. unbail from outside (like from a terminal), aimed at the nested instance
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" "$REPO/bin/bro" unbail >"$T/unbail.out" 2>&1
sleep 3
check "3: marker gone" test ! -e "$ST/bailed"
check "3: plugin back" pacer_loaded

# 4. crash ladder: kill -9 (lock file stays) -> next start benched; again -> auto-bail
crash
start || exit 1
check "4: after one crash: benched" test "$(lj .guard.decision)" = bench
check "4: pacer NOT loaded while benched" bash -c "! hyprctl -i '$NSIG' plugin list | grep -q hypr-pacer"
check "4: fragment still ran" test "$(lj '.fragments[0].ok')" = true
crash
start || exit 1
check "5: after two crashes in 10 min: bailed automatically" grep -q "by=auto" "$ST/bailed"
check "5: pacer not loaded" bash -c "! hyprctl -i '$NSIG' plugin list | grep -q hypr-pacer"
# 6. clean exit is not a crash: unbail, exit cleanly, start again -> ok and loaded
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" "$REPO/bin/bro" unbail >"$T/unbail2.out" 2>&1
stop_clean
start || exit 1
check "6: after a clean exit the guard says ok" test "$(lj .guard.decision)" = ok
check "6: pacer loaded again" pacer_loaded
stop_clean

if [[ -n $halfpipe ]]; then
    # A user-local copy, even byte-identical, cannot replace the package.
    start || exit 1
    check "8: loaded the packaged Pacer" test "$(lj '.plugins[0].path')" = "$SO"
    nh plugin unload "$SO"
    nh plugin load "$H/.local/lib/hyprbro/pacer/hypr-pacer-$V.so" >"$T/refused" 2>&1 || true
    check "8: Halfpipe refused a local copy before loading" grep -Fq 'does not match this Halfpipe build' "$T/refused"
    check "8: no stray Pacer" bash -c "! hyprctl -i '$NSIG' plugin list | grep -q hypr-pacer"
    nh plugin load "$SO"
    check "8: packaged Pacer loads again" pacer_loaded
else
# 8. the adopted machine's move: legacy hand-built pacer (old path, verbatim block) -> HyprBro build (new
#    path) through pacer's own hook + the reload stamp, live, and back again. Exactly one pacer at any time.
LEG="$H/.local/lib/hypr-pacer"
mkdir -p "$LEG" "$ST/adopt" "$ST/installed"
cp "$SO" "$LEG/hypr-pacer-0123456789ab.so" && echo hypr-pacer-0123456789ab.so >"$LEG/current"
cp "$REPO/pacer/install/pacer-loader.lua" "$LEG/loader.lua" && cp "$REPO/pacer/install/tested-minors" "$LEG/"
printf '%s\n' '-- hypr-pacer plugin (hand-built)' 'local pacerOk, pacer = pcall(dofile, os.getenv("HOME") .. "/.local/lib/hypr-pacer/loader.lua")' \
    'if pacerOk then pacer.setup({ border_fps = 15 }) end' >"$ST/adopt/hyprland.lua.orig"
echo time=test >"$ST/installed/pacer"
mv "$H/.local/lib/hyprbro/pacer" "$T/hyprbro-pacer-build"   # not built by HyprBro yet
pacer_hook() { sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_COMPONENT=pacer "$REPO/pacer/hooks/install" --fragment; }
pacer_count() { hyprctl -i "$NSIG" plugin list -j 2>/dev/null | jq '[.[] | select(.name == "hypr-pacer")] | length'; }
NSIG=""
pacer_hook   # adopted: writes the verbatim block
start || exit 1
check "8: adopted block loads the legacy build" bash -c "[ \"\$(jq -r '[.plugins[] | select(.loaded) | .path][0]' '$ST/loader.json')\" = '$LEG/hypr-pacer-0123456789ab.so' ]"
check "8: deck/send can't touch it while adopted" bash -c "HOME='$H' HYPRBRO_ROOT='$REPO' HYPRBRO_COMPONENT=pacer env -u XDG_CONFIG_HOME -u XDG_STATE_HOME -u XDG_CACHE_HOME -u XDG_DATA_HOME '$REPO/pacer/hooks/send' chill && grep -q 'hypr-pacer/loader.lua' '$H/.config/hypr/hyprbro/40-pacer.lua'"
# "bro pin rebuild pacer": a HyprBro build appears, then hooks/rebuilt (= install --fragment) switches over
mv "$T/hyprbro-pacer-build" "$H/.local/lib/hyprbro/pacer"
s0=$(cat "$ST/reload/stamp" 2>/dev/null)
pacer_hook
check "8: the switch requested a reload (stamp changed)" bash -c "[ \"\$(cat '$ST/reload/stamp')\" != '$s0' ]"
sleep 3   # Hyprland's watcher reloads; the plugin is swapped
check "8: now loaded from the HyprBro build" bash -c "jq -r '[.plugins[] | select(.loaded) | .path][0]' '$ST/loader.json' | grep -q '/.local/lib/hyprbro/pacer/hypr-pacer-'"
check "8: exactly one pacer loaded after the swap ($(pacer_count))" test "$(pacer_count)" = 1
check "8: compositor alive after the swap" kill -0 "$NPID"
# round 3: the re-synced build's covered_cull, off by default, switched by `bro pacer set` (one reload each way)
cull() { hyprctl -i "$NSIG" getoption plugin:pacer:covered_cull -j 2>/dev/null | jq -r '.int // (if .bool then 1 else 0 end)'; }
check "8: covered_cull exists in this build, off by default ($(cull))" test "$(cull)" = 0
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" "$REPO/bin/bro" pacer set covered_cull true >"$T/cull.out" 2>&1
sleep 3
check "8: bro pacer set covered_cull true → live option on ($(cull))" test "$(cull)" = 1
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" "$REPO/bin/bro" pacer set covered_cull false >>"$T/cull.out" 2>&1
sleep 3
check "8: …and off again ($(cull)), still exactly one pacer ($(pacer_count))" test "$(cull)" = 0 -a "$(pacer_count)" = 1
# rollback, the one-liner from the REPORT: bro pacer use legacy (HyprBro build parked as current.off) and back
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" "$REPO/bin/bro" pacer use legacy >"$T/use.out" 2>&1
sleep 3
check "8: rollback (bro pacer use legacy): legacy build again" bash -c "[ \"\$(jq -r '[.plugins[] | select(.loaded) | .path][0]' '$ST/loader.json')\" = '$LEG/hypr-pacer-0123456789ab.so' ]"
check "8: rollback: exactly one pacer ($(pacer_count))" test "$(pacer_count)" = 1
check "8: rollback: HyprBro build parked, not deleted" test -f "$H/.local/lib/hyprbro/pacer/current.off"
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" "$REPO/bin/bro" pacer use hyprbro >>"$T/use.out" 2>&1
sleep 3
check "8: bro pacer use hyprbro: HyprBro build again" bash -c "jq -r '[.plugins[] | select(.loaded) | .path][0]' '$ST/loader.json' | grep -q '/.local/lib/hyprbro/pacer/hypr-pacer-'"
check "8: …exactly one pacer ($(pacer_count)), compositor alive" bash -c "[ '$(pacer_count)' = 1 ] && kill -0 $NPID"

fi

# 9. reload batching in the real compositor: count configreloaded on the nested socket2 (the perf audit's method)
cat >"$T/s2count.py" <<'PY'
import os, socket, sys, time
sock, out = sys.argv[1], sys.argv[2]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(sock)
s.settimeout(0.2)
n, buf = 0, b""
open(out, "w").write("0\n")
print("ready", flush=True)
while not os.path.exists(out + ".stop"):
    try:
        chunk = s.recv(65536)
    except socket.timeout:
        continue
    if not chunk:
        break
    buf += chunk
    *lines, buf = buf.split(b"\n")
    n += sum(1 for l in lines if l.startswith(b"configreloaded>>"))
    open(out, "w").write("%d\n" % n)
PY
python3 -I "$T/s2count.py" "$XDG_RUNTIME_DIR/hypr/$NSIG/.socket2.sock" "$T/s2.count" >"$T/s2.out" 2>&1 &
S2PID=$!
for _ in $(seq 1 50); do grep -q ready "$T/s2.out" 2>/dev/null && break; sleep 0.1; done
reloads() { sleep 1.5; head -n1 "$T/s2.count"; }
batch='. "$HYPRBRO_ROOT/core/lib/hooks.sh"; export HYPRBRO_BATCH=1
for i in 1 2 3; do echo "-- t$i $RANDOM" | HYPRBRO_COMPONENT=t$i bro_fragment 7$i t$i; done
bro_reload_commit'
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" bash -c "$batch"
check "9: 3 fragment writes in one batch = exactly 1 configreloaded in Hyprland (got $(reloads))" test "$(head -n1 "$T/s2.count")" = 1
sandboxed HYPRLAND_INSTANCE_SIGNATURE="$NSIG" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; echo "-- solo $RANDOM" | HYPRBRO_COMPONENT=t1 bro_fragment 71 t1'
check "9: a standalone fragment write = 1 more (got $(reloads))" test "$(head -n1 "$T/s2.count")" = 2
check "9: the new fragments loaded (index)" bash -c "jq -e '[.fragments[].file] | index(\"73-t3.lua\") != null' '$ST/loader.json'"
check "9: listed from the index, no ls" test "$(lj .listing)" = index
: >"$T/s2.count.stop"
kill "$S2PID" 2>/dev/null
stop_clean
log "nested: $pass passed, $fail failed (log: $T/hyprland.stdout, sandbox kept: $T)"
[ "$fail" -eq 0 ]
