import QtQuick
import QtQuick.Controls
import qs

AbstractButton {
    id: button
    property string glyph: ""
    property string amount: ""
    property var preview: ({})
    property color tint: Theme.bright
    property bool solid: false
    property bool link: false
    property bool quiet: link
    property bool row: false
    property bool approval: false
    property bool enterOnly: false
    property real zoom: 1
    signal triggered()
    implicitHeight: 38 * zoom
    readonly property int textPadding: (link ? 6 : row ? 50 : 22) * zoom
    implicitWidth: word.implicitWidth + (glyph ? 26 * zoom : 0) + (link ? textPadding : (text ? 28 : 12) * zoom)
    leftPadding: 0
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    opacity: enabled ? 1 : 0.52
    Accessible.name: text
    Accessible.role: link ? Accessible.Link : Accessible.Button
    onClicked: enterOnly ? forceActiveFocus() : triggered()
    Keys.onSpacePressed: event => { event.accepted = approval }
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) triggered() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) triggered() }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    background: Rectangle {
        radius: 10 * Math.min(1.8, button.zoom)
        color: button.solid ? Theme.mix(button.tint, "#ffffff", button.down ? 0.4 : button.hovered ? 0.2 : 0)
             : Theme.alpha(button.tint, button.down ? 0.22 : button.hovered || button.visualFocus ? 0.14
                           : button.quiet || button.row ? 0 : 0.07)
        border.width: button.visualFocus ? 2 : 1
        border.color: button.visualFocus ? Theme.ink : Theme.alpha(button.tint,
                      button.hovered ? 0.6 : button.quiet || button.row || button.solid ? 0 : 0.25)
    }
    contentItem: Item {
        Row {
            x: button.row ? 10 * button.zoom : Math.round((parent.width - width) / 2)
            height: parent.height
            spacing: button.text && button.glyph ? 10 * button.zoom : 0
            Ink {
                visible: !!button.glyph
                height: parent.height
                icon: button.glyph
                font.pixelSize: 19 * button.zoom
                color: button.solid ? Theme.base : button.tint
            }
            Ink {
                id: word
                width: Math.min(implicitWidth, Math.max(0, button.width - (button.glyph ? 30 * button.zoom : 0)
                            - button.textPadding - (button.amount ? reading.implicitWidth + 12 : 0)
                            - (thumb.visible ? thumb.width + 12 : 0)))
                text: button.text
                height: parent.height
                color: button.solid ? Theme.base : button.row ? Theme.ink : button.tint
                font.underline: button.link
                font.weight: button.link ? Font.Normal : button.row ? Font.Medium : Font.DemiBold
                font.pixelSize: (button.row ? 15 : button.link ? 13 : 14) * button.zoom
            }
        }
        SettingSample {
            id: thumb
            anchors.right: parent.right
            anchors.rightMargin: 37
            anchors.verticalCenter: parent.verticalCenter
            compact: true
            sample: button.preview
            width: Math.min(175, button.width * (colorStrip ? 0.36 : 0.44))
            height: button.height - 8
        }
        Ink {
            id: reading
            visible: !!button.amount
            anchors.right: parent.right
            anchors.rightMargin: 39
            height: parent.height
            text: button.amount
            numeric: true
            color: Theme.bright
        }
        Ink {
            visible: button.row
            anchors.right: parent.right
            anchors.rightMargin: 12
            height: parent.height
            icon: "right"
            font.pixelSize: 18
            color: button.hovered ? button.tint : Theme.secondary
        }
    }
}
