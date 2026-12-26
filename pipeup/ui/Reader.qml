import QtQuick
import qs

// The body of the viewer: the page of text, and a footer with the keyboard path and the two actions.
FocusScope {
    id: r
    property var request: ({})
    signal closed()
    focus: true
    readonly property string meta: page.lines === 1 ? "1 line" : page.lines.toLocaleString(Qt.locale("en_US"), "f", 0) + " lines"
    property bool flash: false

    Viewer {
        id: page
        width: parent.width
        anchors.top: parent.top
        anchors.bottom: footer.top
        anchors.bottomMargin: 16
        focus: true
        text: r.request.text || ""
        label: r.request.title || "Text"
        onCopied: { r.flash = true; unflash.restart() }
    }
    Timer { id: unflash; interval: 1400; onTriggered: r.flash = false }

    Item {
        id: footer
        anchors.bottom: parent.bottom
        width: parent.width
        height: 42
        Text {
            Accessible.role: Accessible.StaticText; Accessible.name: text
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            anchors.right: actions.left
            anchors.rightMargin: 16
            elide: Text.ElideRight
            text: "Drag to select · Ctrl C copies · arrows and Page Down scroll"
            font.family: Theme.fontUi
            font.pixelSize: 13
            color: Theme.alpha(Theme.label, 0.85)
        }
        Row {
            id: actions
            anchors.right: parent.right
            spacing: 12
            NeonButton {
                text: r.flash ? "Copied" : "Copy all"
                onActivated: page.copyAll()
            }
            NeonButton {
                text: r.request.accept || "Close"
                key: "Esc"
                primary: true
                onActivated: r.closed()
            }
        }
    }
}
