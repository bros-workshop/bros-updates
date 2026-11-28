#!/usr/bin/env bash
# lift/test/run.sh — everything that runs without a compositor: unit tests (probe fixtures for rigs we
# don't have, statistics on synthetic series, the runner, the hooks/lift contract with fake hooks, gains/
# report/budget/recommend), the CLI and hooks in a throwaway HOME, shellcheck. Every command starts from
# `env -i` with HOME and all four XDG_* dirs inside the sandbox; a canary checks the real home after.
# The nested-compositor test is separate: test/nested.sh.
set -uo pipefail
LIFT=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(dirname "$LIFT")
REAL_HOME="$HOME"
mkdir -p "$REAL_HOME/.cache/hyprbro/tmp/lift"
T=$(mktemp -d "$REAL_HOME/.cache/hyprbro/tmp/lift/test-XXXX")
H="$T/home"
mkdir -p "$H"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf 'ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf 'FAIL %s\n' "$*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }

SB=(env -i HOME="$H" USER="${USER:-lift}" LANG=C.UTF-8 PATH=/usr/local/bin:/usr/bin:/bin TMPDIR="$T"
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state"
    XDG_CACHE_HOME="$H/.cache" XDG_RUNTIME_DIR="$T/run" HYPRBRO_ROOT="$REPO" HYPRBRO_NO_LIVE=1)
mkdir -p "$T/run"
bro() { "${SB[@]}" "$REPO/bin/bro" "$@"; }
ST="$H/.local/state/hyprbro"

canary() {
    find "$REAL_HOME/.config/hypr" "$REAL_HOME/.config/hyprbro" "$REAL_HOME/.local/state/hyprbro" \
        "$REAL_HOME/.local/lib/hyprbro" "$REAL_HOME/.config/cursor-fluid" -printf '%p %T@\n' 2>/dev/null |
        grep -v '/__pycache__/' | sort
}
canary >"$T/canary.before"

# ------------------------------------------------------------------------------------------- unit tests
if "${SB[@]}" python3 -I "$LIFT/test/test_lift.py" >"$T/unit.log" 2>&1; then
    ok "unit tests: $(grep -Eo 'Ran [0-9]+ tests' "$T/unit.log")"
else
    no "unit tests (log: $T/unit.log)"; tail -n 30 "$T/unit.log"
fi

# ------------------------------------------------------------------------------------------- CLI
out=$(bro lift --help 2>&1); grep -q 'do you even lift' <<<"$out" && ok "help" || no "help: $out"
out=$(bro lift list 2>&1); grep -q '^border ' <<<"$out" && grep -q '^plasma ' <<<"$out" && ok "list shows built-ins" || no "list: $out"
out=$(bro lift list --json 2>&1); python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert any(x["id"]=="look" for x in d)' "$out" 2>/dev/null && ok "list --json" || no "list --json"
out=$(bro lift probes --json 2>&1); python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert "rapl" in d["probes"] and "context" in d' "$out" 2>/dev/null && ok "probes --json" || no "probes --json: $out"
out=$(bro lift estimate quick 2>&1); m=$(grep -Eo 'about [0-9.]+ min' <<<"$out" | grep -Eo '[0-9.]+'); awk -v m="$m" 'BEGIN{exit !(m>=2 && m<=4)}' && ok "quick is ~2-4 min ($m)" || no "quick estimate: $out"
out=$(bro lift doctor 2>&1); rc=$?; [ $rc = 0 ] && grep -q 'no gains yet' <<<"$out" && ok "doctor without gains: 0 + hint" || no "doctor no gains: $rc $out"
bro lift report >/dev/null 2>&1; [ $? = 1 ] && ok "report without gains: exit 1" || no "report without gains"
out=$(bro lift quick 2>&1); rc=$?; [ $rc = 1 ] && grep -q 'HYPRBRO_NO_LIVE' <<<"$out" && ok "live run refused under HYPRBRO_NO_LIVE" || no "live refusal: $rc $out"
out=$(bro lift no-such-thing 2>&1); [ $? = 64 ] && ok "unknown scenario: 64" || no "unknown scenario: $out"
out=$(bro lift restore 2>&1); grep -q 'nothing to restore' <<<"$out" && ok "restore with nothing to do" || no "restore: $out"
out=$("${SB[@]}" XDG_CONFIG_HOME="$REAL_HOME/.config" "$REPO/lift/bin/bro-lift" recommend 2>&1); rc=$?
[ $rc != 0 ] && ok "a half-sandboxed env is refused or harmless (rc $rc)" || no "split home not refused: $out"

