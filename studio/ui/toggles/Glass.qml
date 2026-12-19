import QtQuick

// A cut corner and lit upper edge. Scanlines stay on the illustration, clear of text.
Canvas {
    id: pane
    property color accent: "#64efe3"
    property color solid: "transparent"
    onSolidChanged: requestPaint()
    property bool lit: false
    property bool focused: false
    property bool large: false
    property bool checked: false
    onAccentChanged: requestPaint()
    onLitChanged: requestPaint()
    onFocusedChanged: requestPaint()
    onLargeChanged: requestPaint()
    onCheckedChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        const c = getContext("2d"), w = width, h = height
        c.reset()
        if (w < 4 || h < 4) return
        function shell(t, k) {
            c.beginPath()
            c.moveTo(t + k, t); c.lineTo(w - t - k * 0.45, t)
            c.lineTo(w - t, t + k * 0.45); c.lineTo(w - t, h - t - k)
            c.lineTo(w - t - k, h - t); c.lineTo(t + k * 0.45, h - t)
            c.lineTo(t, h - t - k * 0.45); c.lineTo(t, t + k); c.closePath()
        }
        const k = Math.min(large ? 19 : 10, h / 4, w / 6)
        shell(2, k)
        const wash = c.createLinearGradient(0, 0, w * 0.45, h)
        wash.addColorStop(0, "#19283e"); wash.addColorStop(1, "#0e1626")
        c.fillStyle = solid.a > 0 ? solid : wash; c.fill()
        c.save(); c.clip()
        const glow = c.createRadialGradient(w * 0.13, 0, 0, w * 0.13, 0, Math.max(w * .88, h))
        glow.addColorStop(0, Qt.alpha(accent, lit ? .26 : (large || checked) ? .15 : .08))
        glow.addColorStop(1, Qt.alpha(accent, 0))
        c.fillStyle = glow; c.fillRect(0, 0, w, h)
        if (large) {
            c.beginPath(); c.moveTo(w * .92, 0); c.lineTo(w, 0)
            c.lineTo(w, h * .87); c.lineTo(w * .55, h); c.closePath()
            c.fillStyle = Qt.alpha(accent, .027); c.fill()
        }
        c.restore()
        shell(2, k)
        const rim = c.createLinearGradient(0, 0, w, h)
        rim.addColorStop(0, Qt.alpha(accent, lit || checked ? 1 : .68))
        rim.addColorStop(.5, Qt.alpha(accent, lit || checked ? .72 : .12))
        rim.addColorStop(1, Qt.alpha(accent, lit || checked ? .96 : .38))
        c.strokeStyle = rim; c.lineWidth = checked ? 2 : 1; c.stroke()
        if (focused) {
            shell(1.5, k); c.strokeStyle = "#f7fbff"; c.lineWidth = 2.5; c.stroke()
        }
    }
}
