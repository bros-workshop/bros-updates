import QtQuick
import qs

// Use Hardware's inert artwork and plates. Top Shelf's Luau controller talks to
// the audio service, so only its Outputs layout and meter pattern are reproduced.
Item {
    id: audio
    required property var info
    required property bool turn
    readonly property bool mixer: info.panel === "mixer"
    readonly property int selected: info.sel || 0
    readonly property var devices: info.devices || []
    readonly property int headsetIndex: devices.findIndex(d => d.kind === "headset")
    readonly property var device: devices[mixer ? headsetIndex : selected] || ({})
    readonly property var hues: ({mouse:"#60f6ec", input:"#c399ff", output:"#ffbe60", headset:"#66ebff"})
    readonly property color hue: hues[device.kind] || Theme.accent

    component Label: Text {
        font.family: Theme.fontUi
        font.pixelSize: 22 * Theme.ts
        color: "#f5faff"
        textFormat: Text.PlainText
    }
    component Plate: Loader {
        id: plate
        property color hue
        property bool lit: false
        property bool showcase: false
        source: "file://" + Theme.root + "/hardware/ui/Jewel.qml"
        onLoaded: {
            item.hue = Qt.binding(() => plate.hue)
            item.lit = Qt.binding(() => plate.lit)
            item.focused = Qt.binding(() => plate.lit && !plate.showcase)
            item.showcase = showcase
        }
    }
    component Art: Item {
        id: art
        property string kind
        Image {
            anchors.fill: parent
            source: art.kind === "headset" ? "headset.svg" : ""
            fillMode: Image.PreserveAspectFit
            sourceSize.width: Math.max(1,width)
        }
        Loader {
            anchors.fill: parent
            active: art.kind !== "headset"
            Component.onCompleted: setSource("file://" + Theme.root + "/hardware/ui/Art.qml", {
                kind: Qt.binding(() => art.kind), glass: true,
                hue: Qt.binding(() => audio.hues[art.kind] || Theme.accent)
            })
        }
    }
    component Shell: Rectangle {
        id: panel
        required property string title
        y: 79; height: 604
        radius: 18
        color: title === "Mixer" ? "#fb131318" : "transparent"
        border.color: "#648db3da"
        border.width: title === "Mixer" ? 1 : 0
        Loader {
            anchors.fill: parent
            active: panel.title !== "Mixer"
            Component.onCompleted: setSource("file://" + Theme.root + "/hardware/ui/Prism.qml",
                                             {body: "#0b1524", rays: .4, calm: Qt.binding(() => Theme.less)})
        }
        Row {
            x: 32; y: 22; spacing: 5
            Repeater {
                model: ["#66edf6","#b2a3ff","#ff79ae"]
                Rectangle {
                    required property string modelData
                    width: 6; height: 22; rotation: 21; color: modelData
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Label {
                leftPadding: 12
                text: panel.title
                font.bold: true; font.pixelSize: 32
            }
        }
    }

    // Leave the headset in view as the two rooms trade places.
    property real travel: mixer ? 1 : 0
    Behavior on travel {
        enabled: !Theme.less
        NumberAnimation { duration: 760; easing.type: Easing.InOutCubic }
    }
    Shell {
        title: "Hardware"
        x: 154 - audio.travel * 360
        width: 1292
        visible: opacity > 0
        opacity: Math.max(0,1-audio.travel*1.6)
        Column {
            x: 26; y: 87; spacing: 11
            Repeater {
                model: audio.devices
                Item {
                    id: tile
                    required property var modelData
                    required property int index
                    readonly property color hue: audio.hues[modelData.kind] || Theme.accent
                    width: 510; height: 114
                    Plate { anchors.fill: parent; hue: tile.hue; lit: tile.modelData.kind === audio.device.kind || click.containsMouse }
                    Art { x: 5; y: 5; width: 135; height: 104; kind: tile.modelData.kind }
                    Column {
                        x: 146; spacing: 4
                        anchors.verticalCenter: parent.verticalCenter
                        Label {
                            text: ["MOUSE","BUILT-IN AUDIO INPUT","AUDIO OUTPUT","JUST CONNECTED"][tile.index]
                            font.family: Theme.fontMono; font.pixelSize: 14; font.letterSpacing: 1.8
                            font.bold: true; color: tile.hue
                        }
                        Label { text: tile.modelData.name; font.bold: true; font.pixelSize: 24 * Theme.ts }
                        Label { text: tile.modelData.state; color: "#c0cde1"; font.pixelSize: 18 * Theme.ts }
                    }
                    Label { x: 473; y: 34; text: "›"; color: tile.hue; font.pixelSize: 34 }
                    MouseArea {
                        id: click
                        anchors.fill: parent; hoverEnabled: true
                        enabled: audio.turn && !audio.mixer
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Bridge.send({ev:"row",i:tile.index})
                    }
                }
            }
        }
        Item {
            x: 554; y: 87; width: 712; height: 489
            Plate { anchors.fill: parent; hue: audio.hue; lit: true; showcase: true }
            Art {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 10; width: 410; height: 258; kind: audio.device.kind || ""
                visible: audio.device.kind !== "headset"
            }
            Column {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 297; spacing: 9
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: audio.device.name || ""; font.pixelSize: 34 * Theme.ts; font.bold: true
                }
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: audio.device.state || ""; color: "#c0cde1"
                }
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: audio.device.kind === "headset"
                    width: 190; height: 50; radius: 8
                    color: open.containsMouse ? "white" : audio.hue
                    Label { anchors.centerIn: parent; text: "Open Mixer"; color: "#061527"; font.bold: true; font.pixelSize: 19 }
                    MouseArea {
                        id: open
                        anchors.fill: parent; hoverEnabled: true
                        enabled: audio.turn && !audio.mixer
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Bridge.key("continue")
                    }
                }
            }
        }
    }

    Shell {
        title: "Mixer"
        x: 665 + (1-audio.travel)*460
        width: 810
        opacity: Math.max(0,(audio.travel - .33) / .67)
        visible: opacity > 0
        Row {
            x: 30; y: 74
            Repeater {
                model: Theme.rainbow.length
                Rectangle {
                    required property int index
                    width: 750 / Theme.rainbow.length; height: 2
                    color: Theme.rb(index)
                }
            }
        }
        Label { x: 34; y: 91; text: "OUTPUTS"; font.pixelSize: 17; font.letterSpacing: 3; color: Theme.accent }
        Column {
            x: 28; y: 134; spacing: 20
            Repeater {
                model: audio.info.outputs || []
                Rectangle {
                    id: output
                    required property int index
                    required property var modelData
                    readonly property bool live: audio.info.out === modelData.id
                    readonly property int volume: index ? 65 : 40
                    width: 754; height: 152; radius: 6
                    color: index === audio.selected || choose.containsMouse ? "#1c2c36" : "#19191f"
                    border.color: index === audio.selected ? Theme.accent : "#39475d"
                    border.width: 2
                    Art { x: 15; y: 12; width: 74; height: 60; kind: output.index ? "headset" : "output" }
                    Label { x: 104; y: 16; text: output.modelData.name; font.bold: true; font.pixelSize: 24 * Theme.ts }
                    Label { x: 104; y: 51; text: output.index ? "Headset · USB" : "Built in"; color: "#b4c7df"; font.pixelSize: 17 * Theme.ts }
                    Chamfer {
                        id: makeDefault
                        visible: !output.live
                        x: parent.width - 174; y: 16
                        width: 164; height: 55; cut: 13
                        doubleEdge: false; edgeWidth: 1
                        fill: Theme.alpha(Theme.accent,.1)
                    }
                    Label {
                        anchors.centerIn: makeDefault
                        text: output.live ? "✓  In use" : "Use this"
                        color: output.live ? Theme.accent : "#edf1ff"; font.weight: Font.DemiBold
                    }
                    Chamfer {
                        x: 24; y: 85; width: 49; height: 49
                        cut: 12; doubleEdge: false
                        fill: Theme.alpha(Theme.accent,.12)
                    }
                    Loader {
                        x: 34; y: 95; width: 29; height: 29
                        Component.onCompleted: setSource("file://" + Theme.root + "/hardware/ui/Glyph.qml",{symbol:"sound",tint:"#c8d7ed"})
                    }
                    // Top Shelf's default fader has 30 LEDs over a 0–150% range.
                    Item {
                        id: meter
                        x: 90; y: 99
                        width: 536; height: 22
                        function tint(i) {
                            const n = i * (Theme.rainbow.length - 1) / 29
                            const k = Math.floor(n)
                            return Theme.mix(Theme.rb(k), Theme.rb(k+1), n-k)
                        }
                        Row {
                            spacing: 4
                            Repeater {
                                model: 30
                                Rectangle {
                                    required property int index
                                    width: 14; height: 22; radius: 1
                                    color: meter.tint(index)
                                    opacity: index*5 < output.volume ? 1 : .13
                                    Rectangle { y: 6; width: 14; height: 2; color: "#75000000" }
                                    Rectangle { y: 14; width: 14; height: 2; color: "#75000000" }
                                }
                            }
                        }
                        Rectangle {
                            x: output.volume / 5 * 18 - 12; y: 1
                            width: 20; height: 20; rotation: 45
                            border.width: 2; border.color: "white"
                            color: parent.tint(output.volume / 5)
                        }
                    }
                    Label { x: 656; y: 94; text: output.volume + "%"; font.bold: true }
                    MouseArea {
                        id: choose
                        anchors.fill: parent; hoverEnabled: true
                        enabled: audio.turn && audio.mixer
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Bridge.send({ev:"row",i:output.index})
                    }
                }
            }
        }
        Label {
            x: 36; y: 506
            text: "Practice music  →  " + (audio.info.out === "headset" ? "Practice headset" : "Speakers")
            color: "#ccdaf1"
        }
    }
    // A silent spectrum lights up under the headset when the practice route changes.
    Row {
        x: 155; y: 596
        height: 52; spacing: 6
        opacity: audio.travel
        Repeater {
            model: 32
            Rectangle {
                required property int index
                readonly property bool routed: audio.info.out === "headset"
                anchors.verticalCenter: parent.verticalCenter
                width: 7; radius: 3
                height: routed ? 8 + Math.sin(index / 31 * Math.PI) * (13 + 33 * Math.abs(Math.cos(index * 2.1))) : 5
                color: routed ? Theme.rb(Math.floor(index * Theme.rainbow.length / 32)) : "#7984a2"
                Behavior on height {
                    enabled: !Theme.less
                    NumberAnimation { duration: 240 + index * 12; easing.type: Easing.OutBack }
                }
            }
        }
    }
    Art {
        visible: audio.device.kind === "headset" || audio.travel > 0
        kind: "headset"
        width: 410 + 132 * audio.travel; height: 258 + 162 * audio.travel
        x: 1064 - width/2 - 705 * audio.travel
        y: 176 - 28 * Math.sin(audio.travel * Math.PI) - 4 * audio.travel
        rotation: -8 * Math.sin(audio.travel * Math.PI)
    }
}
