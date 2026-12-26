import QtQuick

// The diamond on a phone that's here. It fills as things come in, and opens a little when something is about to drop.
Canvas {
    id: dial
    property color edge: "#5eeae8"
    property color side: "#bc90ff"
    property real share: 1
    property bool busy: false
    property int count: 0
    property real pull: 0
    property bool calm: false
    property real shownShare: share
    Behavior on shownShare { enabled: !dial.calm; NumberAnimation { duration: 240 } }
    readonly property var redraw: [edge, side, shownShare, busy, pull, width]
    onRedrawChanged: requestPaint()
    onAvailableChanged: if (available) requestPaint()
    onPaint: {
        const c = getContext("2d"), m = width / 2
        c.reset()
        if (width < 20) return
        const corner = (r, i) => [m + [0, r, 0, -r][i % 4], m + [-r, 0, r, 0][i % 4]]
        const ring = r => { c.beginPath(); for (let i = 0; i < 4; i++) c.lineTo(...corner(r, i)); c.closePath() }
        const light = c.createLinearGradient(0, 0, width, width)
        light.addColorStop(0, edge); light.addColorStop(1, side)
        const big = m * (.8 + pull * .16)
        ring(big); c.fillStyle = Qt.alpha(edge, .07 + pull * .1); c.fill()
        c.strokeStyle = Qt.alpha(edge, .25); c.lineWidth = 2; c.stroke()
        // The lit part of the rim, clockwise from the top.
        c.strokeStyle = light; c.lineWidth = 5; c.beginPath(); c.moveTo(...corner(big, 0))
        const run = Math.max(0, Math.min(1, shownShare)) * 4
        for (let i = 0; i < 4 && run > i; i++) {
            const a = corner(big, i), b = corner(big, i + 1), t = Math.min(1, run - i)
            c.lineTo(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        }
        c.stroke()
        c.lineWidth = 5; c.lineJoin = "miter"; c.beginPath()
        const s = m * .24
        if (busy || pull > .1) { c.moveTo(m, m - s); c.lineTo(m, m + s); c.moveTo(m - s * .8, m + s * .2); c.lineTo(m, m + s); c.lineTo(m + s * .8, m + s * .2) }
        else { c.moveTo(m - s, m); c.lineTo(m - s * .25, m + s * .7); c.lineTo(m + s * 1.05, m - s * .75) }
        c.stroke()
    }
}
