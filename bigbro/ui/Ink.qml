import QtQuick
import qs

Text {
    property bool numeric: false
    property bool small: false
    property string icon: ""
    textFormat: Text.PlainText
    font.family: icon ? "Symbols Nerd Font Mono" : numeric ? Theme.digits : Theme.face
    font.pixelSize: small ? 12 : 15
    font.weight: small ? Font.DemiBold : Font.Medium
    font.letterSpacing: small ? 0.8 : 0
    color: small ? Theme.secondary : Theme.ink
    text: icon ? Theme.glyph(icon) : ""
    verticalAlignment: Text.AlignVCenter
    elide: Text.ElideRight
}
