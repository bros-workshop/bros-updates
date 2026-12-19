import QtQuick
import QtQuick.Controls
import qs

Item {
    id: overview
    required property var session
    readonly property var f: session.frame
    readonly property int tileHeight: Math.round(height * 0.245)
    Grid {
        id: grid
        columns: 2
        columnSpacing: 22
        rowSpacing: 4
        width: parent.width
        Repeater {
            model: 4
            Item {
                id: cell
                required property int index
                property var f: overview.f
                property var mem: index === 0 ? f.ram : f.disk
                property color tint: [Theme.second, Theme.accent, Theme.amber, Theme.bright][index]
                width: (grid.width - grid.columnSpacing) / 2
                height: overview.tileHeight
                AbstractButton {
                    anchors.fill: parent; anchors.margins: -4
                    hoverEnabled: true
                    focusPolicy: Qt.StrongFocus
                    Accessible.name: ([Theme.w.memory, Theme.w.storage, Theme.w.temp, Theme.w.network][cell.index] || "")
                    onClicked: overview.session.send({type: "choose", id: ["memory", "space", "loud", "network"][cell.index]})
                    Keys.onReturnPressed: click()
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                    background: Rectangle {
                        radius: 9
                        color: parent.hovered ? Theme.alpha(cell.tint, 0.08) : "transparent"
                        border.color: parent.visualFocus ? cell.tint : "transparent"
                    }
                }
                Ink {
                    id: sign
                    icon: ["layers-subtract", "drive", "flame", "antenna"][cell.index]
                    font.pixelSize: 20
                    color: cell.tint
                    height: 22
                }
                Ink {
                    x: 27; height: 22; small: true
                    text: ([Theme.w.memory, Theme.w.storage, Theme.w.temp, Theme.w.network][cell.index] || "").toUpperCase()
                }
                Ink {
                    id: value
                    y: cell.height * 0.22
                    height: cell.height * 0.38
                    width: cell.width
                    numeric: cell.index < 2 || (cell.index === 2 ? cell.f.temp != null : !!cell.f.traffic)
                    font.pixelSize: numeric ? Math.min(31, cell.height * 0.28) : 16
                    color: numeric ? Theme.ink : Theme.secondary
                    minimumPixelSize: 14; fontSizeMode: Text.HorizontalFit
                    text: cell.index === 0 ? (cell.mem?.total ? Theme.size(cell.mem.used) : "—")
                        : cell.index === 1 ? (cell.mem?.total ? Theme.size(cell.mem.free) : "—")
                        : cell.index === 2 ? (cell.f.temp != null ? Math.round(cell.f.temp) + " °C" : (Theme.w.noSensor || ""))
                        : cell.f.traffic ? "↓ " + Theme.rate(cell.f.traffic[0])
                        : cell.f.connected ? (Theme.w.pending || "") : (Theme.w.offline || "")
                }
                Ink {
                    y: cell.height * 0.59
                    width: cell.width
                    font.pixelSize: 13; color: Theme.secondary
                    text: cell.index < 2 ? (cell.mem?.total ? Theme.w.of + " " + Theme.size(cell.mem.total)
                          + " " + (cell.index ? Theme.w.free : Theme.w.used) : "")
                        : cell.index === 3 && cell.f.traffic ? "↑ " + Theme.rate(cell.f.traffic[1]) : ""
                }
                Rectangle {
                    visible: cell.index < 2 && !!cell.mem?.total
                    y: cell.height * 0.81
                    width: cell.width; height: 5; radius: 2
                    color: Theme.alpha(Theme.ink, 0.09)
                    Rectangle {
                        width: cell.mem?.total ? parent.width * cell.mem.used / cell.mem.total : 0
                        height: parent.height
                        radius: 2; color: cell.tint
                    }
                }
            }
        }
    }
    Rectangle {
        width: parent.width; height: 1
        y: grid.height; color: Theme.hairline
    }
    Column {
        y: grid.height + 18
        width: parent.width
        spacing: 6
        Ink {
            text: Theme.w.options || ""
            font.pixelSize: 20
            font.weight: Font.DemiBold
            height: 33
        }
        Repeater {
            model: overview.session.view.kind === "home" ? overview.session.view.choices || [] : []
            Action {
                required property var modelData
                width: parent.width
                height: Math.max(35, Math.min(58, (overview.height - parent.y - 57)/3))
                row: true
                glyph: modelData.icon
                text: modelData.text
                onTriggered: overview.session.send({type: "choose", id: modelData.id})
            }
        }
    }
}
