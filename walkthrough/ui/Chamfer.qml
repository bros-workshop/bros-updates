import QtQuick
import QtQuick.Shapes
import qs

// A chamfered smoked-glass body with a neon edge (Peace Out's geometry; the same shape as Show Off's and Welcome's).
// top-left and bottom-right corners cut at 45 degrees, rainbow edge from the deck, optional inner hairline.
Shape {
    id: s
    property real cut: Theme.chamfer
    property color fill: Theme.alpha(Theme.bg, 0.78)
    property real edgeWidth: 1.5
    property bool doubleEdge: true
    property real inset: 6
    preferredRendererType: Shape.CurveRenderer
    antialiasing: true

    ShapePath {
        strokeWidth: s.edgeWidth
        strokeColor: "transparent"
        strokeGradient: LinearGradient {
            x1: 0; y1: 0; x2: s.width; y2: s.height * 0.3
            GradientStop { position: 0.0; color: Theme.rb(0) }
            GradientStop { position: 0.25; color: Theme.rb(1) }
            GradientStop { position: 0.5; color: Theme.rb(2) }
            GradientStop { position: 0.75; color: Theme.rb(3) }
            GradientStop { position: 1.0; color: Theme.rb(4) }
        }
        fillColor: s.fill
        joinStyle: ShapePath.MiterJoin
        startX: s.cut; startY: 0
        PathLine { x: s.width; y: 0 }
        PathLine { x: s.width; y: s.height - s.cut }
        PathLine { x: s.width - s.cut; y: s.height }
        PathLine { x: 0; y: s.height }
        PathLine { x: 0; y: s.cut }
        PathLine { x: s.cut; y: 0 }
    }
    ShapePath {
        strokeWidth: s.doubleEdge ? 1 : 0
        strokeColor: s.doubleEdge ? Theme.alpha(Theme.hot, 0.22) : "transparent"
        fillColor: "transparent"
        joinStyle: ShapePath.MiterJoin
        startX: s.cut + s.inset * 0.6; startY: s.inset
        PathLine { x: s.width - s.inset; y: s.inset }
        PathLine { x: s.width - s.inset; y: s.height - s.cut - s.inset * 0.4 }
        PathLine { x: s.width - s.cut - s.inset * 0.4; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.cut + s.inset * 0.6 }
        PathLine { x: s.cut + s.inset * 0.6; y: s.inset }
    }
}
