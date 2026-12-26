import QtQuick
import Quickshell

// The Deck's desktop under the night light. studio/share/afterglow-ramp.json has a row for each percent of warmth:
// kelvin, linear RGB and the matched light, from Qoopa's afterglow_table.h.
Item {
    id: art
    property var curve: []
    property int warmth: 30
    property int softness: -1
    property string wallpaper: ""
    // The whole screen has the tint now, this picture with it.
    property bool worn: false
    readonly property var tone: curve[warmth] || [6500,1,1,1,1]
    readonly property int kelvin: Math.round(tone[0])
    readonly property real floorLight: .20 / (.2126*tone[1] + .7152*tone[2] + .0722*tone[3])
    readonly property real light: Math.min(1,Math.max(floorLight, softness < 0 ? tone[4] :
        1-.45*Math.pow(softness/100,1.2)*Math.min(1,warmth/5)))
    Item {
        anchors.fill:parent
        layer.enabled:!art.worn && GraphicsInfo.api !== GraphicsInfo.Software
        layer.effect:ShaderEffect {
            readonly property vector4d tone: Qt.vector4d(art.tone[1],art.tone[2],art.tone[3],1)
            readonly property real light: art.light
            fragmentShader:"night.frag.qsb"
        }
        Image {
            anchors.fill:parent; asynchronous:true; mipmap:true; fillMode:Image.PreserveAspectCrop; sourceSize.width:1280
            source:"file://"+(art.wallpaper || Quickshell.env("HYPRBRO_ROOT")+"/qoopa/assets/house-stock.jpg")
        }
    }
}
