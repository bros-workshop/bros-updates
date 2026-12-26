import QtQuick

// Phone before anybody turned it on, or after somebody turned it off: what it does, and one button.
Item {
    id: off
    required property var ui
    readonly property var now: ui.now
    readonly property bool turning: now.power === "turning on"
    readonly property bool leaving: now.power === "turning off"
    readonly property bool stays: now.why === "left"      // off, and the helper is still there
    readonly property int waiting: ui.offers.length
    readonly property bool small: ui.narrow
    readonly property bool low: height < 600

    Column {
        width: parent.width
        y: parent.height * (off.low ? .1 : .2)      // From a fixed line, so the button stays put while the words under it change.
        spacing: off.small ? 16 : 20
        Ink {
            width: parent.width; pixels: off.small ? 25 : 34; font.weight: Font.Bold; lineHeight: 1.08
            text: off.leaving || off.stays ? "Phone is off" : "Your phone’s photos, right here"
        }
        Column {
            visible: !off.leaving && !off.stays && !off.low
            width: parent.width; spacing: off.small ? 12 : 14; bottomPadding: 8
            Repeater {
                model: [["image", "Pick photos on your phone, and they land on this PC."], ["link", "Files, links and text go both ways."],
                        ["wifi", "Over your own Wi-Fi. No app, no account."]]
                delegate: Item {
                    id: row
                    required property var modelData
                    width: parent.width; height: Math.max(30, line.height)
                    Mark { width: 28; height: 28; anchors.verticalCenter: parent.verticalCenter; kind: row.modelData[0]; tint: off.ui.edge }
                    Ink { id: line; x: 44; width: parent.width - x; anchors.verticalCenter: parent.verticalCenter; pixels: off.small ? 15 : 17; color: "#d6e2f1"; text: row.modelData[1] }
                }
            }
        }
        Item {
            width: parent.width; height: act.height + 44
            Jewel { anchors.fill: parent; hue: off.ui.edge; glass: true; lit: true }
            Column {
                id: act
                x: 24; y: 22; width: parent.width - 48; spacing: 14
                Ink {
                    objectName: "waiting"
                    visible: off.waiting > 0 && !off.leaving
                    width: parent.width; pixels: 15; font.weight: Font.DemiBold; color: off.ui.side
                    text: off.waiting === 1 ? "One thing waits for your phone" : off.waiting + " things wait for your phone"
                }
                Flow {
                    width: parent.width; spacing: 12
                    Chip {
                        objectName: "on"
                        focus: true
                        height: 50; width: Math.min(implicitWidth + 20, act.width); size: enabled ? 17 : 15; primary: enabled; accent: off.ui.edge
                        enabled: !off.turning && !off.leaving
                        text: off.turning || off.leaving ? "Waiting for your password" : "Turn on Phone"
                        onClicked: off.ui.ask({op: "on"})
                    }
                    Chip {
                        objectName: "takeout"
                        visible: off.stays
                        height: 50; size: 15; text: "Take the helper out"
                        onClicked: off.ui.ask({op: "off"})
                    }
                }
                Ink {
                    objectName: "why"
                    visible: !!off.now.why && !off.stays
                    width: parent.width; pixels: 15; color: "#ffbf6a"; text: off.now.why || ""
                }
                Ink {
                    width: parent.width; pixels: 14; color: off.ui.dim; lineHeight: 1.2
                    // Any program can bring up a password card. Only the whole line says which one it is.
                    text: off.turning ? "The card asks about exactly this, and nothing longer:\n/usr/lib/hyprbro/phone-door/switch on"
                        : off.leaving ? "It takes Phone’s firewall helper out. The card asks about exactly this, and nothing longer:\n/usr/lib/hyprbro/phone-door/switch off"
                        : off.stays ? "Its firewall helper is still in this PC, and opens nothing. Your password takes it out."
                        : "Your password puts in a small helper. It lets your phone through the firewall while this window is open. Turn Phone off, and it’s gone."
                }
            }
        }
    }
}
