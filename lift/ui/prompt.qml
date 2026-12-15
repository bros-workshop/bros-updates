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
        color: "transparent"
        screen: Quickshell.screens.find(screen => screen.name === Quickshell.env("LIFT_MONITOR")) ?? null
        implicitWidth: 520
        implicitHeight: content.implicitHeight + 56
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "hyprbro-lift-prompt"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

        Shortcut {
            sequence: "Escape"
            onActivated: Qt.exit(1)
        }

        Rectangle {
            anchors.fill: parent
            radius: 12
            color: "#12161d"
            border.color: "#536177"
        }

        ColumnLayout {
            id: content
            anchors.fill: parent
            anchors.margins: 28
            spacing: 18

            Label {
                Layout.fillWidth: true
                text: Quickshell.env("LIFT_TITLE")
                font.family: "Inter"
                font.pixelSize: 26
                font.bold: true
                color: "#eef3ff"
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
            }

            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(390, body.implicitHeight)
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                Label {
                    id: body
                    width: parent.width
                    text: Quickshell.env("LIFT_BODY")
                    font.family: "Inter"
                    font.pixelSize: 16
                    lineHeight: 1.25
                    color: "#d2dbea"
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                }
            }

            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 12

                ActionButton {
                    id: cancel
                    text: Quickshell.env("LIFT_CANCEL")
                    visible: text.length > 0
                    focus: visible
                    onClicked: Qt.exit(1)
                }

                ActionButton {
                    text: Quickshell.env("LIFT_ACTION")
                    highlighted: true
                    focus: !cancel.visible
                    onClicked: Qt.exit(0)
                }
            }
        }

    }
}
