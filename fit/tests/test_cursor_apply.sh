#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# shellcheck disable=SC2015 # ok/bad never fail
# fit/tests/test_cursor_apply.sh — picking a cursor look under a kill timer (field report 2026-12-04: "couldn't
# apply look, exit 143" for Neon: Customize's runner stops a command after 5 s and drawing a new set takes longer).
# Throwaway HOME (env -i, all XDG_* inside it), no compositor, nothing live; HYPRBRO_FIT_SYNC=0 takes the
# session's path, where the detached worker draws. The runner below behaves like Noctalia's runAsync: its own
# process group, SIGTERM to the group, SIGKILL 100 ms later.
#   - every look returns well inside 5 s and then lands by itself
#   - config files never name a theme that isn't complete on disk, at any moment
#   - killing the command (and its whole process group) does not stop the drawing
#   - a newer pick wins; a drawing failure is reported and leaves the old cursor
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
T="${FIT_TEST_DIR:-$HOME/.cache/hyprbro/tmp/fit}/cursor-apply"
rm -rf "$T"; mkdir -p "$T/home" "$T/tmp" "$T/stubs" "$T/broken"
H="$T/home" C="$T/home/.config" I="$T/home/.local/share/icons" S="$T/home/.local/state/hyprbro/fit"
P=0 F=0
ok() { P=$((P + 1)); echo "  ok   $*"; }
bad() { F=$((F + 1)); echo "  FAIL $*"; }
for c in hyprctl systemctl notify-send gsettings sudo pkill; do
    printf '#!/bin/sh\necho "%s $*" >>"%s/stubs.log"\n' "$c" "$T" >"$T/stubs/$c"; chmod +x "$T/stubs/$c"
done
printf '#!/bin/sh\necho "hyprcursor-util: broken on purpose" >&2\nexit 1\n' >"$T/broken/hyprcursor-util"; chmod +x "$T/broken/hyprcursor-util"
E=(env -i PATH="$T/stubs:/usr/bin:/bin" HOME="$H" XDG_CONFIG_HOME="$C" XDG_DATA_HOME="$H/.local/share"
   XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache" LANG=C.UTF-8 TMPDIR="$T/tmp" HYPRBRO_ROOT="$ROOT"
   HYPRBRO_NO_LIVE=1 GSETTINGS_BACKEND=memory NO_COLOR=1)
cur() { "${E[@]}" HYPRBRO_FIT_SYNC=0 "$FIT/lib/cursorcli" "$@"; }

cat >"$T/runner.py" <<'PY'
"""runner.py SECONDS|job:DIR cmd...: Noctalia's kill, at a deadline or as soon as a cursor worker was started.
The deadline leaves out the time the command stood in line for the processor: that is the other programs' doing."""
import os, signal, subprocess, sys, time
when, argv = sys.argv[1], sys.argv[2:]
start = time.monotonic()
p = subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT)
if when.startswith("job:"):
    while p.poll() is None and not os.path.exists(when[4:] + "/cursor-progress") and time.monotonic() - start < 60:
        time.sleep(0.02)
    expired = p.poll() is None
else:
    delays = {}
    def in_line():
        left = [p.pid]
        while left:
            pid = left.pop()
            try:
                delays[pid] = int(open(f"/proc/{pid}/schedstat").read().split()[1]) / 1e9
                left += map(int, open(f"/proc/{pid}/task/{pid}/children").read().split())
            except (OSError, IndexError):
                pass
        return sum(delays.values())
    while p.poll() is None and time.monotonic() - start - in_line() < float(when):
        time.sleep(0.02)
    expired = p.poll() is None
if expired:
    os.killpg(p.pid, signal.SIGTERM); time.sleep(0.1)
    try: os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError: pass
out = p.communicate()[0].decode(errors="replace")
code = 128 - p.returncode if p.returncode < 0 else p.returncode
print("%d %d" % (code, (time.monotonic() - start - (0 if when.startswith("job:") else in_line())) * 1000))
print(out)
PY

# every theme the three login/session files name is complete on disk
forget() { rm -rf "$I/$1" "$I/$1-Still" "$H/.cache/hyprbro/tmp/fit/themes/cursors"; }   # neither installed nor parked
named() {
    { sed -n 's/^export HYPRCURSOR_THEME=//p' "$C/uwsm/env.d/50-hyprbro-fit"
      sed -n 's/.*"HYPRCURSOR_THEME", "\([^"]*\)".*/\1/p' "$C/hypr/hyprbro/30-fit.lua"
      sed -n 's/^Inherits=//p' "$H/.icons/default/index.theme"; } | sort -u
}
whole() {
    local n bad_=""
    for n in $(named); do
        [ -f "$I/$n/hyprcursors/default.hlc" ] && [ -f "$I/$n/manifest.hl" ] && [ -f "$I/$n/.hyprbro-fit-stamp" ] || bad_="$bad_ $n"
    done
    [ -z "$bad_" ] || { echo "$bad_"; return 1; }
}
settle() { # wait for every worker
    local i
    for ((i = 0; i < 2400; i++)); do
        compgen -G "$S/cursor-job.*" >/dev/null || return 0
        whole >/dev/null || { bad "a file named an unfinished theme while drawing: $(whole)"; return 1; }
        sleep .25
    done
    bad "worker never finished: $(tail -3 "$S/cursor-build.log")"; return 1
}

