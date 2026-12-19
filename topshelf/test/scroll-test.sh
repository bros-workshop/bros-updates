#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# scroll-test.sh - HyprBro Customize scrolls (bug: "the Customize sub-menu needs to support scrolling down for
# overflow menus"). Needs a running test bed (test/testbed.sh start [--two]); touches only the bed's sandbox HOME.
#
# For every Customize page and section on TS-1 (1920x1080 @ 1.5 = 1280x720 logical, UI scale 1.2):
# open the panel on that section (`panel-open ... customize PAGE.N`, the same context `bro customize` passes), shoot
# the top, then reach the end with the KEYBOARD ONLY (End, delivered as a real key press through the nested
# compositor when it reaches the panel, else the panel's test IPC with the same handler) and shoot again.
# tools/scroll-check.py then asserts on each end shot: the last option's top (green) and bottom (cyan) probe marks
# are both on screen (the whole last option is visible) and both stage marks (magenta, header + footer) are too
# (header and footer stayed pinned). One tall section is also walked with Down (cursor follows) and Home.
#
#   scroll-test.sh [--outputs "TS-1 TS-2"] [--scale 1.20] [--tag NAME] [--pages "id ..."] [--legacy-nav]
#   --legacy-nav: also select page and section through the old test IPC (to shoot a build without open-on-page)
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS_ROOT="$(dirname "$HERE")"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
SHOTS="${SHOTS:-$HOME/.cache/hyprbro/tmp/topshelf/out/shots}"
CFG="$SB/.config/noctalia/config.toml"
LOG="$SB/.cache/noctalia/noctalia.log"
REAL_PAGES="${REAL_PAGES:-$HOME/.local/share/hyprbro/customize}"   # read only: the pages installed on this machine
OUTPUTS="TS-1" SCALE="" TAG="s" ONLY="" LEGACY=0
while [ $# -gt 0 ]; do case "$1" in
    --outputs) OUTPUTS=$2; shift ;; --scale) SCALE=$2; shift ;; --tag) TAG=$2; shift ;; --pages) ONLY=$2; shift ;; --legacy-nav) LEGACY=1 ;;
    *) echo "unknown arg $1" >&2; exit 2 ;; esac; shift; done
[ -f "$CFG" ] || { echo "no test bed sandbox at $SB"; exit 2; }
"$T" status | grep -q TB_SIG || { echo "test bed not running"; exit 2; }

orig=$(grep -E '^ui_scale' "$CFG" || true)
cleanup() { rm -f "$SB/.topshelf-probe"; [ -n "$orig" ] && [ -n "$SCALE" ] && sed -i -E "s/^ui_scale *=.*/$orig/" "$CFG"; }
trap cleanup EXIT
[ -n "$SCALE" ] && { sed -i -E "s/^ui_scale *=.*/ui_scale = $SCALE/" "$CFG"; sleep 4; }

# the page set: Top Shelf's own + fallbacks, the pages installed on this machine (copied into the sandbox), and a
# tall fixture (14 options; a large-tile grid of 20 with a pick)
PDIR="$SB/.local/share/hyprbro/customize"
mkdir -p "$PDIR"
cp -f "$HERE/fixtures/customize-tall.json" "$PDIR/zz-tall.json"
for f in bouncer lingo longboard wallpapers; do
    [ -f "$REAL_PAGES/$f.json" ] && cp -f "$REAL_PAGES/$f.json" "$PDIR/$f.json"
done
echo long > "$SB/.topshelf-probe"

# page id -> section count, with the panel's own merge rule (installed pages replace a fallback of the same id)
mapfile -t SPECS < <(python3 -I - "$TS_ROOT/plugin/assets/customize" "$PDIR" "$ONLY" <<'EOF'
import json, os, sys
pages = {}
for d, installed in ((sys.argv[1], False), (sys.argv[2], True)):
    for n in sorted(os.listdir(d)):
        if not n.endswith(".json"):
            continue
        try:
            p = json.load(open(os.path.join(d, n)))
        except ValueError:
            continue
        if p.get("contract") not in (1, 2) or not isinstance(p.get("sections"), list) or not isinstance(p.get("store"), dict):
            continue
        if installed and p["id"] == "topshelf":
            continue
        pages[p["id"]] = p
only = sys.argv[3].split()
for p in sorted(pages.values(), key=lambda p: p.get("order", 50)):
    if only and p["id"] not in only:
        continue
    for i, s in enumerate(p["sections"], 1):
        if s.get("options"):
            print(f'{p["id"]}.{i}')
EOF
)
echo "sections: ${#SPECS[@]} (${SPECS[*]})"

