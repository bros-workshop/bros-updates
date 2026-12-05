import QtQuick
import QtQuick.Shapes
import qs
import "Glyphs.js" as G

// One neon line drawing: a wide soft stroke under a thin bright one.
Item {
    id: g
    property string name: "house"
    property color color: Theme.accent
    property real lit: 1.0          // 0 = dim (out of focus), 1 = full neon
    implicitWidth: 24; implicitHeight: 24

    Shape {
        width: 24; height: 24
        scale: g.width / 24
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.alpha(g.color, 0.22 * g.lit)
            strokeWidth: 3.6
            fillColor: "transparent"
            capStyle: ShapePath.SquareCap
            joinStyle: ShapePath.MiterJoin
            PathSvg { path: G.path(g.name) }
        }
        ShapePath {
            strokeColor: Theme.mix(g.color, Theme.hot, 0.25 * g.lit)
            strokeWidth: 1.4
            fillColor: "transparent"
            capStyle: ShapePath.SquareCap
            joinStyle: ShapePath.MiterJoin
            PathSvg { path: G.path(g.name) }
        }
    }
}
