import QtQuick
import Quickshell
import QtQuick.Controls
import qs

Item {
    id: finding
    required property var session
    readonly property var card: session.view
    readonly property bool review: !!card.review
    readonly property color accent: review || card.partial ? Theme.amber : card.kind === "result" ? Theme.good : Theme.bright
    function focusApproval() {
        if (approve.enabled) approve.forceActiveFocus(Qt.TabFocusReason)
        else scroll.forceActiveFocus(Qt.TabFocusReason)
    }
    function resumePick() { return checklist.resumePick() }
    onCardChanged: {
        if (!card.picking) scroll.contentY = 0
        copy.copied = false
    }
    Loader {
        anchors.fill: parent
        active: !!finding.card.storage && !finding.card.disks
        sourceComponent: Storage { session: finding.session }
    }
    Action {
        visible: !finding.card.storage
        id: back
        x: -11
        glyph: "left"
        text: Theme.w.back || ""
        quiet: true
        tint: Theme.secondary
        enabled: !finding.session.waiting
        onTriggered: finding.session.send({type: "home"})
    }
    Rectangle {
        visible: finding.review
        x: -13; y: 45
        width: parent.width + 26
        height: choices.y + choices.height + 14 - y
        radius: 18
        color: Theme.alpha(Theme.amber, 0.046)
        border.color: Theme.alpha(Theme.amber, 0.65)
    }
    Flickable {
        id: scroll
        visible: !finding.card.storage
        y: back.y + back.height + 18
        width: parent.width
        height: Math.min(contentHeight, parent.height - y - (choices.height > 0 ? choices.height + 24 : 2))
        clip: true
        contentHeight: body.height + 5
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar {
            policy: scroll.interactive ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
        }
        Keys.onDownPressed: {
            contentY = Math.min(contentHeight - height, contentY + 40)
            if (approve.enabled) finding.focusApproval()
        }
        Column {
            id: body
            y: 4
            width: scroll.width - 8
            spacing: finding.card.checklist?.length || finding.card.picking ? 8 : finding.review || finding.card.choices?.length > 2 ? 10 : 15
            Ink {
                visible: !!text
                text: ((finding.session.applying ? Theme.w.working : finding.card.eyebrow) || "").toUpperCase()
                color: finding.accent
                small: true; width: parent.width
            }
            Ink {
                width: parent.width
                text: finding.card.title || ""
                font.weight: Font.DemiBold; font.pixelSize: finding.height < 485 ? 23 : 27
                font.letterSpacing: -0.5
                wrapMode: Text.Wrap
                elide: Text.ElideNone
            }
            Ink {
                visible: !!text
                width: parent.width
                text: finding.card.purpose || ""
                font.pixelSize: 17; lineHeight: 1.24
                wrapMode: Text.Wrap
                elide: Text.ElideNone
            }
            Rectangle {
                visible: !!finding.card.shotImage
                width: parent.width
                height: Math.min(240, width * 0.56, finding.height * (finding.card.body?.includes("\n") ? 0.33 : 0.39))
                radius: 11
                color: Theme.alpha(Theme.base, 0.5)
                border.color: Theme.alpha(Theme.ink, 0.15)
                Image {
                    anchors.fill: parent
                    anchors.margins: 5
                    source: finding.card.shotImage || ""
                    cache: false
                    fillMode: Image.PreserveAspectFit
                    mipmap: true
                    Accessible.name: finding.card.title || ""
                }
            }
            Flow {
                visible: !!finding.card.shotImage && !finding.review
                width: parent.width
                spacing: 7
                Repeater {
                    model: (finding.card.choices || []).filter(c => c.inline)
                    Action {
                        required property var modelData
                        text: modelData.text
                        glyph: modelData.icon
                        enabled: !finding.session.waiting
                        onTriggered: finding.session.send({type: "choose", id: modelData.id})
                    }
                }
            }
            Rectangle {
                visible: finding.review && !!finding.card.source && !!finding.card.target
                width: parent.width
                height: Math.max(52, fromLabel.implicitHeight + 16, toLabel.implicitHeight + 16)
                radius: 11
                color: Theme.alpha(finding.accent, 0.09)
                Ink {
                    id: fromLabel
                    x: 10
                    height: parent.height; width: parent.width / 2 - 31
                    text: finding.card.source || ""
                    wrapMode: Text.Wrap
                    elide: Text.ElideNone
                    horizontalAlignment: Text.AlignHCenter
                }
                Ink {
                    anchors.centerIn: parent
                    icon: "arrows-right"
                    color: finding.accent
                    font.pixelSize: 21
                }
                Ink {
                    id: toLabel
                    x: parent.width / 2 + 21
                    height: parent.height; width: parent.width / 2 - 31
                    text: finding.card.target || ""
                    wrapMode: Text.Wrap
                    elide: Text.ElideNone
                    color: finding.accent
                    horizontalAlignment: Text.AlignHCenter
                }
            }
            Loader {
                id: microphone
                width: parent.width
                height: active ? 80 : 0
                active: !!finding.card.meter && finding.session.meterToken === finding.card.meter.token
                    && finding.visible && finding.session.expanded
                    && !finding.session.waiting && !finding.session.closing && !finding.session.failed
                visible: active
                source: "MicrophoneMeter.qml"
                onLoaded: {
                    item.done.connect(finding.session.finishMeter)
                    item.start(finding.card.meter)
                }
                onStatusChanged: if (status === Loader.Error && finding.card.meter)
                    Qt.callLater(finding.session.finishMeter, finding.card.meter.token, "unavailable")
            }
            SettingSample {
                width: parent.width
                height: finding.card.kind === "preview" && picture ? Math.min(180, width * 0.5)
                      : colorStrip ? 72 : finding.height < 485 ? 43 : 56
                sample: finding.card.preview || ({})
            }
            Rectangle {
                visible: !!finding.card.preview?.duration || finding.card.fraction != null
                width: parent.width
                height: 4
                radius: 2
                color: Theme.alpha(finding.accent, 0.14)
                Rectangle {
                    width: parent.width * (finding.card.fraction ?? finding.card.preview?.fraction ?? 0)
                    height: parent.height
                    radius: 2
                    color: finding.accent
                }
            }
            DriveChart {
                visible: !!finding.card.disk
                width: parent.width
                reading: finding.card.disk || ({})
                caption: finding.card.diskLabel || ""
            }
            Ink {
                visible: !!text
                width: parent.width
                text: finding.card.body || ""
                font.pixelSize: 16; lineHeight: 1.25
                color: Theme.secondary
                wrapMode: Text.Wrap
                elide: Text.ElideNone
            }
            Checklist {
                id: checklist
                width: parent.width
                items: finding.card.picking ? finding.card.choices.filter(c => c.selectable) : finding.card.checklist || []
                enabled: !finding.session.waiting
                onPicked: key => finding.session.send({type: "choose", id: key})
                onFocused: row => {
                    const top = row.mapToItem(body, 0, 0).y
                    scroll.contentY = Math.max(0, Math.min(top,
                            Math.max(scroll.contentY, top + row.height + 5 - scroll.height)))
                }
            }
            Ink {
                visible: !!text
                width: parent.width
                text: finding.card.code || finding.card.detail || ""
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                color: finding.card.code ? Theme.bright : Theme.secondary
                font.family: "monospace"
            }
            Ink {
                visible: !!text
                width: parent.width
                text: finding.card.prompt || ""
                color: Theme.bright
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
                height: 38
                verticalAlignment: Text.AlignBottom
            }
            Repeater {
                // The strip already has Stop, except while it shows another job's result.
                model: finding.card.storage || finding.card.jobId && !finding.session.jobs.news ? [] : (finding.card.choices || []).filter(c => !c.inline && !c.footer && !c.selectable)
                Rectangle {
                    required property var modelData
                    width: parent.width
                    height: modelData.fraction != null ? 40 : Math.max(47, 19 + (modelData.fontSize || 0) * 1.5)
                    radius: 10
                    color: Theme.alpha(Theme.bright, 0.06)
                    border.color: Theme.alpha(Theme.bright, 0.18)
                    Rectangle {
                        visible: parent.modelData.fraction != null
                        x: 8; y: parent.height - 5
                        width: (parent.width - 16) * (parent.modelData.fraction || 0)
                        height: 3; radius: 1.5
                        color: Theme.bright
                    }
                    Action {
                        anchors.fill: parent
                        row: true
                        glyph: parent.modelData.icon
                        text: parent.modelData.label || parent.modelData.text
                        amount: parent.modelData.amount || ""
                        preview: parent.modelData
                        Accessible.name: parent.modelData.text
                        enabled: !finding.session.waiting
                        onActiveFocusChanged: if (activeFocus) {
                            const top = mapToItem(body, 0, 0).y
                            scroll.contentY = Math.max(0, Math.min(top,
                                    Math.max(scroll.contentY, top + height + 5 - scroll.height)))
                        }
                        onTriggered: finding.session.send({type: "choose", id: parent.modelData.id})
                    }
                }
            }
        }
    }
    Flow {
        id: choices
        visible: !finding.card.storage
        y: scroll.y + scroll.height + 14
        width: parent.width
        spacing: 9
        PadButton {
            visible: finding.review && !!finding.session.hands
            button: finding.session.hands?.yes || ({})
            maker: finding.session.hands?.style || ""
            held: finding.session.held.hold === "yes"
            milliseconds: finding.session.held.milliseconds || 700
        }
        Action {
            id: approve
            enterOnly: !!finding.card.dictated
            visible: finding.review
            approval: true
            enabled: !finding.session.listening && !finding.session.decoding && !finding.session.waiting && !finding.session.failed && scroll.contentY + scroll.height >= scroll.contentHeight - 1
            tint: Theme.amber
            solid: true
            text: (finding.session.applying ? Theme.w.working : finding.card.confirm) || ""
            onTriggered: finding.session.send({type: "approve", review: finding.card.review})
        }
        PadButton {
            visible: finding.review && !!finding.session.hands
            button: finding.session.hands?.no || ({})
            maker: finding.session.hands?.style || ""
            held: finding.session.held.hold === "no"
            milliseconds: finding.session.held.milliseconds || 700
        }
        Action {
            visible: finding.review
            text: Theme.w.cancel || ""
            tint: Theme.ink
            enabled: !finding.session.waiting
            onTriggered: finding.session.send({type: "home"})
        }
        Action {
            visible: !!finding.card.category
            enabled: !finding.session.waiting
            glyph: "versions"
            text: Theme.w.listButton || ""
            onTriggered: finding.session.send({type: "list-category"})
        }
        Repeater {
            model: (finding.card.choices || []).filter(c => c.footer)
            Action {
                required property var modelData
                text: modelData.text
                glyph: modelData.icon
                enabled: !finding.session.waiting
                onTriggered: finding.session.send({type: "choose", id: modelData.id})
            }
        }
        Action {
            id: copy
            property bool copied: false
            visible: !!finding.card.code
            text: (copied ? Theme.w.copied : Theme.w.copy) || ""
            onTriggered: {
                Quickshell.clipboardText = finding.card.code
                copied = true
            }
        }
        Action {
            visible: !!finding.card.command
            enabled: !finding.session.waiting
            link: true
            tint: hovered || visualFocus ? Theme.bright : Theme.secondary
            text: Theme.w.command || ""
            onTriggered: finding.session.send({type: "command"})
        }
    }
}
