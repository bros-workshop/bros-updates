import QtQuick
import Quickshell
import Quickshell.Wayland
import "."

ShellRoot {
    id: badges
    readonly property var labels: JSON.parse(Quickshell.env("BROS_DISPLAY_LABELS") || "{}")
    Timer { running: true; interval: 4000; onTriggered: Qt.quit() }
    Variants {
        model: Quickshell.screens.filter(s => !!badges.labels[s.name])
        PanelWindow {
            id: badge
            required property var modelData
            readonly property var info: badges.labels[modelData.name]
            readonly property color tint: ["#54f6ff","#c096ff","#ff77ae","#ffca65","#70ffc3"][(info[0]-1)%5]
            screen: modelData
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "bros-display-number"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            mask: Region {}
            implicitWidth: Math.min(360, modelData.width)
            implicitHeight: 236
            Prism {
                anchors.fill: parent
                anchors.margins: 12
                body: "#091524"
                edge: badge.tint
                side: "#a38bff"
                rays: .6
                Ink {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 4
                    height: 140
                    pixels: 114
                    color: badge.tint
                    font.weight: Font.Black
                    text: badge.info[0]
                }
                Ink {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 144
                    width: parent.width - 48
                    pixels: 19
                    font.weight: Font.Bold
                    horizontalAlignment: Text.AlignHCenter
                    maximumLineCount: 1
                    elide: Text.ElideRight
                    text: badge.info[1]
                }
                Ink {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 173
                    color: "#bccde4"
                    pixels: 13
                    mono: true
                    text: badge.modelData.name
                }
            }
        }
    }
}
