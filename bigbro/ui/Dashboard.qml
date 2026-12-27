import QtQuick
import QtQuick.Controls
import qs

Item {
    id: dash
    required property var session
    readonly property int edge: width < 950 ? 26 : 34
    readonly property int footer: height < 605 ? 80 : 92
    readonly property int jobSpace: strip.visible ? 48 : 0
    readonly property int heading: 66
    readonly property bool home: session.view.kind === "home"
    readonly property bool typing: input.text.length > 0
    readonly property real split: Math.round(width * 0.565)
    function clear() { input.clear() }
    function focusField() { input.forceActiveFocus() }
    function focusReply() {
        if (session.view.disks?.count?.notice) {
            if (session.view.disks.count.stale) diskPage.item.focusRefresh()
            return
        }
        if (session.view.picking && !input.text && detail.resumePick()) return
        if (session.reviewing && !input.text) (session.couchCard ? couch : detail).focusApproval()
        else if (!session.closing) focusField()
    }
    // Exclusive layer focus can deliver the chord here instead of to Hyprland.
    property bool localHold: false
    Timer {
        id: holdDelay
        interval: 300
        onTriggered: if (dash.localHold && dash.enabled) dash.session.tellAudio({hold: true})
    }
    Keys.onReleased: event => {
        if (event.key !== Qt.Key_B || !localHold || event.isAutoRepeat) return
        event.accepted = true
        localHold = false
        const tap = holdDelay.running
        holdDelay.stop()
        session.tellAudio(tap ? {listen: true} : {release: true})
    }
    onEnabledChanged: if (!enabled && localHold) {
        localHold = false
        holdDelay.stop()
        session.quiet()
    }
    Keys.onPressed: event => {
        if (event.key === Qt.Key_B && event.modifiers === Qt.MetaModifier) {
            event.accepted = true
            if (!event.isAutoRepeat && !localHold) {
                localHold = true
                session.quiet()
                holdDelay.restart()
            }
            return
        }
        // Enter belongs to a focused review only until the first character of a new request.
        // A button otherwise discards every letter and treats the final Return as approval.
        if (!session.reviewing || input.activeFocus || input.readOnly) return
        const paste = event.matches(StandardKey.Paste)
        if (!paste && (!event.text || /[\x00-\x1f\x7f]/.test(event.text)
                || event.modifiers & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier))) return
        event.accepted = true
        focusField()
        session.interrupt()
        session.send({type: "defer"})
        if (paste) input.paste()
        else input.insert(input.cursorPosition, event.text)
    }
    function submit() {
        const text = input.text.trim()
        if (session.waiting || session.failed) return
        if (!text) {
            if (session.view.listing) session.send(session.listEvent("list-pick"))
            return
        }
        input.clear()
        session.send({type: "ask", text: text})
    }
    Ink {
        id: name
        x: dash.edge
        height: dash.heading
        text: Theme.w.name || ""
        font.pixelSize: 26
        font.weight: Font.Bold
        font.letterSpacing: -0.8
    }
    Row {
        x: name.x + name.width + 19
        height: dash.heading
        spacing: 7
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 7; height: 7; radius: 4
            color: dash.session.stale ? Theme.amber : Theme.good
        }
        Ink {
            text: ((dash.session.stale ? Theme.w.paused : Theme.w.live) || "").toUpperCase()
            height: parent.height
            small: true
        }
    }
    Action {
        id: close
        anchors.right: parent.right; anchors.rightMargin: dash.edge - 9
        y: 14
        quiet: true
        glyph: "close"
        text: Theme.w.esc || ""
        tint: Theme.secondary
        Accessible.name: Theme.w.close || ""
        onTriggered: dash.session.dismiss()
    }
    Rectangle {
        x: dash.edge; width: parent.width - 2*x; y: dash.heading; height: 1
        color: Theme.hairline
    }
    Loader {
        id: diskPage
        x: dash.edge
        y: content.y
        width: parent.width - 2*x
        height: content.height
        active: !!dash.session.view.disks
        sourceComponent: DiskMap {
            session: dash.session
            editing: dash.typing || input.inputMethodComposing
        }
    }
    Item {
        id: content
        y: dash.heading + 20
        width: parent.width
        height: parent.height - y - dash.footer - dash.jobSpace
        visible: !dash.session.couchCard && !dash.session.view.disks
        Rectangle { x: dash.split; height: parent.height; width: 1; color: Theme.hairline }
        Trace {
            id: plot
            x: dash.edge
            width: dash.split - 2*x
            height: Math.round(content.height * 0.47)
            session: dash.session
        }
        ProcessList {
            x: dash.edge
            width: plot.width; y: plot.height + 18
            height: content.height - y
            session: dash.session
        }
        Item {
            x: dash.split + dash.edge
            width: parent.width - x - dash.edge
            height: parent.height
            Overview {
                anchors.fill: parent
                visible: dash.home
                session: dash.session
            }
            Finding {
                id: detail
                anchors.fill: parent
                visible: !dash.home && !dash.session.view.listing
                session: dash.session
            }
            CategoryList {
                anchors.fill: parent
                visible: !!dash.session.view.listing
                session: dash.session
            }
        }
    }
    CouchCard {
        id: couch
        visible: dash.session.couchCard
        x: dash.edge
        y: content.y
        width: parent.width - 2*x
        height: content.height
        session: dash.session
    }
    JobStrip {
        id: strip
        session: dash.session
        x: dash.edge
        width: parent.width - 2*x
        y: content.y + content.height + 12
        height: 44
    }
    Rectangle {
        z: 5
        visible: (dash.session.requestingMic && dash.session.talkTurn > 0) || dash.session.listening || dash.session.decoding || !!dash.session.talkError
        anchors.fill: prompt
        color: Theme.glass
        border.color: Theme.amber
        radius: 16
        Row {
            anchors.fill: parent
            anchors.leftMargin: 58
            anchors.rightMargin: 16
            spacing: 14
            Ink {
                id: micLabel
                height: parent.height
                color: Theme.amber
                font.bold: true
                text: dash.session.listening ? "●  Mic on" : "Mic off"
            }
            Ink {
                width: parent.width - micLabel.width - 14
                height: parent.height
                elide: Text.ElideLeft
                text: dash.session.talkError || (dash.session.requestingMic ? "Starting microphone…" : "") || dash.session.transcript ||
                      (!dash.session.listening ? "Transcribing…" : dash.session.handsfree ?
                       "Listening… Pause to finish or tap to cancel." : "Listening… Release to finish. Esc cancels.")
            }
        }
        MouseArea { anchors.fill: parent; onClicked: dash.session.quiet() }
    }
    Action {
        id: microphone
        readonly property bool active: dash.session.requestingMic || dash.session.listening || dash.session.decoding
        enabled: !dash.session.failed && !dash.session.waiting && !dash.session.view.meter
        z: 6
        anchors.verticalCenter: prompt.verticalCenter
        x: prompt.x + 7
        width: 38
        contentItem: Ink {
            horizontalAlignment: Text.AlignHCenter
            font.family: "Symbols Nerd Font Mono"
            font.pixelSize: 21
            color: microphone.tint
            text: microphone.active ? Theme.glyph("close") : String.fromCodePoint(0xf036c)
        }
        tint: dash.session.listening ? Theme.amber : Theme.bright
        Accessible.name: active ? "Cancel recording" : "Ask by voice"
        onTriggered: {
            if (active) dash.session.quiet()
            else {
                dash.session.quiet()
                dash.session.requestingMic = true
                dash.session.tellAudio({listen: true})
            }
        }
    }
    Rectangle {
        id: prompt
        x: dash.edge - 4
        y: content.y + content.height + dash.jobSpace + 16
        width: parent.width - 2*x
        height: dash.footer - 37
        radius: 16
        color: Theme.alpha(Theme.ink, 0.045)
        border.color: input.activeFocus ? Theme.alpha(Theme.accent, 0.77) : Theme.hairline
        TextField {
            id: input
            x: 50
            width: settings.x - x - 9
            height: parent.height
            padding: 0
            maximumLength: 240
            selectByMouse: true
            font.pixelSize: 16; font.family: Theme.face
            color: Theme.ink
            selectedTextColor: Theme.base
            selectionColor: Theme.bright
            background: null
            placeholderTextColor: Theme.secondary
            placeholderText: (dash.session.failed ? Theme.w.unavailable : dash.session.waiting ? Theme.w.working : Theme.w.ask) || ""
            Accessible.name: Theme.w.ask || ""
            onPressed: dash.session.interruptList()
            onTextEdited: {
                dash.session.couch = false
                dash.session.quiet()
                dash.session.interrupt()
                dash.session.interruptList()
                if (dash.session.view.meter) dash.session.finishMeter(dash.session.view.meter.token, "stopped")
                if (dash.session.view.testing) dash.session.send({type: "choose", id: dash.session.view.choices[0].id})
                if (dash.session.reviewing) dash.session.send({type: "defer"})
            }
            readOnly: dash.session.listening || dash.session.decoding || dash.session.applying || (dash.session.waiting && !!dash.session.view.browsing)
            onAccepted: dash.submit()
        }
        Action {
            id: settings
            anchors.right: help.left
            anchors.rightMargin: 3
            anchors.verticalCenter: parent.verticalCenter
            height: 32
            quiet: true
            text: Theme.w.settings || ""
            glyph: "tune"
            onTriggered: dash.session.send({type: "choose", id: "settings"})
        }
        Action {
            id: help
            anchors.right: ask.left
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            height: 32
            quiet: true
            text: Theme.w.help || ""
            onTriggered: dash.session.send({type: "ask", text: text})
        }
        Action {
            id: ask
            anchors.right: parent.right; anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            height: parent.height - 14
            enabled: !!input.text.trim() && !dash.session.waiting && !dash.session.failed
            text: Theme.w.submit || ""
            glyph: "right"
            solid: true
            onTriggered: dash.submit()
        }
    }
}
