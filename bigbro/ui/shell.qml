import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import qs

ShellRoot {
    id: app
    property bool expanded: false
    property bool closing: false
    property bool ready: false
    property bool waiting: false
    property bool thinking: false
    property bool sampling: false
    property bool applying: false
    property bool focusTransfer: false
    property bool listPaused: false
    property bool failed: false
    property var view: ({})
    property var frame: ({})
    property var points: []
    property var jobs: ({})
    property bool checkingJobs: false
    readonly property bool reviewing: !!view.review
    readonly property bool stale: !fresh.running || failed

    property int talkTurn: 0
    property bool listening: false
    property bool handsfree: false
    property bool awaitingFrame: false
    property bool requestingMic: false
    property bool decoding: false
    property bool speaking: false
    property string transcript: ""
    property string talkError: ""
    property string draftToken: ""
    property var pendingFinal: null
    property bool narrated: false
    property bool speakReceipt: false
    property string firstFolder: ""
    property bool spokeStorage: false
    // Woken by voice, and nobody has reached for a key since. The answer is read from across the room.
    property bool couch: false
    property string request: ""
    readonly property bool couchCard: couch && !failed && !view.storage && !view.listing && !view.meter && !view.testing
        && !view.picking && !view.checklist?.length && !view.shotImage && !view.jobId && !view.jobList
    readonly property bool resting: couchCard && expanded && !closing && !waiting && !requestingMic && !listening
        && !decoding && !speaking && !reviewing && !applying && !view.scan
    // A controller answers the card on screen. The worker reads it only after this asks, and only for this card.
    property var held: ({})
    property bool padGone: false
    readonly property var hands: padGone ? null : view.hands || null
    property int picked: 0
    readonly property var picks: view.review ? [] : (view.choices || []).filter(c => !c.inline && !c.footer && c.icon !== "undo").slice(0, 3)
    function offerHands() {
        held = {}
        picked = 0
        padGone = false
        if (view.hands && expanded && !closing && !waiting && !dashboard.typing && (view.review || couchCard && picks.length > 1))
            worker.write(JSON.stringify({type: "hands", card: view.review || "picks"}) + "\n")
    }
    function padAnswered(told) {
        if (told.gone) { held = {}; padGone = true }
        if (closing || waiting || !expanded || dashboard.typing) return
        if (told.hold !== undefined) held = told
        else if (told.move && picks.length) picked = Math.max(0, Math.min(picks.length - 1, picked + told.move))
        else if (told.done && told.card === (view.review || "picks")) {
            if (told.done === "no") send({type: "home"})
            else if (view.review) send({type: "approve", review: view.review, pad: told.style})
            else send({type: "choose", id: picks[picked].id})
        }
    }
    onRestingChanged: resting ? rest.restart() : rest.stop()
    function tellAudio(event) {
        if (audio.running) audio.write(JSON.stringify(event) + "\n")
    }
    function quiet() {
        tellAudio({stop: true})
        resetAudio()
    }
    function resetAudio() {
        speaking = listening = decoding = narrated = false
        awaitingFrame = requestingMic = false
        pendingFinal = null
        speakReceipt = false
        talkTurn = 0
        transcript = draftToken = talkError = ""
    }
    function heard(event) {
        if (closing) return
        if (event.close) { dismiss(); return }
        if (event.interrupt) { resetAudio(); interrupt(); return }
        if (event.error) { resetAudio(); talkError = event.error; return }
        if (event.kit) {        // he can't hear yet: the card with the speech kit, once the window can take it
            resetAudio()
            if (!expanded) expand()
            if (waiting) pendingFinal = event
            else send({type: "choose", id: "speech-kit"})
            return
        }
        if (event.idle) { speaking = requestingMic = listening = decoding = awaitingFrame = false; return }
        if (event.listening === talkTurn) {
            requestingMic = false
            listening = true
            return
        }
        if (event.speaking) { speaking = true; return }
        if (event.arm) {
            resetAudio()
            interrupt()
            if (!expanded) expand()
            if (failed || applying || view.meter || focusTransfer || (event.wake && dashboard.typing)) {
                quiet()
                talkError = "Microphone off. Finish the current task first."
                return
            }
            interruptList()
            talkTurn = event.arm
            handsfree = !!event.handsfree
            if (!!event.wake !== couch) request = ""
            couch = !!event.wake
            requestingMic = true
            draftToken = !event.handsfree && view.t3Draft ? view.review : ""
            awaitingFrame = true
        } else if (event.processing) {
            listening = false
            decoding = true
        } else if (event.partial !== undefined && listening) transcript = event.partial
        else if (event.final && event.turn === talkTurn) {
            listening = decoding = false
            transcript = ""
            if (failed) { quiet(); return }
            if (waiting) {
                pendingFinal = event
                decoding = true
                return
            }
            narrated = true
            spokeStorage = false
            request = event.final
            send({type: "dictate", text: event.final, review: draftToken, firstFolder: firstFolder,
                  clipped: !!event.clipped, follow: !!event.follow})
        }
    }
    Connections {
        target: dashboard.Window.window
        function onFrameSwapped() {
            if (app.awaitingFrame && app.requestingMic && !app.closing && panel.visible && dashboard.opacity === 1) {
                app.awaitingFrame = false
                app.tellAudio({start: app.talkTurn})
            }
        }
        function onVisibleChanged() {
            if (!dashboard.Window.window.visible && (app.listening || app.requestingMic)) app.quiet()
        }
    }
    Process {
        id: audio
        command: ["python3", "-IB", Quickshell.env("HYPRBRO_ROOT") + "/bigbro/talk.py"]
        stdinEnabled: true
        running: app.ready && !app.closing
        stdout: SplitParser { onRead: line => app.heard(JSON.parse(line)) }
        onExited: app.resetAudio()
    }

    function listEvent(type) {
        return { type: type, list: view.listing.id, generation: view.listing.generation }
    }
    function interruptList() {
        if (!view.listing || listPaused || waiting || closing || failed) return
        listPaused = true
        nextItem.stop()
        worker.write(JSON.stringify(listEvent("list-interrupt")) + "\n")
    }
    function startItem() {
        if (!view.listing?.playing || listPaused || closing || waiting || !expanded) return
        worker.write(JSON.stringify(listEvent("list-started")) + "\n")
        nextItem.interval = view.listing.milliseconds
        nextItem.restart()
    }
    function beginTest() {
        if (!view.testing || closing || waiting || !expanded) return
        worker.write(JSON.stringify({type: "controller-started", token: view.testing}) + "\n")
    }
    property real voiceLevel: 0
    property string meterToken: ""
    function finishMeter(token, outcome) {
        if (meterToken === token && view.meter?.token === token && expanded && !closing && !waiting)
            send({type: "microphone-finished", token: token, outcome: outcome})
    }
    function voice(event) {
        if ((view.meter || requestingMic || listening || decoding || narrated || speaking) && !event.stop) return
        if (speaker.running) speaker.write(JSON.stringify(event) + "\n")
    }
    function interrupt() {
        voice({stop: true})
        voiceLevel = 0
    }
    Process {
        id: speaker
        command: ["python3", "-IB", Quickshell.env("HYPRBRO_ROOT") + "/bigbro/speaker.py"]
        stdinEnabled: true
        stdout: SplitParser { onRead: line => app.voiceLevel = Number(line) }
        onExited: app.voiceLevel = 0
    }
    function jobEvent(fields) {
        if (!ready || closing || failed || !worker.running) return
        checkingJobs = true
        const focus = view.jobList ? "list" : view.jobId || ""
        worker.write(JSON.stringify(Object.assign({type: "jobs", job: focus}, fields)) + "\n")
    }
    function send(event) {
        if (!ready || closing || failed || waiting) return
        if (event.type !== "sample" && event.type !== "scan") {
            if (event.type !== "dictate" && event.type !== "open") {
                if (narrated && (event.type === "approve" && view.t3Draft ||
                                 event.type === "choose" && (view.t3Reply || view.t3Choice))) {
                    tellAudio({stopSpeech: true})
                } else {
                    quiet()
                    speakReceipt = event.type === "approve" && !!view.voiceReview
                }
            }
            meterToken = ""
            interruptList()
        }
        if (event.type === "approve" || event.type === "list-pick") applying = true
        if (event.type === "sample") sampling = true
        else if (event.type !== "scan") {
            advance.stop()
            if (event.type !== "fold") waiting = true
        }
        if (event.type === "ask" || event.type === "command") couch = false
        if (event.type === "ask") voice({begin: event.text})
        else if (event.type === "choose" && event.id === "folders") voice({begin: ""})
        else if (event.type !== "sample" && event.type !== "scan") interrupt()
        worker.write(JSON.stringify(event) + "\n")
    }
    function receive(reply) {
        if (reply.quiet) { waiting = false; quiet(); return }
        if (reply.settings) {
            Theme.setup = reply.settings
            ready = true
            expand()
            return
        }
        if (reply.thinking) { thinking = reply.thinking === "start"; return }
        if (reply.focusTransfer) { focusTransfer = true; return }
        if (reply.pad) { reply.pad.forEach(padAnswered); return }
        if (reply.jobs) {
            checkingJobs = false
            if (!expanded) {
                jobs = {items: reply.jobs.items, poll: reply.jobs.poll}
                return
            }
            const previous = jobs.news?.id
            jobs = reply.jobs
            if (expanded && jobs.news?.speak && previous !== jobs.news.id)
                Qt.callLater(() => voice({job: jobs.news?.state}))
        }
        if (!expanded) return
        if (reply.checklist) {
            if (waiting && !closing) {
                applying = true
                view = reply.checklist
            }
            return
        }
        if (reply.step !== undefined && (waiting || listPaused || reply.step !== view.listing?.generation
                || reply.view.listing.id !== view.listing?.id)) return
        if (reply.progress && waiting) return
        if (reply.frame) {
            frame = reply.frame
            const floor = frame.at - 60
            points = points.filter(p => p.at >= floor).concat([{
                id: frame.id, at: frame.at, stamp: frame.stamp, cpu: frame.cpu,
                gpu: frame.gpu.busy, name: frame.gpu.name
            }])
            sampling = false
            fresh.restart()
        }
        if (reply.facts) voice({facts: reply.facts})
        if (reply.view) {
            if (reply.jobs && reply.progress) {
                if (view.jobId || view.jobList) view = reply.view
                return
            }
            // A backup also advances by scanning, but it isn't a check of the disk.
            const measuring = reply.view.scan && reply.view.ability !== "backup.run"
            if (!reply.facts && !measuring) interrupt()
            else if (!reply.facts && !reply.progress) voice({facts: ["turn-over", "check:disk"]})
            if (reply.voice !== undefined) speaker.running = reply.voice
            waiting = false
            applying = false
            if (!reply.view.handoff) focusTransfer = false
            if (closing) { Qt.quit(); return }
            if (reply.appearance) Theme.setup = reply.appearance
            nextItem.stop()
            listPaused = false
            view = reply.view
            // Speak once as soon as a folder can be picked. Later updates
            // (including the final count) belong to the same answer.
            const readyToSpeak = view.storage ? !spokeStorage && (!view.scan ||
                view.storage.rows.some(row => row.id.startsWith("dir-"))) : !reply.progress && !view.scan
            if (speakReceipt && !reply.progress) {
                speakReceipt = false
                tellAudio({receipt: {title: view.title, spoken: view.spoken}})
            } else if (narrated && readyToSpeak && reply.step === undefined) {
                if (view.storage) spokeStorage = true
                tellAudio({turn: talkTurn, answer: {title: view.title, spoken: view.spoken,
                           purpose: view.purpose, t3Draft: view.t3Draft, t3Reply: view.t3Reply, t3Follow: view.t3Follow, last: view.last}})
            }
            if (view.meter) {
                if (dashboard.typing) send({type: "microphone-finished", token: view.meter.token, outcome: "stopped"})
                else meterToken = view.meter.token
            }
            if (view.testing) Qt.callLater(app.beginTest)
            if (view.listing?.playing) Qt.callLater(app.startItem)
            if (view.handoff) { app.dismiss(); return }
            if (view.scan && !closing) {
                // A small folder or a restored count can be ready on the first check.
                // Keep the slower cadence for ongoing counts and the Home survey.
                const firstCount = view.disks?.count && !reply.progress
                advance.interval = view.storage && !firstCount ? 140 : 52
                advance.restart()
            }
            if (view.review) expiry.restart()
            else expiry.stop()
            Qt.callLater(app.offerHands)
            if (pendingFinal) {
                const next = pendingFinal
                pendingFinal = null
                heard(next)
            } else if (!reply.progress && reply.step === undefined) Qt.callLater(dashboard.focusReply)
        }
    }
    function expand() {
        if (closing || expanded) return
        points = []
        frame = {}
        expanded = true
        lens.reveal = 1
        send({type: "open"})
        dashboard.focusField()
    }
    function fold() {
        if (waiting) return
        send({type: "fold"})
        expanded = false
        sampling = false
        lens.reveal = 0
        view = {}
        points = []
        frame = {}
        couch = false
        dashboard.clear()
        jobs = {items: jobs.items, poll: jobs.poll}
        handle.forceActiveFocus()
    }
    function dismiss() {
        quiet()
        interrupt()
        if (!waiting) send({type: "fold"})
        closing = true
        nextItem.stop()
        lens.reveal = 0
        // Hide immediately. A direct request can be saving or checking a change, too.
        if (waiting) return
        if (Theme.calm || !expanded) Qt.quit()
        else quitSoon.start()
    }
    Timer {
        id: nextItem
        onTriggered: if (app.view.listing?.playing && !app.listPaused && !app.waiting && app.expanded)
            worker.write(JSON.stringify(app.listEvent("list-step")) + "\n")
    }
    Timer {
        id: advance
        onTriggered: if (app.expanded && app.view.scan) app.send({type: "scan"})
    }
    Timer {
        id: expiry
        interval: 45000
        onTriggered: if (app.reviewing && !app.waiting) app.send({type: "expire"})
    }
    Timer {
        interval: 1000
        running: app.expanded && !!app.view.deadline
        repeat: true
        onTriggered: if (Date.now() / 1000 >= app.view.deadline)
            app.send({type: "choose", id: app.view.deadlineAction || "sound"})
    }
    Timer { id: quitSoon; interval: 160; onTriggered: Qt.quit() }
    // The conversation has gone quiet and no card waits. Nobody should have to get up to close it.
    Timer { id: rest; interval: app.view.closes ? 900 : 12000; onTriggered: app.dismiss() }
    Timer { id: fresh; interval: 2600 }
    FileView {
        path: app.expanded && !app.closing ? Theme.setup.powerState || "" : ""
        watchChanges: true
        printErrors: false
        onFileChanged: {
            if (app.expanded && app.ready && !app.closing && worker.running)
                worker.write(JSON.stringify({type: "power-changed"}) + "\n")
        }
    }
    Timer {
        interval: 700
        repeat: true
        running: !!app.jobs.poll && !app.closing && !app.failed
        onTriggered: if (!app.waiting && !app.checkingJobs) app.jobEvent({})
    }
    Timer {
        interval: 1000
        repeat: true
        running: app.expanded && !app.closing && !app.failed
        onTriggered: if (!app.sampling) app.send({type: "sample"})
    }
    Process {
        id: worker
        command: ["python3", "-ISB", Quickshell.env("HYPRBRO_ROOT") + "/core/lib/run.py", Quickshell.env("HYPRBRO_ROOT") + "/bigbro/session.py"]
        stdinEnabled: true
        running: true
        stdout: SplitParser { onRead: line => app.receive(JSON.parse(line)) }
        onExited: {
            if (app.closing) { Qt.quit(); return }
            if (!app.closing) {
                app.interrupt()
                app.quiet()
                app.failed = true
                app.focusTransfer = false
                app.waiting = false
                if (!app.ready) Qt.quit()
            }
        }
    }
    PanelWindow {
        id: panel
        screen: {
            const active = Hyprland.focusedMonitor
            return Quickshell.screens.find(s => active && s.name === active.name) || Quickshell.screens[0]
        }
        visible: app.ready && !(app.waiting && app.closing)
        color: "transparent"
        anchors.top: true
        margins.top: 10
        exclusionMode: ExclusionMode.Normal
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-bigbro"
        WlrLayershell.keyboardFocus: app.focusTransfer ? WlrKeyboardFocus.None : WlrKeyboardFocus.Exclusive
        implicitWidth: Math.min(1152, Math.round((screen?.width ?? 1280) * 0.84))
        implicitHeight: Math.min(779, (screen?.height ?? 720) - 53)
        mask: Region {
            item: lens.casing
            Region { item: handle }
        }
        Shortcut { sequences: ["Escape", "Meta+Escape"]; onActivated: app.dismiss() }
        CrystalLens {
            id: lens
            anchors.horizontalCenter: parent.horizontalCenter
            y: 16
            openWidth: panel.width - 8
            openHeight: panel.height - 21
            luminous: handle.luminous
            closing: app.closing
            Dashboard {
                id: dashboard
                y: lens.casing.y
                session: app
                anchors.horizontalCenter: parent.horizontalCenter
                width: (panel.width - 8) / scale
                height: (panel.height - 41) / scale
                scale: Math.min(1, (panel.width - 8) / 894, (panel.height - 41) / 554)
                transformOrigin: Item.Top
                opacity: lens.contentOpacity
                visible: opacity > 0
                enabled: app.expanded && !app.closing
            }
            CrystalSlot {
                id: handle
                visible: !app.closing
                anchors.horizontalCenter: parent.horizontalCenter
                width: 280
                height: 56
                presented: panel.visible && !app.closing && !!panel.screen
                folded: !app.expanded
                phase: app.listening ? "listening" : app.speaking ? "speaking" : app.decoding ? "thinking" : app.failed ? "failed" : app.applying ? "acting" : app.thinking || (app.waiting && app.view.kind) ? "thinking"
                       : app.reviewing ? "approval" : (app.view.phase === "checking" ? "thinking" : app.view.phase || "idle")
                soundLevel: app.voiceLevel
                checkCount: app.view.checks || 0
                deck: Theme.pal
                reducedMotion: Theme.calm
                onClicked: app.expanded ? app.fold() : app.expand()
            }
            Row {
                visible: handle.visible && !!app.jobs.items?.length
                anchors.horizontalCenter: handle.horizontalCenter
                y: handle.height - 10
                spacing: 4
                Repeater {
                    model: Math.min(4, app.jobs.items?.length || 0)
                    Rectangle {
                        width: 14; height: 3; radius: 1.5
                        color: Theme.bright
                        border.color: Theme.alpha(Theme.ink, .45)
                    }
                }
            }
        }
    }
}
