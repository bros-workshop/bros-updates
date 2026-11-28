import QtQuick
import Quickshell
import Quickshell.Wayland

ShellRoot {
    Variants {
        model: Quickshell.screens
        PanelWindow {
            required property var modelData
            screen: modelData
            anchors { top: true; right: true; bottom: true; left: true }
            exclusionMode: ExclusionMode.Ignore
            WlrLayershell.layer: WlrLayer.Background
            WlrLayershell.namespace: "longboard-window-demo"
            color: Quickshell.env("LONGBOARD_DEMO_BG")
            Image {
                anchors.fill: parent
                source: Quickshell.env("LONGBOARD_DEMO_WALLPAPER")
                fillMode: Image.PreserveAspectCrop
                cache: false
            }
        }
    }
}
