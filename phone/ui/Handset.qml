import QtQuick

// The phone, drawn: a titanium edge, one lit rim and a dark screen. `screen` is where the page puts what's on it.
Item {
    id: handset
    property string kind: "iphone"
    property color edge: "#5eeae8"
    property color side: "#bc90ff"
    property bool lit: false
    property real pull: 0          // 0 to 1 while something hovers over it, ready to drop
    default property alias content: screen.data
    readonly property Item glass: screen
    readonly property bool android: kind === "android"
    readonly property real round: width * (android ? .09 : .155)
    readonly property real frame: width * .034
    implicitWidth: height * .488

    Rectangle {   // The light it throws on the glass behind it.
        anchors.centerIn: parent
        width: parent.width * 1.5; height: parent.height * 1.04
        visible: false
    }
    Canvas {
        id: body
        anchors.fill: parent
        anchors.margins: -28
        readonly property var redraw: [handset.edge, handset.side, handset.lit, handset.pull, handset.android, width, height]
        onRedrawChanged: requestPaint()
        onAvailableChanged: if (available) requestPaint()
        onPaint: {
            const c = getContext("2d"), w = handset.width, h = handset.height, r = handset.round, f = handset.frame
            c.reset()
            if (w < 20) return
            c.translate(28, 28)
            const box = (x, y, w, h, r) => { c.beginPath(); c.roundedRect(x, y, w, h, r, r) }
            const glow = (handset.lit ? .34 : .2) + handset.pull * .4
            for (let i = 7; i > 0; i--) {   // Soft light around it, brighter while something is about to land.
                box(-i * 3.6, -i * 3.6, w + i * 7.2, h + i * 7.2, r + i * 3.6)
                const g = c.createLinearGradient(0, 0, w, h)
                g.addColorStop(0, Qt.alpha(handset.edge, glow / 7)); g.addColorStop(1, Qt.alpha(handset.side, glow / 7))
                c.fillStyle = g; c.fill()
            }
            c.fillStyle = "#29384f"   // Buttons
            c.fillRect(w - 1, h * .24, f * .55, h * .1)
            if (handset.android) c.fillRect(w - 1, h * .15, f * .55, h * .065)
            else for (const [y, tall] of [[.155, .035], [.215, .062], [.292, .062]]) c.fillRect(-f * .55 + 1, h * y, f * .55, h * tall)
            const metal = c.createLinearGradient(0, 0, w, h * .3)
            for (const [at, color] of [[0, "#e9f4ff"], [.08, "#8ea6c2"], [.3, "#33455f"], [.62, "#5b708d"], [.9, "#24344c"], [1, "#a994d8"]]) metal.addColorStop(at, color)
            box(0, 0, w, h, r); c.fillStyle = metal; c.fill()
            box(f * .34, f * .34, w - f * .68, h - f * .68, r - f * .34); c.fillStyle = "#04080f"; c.fill()
            box(f, f, w - 2 * f, h - 2 * f, r - f)
            const face = c.createLinearGradient(0, 0, w * .8, h)
            face.addColorStop(0, Qt.tint("#0a1626", Qt.alpha(handset.edge, .2))); face.addColorStop(.45, "#0a1424")
            face.addColorStop(1, Qt.tint("#0a1626", Qt.alpha(handset.side, .3)))
            c.fillStyle = face; c.fill()
            c.save(); c.clip()
            c.fillStyle = "rgba(255,255,255,.045)"   // One reflection across the glass
            c.beginPath(); c.moveTo(0, h * .02); c.lineTo(w * .62, 0); c.lineTo(w * .12, h * .55); c.lineTo(0, h * .66); c.closePath(); c.fill()
            c.fillStyle = Qt.alpha(handset.edge, .022)
            for (let y = f; y < h; y += 4) c.fillRect(0, y, w, 1)
            c.restore()
            box(f * .5, f * .5, w - f, h - f, r - f * .5)
            const rim = c.createLinearGradient(0, 0, w, h)
            rim.addColorStop(0, "white"); rim.addColorStop(.16, handset.edge); rim.addColorStop(.5, Qt.alpha(handset.edge, .25))
            rim.addColorStop(.72, Qt.alpha(handset.side, .3)); rim.addColorStop(1, handset.side)
            c.strokeStyle = rim; c.lineWidth = 1.6 + handset.pull * 1.6; c.stroke()
            c.fillStyle = "#010307"
            if (handset.android) { c.beginPath(); c.arc(w / 2, f + w * .062, w * .024, 0, 7); c.fill() }
            else { box(w * .355, f + w * .034, w * .29, w * .082, w * .041); c.fill() }
        }
    }
    Item {
        id: screen
        anchors.fill: parent
        anchors.margins: handset.frame
        anchors.topMargin: handset.frame + handset.width * .15
        anchors.bottomMargin: handset.frame + handset.width * .05
    }
}
