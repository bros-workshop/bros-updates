import QtQuick
import qs

// A key name on a tiny chamfered cap ("Enter", "Esc"): the keyboard path, readable at a glance.
Item {
    id: k
    property string key: ""
    property color tint: Theme.label
    implicitWidth: name.implicitWidth + 12
    implicitHeight: 18
    Chamfer {
        anchors.fill: parent
        cut: 5
        rainbowEdge: false
        edge: k.tint
        edgeOpacity: 0.55
        edgeWidth: 1
        fill: Theme.alpha(k.tint, 0.10)
    }
    Text {
        id: name
        anchors.centerIn: parent
        text: k.key
        font.family: Theme.fontHud
        font.pixelSize: 11
        font.letterSpacing: 0.6
        color: k.tint
    }
}
