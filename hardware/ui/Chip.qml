import QtQuick
import QtQuick.Controls

AbstractButton {
    id: button
    property color accent: "#63f6f5"
    property bool picked: false
    property bool primary: false
    property string hint: ""
    property int size: 13
    property bool quiet: false
    hoverEnabled: true
    activeFocusOnTab: true
    Accessible.name: text
    Accessible.description: hint
    padding: 6
    implicitHeight: 34
    implicitWidth: Math.ceil(contentItem.implicitWidth)+24
    opacity: enabled ? 1 : 0.48
    ToolTip.visible: hint!=="" && (hovered || activeFocus)
    ToolTip.delay: 500
    ToolTip.text: hint
    background: Rectangle {
        radius: 6
        color: button.primary ? button.accent : button.down ? "#285067" : button.picked ? Qt.alpha(button.accent,0.135) : button.hovered?"#203249":button.quiet?"transparent":"#152235"
        border.width: button.activeFocus?2:1
        border.color: button.activeFocus?"white":button.picked?Qt.alpha(button.accent,0.6):button.hovered?"#779bb0":button.quiet||button.primary?"transparent":"#344960"
    }
    contentItem: Text {
        text: button.text
        textFormat: Text.PlainText
        color: button.primary?"#091924":button.picked?button.accent:button.hovered||button.activeFocus?"#fff":"#d3dff1"
        font.family: "Inter"
        font.pixelSize: button.size
        font.weight: button.picked||button.primary?Font.Bold:Font.DemiBold
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
    }
    Keys.onReturnPressed: event=>{ if(!event.isAutoRepeat)click(); event.accepted=true }
    Keys.onEnterPressed: event=>{ if(!event.isAutoRepeat)click(); event.accepted=true }
    Keys.onSpacePressed: event=>{ event.accepted=event.isAutoRepeat }
    Keys.onReleased: event=>{ if(event.isAutoRepeat&&event.key===Qt.Key_Space)event.accepted=true }
}