# synthetic gains: report/compare/recommend/ship/doctor
mkdir -p "$ST/lift/runs" "$H/.config/hyprbro"
"${SB[@]}" python3 -I - "$LIFT" "$ST" <<'EOF' || no "writing synthetic gains"
import sys, json
sys.path.insert(0, sys.argv[1] + "/lib"); sys.path.insert(0, sys.argv[1] + "/test")
from test_lift import synth_run, res, RIG
from lift import gains as G, env as E
E.write_json(E.rig_file(), RIG)
run = synth_run(RIG, {"null": {"id": "null", "kind": "null", "metrics": {"watts": {"floor": 0.12}}},
                      "border": res("border", 0.31, 0.08), "look": res("look", 1.8, 0.3, gpu_b=180.0),
                      "plasma": res("plasma", 6.0, 0.5), "glow": res("glow", 0.02, 0.1, "below-noise")}, rid="20261125-010000")
G.save_run(run)
old = synth_run(RIG, {"border": res("border", 1.5, 0.2), "look": res("look", 1.9, 0.4)}, rid="20261124-230000")
E.write_json(E.runs_dir() / "runs" / "20261124-230000.json", old)
EOF
out=$(bro lift report 2>&1); grep -q '+0.31 W ± 0.08' <<<"$out" && grep -q 'noise floor ±0.12 W' <<<"$out" && ok "report table" || no "report: $out"
out=$(bro lift report --json 2>&1); python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["scenarios"]["border"]["metrics"]["watts"]["mean"]==0.31' "$out" 2>/dev/null && ok "report --json" || no "report --json"
out=$(bro lift report --md 2>&1); grep -q '^| border | +0.31 W' <<<"$out" && ok "report --md" || no "report --md: $out"
out=$(bro lift compare 20261124-230000 last 2>&1); grep -q 'B costs less' <<<"$out" && ok "compare run vs last" || no "compare: $out"
out=$(bro lift doctor 2>&1); rc=$?; [ $rc = 1 ] && grep -q 'plasma 6.00 W > 4.0 W' <<<"$out" && ok "doctor: plasma over the solid budget -> 1" || no "doctor over budget: $rc $out"
out=$(bro lift recommend 2>&1); grep -q 'covered_fps = 20' <<<"$out" && ok "recommend: plasma cut suggested" || no "recommend: $out"
printf '#!/bin/sh\necho "$*" >>"%s/bro-stub.log"\n' "$T" >"$T/bro-stub"; chmod +x "$T/bro-stub"
"${SB[@]}" LIFT_BRO="$T/bro-stub" "$REPO/bin/bro" lift recommend --write --yes >"$T/rec.out" 2>&1
[ ! -s "$T/bro-stub.log" ] && grep -q 'nothing to write' "$T/rec.out" && ok "recommend --write: nothing actionable here, nothing written" || no "recommend --write: $(cat "$T/rec.out")"
# ship writes into the repo: point it at a scratch copy of lift/ so the real lift/gains stays clean
mkdir -p "$T/repo"; cp -r "$LIFT" "$T/repo/lift"; ln -s "$REPO/core" "$T/repo/core"; ln -s "$REPO/bin" "$T/repo/bin"
out=$("${SB[@]}" HYPRBRO_ROOT="$T/repo" "$T/repo/lift/bin/bro-lift" ship 2>&1); fp=$(jq -r .rig.fingerprint "$ST/gains.json")
[ -f "$T/repo/lift/gains/$fp.json" ] && ok "ship: reference written as lift/gains/<fingerprint>.json" || no "ship: $out"
jq '.provisional = true | .runs[].provisional = true | .runs[].provisional_why = ["nested"]' "$ST/gains.json" >"$T/g.json" && cp "$T/g.json" "$ST/gains.json"
out=$("${SB[@]}" HYPRBRO_ROOT="$T/repo" "$T/repo/lift/bin/bro-lift" ship 2>&1); [ $? = 1 ] && grep -q provisional <<<"$out" && ok "ship refuses provisional gains" || no "ship provisional: $out"
rm -f "$ST/gains.json"
out=$(bro lift recommend 2>&1); grep -q 'shipped reference' <<<"$out" || grep -q 'no gains yet' <<<"$out" && ok "recommend without gains falls back to a shipped reference (or says none)" || no "recommend fallback: $out"
echo '{"sig": "nonexistent", "options": {"decoration.glow.enabled": true}}' >"$ST/lift/restore.json"
out=$(bro lift doctor 2>&1); [ $? = 1 ] && grep -q 'bro lift restore' <<<"$out" && ok "doctor flags an interrupted run" || no "doctor restore: $out"
out=$(bro lift restore 2>&1); [ ! -f "$ST/lift/restore.json" ] && grep -q 'gone' <<<"$out" && ok "restore of a gone session clears the file" || no "restore gone: $out"

