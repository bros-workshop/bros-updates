#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro bail under HYPRBRO_NO_LIVE=1: touches nothing live, unless HYPRBRO_HYPR_SIG names a live instance
# (the nested test uses that to reach its own compositor).
T_NAME=bail_nolive
# shellcheck source=core/test/lib.sh
. "$(dirname "$0")/lib.sh"
set -u

t_world nolive
st="$XDG_STATE_HOME/hyprbro"
# a live instance is a socket file under $XDG_RUNTIME_DIR/hypr/<sig>/ (bind relative to the dir: the path
# would be too long for a unix socket otherwise)
mkdir -p "$XDG_RUNTIME_DIR/hypr/fakesig"
python3 -I -c 'import os, socket
os.chdir(os.path.join(os.environ["XDG_RUNTIME_DIR"], "hypr", "fakesig"))
socket.socket(socket.AF_UNIX).bind(".socket.sock")'

# (a) NO_LIVE, the signature only in the environment (not explicit): marker yes, nothing live
HYPRLAND_INSTANCE_SIGNATURE=fakesig "$R/bin/bro" bail >/dev/null 2>&1
check "(a) marker written" test -f "$st/bailed"
check "(a) no live calls (stub log empty)" test ! -s "$CALLS"

# (b) NO_LIVE with HYPRBRO_HYPR_SIG naming the live instance: hyprctl is called for it
rm -f "$st/bailed"
: >"$CALLS"
HYPRBRO_HYPR_SIG=fakesig "$R/bin/bro" bail >/dev/null 2>&1
check "(b) marker written" test -f "$st/bailed"
check "(b) hyprctl called on the named instance" contains "$CALLS" "hyprctl --instance fakesig"

# (c) NO_LIVE with an explicit instance that has no socket: as (a), nothing live
rm -f "$st/bailed"
: >"$CALLS"
HYPRBRO_HYPR_SIG=nosuch "$R/bin/bro" bail >/dev/null 2>&1
check "(c) marker written" test -f "$st/bailed"
check "(c) no live calls (stub log empty)" test ! -s "$CALLS"

t_done
