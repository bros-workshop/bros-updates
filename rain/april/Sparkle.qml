import QtQuick
import QtQuick.Shapes

// Four points and a small one beside it. Everything with this on it is now with AI.
Item {
    id: s
    property bool plain: false
    Shape {
        width: 24; height: 24; scale: s.width / 24; transformOrigin: Item.TopLeft; preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 0; strokeColor: "transparent"; fillColor: s.plain ? "white" : "#7a4dff"
            startX: 10; startY: 3
            PathQuad { x: 19; y: 13; controlX: 11.5; controlY: 11.5 }
            PathQuad { x: 10; y: 23; controlX: 11.5; controlY: 14.5 }
            PathQuad { x: 1; y: 13; controlX: 8.5; controlY: 14.5 }
            PathQuad { x: 10; y: 3; controlX: 8.5; controlY: 11.5 }
        }
        ShapePath {
            strokeWidth: 0; strokeColor: "transparent"; fillColor: s.plain ? "white" : "#ff5ec8"
            startX: 19; startY: 0
            PathQuad { x: 23; y: 5; controlX: 19.6; controlY: 4.4 }
            PathQuad { x: 19; y: 10; controlX: 19.6; controlY: 5.6 }
            PathQuad { x: 15; y: 5; controlX: 18.4; controlY: 5.6 }
            PathQuad { x: 19; y: 0; controlX: 18.4; controlY: 4.4 }
        }
    }
    SequentialAnimation on opacity {
        running: !show.calm; loops: Animation.Infinite
        NumberAnimation { to: .55; duration: 700; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutSine }
    }
}
