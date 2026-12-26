import QtQuick
import "."
import QtQuick.Controls
import "PrintText.js" as Copy
import "Devices.js" as Devices

Item {
    id: page
    required property var ui
    readonly property var state: ui.printing
    readonly property var review: ui.review
    readonly property var device: ui.selected
    readonly property var queue: device?.queue
    readonly property var choices: state?.choices || []
    readonly property bool found: state?.proof === "advertisement_only"
    readonly property var checked: state?.checked
    readonly property var queueChoices: choices.filter(c => c.device === device?.handle && !c.job)
    readonly property bool interrupted: !!queue?.jobs.some(job => job.interrupted)
    readonly property bool needsAttention: interrupted || !!device?.attention || !!queue?.help ||
                                           Copy.uncertain(state, device?.handle, 0)
    readonly property bool testSent: state?.status === "verified" && state.attempted?.op === "hardware.queue.test"
                                     && state.attempted.device === device?.handle && !!state.job
    property bool received: false
    onStateChanged: received = false
    onDeviceChanged: received = false
    readonly property color hue: review?.choice.op === "hardware.job.cancel" ? "#ff9b9d"
                                 : needsAttention || review?.effect.all_jobs ? ui.amber : "#7ceeca"
    readonly property bool queueAction: !!review && !review.choice.op.startsWith("hardware.printer.")
    readonly property string subject: queueAction ? Devices.displayName(device) || review.choice.subject
                                      : review?.choice.subject || checked?.label ||
                                        (found ? "Printers" : Devices.displayName(device))
    readonly property var document: queue?.jobs.find(job => job.number === review?.choice.job)
    readonly property string summary: {
        if (review) {
            const choice = review.choice, effect = review.effect
            if (choice.job) return document?.interrupted ? "Stopped partway" : ""
            if (effect.all_jobs) return effect.shared ? "Everyone using this printer" : ""
            if (effect.encrypted !== null && effect.encrypted !== undefined) return ""
            return choice.op === "hardware.queue.test" ? "One page" : "Local network"
        }
        if (found) return "Nearby"
        if (checked) return ""
        if (interrupted) return "Stopped partway"
        if (queue?.help) return device.facts[0]
        if (testSent) return received ? "Test page printed" : "Test page sent"
        return ""
    }

    function focusFirst() {
        list.contentY = 0
        if (review) cancel.forceActiveFocus(Qt.TabFocusReason)
        else list.forceActiveFocus(Qt.TabFocusReason)
    }

    component Action: Chip {
        required property var offer
        objectName: "print-" + offer.op.split(".").pop() + (offer.job ? "-" + offer.job : "")
        text: Copy.action(offer, page.queue?.jobs.find(job => job.number === offer.job))
        visible: !!text
        height: 38
        size: 13 + page.ui.extra
        enabled: !page.ui.busy && !Copy.uncertain(page.state, offer.device, offer.job)
        onClicked: page.ui.choosePrint(offer)
        onActiveFocusChanged: {
            if (!activeFocus) return
            const y0 = mapToItem(list.contentItem, 0, 0).y
            if (list.contentY > y0) list.contentY = y0
            else if (list.contentY + list.height < y0 + height) list.contentY = y0 + height - list.height
        }
    }

    Item {
        id: stage
        width: ui.small ? parent.width : parent.width*.37
        height: ui.small ? 116 : parent.height
        Jewel {
            anchors.fill: parent; hue: page.hue; glass: ui.glass; showcase: true; lit: true
            artRight: ui.small ? title.x - 8 : width
            artBottom: ui.small ? height : Math.max(0, title.y - 8)
        }
        Art {
            id: art
            x: ui.small ? 8 : (parent.width-width)/2
            y: ui.small ? 8 : 16
            width: ui.small ? 124 : parent.width*.88
            height: ui.small ? 100 : Math.max(20, title.y-30)
            hue: page.hue; kind: "printer"; glass: ui.glass
        }
        Column {
            id: title
            x: ui.small ? 145 : 25
            width: parent.width - x - 20
            y: ui.small ? (parent.height-height)/2 : Math.min(parent.height*.62, parent.height-height-24)
            spacing: 6
            Ink {
                width: parent.width
                text: page.subject
                pixels: (ui.small ? 21 : 26) + ui.extra
                wrapMode: Text.Wrap
                maximumLineCount: ui.small ? 2 : 4
                elide: Text.ElideRight
                font.weight: Font.Bold
            }
            Ink {
                width: parent.width; text: page.summary
                color: page.hue; pixels: 14 + ui.extra
            }
        }
    }

    Flickable {
        id: list
        objectName: "print-content"
        x: ui.small ? 6 : stage.width + 24
        y: ui.small ? stage.height + 18 : 8
        width: parent.width - x
        height: Math.max(0, parent.height - y)
        contentWidth: width
        contentHeight: content.height + content.y + 4
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        activeFocusOnTab: contentHeight > height
        Accessible.role: Accessible.Pane
        Accessible.name: page.subject
        ScrollBar.vertical: ScrollBar {}
        Keys.onUpPressed: contentY = Math.max(0, contentY - 52)
        Keys.onDownPressed: contentY = Math.min(Math.max(0, contentHeight-height), contentY + 52)
        Column {
            id: content
            y: ui.small ? 0 : Math.max(0, (list.height - height)/2)
            width: list.width - 16
            spacing: ui.small ? 10 : 15

            Ink {
                width: parent.width
                text: page.review ? Copy.question(page.review.choice, page.document) : page.found ? "Nearby printers"
                      : page.checked ? page.checked.state : page.needsAttention ? "Needs attention" : "Print queue"
                font.weight: Font.Bold
                pixels: (ui.small ? 21 : 26) + ui.extra
                Accessible.role: Accessible.Heading
                onTextChanged: Accessible.announce(text)
            }
            Ink {
                width: parent.width
                visible: !!text
                text: page.review ? Copy.consequence(page.review, page.document)
                      : page.found ? page.choices.length ? "Choose a printer to see if it’s ready."
                                                  : "No printers found. Check the cable or Wi-Fi and try again."
                      : page.checked ? page.checked.existing_queues.length ? "Already set up  ·  " + page.checked.existing_queues.join(", ")
                      : page.checked.can_add ? "This printer is ready to set up."
                                             : "We couldn’t find a driver for this printer. You can still save as PDF."
                      : page.queue?.help ? page.queue.help
                      : (page.device?.facts || []).filter(fact => !/^\d+ jobs?$/.test(fact)).join("  ·  ")
                wrapMode: Text.Wrap
                pixels: 16 + ui.extra
                color: ui.dim
            }
            Ink {
                width: parent.width
                visible: !!(page.review?.effect.fixed_address || page.checked?.fixed_address)
                text: "This uses a fixed local address. If the address changes, you may need to set up the printer again."
                pixels: 15 + ui.extra; color: ui.amber
            }

            Repeater {
                model: page.found ? page.choices.filter(c => c.op === "hardware.printer.check") : []
                delegate: Column {
                    required property var modelData
                    width: content.width
                    spacing: 9
                    Rectangle { width: parent.width; height: 1; color: "#33495f" }
                    Ink {
                        width: parent.width
                        text: modelData.subject + "  ·  " + Copy.connection(modelData)
                        wrapMode: Text.Wrap; font.weight: Font.DemiBold
                        pixels: 16 + ui.extra
                    }
                    Flow {
                        width: parent.width; spacing: 8
                        Repeater {
                            model: page.choices.filter(c => c.device === modelData.device)
                            delegate: Action { required property var modelData; offer: modelData }
                        }
                    }
                }
            }
            Flow {
                width: parent.width; spacing: 9
                visible: !!page.checked && page.checked.can_add
                Repeater {
                    model: page.checked ? page.choices : []
                    delegate: Action { required property var modelData; offer: modelData; picked: true }
                }
            }

            Column {
                id: hp
                readonly property var driver: page.device?.driver
                readonly property bool working: ui.pendingPrint === "driver"
                property bool expanded: false
                visible: !!driver && !ui.printSteps
                width: parent.width
                spacing: 10
                Ink {
                    width: parent.width
                    text: hp.driver?.remove ? "HP’s driver is in use."
                          : hp.driver?.separate ? "This printer is ready. If something looks off, you can use HP’s own driver instead."
                          : "BrOS doesn’t have a driver for this one. HP does."
                    wrapMode: Text.Wrap
                    pixels: 16 + ui.extra
                }
                Row {
                    spacing: 12
                    Ink {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "HP’s driver"
                        font.weight: Font.DemiBold
                        pixels: 17 + ui.extra
                    }
                    Chip {
                        text: hp.expanded ? "Hide details" : "Details"
                        Accessible.name: text + " of HP’s driver"
                        size: 12 + ui.extra
                        height: 32
                        onClicked: hp.expanded = !hp.expanded
                    }
                }
                Ink {
                    visible: hp.expanded
                    text: "HPLIP 3.26.6  ·  Arch Linux Archive"
                    pixels: 14 + ui.extra
                    color: ui.dim
                }
                Ink {
                    width: parent.width
                    visible: !hp.driver?.remove
                    wrapMode: Text.Wrap
                    pixels: 15 + ui.extra
                    color: ui.dim
                    text: "23.8 MB, downloaded from archive.archlinux.org"
                }
                Flow {
                    width: parent.width
                    spacing: 8
                    Chip {
                        objectName: "official-driver"
                        size: 14 + ui.extra
                        height: 42
                        enabled: !ui.busy
                        text: hp.working ? hp.driver?.remove ? "Removing…" : ui.driverProgress < 0 ? "Canceling…"
                              : ui.driverProgress > 100 ? "Setting up…" : "Downloading " + ui.driverProgress + "%"
                              : hp.driver?.remove ? hp.driver.separate ? "Go back to the BrOS driver" : "Remove HP’s driver"
                              : ui.notice.includes("download failed") ? "Try again" : "Get HP’s driver"
                        onClicked: ui.printRequest({op: "driver", key: hp.driver.key})
                    }
                    Chip {
                        visible: hp.working && !hp.driver?.remove && ui.driverProgress >= 0 && ui.driverProgress < 101
                        text: "Cancel"
                        size: 14 + ui.extra
                        height: 42
                        onClicked: ui.cancelDriver()
                    }
                }
            }
            Column {
                width: parent.width
                visible: !ui.printSteps && !!page.queue
                spacing: 12
                Ink {
                    width: parent.width
                    visible: page.device?.matches > 1 || !page.state
                    text: page.device?.matches > 1 ? "More than one printer has this name. Controls are unavailable."
                                                    : "Printer controls are unavailable in this session."
                    pixels: 14 + ui.extra
                    color: ui.amber
                }
                Flow {
                    width: parent.width; spacing: 8
                    visible: page.queueChoices.length > 0 || page.testSent
                    Chip {
                        objectName: "print-received"
                        text: "I got the test page"
                        visible: page.testSent && !page.received && !!ui.notice
                        enabled: !ui.busy
                        height: 38
                        size: 13 + ui.extra
                        primary: true
                        onClicked: {
                            page.received = true
                            ui.notice = "Printed. You confirmed the test page came out."
                        }
                    }
                    Repeater {
                        model: page.queueChoices
                        delegate: Action { required property var modelData; offer: modelData }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: "#33495f" }
                Ink {
                    width: parent.width
                    text: page.queue?.jobs.length ? "Your documents" : "Nothing waiting to print."
                    Accessible.role: Accessible.Heading
                    pixels: 17 + ui.extra; font.weight: Font.Bold
                }
                Repeater {
                    model: page.queue?.jobs || []
                    delegate: Column {
                        id: job
                        required property var modelData
                        readonly property bool testPage: page.testSent && modelData.number === page.state.job
                        readonly property var offers: page.choices.filter(c => c.device === page.device?.handle &&
                                                                         c.job === modelData.number)
                        readonly property bool uncertain: Copy.uncertain(page.state, page.device?.handle, modelData.number)
                        width: content.width; spacing: 8
                        Ink {
                            width: parent.width
                            text: (job.testPage ? "Test page" : job.modelData.title || "Document") + (job.modelData.info ? ", " + job.modelData.info : "")
                            wrapMode: Text.Wrap
                            maximumLineCount: 3
                            elide: Text.ElideRight
                            font.weight: Font.DemiBold
                            pixels: 16 + ui.extra
                        }
                        Ink {
                            width: parent.width
                            text: job.testPage && page.received ? "Printed"
                                  : job.modelData.state === "Waiting" && page.device?.facts.includes("Out of paper") ? "Waiting for paper"
                                  : job.testPage && job.modelData.state === "Waiting" ? "Waiting to print"
                                  : job.uncertain ? "Refresh to check" : Copy.jobStatus(job.modelData)
                            font.weight: Font.DemiBold
                            pixels: 15 + ui.extra
                            color: job.uncertain || job.modelData.state === "Held" ? ui.amber : "#f3f7ff"
                        }
                        Flow {
                            width: parent.width; spacing: 8
                            visible: job.offers.length > 0 && !(job.testPage && page.received)
                            Repeater {
                                model: job.offers
                                delegate: Action { required property var modelData; offer: modelData }
                            }
                        }
                    }
                }
            }
            Flow {
                width: parent.width
                spacing: 10
                visible: !!page.review
                Chip {
                    id: cancel
                    objectName: "print-dismiss"
                    text: "Not now"
                    size: 14 + ui.extra; height: 42
                    enabled: !ui.busy
                    onClicked: ui.back()
                }
                Chip {
                    objectName: "print-confirm"
                    text: ui.busy ? "Checking…" : Copy.action(page.review?.choice, page.document)
                    size: 14 + ui.extra; height: 42
                    enabled: !ui.busy && !!page.review
                    primary: true
                    accent: page.hue
                    onClicked: ui.confirmPrint()
                }
            }
        }
    }
}