# ------------------------------------------------------------------------------------------- hooks
mkdir -p "$H/.local/lib"
"${SB[@]}" HYPRBRO_DRY_RUN=1 "$LIFT/hooks/install" >"$T/inst-dry.out" 2>&1
[ ! -e "$H/.local/lib/hyprbro/lift/lift-helper" ] && grep -q 'would build' "$T/inst-dry.out" && ok "install --dry-run: nothing written, says what it would build" || no "install dry: $(cat "$T/inst-dry.out")"
if [ -x "$LIFT/build/lift-helper" ]; then
    "${SB[@]}" "$LIFT/hooks/install" >"$T/inst.out" 2>&1
    [ -x "$H/.local/lib/hyprbro/lift/lift-helper" ] && grep -q 'bro lift quick' "$T/inst.out" && [ -f "$ST/lift/offer.json" ] &&
        ok "install: helper in \$HYPRBRO_LIB/lift + offers bro lift quick (no prompt)" || no "install: $(cat "$T/inst.out")"
    "${SB[@]}" "$LIFT/hooks/install" --uninstall >/dev/null 2>&1
    [ ! -e "$H/.local/lib/hyprbro/lift/lift-helper" ] && ok "install --uninstall removes the helper" || no "uninstall"
else
    no "install: build lift-helper first (make -C lift)"
fi
RP="$T/root"; mkdir -p "$RP"
"${SB[@]}" LIFT_ROOT_PREFIX="$RP" "$LIFT/hooks/install-root" >/dev/null 2>&1
[ ! -e "$RP/etc/udev/rules.d/99-hyprbro-rapl.rules" ] && ok "install-root without the opt-in does nothing" || no "install-root not opt-in"
"${SB[@]}" LIFT_ROOT_PREFIX="$RP" HYPRBRO_LIFT_RAPL=1 "$LIFT/hooks/install-root" >/dev/null 2>&1
cmp -s "$LIFT/system/99-hyprbro-rapl.rules" "$RP/etc/udev/rules.d/99-hyprbro-rapl.rules" && ok "install-root with HYPRBRO_LIFT_RAPL=1 installs the rule" || no "install-root opt-in"
"${SB[@]}" LIFT_ROOT_PREFIX="$RP" "$LIFT/hooks/install-root" --uninstall >/dev/null 2>&1
[ ! -e "$RP/etc/udev/rules.d/99-hyprbro-rapl.rules" ] && ok "install-root --uninstall removes it" || no "install-root uninstall"
echo 'SUBSYSTEM=="powercap", RUN+="/bin/true"' >"$RP/etc/udev/rules.d/99-hyprbro-rapl.rules"
"${SB[@]}" LIFT_ROOT_PREFIX="$RP" "$LIFT/hooks/install-root" --uninstall >/dev/null 2>&1
grep -q '/bin/true' "$RP/etc/udev/rules.d/99-hyprbro-rapl.rules" && ok "install-root --uninstall leaves a rule that isn't ours" || no "foreign rule touched"
check "bail hook with no run: no-op" "${SB[@]}" "$LIFT/hooks/bail"
out=$("${SB[@]}" "$LIFT/hooks/doctor" 2>&1); grep -q '^lift: ' <<<"$out" && ok "doctor hook prints one lift line" || no "doctor hook: $out"

# ------------------------------------------------------------------------------------------- static
if command -v shellcheck >/dev/null; then
    if shellcheck -x -e SC1091,SC2015 "$LIFT"/hooks/* "$LIFT/bin/bro-lift" "$LIFT/test/run.sh" "$LIFT/test/nested.sh" >"$T/sc.log" 2>&1; then ok "shellcheck"
    else no "shellcheck ($T/sc.log)"; head -n 20 "$T/sc.log"; fi
fi
python3 -m py_compile "$LIFT"/lib/lift/*.py && ok "python compiles" || no "py_compile"
check "lift-helper builds clean (-Wall -Wextra)" bash -c "make -s -C '$LIFT' B='$T/build' '$T/build/lift-helper' 2>&1 | (! grep -q warning)"

canary >"$T/canary.after"
if diff "$T/canary.before" "$T/canary.after" >"$T/canary.diff"; then ok "nothing in the real home changed"
else no "the real home changed during the test (another agent's live install, or a leak?): $(grep '^>' "$T/canary.diff" | cut -c3- | cut -d' ' -f1 | head -n 6 | xargs)"; fi
[ -z "$(git -C "$REPO" status --porcelain -- lift/gains 2>/dev/null)" ] && ok "repo lift/gains untouched" || no "lift/gains changed by tests"

echo "lift: $pass passed, $fail failed (sandbox: $T)"
[ "$fail" -eq 0 ] && rm -rf "$T"
[ "$fail" -eq 0 ]
