import QtQuick
import QtQuick.Controls

// Turning a phone's notices on: what it looks like, the switch, and what to tap on the phone.
Flickable {
    id: view
    required property var ui
    readonly property bool droid: ui.droid
    readonly property string bell: ui.bell
    readonly property bool on: bell !== "off"
    readonly property bool dark: !droid && bell === "dark"
    readonly property bool deaf: !droid && bell === "sound"       // connected, and nothing can arrive
    readonly property bool good: droid ? bell === "on" || bell === "flowing" : bell === "on" || bell === "ready"
    readonly property string pc: ui.now.pc || "this PC"
    readonly property bool stuck: bell === "refused" || bell === "different" || bell === "tired"
    readonly property bool comparing: droid && (bell === "asking" || bell === "accepted")
    readonly property bool lost: droid && !on && !ui.here && !ui.now.android?.known    // Which phone is it? The code tells us.
    readonly property var taps: droid ? ({
            looking: ["Get KDE Connect on your phone. The link is on its page now", "Open it", "Tap Accept when " + pc + " asks"],
            noapp: ["Get KDE Connect on your phone. The link is on its page now", "Open it", "Tap Accept when " + pc + " asks"],
            on: ["In KDE Connect, tap Notification sync", "Let it read your notifications"] })[bell] || []
        : ui.now.iphone?.steps || []       // An iPhone's words are all in app.py.
    contentHeight: all.height
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    Column {
        id: all
        width: view.width
        spacing: 14
        Item {   // A notice the way it'll look.
            width: parent.width; height: Math.max(96, sample.height + 28)
            opacity: view.on ? 1 : .55
            Jewel { anchors.fill: parent; hue: view.ui.side; glass: true; lit: view.good }
            Rectangle {
                x: 20; anchors.verticalCenter: parent.verticalCenter; width: 52; height: 52; rotation: 45; scale: .72
                color: Qt.alpha(view.ui.side, .18); border.width: 2; border.color: view.ui.side
            }
            Mark { x: 32; anchors.verticalCenter: parent.verticalCenter; width: 28; height: 28; kind: "text"; tint: "white" }
            Column {
                id: sample
                x: 92; width: parent.width - x - 20; anchors.verticalCenter: parent.verticalCenter; spacing: 3
                Ink { width: parent.width; text: "Messages"; pixels: 12; color: view.ui.dim }
                Ink { width: parent.width; text: "Mom"; pixels: 17; font.weight: Font.Bold }
                Ink { width: parent.width; text: "Dinner’s at six. Bring the skateboard inside."; pixels: 14; color: "#d6e2f1" }
            }
        }
        Flow {      // The line takes a row of its own when the window is narrow.
            visible: !view.lost
            width: parent.width
            spacing: 12
            Chip {
                objectName: "again"; visible: view.droid && view.stuck
                height: 42; size: 15; primary: true; accent: view.ui.edge; text: "Ask again"
                onClicked: view.ui.ask({op: "android", on: true})
            }
            Chip {
                objectName: "bluetooth"; visible: view.dark
                height: 42; size: 15; primary: true; accent: view.ui.edge; text: "Turn on Bluetooth"
                onClicked: view.ui.ask({op: "bluetooth"})
            }
            Chip {
                objectName: "notices"; visible: !view.comparing
                height: 42; size: 15; primary: !view.on; accent: view.ui.edge
                text: view.on ? "Turn off" : "Show them here"
                onClicked: view.ui.ask({op: view.droid ? "android" : "notices", on: !view.on})
            }
            Ink {
                objectName: "line"
                height: 42; width: Math.min(implicitWidth, view.width); pixels: 14
                color: view.stuck || view.deaf || view.dark || view.bell === "noapp" ? "#ffbf6a" : view.good ? view.ui.edge : view.ui.dim
                text: (view.droid ? ({ on: "Paired. One more thing", flowing: "Your phone is here and sharing", waiting: "Waits for your phone to come back", asleep: "Starting",
                                      looking: "Looking for your phone", noapp: "KDE Connect isn’t open on your phone", asking: "Asking your phone", matched: "Waiting for your phone",
                                      accepted: "Your phone said yes", refused: "Your phone said no", different: "They didn’t match",
                                      tired: "Nobody said yes in time" })
                    : ({}))[view.bell] || (!view.droid && view.on ? view.ui.now.iphone?.line : "") || ""
            }
        }
        Item {   // The same eight letters on both, or somebody else is asking.
            visible: view.comparing || view.droid && view.bell === "matched"
            width: parent.width; height: letters.height + 44
            Jewel { anchors.fill: parent; hue: view.ui.edge; glass: true; lit: true }
            Column {
                id: letters
                x: 24; width: parent.width - 48; anchors.verticalCenter: parent.verticalCenter; spacing: 6
                Ink { width: parent.width; text: view.comparing ? "Does your phone show these letters too?" : "Now tap Accept on your phone"; pixels: 16; font.weight: Font.DemiBold }
                Ink { id: word; text: view.ui.now.android?.word || ""; pixels: 38; font.weight: Font.Black; font.letterSpacing: 3; color: view.ui.edge }
                Row {
                    visible: view.comparing
                    topPadding: 8; spacing: 12
                    Chip {
                        objectName: "same"
                        height: 42; size: 15; primary: true; accent: view.ui.edge; text: "Yes, the same"
                        onClicked: view.ui.ask({op: "letters", same: true, word: word.text})
                    }
                    Chip {
                        objectName: "different"
                        height: 42; size: 15; accent: view.ui.edge; text: "No"
                        onClicked: view.ui.ask({op: "letters", same: false})
                    }
                }
            }
        }
        Repeater {
            model: view.on && !view.stuck ? view.taps : []
            delegate: Item {
                id: tap
                required property string modelData
                required property int index
                width: all.width; height: Math.max(58, line.height + 26)
                Jewel { anchors.fill: parent; hue: view.ui.edge; glass: true }
                Ink { x: 20; height: parent.height; text: tap.index + 1; pixels: 26; font.weight: Font.Black; color: view.ui.edge }
                Ink { id: line; x: 58; width: parent.width - x - 18; anchors.verticalCenter: parent.verticalCenter; text: tap.modelData; pixels: 16; font.weight: Font.DemiBold }
            }
        }
        Ink {
            width: parent.width; pixels: view.lost ? 17 : 14; color: view.lost ? "white" : view.ui.dim; lineHeight: 1.2
            font.weight: view.lost ? Font.DemiBold : Font.Normal
            text: view.lost ? "Point your phone’s camera at the code first. Then this PC knows which phone is yours."
                : !view.droid ? view.ui.now.iphone?.note || ""
                : view.on ? "Clear one here and it’s cleared on your phone. The lock screen only shows how many there are."
                : "It takes one free app, KDE Connect. Pair once, and your phone’s notices show up here whenever it’s on the same Wi-Fi."
        }
        Chip {
            objectName: "other"
            visible: !view.ui.here && !view.on
            quiet: true; height: 34; size: 13
            text: view.droid ? "It’s an iPhone" : "It’s an Android phone"
            onClicked: view.ui.other = view.droid ? "iphone" : "android"
        }
    }
}
