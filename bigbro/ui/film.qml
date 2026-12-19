import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs

// A close-up of Big Bro's folded window. No assistant, system probes or voice.
// Show Off gives it a fresh stage state for the full first wake on every play.
ShellRoot {
    id: root
    readonly property real start: Number(Quickshell.env("FILM_WAKE"))
    property real now: (Date.now() - start) / 1000
    Component.onCompleted: Theme.setup = {palette: JSON.parse(Quickshell.env("FILM_PALETTE")), calm: false}
    Timer {
        interval: 25
        repeat: true
        running: root.now < 0
        onTriggered: root.now = (Date.now() - root.start) / 1000
    }
    FrameAnimation {
        running: root.now >= 0
        onTriggered: {
            root.now = (Date.now() - root.start) / 1000
            if (root.now > 8.35) Qt.quit()
        }
    }
    PanelWindow {
        id: panel
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-bigbro"
        anchors { top: true; bottom: true; left: true; right: true }
        mask: Region {}
        readonly property real reveal: Math.max(0, Math.min(1, (root.now - 3.7) / .65, (8.35-root.now) / .35))
        Rectangle {
            anchors.fill: parent
            color: Theme.base
            opacity: panel.reveal * .68
        }
        Item {
            anchors.centerIn: parent
            width: 280
            height: 56
            scale: (1 - Math.pow(1-panel.reveal, 3)) * Math.min(3.55, panel.width / 360)
            opacity: panel.reveal
            Glass { anchors.fill: parent; opacity: .46 }
            CrystalSlot {
                anchors.fill: parent
                presented: root.now >= 0
                folded: true
                phase: "idle"
                soundLevel: 0
                checkCount: 0
                deck: Theme.pal
                reducedMotion: false
                onCueChanged: if (cue) console.log("FILM crystal", cue, root.now)
            }
        }
    }
}
