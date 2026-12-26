import QtQuick
import "words.js" as W

// An ad that hangs under the bar. Leave it alone and it has another.
Item {
    id: strip
    property string name: "banner"
    property real born: 0
    property bool answered: false
    property bool leaving: false
    property real age: 0
    readonly property var solids: [first, second].filter(s => s.visible)
    width: Math.min(820, show.width - 60); x: (show.width - width) / 2; y: show.barHeight + 4
    Component.onCompleted: { ++show.shown; show.ads = Qt.binding(() => (first.visible ? 1 : 0) + (second.visible ? 1 : 0)) }
    Component.onDestruction: show.ads = 0
    Connections { target: show; function onBeat(dt) { if (first.visible) strip.age += dt; if (strip.age >= 10 && !second.met && first.visible) second.arrive() } }
    component Ad: Rectangle {
        id: ad
        property string body: ""
        property string told: ""
        property bool met: false
        property string badge: ""
        function arrive() { met = visible = true; strip.answered = strip.answered || this === second; if (show.calm) { slide = 1 } else drop.start() }
        property real slide: 0
        visible: false; width: parent.width; height: lines.height + 20; radius: 4; clip: true
        opacity: slide; transform: Translate { y: -(1 - ad.slide) * (ad.height + 10) }
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#fff6c9" }
            GradientStop { position: 1; color: "#ffd9ea" }
        }
        border.width: 2; border.color: "#d9a400"
        NumberAnimation { id: drop; target: ad; property: "slide"; to: 1; duration: 420; easing.type: Easing.OutBack }
        MouseArea { anchors.fill: parent; onPressed: { show.touch(); show.leaveField() } }
        Rectangle {
            id: tag; x: 10; anchors.verticalCenter: parent.verticalCenter; width: small.width + 12; height: 18; color: "transparent"; border.color: "#9c8a55"; radius: 3
            Text { id: small; anchors.centerIn: parent; text: W.banner.label; color: "#7b6c3e"; font.family: show.face; font.pixelSize: 9; font.letterSpacing: .8; font.weight: Font.DemiBold }
        }
        Column {
            id: lines
            x: tag.x + tag.width + 14; width: button.x - x - 12; anchors.verticalCenter: parent.verticalCenter; spacing: 2
            Text { width: parent.width; text: ad.body; wrapMode: Text.WordWrap; color: "#2a2140"; font.family: show.face; font.pixelSize: 15; font.weight: Font.DemiBold }
            Text { width: parent.width; text: W.banner.tiny; elide: Text.ElideRight; color: "#7b6f8d"; font.family: show.face; font.pixelSize: 10 }
        }
        Btn {
            id: button
            anchors.right: shut.left; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
            height: 32; implicitHeight: 32; size: 13; look: .6; lead: true; tint: "#ff2d78"; label: W.banner.button; told: ad.told
            onActivated: { show.touch(); if (ad.told) return; ad.told = W.truth.buy; strip.answered = true; bye.restart() }
        }
        Close { id: shut; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; onActivated: { show.touch(); ad.shut() } }
        Timer { id: bye; interval: 500 / show.speed; onTriggered: ad.shut() }
        function shut() { visible = false; strip.answered = true; if (!first.visible && !second.visible) strip.destroy() }
    }
    Ad { id: first; body: W.banner.body; Component.onCompleted: arrive() }
    Ad { id: second; body: W.banner.second; y: first.visible ? first.height + 6 : 0 }
}
