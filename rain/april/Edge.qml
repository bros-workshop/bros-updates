import QtQuick
import QtQuick.Shapes

// Pipe Up's chamfered glass: two corners cut at 45 degrees, the Deck's rainbow or one color along the edge.
Shape {
    id: s
    property real cut: 22
    property color fill: show.alpha(show.pal.bg, .82)
    property var hues: show.rainbow
    property real edgeWidth: 1.5
    property bool doubleEdge: false
    property real inset: 7
    property real shift: 0                      // how far the colors have run along, in sevenths
    preferredRendererType: Shape.CurveRenderer
    function hue(i) { return Qt.color(hues[Math.min(hues.length - 1, Math.floor(((i + Math.floor(shift)) % 7) * hues.length / 7))]) }
    ShapePath {
        strokeWidth: s.edgeWidth; strokeColor: "transparent"; strokeGradient: grad; fillColor: s.fill; joinStyle: ShapePath.MiterJoin
        startX: s.cut; startY: 0
        PathLine { x: s.width; y: 0 }
        PathLine { x: s.width; y: s.height - s.cut }
        PathLine { x: s.width - s.cut; y: s.height }
        PathLine { x: 0; y: s.height }
        PathLine { x: 0; y: s.cut }
        PathLine { x: s.cut; y: 0 }
    }
    ShapePath {
        strokeWidth: s.doubleEdge ? 1 : 0; strokeColor: s.doubleEdge ? Qt.rgba(1, 1, 1, .26) : "transparent"; fillColor: "transparent"; joinStyle: ShapePath.MiterJoin
        startX: s.cut + s.inset * .6; startY: s.inset
        PathLine { x: s.width - s.inset; y: s.inset }
        PathLine { x: s.width - s.inset; y: s.height - s.cut - s.inset * .4 }
        PathLine { x: s.width - s.cut - s.inset * .4; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.height - s.inset }
        PathLine { x: s.inset; y: s.cut + s.inset * .6 }
        PathLine { x: s.cut + s.inset * .6; y: s.inset }
    }
    LinearGradient {
        id: grad
        x1: 0; y1: 0; x2: s.width; y2: s.height * .35
        GradientStop { position: 0; color: s.hue(0) }
        GradientStop { position: .17; color: s.hue(1) }
        GradientStop { position: .33; color: s.hue(2) }
        GradientStop { position: .5; color: s.hue(3) }
        GradientStop { position: .67; color: s.hue(4) }
        GradientStop { position: .83; color: s.hue(5) }
        GradientStop { position: 1; color: s.hue(6) }
    }
}
