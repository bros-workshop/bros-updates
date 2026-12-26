import QtQuick
import qs

// One line of text in a Slot. Enter asks the dialog to accept; the dialog decides whether the text is acceptable.
FocusScope {
    id: f
    property alias text: input.text
    property string placeholder: ""
    property string label: ""
    property bool mono: false
    property bool wrong: false
    signal submit()
    implicitHeight: slot.implicitHeight
    function nudge() { slot.nudge() }

    Slot {
        id: slot
        anchors.fill: parent
        lit: input.activeFocus
        wrong: f.wrong
        TextInput {
            id: input
            anchors.fill: parent
            verticalAlignment: TextInput.AlignVCenter
            focus: true
            clip: true
            Accessible.name: f.label || f.placeholder
            Accessible.description: f.label ? f.placeholder : ""
            font.family: f.mono ? Theme.fontMono : Theme.fontUi
            font.pixelSize: f.mono ? 15 : 16
            color: Theme.fg
            selectionColor: Theme.alpha(Theme.accent, 0.45)
            selectedTextColor: Theme.hot
            selectByMouse: true
            maximumLength: 4096
            inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
            cursorDelegate: Rectangle {
                width: 2; color: Theme.mix(Theme.accent, Theme.hot, 0.4)
                visible: input.activeFocus
                SequentialAnimation on opacity {
                    running: !Theme.calm && input.activeFocus; loops: Animation.Infinite
                    NumberAnimation { to: 0.15; duration: 520; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 1; duration: 520; easing.type: Easing.InOutSine }
                }
            }
            Keys.onReturnPressed: f.submit()
            Keys.onEnterPressed: f.submit()
        }
        Text {
            anchors.fill: parent
            verticalAlignment: Text.AlignVCenter
            visible: input.text === ""
            text: f.placeholder
            elide: Text.ElideRight
            font: input.font
            color: Theme.alpha(Theme.label, 0.55)
        }
    }
}
