import QtQuick
import Quickshell
import Quickshell.Wayland
// Test-only stand-in for another component's layer surface (Noctalia's shelf panel, Peace Out, Bouncer's reveal):
// maps a small overlay with namespace $WELCOME_TEST_NS for $WELCOME_TEST_MS ms, then quits (openlayer/closelayer).
ShellRoot {
    PanelWindow {
        color: "#40ffffff"
        implicitWidth: 120; implicitHeight: 40
        anchors { top: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: Quickshell.env("WELCOME_TEST_NS")
    }
    Timer { interval: parseInt(Quickshell.env("WELCOME_TEST_MS") || "800"); running: true; onTriggered: Qt.quit() }
}
