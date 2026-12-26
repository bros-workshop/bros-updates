import QtQuick
import qs

// A one-line hover note in the house style (smoked glass, accent hairline).
Rectangle {
    id: tt
    property string text: ""
    width: Math.min(t.implicitWidth + 16, 360); height: 24
    color: Theme.alpha(Theme.bg, 0.94)
    border.color: Theme.alpha(Theme.accent, 0.6)
    z: 10
    visible: text !== ""
    Text { Accessible.role: Accessible.StaticText; Accessible.name: text; id: t; anchors.centerIn: parent; width: parent.width - 16; elide: Text.ElideRight; text: tt.text; color: Theme.fg
           font.family: Theme.fontUi; font.pixelSize: 12 }
}
