import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs

// A clocked, click-through presentation. No assistant, system probes or voice.
ShellRoot {
    id: root
    readonly property string request: Quickshell.env("FILM_REQUEST") || ""
    readonly property string answer: Quickshell.env("FILM_ANSWER") || ""
    readonly property bool exchange: request.length > 0 || answer.length > 0
    readonly property real start: Number(Quickshell.env("FILM_WAKE")) || Date.now()
    property real now: (Date.now() - start) / 1000
    Component.onCompleted: Theme.setup = {palette: JSON.parse(Quickshell.env("FILM_PALETTE") || "{}"), calm: false}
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
            if (root.now > (root.exchange ? 3.5 : 8.35)) Qt.quit()
        }
    }
    PanelWindow {
        id: panel
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-bigbro"
        // Only reserve the painted area in the desktop pet's obstacle map.
        readonly property real zoom: Math.min(1.6, screen.width / 622, (screen.height-100) / 236)
        implicitWidth: root.exchange ? Math.ceil(568 * zoom) : screen.width
        implicitHeight: root.exchange ? Math.ceil(226 * zoom) : screen.height
        mask: Region {}
        Loader {
            anchors.centerIn: parent
            active: root.exchange
            sourceComponent: CrystalLens {
                id: dialog
                // The overlay stays transparent outside the instrument.
                openWidth: 552
                openHeight: 184
                scale: panel.zoom * Math.max(.015, Math.min(1, (3.5-root.now)/.18))
                closing: root.now >= 3
                luminous: handle.luminous
                reveal: root.now >= .15 && !closing ? 1 : 0
                opacity: root.now >= 0 && handle.luminous ? 1 : 0
                readonly property real typed: Math.max(0, Math.min(1, (root.now-.45)/1.15))
                Ink {
                    x: 26; y: 62; width: parent.openWidth - 52; height: 42
                    text: root.request.slice(0, Math.floor(root.request.length * dialog.typed))
                    font.pixelSize: 22
                    color: Theme.secondary
                    opacity: dialog.contentOpacity
                    horizontalAlignment: Text.AlignHCenter
                }
                Ink {
                    x: 26; y: 103; width: parent.openWidth - 52; height: 51
                    text: root.answer
                    font.pixelSize: 27
                    font.weight: Font.DemiBold
                    font.letterSpacing: -.5
                    opacity: dialog.contentOpacity * Math.max(0, Math.min(1, (root.now-2)/.12))
                    horizontalAlignment: Text.AlignHCenter
                }
                CrystalSlot {
                    id: handle
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 280; height: 56
                    presented: true
                    folded: dialog.reveal === 0
                    phase: root.now >= 1.6 && root.now < 2 ? "thinking" : "idle"
                    soundLevel: 0
                    checkCount: 0
                    deck: Theme.pal
                    reducedMotion: false
                    silent: true
                    previewTime: Math.max(0, root.now)
                    onPhaseChanged: console.log("FILM exchange", phase, root.now)
                }
                Connections {
                    target: handle.Window.window
                    property bool reported: false
                    function onFrameSwapped() {
                        if (!reported && handle.luminous) {
                            reported = true
                            console.log("FILM crystal painted", root.now)
                        }
                    }
                }
            }
        }
        readonly property real reveal: Math.max(0, Math.min(1, (root.now - 3.7) / .65, (8.35-root.now) / .35))
        Rectangle {
            anchors.fill: parent
            color: Theme.base
            opacity: root.exchange ? 0 : panel.reveal * .68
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
                presented: !root.exchange && root.now >= 0
                silent: true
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
