import QtQuick
import Quickshell
import Quickshell.Io

// The window. Everything it shows comes from app.py over one private socket, and everything it asks goes back there.
ShellRoot {
    id: app
    property var now: ({})
    function tell(ask) { line.write(JSON.stringify(ask) + "\n"); line.flush() }
    Socket {
        id: line
        path: Quickshell.env("BROS_PHONE")
        connected: true
        onConnectedChanged: connected ? app.tell({op: "watch"}) : Qt.quit()
        parser: SplitParser { onRead: text => { try { app.now = JSON.parse(text) } catch (e) { console.warn("Phone:", e) } } }
    }
    Window {
        id: window
        title: "Phone"
        width: Math.min(1180, Screen.width); height: Math.min(760, Screen.height - 32)
        minimumWidth: 560; minimumHeight: 520
        visible: true; color: "#08111e"
        onClosing: Qt.quit()
        onActiveChanged: app.tell({op: "active", on: active})
        Phone {
            anchors.fill: parent
            focus: true
            now: app.now
            clipboard: () => Quickshell.clipboardText
            onAsk: message => app.tell(message)
        }
        Shortcut { sequence: "Escape"; onActivated: Qt.quit() }
    }
}
