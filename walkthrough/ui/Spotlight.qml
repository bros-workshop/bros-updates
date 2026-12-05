import QtQuick
import qs

// Darkens the screen around the one thing being explained (a feathered hole), with a cinematic corner vignette.
// `strength` 0 = nothing; the hole and the darkness glide between beats.
ShaderEffect {
    id: s
    property rect hole: Qt.rect(0, 0, 0, 0)
    property real strength: 0
    property real corner: 0
    property real feather: 90
    property real radius: 18
    property color tint: Theme.bg
    readonly property vector4d focusRect: Qt.vector4d(hx, hy, hw, hh)
    readonly property size res: Qt.size(width, height)
    property real hx: hole.x
    property real hy: hole.y
    property real hw: hole.width
    property real hh: hole.height
    Behavior on hx { enabled: !Theme.less; NumberAnimation { duration: 520; easing.type: Easing.InOutCubic } }
    Behavior on hy { enabled: !Theme.less; NumberAnimation { duration: 520; easing.type: Easing.InOutCubic } }
    Behavior on hw { enabled: !Theme.less; NumberAnimation { duration: 520; easing.type: Easing.InOutCubic } }
    Behavior on hh { enabled: !Theme.less; NumberAnimation { duration: 520; easing.type: Easing.InOutCubic } }
    Behavior on strength { NumberAnimation { duration: Theme.less ? 300 : 700; easing.type: Easing.InOutQuad } }
    Behavior on corner { NumberAnimation { duration: Theme.less ? 300 : 900; easing.type: Easing.InOutQuad } }
    fragmentShader: Qt.resolvedUrl("shaders/spotlight.frag.qsb")
}
