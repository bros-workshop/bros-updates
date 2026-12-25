import QtQuick
import Quickshell
import Quickshell.Io
import qs

// Keep Filament as the accessible button and as the no-GLES renderer.
Filament {
    id: slot
    required property string phase
    required property real soundLevel
    required property int checkCount
    required property var deck
    required property bool reducedMotion
    required property bool presented
    property bool silent: false
    // A preview may hold the return wake at its first frame until presentation.
    property real previewTime: -1
    reviewing: phase === "approval"
    readonly property bool showing: visible && presented && !!Window.window?.visible
                                    && width > 0 && height > 0 && y + height > 0
                                    && y < parent.height && x + width > 0 && x < parent.width
    readonly property bool luminous: haveFrame && renderer.running
    property bool haveFrame: false
    property bool connected: false
    property bool pending: false
    property bool dirty: true
    property real fastUntil: 0
    property real nextAt: 0
    property string cue: ""

    function refresh() {
        dirty = true
        fastUntil = Math.max(fastUntil, Date.now()+680)
        request()
    }
    function request() {
        if (!showing || !connected || pending || (reducedMotion && !dirty)) return
        pending = true
        dirty = false
        const now = Date.now()
        const active = now < fastUntil || phase === "thinking" || phase === "acting"
        nextAt = now + (active ? 15 : phase === "approval" ? 120 : 31)
        const frame = {phase:phase, deck:deck, still:reducedMotion}
        if (previewTime >= 0) frame.previewTime = previewTime
        renderer.write(JSON.stringify(frame) + "\n")
    }
    onPhaseChanged: {
        if (phase !== "idle") cue = ""
        refresh()
    }
    onReducedMotionChanged: refresh()
    onDeckChanged: refresh()
    onShowingChanged: {
        dirty = true
        if (!showing) {
            cue = ""
            connected = false
            pending = false
            haveFrame = false
            picture.source = ""
        }
    }
    // Don't flash the fallback while the very first shader is compiling.
    Timer { id: boot; interval: 3400; running: slot.showing && !slot.haveFrame }
    contentItem.visible: !luminous && !boot.running
    Rectangle {
        anchors.centerIn: parent
        visible: boot.running
        width: 4; height: 4; radius: 2
        color: Theme.accent
    }
    Image {
        id: picture
        anchors.centerIn: parent
        width: slot.width * 324 / 280
        height: slot.height * 88 / 56
        cache: false
        // Do not make the GUI thread wait on a readback or an image
        // decode. Keep one request in flight, including the image load.
        asynchronous: true
        retainWhileLoading: true
        onStatusChanged: {
            if (status === Image.Ready || status === Image.Error) {
                slot.haveFrame = status === Image.Ready
                slot.pending = false
                if (slot.dirty) slot.request()
            }
        }
        visible: slot.luminous
    }
    FrameAnimation {
        running: slot.showing && slot.connected && !slot.reducedMotion && slot.previewTime !== 0
        onTriggered: if (Date.now() >= slot.nextAt) slot.request()
    }
    Process {
        id: renderer
        command: [(Quickshell.env("HYPRBRO_LIB") ||
                   Quickshell.env("HOME") + "/.local/lib/hyprbro") + "/bigbro/crystal"]
        stdinEnabled: true
        running: slot.showing
        stdout: SplitParser {
            onRead: line => {
                if (!slot.showing) return
                if (line === "ready") {
                    slot.connected = true
                    slot.request()
                    return
                }
                const reply = line.split(" ")
                if (reply.length !== 2) return
                picture.source = "file://" + reply[1]
                if (reply[0] !== "frame") {
                    slot.fastUntil = Date.now() + (reply[0] === "full" ? 8000 : 1500)
                    slot.cue = reply[0]
                }
                if (slot.dirty) slot.request()
            }
        }
        onExited: {
            slot.connected = false
            slot.pending = false
            slot.haveFrame = false
            picture.source = ""
        }
    }
    Process {
        command: ["python3", "-IB", Quickshell.env("HYPRBRO_ROOT") + "/bigbro/crystal/cue.py", slot.cue]
        running: !slot.silent && slot.showing && slot.cue !== "" && !slot.reducedMotion
                 && !Quickshell.env("HYPRBRO_TEST_JAIL") && Quickshell.env("HYPRBRO_NO_LIVE") !== "1"
    }
}
