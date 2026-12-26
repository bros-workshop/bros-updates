import QtQuick
import "."
import QtQuick.Controls
import "Devices.js" as Devices

Item {
    id: home
    required property var ui
    readonly property bool inspector: ui.glass && !ui.small && grid.height >= 335
    readonly property var adapters: Devices.connections(ui.rows)
    // When adapters are the only equipment, show their controls in the list too.
    readonly property var equipment: ui.rows.filter(d => !["wifi", "ethernet", "bluetooth"].includes(d.kind))
    readonly property bool strip: !ui.group && width > 444 && height > 350
    readonly property var cards: strip && equipment.length ? equipment : ui.rows
    readonly property int columns: ui.glass || width < 490 || cards.length < 2
                                   || (ui.small && cards.length === 2) ? 1 : 2
    readonly property int listWidth: inspector ? Math.round(width * (width < 1040 ? .46 : .40)) : width
    readonly property bool stacked: !ui.glass && listWidth / columns < 400
    readonly property int rowsPerScreen: Math.max(1, Math.min(ui.glass ? 4 : 2, Math.ceil(cards.length/columns)))
    property string currentHandle: ""
    readonly property var preview: cards.find(d => d.handle === currentHandle) || cards[0] || null

    function restoreSelection() {
        if (!cards.length) return
        // A refresh can reorder the list or insert a newly connected device.
        // Keep Return and the preview on the same card.
        grid.currentIndex = Math.max(0, cards.findIndex(d => d.handle === currentHandle))
        if (grid.activeFocus) grid.positionViewAtIndex(grid.currentIndex, GridView.Contain)
    }
    onCardsChanged: Qt.callLater(restoreSelection)

    function focusFirst() {
        if (!cards.length && strip && links.count) {
            links.itemAt(0).forceActiveFocus(Qt.TabFocusReason)
            return
        }
        const index = cards.findIndex(d => d.handle === currentHandle)
        if (index < 0 && strip) {
            const linkIndex = adapters.findIndex(d => d.handle === currentHandle)
            if (linkIndex >= 0) { links.itemAt(linkIndex).forceActiveFocus(Qt.TabFocusReason); return }
        }
        focusCard(Math.max(0, index))
    }

    function focusCard(index) {
        if (!cards.length) return
        if (index >= cards.length && strip) {
            links.itemAt(Math.min(index % columns, links.count-1)).forceActiveFocus(Qt.TabFocusReason)
            return
        }
        grid.currentIndex = Math.max(0, Math.min(cards.length-1, index))
        currentHandle = cards[grid.currentIndex].handle
        grid.positionViewAtIndex(grid.currentIndex, GridView.Contain)
        grid.forceActiveFocus(Qt.TabFocusReason)
    }

    GridView {
        id: grid
        objectName: "devices"
        width: home.listWidth + ui.gap
        height: home.height - (home.strip ? networkStrip.height + ui.gap : 0)
        clip: true
        focus: true
        // The grid keeps the focus and the arrows move the choice, so say what they land on.
        Accessible.role: Accessible.List
        Accessible.name: "Devices"
        readonly property var chosen: activeFocus && home.cards[currentIndex] || null
        onChosenChanged: if (chosen) Accessible.announce(chosen.name + ", " + Devices.tag(chosen) + ", " + Devices.status(chosen))
        activeFocusOnTab: true
        keyNavigationEnabled: false
        boundsBehavior: Flickable.StopAtBounds
        cellWidth: Math.floor(width / home.columns)
        cellHeight: Math.max(ui.glass ? 105 + 4*ui.extra : home.stacked ? 212 + 5*ui.extra : 183 + 4*ui.extra,
                             Math.min(ui.glass ? 200 : 520, Math.floor((height + ui.gap) / home.rowsPerScreen)))
        model: home.cards
        ScrollBar.vertical: ScrollBar { width: 8 }
        Keys.onUpPressed: home.focusCard(currentIndex - home.columns)
        Keys.onDownPressed: home.focusCard(currentIndex + home.columns)
        Keys.onLeftPressed: home.focusCard(currentIndex - 1)
        Keys.onRightPressed: {
            if (home.inspector) viewButton.forceActiveFocus(Qt.TabFocusReason)
            else home.focusCard(currentIndex + 1)
        }
        Keys.onReturnPressed: event => { if (!event.isAutoRepeat) ui.show(home.cards[currentIndex]) }
        Keys.onEnterPressed: event => { if (!event.isAutoRepeat) ui.show(home.cards[currentIndex]) }
        Keys.onSpacePressed: event => { if (!event.isAutoRepeat) ui.show(home.cards[currentIndex]) }
        delegate: AbstractButton {
            id: tile
            required property int index
            required property var modelData
            readonly property var card: modelData
            readonly property color hue: Devices.hue(card)
            readonly property bool highlighted: grid.activeFocus && GridView.isCurrentItem
            readonly property bool inspecting: home.inspector && home.preview?.handle === card.handle
            readonly property bool lit: down || hovered || highlighted || inspecting
            readonly property int margin: ui.small ? 12 : 16
            readonly property int artWidth: home.stacked ? width : ui.glass ? Math.min(width*.27, height*1.17) : width*.395
            width: grid.cellWidth - ui.gap
            height: grid.cellHeight - ui.gap
            hoverEnabled: true
            focusPolicy: Qt.NoFocus
            objectName: "card-" + card.kind
            Accessible.name: card.name + ", " + Devices.tag(card) + ", " + Devices.status(card)
            Accessible.description: Devices.caption(card)
            onClicked: { home.currentHandle = card.handle; ui.show(card) }
            onHoveredChanged: {
                if (hovered && home.inspector) {
                    home.currentHandle = card.handle
                    grid.currentIndex = index
                }
            }
            background: Jewel {
                glass: ui.glass
                portrait: home.stacked
                focused: tile.highlighted
                lit: tile.lit
                hue: tile.hue
            }
            contentItem: Item {
                Rectangle {
                    visible: tile.inspecting
                    anchors.verticalCenter: parent.verticalCenter
                    width: 4; height: parent.height * .5
                    color: tile.hue
                }
                Art {
                    opacity: tile.card.attached === false ? .42 : 1
                    x: 6
                    width: tile.artWidth - 12
                    height: home.stacked ? Math.max(0, labels.y - 10) : Math.min(width*.83, tile.height-10)
                    y: home.stacked ? 5 : (tile.height-height)/2
                    kind: tile.card.kind
                    hue: tile.hue
                    glass: ui.glass
                    scale: ui.reducedMotion ? 1 : tile.down ? .96 : tile.lit && !ui.glass ? 1.04 : 1
                    Behavior on scale {
                        enabled: !ui.reducedMotion
                        NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                    }
                }
                Column {
                    id: labels
                    x: home.stacked ? tile.margin : tile.artWidth + 4
                    width: tile.width - x - tile.margin - (ui.glass ? 22 : 0)
                    y: home.stacked ? tile.height - height - 12 : (tile.height - height) / 2
                    spacing: ui.glass || home.stacked ? 3 : 8
                    readonly property int align: home.stacked ? Text.AlignHCenter : Text.AlignLeft
                    Ink {
                        Accessible.ignored: true
                        width: parent.width
                        mono: true; pixels: (ui.small ? 10 : 11) + ui.extra
                        text: Devices.tag(tile.card)
                        color: tile.hue
                        horizontalAlignment: labels.align
                        maximumLineCount: 1; elide: Text.ElideRight
                    }
                    Ink {
                        Accessible.ignored: true
                        width: parent.width
                        text: Devices.displayName(tile.card)
                        pixels: (ui.glass ? 18 : home.stacked ? 19 : 23) + ui.extra
                        font.weight: Font.Bold
                        horizontalAlignment: labels.align
                        maximumLineCount: ui.glass ? 1 : 2
                        elide: Text.ElideRight; wrapMode: Text.Wrap
                    }
                    Ink {
                        Accessible.ignored: true
                        width: parent.width
                        text: Devices.status(tile.card)
                        color: tile.card.attention ? tile.hue : ui.dim
                        pixels: (ui.small ? 13 : 14) + ui.extra
                        horizontalAlignment: labels.align
                        maximumLineCount: ui.glass ? 1 : 2
                        elide: Text.ElideRight; wrapMode: Text.Wrap
                    }
                    Ink {
                        Accessible.ignored: true
                        visible: !ui.glass
                        width: parent.width
                        text: Devices.caption(tile.card) + "  ›"
                        font.weight: Font.DemiBold
                        pixels: 13 + ui.extra
                        horizontalAlignment: labels.align
                        color: tile.lit ? "#ffffff" : tile.hue
                        maximumLineCount: 1; elide: Text.ElideRight
                    }
                }
                Glyph {
                    visible: ui.glass
                    x: tile.width - 33; y: (tile.height - height)/2
                    width: 18; height: 18; symbol: "arrow"
                    tint: tile.lit ? tile.hue : ui.dim
                }
            }
        }
    }
    Item {
        id: inspect
        visible: home.inspector && !!home.preview
        x: grid.width
        width: Math.max(0, parent.width - x)
        height: grid.height
        readonly property color hue: home.preview ? Devices.hue(home.preview) : ui.dim
        Jewel {
            anchors.fill: parent
            hue: inspect.hue; showcase: true; glass: true; lit: true
            artBottom: Math.max(0, captions.y - 6)
        }
        Art {
            anchors.horizontalCenter: parent.horizontalCenter
            opacity: home.preview?.attached === false ? .42 : 1
            kind: home.preview?.kind || ""
            hue: inspect.hue; glass: true
            y: 7
            height: Math.max(0, captions.y - 16)
            width: parent.width*.76
        }
        Column {
            id: captions
            x: 20; width: Math.max(0, parent.width - 2*x)
            y: Math.min(parent.height - height - 18, parent.height*.59)
            spacing: 9
            Ink {
                width: parent.width
                pixels: (ui.width < 1080 ? 23 : 28) + ui.extra
                text: Devices.displayName(home.preview)
                font.weight: Font.Bold
                horizontalAlignment: Text.AlignHCenter
                maximumLineCount: 2; wrapMode: Text.Wrap; elide: Text.ElideRight
            }
            Ink {
                width: parent.width; color: ui.dim
                text: home.preview ? Devices.status(home.preview) : ""
                pixels: 15 + ui.extra; horizontalAlignment: Text.AlignHCenter
                maximumLineCount: 2; elide: Text.ElideRight
            }
            Chip {
                id: viewButton
                objectName: "inspect"
                text: home.preview ? Devices.caption(home.preview) : ""
                x: (parent.width-width)/2
                size: 14 + ui.extra; height: 39
                accent: inspect.hue; primary: true
                onClicked: ui.show(home.preview)
                Keys.onLeftPressed: home.focusFirst()
            }
        }
    }

    Row {
        id: networkStrip
        visible: home.strip
        width: parent.width
        y: parent.height - height
        height: ui.small ? 72 : 82
        Repeater {
            id: links
            model: home.strip ? home.adapters : []
            delegate: AbstractButton {
                id: network
                required property int index
                required property var modelData
                objectName: "network-" + modelData.kind
                width: Math.floor(networkStrip.width / links.count)
                height: networkStrip.height
                hoverEnabled: true
                activeFocusOnTab: true
                Accessible.name: modelData.name + ", " + Devices.connection(modelData)
                Accessible.description: modelData.handle ? "Connection details" : modelData.state
                onClicked: {
                    if (modelData.handle) home.currentHandle = modelData.handle
                    ui.connection(modelData)
                }
                Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
                Keys.onEnterPressed: event => { if (!event.isAutoRepeat) click() }
                Keys.onUpPressed: home.focusCard(home.cards.length-1)
                Keys.onLeftPressed: if (index > 0) links.itemAt(index-1).forceActiveFocus()
                Keys.onRightPressed: if (index+1 < links.count) links.itemAt(index+1).forceActiveFocus()
                background: Rectangle {
                    color: network.hovered || network.activeFocus ? "#1e2e42" : "transparent"
                    radius: 6
                    border.color: network.activeFocus ? "#ffffff" : "transparent"
                    border.width: 2
                    Rectangle { width: parent.width; height: 1; color: "#33495f" }
                    Rectangle { visible: network.index > 0; width: 1; y: 10; height: parent.height-20; color: "#304255" }
                }
                contentItem: Item {
                    Glyph {
                        id: sign
                        symbol: network.modelData.kind
                        tint: Devices.hue(network.modelData)
                        width: ui.small ? 25 : 32; height: width
                        x: ui.small ? 7 : 18
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Column {
                        x: sign.x + sign.width + (ui.small ? 8 : 14)
                        width: parent.width - x - 8
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Ink {
                            Accessible.ignored: true
                            width: parent.width
                            text: network.modelData.name
                            pixels: (ui.small ? 14 : 16) + ui.extra
                            font.weight: Font.DemiBold
                            maximumLineCount: 1; elide: Text.ElideRight
                        }
                        Ink {
                            Accessible.ignored: true
                            width: parent.width
                            text: Devices.connection(network.modelData)
                            pixels: (ui.small ? 12 : 14) + ui.extra
                            color: network.modelData.attention ? ui.amber : ui.dim
                            maximumLineCount: 2; elide: Text.ElideRight
                        }
                    }
                }
            }
        }
    }
}
