pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The line-JSON link to the director (`bro tutorial`, Python). It owns the clock and the apps; we draw.
Singleton {
    id: b
    signal message(var m)
    property bool up: sock.connected

    function send(obj) {
        if (!sock.connected) return;
        sock.write(JSON.stringify(obj) + "\n");
        sock.flush();
    }
    function key(k) { send({ ev: "key", k: k }); }

    property Socket sock: Socket {
        id: sock
        path: Quickshell.env("WALK_SOCK") || ""
        connected: path.length > 0
        parser: SplitParser {
            onRead: data => {
                var m;
                try { m = JSON.parse(data); } catch (e) { console.warn("walk: bad line " + data); return; }
                b.message(m);
            }
        }
        onConnectedChanged: if (!connected) Qt.quit()
    }
}