echo "== setup: golden-era, rainbow drawn"
"${E[@]}" "$ROOT/longboard/bin/bro-longboard" ride golden-era --no-hooks >/dev/null || { echo "ride failed"; exit 1; }
"${E[@]}" HYPRBRO_FIT_SYNC=1 "$FIT/hooks/deck" "$H/.local/state/hyprbro/deck.json" >"$T/setup.log" 2>&1 \
    && whole && ok "rainbow applied" || { bad "setup: $(tail -3 "$T/setup.log")"; exit 1; }

# The status command and Doctor use the same read-only hook. A check on a
# cold cache should leave no directory or entry in the uninstall ledger.
before_dirs=$(sha256sum "$S/dirs-created")
"${E[@]}" TMPDIR="$T/cold-cache" "$FIT/bin/bro-fit" status >"$T/status.log" || :
grep -q '^fit:' "$T/status.log" && [[ ! -e "$T/cold-cache" && $(sha256sum "$S/dirs-created") == "$before_dirs" ]] \
    && ok "status left the cache and directory ledger alone" || { bad "status wrote to the cold cache"; exit 1; }

echo "== 12.4 worker left a still pointer after release/current switched"
# The older worker could only see its own Still set. The staged animation
# was complete the whole time but had no legacy cursors/default file.
mv "$I/HyprBro-Rainbow" "$T/animated"
"${E[@]}" bash -ec '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; . "$HYPRBRO_ROOT/fit/lib/fit.sh"; fit_publish_files full-send'
mv "$T/animated" "$I/HyprBro-Rainbow"
[[ $(named) == HyprBro-Rainbow-Still ]] || { bad "missing stand-in"; exit 1; }
mkdir -p "$S/../installed"
rm -f "$S/unready"
echo full-send >"$S/../send"
echo failed >"$S/cursor-job.legacy"
"${E[@]}" HYPRBRO_FIT_SYNC=1 python3 -B - "$FIT/lib" <<'PY' || { bad "upgrade recovery"; exit 1; }
import fcntl, json, os, sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import ready, tidy
state, folder = ready.STATE, ready.NOTE.parent
job, deck = folder / "cursor-job.legacy", state / "deck.json"
saved = json.loads(deck.read_text())
with patch.object(ready.subprocess, "run") as run:
    ready.recover_pointer()  # uninstalled
    (state / "installed/fit").touch()
    (state / "bailed").touch()
    ready.recover_pointer()
    (state / "bailed").unlink()
    (state / "hold").mkdir(exist_ok=True)
    (state / "hold/fit").touch()
    ready.recover_pointer()
    (state / "hold/fit").unlink()
    for change in ({"animation": "still"}, {"look": "neon"}, {"theme": "Custom"}, {"size": 64}):
        deck.write_text(json.dumps(dict(saved, cursor=saved["cursor"] | change)))
        ready.recover_pointer()
    deck.write_text(json.dumps(saved))
    (state / "send").write_text("locked-in\n")
    ready.recover_pointer()
    (state / "send").write_text("full-send\n")
    session = folder / "session-deck.json"
    session.write_text(json.dumps(dict(saved, cursor={"stance": "goofy"})))
    ready.recover_pointer()
    session.unlink()
    progress = folder / "cursor-progress"
    progress.write_text(job.name + "\nRainbow\n")
    ready.recover_pointer()
    progress.unlink()
    for status in ("shown", ""):  # could still be running in this boot
        job.write_text(status)
        ready.recover_pointer()
    run.assert_not_called()
    before = int(tidy.boot_time()) - 120
    os.utime(folder / "last-apply.json", (before + 2, before + 2))
    os.utime(job, (before + 1, before + 1))
    ready.recover_pointer()  # empty, but the choice is newer
    job.write_text("shown")
    os.utime(job, (before + 1, before + 1))
    ready.recover_pointer()  # superseded by a later apply
    run.assert_not_called()
    os.utime(deck, (before, before))
    for status, offset in (("", 1), ("failed", 3), ("shown", 3)):
        job.write_text(status)
        os.utime(job, (before + offset, before + offset))
        ready.recover_pointer()
        run.assert_called_once()
        run.reset_mock()

