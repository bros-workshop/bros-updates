#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise both real decoders and transfer focus between two private Qt windows.
set -eu
WELCOME_DIR=$(cd "$(dirname "$0")/.." && pwd)
export WELCOME_DIR QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp -r "$WELCOME_DIR/ui" "$tmp/"
cat >"$tmp/ui/shell.qml" <<'QML'
import QtQuick
import Quickshell
import qs
import qs.components

ShellRoot {
    Window { id: other; width: 100; height: 100 }
    Window {
        id: win
        visible: true
        width: 440; height: 200
        Row {
            id: page
            Tile {
                id: silk
                selected: true
                anim: Quickshell.env("WELCOME_DIR") + "/assets/anim/plasma-silk.webp"
            }
            Tile {
                id: deck
                selected: true
                optInMotion: true
                anim: Quickshell.env("WELCOME_DIR") + "/../longboard/decks/golden-era/desktop.mp4"
            }
        }
        Timer {
            interval: 50; running: true; repeat: true
            property int step: 0
            onTriggered: {
                if (step === 0) {
                    if (!win.active || !silk.moving) return
                    if (deck.playing) { console.log("unexpected autoplay"); Qt.quit(); return }
                    deck.previewRequested = true
                } else if (step === 1) {
                    if (!deck.moving) return
                    other.show()
                    other.requestActivate()
                } else if (step === 2) {
                    if (win.active || silk.playing || deck.playing) return
                    win.requestActivate()
                } else if (step === 3) {
                    if (!silk.moving || !deck.moving) return
                    page.enabled = false  // Welcome disables the outgoing options page
                } else if (step === 4) {
                    if (silk.playing || deck.playing) return
                    page.enabled = true
                    Theme.lessMotion = true
                } else if (step === 5) {
                    if (silk.playing || deck.playing || deck.previewRequested) return
                    Theme.lessMotion = false
                    page.visible = false
                } else {
                    if (silk.playing || deck.playing) return
                    console.log("PREVIEWS OK")
                    Qt.quit()
                }
                console.log("passed step", step++)
            }
        }
    }
}
QML
if ! timeout 15 qs -p "$tmp/ui/shell.qml" >"$tmp/log" 2>&1 || ! grep -q 'PREVIEWS OK' "$tmp/log"; then
    tail -40 "$tmp/log"
    exit 1
fi
