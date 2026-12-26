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
    // A click needs no ring to say where it landed.
    readonly property bool ringed: activeFocus && focusReason!==Qt.MouseFocusReason
    hoverEnabled: true
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    activeFocusOnTab: true
    Accessible.name: text
    Accessible.description: hint
    Accessible.checkable: picked
    Accessible.checked: picked
    padding: 6
    implicitHeight: 34
    implicitWidth: Math.ceil(contentItem.implicitWidth)+24
    opacity: enabled ? 1 : 0.48
    // Asks for its own words, not the hint: shown before they arrive, it would stay an empty box.
    ToolTip.visible: ToolTip.text!=="" && (hovered || activeFocus)
    ToolTip.delay: 500
    ToolTip.text: hint
    background: Rectangle {
        radius: 6
        color: button.primary ? button.accent : button.down ? "#285067" : button.picked ? Qt.alpha(button.accent,0.135) : button.hovered?"#203249":button.quiet?"transparent":"#152235"
        border.width: button.ringed?2:1
        border.color: button.ringed?"white":button.picked?Qt.alpha(button.accent,0.6):button.hovered?"#779bb0":button.quiet||button.primary?"transparent":"#344960"
    }
    contentItem: Text {
        text: button.text
        color: button.primary?"#091924":button.picked?button.accent:button.hovered||button.activeFocus?"#fff":"#d3dff1"
        font.family: "Inter"
        font.pixelSize: button.size
        font.weight: button.picked||button.primary?Font.Bold:Font.DemiBold
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
    }
    Keys.onReturnPressed: click()
}
