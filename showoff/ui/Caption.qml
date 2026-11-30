import QtQuick
import qs

// The lower third: kicker (which part of BrOS), a title, one plain line, and the real command that does it.
// Chamfered smoked glass with the deck's rainbow edge; subtle scanlines on the emissive kicker (house style 3).
Item {
    id: c
    property var card: ({})
    property var shown: ({})
    property real slide: 0              // 0 in place, 1 off to the left
    property real scale0: 1.0
    // type follows the stage's height (720p and 4K stages keep the same proportions)
    readonly property real k: Math.max(0.68, Math.min(1.25, (parent ? parent.height : 1000) / 1000))
    width: Math.min(parent.width * 0.46, 860 * k)
    height: body.implicitHeight + 56 * k
    opacity: 1 - slide
    transform: Translate { x: -48 * c.slide }

    function show(next) {
        if (!next || !next.title) { out.restart(); return; }
        pending = next;
        if (!shown.title) { shown = next; slideIn.restart(); return; }
        swap.restart();
    }
    property var pending: ({})

    SequentialAnimation {
        id: swap
        NumberAnimation { target: c; property: "slide"; to: 1; duration: Theme.less ? 260 : 160; easing.type: Easing.InCubic }
        ScriptAction { script: c.shown = c.pending }
        ScriptAction { script: slideIn.restart() }
    }
    SpringAnimation { id: slideIn; target: c; property: "slide"; from: 1; to: 0; spring: Theme.spring; damping: Theme.damping; epsilon: 0.002 }
    NumberAnimation { id: out; target: c; property: "slide"; to: 1; duration: Theme.fade }

    Chamfer { anchors.fill: parent; fill: Theme.alpha(Theme.bg, 0.80) }

    Column {
        id: body
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.margins: 30 * c.k; anchors.topMargin: 26 * c.k
        spacing: 8 * c.k
        Item {
            width: kick.implicitWidth; height: kick.implicitHeight
            Text {
                id: kick
                text: (c.shown.kicker || "").toUpperCase()
                color: Theme.accent
                font.family: Theme.fontHud; font.pixelSize: Math.round(15 * c.k); font.letterSpacing: 5 * c.k
            }
            Image { anchors.fill: kick; source: Theme.scanlines; fillMode: Image.Tile; opacity: 0.28; smooth: false }
        }
        Text {
            width: parent.width
            text: c.shown.title || ""
            color: Theme.hot
            font.family: Theme.fontDisplay; font.pixelSize: Math.round(Math.min(40 * c.k, c.width * 0.052))
            wrapMode: Text.WordWrap
            style: Text.Outline; styleColor: Theme.alpha(Theme.accent, 0.35)
        }
        Text {
            width: parent.width
            text: c.shown.line || ""
            visible: text.length > 0
            color: Theme.alpha(Theme.fg, 0.92)
            font.family: Theme.fontUi; font.pixelSize: Math.round(18 * c.k)
            lineHeight: 1.22
            wrapMode: Text.WordWrap
        }
        Item { width: 1; height: 4 }
        Row {
            visible: (c.shown.say || "").length > 0
            spacing: 10
            Rectangle { width: 8; height: 8; rotation: 45; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
            Text {
                text: c.shown.say || ""
                color: Theme.mix(Theme.accent, Theme.hot, 0.45)
                font.family: Theme.fontMono; font.pixelSize: Math.round(17 * c.k)
            }
        }
    }
}