# Doctor should offer recovery only after sign-in has settled, and never start it.
def setting(schema, key):
    return {"cursor-theme": "'HyprBro-Rainbow-Still'", "cursor-size": "48"}[key]

login = state / "session.log"
login.touch()
with patch.object(tidy, "boot_time", return_value=before + 10), \
        patch.object(ready.fitapply, "gs_available", return_value=True), \
        patch.object(ready.fitapply, "gs_get", side_effect=setting):
    assert "bro fit ready" not in ready.fitapply.status(saved)[1]
    os.utime(login, (before + 20, before + 20))
    rc, note = ready.fitapply.status(saved)
    assert rc == 1 and "bro fit ready" in note and job.read_text() == "shown"
    with open(ready.make.lock_file("ready"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert "bro fit ready" not in ready.fitapply.status(saved)[1]
PY

# The actual sign-in launcher, with a fake user manager and unrelated chores stubbed.
# A completed cache has no unready note. The remaining shown job predates this boot.
session="$T/release/aaaaaaaaaaaa"
mkdir -p "$session"/{bin,core/libexec,core/session} "$H/.local/bin"
cp "$ROOT/bin/bro" "$session/bin/"
cp "$ROOT/core/libexec/bro-session" "$session/core/libexec/"
ln -s "$ROOT/core/lib" "$session/core/lib"
ln -s /usr/bin/true "$session/core/libexec/bro-spot"
touch "$session/core/session/startup.py"
ln -s "$session" "$T/release/current"
ln -s "$T/release/current/bin/bro" "$H/.local/bin/bro"
login_requests_fit() {
    : >"$T/stubs.log"
    "${E[@]}" HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG=fake env -u HYPRBRO_ROOT "$H/.local/bin/bro" session start \
        || { bad "session start failed"; exit 1; }
    grep -qx 'systemctl --user start --no-block hyprbro-fit-ready.service' "$T/stubs.log"
}
unit="$C/systemd/user/hyprbro-fit-ready.service"
login_requests_fit && grep -Fxq 'ConditionPathExistsGlob=|%h/.local/state/hyprbro/fit/cursor-job.*' "$unit" \
    && grep -Fxq 'ConditionPathExists=|%h/.local/state/hyprbro/fit/unready' "$unit" \
    && ok "sign-in requested Fit for an abandoned job without a cache note" || { bad "sign-in activation"; exit 1; }
entry=$(sed -n 's/^ExecStart=\(.*\) ready$/\1/p' "$unit")
printf '#!/bin/sh\necho "$*" >>"%s/cursor.log"\necho ok\n' "$T" >"$T/stubs/hyprctl"
[[ "$entry" -ef "$FIT/bin/bro-fit" ]] \
    && "${E[@]}" HYPRBRO_FIT_SYNC=1 HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG=fake "$entry" ready \
    && grep -Fxq -- '--instance fake setcursor HyprBro-Rainbow 48' "$T/cursor.log" \
    && [[ ! -e "$S/cursor-job.legacy" ]] && jq -e '.cursor == "HyprBro-Rainbow"' "$S/last-apply.json" >/dev/null \
    || { bad "installed service did not recover the animation"; exit 1; }
if login_requests_fit; then bad "idle login started Fit"; else ok "idle login skipped Fit"; fi
touch "$S/unready"
login_requests_fit && ok "cache note alone starts Fit" || bad "cache note ignored"
rm -f "$S/unready"
[[ $(named) == HyprBro-Rainbow ]] && whole && grep -qx 'gtk-cursor-theme-name=HyprBro-Rainbow' "$C/gtk-3.0/settings.ini" \
    && ok "login switched the ready animation, respecting Still, newer choices, custom themes, bail and uninstall" \
    || bad "still after upgrade: $(named)"

# Switch the release during ensure. Its Python process must have a physical
# script path, and the worker must consult the incoming builder before publishing.
mkdir -p "$T/old/fit/cursors"
ln -s "$ROOT/core" "$T/old/core"
ln -s "$FIT/lib" "$FIT/toolkit" "$T/old/fit/"
ln -s "$T/old" "$T/current"
ln -s "$ROOT" "$T/incoming"
cat >"$T/old/fit/cursors/make.py" <<'PY'
from pathlib import Path
root = Path(__file__).parents[2]
assert root.name == "old", "forkserver imports could cross releases"
(root.parent / "incoming").replace(root.parent / "current")
PY
echo shown >"$S/cursor-job.switch"
"${E[@]}" HYPRBRO_ROOT="$T/current" HYPRBRO_FIT_SYNC=1 "$FIT/lib/cursor-finish" full-send HyprBro-Rainbow \
    "$S/cursor-job.switch" "standin HyprBro-Rainbow-Still" >"$T/switch.log" 2>&1 \
    && grep -qx 'fresh HyprBro-Rainbow' "$T/switch.log" && [[ ! -e $S/cursor-job.switch ]] \
    && ok "renderer pinned, new release checked after the switch" || { bad "switch: $(tail -5 "$T/switch.log")"; exit 1; }

LOOKS=$(python3 -c "import sys; sys.path.insert(0,'$FIT/cursors'); import looks; print(' '.join(k for k in looks.ORDER if k!='rainbow'))")

echo "== every look under the 5 s runner"
for look in ${FIT_TEST_LOOKS:-$LOOKS}; do
    out=$(python3 "$T/runner.py" 5 "${E[@]}" HYPRBRO_FIT_SYNC=0 "$FIT/lib/cursorcli" set "$look")
    read -r rc ms <<<"$(head -1 <<<"$out")"
    base=$(python3 -c "import sys; sys.path.insert(0,'$FIT/cursors'); import looks; print(looks.LOOKS['$look']['base'])")
    [ "$rc" = 0 ] && ok "$look: the command returned 0 in $ms ms" || bad "$look: exit $rc after $ms ms: $(tail -2 <<<"$out")"
    whole >/dev/null && ok "$look: files name complete themes right after" || bad "$look: files name unfinished $(whole)"
    settle || continue
    [ "$(named)" = "$base" ] && [ -f "$I/$base/hyprcursors/default.hlc" ] && ok "$look: $base landed by itself, files follow" \
        || bad "$look: files name $(named | tr '\n' ' '), log: $(tail -2 "$S/cursor-build.log")"
done

echo "== the command is killed the moment the worker starts"
cur set rainbow >/dev/null 2>&1; settle
forget HyprBro-Neon; rm -f "$S/cursor-progress"
out=$(python3 "$T/runner.py" "job:$S" "${E[@]}" HYPRBRO_FIT_SYNC=0 FIT_CURSOR_WAIT=60 "$FIT/lib/cursorcli" set neon)
read -r rc _ <<<"$(head -1 <<<"$out")"
[ "$rc" = 143 ] && ok "killed like the field report (exit 143)" || bad "kill: exit $rc"
{ read -r progress_job; read -r progress_title; } <"$S/cursor-progress"
[[ "$progress_job" = cursor-job.* && "$progress_title" = Neon ]] && ok "progress identifies the Neon job" ||
    bad "missing Neon progress: $progress_job $progress_title"
whole >/dev/null && ok "nothing half-applied at the kill" || bad "half-applied: $(whole)"
settle && [ "$(named)" = HyprBro-Neon ] && ok "the drawing survived the kill; Neon is applied" || bad "after kill: $(named)"

[ ! -e "$S/$progress_job" ] && ok "completed progress job is removed" || bad "completed job still present"

echo "== a newer pick wins"
forget HyprBro-Ice; forget HyprBro-Pink
cur set ice >/dev/null 2>&1
cur set pink >/dev/null 2>&1
settle && [ "$(named)" = HyprBro-Pink ] && [ "$(cur get theme)" = HyprBro-Pink ] && ok "two quick picks: pink, the later one" \
    || bad "race: files $(named), saved $(cur get theme)"

echo "== an earlier build of a look is used while the fresh one is drawn"
cur set neon >/dev/null 2>&1; settle
echo stale >"$I/HyprBro-Neon/.hyprbro-fit-stamp"; forget HyprBro-Neon-Still
out=$(cur set neon 2>&1)
grep -q 'finished set loads by itself' <<<"$out" && grep -q 'skipped.*HyprBro-Neon 48' <<<"$out" \
    && ok "stale Neon goes on screen at once" || bad "stale: $out"
settle && [ "$(cat "$I/HyprBro-Neon/.hyprbro-fit-stamp")" != stale ] && ok "and is redrawn" || bad "stale not redrawn"

echo "== drawing fails"
forget HyprBro-Chrome
before=$(named)
out=$("${E[@]}" PATH="$T/broken:$T/stubs:/usr/bin:/bin" HYPRBRO_FIT_SYNC=0 FIT_CURSOR_WAIT=60 "$FIT/lib/cursorcli" set chrome 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'could not draw' <<<"$out" && ok "the command says it could not draw (exit $rc)" || bad "failure: $rc $out"
{ read -r progress_job; read -r progress_title; } <"$S/cursor-progress"
[[ "$progress_title" = Chrome && "$(cat "$S/$progress_job")" = failed ]] && ok "failed progress is readable after the setter exits" ||
    bad "missing Chrome failure progress"
[ "$(named)" = "$before" ] && whole >/dev/null && ok "the old cursor stays in every file" || bad "failure changed files: $(named)"

echo "== $P ok, $F failed"
exit $(( F > 0 ))
