#!/usr/bin/env bash
# kickflip/test/send-walls-test.sh — patches/send-walls-handoff.patch, tested on a scratch copy of longboard/ + send/
# (the repo is not touched): with kickflip's walls flag for THIS Hyprland instance, bro-sendd's wallpaper follower
# parks Noctalia lazily (one timer, 3 s after the last workspace event) instead of switching it on every event; with
# no flag, a stale flag (another instance) or a broken one, it switches at once as before. No double switching.
set -uo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$here/.." && pwd)
export TMPDIR="${TMPDIR:-$HOME/.cache/hyprbro/tmp/kickflip}"
W=$(mktemp -d "$TMPDIR/send-walls-XXXX")
(cd "$REPO" && git archive HEAD longboard/lib send/lib) | tar -x -C "$W"
patch -p1 -d "$W" <"$here/patches/send-walls-handoff.patch" >"$W/patch.log" 2>&1 || { echo "patch failed: $(cat "$W/patch.log")"; exit 1; }
mkdir -p "$W/state/kickflip"
env -i HOME="$W/home" PATH=/usr/bin:/bin HYPRBRO_STATE="$W/state" XDG_STATE_HOME="$W/home/.local/state" XDG_CONFIG_HOME="$W/home/.config" \
    XDG_DATA_HOME="$W/home/.local/share" XDG_CACHE_HOME="$W/home/.cache" XDG_RUNTIME_DIR="$W/run" \
    python3 -I - "$W" <<'PY'
import json, sys, types
W = sys.argv[1]
sys.path[:0] = [W + "/longboard/lib", W + "/send/lib"]
from longboard import walls as lbwalls
from send import daemon
ok = fail = 0
def check(cond, what):
    global ok, fail
    if cond: ok += 1; print("  ok  ", what)
    else: fail += 1; print("  FAIL", what)

flag = f"{W}/state/kickflip/walls.json"
SIG = "11cbc6c577b84ffb1edf4df3fc5b6128c3ae6947_1_2"
F = lbwalls.Follower
check(not F.kickflip_draws(SIG), "no flag: Noctalia is switched per workspace")
json.dump({"version": 1, "instance": SIG, "pid": 1, "by": "hypr-kickflip"}, open(flag, "w"))
check(F.kickflip_draws(SIG), "flag for this instance: kickflip draws")
check(not F.kickflip_draws("someother_9_9"), "flag from another (crashed) instance never counts")
check(not F.kickflip_draws(None), "no Hyprland signature: never deferred")
open(flag, "w").write("{broken")
check(not F.kickflip_draws(SIG), "a broken flag counts as no flag")

# the daemon's socket2 handler: which timer does a workspace event schedule?
class FakeWalls:
    def __init__(self, draws): self.draws = draws
    def active(self): return True
    def kickflip_draws(self, sig): return self.draws
def run(draws, lines):
    timers = []
    d = types.SimpleNamespace(s2buf=b"", events=0, walls=FakeWalls(draws), sig=SIG,
                              cfg={"timing": {"game_settle_s": 1.0, "recheck_after_open_s": 2.0}},
                              at=lambda name, delay, keep_earlier=True: timers.append((name, delay, keep_earlier)))
    class Sock:
        def recv(self, n): return b"".join(l + b"\n" for l in lines)
    daemon.Daemon.on_socket2(d, Sock())
    return [t for t in timers if t[0] == "walls"]
t = run(False, [b"workspacev2>>2,2"])
check(t == [("walls", 0.0, True)], f"walls off: switched at once {t}")
t = run(True, [b"workspacev2>>2,2"])
check(t == [("walls", daemon.WALLS_PARK_S, False)], f"walls on: one lazy park, debounced {t}")
t = run(True, [b"workspacev2>>2,2", b"workspacev2>>3,3", b"focusedmonv2>>eDP-1,3"])
check(len(t) == 1 and t[0][1] == daemon.WALLS_PARK_S and t[0][2] is False, f"a burst of events: still one timer, pushed out {t}")
check(daemon.WALLS_PARK_S >= 1.0, "park delay is lazy (>= 1 s)")
print(f"send-walls: {ok} ok, {fail} failed")
sys.exit(1 if fail else 0)
PY
