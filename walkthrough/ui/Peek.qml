import QtQuick
import qs

// A look inside a file, read live by the director (the last lines of pacman.log, your battery's charge…).
Item {
    id: p
    property var info: null
    readonly property bool shown: !!info && !!info.lines && info.lines.length > 0
    readonly property real k: Math.max(0.75, Math.min(1.2, (parent ? parent.height : 1000) / 1000)) * Theme.ts
    width: Math.max(280 * k, Math.min(body.implicitWidth + 60 * k, parent ? parent.width * 0.42 : 700))
    height: body.implicitHeight + 50 * k
    opacity: shown ? 1 : 0
    scale: shown ? 1 : 0.96
    Behavior on opacity { NumberAnimation { duration: Theme.fade } }
    Behavior on scale { NumberAnimation { duration: Theme.fade; easing.type: Easing.OutCubic } }

    Chamfer { anchors.fill: parent; cut: 16 * p.k; fill: Theme.alpha(Theme.bg, 0.92) }
    Column {
        id: body
        x: 28 * p.k; y: 22 * p.k
        spacing: 8 * p.k
        Row {
            spacing: 10 * p.k
            Text { text: "INSIDE"; color: Theme.label; font.family: Theme.fontHud; font.pixelSize: 13 * p.k; font.letterSpacing: 3 * p.k; anchors.baseline: path.baseline }
            Text { id: path; text: p.info ? p.info.title : ""; color: Theme.good; font.family: Theme.fontMono; font.bold: true; font.pixelSize: 15 * p.k }
            Text {
                visible: p.info && p.info.live
                text: "● LIVE"; color: Theme.bad
                font.family: Theme.fontHud; font.pixelSize: 12 * p.k; font.letterSpacing: 2 * p.k; anchors.baseline: path.baseline
                SequentialAnimation on opacity { running: !Theme.less; loops: Animation.Infinite; NumberAnimation { to: 0.35; duration: 700 } NumberAnimation { to: 1; duration: 700 } }
            }
        }
        Repeater {
            model: p.info ? p.info.lines : []
            delegate: Text {
                required property string modelData
                text: modelData.length ? modelData : " "
                color: Theme.hot
                font.family: Theme.fontMono; font.pixelSize: 16 * p.k
            }
        }
    }
}
