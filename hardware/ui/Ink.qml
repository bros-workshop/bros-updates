import QtQuick

Text {
    property real pixels: 14
    property bool mono: false
    // A long file name breaks after a _ or a -, and gives up its middle first: the start and the ending tell files apart.
    function brief(name, most) {
        const all = Array.from(name)
        return (all.length > most + 4 ? all.slice(0, most - 17).join("") + "…" + all.slice(-16).join("") : name).replace(/([_-]+)/g, "$1\u200b")
    }
    font.family: mono ? "JetBrains Mono" : "Inter"
    font.letterSpacing: mono ? 1.2 : 0
    font.pixelSize: Math.round(pixels)
    font.weight: mono ? Font.Bold : Font.Normal
    color: "#f3f7ff"
    verticalAlignment: Text.AlignVCenter
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    Accessible.role: Accessible.StaticText
    Accessible.name: text
}
