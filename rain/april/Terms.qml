import QtQuick
import "words.js" as W

// One document behind every link. The prank waits while it is open.
Item {
    id: terms
    property int section: 0
    property bool leaving: false
    readonly property bool solid: true
    anchors.fill: parent
    Component.onCompleted: { ++show.acts; if (section) Qt.callLater(() => page.contentY = Math.max(0, Math.min(page.contentHeight - page.height, list.itemAt(section - 1).y + list.parent.y - 14))) }
    Component.onDestruction: --show.acts
    function close() { if (!leaving) { leaving = true; show.touch(); destroy() } }
    Rectangle { anchors.fill: parent; color: "#66000000"; MouseArea { anchors.fill: parent; onClicked: terms.close(); onWheel: w => w.accepted = true } }
    Rectangle {
        id: paper
        width: Math.min(620, terms.width - 40); height: Math.min(860, terms.height - show.barHeight - 40); radius: 3; color: "#fdfcf8"; border.color: "#b8b4a8"
        x: (terms.width - width) / 2; y: show.barHeight + (terms.height - show.barHeight - height) / 2
        MouseArea { anchors.fill: parent; onWheel: w => page.contentY = Math.max(0, Math.min(page.contentHeight - page.height, page.contentY - w.angleDelta.y * .8)) }
        Column {
            id: head
            x: 44; y: 26; width: parent.width - 88; spacing: 6
            Rectangle { width: parent.width; height: 3; color: "#3b3a36" }
            Rectangle { width: parent.width; height: 1; color: "#3b3a36" }
            Text { topPadding: 6; width: parent.width - 20; wrapMode: Text.WordWrap; text: W.terms.title; color: "#2d2c29"; font.family: "Noto Serif"; font.pixelSize: 18; font.weight: Font.Bold }
            Text { width: parent.width; text: W.terms.version; color: "#8d8a81"; font.family: "Noto Serif"; font.pixelSize: 11; font.italic: true }
            Rectangle { width: parent.width; height: 1; color: "#b8b4a8" }
        }
        Flickable {
            id: page
            x: 44; width: parent.width - 64; anchors.top: head.bottom; anchors.topMargin: 8; anchors.bottom: foot.top; anchors.bottomMargin: 8; clip: true
            contentHeight: body.height; boundsBehavior: Flickable.StopAtBounds
            Column {
                id: body
                width: page.width - 26; spacing: 11
                Text { width: parent.width; wrapMode: Text.WordWrap; text: W.terms.first; color: "#77746c"; font.family: "Noto Serif"; font.pixelSize: 11; font.weight: Font.Bold }
                Column {
                    width: parent.width; spacing: 10
                    Repeater {
                        id: list
                        model: W.terms.sections
                        Text {
                            required property var modelData
                            required property int index
                            width: parent.width; wrapMode: Text.WordWrap; textFormat: Text.StyledText; lineHeight: 1.12
                            text: "<b>" + (index + 1) + ". " + modelData[0] + ".</b> " + modelData[1].replace(/\n/g, "<br>"); color: "#77746c"; font.family: "Noto Serif"; font.pixelSize: 11
                        }
                    }
                }
                Text { width: parent.width; wrapMode: Text.WordWrap; text: W.terms.last; color: "#77746c"; font.family: "Noto Serif"; font.pixelSize: 11; font.weight: Font.Bold; bottomPadding: 8 }
            }
        }
        Rectangle { anchors.right: parent.right; anchors.rightMargin: 14; width: 5; radius: 3; color: "#d2cec2"; height: Math.max(30, page.height * page.height / page.contentHeight); y: page.y + (page.height - height) * page.contentY / Math.max(1, page.contentHeight - page.height) }
        Row {
            id: foot
            x: 44; anchors.bottom: parent.bottom; anchors.bottomMargin: 18; spacing: 10
            Repeater { model: W.terms.buttons; Btn { required property string modelData; required property int index; label: modelData; look: .3; size: 13; tint: "#5b584f"; lead: index === 0; onActivated: { told = W.truth.yes; gone.restart() } } }
        }
        Timer { id: gone; interval: 500 / show.speed; onTriggered: terms.close() }
        Close { anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12; onActivated: terms.close() }
    }
}