key() { # KEY (xkb name): a real key press through the nested compositor; falls back to the test IPC
    local k=$1 lk; lk=$(tr '[:upper:]' '[:lower:]' <<<"$k"); lk=${lk/prior/page_up}; lk=${lk/next/page_down}
    local n0; n0=$(grep -c "customize key $lk " "$LOG" 2>/dev/null)
    "$T" hc dispatch "hl.dsp.send_shortcut({ mods = \"\", key = \"$k\" })" >/dev/null 2>&1
    sleep 0.5
    if [ "$(grep -c "customize key $lk " "$LOG" 2>/dev/null)" -gt "$n0" ]; then VIA=key; return; fi
    "$T" msg plugin hyprbro/topshelf:customize all key "$lk" >/dev/null; VIA=ipc; sleep 0.3
}
state() { "$T" msg plugin hyprbro/topshelf:customize all scroll-state >/dev/null; sleep 0.3
          grep 'customize scroll-state' "$LOG" | tail -1 | sed 's/.*scroll-state //'; }

ends=() vias=()
"$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1
for out in $OUTPUTS; do
    for spec in "${SPECS[@]}"; do
        name="${TAG}-${out}-${spec/./-}"
        "$T" focus "$out"; sleep 0.3
        "$T" msg panel-open hyprbro/topshelf:customize "$spec" >/dev/null; sleep 1.8
        if [ "$LEGACY" = 1 ]; then
            "$T" msg plugin hyprbro/topshelf:customize all page "${spec%.*}" >/dev/null; sleep 0.8
            "$T" msg plugin hyprbro/topshelf:customize all section "${spec#*.}" >/dev/null; sleep 1.2
        fi
        top=$(state)
        echo "$name top: $top"
        "$T" shot "$name-top" "$out" >/dev/null
        if [[ "$top" == *"hidden=true"* ]]; then
            "$T" msg plugin hyprbro/topshelf:customize all press "Show advanced options" >/dev/null
            sleep 0.8
        fi
        key End; sleep 1.0
        echo "$name end ($VIA): $(state)"
        "$T" shot "$name-end" "$out" >/dev/null
        ends+=("$SHOTS/$name-end.png"); vias+=("$VIA")
        "$T" msg panel-close >/dev/null; sleep 0.8
    done
done

# one tall section walked option by option: Down x 14 must end with the last option fully visible, Home back at the top
walk=()
if [ -z "$ONLY" ] || [[ " $ONLY " == *" zz-tall "* ]]; then
    out=${OUTPUTS%% *}
    "$T" focus "$out"; sleep 0.3
    "$T" msg panel-open hyprbro/topshelf:customize zz-tall.1 >/dev/null; sleep 1.8
    for i in $(seq 14); do key Down; done
    sleep 0.8; echo "walk down: $(state)"
    "$T" shot "${TAG}-${out}-walk-down" "$out" >/dev/null; walk+=("$SHOTS/${TAG}-${out}-walk-down.png")
    for i in 1 2 3; do key Up; done; sleep 0.8
    "$T" shot "${TAG}-${out}-walk-up3" "$out" >/dev/null
    key Prior; sleep 0.8; echo "page up: $(state)"
    key Home; sleep 0.8; echo "home: $(state)"
    "$T" shot "${TAG}-${out}-walk-home" "$out" >/dev/null
    "$T" msg panel-close >/dev/null; sleep 0.8
fi

echo "keys delivered: $(printf '%s\n' "${vias[@]}" | sort | uniq -c | tr '\n' ' ')"
python3 -I "$TS_ROOT/tools/scroll-check.py" "${ends[@]}" "${walk[@]}"
