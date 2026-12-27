import QtQuick
import QtQuick.Controls as Controls
import qs

Item {
    id: panel
    required property var session
    required property bool editing
    readonly property bool navigationReady: visible && enabled && !editing && session.expanded
        && !session.waiting && !session.closing && !session.failed && !session.focusTransfer
        && !session.reviewing && !session.applying && !session.requestingMic && !session.listening && !session.decoding
    readonly property var info: session.view.disks || ({})
    readonly property var drives: info.drives || []
    readonly property var current: drives[info.selected]
    readonly property bool compact: height < 470
    readonly property int split: Math.round(width * .385)
    readonly property int gap: compact ? 16 : 23
    function focusRefresh() { update.forceActiveFocus(Qt.TabFocusReason) }
    function choose(id) {
        if (!session.waiting) session.send({type: "choose", id: id})
    }
    function hue(disk, part) {
        const colors = [Theme.bright, Theme.second, Theme.good, Theme.amber].concat(Theme.spectrum)
        return colors[(disk + part) % colors.length]
    }
    function reveal(item, scroller) {
        const y = item.mapToItem(scroller.contentItem, 0, 0).y
        scroller.contentY = Math.max(0, Math.min(y, Math.max(scroller.contentY, y + item.height - scroller.height)))
    }

    Shortcut {
        sequences: panel.info.count?.nested ? ["Alt+Left", "Alt+Up"] : ["Alt+Left"]
        enabled: panel.navigationReady
        autoRepeat: false
        onActivated: back.triggered()
    }
    Shortcut {
        sequence: "F5"
        enabled: panel.navigationReady && !panel.session.view.scan
        autoRepeat: false
        // The visible Refresh button doubles as Stop during a count.
        onActivated: panel.choose("disk-refresh")
    }
    Action {
        id: back
        x: -10; glyph: "left"; quiet: true
        tint: Theme.secondary
        text: panel.info.count ? (panel.info.count.nested ? "Up one folder" : "Partitions") : "Storage"
        onTriggered: panel.choose(panel.info.count ? "folder-back" : "space")
    }
    Ink {
        anchors.left: back.right; anchors.leftMargin: 12
        anchors.verticalCenter: back.verticalCenter
        font.pixelSize: 24; font.weight: Font.DemiBold
        text: panel.info.count ? "Space by folder and file" : "Disk map"
    }
    Ink {
        anchors.verticalCenter: back.verticalCenter
        anchors.right: update.left; anchors.rightMargin: 15
        font.pixelSize: 13; color: panel.info.count?.notice ? Theme.amber : Theme.secondary
        text: panel.info.count?.notice || (panel.session.view.scan ? (panel.info.count ? "Counting…" : "Reading disks…")
             : panel.info.count ? "Read-only count" : (panel.info.stamp ? "As of " + panel.info.stamp : ""))
    }
    Action {
        id: update
        anchors.right: parent.right
        glyph: panel.session.view.scan ? "close" : "refresh"
        text: panel.session.view.scan ? "Stop" : "Refresh"
        tint: panel.session.view.scan ? Theme.amber : Theme.bright
        onTriggered: panel.choose(panel.session.view.scan ? "disk-stop" : "disk-refresh")
    }
    Ink {
        id: notice
        y: 44; width: parent.width
        color: Theme.amber; text: panel.info.error || ""
        wrapMode: Text.Wrap
    }
    Loader {
        y: panel.compact ? 48 : 60
        width: parent.width; height: parent.height - y
        active: !!panel.info.count
        sourceComponent: DiskCount { session: panel.session }
    }
    Item {
        visible: !panel.info.count && !!panel.current
        y: (panel.compact ? 48 : 60) + (notice.text ? notice.height + 5 : 0)
        width: parent.width; height: parent.height - y
        Rectangle { x: panel.split; width: 1; height: parent.height; color: Theme.hairline }
        Ink {
            small: true
            text: "DISKS   /   " + panel.drives.length + "     ·     PARTITION LAYOUT"
        }
        Controls.ScrollView {
            id: disks
            y: 27; width: panel.split - panel.gap
            height: parent.height - y
            contentWidth: availableWidth
            clip: true
            Column {
                width: disks.availableWidth - 9
                spacing: panel.compact ? 7 : 12
                Repeater {
                    model: panel.drives
                    Controls.AbstractButton {
                        id: drive
                        required property int index
                        required property var modelData
                        readonly property bool selected: panel.info.selected === index
                        readonly property color light: panel.hue(index, 0)
                        width: parent.width
                        height: panel.compact ? 99 : 119
                        hoverEnabled: true
                        focusPolicy: Qt.StrongFocus
                        Accessible.name: modelData.title + " " + modelData.kind + " " + modelData.amount
                        Accessible.selected: selected
                        onActiveFocusChanged: if (activeFocus) panel.reveal(this, disks.contentItem)
                        Keys.onReturnPressed: click()
                        onClicked: panel.choose(modelData.id)
                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                        background: Rectangle {
                            radius: 11
                            color: Theme.alpha(drive.light, drive.selected ? .105 : drive.hovered ? .08 : .024)
                            border.color: drive.visualFocus ? Theme.ink : drive.selected ? drive.light
                                        : drive.hovered ? Theme.alpha(drive.light, .65) : Theme.hairline
                            Behavior on color { enabled: !Theme.calm; ColorAnimation { duration: 135 } }
                        }
                        Ink {
                            x: 14; y: panel.compact ? 9 : 14
                            font.pixelSize: 20; icon: drive.modelData.usb ? "usb" : "drive"
                            color: drive.light
                        }
                        Ink {
                            id: model
                            x: 44; y: panel.compact ? 9 : 14
                            width: capacity.x - x - 6
                            text: drive.modelData.title; font.weight: Font.DemiBold; font.pixelSize: 17
                            elide: Text.ElideMiddle
                        }
                        Ink {
                            id: capacity
                            anchors.right: parent.right; anchors.rightMargin: 14; anchors.baseline: model.baseline
                            text: drive.modelData.amount; numeric: true; font.pixelSize: 17
                        }
                        Ink {
                            x: 14; y: model.y + 25; width: parent.width - 26
                            text: drive.modelData.kind + (model.text !== drive.modelData.name ? "   ·   " + drive.modelData.name : "")
                            color: drive.selected ? drive.light : Theme.secondary; font.pixelSize: 13
                        }
                        // One illuminated edge per partition. Keep unallocated gaps dark.
                        Canvas {
                            id: rail
                            x: 12; width: parent.width - 24
                            anchors.bottom: parent.bottom; anchors.bottomMargin: panel.compact ? 8 : 13
                            height: panel.compact ? 32 : 38
                            property var parts: drive.modelData.parts
                            onPartsChanged: requestPaint()
                            onWidthChanged: requestPaint()
                            onHeightChanged: requestPaint()
                            onPaint: {
                                const c = getContext("2d"), w = width-4, h = height-10
                                c.reset()
                                c.fillStyle = Theme.alpha(Theme.base,.8)
                                c.fillRect(2,4,w,h)
                                for (let i=0; i<parts.length; ++i) {
                                    const p = parts[i], color = panel.hue(drive.index,i)
                                    const x = 2+Math.floor(w*p.start), r = 2+Math.min(w,Math.ceil(w*(p.start+p.share)))
                                    const cut = Math.min(6,Math.max(0,(r-x-1)/3))
                                    c.save()
                                    c.beginPath()
                                    c.moveTo(x,4+cut); c.lineTo(x+cut,4); c.lineTo(r-1,4)
                                    c.lineTo(r-1,4+h-cut); c.lineTo(r-1-cut,4+h); c.lineTo(x,4+h); c.closePath()
                                    const fill = c.createLinearGradient(0,4,0,4+h)
                                    fill.addColorStop(0, Theme.mix(color,"white",.6))
                                    fill.addColorStop(.12, Theme.alpha(color,.76))
                                    fill.addColorStop(.44, Theme.alpha(color,.36))
                                    fill.addColorStop(.54, Theme.alpha(color,.15))
                                    fill.addColorStop(.93, Theme.alpha(color,.47))
                                    fill.addColorStop(1, color)
                                    c.fillStyle = fill; c.fill()
                                    c.strokeStyle = Theme.alpha(color,.93); c.lineWidth = 1; c.stroke()
                                    c.clip()
                                    c.fillStyle = Theme.alpha(Theme.base,.17)
                                    for (let y=7; y<h+4; y+=3) c.fillRect(x,y,r-x,1)
                                    c.fillStyle = Theme.alpha(color,.23)
                                    for (let j=x+18; j<r; j+=35) {
                                        c.beginPath(); c.moveTo(j,4); c.lineTo(j+7,4)
                                        c.lineTo(j-9,4+h); c.lineTo(j-16,4+h); c.closePath(); c.fill()
                                    }
                                    c.restore()
                                }
                                // Pin subpixel partitions at their true offset, never widen a slice.
                                for (let i=0; i<parts.length; ++i) {
                                    if (parts[i].share*w >= 4) continue
                                    const x = Math.round(2+w*parts[i].start)
                                    c.fillStyle = panel.hue(drive.index,i)
                                    c.fillRect(x,1,2,h+6)
                                    c.fillRect(x-2,1,6,3)
                                }
                                c.fillStyle = Theme.alpha(Theme.ink,.4)
                                for (let i=0; i<=20; ++i) c.fillRect(Math.round(2+w*i/20),height-4,1,i%5 ? 2 : 4)
                            }
                            Repeater {
                                model: rail.parts
                                Ink {
                                    required property var modelData
                                    readonly property real span: (rail.width-4)*modelData.share
                                    x: 2+(rail.width-4)*modelData.start + (span-width)/2
                                    y: (rail.height-height)/2 - 1
                                    visible: span >= implicitWidth+10
                                    text: modelData.name
                                    font.pixelSize: 13; font.weight: Font.DemiBold
                                    color: "white"
                                    style: Text.Outline
                                    styleColor: "#c0000000"
                                }
                            }
                        }
                    }
                }
            }
        }
        Item {
            id: side
            x: panel.split + panel.gap
            width: parent.width - x; height: parent.height
            Ink {
                small: true; width: parent.width
                text: "PARTITIONS   /   " + (panel.current?.name || "")
                color: Theme.bright
            }
            Flickable {
                id: volumes
                y: 25; width: parent.width; height: parent.height - y
                contentHeight: sections.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                Controls.ScrollBar.vertical: Controls.ScrollBar {
                    policy: volumes.contentHeight > volumes.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
                }
                Column {
                    id: sections
                    width: volumes.width - 13
                    spacing: panel.compact ? 10 : 16
                    Repeater {
                        model: panel.info.parts || []
                        Column {
                            id: part
                            required property int index
                            required property var modelData
                            readonly property color light: panel.hue(panel.info.selected, index)
                            width: parent.width
                            spacing: 5
                            Item {
                                width: parent.width; height: 29
                                Rectangle {
                                    x: 3; y: 10; width: 10; height: 10; rotation: 45; color: part.light
                                    border.color: Theme.mix(part.light, "white", .6)
                                }
                                Ink {
                                    x: 25; width: size.x - x - 4; height: parent.height
                                    text: part.modelData.name + (part.modelData.format ? "   ·   " + part.modelData.format : "")
                                    font.pixelSize: 17; font.weight: Font.DemiBold
                                }
                                Ink {
                                    id: size
                                    anchors.right: parent.right; height: parent.height
                                    text: part.modelData.amount; numeric: true; font.pixelSize: 18
                                }
                            }
                            Ink {
                                visible: !part.modelData.mounts.length
                                text: part.modelData.format === "swap" ? "Swap space" : "Not mounted"
                                color: Theme.secondary
                            }
                            Ink {
                                width: parent.width
                                visible: !!text
                                text: part.modelData.mounts.some(m => m.pool) ? "Shared across disks"
                                    : part.modelData.shared ? "These mounts share one pool of space."
                                    : part.modelData.mounts.length > 1 ? "Mounts can share space. Don’t add these totals."
                                    : part.modelData.layered ? "Space belongs to the mounted volume." : ""
                                color: Theme.secondary; font.pixelSize: 13; wrapMode: Text.Wrap
                            }
                            Repeater {
                                model: part.modelData.mounts
                                Column {
                                    id: point
                                    required property var modelData
                                    required property int index
                                    readonly property var m: modelData
                                    readonly property bool meter: !!m.total && (!part.modelData.shared || index === part.modelData.mounts.length-1)
                                    width: parent.width; spacing: 4
                                    Item {
                                        width: parent.width
                                        height: Math.max(34, mountLabel.implicitHeight)
                                        Ink {
                                            id: mountLabel
                                            width: parent.width - (count.visible ? count.width + 9 : 0)
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: (point.m.label !== point.m.path ? point.m.label + "   " : "") + point.m.path
                                                + (point.m.fs !== part.modelData.format ? "   ·   " + point.m.fs : "")
                                                + (point.m.ro ? "   ·   Read-only" : "")
                                                + (point.m.pack ? "   ·   Backpack" : "")
                                            wrapMode: Text.Wrap
                                        }
                                        Action {
                                            id: count
                                            visible: !point.m.reason
                                            anchors.right: parent.right; height: 32
                                            text: "Count files"; glyph: "search"; tint: Theme.mix(part.light,Theme.ink,.28)
                                            Accessible.name: text + " in " + point.m.path
                                            onActiveFocusChanged: if (activeFocus) panel.reveal(this, volumes)
                                            onTriggered: panel.choose(point.m.id)
                                        }
                                    }
                                    Rectangle {
                                        visible: point.meter
                                        width: parent.width; height: 8; radius: 2
                                        color: Theme.alpha(part.light,.15)
                                        Rectangle {
                                            width: parent.width * (point.m.fraction || 0); height: parent.height
                                            radius: 2
                                            gradient: Gradient {
                                                orientation: Gradient.Horizontal
                                                GradientStop { position: 0; color: Theme.alpha(part.light,.65) }
                                                GradientStop { position: .95; color: part.light }
                                                GradientStop { position: 1; color: Theme.mix(part.light,"white",.65) }
                                            }
                                        }
                                    }
                                    Row {
                                        width: parent.width; height: 23; visible: point.meter
                                        Repeater {
                                            model: [point.m.used + " used", point.m.total + " total", point.m.free + " free"]
                                            Ink {
                                                required property int index
                                                required property string modelData
                                                width: parent.width/3; height: parent.height
                                                font.pixelSize: panel.compact ? 14 : 15
                                                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 11
                                                color: index === 2 ? Theme.mix(part.light, Theme.ink, .35) : index === 0 ? Theme.ink : Theme.secondary
                                                horizontalAlignment: [Text.AlignLeft,Text.AlignHCenter,Text.AlignRight][index]
                                                text: modelData; numeric: true
                                            }
                                        }
                                    }
                                    Ink {
                                        width: parent.width; visible: !!text
                                        text: point.m.reason || (!point.m.total ? "Space unavailable" :
                                            point.meter && point.m.reserve ? point.m.reserve + " set aside" : "")
                                        color: point.m.reason ? Theme.amber : Theme.secondary; font.pixelSize: 13
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                            Rectangle { width: parent.width; height: 1; color: Theme.hairline }
                        }
                    }
                }
                Connections {
                    target: panel
                    function onCurrentChanged() { volumes.contentY = 0 }
                }
            }
        }
    }
}
