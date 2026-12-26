import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland

// The window of the April prank (Show.qml), on the screen in use. rain/april.py starts it with everything it needs in
// BRO_APRIL, and ends it. Only what is drawn takes clicks. The keyboard stays where it is until a field in here is clicked.
ShellRoot {
    id: app
    readonly property var setup: JSON.parse(Quickshell.env("BRO_APRIL") || "null")
    Timer { interval: 1; running: !app.setup; onTriggered: Qt.quit() }

    // Escape, from the desktop: rain/april.py asks for the word while this is up.
    Connections {
        target: Hyprland
        function onRawEvent(event) { if (event.name === "custom" && event.data === "bros-april-escape" && shown.item) shown.item.show.leave() }
    }

    // The program that draws Little Bro. It runs from his entrance until he is gone.
    Process {
        id: pet
        command: ["python3", "-IB", (app.setup?.root || "") + "/rain/april/pet.py"]
        stdinEnabled: true
        stdout: SplitParser { onRead: text => line.heard(text) }
        onStarted: { for (const text of line.early) write(text); line.early = [] }
        onExited: { if (line.wanted) { line.wanted = false; line.gone() } }
    }
    QtObject {
        id: line
        property bool wanted: false
        property var early: []
        signal heard(string text)
        signal gone()
        function start() { wanted = true; pet.running = true }
        function stop() { wanted = false; pet.running = false }
        function write(text) { if (pet.running) pet.write(text); else early.push(text) }
    }

    LazyLoader {
        id: shown
        active: !!app.setup
        component: PanelWindow {
            id: win
            property alias show: show
            property bool typing: false
            property bool held: false
            screen: Quickshell.screens.find(s => s.name === app.setup.screen) || Quickshell.screens[0]
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.namespace: "hyprbro-april"
            WlrLayershell.layer: WlrLayer.Overlay
            // It asks for the keyboard when a field is clicked. Once it has it, the next click elsewhere takes it back.
            WlrLayershell.keyboardFocus: !typing ? WlrKeyboardFocus.None : held ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.Exclusive
            onClosed: Qt.quit()

            property var solids: []
            Variants { id: spots; model: win.solids; Region { required property var modelData; item: modelData } }
            mask: Region { regions: spots.instances }
            function look() {
                const now = show.solid()
                if (now.length !== solids.length || now.some((one, i) => one !== solids[i])) solids = now
            }
            Timer { interval: 60; repeat: true; running: true; onTriggered: win.look() }

            Show {
                id: show
                anchors.fill: parent
                setup: app.setup
                wire: line
                dpr: win.devicePixelRatio
                onKeys: wanted => { win.held = false; win.typing = wanted }
                onAwakeChanged: if (awake && win.typing) win.held = true
                onOver: { bye.start() }
                opacity: bye.running ? 0 : 1
                Behavior on opacity { enabled: !show.calm; NumberAnimation { duration: 160 } }
                Component.onCompleted: if (app.setup.only === "reveal") Qt.callLater(finish, "quiet")
            }
            Timer { id: bye; interval: show.calm ? 1 : 200; onTriggered: Qt.quit() }
        }
    }
}
