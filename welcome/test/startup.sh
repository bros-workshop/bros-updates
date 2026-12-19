#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Run the actual bridge and process lifecycle without a compositor or a desktop.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$here/../ui/Engine.qml" "$tmp/"
cd "$tmp"
cat >shell.qml <<'QML'
import QtQuick
import Quickshell
import qs
ShellRoot {
    id: root
    property string scenario: Quickshell.env("SCENARIO")
    property bool sawFailure: false
    Component.onCompleted: {
        if (Engine.silence.interval !== 60000) Qt.quit();
        if (scenario === "late" || scenario === "silent") Engine.silence.interval = 500;
    }
    Connections {
        target: Engine
        function onFailedChanged() {
            if (!Engine.failed) return;
            root.sawFailure = true;
            if (root.scenario === "twice") Engine.retry();
        }
        function onEvent(ev) {
            if (ev.event !== "ready") return;
            Engine.call("chapter", {}, function (r) {
                if (!r.ok) { Engine.failure(r.error); return; }
                Engine.opened();
                if (!Engine.failed && !Engine.starting && !Engine.silence.running &&
                    root.sawFailure === (root.scenario === "twice" || root.scenario === "late"))
                    console.log("HANDSHAKE OK");
                Qt.quit();
            });
        }
    }
}
QML
cat >fixture <<'SH'
echo start >>"$COUNT"
case "$SCENARIO:$(wc -l <"$COUNT")" in
    slow:1) sleep 9 ;;
    silent:1|late:1) exec sleep 10 ;;
    late:2) sleep 1 ;;
    twice:1|twice:2|once:1) exit 1 ;;
esac
echo '{"event":"ready"}'
read -r request
id=$(printf '%s' "$request" | jq -r .id)
if [ "$SCENARIO" = rejected ] && [ "$id" = 1 ]; then
    echo '{"id":1,"ok":false,"error":"bad chapter"}'
else
    printf '{"id":%s,"ok":true}\n' "$id"
fi
read -r _
SH
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software COUNT="$tmp/count"
export WELCOME_ENGINE_ARGV="[\"/bin/sh\",\"$tmp/fixture\"]"
for scenario in once twice silent late slow rejected; do
    : >count
    case $scenario in slow) expected=1 ;; twice) expected=3 ;; *) expected=2 ;; esac
    if ! SCENARIO=$scenario timeout 15 qs -p "$tmp/shell.qml" >output 2>&1 ||
       ! grep -q 'HANDSHAKE OK' output || [ "$(wc -l <count)" != "$expected" ]; then
        cat output
        echo "Failed startup scenario $scenario ($(wc -l <count) starts)"
        exit 1
    fi
    echo "Passed $scenario"
done

# A chapter swap may only signal the current compositor, and only on a
# new account's automatic launch. This exercises the actual engine pipe.
python3 -IB - "$here/../lib/welcome/__main__.py" <<'PY'
import json
import os
from pathlib import Path
import subprocess
import sys

runtime = Path(os.environ["XDG_RUNTIME_DIR"])
instance = runtime / "hypr" / "fixture"
instance.mkdir(parents=True)
marker = instance / "welcome.frame"
for first in ("0", "1"):
    result = subprocess.run([sys.executable, "-I", sys.argv[1], "serve"],
                            env=dict(os.environ, HYPRLAND_INSTANCE_SIGNATURE="fixture", HYPRBRO_NO_LIVE="1",
                                     WELCOME_FIRST_FRAME=first, WELCOME_NO_JANITOR="1"),
                            input='{"id":1,"op":"presented"}\n{"id":2,"op":"quit"}\n',
                            text=True, capture_output=True, check=True, timeout=10)
    assert json.loads(result.stdout.splitlines()[1])["ok"], result.stdout
    assert marker.exists() == (first == "1")
print("Passed first-frame notification")
PY
