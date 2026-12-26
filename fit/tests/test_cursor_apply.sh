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
