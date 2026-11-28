import QtQuick
import Quickshell
import Quickshell.Wayland
// Test-only wallpaper for the nested compositor (no swaybg/Noctalia needed): one background layer per screen.
ShellRoot {
    Variants {
        model: Quickshell.screens
        PanelWindow {
            required property var modelData
            screen: modelData
            color: "black"
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            WlrLayershell.layer: WlrLayer.Background
            WlrLayershell.namespace: "welcome-test-wallpaper"
            Image { anchors.fill: parent; source: "file://" + Quickshell.env("WELCOME_TEST_WALLPAPER"); fillMode: Image.PreserveAspectCrop; sourceSize.width: 1920 }
        }
    }
}
