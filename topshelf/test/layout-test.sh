#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# layout-test.sh - Top Shelf panels with the longest names we must survive, at UI scale 1.20 (x1.5
# output = 1.8 px per unit) and 1.00 (x1.5), checked by tools/clip-check.py for anything drawn past the content
# bounds (= clipped by the panel). Needs a running test bed (test/testbed.sh start); touches only the bed's HOME.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TS_ROOT="$(dirname "$HERE")"
T="$HERE/testbed.sh"
SB="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
SHOTS="${SHOTS:-$HOME/.cache/hyprbro/tmp/topshelf/out/shots}"
CFG="$SB/.config/noctalia/config.toml"
[ -f "$CFG" ] || { echo "no test bed sandbox at $SB"; exit 2; }
orig=$(grep -E '^ui_scale' "$CFG" || true)
setscale() { sed -i -E "s/^ui_scale *=.*/ui_scale = $1/" "$CFG"; sleep 4; }
cleanup() { rm -f "$SB/.topshelf-probe"; [ -n "$orig" ] && sed -i -E "s/^ui_scale *=.*/$orig/" "$CFG"; }
trap cleanup EXIT
echo long > "$SB/.topshelf-probe"
"$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1
shots=()
for sc in 1.20 1.00; do
    setscale "$sc"
    # customize@PAGE.SECTION: every Customize page and section (the fallback pages + the installed ones in the bed)
    for spec in audio wifi shelf notifications calendar media bluetooth customize "audio:Details" "wifi:network settings" \
                customize@longboard.1 customize@longboard.2 customize@kickflip.1 customize@kickflip.2 customize@kickflip.3 \
                customize@kickflip.4 customize@drip.1 customize@drip.2 customize@topshelf.2 customize@topshelf.3 \
                customize@topshelf.4 customize@topshelf.5 customize@topshelf.6; do
        page=""; [[ "$spec" == *@* ]] && { page=${spec#*@}; spec=${spec%%@*}; }
        p=${spec%%:*}; press=""; [ "$spec" != "$p" ] && press=${spec#*:}
        name="r3-layout-${p}${press:+-mode}${page:+-${page/./-}}-ui$sc"
        "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null 2>&1   # a critical card would cover the marks
        "$T" focus TS-1; sleep 0.3
        "$T" msg panel-open "hyprbro/topshelf:$p" >/dev/null; sleep 1.8
        [ -n "$press" ] && { "$T" msg plugin "hyprbro/topshelf:$p" all press "$press" >/dev/null; sleep 1.4; }
        [ -n "$page" ] && { "$T" msg plugin "hyprbro/topshelf:$p" all page "${page%.*}" >/dev/null; sleep 0.8
                            "$T" msg plugin "hyprbro/topshelf:$p" all section "${page#*.}" >/dev/null; sleep 1.2; }
        "$T" shot "$name" >/dev/null
        "$T" msg panel-close >/dev/null; sleep 1.0
        shots+=("$SHOTS/$name.png")
    done
done
python3 -I "$TS_ROOT/tools/clip-check.py" "${shots[@]}"
