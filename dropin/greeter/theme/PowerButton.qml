// Round icon button for the greeter's power row. Icons are drawn (no icon theme or font glyph needed).
import QtQuick

Rectangle {
    id: btn
    property string kind: "poweroff"   // poweroff | reboot | suspend
    signal activated()
    readonly property color ink: mouse.containsMouse ? root.fg : root.muted
    width: root.us * 0.042; height: width; radius: width / 2
    color: Qt.rgba(root.surface.r, root.surface.g, root.surface.b, mouse.containsMouse ? 0.95 : 0.72)
    border.color: mouse.containsMouse ? root.accent : Qt.rgba(root.muted.r, root.muted.g, root.muted.b, 0.35)
    Accessible.role: Accessible.Button
    Accessible.name: kind === "poweroff" ? "Power off" : kind === "reboot" ? "Restart" : "Sleep"
    Accessible.onPressAction: btn.activated()
    onInkChanged: icon.requestPaint()
    Canvas {
        id: icon
        anchors.fill: parent; anchors.margins: parent.width * 0.28
        onPaint: {
            var c = getContext("2d"), w = width, h = height, cx = w / 2, cy = h / 2, r = w * 0.42
            c.reset(); c.strokeStyle = btn.ink; c.fillStyle = btn.ink; c.lineWidth = Math.max(1.5, w * 0.1); c.lineCap = "round"
            if (btn.kind === "poweroff") {
                c.beginPath(); c.arc(cx, cy + h * 0.04, r, -Math.PI / 2 + 0.75, -Math.PI / 2 - 0.75 + Math.PI * 2, false); c.stroke()
                c.beginPath(); c.moveTo(cx, cy - r - h * 0.04); c.lineTo(cx, cy - h * 0.02); c.stroke()
            } else if (btn.kind === "reboot") {
                c.beginPath(); c.arc(cx, cy, r, -Math.PI / 2 + 0.5, -Math.PI / 2 + Math.PI * 1.75, false); c.stroke()
                var ax = cx + r * Math.cos(-Math.PI / 2 + 0.5), ay = cy + r * Math.sin(-Math.PI / 2 + 0.5)
                c.beginPath(); c.moveTo(ax + w * 0.02, ay - h * 0.2); c.lineTo(ax - w * 0.02, ay + h * 0.02); c.lineTo(ax + w * 0.2, ay + h * 0.02); c.stroke()
            } else {
                c.beginPath(); c.arc(cx, cy, r, 0.9, Math.PI * 2 - 0.9 + 0.0, false)
                c.arc(cx + r * 0.55, cy - r * 0.35, r * 0.78, Math.PI * 2 - 1.2, 1.55, true); c.closePath(); c.fill()
            }
        }
    }
    MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: btn.activated() }
}
