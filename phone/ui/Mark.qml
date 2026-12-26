import QtQuick

// One line drawing for each kind of thing that crosses.
Canvas {
    id: mark
    property string kind: "file"
    property color tint: "#5eeae8"
    readonly property string sort: {
        const main = kind.split("/")[0]
        return ["image", "video", "audio", "link", "text", "wifi", "check", "door", "power", "play"].includes(main) ? main
            : /zip|tar|compressed/.test(kind) ? "pack" : "file"
    }
    onSortChanged: requestPaint()
    onTintChanged: requestPaint()
    onWidthChanged: requestPaint()
    onAvailableChanged: if (available) requestPaint()
    onPaint: {
        const c = getContext("2d")
        c.reset()
        c.scale(width / 32, height / 32)
        c.strokeStyle = tint; c.lineWidth = 2; c.lineJoin = "bevel"
        const line = (...p) => { c.beginPath(); c.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) c.lineTo(p[i], p[i + 1]); c.stroke() }
        const frame = () => line(7, 5, 25, 5, 28, 8, 28, 24, 25, 27, 7, 27, 4, 24, 4, 8, 7, 5)
        if (sort === "image") { frame(); line(5, 23, 12, 16, 17, 21, 20, 18, 27, 25); line(20, 10, 22, 12, 20, 14, 18, 12, 20, 10) }
        else if (sort === "video") { frame(); line(13, 11, 21, 16, 13, 21, 13, 11) }
        else if (sort === "play") { c.fillStyle = "#a0060d19"; c.beginPath(); c.arc(16, 16, 15, 0, 7); c.fill(); c.fillStyle = tint; c.beginPath(); c.moveTo(12, 9); c.lineTo(24, 16); c.lineTo(12, 23); c.closePath(); c.fill() }
        else if (sort === "audio") { line(11, 23, 11, 7, 25, 4, 25, 20); line(11, 23, 8, 21, 5, 23, 8, 26, 11, 23); line(25, 20, 22, 18, 19, 20, 22, 23, 25, 20) }
        else if (sort === "link") { line(13, 19, 19, 13); line(11, 14, 6, 19, 13, 26, 18, 21); line(21, 18, 26, 13, 19, 6, 14, 11) }
        else if (sort === "text") { line(5, 6, 27, 6, 27, 22, 16, 22, 10, 27, 10, 22, 5, 22, 5, 6); line(10, 12, 22, 12); line(10, 17, 17, 17) }
        else if (sort === "check") { c.lineWidth = 3; line(6, 17, 13, 24, 27, 8) }
        else if (sort === "door") { line(8, 28, 8, 4, 24, 4, 24, 28); line(4, 28, 28, 28); line(19, 15, 19, 18) }
        else if (sort === "power") { line(16, 4, 16, 15); c.beginPath(); c.arc(16, 17, 11, -.95, 4.09); c.stroke() }
        else if (sort === "wifi") for (const r of [7, 13, 19]) { c.beginPath(); c.arc(16, 26, r, -2.35, -.79); c.stroke() }
        else { line(8, 4, 19, 4, 25, 10, 25, 28, 8, 28, 8, 4); line(19, 4, 19, 10, 25, 10); if (sort === "pack") line(13, 6, 13, 18); else { line(12, 17, 21, 17); line(12, 22, 21, 22) } }
    }
}
