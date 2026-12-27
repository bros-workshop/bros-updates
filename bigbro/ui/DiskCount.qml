import QtQuick
import QtQuick.Controls as Controls
import qs

Item {
    id: panel
    required property var session
    readonly property var info: session.view.disks?.count || ({})
    readonly property bool compact: height < 410
    readonly property int edge: compact ? 15 : 21
    property string page: ""
    property var listed: []
    ListModel { id: ranked }
    function plain(name) {
        return name.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    }
    // Don't move a folder under the pointer while the worker finds larger ones.
    function refresh() {
        if (!info.folders) return
        // Keep the same delegates, scroll offset and focus if Files is unavailable.
        if (!info.notice || info.stale) listed = info.files
        if (page !== info.page) {
            files.positionViewAtBeginning()
            page = info.page
            ranked.clear()
            folders.positionViewAtBeginning()
        }
        const hold = hover.hovered || folders.activeFocus || folders.moving
        const live = new Set(info.folders.map(r => r.id))
        for (let i=ranked.count-1; i>=0; --i) {
            if (!live.has(ranked.get(i).key)) {
                if (hold) ranked.setProperty(i,"available",false)
                else ranked.remove(i)
            }
        }
        for (let i=0; i<info.folders.length; ++i) {
            const row = info.folders[i]
            let j = 0
            while (j < ranked.count && ranked.get(j).key !== row.id) ++j
            const data = {key:row.id, title:row.label, amount:row.amount, share:row.fraction, available:true}
            if (j === ranked.count) ranked.append(data)
            else ranked.set(j,data)
            if (!hold && j !== i) ranked.move(j,i,1)
        }
        session.firstFolder = ranked.count && ranked.get(0).available ? ranked.get(0).key : ""
    }
    Component.onCompleted: refresh()
    onInfoChanged: Qt.callLater(refresh)
    Ink {
        id: path
        width: parent.width - amount.width - 20
        font.pixelSize: 23; font.weight: Font.DemiBold; text: panel.info.path || ""
        elide: Text.ElideMiddle
    }
    Ink {
        id: amount
        anchors.right: parent.right
        font.pixelSize: 23; numeric: true; color: Theme.bright
        text: (panel.info.total || "") + " counted"
    }
    Ink {
        y: 32; width: parent.width
        text: (panel.info.fs || "") + "   ·   " + (panel.info.status || "")
        color: panel.info.partial ? Theme.amber : Theme.secondary
        font.pixelSize: 14
    }
    Rectangle { y: 60; width: parent.width; height: 1; color: Theme.hairline }
    Ink {
        y: 72; text: "LARGEST FOLDERS"; small: true; color: Theme.bright
    }
    Ink {
        y: 72; x: files.x; text: "LARGEST FILES"; small: true; color: Theme.mix(Theme.second,Theme.ink,.35)
    }
    Ink {
        y: 72; anchors.right: parent.right; anchors.rightMargin: 12
        visible: !panel.session.view.scan && !!panel.info.files?.length && !panel.info.files[0].id && !panel.info.stale
        text: "File selection unavailable"; font.pixelSize: 12; color: Theme.secondary
    }
    Rectangle {
        x: Math.round(panel.width/2)
        y: 72; height: Math.max(0,folders.height+20); width: 1; color: Theme.hairline
    }
    ListView {
        id: folders
        y: 97; width: parent.width/2 - panel.edge; height: Math.max(0, footer.y-y-12)
        clip: true; spacing: 6; boundsBehavior: Flickable.StopAtBounds
        model: ranked
        Controls.ScrollBar.vertical: Controls.ScrollBar {
            policy: folders.contentHeight > folders.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        }
        HoverHandler { id: hover; onHoveredChanged: if (!hovered) panel.refresh() }
        onMovementEnded: panel.refresh()
        onActiveFocusChanged: if (!activeFocus) Qt.callLater(panel.refresh)
        delegate: Item {
            id: folder
            required property int index
            required property string key
            required property string title
            required property string amount
            required property real share
            required property bool available
            width: folders.width - 12; height: panel.compact ? 37 : 45
            Rectangle {
                anchors.fill: parent; radius: 7; color: Theme.alpha(Theme.bright,.055)
            }
            Action {
                anchors.fill: parent; row: true; glyph: "folder"
                text: folder.title; amount: folder.amount
                enabled: folder.available && !panel.session.waiting
                Accessible.name: text + " " + amount
                onActiveFocusChanged: if (activeFocus) folders.positionViewAtIndex(folder.index, ListView.Contain)
                onTriggered: panel.session.send({type:"choose",id:folder.key})
                Controls.ToolTip.visible: hovered && text.length > 20
                Controls.ToolTip.text: panel.plain(text)
            }
            Rectangle {
                x: 10; y: parent.height-4; height: 2; width: (parent.width-20)*folder.share
                color: Theme.bright
            }
        }
    }
    ListView {
        id: files
        x: parent.width/2 + panel.edge; y: folders.y
        width: folders.width; height: folders.height
        clip: true; spacing: 6; boundsBehavior: Flickable.StopAtBounds
        model: panel.listed
        Controls.ScrollBar.vertical: Controls.ScrollBar {
            policy: files.contentHeight > files.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        }
        delegate: Controls.AbstractButton {
            id: file
            required property int index
            required property var modelData
            readonly property int slash: modelData.label.lastIndexOf("/")
            readonly property color accent: Theme.mix(Theme.second,Theme.ink,.35)
            width: files.width - 12; height: panel.compact ? 43 : 51
            enabled: !!modelData.id
            focusPolicy: Qt.StrongFocus
            hoverEnabled: true
            Accessible.role: enabled ? Accessible.Button : Accessible.StaticText
            Accessible.name: (enabled ? "Show in Files: " : "") + modelData.label + " " + modelData.amount
            Accessible.description: detail.text
            onActiveFocusChanged: if (activeFocus) {
                files.currentIndex = index
                files.positionViewAtIndex(index, ListView.Contain)
            }
            onClicked: if (!panel.session.waiting && enabled)
                panel.session.send({type:"choose", id:modelData.id})
            Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
            Keys.onEnterPressed: event => { if (!event.isAutoRepeat) click() }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            Controls.ToolTip.visible: (hovered || visualFocus) && (detail.truncated || filename.truncated)
            Controls.ToolTip.text: panel.plain(modelData.label)
            background: Rectangle {
                radius: 7
                color: Theme.alpha(file.accent, file.down ? .21 : file.hovered || file.visualFocus ? .13 : .05)
                border.color: file.visualFocus ? Theme.ink : file.hovered ? file.accent : "transparent"
                border.width: file.visualFocus ? 2 : 1
            }
            Ink {
                x: 10; icon: "file-text"; font.pixelSize: 19
                color: file.accent; height: parent.height
            }
            Ink {
                id: filename
                x: 38; y: panel.compact ? 1 : 4; width: bytes.x - x - 10; elide: Text.ElideMiddle
                text: file.modelData.label.substring(file.slash+1)
            }
            Ink {
                id: detail
                x: filename.x; y: filename.y+19; width: show.visible ? show.x-x-10 : parent.width-x-10
                font.pixelSize: 12; color: file.modelData.links > 1 ? Theme.amber : Theme.secondary
                text: (file.modelData.links > 1 ? "Shared · " + file.modelData.links + " hard links   " : "")
                    + (file.slash >= 0 ? file.modelData.label.slice(0,file.slash) : "In this folder")
            }
            Ink {
                id: bytes
                anchors.right: parent.right; anchors.rightMargin: 10; y: filename.y
                numeric: true; text: file.modelData.amount
            }
            Ink {
                id: show
                visible: file.enabled; anchors.right: bytes.right; y: detail.y
                color: file.accent; font.pixelSize: 12; font.weight: Font.DemiBold
                text: "Show in Files"
            }
            Rectangle {
                x: 10; y: parent.height-4; height: 2; width: (parent.width-20)*file.modelData.fraction
                color: Theme.second
            }
        }
    }
    Ink {
        y: 107; visible: !folders.count
        text: panel.session.view.scan ? "Counting folders…" : "No readable folders here."
        color: Theme.secondary
    }
    Ink {
        y: 107; x: files.x; visible: !files.count
        text: panel.session.view.scan ? "Counting files…" : "No readable files here."
        color: Theme.secondary
    }
    Ink {
        id: footer
        anchors.bottom: parent.bottom
        width: parent.width
        text: panel.info.note || ""
        font.pixelSize: 14; color: Theme.secondary
        wrapMode: Text.Wrap
    }
}
