import QtQuick
import Quickshell
import QtWayland.Compositor
import QtWayland.Compositor.XdgShell

// The compositor behind Guest.qml: one private socket for the programs that draw inside a page.
//
// It starts with the first page that needs it and stays until Studio closes. Without a program it does nothing, and Qt
// crashes when a compositor goes away while the last frame of a program is still on its way out.
WaylandCompositor {
    id: host
    required property var window
    // The last frame stays and the program sleeps.
    property bool still: false
    // Pixels for each unit of a program's window.
    property int scale: 1
    readonly property var output: screen
    signal arrived(var toplevel, var surface)
    // A name nobody else can hold: Qt ends the whole program when the socket is taken.
    socketName: "studio-guest-" + Quickshell.processId + "-" + Date.now()
    defaultOutput: screen
    WaylandOutput {
        id: screen
        window: host.window
        sizeFollowsWindow: true
        scaleFactor: host.scale
        automaticFrameCallback: !host.still
    }
    XdgShell { onToplevelCreated: (toplevel, surface) => host.arrived(toplevel, surface) }
}
