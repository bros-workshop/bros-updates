#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# A window that Welcome opens must be visible and get the keys. Runs the real card without a compositor:
# the layer is an ordinary offscreen window here, and the engine and the Apps window are stand-ins.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/welcome" "$tmp/apps/bin"
cp -r "$here/../ui" "$here/../data" "$tmp/welcome/"
[ ! -d "$here/../assets" ] || ln -s "$(realpath "$here/../assets")" "$tmp/welcome/assets"
printf '#!/bin/sh\nprintf "%%s\\n" "$HYPRBRO_APPS_QUERY" >"%s/opened"\n' "$tmp" >"$tmp/apps/bin/bro-apps"
chmod +x "$tmp/apps/bin/bro-apps"
ui=$tmp/welcome/ui
python3 -IB - "$ui/shell.qml" <<'PY'
from pathlib import Path
import re, sys
path = Path(sys.argv[1])
text = path.read_text()
text, n = re.subn(r"    PanelWindow \{\n        id: win\n", "    Window {\n        id: win\n        property int keys\n        width: 1920; height: 1080\n", text)
text, k = re.subn(r"WlrLayershell\.keyboardFocus:", "keys:", text)
text, m = re.subn(r"        mask: Region \{\n(?:            .*\n)+        \}\n", "", text)
text = re.sub(r"        (?:anchors \{ top: true.*|exclusionMode:.*|WlrLayershell\..*)\n", "", text)
text, s = re.subn(r"        screen: \{\n(?:            .*\n)+        \}\n", "", text)
assert n == k == m == s == 1, (n, k, m, s)
text, probe = re.subn(r"(\n    // -+ the overlay\n)", r'''
    Timer {
        interval: 300; running: true; repeat: true
        property int step: 0
        function state() { return [card.docked, card.height < 60, win.keys === WlrKeyboardFocus.Exclusive].join() }
        function check(name, want) { console.log(state() === want ? "PASS" : "FAIL", name, state()); }
        onTriggered: {
            if (root.cur === "") return;
            step++;
            if (step === 3) { check("apps page", "false,false,true"); appsView.openApps("Steam"); }
            if (step === 8) { check("apps open", "true,true,false"); root.aside = false; }
            if (step === 13) { check("back", "false,false,true"); appsView.openApps(); }
            if (step === 15) root.go("done");
            if (step === 20) { check("done page", "false,false,true"); root.action("customize", false); }
            if (step === 25) {
                check("settings open", "true,true,false");
                const dir = Quickshell.env("WELCOME_STATE");  // what `bro welcome` does when it is open
                Quickshell.execDetached(["mv", dir + "/again.json", dir + "/request.json"]);
            }
            if (step === 30) { check("Welcome opened again", "false,false,true"); Qt.quit(); }
        }
    }
\1''', text)
assert probe == 1
path.write_text(text)
PY
echo '{}' >"$tmp/request.json"
echo '{"chapter": "done"}' >"$tmp/again.json"
cat >"$tmp/engine" <<'PY'
import json, sys
print('{"event":"ready"}', flush=True)
def page(name):
    return dict(id=name, stage="apps" if name == "apps" else "ring", kicker="", title=name, sub="", lilbro="", options=[])
for line in sys.stdin:
    q = json.loads(line)
    r = dict(id=q["id"], ok=True)
    if q["op"] == "state":
        r.update(palette=None, state={}, send="full-send", resume="apps", chapters=[page("apps"), page("done")], rig={},
                 progress=dict(chapters=["apps", "done"], status={}), nextStop="done")
    elif q["op"] == "chapter":
        r["chapter"] = page(q["chapter"])
    elif q["op"] == "action":
        r["pid"] = 4242
    elif q["op"] == "apps_catalog":
        r["catalog"] = dict(bundles=[])
    elif q["op"] == "apps_status":
        r["status"] = dict(items={}, steam={})
    elif q["op"] == "summary":
        r["summary"] = []
    print(json.dumps(r), flush=True)
PY
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software WELCOME_DIR=$tmp/welcome WELCOME_STATE=$tmp HYPRBRO_NO_LIVE=0
export WELCOME_ENGINE_ARGV="[\"python3\",\"-IB\",\"$tmp/engine\"]"
timeout 40 qs -p "$ui/shell.qml" >"$tmp/output" 2>&1 || true
grep -o 'PASS.*\|FAIL.*' "$tmp/output" || true
if [ "$(grep -c PASS "$tmp/output")" != 6 ] || grep -q FAIL "$tmp/output"; then tail -n 30 "$tmp/output"; exit 1; fi
