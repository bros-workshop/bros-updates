import QtQuick
import qs

// The outer card uses the current Deck. The picture is what came in the file.
FocusScope {
    id: review
    required property var request
    property real room: 450
    signal accepted(string value)
    signal canceled()
    focus: true
    implicitHeight: column.implicitHeight
    // The window catches unhandled Enter. It must never accept by default.
    function submit() { canceled() }
    Column {
        id: column
        width: parent.width
        spacing: 14
        Item {
            width: parent.width
            height: Math.min(width * 9/16, Math.max(0, review.room - about.height - buttons.height - 28))
            visible: height >= 80 && art.status !== Image.Null && art.status !== Image.Error
            Rectangle { anchors.fill: parent; color: "#080e17"; border.color: Theme.alpha(Theme.accent, .6) }
            Image {
                id: art
                anchors.fill: parent; anchors.margins: 2
                source: review.request.picture || ""
                fillMode: Image.PreserveAspectFit; mipmap: true; cache: false
                Accessible.role: Accessible.Graphic; Accessible.name: "Shared Deck preview"
            }
        }
        Column {
            id: about
            width: parent.width
            spacing: 5
            Text {
                width: parent.width
                text: review.request.name || ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                color: Theme.fg; font.family: Theme.fontUi; font.pixelSize: 21; font.weight: Font.DemiBold
                Accessible.role: Accessible.Heading; Accessible.name: text
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: review.request.warning ? "This Deck " + review.request.warning + "." : ""
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                font.family: Theme.fontUi; color: Theme.warn; font.pixelSize: 15
                Accessible.role: Accessible.StaticText; Accessible.name: text
            }
            Text {
                width: parent.width
                text: (art.status === Image.Null || art.status === Image.Error ? "No preview available. " : "")
                    + "Your current Deck stays on."
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                font.family: Theme.fontUi; color: Theme.label; font.pixelSize: 15
                Accessible.role: Accessible.StaticText; Accessible.name: text
            }
        }
        Row {
            id: buttons
            anchors.right: parent.right; spacing: 12
            NeonButton {
                text: "Cancel"; key: review.width >= 312 ? "Esc" : ""; focus: true
                onActivated: review.canceled()
            }
            NeonButton {
                text: "Add Deck"; primary: true
                onActivated: review.accepted("add")
            }
        }
    }
}
