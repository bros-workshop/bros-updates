import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell

ColumnLayout {
    id: editor
    implicitWidth: 1
    required property var studio
    readonly property var option: studio.option
    readonly property var entries: option.current || ({})
    readonly property bool ready: option.source === "now" && !studio.page.facts_pending && !studio.page.fact_error && !studio.pending[studio.token]
    // Keep the same buttons through owner readback. A new array on every
    // field change rebuilds the Repeater before Flow has positioned the items.
    readonly property string connectorNames: JSON.stringify(Array.from(new Set(Object.keys(entries).concat(
        Array.from(Quickshell.screens, screen => screen.name).filter(Boolean), added ? [added] : []))))
    readonly property var connectors: JSON.parse(connectorNames)
    property string added: ""
    property string selected: ""
    readonly property string connector: connectors.includes(selected) ? selected : connectors[0] || ""
    property bool adding: false
    property string fieldName: "background"
    readonly property var fields: option.fields || []
    readonly property var field: fields.find(f => f.name === fieldName) || fields[0] || {}
    readonly property var catalog: studio.options(studio.page)
    readonly property int columns: width >= 630 ? 4 : Math.max(2, Math.floor((width + 6) / 111))
    spacing: 7
    enabled: ready

    function choice(name, value) {
        return catalog.find(o => o.key === name)?.choices?.find(c => c.value === value)
    }
    function label(name, value) {
        return value === undefined ? "Inherit" : choice(name, value)?.label || value
    }
    function imageFor(name, value) {
        const preview = choice(name, value)?.preview
        return studio.localUrl(preview?.idle || preview?.image)
    }
    function change(value, removeConnector) {
        if (!ready || !connector) return
        const map = Object.assign(Object.create(null), entries)
        const rule = Object.assign({}, map[connector])
        if (value === undefined) delete rule[field.name]
        else rule[field.name] = value
        if (removeConnector || !Object.keys(rule).length) delete map[connector]
        else map[connector] = rule
        if (removeConnector && connector === added) added = ""
        studio.write("set", map)
    }
    function addConnector() {
        if (!ready || !nameInput.text.trim()) return
        added = nameInput.text
        selected = added
        adding = false
        nameInput.clear()
        fieldTabs.itemAt(0)?.forceActiveFocus()
    }

    component Line: Text {
        color: studio.ink
        font.family: studio.face
        font.pixelSize: 13
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    component Chip: Button {
        id: chip
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        property bool picked: false
        implicitHeight: 29
        leftPadding: 9
        rightPadding: 9
        contentItem: Line {
            text: chip.text
            color: chip.picked || chip.visualFocus ? studio.accent : studio.ink
            horizontalAlignment: Text.AlignHCenter
        }
        background: Rectangle {
            radius: 4
            color: chip.picked || chip.hovered ? Qt.tint(studio.panel, Qt.alpha(studio.accent, .09)) : studio.panel
            border.color: chip.visualFocus || chip.picked ? studio.accent : Qt.lighter(studio.panel, 1.8)
            border.width: chip.visualFocus ? 2 : 1
        }
        Keys.onReturnPressed: clicked()
    }

    RowLayout {
        Layout.fillWidth: true
        Line { text: studio.page.facts_pending ? "Loading displays…" : "Connector"; font.bold: true; Layout.fillWidth: true }
        Chip {
            visible: Object.prototype.hasOwnProperty.call(editor.entries, editor.connector)
            text: "Clear connector"
            Accessible.name: "Clear overrides for " + editor.connector
            onClicked: editor.change(undefined, true)
        }
        Chip {
            text: adding ? "Cancel" : "+ Add connector"
            onClicked: {
                adding = !adding
                if (adding) Qt.callLater(() => nameInput.forceActiveFocus())
            }
        }
    }
    RowLayout {
        visible: adding || (!connectors.length && ready)
        Layout.fillWidth: true
        TextField {
            id: nameInput
            objectName: "connectorName"
            Accessible.name: "Exact connector name"
            placeholderText: "Exact connector name"
            Layout.fillWidth: true
            color: studio.ink
            placeholderTextColor: studio.dim
            selectionColor: studio.accent
            selectedTextColor: studio.base
            font.family: studio.face
            background: Rectangle {
                color: studio.base
                border.color: nameInput.activeFocus ? studio.accent : studio.dim
                radius: 4
            }
            onAccepted: addConnector()
            Keys.onEscapePressed: { editor.adding = false; clear() }
        }
        Chip { text: "Select"; enabled: !!nameInput.text.trim(); onClicked: addConnector() }
    }
    Flow {
        id: connectorRow
        Layout.fillWidth: true
        spacing: 5
        // A real connector change can put all new chips at the origin for a
        // layout pass. A press must never land on a different display.
        property bool positioned: false
        enabled: positioned
        onPositioningComplete: positioned = true
        Repeater {
            model: editor.connectors
            onItemAdded: connectorRow.positioned = false
            onItemRemoved: connectorRow.positioned = false
            Chip {
                id: connectorChip
                required property string modelData
                readonly property var scene: editor.entries[modelData]?.background
                text: modelData
                picked: modelData === editor.connector
                Accessible.name: "Connector " + modelData
                implicitHeight: 36
                width: Math.min(editor.width, connectorLabel.implicitWidth + (art.visible ? 67 : 22))
                contentItem: RowLayout {
                    spacing: 7
                    Image {
                        id: art
                        visible: !!source.toString()
                        source: editor.imageFor("background", connectorChip.scene)
                        Layout.preferredWidth: 40
                        Layout.preferredHeight: 24
                        fillMode: Image.PreserveAspectCrop
                    }
                    Line {
                        id: connectorLabel
                        Layout.fillWidth: true
                        text: connectorChip.modelData
                        font.bold: connectorChip.picked
                        color: connectorChip.picked ? studio.accent : studio.ink
                    }
                }
                onClicked: { editor.selected = modelData; editor.adding = false }
            }
        }
    }
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: 1
        color: Qt.lighter(studio.panel, 1.7)
    }
    RowLayout {
        visible: !!editor.connector
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            id: fieldTabs
            model: editor.fields
            Chip {
                required property var modelData
                picked: editor.field.name === modelData.name
                text: modelData.label + " · " + editor.label(modelData.name, editor.entries[editor.connector]?.[modelData.name])
                onClicked: editor.fieldName = modelData.name
            }
        }
        Item { Layout.fillWidth: true }
        Chip {
            text: "Inherit"
            Accessible.name: "Inherit " + editor.field.label
            enabled: editor.entries[editor.connector]?.[editor.field.name] !== undefined
            opacity: enabled ? 1 : .48
            onClicked: editor.change(undefined, false)
        }
    }
    GridLayout {
        id: gallery
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        Layout.fillWidth: true
        visible: !!editor.connector
        columns: editor.columns
        columnSpacing: 5
        rowSpacing: 5
        Repeater {
            id: tiles
            model: editor.field.choices || []
            Chip {
                id: tile
                required property string modelData
                required property int index
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                Layout.preferredHeight: Math.min(100, Math.round(editor.width / editor.columns * .53) + 18)
                padding: 2
                leftPadding: 2
                rightPadding: 2
                text: editor.label(editor.field.name, modelData)
                picked: editor.entries[editor.connector]?.[editor.field.name] === modelData
                Accessible.name: editor.field.label + " " + text
                contentItem: Item {
                    Image {
                        anchors.fill: parent
                        source: editor.imageFor(editor.field.name, tile.modelData)
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                    }
                    Rectangle {
                        visible: tile.picked
                        anchors.top: parent.top
                        anchors.right: parent.right
                        width: 19
                        height: 15
                        color: studio.accent
                        Line { anchors.centerIn: parent; text: "✓"; color: studio.base; font.bold: true }
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 24
                        gradient: Gradient {
                            GradientStop { position: 0; color: "#99070b12" }
                            GradientStop { position: 1; color: "#f2070b12" }
                        }
                        Line {
                            anchors.fill: parent
                            anchors.leftMargin: 7
                            anchors.rightMargin: 4
                            text: tile.text
                            color: tile.picked ? studio.accent : "#f2f5ff"
                            font.bold: tile.picked
                        }
                    }
                }
                Keys.onLeftPressed: tiles.itemAt(Math.max(0, index-1)).forceActiveFocus()
                Keys.onRightPressed: tiles.itemAt(Math.min(tiles.count-1, index+1)).forceActiveFocus()
                Keys.onUpPressed: tiles.itemAt(Math.max(0, index-gallery.columns)).forceActiveFocus()
                Keys.onDownPressed: tiles.itemAt(Math.min(tiles.count-1, index+gallery.columns)).forceActiveFocus()
                onClicked: if (!picked) editor.change(modelData, false)
            }
        }
    }
}
