import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import qs

// Peace Out's beam: a glowing line from the coach card to the thing it means, with a pulse ring at the target.
Item {
    id: bm
    property point from: Qt.point(0, 0)
    property point to: Qt.point(100, 100)
    property color tint: Theme.accent
    property real pulseSize: 28
    property real reveal: 1
    anchors.fill: parent

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        layer.enabled: true
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: bm.tint; shadowBlur: 0.7; shadowOpacity: 0.9
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 22; autoPaddingEnabled: true }
        ShapePath {
            strokeWidth: 2
            strokeColor: Theme.alpha(bm.tint, 0.9)
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            startX: bm.from.x; startY: bm.from.y
            PathLine { x: bm.from.x + (bm.to.x - bm.from.x) * bm.reveal; y: bm.from.y + (bm.to.y - bm.from.y) * bm.reveal }
        }
        ShapePath {
            strokeWidth: 0.8
            strokeColor: Theme.alpha(Theme.hot, 0.9)
            fillColor: "transparent"
            startX: bm.from.x; startY: bm.from.y
            PathLine { x: bm.from.x + (bm.to.x - bm.from.x) * bm.reveal; y: bm.from.y + (bm.to.y - bm.from.y) * bm.reveal }
        }
    }
    Rectangle {
        id: pulse
        width: bm.pulseSize; height: width; radius: width / 2
        x: bm.to.x - radius; y: bm.to.y - radius
        color: "transparent"
        border.color: bm.tint
        border.width: 2
        opacity: bm.reveal > 0.98 ? 1 : 0
        SequentialAnimation on scale {
            running: bm.visible && !Theme.calm
            loops: Animation.Infinite
            NumberAnimation { from: 0.6; to: 1.6; duration: 1200; easing.type: Easing.OutCubic }
        }
        SequentialAnimation on opacity {
            running: bm.visible && !Theme.calm && bm.reveal > 0.98
            loops: Animation.Infinite
            NumberAnimation { from: 1; to: 0; duration: 1200 }
        }
    }
    Rectangle { width: 8; height: 8; radius: 4; x: bm.to.x - 4; y: bm.to.y - 4; color: Theme.hot; opacity: bm.reveal > 0.98 ? 1 : 0 }
    NumberAnimation on reveal { id: rv; from: 0; to: 1; duration: Theme.calm ? 0 : 420; easing.type: Easing.OutCubic; running: false }
    function replay() { rv.restart() }
    onVisibleChanged: if (visible) replay()
}
