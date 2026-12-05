//@ pragma Env QSG_RENDER_LOOP = threaded
import QtQuick
import QtQuick.Effects
import Quickshell

// The show's cold open: a tube warming up out of black into the BrOS wordmark, drawn by the show itself on the film
// clock (film time 0 is FILM_T0, epoch ms). No stage and no clip is needed for it, so it is on screen from the very
// first frame while the first deck's stage starts behind it. One window, title bro-showoff-coldopen; the stage gives
// it the whole monitor and the mixer puts it on show until the boot clip takes over (film/shots.json: kind "ui").
//   0.0 s   a white-hot dot flares in the middle of the black
//   0.5 s   it stretches into a scanlined line across the screen
//   2.0 s   the line opens into a dim field; the wordmark burns in, overexposed, and settles to its colors
//   4.0 s   it holds; a cursor under it blinks on the beat (120 BPM)
//   7.5 s   it folds back to the line; the boot text cuts in at 8.0 s
ShellRoot {
    FloatingWindow {
        id: win
        title: "bro-showoff-coldopen"
        color: "black"
        implicitWidth: 1280
        implicitHeight: 720

        property real t0: parseFloat(Quickshell.env("FILM_T0") || "0")
        property real len: parseFloat(Quickshell.env("FILM_COLDOPEN_SECONDS") || "8")
        property real now: -9
        // the real wordmark (dropin/brand's BrOS-wordmark-cap128.png, shipped with the show's files); without it, letters
        readonly property string wordmark: Quickshell.env("FILM_WORDMARK") || ""
        readonly property var rainbow: ["#ff3b6b", "#ff9f1c", "#ffe14d", "#3ddc97", "#38d9de", "#6f8bff", "#b669ff"]
        function clamp(v) { return Math.max(0, Math.min(1, v)); }
        function ramp(a, b) { return clamp((now - a) / (b - a)); }
        function ease(u) { return u * u * (3 - 2 * u); }
        // one flicker value per frame, the same on every run (a function of film time only)
        function flick(seed) { const x = Math.sin((Math.floor(now * 60) + seed) * 12.9898) * 43758.5453; return x - Math.floor(x); }

        readonly property real s: width / 1280
        readonly property real dot: ramp(0.0, 0.12) * (1 - ramp(0.35, 0.9))
        readonly property real lineW: ease(ramp(0.5, 2.0)) * (1 - ease(ramp(7.72, 7.98)))
        readonly property real open: ease(ramp(2.0, 3.1)) * (1 - ease(ramp(7.5, 7.75)))
        readonly property real burn: 1 - ramp(2.3, 3.9)              // the wordmark's overexposure, 1 -> 0
        readonly property real mark: ease(ramp(2.25, 2.9)) * (1 - ramp(7.45, 7.62))

        FrameAnimation {
            running: win.now < win.len + 1.5
            onTriggered: win.now = (Date.now() - win.t0) / 1000
        }
        Timer { interval: 250; running: true; repeat: true; onTriggered: if (win.now > win.len + 1.5) Qt.quit() }

        Item {
            anchors.fill: parent
            // the field the line opens into: dim phosphor, vignetted
            Rectangle {
                anchors.centerIn: parent
                width: parent.width
                height: Math.max(0, parent.height * win.open)
                clip: true
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#04050a" }
                    GradientStop { position: 0.5; color: Qt.rgba(0.045, 0.055, 0.09, 1) }
                    GradientStop { position: 1.0; color: "#04050a" }
                }
                // the wordmark and its glow, centered on the screen (not on the opening field)
                Item {
                    width: win.width; height: win.height
                    anchors.centerIn: parent
                    opacity: win.mark * (0.94 + 0.06 * win.flick(3))
                    Image {                                       // the BrOS wordmark itself, in its own colors
                        id: logo
                        visible: win.wordmark !== ""
                        source: win.wordmark ? "file://" + win.wordmark : ""
                        anchors.centerIn: parent
                        anchors.verticalCenterOffset: -18 * win.s
                        width: sourceSize.width * win.s; height: sourceSize.height * win.s
                        smooth: true
                        opacity: 1 - 0.85 * win.burn
                    }
                    MultiEffect {                                 // ...burning in: the same shape, white-hot and blooming
                        visible: win.wordmark !== "" && win.burn > 0.01
                        source: logo
                        anchors.fill: logo
                        colorization: 1.0
                        colorizationColor: "#f4fbff"
                        brightness: 0.5
                        blurEnabled: true
                        blurMax: 48
                        blur: 0.25 + 0.6 * win.burn
                        opacity: win.burn
                        scale: 1 + 0.04 * win.burn
                    }
                    Repeater {                                    // glow: the letters again, wide and soft
                        model: win.wordmark === "" ? 3 : 0
                        Text {
                            required property int index
                            anchors.centerIn: parent
                            anchors.verticalCenterOffset: -18 * win.s
                            text: "BrOS"
                            color: Qt.rgba(1, 1, 1, 0.10 + 0.22 * win.burn)
                            font.pixelSize: 168 * win.s
                            font.weight: Font.Black
                            font.letterSpacing: 6 * win.s
                            scale: 1 + (index + 1) * (0.012 + 0.03 * win.burn)
                        }
                    }
                    Text {
                        id: word
                        anchors.centerIn: parent
                        anchors.verticalCenterOffset: -18 * win.s
                        text: "BrOS"
                        font.pixelSize: 168 * win.s
                        font.weight: Font.Black
                        font.letterSpacing: 6 * win.s
                        color: "white"
                        visible: false
                    }
                    Rectangle {                                   // the house rainbow, through the letters
                        id: paint
                        anchors.fill: word
                        visible: false
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0.00; color: win.rainbow[0] }
                            GradientStop { position: 0.17; color: win.rainbow[1] }
                            GradientStop { position: 0.34; color: win.rainbow[2] }
                            GradientStop { position: 0.50; color: win.rainbow[3] }
                            GradientStop { position: 0.67; color: win.rainbow[4] }
                            GradientStop { position: 0.84; color: win.rainbow[5] }
                            GradientStop { position: 1.00; color: win.rainbow[6] }
                        }
                    }
                    ShaderEffectSource { id: wordSrc; sourceItem: word; hideSource: true; visible: false }
                    ShaderEffectSource { id: paintSrc; sourceItem: paint; hideSource: true; visible: false }
                    Item {                                        // letters in color, washed to white while they burn in
                        visible: win.wordmark === ""
                        anchors.fill: word
                        Text {
                            anchors.fill: parent
                            text: word.text; font: word.font
                            color: Qt.rgba(1, 1, 1, 1)
                            opacity: win.burn
                        }
                        Repeater {                                // no shader needed: seven clipped slices of the word
                            model: 7
                            Item {
                                required property int index
                                x: parent.width * index / 7; width: parent.width / 7 + 1; height: parent.height
                                clip: true
                                Text {
                                    x: -parent.x; width: word.width; height: word.height
                                    text: word.text; font: word.font
                                    color: win.rainbow[index]
                                    opacity: 1 - win.burn
                                }
                            }
                        }
                    }
                    // the cursor: a block under the wordmark, on the beat from bar 3
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: parent.height / 2 + 104 * win.s
                        width: 22 * win.s; height: 5 * win.s
                        color: "#e8f6ff"
                        visible: win.now >= 4.0 && win.now < 7.5 && ((win.now - 4.0) % 0.5) < 0.22
                    }
                }
                // scanlines over the field
                Repeater {
                    model: Math.ceil(win.height / (4 * win.s))
                    Rectangle {
                        required property int index
                        y: index * 4 * win.s - (win.height - parent.height) / 2
                        width: win.width; height: Math.max(1, 1.4 * win.s)
                        color: Qt.rgba(0, 0, 0, 0.30)
                    }
                }
            }
            // the white-hot line, with the rainbow at its ends
            Rectangle {
                anchors.centerIn: parent
                width: parent.width * win.lineW
                height: Math.max(2, (3 + 5 * win.open) * win.s)
                opacity: (win.now < 2.0 ? 1.0 : 1 - 0.82 * win.ease(win.ramp(2.0, 3.2)) + win.ease(win.ramp(7.5, 7.7))) * (0.82 + 0.18 * win.flick(1))
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.00; color: "transparent" }
                    GradientStop { position: 0.05; color: win.rainbow[0] }
                    GradientStop { position: 0.16; color: win.rainbow[2] }
                    GradientStop { position: 0.30; color: "#f4fbff" }
                    GradientStop { position: 0.70; color: "#f4fbff" }
                    GradientStop { position: 0.84; color: win.rainbow[4] }
                    GradientStop { position: 0.95; color: win.rainbow[6] }
                    GradientStop { position: 1.00; color: "transparent" }
                }
            }
            Rectangle {                                           // the line's bloom
                anchors.centerIn: parent
                width: parent.width * win.lineW * 0.92
                height: 26 * win.s
                opacity: 0.16 * (win.now < 2.0 ? 1 : 1 - win.ease(win.ramp(2.0, 3.0)))
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.5; color: "#cfe8ff" }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
            // the dot
            Rectangle {
                anchors.centerIn: parent
                width: (6 + 22 * win.dot) * win.s; height: width; radius: width / 2
                color: "#f4fbff"
                opacity: win.dot
            }
            Rectangle {
                anchors.centerIn: parent
                width: (30 + 120 * win.dot) * win.s; height: width; radius: width / 2
                color: Qt.rgba(0.8, 0.92, 1, 0.16 * win.dot)
            }
        }
    }
}
