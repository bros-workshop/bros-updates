import QtQuick
import QtQuick.Controls

AbstractButton {
    id: button
    property color accent: "#63efe2"
    property bool emphasized: false
    property int textSize: 13
    implicitWidth: Math.ceil(label.implicitWidth) + 30
    implicitHeight: 40
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    // The chosen one of a row looks chosen. This says so.
    Accessible.checkable: checkable || checked
    Accessible.checked: checked
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    contentItem: Text {
        id: label
        text: button.text
        textFormat: Text.PlainText
        color: !button.enabled ? "#95a2b5" : button.emphasized ? button.accent : "#ebf2ff"
        font.family: "Inter"; font.pixelSize: button.textSize; font.weight: Font.DemiBold
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Glass {
        accent: button.enabled ? button.accent : "#738499"
        lit: button.enabled && (button.hovered || button.down || button.emphasized)
        checked: button.checked
        focused: button.visualFocus
    }
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
}
