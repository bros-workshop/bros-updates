import QtQuick
import "words.js" as W

// A pop-up somebody bought. It says one thing. The bottom left is where Little Bro stands.
Card {
    id: card
    property int order: 0
    counts: false; stays: true
    look: .7; wants: 330; spot: [[.14, .5], [.87, .42], [.88, .84]][order % 3]
    title: W.quick[name][0]; buttons: [[W.quick[name][1], "no"]]
    tint: show.loud[(order + 1) % show.loud.length]
    Rectangle {
        // It has a sponsor too, and so does that one.
        visible: card.name === "smaller-pop-up"; width: visible ? 210 : 0; height: visible ? 74 : 0; x: parent.width - width; radius: 4; color: "#fff"; border.color: card.tint; border.width: 2
        Text { x: 9; y: 7; width: parent.width - 18; wrapMode: Text.WordWrap; text: W.smaller; color: card.ink; font.family: show.face; font.pixelSize: 11; font.weight: Font.DemiBold }
        Rectangle {
            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6; width: 62; height: 24; radius: 2; color: "#fff8d0"; border.color: card.tint
            Column { x: 5; y: 5; spacing: 2; Repeater { model: [46, 50, 31]; Rectangle { required property int modelData; width: modelData; height: 1.6; color: "#6d6885" } } }
            Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3; width: 12; height: 5; color: card.tint }
        }
    }
    Component.onCompleted: ++show.shown
}
