import QtQuick
import Quickshell
import Quickshell.Io

// Keep the live renderer a few ticks ahead of the display. The worker
// has twelve shared buffers. At most eight requests can be outstanding.
Item {
    id: frames
    required property var command
    required property var cue
    property int requested: -1
    property int decoded: -1
    property int displayed: -1
    property int serial: 0
    property var waiting: []
    property var prepared: []
    property int delivered: 0
    property int held: 0
    property bool ready: false
    function tick() {
        return cue.start ? Math.max(0, Math.floor((Date.now()+8-cue.start)*.06)) : 0
    }
    function pump() {
        if (!ready) return
        const due = tick()
        let lines = ""
        // Fill the queue behind the curtain. Bound the renderer backlog
        // separately so a slow frame cannot delay the whole walk.
        while (waiting.length < 3 && prepared.length+waiting.length < 20 && requested < due+20) {
            requested = Math.max(requested+1, due)
            waiting.push(requested)
            const sec = requested/60
            const slide = sec-6
            lines += String(sec) + " " + (cue.reveal ? slide : Math.min(1,slide)) + "\n"
        }
        if (lines) worker.write(lines)
    }
    onCueChanged: pump()
    Repeater {
        id: buffers
        model: 23
        Image {
            required property int index
            property int number: -1
            anchors.fill: parent
            visible: frames.displayed === index
            asynchronous: false
            cache: false
        }
    }
    FrameAnimation {
        running: !!frames.cue.start
        onTriggered: {
            const n = frames.tick()
            if (n > 0) {
                let next = frames.displayed
                // Round callback jitter to the next refresh. Catch up
                // against wall time after a real stall.
                const step = buffers.itemAt(next).number + 1
                const target = Math.max(n-1, Math.min(n+1,step))
                while (frames.prepared.length && buffers.itemAt(frames.prepared[0]).number <= target)
                    next = frames.prepared.shift()
                if (next === frames.displayed) frames.held++
                else frames.displayed = next
                if (++frames.delivered % 60 === 0)
                    console.log("FILM walk", frames.delivered, frames.decoded, n, "held", frames.held,
                                "shown", buffers.itemAt(next).number)
            }
            frames.pump()
        }
    }
    Process {
        id: worker
        command: frames.command
        stdinEnabled: true
        Component.onCompleted: running = true
        stdout: SplitParser {
            onRead: line => {
                if (line === "ready") frames.ready = true
                else if (/^frame \/proc\/\d+\/fd\/\d+$/.test(line)) {
                    const number = frames.waiting.shift()
                    const slot = buffers.itemAt(frames.serial++%23)
                    slot.source = ""
                    slot.source = "file://" + line.split(" ")[1]
                    if (slot.status !== Image.Ready) return
                    slot.number = number
                    frames.decoded = slot.number
                    if (!slot.number) {
                        frames.displayed = 0
                    } else frames.prepared.push(slot.index)
                    if (number === 20)
                        console.log("FILM primed", slot.sourceSize.width, slot.sourceSize.height, number)
                }
                frames.pump()
            }
        }
        onExited: (code, status) => { console.log("FILM worker done", code, status); frames.ready = false }
    }
}
