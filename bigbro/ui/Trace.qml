import QtQuick
import QtQuick.Controls
import qs

FocusScope {
    id: trace
    required property var session
    readonly property var points: session.points
    readonly property var f: session.frame
    readonly property real first: points[0]?.at ?? 0
    readonly property real last: f.at ?? 0
    readonly property real window: Math.min(60, Math.max(6, last - first))
    property int cursor: -1
    readonly property var chosen: points.find(p => p.id === (cursor >= 0 ? cursor : session.view.sample))
    readonly property string gpuText: f.gpu?.busy != null ? f.gpu.busy + "%"
        : f.gpu?.mhz != null ? f.gpu.mhz + " MHz"
        : (f.gpu?.asleep ? Theme.w.asleep : Theme.w.noGPU) || ""
    function px(p) { return plot.width - 6 - (last - p.at) / window * (plot.width - 12) }
    function inspect(id) {
        if (id != null && !session.waiting)
            session.send({type: "inspect", sample: id})
    }
    function nearest(x) {
        if (!points.length || x < px(points[0]) - 8) return -1
        let p = points.reduce((a,b) => Math.abs(px(a) - x) < Math.abs(px(b) - x) ? a : b)
        return Math.abs(px(p) - x) > plot.width / window * 0.75 ? -1 : p.id
    }
    activeFocusOnTab: true
    Accessible.role: Accessible.Chart
    Accessible.name: (Theme.w.chart || "") + " " + (f.cpu ?? "—") + "% " + gpuText
    Accessible.onPressAction: inspect(chosen?.id ?? f.id)
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            let i = points.indexOf(chosen)
            if (i < 0) i = points.length - 1
            cursor = points[Math.min(points.length - 1, Math.max(0, i + (event.key === Qt.Key_Left ? -1 : 1)))]?.id ?? -1
        } else if ([Qt.Key_Return, Qt.Key_Space, Qt.Key_Enter].includes(event.key)) inspect(chosen?.id ?? f.id)
        else return
        event.accepted = true
    }
    onActiveFocusChanged: if (!activeFocus) cursor = -1
    onPointsChanged: plot.requestPaint()

    Row {
        id: meters
        spacing: 30
        Repeater {
            model: 2
            Row {
                required property int index
                spacing: 9
                height: 46
                Rectangle {
                    width: 4; height: 23; radius: 2
                    anchors.verticalCenter: parent.verticalCenter
                    color: index ? Theme.second : Theme.accent
                }
                Ink {
                    height: parent.height
                    small: true
                    font.pixelSize: 14
                    text: (index ? Theme.w.gpu : Theme.w.cpu) || ""
                }
                Ink {
                    numeric: !index || trace.f.gpu?.busy != null || trace.f.gpu?.mhz != null
                    font.pixelSize: numeric ? (index ? 29 : 37) : 16
                    height: parent.height
                    color: index ? Theme.secondary : Theme.ink
                    text: index ? trace.gpuText : trace.f.cpu == null ? "—" : trace.f.cpu + "%"
                }
            }
        }
    }
    Ink {
        anchors.right: parent.right
        anchors.verticalCenter: meters.verticalCenter
        horizontalAlignment: Text.AlignRight
        width: Math.max(0, parent.width - meters.width - 12)
        text: trace.f.gpu?.name || ""
        color: Theme.secondary
        font.pixelSize: 13
    }
    Rectangle {
        anchors.fill: plot
        radius: 9
        color: Theme.alpha("#000000", 0.17)
        border.width: trace.activeFocus ? 2 : 1
        border.color: trace.activeFocus ? Theme.bright : Theme.hairline
    }
    Canvas {
        id: plot
        anchors { left: parent.left; right: parent.right; top: meters.bottom; topMargin: 12; bottom: parent.bottom; bottomMargin: 30 }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            let c = getContext("2d")
            c.reset()
            const y = value => 8 + (1 - value/100) * (height - 16)
            for (let i=1; i<=3; i++) {
                let line = Math.floor(y(i*25))
                c.fillStyle = Theme.alpha(Theme.ink, i === 2 ? 0.105 : 0.055)
                c.fillRect(2, line, width - 4, 1)
            }
            for (let i=1; i<10; i++) {
                let x = Math.round(width * i/10)
                c.fillStyle = Theme.alpha(Theme.ink, 0.06)
                c.fillRect(x, 1, 1, height-2)
            }
            const draw = (key, tint) => {
                let last = null, start = 0
                let shade = c.createLinearGradient(0, 0, 0, height)
                shade.addColorStop(0, Theme.alpha(tint, 0.4))
                shade.addColorStop(1, Theme.alpha(tint, 0.035))
                function end() {
                    if (!last) return
                    c.lineJoin = "round"
                    for (const n of [7, 3.5, 1.8]) {
                        c.strokeStyle = Theme.alpha(tint, n > 4 ? 0.08 : n > 2 ? 0.22 : 1)
                        c.lineWidth = n
                        c.stroke()
                    }
                    c.lineTo(trace.px(last), height-6)
                    c.lineTo(start, height-6)
                    c.closePath()
                    c.fillStyle = shade
                    c.fill()
                    c.beginPath()
                    c.arc(trace.px(last), y(last[key]), 3.6, 0, Math.PI*2)
                    c.fillStyle = tint
                    c.fill()
                    c.beginPath()
                    c.arc(trace.px(last), y(last[key]), 1.7, 0, Math.PI*2)
                    c.fillStyle = "#ffffff"
                    c.fill()
                    last = null
                }
                for (const point of trace.points) {
                    if (point[key] == null || (last && (point.at - last.at > 2.5 || (key === "gpu" && last.name !== point.name)))) end()
                    if (point[key] == null) continue
                    if (!last) {
                        start = trace.px(point)
                        c.beginPath()
                        c.moveTo(start, y(point[key]))
                    } else c.lineTo(trace.px(point), y(point[key]))
                    last = point
                }
                end()
            }
            draw("gpu", Theme.second)
            draw("cpu", Theme.accent)
        }
        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.CrossCursor
            onPositionChanged: m => trace.cursor = trace.nearest(m.x)
            onExited: trace.cursor = -1
            onClicked: m => {
                let id = trace.nearest(m.x)
                if (id >= 0) trace.inspect(id)
            }
        }
        Rectangle {
            visible: !!trace.chosen
            x: trace.chosen ? trace.px(trace.chosen) : 0
            y: 1; width: 1; height: parent.height - 2
            color: Theme.ink
        }
        Repeater {
            model: ["100%", "50%", "0%"]
            Ink {
                required property int index
                required property string modelData
                text: modelData
                x: 8
                y: index * (plot.height - height - 6) / 2 + 3
                numeric: true
                font.pixelSize: 12
                color: Theme.secondary
                style: Text.Outline
                styleColor: Theme.base
            }
        }
    }
    Ink {
        y: plot.y + plot.height + 9
        color: Theme.secondary
        font.pixelSize: 13
        text: trace.chosen ? trace.chosen.stamp + "   " + Theme.w.cpu + "  " + (trace.chosen.cpu ?? "—") + "%"
             + (trace.chosen.gpu != null ? "   " + Theme.w.gpu + "  " + trace.chosen.gpu + "%" : "")
             : (Theme.w.select || "")
    }
    Ink {
        y: plot.y + plot.height + 9
        anchors.right: parent.right
        font.pixelSize: 13
        numeric: true
        color: Theme.secondary
        text: (trace.points[0]?.stamp || "") + "   –   " + (trace.f.stamp || "")
    }
}
