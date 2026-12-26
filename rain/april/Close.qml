import QtQuick
import QtQuick.Shapes

// The X. It always works.
Item {
    id: x
    property color ink: "#6d6885"
    signal activated()
    width: 26; height: 26
    Rectangle { anchors.fill: parent; radius: 13; color: show.alpha(x.ink, area.containsMouse ? .25 : 0) }
    Shape {
        anchors.centerIn: parent; width: 12; height: 12; preferredRendererType: Shape.CurveRenderer
        ShapePath { strokeColor: x.ink; strokeWidth: 2; capStyle: ShapePath.RoundCap; fillColor: "transparent"; startX: 0; startY: 0; PathLine { x: 12; y: 12 } PathMove { x: 12; y: 0 } PathLine { x: 0; y: 12 } }
    }
    MouseArea { id: area; anchors.fill: parent; anchors.margins: -5; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onPressed: show.leaveField(); onClicked: x.activated() }
}
