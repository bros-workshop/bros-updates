import QtQuick
import QtQuick.Controls
import qs

FocusScope {
    id: list
    required property var session
    property var snapshot: ({})
    property bool byMemory: false
    readonly property var rows: {
        const all = (snapshot.tasks || []).filter(p => !p.own || session.view.showSelf)
        if (byMemory) all.sort((a, b) => b.rss - a.rss)
        if (session.view.showSelf && !session.view.processOrder) {
            const self = all.findIndex(p => p.own)
            if (self > 0) all.unshift(all.splice(self, 1)[0])
        }
        return all
    }
    readonly property int capacity: Math.min(7, Math.max(3, Math.floor((height - 44) / 39)))
    // The highlighted row and its detail must refer to the same reading.
    readonly property bool held: hover.hovered || activeFocus || table.moving || !!session.view.processFrame
    Component.onCompleted: snapshot = session.frame
    onHeldChanged: if (!held) snapshot = session.frame
    HoverHandler { id: hover }
    function sort(memory) {
        byMemory = memory
        table.currentIndex = 0
        table.positionViewAtBeginning()
    }
    Connections {
        target: list.session
        function onFrameChanged() {
            if (!list.held || !list.snapshot.tasks || !list.session.frame.tasks)
                list.snapshot = list.session.frame
        }
        function onViewChanged() {
            const view = list.session.view
            if (view.processFrame) list.snapshot = view.processFrame
            if (view.processOrder) list.sort(view.processOrder === "memory")
            else if (view.showSelf) table.positionViewAtBeginning()
            if (view.processId !== undefined) {
                const row = list.rows.findIndex(p => p.pid === view.processId && p.birth === view.processBirth)
                if (row >= 0) {
                    table.currentIndex = row
                    table.positionViewAtIndex(row, ListView.Contain)
                }
            }
        }
    }
    Ink {
        id: label
        text: Theme.w.tasks || ""
        font.pixelSize: 19; font.weight: Font.DemiBold
        height: 26
    }
    Ink {
        id: count
        x: label.width + 8; height: label.height
        text: list.rows.length
        numeric: true; font.pixelSize: 15; color: Theme.secondary
    }
    Ink {
        x: count.x + count.width + 16; height: label.height
        text: list.held ? list.snapshot.stamp || "" : ""
        visible: x + implicitWidth < cpuHeader.x
        color: Theme.bright; font.pixelSize: 13
    }
    component SortHeading: AbstractButton {
        id: heading
        required property bool memory
        readonly property bool chosen: list.byMemory === memory
        height: 26; width: contentItem.implicitWidth + 14
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Accessible.name: (memory ? Theme.w.sortMemory : Theme.w.sortCPU) || ""
        Accessible.selected: chosen
        onClicked: list.sort(memory)
        Keys.onReturnPressed: click()
        Keys.onEnterPressed: click()
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        background: Rectangle {
            radius: 6
            color: heading.hovered ? Theme.alpha(Theme.accent, 0.12) : "transparent"
            border.color: heading.visualFocus ? Theme.ink : "transparent"
        }
        contentItem: Ink {
            text: (heading.chosen ? "↓ " : "") + heading.text
            color: heading.chosen || heading.hovered ? Theme.bright : Theme.secondary
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
        }
    }
    SortHeading {
        id: cpuHeader
        anchors.right: parent.right; anchors.rightMargin: 107
        memory: false
        text: Theme.w.perCore || ""
    }
    SortHeading {
        anchors.right: parent.right; anchors.rightMargin: 11
        memory: true
        text: Theme.w.rss || ""
    }
    ListView {
        id: table
        y: 34; height: parent.height - y; width: parent.width
        model: list.rows.length
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        keyNavigationEnabled: true
        activeFocusOnTab: true
        Keys.onReturnPressed: currentItem?.pick()
        Keys.onEnterPressed: currentItem?.pick()
        ScrollBar.vertical: ScrollBar {
            width: 6; padding: 1
            policy: table.count > list.capacity ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            contentItem: Rectangle {
                radius: 3
                color: Theme.alpha(Theme.bright, parent.active ? 0.8 : 0.35)
            }
        }
        delegate: AbstractButton {
            id: item
            required property int index
            readonly property var entry: list.rows[index] || ({})
            readonly property bool selected: entry.pid === list.session.view.processId
                && entry.birth === list.session.view.processBirth && entry.pid !== undefined
            height: Math.min(48, table.height / list.capacity)
            width: table.width
            hoverEnabled: true
            focusPolicy: Qt.NoFocus
            Accessible.name: entry.name + ", " + (entry.cpu ?? "—") + "%, " + Theme.size(entry.rss)
            function pick() {
                if (!list.session.waiting && entry.pid !== undefined)
                    list.session.send({type: "inspect", sample: list.snapshot.id, pid: entry.pid})
            }
            onClicked: pick()
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            background: Rectangle {
                radius: 7
                color: Theme.alpha(Theme.accent, item.hovered ? 0.14 : item.selected ? 0.09 : 0)
                border.color: table.activeFocus && table.currentIndex === item.index ? Theme.ink : "transparent"
                Rectangle { height: 1; width: parent.width; color: Theme.hairline }
            }
            contentItem: Item {
                Ink {
                    x: 4; height: parent.height; width: 32
                    numeric: true; font.pixelSize: 13
                    text: String(item.index + 1).padStart(2, "0")
                    color: item.hovered || item.selected ? Theme.bright : Theme.secondary
                }
                Ink {
                    x: 34; height: parent.height; width: parent.width * 0.47 - x - 6
                    text: item.entry.name || ""
                    color: item.selected ? Theme.bright : Theme.ink
                }
                Rectangle {
                    x: parent.width * 0.47
                    width: Math.max(0, parent.width - x - 175)
                    height: 5; radius: 2; anchors.verticalCenter: parent.verticalCenter
                    color: Theme.alpha(Theme.ink, 0.09)
                    Rectangle {
                        width: Math.min(1, (item.entry.cpu || 0) / 100) * parent.width
                        height: parent.height; radius: 2
                        color: Theme.accent
                    }
                }
                Ink {
                    anchors.right: parent.right; anchors.rightMargin: 114; height: parent.height
                    text: item.entry.cpu == null ? "—" : item.entry.cpu + "%"
                    numeric: true; color: item.entry.cpu && !list.byMemory ? Theme.bright : Theme.secondary
                }
                Ink {
                    anchors.right: parent.right; anchors.rightMargin: 18; height: parent.height
                    text: Theme.size(item.entry.rss)
                    numeric: true; color: list.byMemory ? Theme.bright : Theme.ink
                }
            }
        }
    }
}
