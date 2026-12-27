import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs

// Pipe Up: one dialog per process. The caller (pipeup/lib/pipeup.py) listens on a private socket, starts this
// shell with the socket's path in PIPEUP_SOCKET, sends one request line (JSON) and reads one answer line back:
//   {"answer": "accept", "value": "..."}   {"answer": "cancel"}   {"answer": "error", "message": "..."}
// A "wait" card stays open: the caller sends more lines ({"title", "prompt", "progress", "detail", "accept"}) and its button
// answers {"answer": "accept"} without closing.
// Nothing in this file prints, logs or stores what a person types. If the caller goes away, the dialog goes too.
ShellRoot {
    id: app
    property var req: null
    property bool answered: false
    readonly property string kind: req ? req.kind : ""

    function send(answer) {
        if (answered) return
        answered = true
        sock.write(JSON.stringify(answer) + "\n")
        sock.flush()
    }
    function accept(value) { send({ answer: "accept", value: value }); leave() }
    function press() { sock.write(JSON.stringify({ answer: "accept" }) + "\n"); sock.flush() }
    function cancel() { send({ answer: "cancel" }); leave() }
    function fail(message) { send({ answer: "error", message: message }); Qt.quit() }
    function giveUp(ticket) { if (ticket) ticket.leave(); else cancel() }
    function leave() { if (loader.item) loader.item.leaving = true; bye.start() }

    function receive(line) {
        if (req !== null) {
            if (kind !== "wait") return
            try { req = Object.assign({}, req, JSON.parse(line)) } catch (e) { return }
            return
        }
        let r = null
        try { r = JSON.parse(line) } catch (e) { r = null }
        if (!r || r.version !== 1 || ["line", "secret", "pick", "text", "ticket", "wait", "deck"].indexOf(r.kind) < 0) {
            fail("The dialog request could not be read.")
            return
        }
        if (r.palette) Theme.pal = Object.assign({}, Theme.pal, r.palette)
        Theme.face = r.font || "Inter"
        Theme.root = r.root || ""
        Theme.calm = !!r.calm
        req = r
    }

    Socket {
        id: sock
        path: Quickshell.env("PIPEUP_SOCKET") || ""
        connected: path !== ""
        parser: SplitParser { onRead: data => app.receive(data) }
        onConnectionStateChanged: if (!connected && app.req !== null) { if (app.kind === "wait") app.leave(); else Qt.quit() }   // the caller is done, or gone
        onError: Qt.quit()
    }
    Timer {      // started without a caller (someone ran qs -p on this directory): nothing to show
        interval: 1; running: sock.path === ""; onTriggered: Qt.quit()
    }
    Timer { id: bye; interval: Theme.calm ? 100 : 170; onTriggered: Qt.quit() }

    LazyLoader {
        id: loader
        active: app.req !== null
        component: PanelWindow {
            id: win
            property bool leaving: false
            readonly property var r: app.req
            readonly property bool viewer: app.kind === "text"
            readonly property bool ticket: app.kind === "ticket"
            readonly property bool waiting: app.kind === "wait"
            readonly property bool choosingFolder: ticketLoader.item ? ticketLoader.item.choosingFolder : false
            readonly property real sw: screen ? screen.width : 1280
            readonly property real sh: screen ? screen.height : 720
            readonly property real margin: 56          // room for the halo around the card
            WlrLayershell.namespace: "bro-pipeup"
            WlrLayershell.layer: viewer || waiting ? WlrLayer.Top : WlrLayer.Overlay
            WlrLayershell.keyboardFocus: choosingFolder ? WlrKeyboardFocus.None
                : waiting && !win.r.accept ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.Exclusive
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            implicitWidth: card.width + 2 * margin
            implicitHeight: card.height + 2 * margin
            mask: Region { item: win.choosingFolder ? passThrough : card }
            Item { id: passThrough }
            onClosed: if (!leaving) app.giveUp(ticketLoader.item)      // the compositor took the card away: that is a cancel

            FocusScope {
                id: keys
                anchors.fill: parent
                focus: true
                Keys.onEscapePressed: {
                    if (win.viewer) app.accept("")
                    else if (!win.waiting || win.r.cancel) app.giveUp(ticketLoader.item)      // a wait can be one that can't stop
                }
                Keys.onReturnPressed: if (win.viewer) app.accept(""); else if (prompt.item) prompt.item.submit()
                Keys.onEnterPressed: if (win.viewer) app.accept(""); else if (prompt.item) prompt.item.submit()

                Card {
                    id: card
                    x: win.margin; y: win.margin
                    width: win.ticket ? Math.min(880, win.sw - 80) : win.viewer ? Math.min(880, win.sw - 2 * win.margin) : Math.min(600, win.sw - 2 * win.margin)
                    height: win.ticket ? Math.min(win.r.page === "compose" ? 625 : 730, win.sh - 100) : win.viewer ? Math.min(680, win.sh - 2 * win.margin)
                                       : card.bodyItem.y + (prompt.item ? prompt.item.implicitHeight : 0) + Theme.pad - 4
                    source: win.r.source || ""
                    title: win.r.title || ""
                    meta: win.viewer && viewer.item ? viewer.item.meta : ""
                    transformOrigin: Item.Center
                    opacity: win.leaving || win.choosingFolder ? 0 : 1
                    scale: win.leaving ? 0.97 : 1
                    Behavior on opacity { NumberAnimation { duration: Theme.fade; easing.type: Easing.OutCubic } }
                    Behavior on scale { NumberAnimation { duration: Theme.fade; easing.type: Easing.OutCubic } }

                    Loader {
                        id: prompt
                        active: !win.viewer && !win.ticket
                        width: parent.width
                        focus: active
                        sourceComponent: app.kind === "deck" ? deckBody : win.waiting ? waitBody : app.kind === "pick" ? picker : promptBody
                    }
                    Component {
                        id: deckBody
                        DeckReview {
                            request: win.r
                            room: win.sh - 2 * win.margin - card.bodyItem.y - Theme.pad
                            onAccepted: value => app.accept(value)
                            onCanceled: app.cancel()
                        }
                    }
                    Component {
                        id: promptBody
                        Prompt { request: win.r; onAccepted: value => app.accept(value); onCanceled: app.cancel() }
                    }
                    Component {
                        id: picker
                        Picker { request: win.r; onAccepted: value => app.accept(value) }
                    }
                    Component {
                        id: waitBody
                        Wait { request: win.r; onAccepted: app.press(); onCanceled: app.cancel() }
                    }
                    Loader {
                        id: ticketLoader
                        active: win.ticket
                        anchors.fill: parent
                        focus: active
                        sourceComponent: Ticket { request: win.r; onAction: value => app.accept(JSON.stringify(value)); onCanceled: app.cancel() }
                    }
                    Loader {
                        id: viewer
                        active: win.viewer
                        anchors.fill: parent
                        focus: win.viewer
                        sourceComponent: Reader { request: win.r; onClosed: app.accept("") }
                    }
                }
                // the entrance: the card springs up from slightly small while its edge and beam warm up
                SpringAnimation {
                    target: card; property: "scale"; from: Theme.calm ? 1 : 0.92; to: 1
                    spring: Theme.spring; damping: Theme.damping; epsilon: 0.002
                    running: true
                }
                NumberAnimation {
                    target: card; property: "warm"; from: Theme.calm ? 1 : 0; to: 1
                    duration: Theme.calm ? 1 : 620; easing.type: Easing.OutCubic
                    running: true
                }
            }
        }
    }
}
