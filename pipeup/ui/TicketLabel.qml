import QtQuick
import qs

Text {
    property bool heading: false
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    color: heading ? Theme.fg : Theme.label
    font.family: Theme.fontUi
    font.pixelSize: heading ? 16 : 14
    font.weight: heading ? Font.DemiBold : Font.Normal
}
