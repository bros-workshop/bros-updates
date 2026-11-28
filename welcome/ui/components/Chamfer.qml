import QtQuick
import QtQuick.Shapes
import qs

// A chamfered shape (top-left and bottom-right corners cut at 45 degrees, Peace Out's geometry):
// smoked-glass fill, a neon edge (rainbow gradient or one color), an optional second hairline edge inside
// (the "double tron edge" of a selected puck).
Shape {
    id: s
    property real cut: Theme.chamfer
    property real cut2: cut                 // bottom-right cut
    property color fill: Theme.alpha(Theme.bg, 0.80)
    property bool rainbowEdge: true
    property color edge: Theme.accent
    property real edgeWidth: 1.5
    property real edgeOpacity: 1.0
    property bool doubleEdge: false
    property real inset: 6
    property real gradAngle: 0              // 0 = left->right
    preferredRendererType: Shape.CurveRenderer
    antialiasing: true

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
        strokeColor: s.doubleEdge ? Theme.alpha(s.rainbowEdge ? Theme.hot : s.edge, 0.45) : "transparent"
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
        GradientStop { position: 0.00; color: Theme.alpha(s.rainbowEdge ? Theme.rb(0) : s.edge, s.edgeOpacity) }
        GradientStop { position: 0.17; color: Theme.alpha(s.rainbowEdge ? Theme.rb(1) : s.edge, s.edgeOpacity) }
        GradientStop { position: 0.33; color: Theme.alpha(s.rainbowEdge ? Theme.rb(2) : s.edge, s.edgeOpacity) }
        GradientStop { position: 0.50; color: Theme.alpha(s.rainbowEdge ? Theme.rb(3) : s.edge, s.edgeOpacity) }
        GradientStop { position: 0.67; color: Theme.alpha(s.rainbowEdge ? Theme.rb(4) : s.edge, s.edgeOpacity) }
        GradientStop { position: 0.83; color: Theme.alpha(s.rainbowEdge ? Theme.rb(5) : s.edge, s.edgeOpacity) }
        GradientStop { position: 1.00; color: Theme.alpha(s.rainbowEdge ? Theme.rb(6) : s.edge, s.edgeOpacity) }
    }
}
