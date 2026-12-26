//@ pragma Env QSG_RENDER_LOOP = threaded
import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Io
import qs

// One outer window, preloaded before the presenter maps. It stays alive
// as the independent safety picture if either nested compositor exits.
ShellRoot {
    FloatingWindow {
        id: win
        title: "bro-showoff-coldopen"
        color: "black"
        implicitWidth: 1280
        implicitHeight: 720

        property var clock: ({})
        property var queued: null
        property real t0: 0
        property var cards: JSON.parse(Quickshell.env("FILM_CARDS"))
        property string wanted: cards[0].name
        FileView {
            path: Quickshell.env("FILM_CLOCK")
            watchChanges: true
            onFileChanged: reload()
            onLoaded: {
                win.queued=JSON.parse(text())
            }
        }
        FileView {
            path: Quickshell.env("FILM_WANTED")
            watchChanges: true
            onFileChanged: reload()
            onLoaded: win.wanted=JSON.parse(text())
        }
        property real len: parseFloat(Quickshell.env("FILM_COLDOPEN_SECONDS") || "8")
        property real now: 0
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
        readonly property real lineW: 0.12 + .88 * ease(ramp(0.5, 2.0))
        readonly property real open: ease(ramp(2.0, 3.1))
        readonly property real burn: 1 - ramp(2.3, 3.9)              // the wordmark's overexposure, 1 -> 0
        readonly property real mark: ease(ramp(2.25, 2.9))

        FrameAnimation {
            running: true
            onTriggered: {
                if (win.queued?.start && Date.now() >= win.queued.start) {
                    win.clock = win.queued
                    win.queued = null
                    if (win.clock.music==="coldopen") win.t0=win.clock.start-win.clock.index*2000
                }
                win.now = win.t0 ? (Date.now() - win.t0) / 1000 : 0
            }
        }
        Item {
            visible: win.now<9.05 && (!win.clock.card || win.clock.music==="coldopen")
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
                opacity: (win.now < 2.0 ? .28+.72*win.ramp(0,.3) : 1 - 0.82 * win.ease(win.ramp(2.0, 3.2))) * (0.82 + 0.18 * win.flick(1))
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

        Repeater {
            model: win.cards
            Item {
                id: card
                required property var modelData
                anchors.fill: parent
                clip: true
                visible: win.wanted===modelData.name && (win.now>=9.05 || !!win.clock.card)
                readonly property var pal: modelData.palette
                readonly property real drift: visible && win.clock.card ? win.now : 0
                Rectangle { anchors.fill: parent; color: card.pal.bg }
                Image {
                    source: "file://" + card.modelData.wallpaper
                    sourceSize.width: win.width
                    width: win.width*1.06; height: win.height*1.06
                    x: -win.width*.03*(1+Math.sin(card.drift*.196))
                    y: -win.height*.03
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: false
                }
                Repeater {
                    model: 42
                    Text {
                        required property int index
                        readonly property real phase: (index*.618 + card.drift*(.045+.01*(index%6)))%1
                        x: ((index*131.7)%100)/100*win.width+Math.sin(phase*7+index)*24
                        y: phase*(win.height+110)-80
                        text: ({gamergirl:"✿",hellfire:"✦",hackerman:String.fromCharCode(0x30a1+index),
                                hyperborea:"∿",vaporwave:"〰",zalgo:"⌁",business:"·"})[card.modelData.name] || "○"
                        rotation: phase*180
                        font.pixelSize: win.s*(12+index%18)
                        color: card.pal.rainbow[index%card.pal.rainbow.length] || card.pal.accent
                        opacity: .66*Math.sin(Math.PI*phase)
                    }
                }
                Text {
                    x: parent.width*.06; y: parent.height*.77
                    text: card.modelData.title
                    font.family: Theme.fontDisplay; font.pixelSize: 58*win.s; font.bold: true
                    color: card.pal.fg; style: Text.Outline; styleColor: card.pal.bg
                }
                Row {
                    x: parent.width*.06; y: parent.height*.9; spacing: win.s*4
                    Repeater {
                        model: 24
                        Rectangle {
                            required property int index
                            width: 11*win.s; color: card.pal.accent
                            height: win.s*(3+35*(win.clock.levels?.[Math.max(0,Math.min(119,Math.floor((card.drift+win.t0/1000-win.clock.start/1000)*60)))]?.[index] || 0))
                        }
                    }
                }
            }
        }
        PowerRing { clock: win.clock }
    }
}
