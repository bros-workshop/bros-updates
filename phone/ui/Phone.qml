import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// The one place for your phone: it's drawn on the left with the code on its screen, and what it sent lands on the right.
FocusScope {
    id: page
    required property var now
    property var clipboard: () => ""
    signal ask(var message)

    readonly property color edge: now.colors?.edge || "#5eeae8"
    readonly property color side: now.colors?.side || "#bc90ff"
    readonly property color dim: "#a9bcd2"
    readonly property bool calm: now.calm !== false
    readonly property bool narrow: width < 860
    readonly property int pad: narrow ? 18 : 28
    readonly property var phones: now.phones || []
    readonly property var here: phones.find(p => p.here) || null
    readonly property var arrivals: now.arrivals || []
    readonly property var words: now.words || []
    readonly property var offers: now.offers || []
    readonly property var coming: arrivals.filter(a => !a.path)
    readonly property real share: {
        const all = coming.reduce((n, a) => n + a.size, 0)
        return all ? coming.reduce((n, a) => n + a.have, 0) / all : 0
    }
    readonly property bool coded: (now.code || []).length > 0
    readonly property bool off: !!now.power && now.power !== "on"
    // What stands in the way, the first thing first.
    readonly property string block: off ? "off" : now.trouble ? "trouble" : !now.network && now.phones ? "network" : now.refused ? "open" : now.rest ? "rest" : now.door === "shut" || now.door === "later" ? "door" : ""
    readonly property bool resting: block === "rest" && now.rest === "quiet"
    readonly property bool empty: !arrivals.length && !words.length
    readonly property string wifi: now.network?.name || ""
    property bool another: false     // a second phone wants the code
    property bool dropping: false
    property bool slow: false
    property bool pairing: false     // the page about the phone's notices
    readonly property bool finding: pairing && !droid && !off     // just that long, new phones can find this PC
    onFindingChanged: ask({op: "iphone", on: finding})
    property string other: ""        // no phone here yet, and you say which kind it is
    readonly property bool droid: (here ? here.kind : other || (now.android?.state !== "off" && now.android && now.notices === "off" ? "android" : phones[0]?.kind)) === "android"
    readonly property string bell: (droid ? now.android?.state : now.notices) || "off"
    readonly property bool lost: pairing && droid && !here && bell === "off" && !now.android?.known    // the code is needed first
    readonly property string start: now.start || ""
    onStartChanged: if (start) { other = start; pairing = true }
    property bool first: true        // what was here before the window opened doesn't fly in
    onHereChanged: { if (here) { another = false; slow = false } }
    readonly property bool gone: !coded && !here && !block && now.door !== undefined    // the code's five minutes are over
    onCodedChanged: { slow = false; if (!coded) another = false }
    onNowChanged: if (first && now.phones) Qt.callLater(() => first = false)
    Timer { interval: 25000; running: page.coded && !page.here; onTriggered: page.slow = true }

    function lines(text) { return text.split("\n").map(l => l.trim()).filter(l => l) }
    function paste() {
        const text = clipboard()
        if (!text.trim()) return
        const files = lines(text).filter(l => l.startsWith("file://"))
        if (files.length && files.length === lines(text).length) ask({op: "offer", paths: files.map(path)})
        else ask({op: "offer-text", text: text})
    }
    function path(url) { return decodeURIComponent(String(url).replace(/^file:\/\/[^/]*/, "")) }
    Shortcut { sequences: [StandardKey.Paste]; onActivated: page.paste() }

    Prism { anchors.fill: parent; edge: page.edge; side: page.side; body: "#0b1524"; rays: .45; calm: page.calm; answer: page.here ? page.here.id : "" }

    DropArea {
        anchors.fill: parent
        onEntered: drag => { page.dropping = drag.hasUrls || drag.hasText; drag.accepted = page.dropping }
        onExited: page.dropping = false
        onDropped: drop => {
            page.dropping = false
            if (drop.hasUrls) page.ask({op: "offer", paths: drop.urls.filter(u => String(u).startsWith("file:")).map(page.path)})
            else if (drop.hasText) page.ask({op: "offer-text", text: drop.text})
            drop.accept(Qt.CopyAction)
        }
    }

    // ---- The phone ----
    Item {
        id: stand
        x: page.pad; y: page.pad
        width: page.narrow ? Math.min(268, page.width * .43) : Math.min(380, page.width * .33)
        height: page.height - 2 * page.pad
        Handset {
            id: handset
            anchors.horizontalCenter: parent.horizontalCenter
            y: (parent.height - height - below.height - 18) / 2
            height: Math.min(parent.height - below.height - 34, (parent.width - 22) / .488)
            kind: page.here?.kind || (page.pairing ? page.droid ? "android" : "iphone" : page.phones[0]?.kind) || "iphone"
            edge: page.edge; side: page.side
            lit: !!page.here || page.coded
            pull: page.dropping ? 1 : 0
            transform: Translate { id: nudge }
            SequentialAnimation {   // It gives a little each time one leaves.
                id: kick
                ParallelAnimation {
                    NumberAnimation { target: nudge; property: "x"; to: -7; duration: 60; easing.type: Easing.OutQuad }
                    NumberAnimation { target: handset; property: "rotation"; to: -.9; duration: 60; easing.type: Easing.OutQuad }
                }
                ParallelAnimation {
                    NumberAnimation { target: nudge; property: "x"; to: 0; duration: 420; easing.type: Easing.OutElastic; easing.amplitude: 1; easing.period: .45 }
                    NumberAnimation { target: handset; property: "rotation"; to: 0; duration: 420; easing.type: Easing.OutElastic; easing.amplitude: 1; easing.period: .45 }
                }
            }
            Behavior on pull { enabled: !page.calm; NumberAnimation { duration: 180 } }

            Column {   // The code
                id: scan
                readonly property bool on: page.coded && (!page.here || page.another) && !page.block && (!page.pairing || page.lost)
                width: parent.width
                anchors.verticalCenter: parent.verticalCenter
                spacing: handset.width * .055
                opacity: on ? 1 : 0; visible: opacity > 0
                scale: on || page.calm ? 1 : .86
                Behavior on opacity { enabled: !page.calm; NumberAnimation { duration: 260 } }
                Behavior on scale { enabled: !page.calm; NumberAnimation { duration: 320; easing.type: Easing.InBack } }
                Code { objectName: "code"; width: parent.width; height: width; rows: page.now.code || [] }
                Ink {
                    width: parent.width; horizontalAlignment: Text.AlignHCenter
                    text: "Point your phone’s\ncamera at this"; pixels: Math.max(14, handset.width * .062); font.weight: Font.DemiBold
                }
            }
            Column {   // A phone that's here
                readonly property bool on: !!page.here && !page.another && !page.block && !page.pairing
                width: parent.width
                anchors.verticalCenter: parent.verticalCenter
                spacing: 12
                opacity: on ? 1 : 0; visible: opacity > 0
                Behavior on opacity { enabled: !page.calm; NumberAnimation { duration: 360 } }
                Ring { width: handset.width * .56; height: width; anchors.horizontalCenter: parent.horizontalCenter; edge: page.edge; side: page.side; calm: page.calm; share: page.coming.length ? page.share : 1; busy: page.coming.length > 0; pull: handset.pull; count: page.coming.length }
                Ink { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: page.here?.name || ""; pixels: Math.max(19, handset.width * .092); font.weight: Font.Bold }
                Ink {
                    width: parent.width; horizontalAlignment: Text.AlignHCenter; color: page.dim; pixels: 14
                    text: page.dropping ? "Let go" : page.coming.length ? (page.coming.length === 1 ? "One on its way" : page.coming.length + " on their way") : "Drop files here"
                }
            }
            Loader {   // What to look for on the real one while you pair it. The letters are for the real one to show.
                anchors.fill: parent
                active: page.pairing && !page.lost && !page.off
                sourceComponent: Pairing { droid: page.droid; word: !page.now.android?.word ? "" : page.bell === "matched" ? page.now.android.word : "•••• ••••"; edge: page.edge; side: page.side; dim: page.dim; calm: page.calm; pc: page.now.pc || "This PC"; bell: page.bell }
            }
            Chip {   // The code is over. A click makes the next one.
                objectName: "renew"
                visible: page.gone && (!page.pairing || page.lost)
                anchors.centerIn: parent
                height: 46; size: 16; primary: true; accent: page.edge; text: "Show a code"
                onClicked: page.ask({op: "another"})
            }
            Column {   // Something in the way
                visible: page.block !== "" && (!page.pairing || page.off)
                width: parent.width; anchors.verticalCenter: parent.verticalCenter
                opacity: page.off ? .55 : 1
                Mark { kind: page.off ? "power" : page.block === "door" || page.block === "rest" ? "door" : "wifi"; tint: page.resting || page.off ? page.edge : "#ffbf6a"; width: handset.width * .34; height: width; anchors.horizontalCenter: parent.horizontalCenter }
            }
        }
        Column {
            id: below
            visible: !page.off
            anchors.bottom: parent.bottom
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width, 320)
            spacing: 8
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 8
                Chip { objectName: "pick"; text: "Send files…"; height: 38; size: 14; picked: true; accent: page.edge; onClicked: picker.open() }
                Chip {
                    objectName: "another"; visible: !!page.here && !page.block; height: 38; size: 14
                    text: page.another ? "Hide the code" : page.narrow ? "Add phone" : "Another phone"
                    onClicked: { page.another = !page.another; if (page.another && !page.coded) page.ask({op: "another"}) }
                }
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 8
                Chip {
                    objectName: "remember"; visible: !!page.here; height: 34; size: 13; accent: page.side
                    picked: !!page.here?.kept
                    text: page.here?.kept ? "Remembered" : page.narrow ? "Remember" : "Remember this phone"
                    hint: page.here?.kept ? "Click to forget it" : "Next time it comes in without the code, whenever this window is open"
                    onClicked: page.ask(page.here.kept ? {op: "forget", id: page.here.id} : {op: "remember", id: page.here.id, on: true})
                }
                Chip {
                    objectName: "bell"; height: 34; size: 13; accent: page.side; picked: ringing || page.pairing
                    readonly property bool ringing: page.now.notices === "on" || page.now.android?.state === "on" || page.now.android?.state === "flowing"
                    text: ringing ? "Notices on" : "Notices"
                    onClicked: page.pairing = !page.pairing
                }
            }
        }
    }
    FileDialog {
        id: picker
        title: "For your phone"
        fileMode: FileDialog.OpenFiles
        onAccepted: page.ask({op: "offer", paths: selectedFiles.map(page.path)})
    }

    // ---- What crossed ----
    Item {
        id: desk
        visible: !page.off
        anchors { left: stand.right; leftMargin: page.narrow ? 18 : 34; right: parent.right; rightMargin: page.pad; top: parent.top; topMargin: page.pad; bottom: parent.bottom; bottomMargin: page.pad }

        Item {
            id: head
            width: parent.width; height: 46
            Column {
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - tools.width - 12
                Ink { width: parent.width; text: page.pairing ? (page.droid ? "Your phone’s notices" : page.narrow ? "iPhone notices" : "Your iPhone’s notices") : page.empty ? "Phone" : "From your phone"; pixels: page.narrow ? 21 : 25; font.weight: Font.Bold; maximumLineCount: 1; elide: Text.ElideRight }
                Ink {
                    width: parent.width; pixels: 13; color: page.dim; maximumLineCount: 1; elide: Text.ElideRight
                    text: page.pairing ? (page.droid ? (page.narrow ? "Over your own Wi-Fi" : "Over your own Wi-Fi, straight to this PC") : "Over Bluetooth, straight to this PC") : page.empty ? (page.wifi ? "On " + page.wifi : "") : "In Downloads, From phone"
                }
            }
            Row {
                id: tools
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                spacing: 8
                Chip { objectName: "back"; visible: page.pairing; height: 36; text: "‹  Back"; picked: true; accent: page.edge; onClicked: page.pairing = false }
                Chip { objectName: "folder"; visible: !page.empty && !page.pairing; height: 36; text: "Open folder"; onClicked: page.ask({op: "folder"}) }
                Chip {
                    objectName: "off"; visible: !page.pairing && page.now.power === "on"; height: 36; quiet: true; text: "Turn off"
                    hint: "Shuts the port, stops your phone’s notices and takes the firewall helper out"
                    onClicked: page.ask({op: "off"})
                }
            }
        }

        // Before anything came: how it goes, in three steps. Or what's in the way, with the way out.
        ColumnLayout {
            id: guide
            visible: (page.empty || page.block !== "") && !page.pairing
            anchors { left: parent.left; right: parent.right; top: head.bottom; topMargin: 10; bottom: held.top; bottomMargin: 14 }
            spacing: 14
            Item { Layout.fillHeight: true; Layout.maximumHeight: 40 }
            Repeater {
                model: page.block ? [] : page.here ? [
                    {n: "", t: "It’s on", s: "Pick photos on your " + page.here.name + ". They land here."},
                    {n: "", t: "The other way too", s: "Drop files anywhere on this window, or press Ctrl+V for a link or text."}] : [
                    {n: "1", t: "Open your phone’s camera", s: "The normal one, as if you’d take a picture."},
                    {n: "2", t: "Point it at the code", s: "Tap the line that pops up."},
                    {n: "3", t: "Send photos", s: "Pick them, and they land here."}]
                delegate: Item {
                    id: step
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: page.narrow ? 92 : 104
                    Jewel { anchors.fill: parent; hue: page.edge; glass: true }
                    Ink {
                        id: number
                        visible: !!step.modelData.n
                        x: 20; width: visible ? 40 : 0; height: parent.height
                        text: step.modelData.n; pixels: 40; font.weight: Font.Black; color: page.edge
                    }
                    Column {
                        x: number.visible ? 72 : 24; width: parent.width - x - 18; anchors.verticalCenter: parent.verticalCenter; spacing: 3
                        Ink { width: parent.width; text: step.modelData.t; pixels: page.narrow ? 17 : 19; font.weight: Font.Bold }
                        Ink { width: parent.width; text: step.modelData.s; pixels: 14; color: page.dim }
                    }
                }
            }
            Ink {
                objectName: "slow"
                visible: !page.block && !page.here
                Layout.fillWidth: true; Layout.leftMargin: 4
                pixels: 14; color: page.slow ? "#ffbf6a" : page.dim
                text: page.slow ? "Nothing yet? Your phone has to be on the same Wi-Fi" + (page.wifi ? ": " + page.wifi : "") + ". Mobile data won’t reach this PC."
                    : "No app. Nothing goes over the internet."
            }
            Item {
                visible: page.block !== ""
                Layout.fillWidth: true
                Layout.preferredHeight: trouble.height + 44
                Jewel { anchors.fill: parent; hue: page.resting ? page.edge : "#ffbf6a"; glass: true; lit: true }
                Column {
                    id: trouble
                    x: 24; y: 22; width: parent.width - 48; spacing: 10
                    Ink {
                        width: parent.width; pixels: page.narrow ? 20 : 23; font.weight: Font.Bold
                        text: ({ network: "This PC isn’t on a network", open: "This Wi-Fi has no password", door: "The firewall keeps your phone out", rest: page.resting ? "The door’s shut again" : "Phone hung up", trouble: "Phone can’t start" })[page.block] || ""
                    }
                    Ink {
                        width: parent.width; pixels: 15; color: "#d6e2f1"; lineHeight: 1.18
                        text: ({
                            network: "Join the Wi-Fi your phone is on. Or turn on your phone’s hotspot and join that.",
                            open: "Anybody on " + (page.wifi || "it") + " could swap the page on its way to your phone. Better: turn on your phone’s hotspot and join it from this PC. Then it’s only the two of you, and it won’t use up your data.",
                            door: page.now.door === "later" ? "Phone gets its key at the next restart." : "It opens only on this PC’s own Wi-Fi or cable, for a home network.",
                            rest: page.resting ? "No phone came by for five minutes." : "Something it was sent made no sense, so it shut the door.",
                            trouble: page.now.trouble || "" })[page.block] || ""
                    }
                    Flow {
                        width: parent.width; spacing: 10
                        visible: page.block === "network" || page.block === "open" || page.block === "rest" || page.now.door === "shut"
                        Chip { objectName: "wake"; height: 40; size: 14; visible: page.block !== "network" && page.block !== "open"; text: page.block === "rest" ? "Open it for my phone" : "Try again"; primary: true; accent: page.edge; onClicked: page.ask({op: "another"}) }
                        Chip { objectName: "wifi"; visible: page.block === "network" || page.block === "open"; height: 40; size: 14; text: "Choose a network"; primary: true; accent: page.edge; onClicked: page.ask({op: "wifi"}) }
                        Chip { objectName: "anyway"; height: 40; size: 14; visible: page.block === "open"; text: "Show the code here anyway"; onClicked: page.ask({op: "anyway"}) }
                    }
                }
            }
            Item { Layout.fillHeight: true }
        }

        Flickable {
            id: scroll
            visible: !page.empty && !page.block && !page.pairing
            anchors { left: parent.left; right: parent.right; top: head.bottom; topMargin: 12; bottom: held.top; bottomMargin: held.visible ? 12 : 0 }
            contentHeight: pile.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { width: 8 }
            Column {
                id: pile
                width: scroll.width
                spacing: 12
                Repeater {
                    model: page.words
                    delegate: Item {
                        id: note
                        required property var modelData
                        width: pile.width; height: page.narrow ? said.height + 74 : Math.max(64, said.height + 28)
                        Jewel { anchors.fill: parent; hue: page.side; glass: true }
                        Mark { x: 18; y: page.narrow ? 14 : (parent.height - height) / 2; width: 28; height: 28; kind: note.modelData.link ? "link" : "text"; tint: page.side }
                        Ink { id: said; x: 60; y: page.narrow ? 16 : (parent.height - height) / 2; width: parent.width - x - (page.narrow ? 18 : acts.width + 26); text: note.modelData.text; pixels: 15; maximumLineCount: 4; elide: Text.ElideRight; wrapMode: Text.Wrap }
                        Row {
                            id: acts
                            anchors { right: parent.right; rightMargin: 16 }
                            y: page.narrow ? parent.height - height - 14 : (parent.height - height) / 2
                            spacing: 6
                            Chip { visible: !!note.modelData.link; text: "Open"; picked: true; accent: page.side; onClicked: page.ask({op: "open-link", id: note.modelData.id}) }
                            Chip { text: "Copy"; onClicked: page.ask({op: "copy", id: note.modelData.id}) }
                            Chip { text: "✕"; quiet: true; Accessible.name: "Remove"; onClicked: page.ask({op: "drop-word", id: note.modelData.id}) }
                        }
                    }
                }
                Grid {
                    id: grid
                    width: parent.width
                    readonly property int most: page.narrow ? 132 : 168
                    columns: Math.max(2, Math.floor((width + spacing) / (most + spacing)))
                    spacing: 10
                    readonly property int cell: Math.floor((width - spacing * (columns - 1)) / columns)
                    move: Transition { enabled: !page.calm; NumberAnimation { properties: "x,y"; duration: 260; easing.type: Easing.OutCubic } }
                    Repeater {
                        model: ListModel { id: shown; dynamicRoles: false }
                        delegate: Tile {
                            required property string key
                            width: grid.cell; height: grid.cell
                            item: page.byId[key] || ({name: "", size: 0, have: 0, kind: ""})
                            edge: page.edge; side: page.side; calm: page.calm
                            fresh: !page.first
                            onReady: page.send(this)
                            onClicked: page.ask({op: "open", id: key})
                            onShow: page.ask({op: "show", id: key})
                        }
                    }
                }
            }
        }

        // ---- The phone's notices ----
        Loader {
            anchors { left: parent.left; right: parent.right; top: head.bottom; topMargin: 16; bottom: held.top; bottomMargin: 14 }
            active: page.pairing
            sourceComponent: Notices { ui: page }
        }

        // ---- Held out to the phone ----
        Item {
            id: held
            visible: page.offers.length > 0
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: visible ? 104 : 0
            Ink { text: "For your phone"; pixels: 14; font.weight: Font.Bold; color: page.dim }
            ListView {
                anchors { fill: parent; topMargin: 26 }
                orientation: ListView.Horizontal
                spacing: 10; clip: true
                model: page.offers
                delegate: Item {
                    id: offer
                    required property var modelData
                    width: Math.min(248, held.width); height: 76
                    Jewel { anchors.fill: parent; hue: page.side; glass: true; lit: !!offer.modelData.taken }
                    Image {
                        id: thumb
                        x: 12; anchors.verticalCenter: parent.verticalCenter; width: 50; height: 50
                        visible: /^image\/(jpeg|png|gif)$/.test(offer.modelData.kind)
                        source: visible ? "file://" + encodeURI(offer.modelData.file).replace(/#/g, "%23").replace(/\?/g, "%3F") : ""
                        sourceSize: Qt.size(100, 100); fillMode: Image.PreserveAspectCrop; asynchronous: true; autoTransform: true
                    }
                    Mark { visible: !thumb.visible; x: 18; anchors.verticalCenter: parent.verticalCenter; width: 32; height: 32; kind: offer.modelData.kind; tint: page.side }
                    Column {
                        x: 74; width: parent.width - x - 40; anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Ink { width: parent.width; text: brief(offer.modelData.kind === "link" ? offer.modelData.name.replace(/^https?:\/\//, "") : offer.modelData.name, 28); Accessible.name: offer.modelData.name; pixels: 14; font.weight: Font.DemiBold; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                        Ink { width: parent.width; text: offer.modelData.taken ? "On your phone" : page.here ? "Waiting on your phone" : "Waits for your phone"; pixels: 12; color: offer.modelData.taken ? page.edge : page.dim; maximumLineCount: 1; elide: Text.ElideRight }
                    }
                    Chip { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } width: 30; text: "✕"; quiet: true; Accessible.name: "Take back"; onClicked: page.ask({op: "take-back", id: offer.modelData.id}) }
                }
            }
        }
    }

    Loader {   // It stands where everything else will, and the drawn phone beside it lights up when Phone goes on.
        anchors.fill: desk
        active: page.off
        focus: page.off
        sourceComponent: Off { ui: page }
    }

    // ---- From the phone to its place ----
    property var queue: []
    function send(tile) {
        if (calm) { tile.land(); return }
        queue.push(tile)
        if (!launch.running) { launch.interval = 1; launch.start() }
    }
    Timer {   // One after another, never quite in step.
        id: launch
        onTriggered: {
            const tile = page.queue.shift()
            if (tile) {
                const at = tile.mapToItem(scroll, 0, 0)
                if (page.pairing || !scroll.visible || at.y > scroll.height - 20 || at.y < -tile.height + 20) tile.land()     // Nobody would see it arrive.
                else flights.createObject(air, {tile: tile, phone: handset.glass, picture: tile.picture ? tile.item.preview : "", kind: tile.item.kind, edge: page.edge, side: page.side})
            }
            if (page.queue.length) { interval = (Math.random() < .22 ? 210 : 55) + Math.random() * 95; start() }
        }
    }
    Component {
        id: flights
        Flight { onAway: { kick.stop(); kick.start() } onLanded: if (tile) tile.land() }
    }
    Item { id: air; anchors.fill: parent; z: 5 }

    // The grid keeps its tiles while their numbers change, so a photo flies in once and then only fills.
    property var byId: ({})
    onArrivalsChanged: {
        const next = {}
        for (const a of arrivals) next[a.id] = a
        for (let i = shown.count - 1; i >= 0; i--) if (!next[shown.get(i).key]) shown.remove(i)
        byId = next
        arrivals.forEach((a, i) => {
            if (i < shown.count && shown.get(i).key === a.id) return
            for (let j = i + 1; j < shown.count; j++) if (shown.get(j).key === a.id) { shown.move(j, i, 1); return }
            shown.insert(i, {key: a.id})
        })
    }
}
