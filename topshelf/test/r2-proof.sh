#!/usr/bin/env bash
# r2-proof.sh - round 2 evidence run in the nested test bed, started only when the live session is quiet
# (no measurement for 60 s, no keystrokes for 20 s). Jitter before/after (round-1 island restored from git for the
# "before" pass, then the current one hot-reloaded), then any extra shoot.sh sets given as arguments.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS="$(dirname "$HERE")"
S="$HOME/.cache/hyprbro/tmp/topshelf/scripts"; mkdir -p "$S"
k() { awk '/^ *1:/{s=0; for(i=2;i<=NF;i++) if ($i ~ /^[0-9]+$/) s+=$i; else break; print s}' /proc/interrupts; }
while :; do
    "$HERE/wait-idle.sh" 60 >/dev/null
    a=$(k); sleep 20; b=$(k)
    [ "$a" = "$b" ] || continue
    "$HERE/testbed.sh" start --profile cockpit ${TB_TWO:+--two} && break
    sleep 30
done
sleep 3
if [ "${SKIP_BEFORE:-0}" != 1 ]; then
    cp "$TS/plugin/island.luau" "$S/island.new.luau"
    git -C "$TS/.." show 91ed8fd:topshelf/plugin/island.luau > "$TS/plugin/island.luau"
    sleep 2
    JTAG=-before "$HERE/shoot.sh" jitter
    cp "$S/island.new.luau" "$TS/plugin/island.luau"
    sleep 2
fi
[ "${SKIP_JITTER:-0}" = 1 ] || JTAG=-after "$HERE/shoot.sh" jitter
for set in "$@"; do "$HERE/shoot.sh" "$set"; done
"$HERE/testbed.sh" stop
git -C "$TS/.." diff --quiet -- topshelf/plugin/island.luau && echo "island.luau restored OK" || echo "WARNING: island.luau differs from HEAD"
