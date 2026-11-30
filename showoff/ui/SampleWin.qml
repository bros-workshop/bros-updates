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
    title: "bro-showoff-" + kind + "-" + openFx + "-" + closeFx
    color: Theme.alpha(Theme.surface, 1.0)
    implicitWidth: 720
    implicitHeight: 480
    Behavior on color { ColorAnimation { duration: 700 } }

    Rectangle {
        anchors.fill: parent
        color: Theme.surface
        Behavior on color { ColorAnimation { duration: 700 } }

        // ---------------------------------------------------------------- term: the bro sentences in deck colors
        Column {
            visible: w.kind === "term"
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
            visible: w.kind === "tunes"
            anchors.fill: parent
            anchors.margins: Math.max(18, parent.width * 0.04)
            Image {
                id: art
                width: Math.min(parent.height * 0.62, parent.width * 0.42); height: width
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
                Text { width: parent.width; elide: Text.ElideRight; text: (w.deck.title || "Golden Era") + " (night mix)"
                       color: Theme.fg; font.family: Theme.fontUi; font.weight: Font.Bold; font.pixelSize: Math.max(18, w.height * 0.05) }
                Text { text: "BrOS radio"; color: Theme.label; font.family: Theme.fontUi; font.pixelSize: Math.max(13, w.height * 0.032) }
            }
            Row {
                id: spec
                anchors.left: art.right; anchors.leftMargin: parent.width * 0.05
                anchors.right: parent.right; anchors.bottom: art.bottom
                height: art.height * 0.42
                spacing: 3
                property real phase: 0
                NumberAnimation on phase { from: 0; to: 6.283; duration: 2400; loops: Animation.Infinite; running: w.kind === "tunes" && !Theme.less }
                Repeater {
                    model: 16
                    Column {
                        width: (spec.width - 15 * 3) / 16
                        anchors.bottom: parent.bottom
                        spacing: 2
                        readonly property real lvl: Theme.less ? 0.35 + 0.3 * Math.sin(index * 0.9)
                            : 0.5 + 0.45 * Math.sin(spec.phase * (1 + index % 3) + index * 0.8) * Math.cos(spec.phase * 0.5 + index * 0.3)
                        Repeater {
                            model: 8
                            Rectangle {
                                width: parent.width; height: (spec.height - 14) / 8
                                color: Theme.rb(Math.floor((7 - index) / 2))
                                opacity: (7 - index) / 8 < parent.lvl ? 0.95 : 0.10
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
