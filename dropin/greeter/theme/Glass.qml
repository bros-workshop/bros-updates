// Chamfered smoked glass with a neon edge (the house panel: Peace Out, Bouncer's tags and nameplate).
// focused: the edge goes white-hot accent with a wide glow, so keyboard focus is always visible.
import QtQuick
import QtQuick.Shapes

Item {
    id: g
    property real cut: height * 0.3
    property color fill: Qt.rgba(0.02, 0.025, 0.04, 0.72)
    property color edge: "#38d9de"
    property real edgeWidth: 1.5
    property real glow: 0.0          // 0..1 resting glow of the edge
    property bool focused: false
    property color focusColor: edge
    readonly property real fw: focused ? edgeWidth * 1.8 : edgeWidth
    function pts(i) {
        var c = Math.min(cut, width / 2, height / 2), w = width, h = height
        return [[c, 0], [w - c, 0], [w, c], [w, h - c], [w - c, h], [c, h], [0, h - c], [0, c]][i]
    }
    component Outline: ShapePath {
        id: sp
        fillColor: "transparent"
        joinStyle: ShapePath.MiterJoin
        startX: g.pts(0)[0]; startY: g.pts(0)[1]
        PathLine { x: g.pts(1)[0]; y: g.pts(1)[1] }
        PathLine { x: g.pts(2)[0]; y: g.pts(2)[1] }
        PathLine { x: g.pts(3)[0]; y: g.pts(3)[1] }
        PathLine { x: g.pts(4)[0]; y: g.pts(4)[1] }
        PathLine { x: g.pts(5)[0]; y: g.pts(5)[1] }
        PathLine { x: g.pts(6)[0]; y: g.pts(6)[1] }
        PathLine { x: g.pts(7)[0]; y: g.pts(7)[1] }
        PathLine { x: g.pts(0)[0]; y: g.pts(0)[1] }
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        // wide and tight glow (the house neon edge), then the glass, then the line itself
        Outline { strokeColor: Qt.rgba(g.focused ? g.focusColor.r : g.edge.r, g.focused ? g.focusColor.g : g.edge.g, g.focused ? g.focusColor.b : g.edge.b, g.focused ? 0.22 : 0.10 * g.glow); strokeWidth: g.fw * 7 }
        Outline { strokeColor: Qt.rgba(g.focused ? g.focusColor.r : g.edge.r, g.focused ? g.focusColor.g : g.edge.g, g.focused ? g.focusColor.b : g.edge.b, g.focused ? 0.45 : 0.25 * g.glow); strokeWidth: g.fw * 3 }
        Outline { fillColor: g.fill; strokeColor: "transparent" }
        Outline { strokeColor: g.focused ? Qt.lighter(g.focusColor, 1.35) : g.edge; strokeWidth: g.fw }
    }
}
