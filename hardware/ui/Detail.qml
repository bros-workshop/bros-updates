import QtQuick
import "."
import QtQuick.Controls
import "Devices.js" as Devices

Item {
    id: detail
    required property var ui
    readonly property var device: ui.selected
    readonly property var actions: Devices.links(device)
    readonly property color hue: device ? Devices.hue(device) : ui.dim
    readonly property bool stacked: ui.small
    readonly property int inset: stacked ? 6 : 22

    function focusFirst() {
        if (options.count) options.itemAt(0).forceActiveFocus(Qt.TabFocusReason)
        else body.forceActiveFocus(Qt.TabFocusReason)
    }

    Item {
        id: stage
        width: detail.stacked ? parent.width : parent.width*.39
        height: detail.stacked ? Math.max(65, Math.min(152, parent.height*.27)) : parent.height
        Jewel {
            anchors.fill: parent
            hue: detail.hue
            showcase: true
            glass: ui.glass
            lit: true
        }
        Art {
            anchors.centerIn: parent
            width: parent.width*.85; height: parent.height*.92
            hue: detail.hue; glass: ui.glass
            opacity: detail.device?.attached === false ? .42 : 1
            kind: detail.device?.kind || ""
        }
    }

    Flickable {
        id: body
        objectName: "deviceDetails"
        x: detail.stacked ? 0 : stage.width + ui.gap
        y: detail.stacked ? stage.height + ui.gap : 0
        width: parent.width - x
        height: Math.max(0, parent.height - y)
        contentWidth: width
        contentHeight: facts.height + facts.y + 8
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        activeFocusOnTab: contentHeight > height
        Accessible.role: Accessible.Pane
        Accessible.name: detail.device?.name || ""
        ScrollBar.vertical: ScrollBar {}
        Keys.onDownPressed: contentY = Math.min(Math.max(contentHeight-height, 0), contentY+50)
        Keys.onUpPressed: contentY = Math.max(0, contentY-50)
        Keys.onPressed: event => {
            if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
                const step = event.key === Qt.Key_PageUp ? -height * .8 : height * .8
                contentY = Math.max(0, Math.min(contentHeight - height, contentY + step))
                event.accepted = true
            }
        }
        Column {
            id: facts
            x: detail.inset
            y: Math.max(0, Math.min(detail.stacked ? 18 : body.height, (body.height-height-8)/2))
            width: body.width - 2*x - 8
            spacing: detail.stacked ? 10 : 14
            Ink {
                width: parent.width
                text: detail.device?.destination === "dock" ? "DESK" :
                      detail.device ? Devices.title(detail.device.kind).toUpperCase() : ""
                mono: true; color: detail.hue
                pixels: 12 + ui.extra
            }
            Ink {
                objectName: "deviceName"
                Accessible.role: Accessible.Heading
                width: parent.width
                text: detail.device?.name || ""
                wrapMode: Text.Wrap
                pixels: (ui.small ? 24 : 31) + ui.extra
                font.weight: Font.Bold
            }
            Ink {
                objectName: "deviceState"
                width: parent.width
                text: detail.device?.state || ""
                color: detail.hue
                pixels: 18 + ui.extra
                font.weight: Font.DemiBold
            }
            Ink {
                width: parent.width
                objectName: "deviceFacts"
                visible: !!text
                text: (detail.device?.facts || []).join("  ·  ")
                wrapMode: Text.Wrap
                pixels: 16 + ui.extra
            }
            Ink {
                width: parent.width
                visible: detail.device?.matches > 1
                text: (detail.device?.matches || 0) + " devices of this kind share this name."
                pixels: 14 + ui.extra
                color: ui.amber
            }
            Flow {
                width: parent.width
                spacing: 9
                visible: options.count > 0
                Repeater {
                    id: options
                    model: detail.actions
                    delegate: Chip {
                        required property int index
                        required property var modelData
                        objectName: "open-" + modelData.page
                        readonly property bool ejecting: modelData.page === "eject" && ui.ejecting
                        text: ejecting ? "Ejecting…" : modelData.title
                        enabled: !ejecting
                        size: 14 + ui.extra
                        height: 42
                        primary: index === 0
                        accent: detail.hue
                        onClicked: ui.follow(modelData.page)
                        onActiveFocusChanged: {
                            if (!activeFocus) return
                            const top = mapToItem(body.contentItem, 0, 0).y
                            if (body.contentY > top) body.contentY = top
                            else if (body.contentY + body.height < top + height)
                                body.contentY = top + height - body.height
                        }
                    }
                }
            }
            Ink {
                width: parent.width
                visible: !!text
                text: detail.device ? Devices.note(detail.device) : ""
                color: ui.dim
                pixels: 15 + ui.extra
            }
        }
    }
}
