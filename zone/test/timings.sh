#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export ZONE_CONFIG="$tmp/zone.toml" HYPRBRO_STATE="$tmp/state" HYPRBRO_NO_LIVE=1
zone="$root/bin/bro-zone"
[[ $("$zone" get ac.idle) = 300 ]]
printf '[ac]\nidle  = 300   # keep\nunknown = "still here"\n' >"$ZONE_CONFIG"
"$zone" set ac.idle 45
grep -Fx 'idle  = 45   # keep' "$ZONE_CONFIG"
grep -Fx 'unknown = "still here"' "$ZONE_CONFIG"
before=$(stat -c '%i %y' "$ZONE_CONFIG")
"$zone" set ac.idle 45
[[ $(stat -c '%i %y' "$ZONE_CONFIG") = "$before" ]]
for key in ac.screen_off ac.suspend battery.idle battery.screen_off battery.suspend ac.saver battery.saver; do
    "$zone" set "$key" 0
    [[ $("$zone" get "$key") = 0 ]]
done
[[ $("$zone" get | wc -l) = 8 ]]
for bad in -1 nan garbage 86401; do
    if "$zone" set ac.idle "$bad"; then exit 1; fi
done
if "$zone" set zone.lock 1; then exit 1; fi
"$zone" behavior chill skip
"$zone" behavior power_key logind
[[ $("$zone" behavior tap_to_sleep) = on ]]
"$zone" behavior tap_to_sleep off
[[ $("$zone" behavior tap_to_sleep) = off ]]
grep -Fx 'tap_to_sleep = false' "$ZONE_CONFIG"
if "$zone" behavior tap_to_sleep maybe; then exit 1; fi
[[ $("$zone" behavior caffeine_at_sign_in) = off ]]
"$zone" behavior caffeine_at_sign_in on
grep -Fx 'caffeine_at_sign_in = true' "$ZONE_CONFIG"
"$zone" reset
"$zone" settings | jq -e '.["zone.chill"] == "skip" and .["zone.power_key"] == "logind" and .["zone.tap_to_sleep"] == false and .["ac.idle"] == 300'
grep -Fx 'idle  = 300   # keep' "$ZONE_CONFIG"
grep -Fx 'unknown = "still here"' "$ZONE_CONFIG"
jq -e '.ac == {idle: 300, saver: 60, screen_off: 15, suspend: 0}
       and .battery == {idle: 180, saver: 0, screen_off: 10, suspend: 900}' "$HYPRBRO_STATE/zone/timings.json"
before=$(stat -c '%i %y' "$ZONE_CONFIG")
"$zone" reset
[[ $(stat -c '%i %y' "$ZONE_CONFIG") = "$before" ]]
if "$zone" reset ac.idle; then exit 1; fi
# The real reload client talks only to this test socket.
export HYPRBRO_RUNTIME="$tmp/runtime"
mkdir -m 700 "$HYPRBRO_RUNTIME"
python3 - "$zone" <<'PYTEST'
import os
from pathlib import Path
import socket
import subprocess
import sys

with socket.socket(socket.AF_UNIX) as server:
    server.bind(str(Path(os.environ["HYPRBRO_RUNTIME"]) / "zone.sock"))
    server.listen()
    server.settimeout(3)
    args = [sys.argv[1], "set", "ac.idle", "123"]
    env = dict(os.environ, HYPRBRO_NO_LIVE="0")
    with subprocess.Popen(args, env=env) as client:
        conn, _ = server.accept()
        with conn:
            assert conn.recv(64) == b"reload\n"
            conn.sendall(b"ok\n")
        assert client.wait(timeout=3) == 0
    subprocess.run(args, env=env, timeout=3, check=True)
PYTEST
# status: a leftover [zone] saver line is reported as retired; timings' saver lines are not
stub="$tmp/lib/zone"; mkdir -p "$stub"
printf '%s\n' '#!/bin/sh' "echo '{\"state\":\"idle\",\"since_s\":1,\"profile\":\"ac\",\"level\":\"full\",\"bailed\":false,\"idle_s\":300,\"saver\":\"deck\",\"saver_s\":60,\"screen_off_s\":15,\"suspend_s\":0,\"inhibit\":{\"user_s\":0,\"dbus\":0,\"logind_block\":\"\"},\"blocked\":\"\",\"power_key\":\"menu\",\"counters\":{\"savers\":0,\"straight_locks\":0,\"screens_off\":0}}'" >"$stub/hyprbro-zone"
chmod +x "$stub/hyprbro-zone"
printf '[ac]\nsaver = 60\n' >"$ZONE_CONFIG"
out=$(HYPRBRO_LIB="$tmp/lib" "$zone" status)
grep -F "the deck's saver 60s" <<<"$out" >/dev/null
if grep -F 'no longer read' <<<"$out" >/dev/null; then exit 1; fi
printf '[zone]\nsaver = "plasma"\n[ac]\nsaver = 60\n' >"$ZONE_CONFIG"
out=$(HYPRBRO_LIB="$tmp/lib" "$zone" status)
grep -F "zone.toml's [zone] saver line is no longer read" <<<"$out" >/dev/null
echo 'Zone timing checks passed'
