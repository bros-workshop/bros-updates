import QtQuick
import Quickshell.Services.Pipewire
import qs

// Loaded only for an explicit test. The backend gets one outcome, never levels.
Item {
    id: meter
    property var probe: null
    property bool running: false
    property bool finished: false
    property int seconds: 0
    property real highest: 0
    signal done(string token, string outcome)

    readonly property var input: Pipewire.defaultAudioSource
    readonly property bool presented: visible && Window.active && width > 0 && height > 0
    readonly property bool matches: !!probe && !!input && input.ready && !input.isStream && !input.isSink
        && input.id === probe.node && input.name === probe.name
        && Number(input.properties["object.serial"]) === probe.serial
        && !!input.audio && !input.audio.muted
    readonly property real fraction: scaleFor(monitor.peak)
    readonly property int segments: 36

    function scaleFor(amplitude) {
        // The bottom of the scale is -60 dBFS. Use the full width for hard clipping.
        return amplitude > 0 ? Math.max(0, Math.min(1, 1 + Math.log10(amplitude) / 3)) : 0
    }
    function start(spec) {
        probe = spec
        seconds = spec.seconds
        setup.start()
        Qt.callLater(tryStart)
    }
    function tryStart() {
        if (!probe || running || finished || !matches || !presented) return
        setup.stop()
        deadline.interval = probe.seconds * 1000
        deadline.start()
        // Pin the node we verified. A new default must never inherit this test.
        monitor.node = input
        running = true
        monitor.enabled = true
    }
    function end(result) {
        if (finished || !probe) return
        finished = true
        running = false
        monitor.enabled = false
        monitor.node = null
        setup.stop()
        deadline.stop()
        done(probe.token, result)
    }
    onMatchesChanged: {
        if (running && !matches) {
            const changed = !input || input.id !== probe.node || input.name !== probe.name
                || (input.ready && Number(input.properties["object.serial"]) !== probe.serial)
            end(changed ? "changed" : "unavailable")
        } else if (matches) Qt.callLater(tryStart)
    }
    onPresentedChanged: {
        if (running && !presented) end("stopped")
        else if (presented) Qt.callLater(tryStart)
    }

    PwObjectTracker { objects: meter.input && !meter.finished ? [meter.input] : [] }
    PwNodePeakMonitor {
        id: monitor
        enabled: false
        onPeakChanged: if (meter.running) meter.highest = Math.max(meter.highest, monitor.peak)
    }
    Timer {
        id: setup
        interval: 2000
        onTriggered: meter.end("unavailable")
    }
    Timer {
        running: meter.running && !monitor.channels.length
        interval: 2000
        onTriggered: meter.end("unavailable")
    }
    Timer {
        id: deadline
        onTriggered: meter.end(!monitor.channels.length ? "unavailable" : meter.highest >= 0.99 ? "hot"
                              : meter.highest > 0.001 ? "signal" : "quiet")
    }
    Timer {
        running: meter.running
        interval: 1000
        repeat: true
        onTriggered: meter.seconds = Math.max(0, meter.seconds - 1)
    }

    Ink {
        text: Theme.w.micLevel || ""
        color: Theme.bright
        font.pixelSize: 15; font.weight: Font.DemiBold
        height: 21
    }
    Ink {
        anchors.right: parent.right
        text: meter.running ? (Theme.w.micLeft || "").arg(meter.seconds) : Theme.w.micStarting || ""
        font.pixelSize: 14; height: 21
        numeric: true
    }
    Row {
        id: levelBar
        y: 31; width: parent.width; height: 24; spacing: 3
        Accessible.role: Accessible.ProgressBar
        Accessible.name: Theme.w.micLevel || ""
        Accessible.description: Math.round(meter.fraction * 100) + "%"
        Repeater {
            model: meter.segments
            Rectangle {
                required property int index
                readonly property real mark: (index + 1) / meter.segments
                width: (levelBar.width - levelBar.spacing * (meter.segments - 1)) / meter.segments
                height: levelBar.height; radius: 2
                color: index >= meter.fraction * meter.segments ? Theme.alpha(Theme.ink, 0.12)
                    : mark > 0.94 ? Theme.amber : index % 3 === 2 ? Theme.bright : Theme.accent
                Rectangle {
                    visible: meter.highest > 0 && index === Math.ceil(meter.scaleFor(meter.highest) * meter.segments) - 1
                    y: -5; width: parent.width; height: 2; radius: 1
                    color: Theme.ink
                }
            }
        }
    }
    Ink {
        y: 61; height: 18
        text: Theme.w.micQuiet || ""
        color: Theme.secondary; font.pixelSize: 13
    }
    Ink {
        y: 61; height: 18
        anchors.right: parent.right
        text: Theme.w.micHigh || ""
        color: Theme.secondary; font.pixelSize: 13
    }
}
