#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# customize-stress.sh - HyprBro Customize must never get itself disabled (live bug 2026-11-26: "hit too many errors
# and was disabled when I tried to click 'decks'" / "clicking 'yours' disabled the plugin"). Needs a running test bed
# (test/testbed.sh start); touches only the bed's sandbox HOME and the bed's own processes.
#
# 1. a 5x catalog: copy the test bed's own pages four more times under new ids, doubling each section's
#    options in each copy (~10x the options);
# 2. CPU stress: the test Noctalia (all its threads) pinned to one CPU that two busy loops also run on (it gets about
#    a third of a core; only that core of the shared machine is loaded);
# 3. open Customize and click every top-level page tab in order (Decks first), every section tab of each page, the
#    "Yours" section of Wallpapers, Page Down / End on each, and close/reopen between pages (a fresh onOpen each time);
# 4. assert zero errors in the bed's Noctalia log (no [ERR], no "disabled after", no contained trips) and print the
#    worst/mean wall time per callback kind (an upper bound of the CPU time Noctalia budgets: 25 ms per callback).
#
#   customize-stress.sh [--no-stress] [--no-inflate] [--plugin-id ID] [--cpu N]
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS_ROOT="$(dirname "$HERE")"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
LOG="$SB/.cache/noctalia/noctalia.log"
STRESS=1 INFLATE=1 CPU="${STRESS_CPU:-7}" LEGACY=0
while [ $# -gt 0 ]; do case "$1" in
    --no-stress) STRESS=0 ;; --no-inflate) INFLATE=0 ;; --cpu) CPU=$2; shift ;; --legacy) LEGACY=1 ;;
    *) echo "unknown arg $1" >&2; exit 2 ;; esac; shift; done
"$T" status | grep -q TB_SIG || { echo "test bed not running"; exit 2; }
# shellcheck disable=SC1090
. "${XDG_RUNTIME_DIR:?}/topshelf-testbed.env"

PDIR="$SB/.local/share/hyprbro/customize"
mkdir -p "$PDIR"
cp -f "$HERE/fixtures/customize-tall.json" "$PDIR/zz-tall.json"
python3 -I - "$TS_ROOT/plugin/assets/customize" "$PDIR" "$INFLATE" <<'EOF' || exit 2
import copy, hashlib, json, os, re, sys
from pathlib import Path
assets, pdir, inflate = sys.argv[1:]
# Remove only unchanged copies this test created. Never clear a filename pattern.
ledger = Path(pdir) / ".stress-copies"
if ledger.is_symlink():
    sys.exit("unexpected symlink for Customize stress record")
if ledger.exists():
    for name, digest in json.loads(ledger.read_text()).items():
        if not re.fullmatch(r"x[2-5]-[A-Za-z0-9._-]+[.]json", name):
            sys.exit("invalid Customize stress record")
        f = Path(pdir, name)
        if not f.is_symlink() and f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest() == digest:
            f.unlink()
    ledger.unlink()
if inflate != "1":
    sys.exit()
pages, copies = {}, {}
for d in (assets, pdir):
    for n in sorted(os.listdir(d)):
        if n.endswith(".json") and not n.startswith("x"):
            try:
                p = json.load(open(os.path.join(d, n)))
            except ValueError:
                continue
            if p.get("contract") in (1, 2):
                pages[p["id"]] = p
for k in range(2, 6):
    for pid, p in pages.items():
        q = copy.deepcopy(p)
        q["id"], q["title"], q["order"] = f"x{k}-{pid}", f'{p.get("title", pid)} {k}', 100 * k + p.get("order", 50)
        for s in q["sections"]:
            opts = s.get("options") or []
            extra = []
            for o in opts:
                o2 = copy.deepcopy(o)
                o2["key"] = o["key"] + "_copy"
                o2["label"] = str(o.get("label", o["key"])) + " (copy)"
                extra.append(o2)
            s["options"] = opts + extra
        # the copies never write anything: setters are a no-op
        q["store"] = dict(q["store"], set=["true"], unset=["true"])
        if not re.fullmatch(r"[A-Za-z0-9._-]+", pid):
            sys.exit("invalid Customize test page id")
        f = Path(pdir, f"x{k}-{pid}.json")
        data = json.dumps(q).encode()
        with f.open("xb") as out:
            out.write(data)
        copies[f.name] = hashlib.sha256(data).hexdigest()
        ledger.write_text(json.dumps(copies))
