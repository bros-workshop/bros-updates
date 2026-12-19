import QtQuick
import Quickshell
import Quickshell.Io

// One request at a time, with no backlog if a stage misses a frame.
Image {
    id: frame
    required property var command
    required property string request
    property bool ready: false
    property bool pending: false
    cache: false
    asynchronous: true
    retainWhileLoading: true
    property string sent: ""
    function pump() {
        if (ready && !pending && request && request !== sent) {
            pending = true
            sent = request
            worker.write(sent + "\n")
        }
    }
    onRequestChanged: pump()
    onStatusChanged: if (status === Image.Ready || status === Image.Error) {
        pending = false
        pump()
    }
    FrameAnimation {
        running: frame.ready && frame.request !== ""
        onTriggered: frame.pump()
    }
    Process {
        id: worker
        command: frame.command
        stdinEnabled: true
        Component.onCompleted: running = true
        stdout: SplitParser {
            onRead: line => {
                if (line === "ready") { console.log("FILM worker ready"); frame.ready = true }
                else if (/^(frame|full|short) \/proc\/\d+\/fd\/\d+$/.test(line)) frame.source = "file://" + line.split(" ")[1]
            }
        }
        onExited: (code, status) => { console.log("FILM worker done", code, status); frame.ready = false }
    }
}
