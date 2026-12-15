#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# callback-cpu.sh - CPU time of single Customize callbacks in the test bed, measured from outside: the sum of the
# test Noctalia's script-worker threads' on-CPU time (/proc/PID/task/TID/schedstat, ns) across one triggered
# callback, minimum of N runs (other runtimes' ticks only add to a run, so the minimum is the closest bound).
# Noctalia's budget is 25 ms of thread CPU per callback (src/scripting/script_runtime.cpp kCallBudget).
#
#   callback-cpu.sh [--runs N] SCENARIO...     scenarios: open:PAGE.SEC  rawopen:  press:LABEL  key:PAGE.SEC:KEY
#                                               section:PAGE.SEC
#   (legacy builds without open-on-page: open:PAGE.SEC is reached through the old page/section IPC)
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
RUNS=5
[ "${1:-}" = --runs ] && { RUNS=$2; shift 2; }
NP=""
for p in /proc/[0-9]*; do
    [ "$(cat "$p/comm" 2>/dev/null)" = noctalia ] || continue
    tr '\0' '\n' < "$p/environ" 2>/dev/null | grep -qx "HOME=$SB" && NP=${p#/proc/}
done
[ -n "$NP" ] || { echo "no test Noctalia"; exit 2; }
# the script workers: plain "noctalia" threads, the four busiest
workers() { for t in /proc/"$NP"/task/*; do [ "$(cat "$t/comm")" = noctalia ] && [ "${t##*/}" != "$NP" ] && echo "${t##*/} $(cut -d' ' -f1 "$t/schedstat")"; done | sort -k2 -n | tail -4 | awk '{print $1}'; }
W=$(workers)
cpu() { local s=0 t; for t in $W; do s=$((s + $(cut -d' ' -f1 /proc/"$NP"/task/"$t"/schedstat))); done; echo $s; }
m() { "$T" msg plugin hyprbro/topshelf:customize all "$@" >/dev/null 2>&1; }

measure() { # label, then a command that triggers exactly one callback
    local label=$1; shift
    local best=999999999999 i a b
    for i in $(seq "$RUNS"); do
        "${PREP[@]}"; sleep 1.2
        a=$(cpu); "$@"; sleep 0.25; b=$(cpu)
        [ $((b - a)) -lt "$best" ] && best=$((b - a))
    done
    awk -v l="$label" -v b="$best" -v r="$RUNS" 'BEGIN { printf "%-36s %6.1f ms CPU in the 250 ms after it (all callbacks; min of %d)\n", l, b / 1e6, r }'
}

"$T" focus TS-1; sleep 0.3
for sc in "$@"; do
    kind=${sc%%:*}; rest=${sc#*:}; spec=${rest%%:*}; key=${rest#*:}
    case "$kind" in
        open)
            PREP=("$T" msg panel-close)
            measure "open $spec" "$T" msg panel-open hyprbro/topshelf:customize "$spec" ;;
        key)
            "$T" msg panel-open hyprbro/topshelf:customize "$spec" >/dev/null; sleep 2.5
            PREP=(m key home)
            measure "key $key on $spec" m key "$key" ;;
        rawopen)       # open without a page (a build without open-on-page opens where it was)
            PREP=("$T" msg panel-close)
            measure "open (where it was)" "$T" msg panel-open hyprbro/topshelf:customize ;;
        press)         # a click, through the bed's press registry (the very closure a click runs)
            "$T" msg panel-open hyprbro/topshelf:customize >/dev/null; sleep 2.5
            PREP=(m press "page:topshelf")
            measure "click $rest" m press "$rest" ;;
        section)
            "$T" msg panel-open hyprbro/topshelf:customize "${spec%.*}" >/dev/null; sleep 2.5
            PREP=(m section 1)
            measure "section switch to $spec" m section "${spec#*.}" ;;
    esac
done
"$T" msg panel-close >/dev/null
