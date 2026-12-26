import QtQuick

// The square code. Whole pixels only: a camera reads crisp squares from further away.
Canvas {
    id: code
    property var rows: []
    readonly property int side: rows.length
    readonly property int unit: side ? Math.max(2, Math.floor(Math.min(width, height) / (side + 8))) : 1
    antialiasing: false
    onRowsChanged: requestPaint()
    onUnitChanged: requestPaint()
    onAvailableChanged: if (available) requestPaint()
    Accessible.role: Accessible.Graphic
    Accessible.name: "A code for your phone’s camera"
    onPaint: {
        const c = getContext("2d")
        c.reset()
        if (!side) return
        const whole = unit * (side + 8), x = Math.floor((width - whole) / 2), y = Math.floor((height - whole) / 2)
        c.fillStyle = "#f6f9ff"
        const cut = unit * 3
        c.beginPath()
        c.moveTo(x + cut, y); c.lineTo(x + whole, y); c.lineTo(x + whole, y + whole - cut)
        c.lineTo(x + whole - cut, y + whole); c.lineTo(x, y + whole); c.lineTo(x, y + cut)
        c.closePath(); c.fill()
        const eye = (r, q) => (r > 1 && r < 5 || r > side - 6 && r < side - 2) && (q > 1 && q < 5 || q > side - 6 && q < side - 2)
            && !(r > side - 6 && q > side - 6)
        for (let r = 0; r < side; r++) for (let q = 0; q < side; q++) if (rows[r][q] === "1") {
            c.fillStyle = eye(r, q) ? "#4b22b8" : "#071022"
            c.fillRect(x + (q + 4) * unit, y + (r + 4) * unit, unit, unit)
        }
    }
}
