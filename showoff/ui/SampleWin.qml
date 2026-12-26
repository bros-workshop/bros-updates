import QtQuick
import Quickshell
import qs

// A sample window: a real toplevel on the stage, so the deck's borders, glass, glow and Drip's effects apply to it.
// Its title names its Drip effects (stage per_app rules match "bro-showoff-<kind>-<open>-<close>").
FloatingWindow {
    id: w
    property string kind: "term"            // term | tunes | pics
    property string openFx: "none"
    property string closeFx: "burn"
    property var deck: ({})
    // The film drives the bars from its score's spectrum (showoff/film/score.py): one level per column, 0..1,
    // for the frame on screen. Empty = the procedural wave below.
    property var specLevels: []
    property var specPeaks: []
    property int specCols: 16
    property int specRows: 8
    property string track: ""               // the player's track title (the film names it after the deck's mix)
    property bool glitchMix: false
    property int mixTick: 0
    property var message: null
    property string termHtml: ""            // the terminal's page as rich text: real sentences and their captured output
    title: "bro-showoff-" + kind + "-" + openFx + "-" + closeFx
    color: "transparent"
    implicitWidth: 720
    implicitHeight: 480
    Behavior on color { ColorAnimation { duration: 700 } }

    Rectangle {
        anchors.fill: parent
        color: Theme.alpha(Theme.surface, w.termHtml ? .27 : w.specLevels.length ? .67 : 1)
        Behavior on color { ColorAnimation { duration: 700 } }

        Rectangle {
            anchors.fill: parent
            visible: !!w.termHtml
            gradient: Gradient {
                GradientStop { position: 0; color: Theme.alpha(Theme.bg, .88) }
                GradientStop { position: .40; color: Theme.alpha(Theme.bg, .59) }
                GradientStop { position: .68; color: "transparent" }
            }
        }

        // Bring back the skate crew thread for the five-second board pass.
        Loader {
            anchors.fill: parent
            active: !!w.message
            sourceComponent: Item {
                Column {
                    x: 30; y: 30
                    spacing: 29     // Little Bro plays on the top of the message
                    Text {
                        text: w.message?.[0] ?? ""
                        font.family: Theme.fontUi
                        font.pixelSize: 34; font.bold: true
                        color: Theme.fg
                    }
                    Rectangle {
                        width: bubble.width + 36; height: bubble.height + 24
                        color: Theme.alpha(Theme.accent, .23)
                        radius: 18
                        Text {
                            id: bubble
                            anchors.centerIn: parent
                            text: w.message?.[1] ?? ""
                            font.family: Theme.fontUi
                            font.pixelSize: 25
                            color: Theme.fg
                        }
                    }
                }
                Rectangle {
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 22 }
                    height: 52; radius: 26
                    color: Theme.alpha(Theme.bg, .76)
                    border.color: Theme.accent
                    Text {
                        x: 24; anchors.verticalCenter: parent.verticalCenter
                        text: "Message"
                        font.family: Theme.fontUi; font.pixelSize: 19
                        color: Theme.label
                    }
                }
            }
        }

        // ---------------------------------------------------------------- term: the bro sentences in deck colors
        Text {
            visible: w.kind === "term" && !w.message && w.termHtml !== ""
            anchors.fill: parent
            anchors.margins: 18
            clip: true
            textFormat: Text.RichText
            text: w.termHtml
            color: Theme.fg
            font.family: Theme.fontMono
            font.pixelSize: 17
        }
        Column {
            visible: w.kind === "term" && w.termHtml === ""
            anchors.fill: parent
            anchors.margins: Math.max(18, parent.width * 0.035)
            spacing: Math.max(6, parent.height * 0.018)
            Row {
                spacing: 8
                Repeater { model: 3; Rectangle { width: 10; height: 10; rotation: 45; color: Theme.rb(index * 2) } }
                Text { text: "   bro@BrOS"; color: Theme.label; font.family: Theme.fontHud; font.pixelSize: 13; font.letterSpacing: 2 }
            }
            Repeater {
                model: [["~ $ ", "bro ride the " + (w.deck.name || "golden-era") + " deck"],
                        ["", "  riding " + (w.deck.title || "Golden Era") + " · borders, glass, fire, cube, lock"],
                        ["~ $ ", "bro close windows with scatter"],
                        ["~ $ ", "bro spin the cube"],
                        ["~ $ ", "bro what can i say"],
                        ["", "  bro make wallpapers infinite   bro chill   bro send it"]]
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    textFormat: Text.StyledText
                    font.family: Theme.fontMono
                    font.pixelSize: Math.max(13, w.height * 0.036)
                    color: modelData[0] ? Theme.fg : Theme.label
                    text: (modelData[0] ? "<font color='" + Theme.rb(index + 1) + "'>" + modelData[0] + "</font>" : "") + modelData[1]
                }
            }
            Rectangle {
                width: Math.max(9, w.height * 0.02); height: width * 2
                color: Theme.accent
                opacity: Theme.less ? 0.9 : blink.on ? 0.95 : 0.15
                Timer { id: blink; property bool on: true; interval: 530; repeat: true; running: w.kind === "term" && !Theme.less; onTriggered: on = !on }
            }
        }

        // ---------------------------------------------------------------- tunes: now playing with an LED spectrum
        Item {
            id: tunes
            visible: w.kind === "tunes"
            anchors.fill: parent
            anchors.margins: Math.max(18, parent.width * 0.04)
            readonly property bool wide: w.specLevels.length > 0      // scored: the bars get the lower half, full width
            Image {
                id: art
                width: tunes.wide ? Math.min(parent.height * 0.34, parent.width * 0.30) : Math.min(parent.height * 0.62, parent.width * 0.42); height: width
                source: Theme.url(w.deck.wallpaper || "")
                fillMode: Image.PreserveAspectCrop
                sourceSize.width: 512
                asynchronous: true
                Rectangle { anchors.fill: parent; color: "transparent"; border.width: 2; border.color: Theme.accent }
            }
            Column {
                anchors.left: art.right; anchors.leftMargin: parent.width * 0.05
                anchors.right: parent.right; anchors.top: art.top
                spacing: 6
                Text { text: "NOW PLAYING"; color: Theme.accent; font.family: Theme.fontHud; font.pixelSize: 13; font.letterSpacing: 3 }
                // "Golden Era (Original Mix)": the deck's name, and its mix on a line of its own
                readonly property int cutAt: w.track.indexOf(" (")
                Text { width: parent.width; elide: Text.ElideRight
                       text: w.track ? (parent.cutAt > 0 ? w.track.slice(0, parent.cutAt) : w.track) : (w.deck.title || "Golden Era") + " (night mix)"
                       color: Theme.fg; font.family: Theme.fontUi; font.weight: Font.Bold; font.pixelSize: Math.max(18, w.height * 0.05) }
                Text {
                    id: mix
                    visible: w.track !== "" && parent.cutAt > 0
                    width: parent.width
                    elide: Text.ElideRight
                    text: w.track.slice(parent.cutAt + 1)
                    color: w.glitchMix ? "transparent" : Theme.mix(Theme.accent, Theme.fg, 0.45)
                    font.family: Theme.fontUi
                    font.weight: Font.DemiBold
                    font.pixelSize: Math.max(14, w.height * 0.036)

                    // Keep one plain, accessible label. Only the Zalgo player loads the sliced ink.
                    Loader {
                        active: w.glitchMix
                        anchors.fill: parent
                        sourceComponent: ZalgoMix {
                            label: mix
                            tick: Theme.less ? 11 : w.mixTick
                        }
                    }
                }
                Text { text: "BrOS radio"; color: Theme.label; font.family: Theme.fontUi; font.pixelSize: Math.max(13, w.height * 0.032) }
            }
            Row {
                id: spec
                x: tunes.wide ? 0 : art.width + parent.width * 0.05
                width: parent.width - x
                height: tunes.wide ? parent.height - art.height - parent.height * 0.06 : art.height * 0.42
                y: tunes.wide ? parent.height - height : art.height - height
                spacing: 4
                property real phase: 0
                NumberAnimation on phase { from: 0; to: 6.283; duration: 2400; loops: Animation.Infinite; running: w.kind === "tunes" && !Theme.less && w.specLevels.length === 0 }
                Repeater {
                    model: w.specCols
                    Column {
                        id: bar
                        width: (spec.width - (w.specCols - 1) * 4) / w.specCols
                        anchors.bottom: parent.bottom
                        spacing: 2
                        // the deck's rainbow runs left to right across the columns
                        readonly property real along: w.specCols > 1 ? index / (w.specCols - 1) * (Theme.rainbow.length - 1) : 0
                        readonly property color tint: Theme.mix(Theme.rb(Math.floor(along)), Theme.rb(Math.min(Theme.rainbow.length - 1, Math.floor(along) + 1)), along - Math.floor(along))
                        readonly property bool scored: w.specLevels.length > index
                        readonly property real lvl: scored ? w.specLevels[index]
                            : Theme.less ? 0.35 + 0.3 * Math.sin(index * 0.9)
                            : 0.5 + 0.45 * Math.sin(spec.phase * (1 + index % 3) + index * 0.8) * Math.cos(spec.phase * 0.5 + index * 0.3)
                        readonly property int cap: scored && w.specPeaks.length > index ? Math.min(w.specRows - 1, Math.floor(w.specPeaks[index] * w.specRows)) : -1
                        Repeater {
                            model: w.specRows
                            Rectangle {
                                readonly property int row: w.specRows - 1 - index          // 0 = the bottom LED
                                width: bar.width; height: (spec.height - (w.specRows - 1) * 2) / w.specRows
                                color: row === bar.cap && row / w.specRows >= bar.lvl ? Theme.hot : bar.tint
                                opacity: row / w.specRows < bar.lvl ? 0.95 : row === bar.cap ? 0.8 : 0.10
                            }
                        }
                    }
                }
            }
        }

        // ---------------------------------------------------------------- pics: the deck's wallpaper, framed
        Item {
            visible: w.kind === "pics"
            anchors.fill: parent
            Image {
                anchors.fill: parent
                source: Theme.url((w.deck.walls && w.deck.walls.length > 1 ? w.deck.walls[1] : w.deck.wallpaper) || "")
                fillMode: Image.PreserveAspectCrop
                sourceSize.width: 1280
                asynchronous: true
            }
            Rectangle {
                anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                height: 44
                gradient: Gradient {
                    GradientStop { position: 0; color: "transparent" }
                    GradientStop { position: 1; color: Theme.alpha(Theme.bg, 0.85) }
                }
                Text { anchors.left: parent.left; anchors.leftMargin: 16; anchors.verticalCenter: parent.verticalCenter
                       text: (w.deck.title || "") + "  ·  wallpaper 2 of 3"; color: Theme.fg; font.family: Theme.fontHud; font.pixelSize: 14; font.letterSpacing: 1.5 }
            }
        }
    }
}
