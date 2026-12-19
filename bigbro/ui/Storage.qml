import QtQuick
import QtQuick.Controls as Controls
import qs

Item {
    id: panel
    required property var session
    readonly property var card: session.view
    readonly property var info: card.storage || ({})
    readonly property bool compact: height < 470
    readonly property color light: card.scan ? Theme.bright : info.partial ? Theme.amber : Theme.good
    property string page: ""
    function choose(key) { session.send({type: "choose", id: key}) }

    // Preserve the actual delegates on updates. While someone aims, presses or
    // tabs through the list, update amounts but postpone changes of rank.
    ListModel { id: ranked }
    function refresh() {
        if (!info.rows) return
        if (page !== info.page) {
            ranked.clear()
            page = info.page
            list.positionViewAtBeginning()
        }
        const hold = hover.hovered || list.activeFocus || list.moving || list.dragging
        const live = new Set()
        for (const row of info.rows) live.add(row.id)
        for (let i = ranked.count - 1; i >= 0; --i) {
            if (live.has(ranked.get(i).key)) continue
            if (hold) ranked.setProperty(i, "available", false)
            else ranked.remove(i)
        }
        for (let i = 0; i < info.rows.length; ++i) {
            const row = info.rows[i]
            const data = {key: row.id, name: row.label, amount: row.amount, share: row.fraction,
                          available: row.id !== "loose"}
            let j = 0
            while (j < ranked.count && ranked.get(j).key !== row.id) ++j
            if (j === ranked.count) ranked.append(data)
            else ranked.set(j, data)
            if (!hold && j !== i) ranked.move(j, i, 1)
        }
        let first = ""
        for (let i = 0; i < ranked.count; ++i) {
            if (ranked.get(i).available) { first = ranked.get(i).key; break }
        }
        session.firstFolder = first
    }
    onInfoChanged: Qt.callLater(refresh)
    Component.onCompleted: refresh()
    Action {
        id: back
        x: -10
        quiet: true
        glyph: "left"
        text: panel.info.nested ? panel.info.back : Theme.w.back || ""
        tint: Theme.secondary
        enabled: !panel.session.waiting
        onTriggered: panel.info.nested ? panel.choose("folder-back") : panel.session.send({type: "home"})
    }
    Action {
        anchors.right: parent.right
        glyph: "folder"
        text: panel.info.open || ""
        enabled: !!panel.info.ready && !panel.session.waiting
        onTriggered: panel.choose("open-folder")
    }
    Item {
        id: summary
        y: 46
        width: parent.width
        height: panel.info.nested ? 25 : 40
        Ink {
            width: parent.width - free.width - 8
            text: panel.info.nested ? panel.card.detail : panel.info.used || ""
            elide: Text.ElideMiddle
            color: Theme.secondary
        }
        Ink {
            id: free
            anchors.right: parent.right
            text: panel.info.nested ? "" : panel.info.free || ""
            color: Theme.bright
        }
        Rectangle {
            visible: !panel.info.nested && !!panel.info.disk?.total
            y: 25
            width: parent.width; height: 7; radius: 3.5
            color: Theme.alpha(Theme.bright, 0.16)
            Rectangle {
                width: parent.width * (panel.info.disk?.used || 0) / (panel.info.disk?.total || 1)
                height: parent.height; radius: parent.radius
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Theme.second }
                    GradientStop { position: 1; color: Theme.bright }
                }
            }
        }
    }
    Ink {
        id: title
        y: summary.y + summary.height + 3
        width: parent.width - total.width - 12
        text: panel.card.title || ""
        font.pixelSize: 23; font.weight: Font.DemiBold
    }
    Ink {
        id: total
        anchors.right: parent.right
        anchors.baseline: title.baseline
        numeric: true; font.pixelSize: 21
        text: panel.info.total || ""
    }
    Ink {
        id: status
        y: title.y + title.height + 4
        width: parent.width - (stop.visible ? stop.width + 6 : 0)
        text: panel.info.notice || panel.card.body || ""
        font.pixelSize: 13
        color: panel.light
    }
    Action {
        id: stop
        visible: !!panel.card.scan
        anchors.right: parent.right
        anchors.verticalCenter: status.verticalCenter
        height: 27
        link: true
        text: panel.info.stop || ""
        onTriggered: panel.choose("stop")
    }
    ListView {
        id: list
        y: status.y + status.height + 10
        width: parent.width
        height: Math.max(0, outside.y - y - 8)
        clip: true
        model: ranked
        spacing: 4
        boundsBehavior: Flickable.StopAtBounds
        Controls.ScrollBar.vertical: Controls.ScrollBar { policy: list.contentHeight > list.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff }
        HoverHandler { id: hover; onHoveredChanged: if (!hovered) panel.refresh() }
        onActiveFocusChanged: if (!activeFocus) Qt.callLater(panel.refresh)
        onMovementEnded: panel.refresh()
        delegate: Item {
            id: entry
            required property string key
            required property string name
            required property string amount
            required property real share
            required property bool available
            required property int index
            width: list.width - 9
            height: panel.compact ? 35 : 41
            Rectangle {
                anchors.fill: parent
                radius: 8
                color: Theme.alpha(Theme.bright, 0.055)
            }
            Rectangle {
                x: 10; y: parent.height - 4
                width: (parent.width - 20) * entry.share
                height: 2; radius: 1
                color: Theme.bright
                Behavior on width { enabled: !Theme.calm; NumberAnimation { duration: 145 } }
            }
            Action {
                anchors.fill: parent
                visible: entry.key !== "loose"
                row: true
                text: entry.name
                amount: entry.amount
                glyph: "folder"
                enabled: entry.available && !panel.session.waiting
                Accessible.name: text + " " + amount
                onActiveFocusChanged: if (activeFocus) list.positionViewAtIndex(entry.index, ListView.Contain)
                onTriggered: panel.choose(entry.key)
            }
            Ink {
                visible: entry.key === "loose"
                x: 10; width: parent.width - loose.width - 26; height: parent.height
                text: entry.name
            }
            Ink {
                id: loose
                visible: entry.key === "loose"
                anchors.right: parent.right; anchors.rightMargin: 10
                height: parent.height; numeric: true
                text: entry.amount; color: Theme.bright
            }
        }
    }
    Column {
        id: outside
        anchors.bottom: parent.bottom
        width: parent.width
        spacing: panel.compact ? 2 : 5
        Rectangle { width: parent.width; height: 1; color: Theme.hairline; visible: !panel.info.nested }
        Ink {
            visible: !panel.info.nested
            small: true
            text: (panel.info.heading || "").toUpperCase()
            color: Theme.secondary
        }
        Repeater {
            model: panel.info.outside || []
            Item {
                required property var modelData
                height: panel.compact ? 17 : 20
                width: outside.width
                Ink {
                    width: parent.width - reading.width - 8
                    font.pixelSize: panel.compact ? 13 : 14
                    text: parent.modelData.label
                }
                Ink {
                    id: reading
                    anchors.right: parent.right
                    font.pixelSize: panel.compact ? 13 : 14
                    text: parent.modelData.amount
                    color: Theme.secondary
                }
            }
        }
    }
}
