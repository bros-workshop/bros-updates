import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

ShellRoot {
    component ActionButton: Button {
        id: control
        implicitHeight: 42
        leftPadding: 16
        rightPadding: 16
        font.family: "Inter"
        font.pixelSize: 15
        font.weight: Font.DemiBold
        background: Rectangle {
            radius: 7
            color: control.highlighted ? (control.down ? "#23aca9" : "#45ded7")
                                       : (control.hovered ? "#303c4d" : "#212b3a")
            border.width: control.visualFocus ? 2 : 1
            border.color: control.visualFocus ? "#e4ffff" : (control.highlighted ? "#45ded7" : "#556479")
        }
        contentItem: Text {
            text: control.text
            font: control.font
            color: control.highlighted ? "#0b1820" : "#eef3ff"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        Keys.onReturnPressed: clicked()
    }

    PanelWindow {
        id: panel
        color: "transparent"
        implicitWidth: 460
        implicitHeight: content.implicitHeight + 56
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bros-reopen"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

        Shortcut { sequence: "Escape"; onActivated: Qt.exit(10) }
        Rectangle {
            anchors.fill: parent
            radius: 17
            border.color: "#547082"
            gradient: Gradient {
                GradientStop { position: 0; color: "#1c2937" }
                GradientStop { position: 1; color: "#101720" }
            }
        }
        ColumnLayout {
            id: content
            anchors.fill: parent
            anchors.margins: 28
            spacing: 12
            RowLayout {
                spacing: 15
                Rectangle {
                    implicitWidth: 48
                    implicitHeight: 38
                    radius: 7
                    border.color: "#69e3d8"
                    color: "#143539"
                    Row {
                        anchors.centerIn: parent
                        spacing: 3
                        Rectangle { width: 22; height: 26; radius: 3; color: "#56dcd0" }
                        Rectangle { width: 11; height: 26; radius: 3; color: "#91acff" }
                    }
                }
                Label {
                    text: "Reopen your work?"
                    font.family: "Inter"
                    font.pixelSize: 25
                    font.bold: true
                    color: "#f1f6ff"
                }
            }
            Label {
                Layout.fillWidth: true
                text: Quickshell.env("BROS_RETURN")
                textFormat: Text.PlainText
                font.family: "Inter"
                font.pixelSize: 16
                font.weight: Font.DemiBold
                color: "#d1e8ff"
                wrapMode: Text.Wrap
            }
            Label {
                Layout.fillWidth: true
                text: "Terminals open in the folders you left."
                font.family: "Inter"
                font.pixelSize: 15
                lineHeight: 1.2
                color: "#becbdc"
                wrapMode: Text.Wrap
            }
            CheckBox {
                id: remember
                Keys.onReturnPressed: Qt.exit(checked ? 13 : 11)
                text: "Remember my choice"
                font.family: "Inter"
                font.pixelSize: 15
                leftPadding: 0
                spacing: 10
                indicator: Rectangle {
                    y: (parent.height - height) / 2
                    width: 20; height: 20; radius: 5
                    color: remember.checked ? "#45ded7" : "#101922"
                    border.color: remember.visualFocus || remember.hovered ? "#83fff3" : "#8196ae"
                    Text { anchors.centerIn: parent; text: remember.checked ? "✓" : ""; color: "#09202f" }
                }
                contentItem: Text {
                    leftPadding: 30
                    text: remember.text
                    font: remember.font
                    color: "#e2edff"
                    verticalAlignment: Text.AlignVCenter
                }
            }
            RowLayout {
                spacing: 12
                ActionButton {
                    text: "Start fresh"
                    Layout.fillWidth: true
                    onClicked: Qt.exit(remember.checked ? 12 : 10)
                }
                ActionButton {
                    text: "Bring everything back"
                    Layout.fillWidth: true
                    highlighted: true
                    focus: true
                    onClicked: Qt.exit(remember.checked ? 13 : 11)
                }
            }
        }
    }
}
