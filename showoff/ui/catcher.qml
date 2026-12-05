import QtQuick
import Quickshell
import Quickshell.Wayland

// The live show's ears: a transparent layer over the show's own stage that takes the keyboard. Any key, click,
// scroll or real pointer move ends the show, as in the classic reel (ui/shell.qml). The supervisor reads
// "SHOWOFF-END interrupt:<why>" from this log. The picture is drawn over it by the mixer; it shows nothing itself.
ShellRoot {
    id: root
    property bool armed: false             // not the Enter that started the show
    Timer { interval: 1200; running: true; onTriggered: root.armed = true }
    function end(why) {
        if (!armed) return;
        console.log("SHOWOFF-END interrupt:" + why);
        Qt.quit();
    }
    PanelWindow {
        anchors { top: true; bottom: true; left: true; right: true }
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff-catch"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
        Item {
            anchors.fill: parent
            focus: true
            Keys.onPressed: function (e) { root.end("key"); e.accepted = true; }
        }
        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            acceptedButtons: Qt.AllButtons
            property real x0: -1
            property real y0: -1
            onPressed: root.end("click")
            onWheel: root.end("scroll")
            onPositionChanged: function (m) {
                if (!root.armed || x0 < 0) { x0 = m.x; y0 = m.y; return; }
                if (Math.abs(m.x - x0) + Math.abs(m.y - y0) > 48) root.end("pointer");
            }
        }
    }
}
