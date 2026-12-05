import QtQuick
import QtQuick.Shapes
import qs

// A chamfered shape (top-left and bottom-right corners cut at 45 degrees, Peace Out's geometry): a fill, a neon edge
// (the deck's rainbow or one color) and an optional hairline second edge inside it (the "double tron edge").
Shape {
    id: s
    property real cut: Theme.chamfer
    property real cut2: cut
    property color fill: Theme.alpha(Theme.bg, 0.82)
    property bool rainbowEdge: true
    property color edge: Theme.accent
    property real edgeWidth: 1.5
    property real edgeOpacity: 1.0
    property bool doubleEdge: false
    property color innerEdge: Theme.alpha(Theme.hot, 0.28)
    property real inset: 6
    preferredRendererType: Shape.CurveRenderer
    antialiasing: true

    function c(i) { return Theme.alpha(s.rainbowEdge ? Theme.rb(i) : s.edge, s.edgeOpacity) }

    ShapePath {
        strokeWidth: s.edgeWidth
        strokeColor: "transparent"
        strokeGradient: grad
        fillColor: s.fill
        joinStyle: ShapePath.MiterJoin
        startX: s.cut; startY: 0
        PathLine { x: s.width; y: 0 }
        PathLine { x: s.width; y: s.height - s.cut2 }
        PathLine { x: s.width - s.cut2; y: s.height }
        PathLine { x: 0; y: s.height }
        PathLine { x: 0; y: s.cut }
        PathLine { x: s.cut; y: 0 }
    }
    ShapePath {
        strokeWidth: s.doubleEdge ? 1 : 0
        strokeColor: s.doubleEdge ? s.innerEdge : "transparent"
        fillColor: "transparent"
        joinStyle: ShapePath.MiterJoin
        startX: s.cut + s.inset * 0.6; startY: s.inset
        PathLine { x: s.width - s.inset; y: s.inset }
        PathLine { x: s.width - s.inset; y: s.height - s.cut2 - s.inset * 0.4 }
        PathLine { x: s.width - s.cut2 - s.inset * 0.4; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.cut + s.inset * 0.6 }
        PathLine { x: s.cut + s.inset * 0.6; y: s.inset }
    }
    LinearGradient {
        id: grad
        x1: 0; y1: 0
        x2: s.width; y2: s.height * 0.35
        GradientStop { position: 0.00; color: s.c(0) }
        GradientStop { position: 0.17; color: s.c(1) }
        GradientStop { position: 0.33; color: s.c(2) }
        GradientStop { position: 0.50; color: s.c(3) }
        GradientStop { position: 0.67; color: s.c(4) }
        GradientStop { position: 0.83; color: s.c(5) }
        GradientStop { position: 1.00; color: s.c(6) }
    }
}
