import QtQuick
import QtQuick.Controls
import qs

Column {
    id: list
    required property var items
    signal picked(string key)
    signal focused(var row)
    property int returnIndex: -1
    function resumePick() {
        const line = entries.itemAt(returnIndex)
        returnIndex = -1
        if (!line?.entry.selectable) return false
        line.focusPick()
        return true
    }
    readonly property int rowHeight: items.length > 5 ? 32 : 36
    visible: items.length > 0
    Repeater {
        id: entries
        model: list.items.length
        Item {
            id: line
            required property int index
            readonly property var entry: list.items[index] || ({})
            readonly property bool busy: entry.state === "working"
            readonly property bool complete: entry.state === "done" || entry.state === "ready"
            readonly property bool failed: entry.state === "failed"
            readonly property bool picking: !!entry.selectable
            function focusPick() { pick.forceActiveFocus(Qt.TabFocusReason) }
            readonly property color tone: failed ? Theme.amber : busy ? Theme.bright :
                                          complete ? Theme.good : Theme.secondary
            width: list.width
            height: picking ? Math.max(39, value.implicitHeight + 12) : list.rowHeight
            Accessible.ignored: picking
            Accessible.role: Accessible.StaticText
            Accessible.name: (entry.title || "") + " " + (entry.value || "")
            Rectangle {
                anchors.fill: parent
                radius: 9
                color: Theme.alpha(line.tone, pick.hovered || pick.visualFocus ? .13 : line.busy ? .11 :
                                   line.picking && line.complete || line.failed ? .065 : 0)
                border.width: pick.visualFocus ? 2 : 0
                border.color: Theme.bright
                Behavior on color { enabled: !Theme.calm; ColorAnimation { duration: 150 } }
            }
            Rectangle {
                visible: line.index + 1 < list.items.length && !line.busy && !line.failed
                color: Theme.alpha(Theme.secondary, .16)
                x: 33
                width: parent.width - x - 5
                height: 1
                anchors.bottom: parent.bottom
            }
            Rectangle {
                id: mark
                anchors.verticalCenter: parent.verticalCenter
                x: 6
                width: 18; height: 18
                radius: line.picking ? 5 : 9
                border.width: 1
                border.color: Theme.alpha(line.tone, line.busy || line.picking ? 1 : .5)
                color: Theme.alpha(line.tone, line.complete || line.failed ? .12 : .025)
                Ink {
                    anchors.centerIn: parent
                    font.pixelSize: 13
                    font.weight: Font.Bold
                    color: line.tone
                    icon: line.complete ? "check" : line.busy ? "clock" : line.failed ? "close" : ""
                    visible: !!icon
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 8
                    height: 2
                    radius: 1
                    color: line.tone
                    visible: line.entry.state === "kept" || line.entry.state === "deferred"
                }
            }
            Ink {
                id: label
                anchors.verticalCenter: parent.verticalCenter
                x: 34
                width: Math.min(implicitWidth, parent.width * .4)
                text: line.entry.title || ""
                color: line.entry.state === "waiting" ? Theme.secondary : Theme.ink
                font.weight: line.busy ? Font.DemiBold : Font.Medium
            }
            Ink {
                id: value
                anchors.verticalCenter: parent.verticalCenter
                x: label.x + label.width + 10
                width: parent.width - x - 8
                horizontalAlignment: Text.AlignRight
                text: line.entry.value || ""
                wrapMode: line.picking ? Text.Wrap : Text.NoWrap
                elide: line.picking ? Text.ElideNone : Text.ElideRight
                color: line.busy || line.failed ? line.tone : Theme.secondary
            }
            AbstractButton {
                id: pick
                visible: line.picking
                anchors.fill: parent
                focusPolicy: Qt.StrongFocus
                hoverEnabled: true
                Accessible.role: Accessible.CheckBox
                Accessible.name: line.Accessible.name
                Accessible.checked: line.complete
                Accessible.checkable: true
                background: null
                contentItem: null
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                onActiveFocusChanged: if (activeFocus) list.focused(line)
                onClicked: {
                    list.returnIndex = visualFocus ? line.index : -1
                    list.picked(line.entry.id)
                }
                Keys.onReturnPressed: event => { if (!event.isAutoRepeat) clicked() }
                Keys.onEnterPressed: event => { if (!event.isAutoRepeat) clicked() }
            }
        }
    }
}
