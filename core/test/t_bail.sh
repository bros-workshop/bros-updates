#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Bail / unbail, including the failure paths (no Hyprland, broken hooks, no jq/python, no helper lib,
# read-only state dir).
T_NAME=bail
. "$(dirname "$0")/lib.sh"
set -u

# --- 1. no Hyprland running: marker + hooks, nothing else
t_world bail1
t_fake_component alpha 20
t_fake_component bravo 30
printf '#!/bin/sh\nexit 3\n' >"$R/bravo/hooks/bail"
out=$("$R/bin/bro" bail 2>&1)
st="$XDG_STATE_HOME/hyprbro"
check "marker written" test -f "$st/bailed"
check "marker says by=user" contains "$st/bailed" "by=user"
check "alpha bail hook ran" contains "$CALLS" "hook alpha bail"
check "failing hook reported" grep -q "bravo: bail hook failed (exit 3)" <<<"$out"
check "no hyprctl without a Hyprland" bash -c "! grep -q '^hyprctl' '$CALLS'"
check "status says bailed" "$R/bin/bro" bail --status
"$R/bin/bro" unbail >/dev/null 2>&1
check "unbail removes marker" test ! -e "$st/bailed"
check "alpha unbail hook ran" contains "$CALLS" "hook alpha unbail"
check_not "status after unbail" "$R/bin/bro" bail --status

# --- 2. a (fake) running Hyprland, found the TTY way (no HYPRLAND_INSTANCE_SIGNATURE), effect units active
t_world bail2
# Let the fake session look live only inside this fixture. Host commands stay stubbed.
cat >"$W/stubs/getent" <<'EOF'
#!/usr/bin/env bash
[ "$1" = passwd ] && printf 'bail-fixture:x:1000:1000::%s:/usr/bin/bash\n' "$HOME"
EOF
chmod +x "$W/stubs/getent"
t_fake_component alpha 20
t_fake_hyprland
printf 'cursor-fluid.service loaded active running x\nhyprbro-fx-sparkle.service loaded active running y\nsshd.service loaded active running z\n' >"$W/active-units"
mkdir -p "$HOME/.local/lib/hyprbro/drip" && : >"$HOME/.local/lib/hyprbro/drip/hypr-drip-abc.so"
HYPRBRO_NO_LIVE=0 "$R/bin/bro" bail >/dev/null 2>&1
check "shader cleared via eval" contains "$CALLS" "hyprctl --instance $HSIG eval hl.config"
check "reload issued" contains "$CALLS" "hyprctl --instance $HSIG reload"
check "leftover .so unloaded" contains "$CALLS" "plugin unload $HOME/.local/lib/hyprbro/drip/hypr-drip-abc.so"
check "fluid unit stopped" contains "$CALLS" "systemctl --user stop cursor-fluid.service"
check "fx unit stopped" contains "$CALLS" "systemctl --user stop hyprbro-fx-sparkle.service"
check_not "unrelated unit untouched" contains "$CALLS" "stop sshd.service"
check "notified" contains "$CALLS" "notify 1 8000"
# reload order: marker must exist before the reload
check "marker before reload" test -f "$XDG_STATE_HOME/hyprbro/bailed"
: >"$CALLS"
HYPRBRO_NO_LIVE=0 "$R/bin/bro" unbail >/dev/null 2>&1
check "units restarted" contains "$CALLS" "systemctl --user start cursor-fluid.service"
check "unbail reload" contains "$CALLS" "hyprctl --instance $HSIG reload"
# a benched/bailed decision of the running session is cleared
mkdir -p "$XDG_STATE_HOME/hyprbro"
echo "boot $HPID 1 2 $HSIG bench" >"$XDG_STATE_HOME/hyprbro/sessions"
echo "boot 999999 1 2 old bail" >>"$XDG_STATE_HOME/hyprbro/sessions"
HYPRBRO_NO_LIVE=0 "$R/bin/bro" unbail >/dev/null 2>&1
check "live session un-benched" grep -q "^boot $HPID 1 2 $HSIG ok$" "$XDG_STATE_HOME/hyprbro/sessions"
check "crash history forgotten on unbail" bash -c "! grep -q '^boot 999999' '$XDG_STATE_HOME/hyprbro/sessions'"
t_kill_hyprland

