import QtQuick

// One pane of BrOS glass behind a page's work: a clear bevel, light that goes in at the upper left and comes out in
// color at the lower right. The cut corners and the bevel keep their size however the pane stretches.
// It's drawn once and kept. When the page opens or `answer` changes, light runs through it once and it's still again.
Item {
    id: glass
    property color edge: "#5eeae8"
    property color side: "#bc90ff"
    property color body: "#0a1626"
    property bool beam: false
    property real rays: 1      // The light and diamonds that reach over the face. Less where words fill the lower right.
    property bool picture: false   // A square picture fills the pane: smaller cuts, and `clear` is its margin.
    property bool calm: true   // Reduced motion: always the still picture.
    // A pane that names some empty `room` hangs a neon shield there, unless it's too small for one.
    property rect room
    readonly property real sign: shape ? Math.min(176, room.width * .37, room.height * .37) : Math.min(182, room.width * .31, room.height * .27)
    // Another page's sign instead of the shield, and which of its tubes are lit, up to four of them (glass.frag has the list).
    property string shape: ""
    property var lamps: [1, 1, 1, 1]
    readonly property var shapes: ["backpack", "apps", "signal", "steps", "gauge", "bell", "plug", "battery", "wifi"]
    readonly property vector4d wanted: Qt.vector4d(lamps[0] ?? 1, lamps[1] ?? 1, lamps[2] ?? 1, lamps[3] ?? 1)
    property vector4d burning: wanted
    property vector4d before
    property real warm: 1
    // A tube that comes on warms up. It never blinks.
    onWantedChanged: {
        if (!ready || calm || plain || !visible) { burning = wanted; return }
        before = burning; warming.restart()
    }
    onWarmChanged: if (warming.running || warm === 1) burning = before.times(1 - warm).plus(wanted.times(warm))
    NumberAnimation { id: warming; target: glass; property: "warm"; from: 0; to: 1; duration: 420; easing.type: Easing.InOutQuad }
    property var answer
    property real run: 0
    property bool plain: GraphicsInfo.api === GraphicsInfo.Software
    readonly property real small: Math.min(width, height)
    readonly property real bevel: Math.max(3, Math.min(10, small * .046))
    readonly property vector2d cut: Qt.vector2d(picture ? bevel * 1.75 : Math.min(30, small * .14), Math.min(13, small * .065))
    readonly property real clear: Math.ceil(bevel * 1.6)
    // The page's two colors, opened a little past each end the way light spreads.
    readonly property var fan: {
        const from = edge.hslHue < 0 ? .5 : edge.hslHue, to = side.hslHue < 0 ? .75 : side.hslHue
        const past = (to - from + 1.5) % 1 < .5 ? -.1 : .1
        const hue = x => (x + 1) % 1
        return [Qt.hsla(hue(from - past), .85, .62, 1), Qt.hsla(from, Math.max(.6, edge.hslSaturation), .62, 1),
                Qt.hsla(to, Math.max(.6, side.hslSaturation), .68, 1), Qt.hsla(hue(to + past), .92, .66, 1)]
    }
    property bool ready: false   // An animation asked to start before its page is whole never does.
    function stir() { if (ready && !calm && !plain && visible && !light.running) light.start() }
    Component.onCompleted: { ready = true; stir() }
    onAnswerChanged: stir()
    onVisibleChanged: stir()
    onCalmChanged: calm ? light.complete() : stir()
    NumberAnimation { id: light; target: glass; property: "run"; from: 0; to: 1; duration: 1100; easing.type: Easing.InOutSine }
    ShaderEffect {
        readonly property real bleed: glass.small > 90 ? 10 : 5
        anchors.fill: parent
        anchors.margins: -bleed
        visible: !glass.plain
        readonly property color edge: glass.edge
        readonly property color side: glass.side
        readonly property color body: glass.body
        readonly property color fan0: glass.fan[0]
        readonly property color fan1: glass.fan[1]
        readonly property color fan2: glass.fan[2]
        readonly property color fan3: glass.fan[3]
        readonly property real bevel: glass.bevel
        readonly property vector2d cut: glass.cut
        readonly property vector2d size: Qt.vector2d(glass.width, glass.height)
        readonly property real lit: glass.beam ? 1 : .8
        readonly property real rays: glass.rays
        readonly property real run: glass.run
        readonly property vector3d neon: Qt.vector3d(glass.room.x + glass.room.width / 2, glass.room.y + glass.room.height / 2, glass.sign)
        vertexShader: Qt.resolvedUrl("glass.vert.qsb")
        readonly property real mark: glass.shapes.indexOf(glass.shape) + 1
        readonly property vector4d lamps: glass.burning
        fragmentShader: Qt.resolvedUrl(glass.shape && glass.sign >= 24 ? "sign.frag.qsb" : glass.shape || glass.sign < 70 ? "glass.frag.qsb" : "neon.frag.qsb")
        layer.enabled: true
    }
    // Without graphics acceleration Qt draws no shaders. The same pane, cut and lit the same way, in plain strokes.
    Loader {
        anchors.fill: parent
        active: glass.plain
        sourceComponent: Canvas {
            readonly property var redraw: [glass.edge, glass.side, glass.body, glass.beam, width, height]
            onRedrawChanged: requestPaint()
            onPaint: {
                const c = getContext("2d"), w = width, h = height, b = glass.bevel
                c.reset()
                if (glass.small < 8) return
                const pane = i => {
                    const p = glass.cut.x + i * .41, s = glass.cut.y + i * .41
                    c.beginPath()
                    for (const [x, y] of [[p, 0], [w - s, 0], [w, s], [w, h - p], [w - p, h], [s, h], [0, h - s], [0, p]])
                        c.lineTo(Math.max(i, Math.min(w - i, x)), Math.max(i, Math.min(h - i, y)))
                    c.closePath()
                }
                const blend = stops => {
                    const g = c.createLinearGradient(0, 0, w, h)
                    stops.forEach((s, i) => g.addColorStop(i / (stops.length - 1), s))
                    return g
                }
                const lit = glass.beam ? 1 : .8
                const dark = Qt.darker(glass.body, 1.5)
                pane(.5); c.fillStyle = blend([Qt.tint(dark, Qt.alpha("white", .26 * lit)), dark, dark, Qt.tint(dark, Qt.alpha(glass.side, .42 * lit))]); c.fill()
                c.strokeStyle = blend([Qt.alpha("white", .85 * lit), Qt.alpha(glass.edge, .3), Qt.alpha(glass.side, .25), Qt.alpha(glass.fan[3], .8 * lit)])
                c.stroke()
                pane(b); c.fillStyle = blend([Qt.lighter(glass.body, 1.15), glass.body, Qt.darker(glass.body, 1.25)]); c.fill()
                c.strokeStyle = blend([Qt.alpha(glass.edge, .6 * lit), Qt.alpha(glass.edge, .14), Qt.alpha(glass.side, .14), Qt.alpha(glass.side, .6 * lit)])
                c.stroke()
            }
        }
    }
}
