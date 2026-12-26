import QtQuick
import QtQuick.Shapes

// A round starburst with words on it.
Item {
    id: b
    property color hue: "#e0002e"
    property string words: ""
    property real size: 14
    property real tilt: 0
    Shape {
        anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 2; strokeColor: "white"; fillColor: b.hue
            PathPolyline { path: { const out = [], r = b.width / 2, n = 16; for (let i = 0; i <= n * 2; ++i) { const a = i * Math.PI / n, d = i % 2 ? r : r * .82; out.push(Qt.point(r + Math.cos(a) * d, r + Math.sin(a) * d)) } return out } }
        }
        RotationAnimator on rotation { running: !show.calm; from: 0; to: 360; duration: 24000; loops: Animation.Infinite }
    }
    Text { anchors.centerIn: parent; rotation: b.tilt; text: b.words; horizontalAlignment: Text.AlignHCenter; color: "white"; font.family: show.face; font.pixelSize: b.size; font.weight: Font.Black; lineHeight: .95 }
}
