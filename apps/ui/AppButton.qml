import QtQuick
import QtQuick.Controls

Button {
    id: button
    required property color accent
    required property color ink
    property bool prominent: false
    property bool selected: false
    implicitHeight: 36
    leftPadding: 14
    rightPadding: 14
    focusPolicy: Qt.StrongFocus
    Accessible.checkable: selected
    Accessible.checked: selected
    font.pixelSize: 13
    font.weight: selected ? Font.Bold : Font.DemiBold
    contentItem: Text {
        text: button.text
        font: button.font
        color: button.enabled ? (button.prominent ? button.accent : button.ink) : Qt.alpha(button.ink, 0.42)
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
    }
    background: Canvas {
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections {
            target: button
            function onAccentChanged() { button.background.requestPaint(); }
            function onInkChanged() { button.background.requestPaint(); }
            function onHoveredChanged() { button.background.requestPaint(); }
            function onDownChanged() { button.background.requestPaint(); }
            function onVisualFocusChanged() { button.background.requestPaint(); }
            function onProminentChanged() { button.background.requestPaint(); }
            function onSelectedChanged() { button.background.requestPaint(); }
            function onEnabledChanged() { button.background.requestPaint(); }
        }
        onPaint: {
            const ctx = getContext("2d");
            ctx.reset();
            const hot = button.visualFocus || button.hovered;
            const tone = button.prominent ? button.accent : button.ink;
            ctx.strokeStyle = Qt.alpha(tone, button.visualFocus || button.selected ? 1 : button.enabled ? (hot ? 0.62 : 0.33) : 0.16);
            ctx.fillStyle = Qt.alpha(tone, button.down ? 0.26 : button.selected ? 0.20 : hot ? 0.15 : button.prominent ? 0.09 : 0.03);
            ctx.beginPath();
            ctx.moveTo(7, 0.5);
            ctx.lineTo(width - 0.5, 0.5);
            ctx.lineTo(width - 0.5, height - 7);
            ctx.lineTo(width - 7, height - 0.5);
            ctx.lineTo(0.5, height - 0.5);
            ctx.lineTo(0.5, 7);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
        }
    }
}
