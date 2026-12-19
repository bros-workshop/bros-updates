import QtQuick
import qs

Item {
    id: chart
    required property var reading
    required property string caption
    height: 112
    Canvas {
        id: ring
        width: 110; height: 110
        property var disk: chart.reading
        onDiskChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.reset()
            if (!disk.total) return
            const start = -Math.PI / 2
            const used = 2 * Math.PI * disk.used / disk.total
            const free = 2 * Math.PI * disk.free / disk.total
            function arc(a, b, color) {
                if (b <= a) return
                c.beginPath()
                c.arc(55, 55, 47, start + a, start + b)
                c.lineWidth = 12
                c.strokeStyle = color
                c.stroke()
            }
            arc(0, 2 * Math.PI, Theme.alpha(Theme.ink, 0.13))
            arc(0, used, Theme.accent)
            arc(used, used + free, Theme.alpha(Theme.second, 0.62))
        }
        Ink {
            anchors.centerIn: parent
            width: parent.width - 26
            text: chart.caption
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 14
            fontSizeMode: Text.HorizontalFit
        }
    }
    Column {
        x: 134; width: parent.width - x
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12
        Repeater {
            model: 2
            Row {
                required property int index
                spacing: 10
                Rectangle {
                    width: 8; height: 8; radius: 4
                    anchors.verticalCenter: parent.verticalCenter
                    color: index === 0 ? Theme.accent : Theme.second
                }
                Ink {
                    numeric: true
                    font.pixelSize: 19
                    text: chart.reading.total ? Theme.size(index === 0 ? chart.reading.used : chart.reading.free) : ""
                }
                Ink {
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.secondary
                    text: (index === 0 ? Theme.w.used : Theme.w.free) || ""
                }
            }
        }
    }
}
