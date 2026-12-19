import QtQuick
import qs

// The two hands. All labels and chords, including the Files quiz, come
// from the director's map. Someone with different modifiers gets keys_own.
Item {
    id: hands
    required property var info
    required property var beat
    required property real remaining
    readonly property var symbols: ({
        "studio.open":0xf03d8, "toggles.open":0xf0493, "hardware.open":0xf0379,
        "apps.browser":0xf059f, "apps.files":0xf024b, "apps.wordcraft":0xf03eb, "apps.calculator":0xf00ec
    })
    Column {
        x: 154; y: 84; width: 1292; spacing: 14
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter
            text: hands.beat.title || ""; textFormat: Text.PlainText
            font.family: Theme.fontDisplay; font.pixelSize: 48; color: "white"
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: 26
        }
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter
            text: hands.beat.body || ""; textFormat: Text.PlainText
            font.family: Theme.fontUi; font.pixelSize: 25*Theme.ts; color: "#e5efff"
            wrapMode: Text.WordWrap; lineHeight: 1.15
        }
    }
    Repeater {
        model: [hands.info.left || [], hands.info.right || []]
        Item {
            id: side
            required property int index
            required property var modelData
            readonly property color hue: index ? "#ffad74" : "#65f1ed"
            x: index ? 958 : 62; y: 285
            width: 580; height: 482
            Loader {
                anchors.fill: parent
                source: "file://" + Theme.root + "/hardware/ui/Jewel.qml"
                onLoaded: { item.hue = side.hue; item.lit = true }
            }
            TourChord {
                x: 23; y: 23; width: 179; size: 33
                caps: [side.index ? "Alt" : "Super"]; hue: side.hue
            }
            Text {
                x: 235; y: 34
                text: side.index ? "Apps" : "BrOS"
                color: side.hue; font.family: Theme.fontDisplay; font.pixelSize: 34
            }
            Column {
                x: 20; y: 122; spacing: 6
                Repeater {
                    model: side.modelData
                    Rectangle {
                        id: row
                        required property var modelData
                        readonly property bool asked: hands.info.asked === modelData.slot
                        readonly property bool done: hands.info.lit === modelData.slot
                        readonly property color hue: done ? Theme.good : side.hue
                        width: 540; height: 324/side.modelData.length
                        radius: 9
                        color: Qt.alpha(hue, done ? .23 : asked ? .15 : .042)
                        border.color: asked || done ? hue : "#1ccee8ff"
                        border.width: 1.5
                        Text {
                            x: 16; anchors.verticalCenter: parent.verticalCenter
                            text: String.fromCodePoint(hands.symbols[row.modelData.slot] || 0xf030c)
                            font.family: "Symbols Nerd Font Mono"; font.pixelSize: 33; color: row.hue
                        }
                        Text {
                            x: 65; anchors.verticalCenter: parent.verticalCenter
                            text: row.modelData.name; color: "white"
                            font.family: Theme.fontUi; font.weight: Font.DemiBold; font.pixelSize: 23*Theme.ts
                        }
                        TourChord {
                            x: 216; width: 310; anchors.verticalCenter: parent.verticalCenter
                            size: 22; hue: row.hue
                            caps: (row.asked ? row.modelData.key.replace(/^.*\+/, "?+") : row.modelData.key).split("+")
                        }
                    }
                }
            }
        }
    }
    Rectangle { x: 65; y: 830; width: 945*hands.remaining; height: 3; color: Theme.accent }
}
