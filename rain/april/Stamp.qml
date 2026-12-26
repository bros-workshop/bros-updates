import QtQuick

// A rubber stamp. It lands.
Item {
    id: s
    property string words: ""
    property color hue: "#ff2d78"
    property real size: 16
    property real tilt: -8
    property bool on: true
    width: box.width; height: box.height; rotation: tilt; visible: on
    onOnChanged: if (on && !show.calm) land.restart()
    Rectangle {
        id: box
        width: t.width + 22; height: t.height + 12; radius: 5; color: s.hue; border.color: "white"; border.width: 3
        Text { id: t; anchors.centerIn: parent; text: s.words; color: "white"; font.family: show.face; font.pixelSize: s.size; font.weight: Font.Black; font.letterSpacing: .4 }
    }
    ParallelAnimation {
        id: land
        NumberAnimation { target: s; property: "scale"; from: 2.6; to: 1; duration: 170; easing.type: Easing.InQuad }
        NumberAnimation { target: s; property: "opacity"; from: 0; to: 1; duration: 110 }
    }
}
