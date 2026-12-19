import QtQuick
import "."
import QtQuick.Window

Item {
    id: art
    required property string kind
    required property color hue
    required property bool glass
    readonly property string symbol: ({input: "mic", output: "sound", display: "screen", accessory: "bluetooth",
                                     "video capture": "video", "video device": "video"})[kind] || kind
    readonly property bool illustrated: ["mouse", "printer", "dock", "mic"].includes(symbol)
    Accessible.ignored: true
    Image {
        anchors.fill: parent
        source: art.illustrated ? (art.glass ? "glass/" : "art/") + art.symbol + ".svg" : ""
        fillMode: Image.PreserveAspectFit
        sourceSize.width: Math.max(1, Math.round(Math.min(width, height*4/3) * Screen.devicePixelRatio))
        smooth: true
        mipmap: false
    }
    Glyph {
        anchors.centerIn: parent
        visible: !art.illustrated
        symbol: art.symbol
        width: Math.min(parent.width, parent.height) * 0.78
        height: width
        tint: art.hue
    }
}
