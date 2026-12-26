import QtQuick
import qs

// A scrolling list says so: a thin neon track at the right edge with the thumb where you are, and "more ↓" while
// there is more below.
Item {
    id: cue
    property Flickable target
    readonly property bool needed: !!target && target.contentHeight > target.height + 2
    readonly property bool atEnd: !target || target.contentY + target.height >= target.contentHeight - 2
    visible: needed
    width: 4
    anchors.right: target ? target.right : undefined
    anchors.rightMargin: -10
    anchors.top: target ? target.top : undefined
    anchors.bottom: target ? target.bottom : undefined
    Rectangle { anchors.fill: parent; color: Theme.alpha(Theme.fg, 0.08) }
    Rectangle {
        width: parent.width
        height: cue.needed ? Math.max(24, parent.height * cue.target.height / cue.target.contentHeight) : 0
        y: cue.needed ? (parent.height - height) * cue.target.contentY / Math.max(1, cue.target.contentHeight - cue.target.height) : 0
        color: Theme.accent
        opacity: 0.85
    }
    Rectangle {
        objectName: "occ:more"
        visible: cue.needed && !cue.atEnd
        anchors.right: parent.left; anchors.rightMargin: 8
        anchors.bottom: parent.bottom
        width: more.implicitWidth + 16; height: 22
        color: Theme.alpha(Theme.bg, 0.9)
        border.color: Theme.alpha(Theme.accent, 0.6)
        Text { Accessible.ignored: true; id: more; anchors.centerIn: parent; text: "more ↓"; color: Theme.accent; font.family: Theme.fontHud; font.pixelSize: 11; font.letterSpacing: 1.5 }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                    onClicked: cue.target.contentY = Math.min(cue.target.contentHeight - cue.target.height, cue.target.contentY + cue.target.height * 0.8) }
    }
}