print(f"inflated: {len(pages)} pages x 5")
EOF

# The current test bed execs its own shell and records PID and start time.
# Never search other sessions' environments, including in --no-stress mode.
busy=()
NP="${TB_NPID:-}" ORIGINAL_CPU=""
own_shell() {
    local start
    [[ "$NP" =~ ^[1-9][0-9]*$ ]] || return 1
    start=$(sed 's/^.*) //' "/proc/$NP/stat" 2>/dev/null | awk '$1 != "Z" {print $20}')
    [[ -n "$start" && " ${TB_TAGS:-} " == *" $NP:$start "* && $(cat "/proc/$NP/comm") == noctalia ]]
}
cleanup() {
    for p in "${busy[@]}"; do kill "$p" 2>/dev/null; done
    if [[ -n "$ORIGINAL_CPU" ]] && own_shell; then
        taskset -a -p -c "$ORIGINAL_CPU" "$NP" >/dev/null 2>&1
    fi
}
trap cleanup EXIT
if [ "$STRESS" = 1 ]; then
    own_shell || { echo "no test Noctalia found"; exit 2; }
    ORIGINAL_CPU=$(awk '/^Cpus_allowed_list:/ {print $2}' "/proc/$NP/status")
    [[ -n "$ORIGINAL_CPU" ]] || exit 2
    taskset -a -p -c "$CPU" "$NP" >/dev/null || { echo "could not pin the test Noctalia"; exit 2; }
    for _ in 1 2; do taskset -c "$CPU" nice -n 10 sh -c 'while :; do :; done' & busy+=($!); done
    echo "stress: test Noctalia (pid $NP, all threads) pinned to CPU $CPU with two busy loops"
fi

: > "$LOG"
m() { "$T" msg plugin hyprbro/topshelf:customize all "$@" >/dev/null 2>&1; }
ids=$(python3 -I "$TS_ROOT/plugin/bin/customize-model.py" index --assets "$TS_ROOT/plugin/assets/customize" --installed "$PDIR" |
      python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(" ".join(p["id"] + ":" + str(len(p["sections"])) for p in d["pages"]))')
echo "pages: $(wc -w <<<"$ids")"
"$T" focus TS-1; sleep 0.3
"$T" msg panel-open hyprbro/topshelf:customize >/dev/null; sleep 3
first=1
for spec in $ids; do
    id=${spec%%:*} n=${spec##*:}
    # Decks first (the live crash), then every page in tab order
    if [ $first = 1 ] && [ "$id" != longboard ]; then m press "page:longboard"; sleep 1.2; fi
    first=0
    m press "page:$id"; sleep 1.0
    for s in $(seq 1 "$n"); do
        m section "$s"; sleep 0.6
        m key page_down; sleep 0.2; m key end; sleep 0.3
    done
    case "$id" in wallpapers) m section 4; sleep 1.0 ;; esac            # "Yours"
    # a fresh open every few pages (onOpen re-reads the index and the section)
    case "$id" in x*) ;; *) "$T" msg panel-close >/dev/null; sleep 0.4; "$T" msg panel-open hyprbro/topshelf:customize >/dev/null; sleep 1.5 ;; esac
done
m stats; sleep 0.5
"$T" msg panel-close >/dev/null
stats=$(grep 'customize stats' "$LOG" | tail -1 | sed 's/.*customize stats //')
errs=$(grep -c '\[ERR\]' "$LOG")
dis=$(grep -c 'disabled after' "$LOG")
trips=$(grep -c 'topshelf caught' "$LOG")
echo "callbacks: $stats"
echo "errors in the Noctalia log: $errs, disabled: $dis, contained trips: $trips"
grep '\[ERR\]\|disabled after\|topshelf caught' "$LOG" | cut -c1-220 | head -8
[ "$errs" = 0 ] && [ "$dis" = 0 ] && [ "$trips" = 0 ] && { echo "customize-stress: PASS"; exit 0; }
echo "customize-stress: FAIL"; exit 1
