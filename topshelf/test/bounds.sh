#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# For each of 1920x1080@1.5, 1920x1080@1, 1366x768@1 run from repo root:
# nested-run --limit 240 -- nice -n 15 ionice -c3 tools/testguard run --write-dir "$out" \
#   env TS_SCREEN="$screen" bash topshelf/test/sway-bed.sh "$archives" -- bash topshelf/test/bounds.sh "$out"
set -euo pipefail
[[ ${TS_SWAY_OUTPUT:-} == HEADLESS-1 && -S $SWAYSOCK ]]
export SHOTS="$1/${TS_SCREEN:?}" TS_NOCTALIA_BIN=${TS_NOCTALIA_BIN:-/usr/bin/noctalia}
export TS_SANDBOX="$HOME/bounds" TB_DECK="$HOME/deck.json"
T=topshelf/test/testbed.sh
mkdir -p "$SHOTS" "$TS_SANDBOX/.local/share/hyprbro/customize"
for page in */customize/*.json; do
    sed "s|{root}|$PWD|g" "$page" > "$TS_SANDBOX/.local/share/hyprbro/customize/${page##*/}"
done
echo '{"topshelf":{"meter_style":"ring","battery_skin":"hearts","weather":false}}' > "$TB_DECK"
echo long > "$TS_SANDBOX/.topshelf-probe"
# Only allow the checkout's read-only Deck list. Other commands stay unavailable.
mkdir -p "$TS_SANDBOX/.local/bin"
cat > "$TS_SANDBOX/.local/bin/bro" <<PROVIDER
#!/bin/bash
[[ \$# == 3 && \$1 == deck && \$2 == list && \$3 == --json ]] || exit 1
exec env HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$PWD" "$PWD/bin/bro" deck list --json
PROVIDER
chmod +x "$TS_SANDBOX/.local/bin/bro"
for page in longboard/customize/longboard.json topshelf/plugin/assets/customize/longboard.json; do
    env -i PATH=/usr/bin:/bin HOME="$TS_SANDBOX" python3 -I topshelf/plugin/bin/customize-model.py choices --file "$page" --section 1 --key name |
        python3 -I -c 'import json,sys
d=json.load(sys.stdin)
assert any(c["value"]=="golden-era" for c in d.get("choices",[])), d
print("Decks:",len(d["choices"]))'
done
# Give overflowing pixels a gutter in which to paint. Qoopa otherwise clips
# exactly at the content rectangle, hiding the defect from the ink check.
export TS_PLUGIN="$HOME/probe-plugin"
cp -rL topshelf/plugin "$TS_PLUGIN"
python3 -I - "$TS_PLUGIN/plugin.toml" <<'PYTHON'
import re, sys
from pathlib import Path
p = Path(sys.argv[1])
p.write_text(re.sub(r"(?m)^(\[\[panel\]\]\n(?:[^\n]+\n)*?width = )(\d+)$",
                    lambda m:m[1]+str(int(m[2])+44), p.read_text()))
PYTHON
trap '"$T" stop' EXIT
"$T" start --profile cockpit
failed=0
if [[ ${2:-} != qml ]]; then
    mapfile -t panels < <(python3 -I -c 'import tomllib
for panel in tomllib.load(open("topshelf/plugin/plugin.toml","rb"))["panel"]: print(panel["id"])')
    (( ${#panels[@]} > 0 ))
    capture() {
        "$T" shot "$1"
        python3 -I topshelf/tools/clip-check.py "$SHOTS/$1.png" || failed=1
    }
    variant() {
        "$T" msg plugin "hyprbro/topshelf:$panel" all "$@" >/dev/null
        sleep .85
        if [[ $panel == customize ]]; then
            "$T" msg plugin "hyprbro/topshelf:$panel" all scroll-state >/dev/null
        fi
        capture "$panel-${1}-${2// /-}"
    }
    for panel in "${panels[@]}"; do
        "$T" msg panel-open "hyprbro/topshelf:$panel"
        sleep 1.2
        capture "$panel"
        case $panel in
            audio) variant view full; variant view patch ;;
            wifi) variant press "network settings"; variant ask password ;;
            bluetooth)
                states=$(python3 -I -c 'import json
print(*json.load(open("topshelf/plugin/assets/fixtures/testbed-long.json"))["bluetooth_states"])')
                for state in $states; do variant state "$state"; done ;;
            customize)
                pages=$(python3 -I -c 'import json, glob
print(*sorted({json.load(open(p))["id"] for pattern in ("*/customize/*.json","topshelf/plugin/assets/customize/*.json") for p in glob.glob(pattern)}))')
                for page in $pages; do variant page "$page"; done
                # The shell buffers log writes. Check the whole traversal after the last event arrives.
                log="$TS_SANDBOX/.cache/noctalia/noctalia.log"
                for attempt in {1..30}; do
                    grep -Fq "customize scroll-state page=$page " "$log" && break
                    sleep .1
                done
                grep -E 'customize (scroll-state|deck-count)' "$log" > "$SHOTS/customize.log" || failed=1
                for page in $pages; do
                    if ! grep -Fq "customize scroll-state page=$page " "$SHOTS/customize.log"; then
                        echo "FAIL Customize did not open $page"
                        failed=1
                    fi
                done
                if ! grep -Eq 'customize deck-count [1-9]' "$SHOTS/customize.log"; then
                    echo "FAIL Customize did not receive any Decks"
                    failed=1
                fi ;;
        esac
        "$T" msg panel-close
        sleep .4
    done
fi
if [[ ${2:-} != panels ]]; then
    ui="$TS_SANDBOX/ui"
    cp -rL studio/ui "$ui"
    cp studio/test/Bounds.qml "$ui/"
    cp studio/test/Bounds.qml "$ui/toggles/"
    sed -i '/^        id: win$/a\        Bounds { winRef: win; model: app; host: adaptiveView; dialogs: [{name:"reset",dialog:resetDialog},{name:"confirm",dialog:confirmDialog}] }' "$ui/shell.qml"
    sed -i '/^    id:editor$/a\    property alias auditMenu: pageMenu' "$ui/StudioEditor.qml"
    sed -i '/^        id: win$/a\        Bounds { winRef: win; model: app; host: panel }' "$ui/toggles/shell.qml"
    sed -i '/^    id: page$/a\    function auditPlaces() { saved={state:"on"}; curve=Array(101).fill([4500,1,.8,.6,.9]); sunset=true; cities=["Seattle", "Portland"]; return places }' "$ui/toggles/Afterglow.qml"
    sed -i -e '/^    id: rules$/a\    function auditApps() { appMenu.show(""); return appMenu }\n    function auditEffects() { effects.itemAt(0).auditOpen(); return picker }' \
        -e '/function focusChoice()/a\                        function auditOpen() { menu.open() }' "$ui/adaptive/DripRules.qml"
    for surface in studio toggles home; do
        shell="$ui/shell.qml"
        [[ $surface != home ]] || shell="$ui/toggles/shell.qml"
        out="$SHOTS/$surface"
        mkdir -p "$out"
        "$T" run env HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$PWD" STUDIO_ADAPTIVE=1 STUDIO_SURFACE="$surface" \
            BOUNDS_OUT="$out" QT_QUICK_BACKEND=software timeout 65 qs -p "$shell" > "$out/log" 2>&1 || failed=1
        if grep -m 3 -E 'TypeError|ReferenceError|SyntaxError' "$out/log"; then failed=1; fi
        grep BOUNDS_DONE "$out/log" || failed=1
        if grep -m 8 BOUNDS_FAIL "$out/log"; then failed=1; fi
    done
fi
exit "$failed"
