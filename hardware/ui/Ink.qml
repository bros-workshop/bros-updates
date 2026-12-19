import QtQuick

Text {
    property real pixels: 14
    property bool mono: false
    font.family: mono ? "JetBrains Mono" : "Inter"
    font.letterSpacing: mono ? 1.2 : 0
    font.pixelSize: Math.round(pixels)
    font.weight: mono ? Font.Bold : Font.Normal
    color: "#f3f7ff"
    verticalAlignment: Text.AlignVCenter
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
}
