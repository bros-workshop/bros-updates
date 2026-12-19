import QtQuick
import QtQuick.Controls
import qs

// The strand is a handle, never a synthetic reading. It stays still during review.
AbstractButton {
    id: handle
    required property bool folded
    property bool reviewing: false
    Accessible.name: (folded ? Theme.w.expand : Theme.w.fold) || ""
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
    background: Rectangle {
        radius: height / 2
        color: Theme.alpha(Theme.ink, handle.hovered ? 0.045 : 0)
        border.color: handle.visualFocus ? Theme.ink : "transparent"
    }
    contentItem: Canvas {
        id: thread
        property color tint: handle.reviewing ? Theme.amber : Theme.accent
        property var colors: handle.reviewing ? [Theme.amber, "#ffe4b9", Theme.amber] : Theme.spectrum
        onColorsChanged: requestPaint()
        onTintChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const c = getContext("2d"), h = height / 2, w = width
            c.reset()
            const light = c.createRadialGradient(w/2, h, 0, w/2, h, w/2)
            light.addColorStop(0, Theme.alpha(tint, 0.22))
            light.addColorStop(1, Theme.alpha(tint, 0))
            c.save()
            c.translate(0, h * 0.8)
            c.scale(1, 0.2)
            c.fillStyle = light
            c.fillRect(0, -4*h, w, 10*h)
            c.restore()
            let prism = c.createLinearGradient(0, 0, w, 0)
            prism.addColorStop(0, Theme.alpha(colors[0], 0))
            for (let i = 0; i < colors.length; i++)
                prism.addColorStop(0.14 + i * 0.72 / Math.max(1, colors.length - 1), colors[i])
            prism.addColorStop(1, Theme.alpha(colors[colors.length-1], 0))
            c.beginPath()
            c.moveTo(0, h)
            c.bezierCurveTo(0.24*w,h, 0.30*w,h-1, 0.355*w,h+2)
            c.bezierCurveTo(0.426*w,h+7, 0.462*w,h-15, 0.492*w,h-12)
            c.bezierCurveTo(0.523*w,h-8, 0.467*w,h+12, 0.506*w,h+12)
            c.bezierCurveTo(0.549*w,h+12, 0.57*w,h-7, 0.655*w,h-2)
            c.bezierCurveTo(0.73*w,h+1, 0.80*w,h, w,h)
            c.lineCap = "round"
            c.strokeStyle = prism
            for (let i of [11, 7, 4, 2]) {
                c.lineWidth = i
                c.globalAlpha = i > 4 ? 0.085 : i > 2 ? 0.25 : 1
                c.stroke()
            }
            const core = c.createLinearGradient(0, 0, w, 0)
            core.addColorStop(0.05, "#00ffffff")
            core.addColorStop(0.5, "#ffffffff")
            core.addColorStop(0.95, "#00ffffff")
            c.strokeStyle = core
            c.lineWidth = 0.75
            c.stroke()
        }
    }
}
