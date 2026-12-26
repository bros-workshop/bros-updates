import QtQuick
import "words.js" as W

// One faint line, bottom left.
Text {
    property string name: ""
    property real born: 0
    readonly property bool answered: true
    readonly property bool leaving: false
    x: 22; y: show.height - height - 20
    text: { let out = ""; for (const [at, line] of W.corner) if (show.t >= at) out = line; return out + (show.spread > 90 ? "   " + W.cards["ai-trash"].badge : "") }
    color: "white"; opacity: .42; style: Text.Outline; styleColor: Qt.rgba(0, 0, 0, .35)
    font.family: show.face; font.pixelSize: 15; font.weight: Font.Medium
}
