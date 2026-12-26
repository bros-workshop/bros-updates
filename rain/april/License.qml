import QtQuick
import "words.js" as W

// The first one, and the one that has to be believed. The key writes itself, whatever is pressed.
Card {
    id: card
    name: "license"
    look: 0; wants: 560; spot: [.5, .42]; stays: true
    property bool again: false
    property int typed: 0
    property string line: ""
    property bool docked: false
    title: again ? W.license.later : W.license.title
    body: docked ? "" : W.license.body
    tiny: docked ? "" : W.license.tiny
    buttons: docked ? [] : [[W.license.activate, "try"], again ? [W.license.never, "no"] : [W.license.remind, "later"]]
    primary: 0
    onPressed: kind => {
        if (kind === "later") { answered = true; show.later(); leave() }
        else enter()
    }
    onIgnored: s => { if (s >= 12 && !docked && !typed) { docked = true; line = W.license.ignored } }
    onDockedChanged: if (docked) { wants = 470; spot = [0, 0]; answered = true }
    Behavior on x { enabled: !show.calm && card.docked; NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }

    function key() { if (typed < 20) { ++typed; line = ""; if (typed === 20) accept() } }
    function paste() { if (typed < 20) { typed = 20; accept() } }
    function back() { if (typed < 20 && typed > 0) --typed }
    function enter() { touch(); if (typed < 20) { line = typed ? W.license.partial : W.license.empty; if (!show.calm) shake.restart() } }
    function accept() { line = W.license.accepted; answered = true; last.restart() }
    Timer { id: last; interval: 1100 / show.speed; onTriggered: show.finish("key") }
    SequentialAnimation {
        id: shake
        NumberAnimation { target: boxes; property: "x"; to: 7; duration: 45 }
        NumberAnimation { target: boxes; property: "x"; to: -6; duration: 70 }
        NumberAnimation { target: boxes; property: "x"; to: 3; duration: 60 }
        NumberAnimation { target: boxes; property: "x"; to: 0; duration: 60 }
    }

    Column {
        width: parent.width; spacing: 9; topPadding: 4
        Item {
            id: boxes
            readonly property bool live: show.field === card
            readonly property real cell: Math.min(19, (parent.width - 142) / 20)
            width: parent.width; height: 46
            Row {
                spacing: 8
                Repeater {
                    model: 5
                    Row {
                        required property int index
                        readonly property int group: index
                        spacing: 8
                        Item {
                            width: 4 * boxes.cell + 12; height: 46
                            Edge {
                                anchors.fill: parent; cut: 8; edgeWidth: boxes.live && Math.floor(card.typed / 4) === parent.parent.group ? 1.8 : 1.1
                                hues: card.typed === 20 ? show.rainbow : [boxes.live ? show.pal.accent : show.pal.muted]; fill: show.alpha(show.pal.bg, .7)
                            }
                            Row {
                                anchors.centerIn: parent
                                Repeater {
                                    model: 4
                                    Text {
                                        required property int index
                                        readonly property int at: parent.parent.parent.group * 4 + index
                                        width: boxes.cell; horizontalAlignment: Text.AlignHCenter
                                        text: at < card.typed ? W.license.key[at] : "_"
                                        color: at < card.typed ? show.pal.fg : show.alpha(show.pal.muted, boxes.live && at === card.typed ? 1 : .55)
                                        font.family: show.mono; font.pixelSize: 18; font.weight: Font.Bold
                                    }
                                }
                            }
                        }
                        Text { visible: parent.group < 4; anchors.verticalCenter: parent.verticalCenter; text: "-"; width: 4; horizontalAlignment: Text.AlignHCenter; color: show.pal.muted; font.family: show.mono; font.pixelSize: 16 }
                    }
                }
            }
            MouseArea { anchors.fill: parent; cursorShape: Qt.IBeamCursor; onClicked: { card.touch(); if (card.typed < 20) show.enter(card) } }
        }
        Text {
            visible: text !== ""; width: parent.width; wrapMode: Text.WordWrap
            text: card.line; color: card.typed === 20 ? show.mix("#45da72", "#ffffff", .2) : show.pal.accent; font.family: show.face; font.pixelSize: 14
        }
    }
}
