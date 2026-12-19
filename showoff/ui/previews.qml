//@ pragma Env QSG_RENDER_LOOP = threaded
import QtQuick
import QtMultimedia
import Quickshell
import Quickshell.Io
import qs

ShellRoot {
    id: root
    settings.watchFiles: false
    readonly property real epoch: Number(Quickshell.env("FILM_T0"))
    property real now: (Date.now() - epoch + 45) / 1000
    FileView { id: sheet; path: Quickshell.env("FILM_CLIPS"); blockLoading: true }
    property var cues: []
    Component.onCompleted: cues = JSON.parse(sheet.text())

    // Timers wake parked renderers. The frame clock runs only across a cue.
    readonly property bool awake: cues.some(c => now >= c.at - .35 && now <= c.at + c.seconds + .1)
    Timer {
        running: !root.awake
        repeat: true
        interval: 125
        onTriggered: root.now = (Date.now() - root.epoch + 45) / 1000
    }
    FrameAnimation {
        running: root.awake
        onTriggered: root.now = (Date.now() - root.epoch + 45) / 1000
    }
    FloatingWindow {
        title: "bro-showoff-clips"
        color: "black"
        implicitWidth: 1280
        implicitHeight: 720
        Repeater {
            model: root.cues
            Loader {
                id: slot
                required property var modelData
                readonly property real t: root.now - modelData.at
                readonly property bool onAir: t >= 0 && t < modelData.seconds
                anchors.fill: parent
                // The first use of a scene can compile its shaders for several seconds.
                readonly property real lead: modelData.name === "lock-prism-ignite" ? 18 :
                    modelData.name === "lock-nightmarket-walk" ? 12 :
                    modelData.name === "lock-zalgo-slider" ? 20 :
                    modelData.name === "arcade-launcher" ? 9 : 3
                active: t >= -lead && t < modelData.seconds + 1.3
                visible: t >= 0
                property int fresh: 0
                onOnAirChanged: {
                    if (onAir) console.log("FILM cue", modelData.name, root.now, t)
                    else if (!modelData.file) console.log("FILM frames", modelData.name, fresh, modelData.seconds)
                }
                sourceComponent: modelData.file ? boot : live
                Component {
                    id: live
                    FilmFrame {
                        command: slot.modelData.command
                        property bool primed: false
                        onStatusChanged: if (status === Image.Ready) {
                            if (!primed) console.log("FILM primed", slot.modelData.name, slot.t)
                            primed = true
                            if (slot.onAir) slot.fresh++
                        }
                        request: slot.onAir || source.toString() === ""
                            ? String(slot.modelData.offset + Math.max(0, slot.t)*slot.modelData.rate) : ""
                    }
                }
                Component {
                    id: boot
                    VideoOutput {
                        id: screen
                        fillMode: VideoOutput.Stretch
                        endOfStreamPolicy: VideoOutput.KeepLastFrame
                        MediaPlayer {
                            id: player
                            source: "file://" + slot.modelData.file
                            videoOutput: screen
                            Component.onCompleted: pause()
                        }
                        Connections {
                            target: slot
                            function onOnAirChanged() {
                                if (slot.onAir) {
                                    player.position = Math.max(0, slot.t * 1000)
                                    player.play()
                                } else player.pause()
                            }
                        }
                    }
                }
            }
        }
    }
}
