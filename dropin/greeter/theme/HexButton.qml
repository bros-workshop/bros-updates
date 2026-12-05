// Peace Out's tile for the greeter's power actions: a flat-top hex of smoked glass, a neon edge in the action's
// color, the glyph lit in it, a label under it. Keyboard: Tab to it, Enter or Space; any other key types into
// the password field.
import QtQuick
import QtQuick.Shapes

Item {
    id: btn
    property string kind: "poweroff"    // poweroff | reboot | suspend
    property string label: ""
    property color tint: "#ff4545"
    property real r: 30
    property bool showLabel: true
    signal activated()
    width: r * 2; height: r * 1.732
    activeFocusOnTab: true
    readonly property bool hot: activeFocus || mouse.containsMouse
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.onPressAction: btn.activated()
    Keys.onReturnPressed: btn.activated()
    Keys.onEnterPressed: btn.activated()
    Keys.onSpacePressed: btn.activated()
    Keys.onPressed: function (e) { root.typeThrough(e) }
    component Hex: ShapePath {
        fillColor: "transparent"
        joinStyle: ShapePath.MiterJoin
        startX: btn.width; startY: btn.height / 2
        PathLine { x: btn.width * 0.75; y: btn.height }
        PathLine { x: btn.width * 0.25; y: btn.height }
        PathLine { x: 0; y: btn.height / 2 }
        PathLine { x: btn.width * 0.25; y: 0 }
        PathLine { x: btn.width * 0.75; y: 0 }
        PathLine { x: btn.width; y: btn.height / 2 }
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        Hex { strokeColor: Qt.rgba(btn.tint.r, btn.tint.g, btn.tint.b, btn.hot ? 0.30 : 0.10); strokeWidth: btn.r * (btn.hot ? 0.30 : 0.18) }
        Hex { fillColor: Qt.rgba(0.02, 0.025, 0.04, btn.hot ? 0.86 : 0.70); strokeColor: "transparent" }
        Hex { strokeColor: btn.activeFocus ? Qt.lighter(btn.tint, 1.5) : Qt.rgba(btn.tint.r, btn.tint.g, btn.tint.b, btn.hot ? 1 : 0.75); strokeWidth: Math.max(1.5, btn.r * (btn.activeFocus ? 0.09 : 0.05)) }
    }
    Canvas {
        id: icon
        anchors.centerIn: parent
        width: btn.r * 0.9; height: width
        property color ink: btn.hot ? Qt.lighter(btn.tint, 1.6) : Qt.lighter(btn.tint, 1.25)
        onInkChanged: requestPaint()
        onPaint: {
            var c = getContext("2d"), w = width, h = height, cx = w / 2, cy = h / 2, r = w * 0.36
            c.reset(); c.strokeStyle = ink; c.fillStyle = ink; c.lineWidth = Math.max(1.5, w * 0.1); c.lineCap = "round"
            c.shadowColor = btn.tint; c.shadowBlur = w * 0.18
            if (btn.kind === "poweroff") {
                c.beginPath(); c.arc(cx, cy + h * 0.04, r, -Math.PI / 2 + 0.75, -Math.PI / 2 - 0.75 + Math.PI * 2, false); c.stroke()
                c.beginPath(); c.moveTo(cx, cy - r - h * 0.06); c.lineTo(cx, cy - h * 0.02); c.stroke()
            } else if (btn.kind === "reboot") {
                c.beginPath(); c.arc(cx, cy, r, -Math.PI / 2 + 0.5, -Math.PI / 2 + Math.PI * 1.75, false); c.stroke()
                var ax = cx + r * Math.cos(-Math.PI / 2 + 0.5), ay = cy + r * Math.sin(-Math.PI / 2 + 0.5)
                c.beginPath(); c.moveTo(ax + w * 0.02, ay - h * 0.2); c.lineTo(ax - w * 0.02, ay + h * 0.02); c.lineTo(ax + w * 0.2, ay + h * 0.02); c.stroke()
            } else {
                c.beginPath(); c.arc(cx, cy, r, 0.9, Math.PI * 2 - 0.9, false)
                c.arc(cx + r * 0.55, cy - r * 0.35, r * 0.78, Math.PI * 2 - 1.2, 1.55, true); c.closePath(); c.fill()
            }
        }
    }
    Text {
        visible: btn.showLabel
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.bottom; anchors.topMargin: btn.r * 0.22
        text: btn.label.toUpperCase()
        color: btn.hot ? root.fg : Qt.lighter(root.muted, 1.2)
        font.family: root.fontUi
        font.pixelSize: root.labelPx
        font.weight: Font.DemiBold
        font.letterSpacing: root.labelPx * 0.16
    }
    MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: btn.activated() }
}
