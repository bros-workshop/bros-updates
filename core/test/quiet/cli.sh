#!/usr/bin/env bash
. "$(dirname "$0")/../../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# core/test/quiet/cli.sh OUT_DIR — the command-line half of the quiet proof (core/test/quiet/README.md).
#   tools/testguard run bash core/test/quiet/cli.sh OUT_DIR       (no compositor, no lock needed)
# Inside core/test/quiet/netjail.sh (no route anywhere; every attempt recorded), with the probing stubs AGENTS.md asks
# for first on PATH: a fresh `bro install` of every component into a throwaway home, then the everyday sentences a
# person or a timer runs (`bro`, help, what can I say, update status, the daily update job), then a check that the
# fresh install scheduled no update timer. judge.py then compares the record with allowed.json (scope "cli").
{
set -uo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
HERE=$REPO/core/test/quiet
OUT=${1:?usage: cli.sh OUT_DIR}
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
[ -n "${HYPRBRO_TEST_SANDBOX:-}" ] || { echo "quiet-cli: not under tools/testguard run" >&2; exit 3; }

if [ -z "${QUIET_CLI_INNER:-}" ]; then
    rm -f -- "$OUT/net.jsonl" "$OUT/selftest.jsonl" "$OUT/nft-seen.txt" "$OUT/phases.txt" "$OUT/summary.txt" "$OUT/verdict.txt"
    bash "$HERE/netjail.sh" "$OUT" env QUIET_CLI_INNER=1 bash "${BASH_SOURCE[0]}" "$OUT"
    rc=$?
    [ "$rc" = 0 ] || { echo "quiet-cli: did not complete (rc=$rc); see $OUT/summary.txt" >&2; exit "$rc"; }
    python3 -I "$HERE/judge.py" --record "$OUT/net.jsonl" --nft "$OUT/nft-seen.txt" --phases "$OUT/phases.txt" \
        --allowed "$HERE/allowed.json" --scope cli | tee "$OUT/verdict.txt"
    exit "${PIPESTATUS[0]}"
fi

# ================================================================ inside the jail
SUMMARY=$OUT/summary.txt; : > "$SUMMARY"
PHASES=$OUT/phases.txt; : > "$PHASES"
S() { printf '%s\n' "$*" | tee -a "$SUMMARY" >&2; }
phase() { printf '%s %s\n' "$(date +%s.%N | cut -c1-14)" "$1" >> "$PHASES"; S "[$(date +%T)] phase: $1"; }
WORK=$HYPRBRO_TEST_SANDBOX/quiet-cli
H=$WORK/home
STUBS=$WORK/stubs
CALLS=$OUT/stub-calls.log
rm -rf -- "${WORK:?}"
mkdir -p "$H" "$STUBS"
: > "$CALLS"
for t in hyprctl systemctl loginctl pkexec pacman reboot poweroff shutdown notify-send snapper limine-snapper-sync \
         limine-install limine-mkinitcpio limine-update mkinitcpio bootctl efibootmgr; do
    printf '#!/bin/sh\necho "%s $*" >> "%s"\nexit 0\n' "$t" "$CALLS" > "$STUBS/$t"
done
printf '#!/bin/sh\necho "sudo $*" >> "%s"\nexit 1\n' "$CALLS" > "$STUBS/sudo"
chmod +x "$STUBS"/*
S "jail: $(tr '\n' ' ' < "$OUT/jail.txt")"
ENVV=(PATH="$STUBS:$H/.local/bin:/usr/local/bin:/usr/bin:/bin" HOME="$H" USER="${USER:-bro}" LANG="${LANG:-C.UTF-8}"
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache"
    XDG_RUNTIME_DIR="$HYPRBRO_TEST_RUNTIME" HYPRBRO_NO_LIVE=1 TERM=dumb)
for v in $(env | grep -o '^HYPRBRO_TEST_[A-Z_]*'); do ENVV+=("$v=${!v}"); done
FAILED=0
run() { # LIMIT LABEL cmd... : a step that fails or runs out of time fails the proof (its record would be partial)
    phase "$2"
    timeout "$1" env -i "${ENVV[@]}" "${@:3}" > "$OUT/$(tr ' /' '__' <<<"$2").out" 2>&1 < /dev/null
    local rc=$?
    S "  exit $rc"
    [ "$rc" = 0 ] || { S "FAIL: '$2' exited $rc (see $OUT/$(tr ' /' '__' <<<"$2").out)"; FAILED=1; }
}

run 3600 "install" "$REPO/bin/bro" install --home "$H" --no-packages --no-root
run 120 "bro" "$REPO/bin/bro"
run 120 "bro help" "$REPO/bin/bro" help
run 120 "bro what can I say" "$REPO/bin/bro" what can I say
run 120 "bro update status json" "$REPO/bin/bro" update status --json
run 120 "bro update status" "$REPO/bin/bro" update status
run 120 "bro update daily (the timer's job)" "$REPO/bin/bro" update daily
phase end
timers=$(find "$H/.config/systemd" -name '*.timer' 2>/dev/null | sed "s|$H|~|" | tr '\n' ' ')
S "user timers after a fresh install: ${timers:-none}"
S "stub calls mentioning timers: $(grep -c 'timer' "$CALLS")"
if grep -q 'hyprbro-update' "$CALLS" || [[ $timers == *hyprbro-update* ]]; then
    S "FAIL: a fresh install scheduled the update check"; exit 1
fi
exit "$FAILED"
}
