import QtQuick
import qs

// The body of a choice: the question and two or three actions. The first answers Enter, the last answers Escape.
FocusScope {
    id: p
    property var request: ({})
    readonly property var choices: request.choices || []
    signal accepted(string value)
    implicitHeight: col.implicitHeight
    focus: true

    function submit() { accepted(choices[0].value) }

    Column {
        id: col
        width: parent.width
        spacing: 28

        Text {
            width: parent.width
            text: p.request.prompt || ""
            wrapMode: Text.Wrap
            font.family: Theme.fontUi
            font.pixelSize: 15
            lineHeight: 1.25
            color: Theme.label
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        Row {
            anchors.right: parent.right
            spacing: 12
            layoutDirection: Qt.RightToLeft
            Repeater {
                model: p.choices
                NeonButton {
                    required property var modelData
                    required property int index
                    text: modelData.label
                    key: index === 0 ? "Enter" : index === p.choices.length - 1 ? "Esc" : ""
                    primary: index === 0
                    onActivated: p.accepted(modelData.value)
                }
            }
        }
    }
}
