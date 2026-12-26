import QtQuick

// The phone's own page, roughly, so the right line is easy to find on the real one: Bluetooth on an iPhone, KDE Connect on Android.
Item {
    id: pairing
    property color edge
    property color side
    property color dim
    property bool calm: false
    property bool droid: false
    property string pc: ""
    property string word: ""
    property string bell: "off"
    readonly property bool done: bell === "flowing" || bell === "on" && !droid
    readonly property bool allow: droid && bell === "on"
    component Pulse: SequentialAnimation {
        id: pulse
        property var on: null
        loops: 8
        NumberAnimation { target: pulse.on; property: "glow"; to: 1; duration: 900; easing.type: Easing.InOutSine }
        NumberAnimation { target: pulse.on; property: "glow"; to: 0; duration: 900; easing.type: Easing.InOutSine }
    }
    Column {
        width: parent.width - 12
        x: 6; y: parent.height * .06
        spacing: 12
        Ink { width: parent.width; text: pairing.droid ? "KDE Connect" : "Bluetooth"; pixels: Math.max(17, pairing.width * .085); font.weight: Font.Bold; horizontalAlignment: Text.AlignHCenter }
        Repeater {
            model: pairing.done || pairing.droid && !pairing.allow ? [] : pairing.droid ? ["", "Notification sync", ""] : ["Bluetooth", "", ""]
            delegate: Rectangle {
                id: row
                required property string modelData
                required property int index
                readonly property bool ours: index === 1
                property real glow: 0
                width: parent.width; height: Math.max(40, pairing.width * .19)
                color: ours ? Qt.alpha(pairing.edge, .16 + glow * .16) : "#14ffffff"
                border.width: ours ? 2 : 0; border.color: pairing.edge
                Pulse { on: row; running: row.ours && !pairing.calm && pairing.visible }
                Ink { x: 12; width: parent.width - (row.ours ? 40 : 60); height: parent.height; text: row.ours && !pairing.droid ? pairing.pc : row.modelData; pixels: 14; font.weight: Font.DemiBold; maximumLineCount: 1; elide: Text.ElideRight }
                Rectangle { visible: row.modelData === "Bluetooth"; anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } width: 36; height: 20; radius: 10; color: pairing.edge; Rectangle { x: 18; y: 2; width: 16; height: 16; radius: 8; color: "white" } }
                Ink { visible: row.ours; anchors { right: parent.right; rightMargin: 14 } height: parent.height; text: pairing.bell === "refused" ? "ⓘ" : "›"; pixels: 18; color: pairing.edge }
                Rectangle { visible: !row.ours && !row.modelData; x: 12; anchors.verticalCenter: parent.verticalCenter; width: parent.width * .45; height: 8; color: "#28ffffff" }
            }
        }
        Rectangle {   // The app asking whether this PC may come in.
            id: ask
            property real glow: 0
            visible: pairing.droid && !pairing.allow && !pairing.done
            width: parent.width; height: words.height + 34; color: "#1cffffff"
            Pulse { on: ask; running: ask.visible && !pairing.calm }
            Column {
                id: words
                x: 14; y: 17; width: parent.width - 28; spacing: 12
                Ink { width: parent.width; text: pairing.pc; pixels: 16; font.weight: Font.Bold; horizontalAlignment: Text.AlignHCenter; maximumLineCount: 1; elide: Text.ElideRight }
                Ink { visible: pairing.word !== ""; width: parent.width; text: pairing.word; pixels: Math.max(17, pairing.width * .09); font.weight: Font.Black; color: pairing.edge; horizontalAlignment: Text.AlignHCenter }
                Rectangle {
                    visible: pairing.bell !== "accepted"
                    width: parent.width; height: 40; color: Qt.alpha(pairing.edge, .2 + ask.glow * .3); border.width: 2; border.color: pairing.edge
                    Ink { anchors.fill: parent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; text: "Accept"; pixels: 15; font.weight: Font.Bold }
                }
            }
        }
        Item { width: 1; height: pairing.done ? pairing.height * .12 : 0 }
        Ring { visible: pairing.done; width: pairing.width * .56; height: width; anchors.horizontalCenter: parent.horizontalCenter; edge: pairing.edge; side: pairing.side; calm: pairing.calm }
        Ink { visible: pairing.done; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: "Sharing"; pixels: 18; font.weight: Font.Bold }
    }
}