# --- 2b. unbail puts the plugins back as a login does: the hooks run as one batch with the level Send recorded,
# a level change made while bailed reaches every component (Kickflip's cube is off at locked-in), one reload at the end
t_world bail2b
cat >"$W/stubs/getent" <<'EOF'
#!/usr/bin/env bash
[ "$1" = passwd ] && printf 'bail-fixture:x:1000:1000::%s:/usr/bin/bash\n' "$HOME"
EOF
chmod +x "$W/stubs/getent"
cp -a "$REPO/send" "$R/"
t_fake_component kick 50
echo time=test >"$XDG_STATE_HOME/hyprbro/installed/send"
printf '#!/usr/bin/env bash\necho "hook kick send $1" >>"$CALLS"\n' >"$R/kick/hooks/send"
cat >"$R/kick/hooks/unbail" <<'EOF'
#!/usr/bin/env bash
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
echo "hook kick unbail send=$HYPRBRO_SEND" >>"$CALLS"
echo "-- kick $RANDOM" | bro_fragment 50 kick
EOF
st="$XDG_STATE_HOME/hyprbro"
mkdir -p "$st/reload" && echo 0 >"$st/reload/stamp"
send_apply() { python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from send import config, state
state.apply({"level": sys.argv[2], "power_level": "chill", "mode": "auto", "reasons": ["test"]}, config.load()[0], by="test")' \
    "$R/send/lib" "$1" >>"$W/send.out" 2>&1; }
send_apply locked-in
t_fake_hyprland
HYPRBRO_NO_LIVE=0 "$R/bin/bro" bail >/dev/null 2>&1
: >"$CALLS"
send_apply chill   # the game ended while bailed
check_not "bailed: Send ran no component hook" contains "$CALLS" "hook kick send"
check "bailed: the level change is kept pending" contains "$st/send.json" '"unapplied": true'
echo 0 >"$st/reload/stamp"
HYPRBRO_NO_LIVE=0 "$R/bin/bro" unbail >"$W/unbail.out" 2>&1
check "unbail: the level change made while bailed reached the component" contains "$CALLS" "hook kick send chill"
check_not "unbail: nothing pending afterwards" contains "$st/send.json" unapplied
check "unbail hooks get the level Send recorded" contains "$CALLS" "hook kick unbail send=chill"
check "no reload in the middle of the unbail hooks (stamp: $(cat "$st/reload/stamp"))" test "$(cat "$st/reload/stamp")" = 0
check "exactly one reload, after the hooks" test "$(grep -c "^hyprctl --instance $HSIG reload" "$CALLS")" = 1
check_not "the batch is closed" test -e "$st/reload.pending"
t_kill_hyprland

# --- 3. from the panic key: the Lua side already wrote by=key; bro bail must keep it
t_world bail3
mkdir -p "$XDG_STATE_HOME/hyprbro"
printf 'by=key\nreason=panic key\n' >"$XDG_STATE_HOME/hyprbro/bailed"
"$R/bin/bro" bail --from-key >/dev/null 2>&1
check "from-key keeps by=key" contains "$XDG_STATE_HOME/hyprbro/bailed" "by=key"

# --- 4. everything else broken: no jq/python on PATH, helper library gone, a hook that hangs
t_world bail4
t_fake_component alpha 20
printf '#!/bin/sh\nsleep 30\n' >"$R/alpha/hooks/bail"
rm -f "$R/core/lib/hooks.sh"
mkdir -p "$W/minbin"
for b in bash sh env cat date sed sort cut head mkdir mv rm stat readlink dirname basename timeout grep awk id printf sleep; do
    p=$(command -v "$b") && ln -sf "$p" "$W/minbin/$b"
done
start=$(date +%s)
out=$(PATH="$W/stubs:$W/minbin" "$R/core/libexec/bro-bail" 2>&1)
rc=$?
dur=$(($(date +%s) - start))
check "bail works without lib/jq/python (rc=$rc)" test "$rc" -eq 0
check "marker written in broken world" test -f "$XDG_STATE_HOME/hyprbro/bailed"
check "hung hook cut off at 5 s (took ${dur}s)" test "$dur" -le 9
check "timeout reported" grep -q "timed out after 5 s" <<<"$out"

# --- 5. read-only state dir: precise error, non-zero exit
t_world bail5
mkdir -p "$XDG_STATE_HOME/hyprbro"
chmod 0555 "$XDG_STATE_HOME/hyprbro"
out=$("$R/bin/bro" bail 2>&1)
rc=$?
chmod 0755 "$XDG_STATE_HOME/hyprbro"
check "read-only state: exit 1" test "$rc" -eq 1
check "read-only state: says why" grep -q "can't write the state dir" <<<"$out"

# --- 6. the loader honors the marker bro bail wrote (end-to-end with the real loader file)
t_world bail6
"$R/bin/bro" bail >/dev/null 2>&1
mkdir -p "$W/cfg/hyprbro"
echo 'RAN = true' >"$W/cfg/hyprbro/10-x.lua"
cat >"$W/probe.lua" <<'LUA'
HYPRBRO_NO_AUTORUN = true
local L = dofile(arg[1])
hl = { plugin = { load = function() end }, config = function() end, get_config = function() return nil end }
local st = L.run({ guard = "off" }, hl)
print(st.bailed, RAN)
LUA
res=$(HYPRBRO_HYPR="$W/cfg" lua5.5 "$W/probe.lua" "$R/hypr/hyprbro.lua" 2>&1)
check "loader sees bro bail's marker (got: $res)" test "$res" = "true	nil"

# The independent Pacer decision used to stay "skipped" after unbail.
t_world pacer
lib=$HOME/.local/lib/hyprbro/pacer
mkdir -p "$lib" "$XDG_STATE_HOME/hypr-pacer" "$XDG_STATE_HOME/hyprbro/installed"
echo 'skipped here' >"$XDG_STATE_HOME/hypr-pacer/session"
touch "$lib/hypr-pacer-abc.so" "$XDG_STATE_HOME/hyprbro/installed/pacer"
echo hypr-pacer-abc.so >"$lib/current"
cp "$R/pacer/install/tested-minors" "$lib/"
cp "$R/pacer/install/pacer-loader.lua" "$lib/loader.lua"
"$R/pacer/hooks/install" --fragment
cat >"$W/probe.lua" <<'LUA'
local root = arg[1]
local seen = 0
hl = { plugin = {load = function() seen = seen + 1 end}, animation = function() end,
       get_config = function() end, version = function() return "0.57.2" end }
HyprBro = { paths_used = {lib = root}, plugin_path = function() return root .. "/pacer/hypr-pacer-abc.so" end }
dofile(arg[2])
assert(seen == 1)
hl.version = function() return "0.99.0" end
dofile(arg[2])
assert(seen == 1)
LUA
export HYPRLAND_INSTANCE_SIGNATURE=here
check "managed Pacer follows unbail while retaining its tested-minor guard" lua5.5 "$W/probe.lua" "${lib%/*}" "$XDG_CONFIG_HOME/hypr/hyprbro/40-pacer.lua"
cat > "$W/stubs/notify-send" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" >>"$CALLS"
echo restore
SH
touch "$XDG_STATE_HOME/hyprbro/bailed"
mkdir -p "$XDG_RUNTIME_DIR/hypr/here"
(cd "$XDG_RUNTIME_DIR/hypr/here" && python3 -I -c 'import socket; socket.socket(socket.AF_UNIX).bind(".socket.sock")')
HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG=here "$R/bin/bro" session @effects effects >"$W/offer" 2>&1
check "notification has an effects action" contains "$CALLS" "restore=Restore effects"
check "its card stays as long as the button works" contains "$CALLS" "90000"
check_not "action invokes unbail" test -e "$XDG_STATE_HOME/hyprbro/bailed"
check_not "cleared stale same-session Pacer skip" test -e "$XDG_STATE_HOME/hypr-pacer/session"

t_done
