import QtQuick
import QtQuick.Window
import Quickshell.Io
import QtWayland.Compositor
import QtWayland.Compositor.XdgShell

// The real program, drawing inside the page.
//
// Studio is a small compositor here (GuestHost.qml), and its one client is the page's `guest` command. The client lives
// as long as this item. It hears what to show on its stdin, one JSON object a line, {"show": KEY, "value": VALUE},
// where VALUE is the choice under the pointer or the number under the slider. Until it has drawn, or if it cannot, the
// page keeps its pictures.
Item {
    id: guest
    required property var studio
    required property var command
    required property var host
    // What the option in hand would be. Null shows the saved look.
    property var say: null
    // Where to look: the center, as parts of the window, and how much closer. Small things show at their real size.
    property var look: null
    readonly property real closer: Math.max(1, look?.[2] ?? 1)
    property real zoom: closer
    property real atX: look?.[0] ?? 0.5
    property real atY: look?.[1] ?? 0.5
    Behavior on zoom { NumberAnimation { duration: guest.studio.calm || !guest.shown ? 0 : 380; easing.type: Easing.OutCubic } }
    Behavior on atX { NumberAnimation { duration: guest.studio.calm || !guest.shown ? 0 : 380; easing.type: Easing.OutCubic } }
    Behavior on atY { NumberAnimation { duration: guest.studio.calm || !guest.shown ? 0 : 380; easing.type: Easing.OutCubic } }
    // A screen is drawn at the exact pixels of the page. An app window fills the picture at the desktop's own scale.
    property bool app: false
    // A window in a drawn desktop: it has the shape of its place, not the screen's.
    property bool fills: false
    // One window over the whole screen, to look at: the wallpaper behind its glass is soft, and it takes no input.
    property bool glass: false
    // Nobody has touched Studio for a while: the last frame stays and the program sleeps.
    property bool resting: false
    property bool failed: false
    // This choice is not something the program can show.
    property bool away: false
    readonly property bool ready: !failed && !away && !!view.surface && view.surface.hasContent
    readonly property bool shown: ready && frame.opacity === 1
    // It was clicked and has the keyboard.
    readonly property bool holdsKeys: view.activeFocus

    readonly property real shape: app || fills ? width / Math.max(1, height) : Math.max(1.25, Screen.width / Math.max(1, Screen.height))
    readonly property real units: app ? 1 : closer * Screen.devicePixelRatio
    readonly property int across: Math.round(frame.width * units)
    readonly property int down: Math.round(frame.height * units)
    property var toplevel: null
    function fit() {
        if (toplevel && across > 0 && down > 0)
            toplevel.sendConfigure(Qt.size(across, down), app ? [XdgToplevel.ActivatedState, XdgToplevel.MaximizedState] : [XdgToplevel.ActivatedState])
    }
    onAcrossChanged: settle.restart()
    onDownChanged: settle.restart()
    Timer { id: settle; interval: 90; onTriggered: guest.fit() }

    // At most one line a frame, always the newest.
    property string said: ""
    readonly property string line: say ? JSON.stringify(say) : ""
    onLineChanged: if (!beat.running) tell()
    function tell() {
        if (!line || line === said || !program.running) return
        said = line
        program.write(line + "\n")
        beat.restart()
    }
    Timer { id: beat; interval: 16; onTriggered: guest.tell() }

    Connections {
        target: guest.host
        function onArrived(toplevel, surface) {
            if (view.shellSurface || !program.running) return
            guest.toplevel = toplevel
            guest.fit()
            view.shellSurface = surface
            view.output = guest.host.output
        }
    }
    Binding { target: guest.host; property: "still"; value: guest.resting || guest.away }
    Binding { target: guest.host; property: "scale"; value: guest.app ? Math.ceil(Screen.devicePixelRatio) : 1 }
    Process {
        id: program
        command: guest.command
        running: guest.host.created
        stdinEnabled: true
        environment: ({WAYLAND_DISPLAY: guest.host.socketName, DISPLAY: null, HYPRLAND_INSTANCE_SIGNATURE: null})
        onStarted: guest.tell()
        onExited: guest.failed = true
        stderr: SplitParser { onRead: text => console.info("guest:", text) }
    }

    Item {
        id: frame
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * guest.shape))
        height: Math.floor(width / guest.shape)
        opacity: guest.ready ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: guest.studio.calm ? 0 : 180 } }
        clip: true
        // What a lock screen or a screensaver opens onto.
        Image {
            anchors.fill: view
            asynchronous: true; sourceSize.width: guest.glass ? 40 : 1240; fillMode: Image.PreserveAspectCrop
            source: guest.studio.localUrl(guest.studio.ridingDeck?.wallpaper)
        }
        ShellSurfaceItem {
            id: view
            width: frame.width * guest.zoom
            height: frame.height * guest.zoom
            x: -Math.max(0, Math.min(guest.zoom - 1, guest.atX * guest.zoom - 0.5)) * frame.width
            y: -Math.max(0, Math.min(guest.zoom - 1, guest.atY * guest.zoom - 0.5)) * frame.height
            autoCreatePopupItems: true
            inputEventsEnabled: !guest.glass
            onSurfaceDestroyed: { shellSurface = null; guest.toplevel = null }
        }
    }
    // Square, like the opening on the pages that show the desktop: a rounded mask makes Qt draw every frame twice.
    Rectangle {
        anchors.fill: frame; anchors.margins: -1; opacity: frame.opacity
        color: "transparent"; border.color: Qt.tint(guest.studio.panel, Qt.alpha(guest.studio.accent, 0.48))
    }
}
