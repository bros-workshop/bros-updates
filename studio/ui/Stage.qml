import QtQuick
import Quickshell
import "Nav.js" as Nav
import "adaptive" as A

// Windows to try a look on. They stand in the page's opening and they are real: the compositor draws them the way it
// draws every window, with whatever is worn. They are Studio's own, so nobody else's window is touched and they are
// gone when Studio is.
//
// Whoever owns the settings keeps them in place (README "Trying on"), so they open once it has said so.
Item {
    id: stage
    required property var editor
    readonly property var app: editor.app
    readonly property var fitting: editor.fitting
    readonly property var plan: editor.page.stage || null
    // The opening, in Studio's window. `wanted`: it is open and nothing of Studio's lies over it.
    property rect room
    property bool wanted: false
    // Going from one setting to the next, `wanted` can blink. The windows stay through that.
    property bool up: false
    onWantedChanged: if (wanted) up = true; else Qt.callLater(rest)
    function rest() { up = wanted }
    readonly property bool wide: room.width > room.height * 1.5
    readonly property bool pair: plan?.samples !== 1
    readonly property var spots: {
        const at = (x, y, w, h) => ({x: Math.round(room.width * x), y: Math.round(room.height * y),
            width: Math.round(room.width * w), height: Math.round(room.height * h)})
        if (!pair) return {front: wide ? at(.27, .13, .46, .74) : at(.17, .2, .66, .56)}
        return wide ? {back: at(.05, .1, .47, .74), front: at(.43, .17, .52, .73)}
                    : {back: at(.06, .07, .6, .46), front: at(.24, .37, .7, .55)}
    }
    // What the picked thing does when it plays, and what plays in the sample's name.
    readonly property string plays: Nav.plays(editor.page, editor.opt)
    // A turn needs no sample window: it is the desktop that turns.
    readonly property bool playable: plays === "turn" ? editor.fits && !!fitting.live : up && ["open", "close", "swoop"].includes(plays)
    property string effect: ""
    property string rule: "open=none close=none"
    property bool ready: false
    // The front window opens after the other, so it stands in front.
    property bool backed: false
    onReadyChanged: if (ready) after.restart()
    Timer { id: after; interval: 160; onTriggered: stage.backed = stage.ready }
    property bool away: false
    readonly property bool playing: act.running || away
    function place(done) {
        if (!up || !plan || room.width < 80) return
        const samples = {}
        for (const name in spots) samples[name] = Object.assign({focused: name === "front"}, spots[name])
        fitting.ask({stage: {title: "BrOS Studio", at: [Math.round(room.x), Math.round(room.y)], samples, rule}}, reply => {
            if (!up) return
            ready = reply.ok !== false && reply.staged === true
            if (done) done()
        })
    }
    onUpChanged: {
        act.stop()
        away = false
        rule = "open=none close=none"
        if (up) place()
        else { ready = backed = false; fitting.ask({stage: null}) }
    }
    onRoomChanged: if (up) settle.restart()
    Timer { id: settle; interval: 60; onTriggered: stage.place() }

    // One performance at a time. A new pick starts over with the window as it stands.
    function play(what = "") {
        if (!playable) return
        effect = what
        cue.restart()
    }
    // The change itself goes first.
    Timer {
        id: cue; interval: 45
        onTriggered: {
            if (Object.keys(stage.fitting.draft).length) { restart(); return }
            if (["swoop", "turn"].includes(stage.plays)) stage.fitting.ask({play: stage.plays})
            else {
                act.stop()
                const named = stage.effect ? "=" + stage.effect : ""
                stage.rule = stage.plays === "open" ? "close=none" + (named ? " open" + named : "") : "open=none" + (named ? " close" + named : "")
                stage.place(() => { act.step = stage.away ? 1 : 0; act.interval = 1; act.restart() })
            }
        }
    }
    readonly property int goes: Number(stage.app.options(stage.editor.page).find(o => o.key === "close_duration")?.current) || 1600
    Timer {
        id: act
        property int step: 0
        onTriggered: {
            if (step === 0) {
                stage.away = true
                interval = stage.plays === "close" ? stage.goes + 350 : 420
            } else if (step === 1) {
                stage.away = false
                interval = 1200
            } else return
            step++
            restart()
        }
    }

    // What the sample windows show: the pick in hand with its symbol, and the outfit line by line.
    readonly property var lead: {
        app.revision
        app.moves
        const own = editor.belongs, pick = Nav.currentChoice(editor.opt)
        const from = pick?.mark ? pick : own?.mark ? own : null
        return {mark: from?.mark || editor.page.id, color: from?.color || "#7eeee6", name: from?.label || from?.name || (own?.title && !own.ownDeck ? "Your " + own.title.toLowerCase() : app.ridingDeck.title) || "",
            says: pair ? "" : Nav.sentence(pick?.help)}
    }
    readonly property var lines: {
        app.revision
        app.moves
        const all = app.options(editor.page), keys = plan?.lines || editor.page.pinned || []
        return keys.map(key => all.find(o => o.key === key)).filter(Boolean).map(o => ({
            name: o.short_label || o.label || "", value: Nav.currentLabel(o), color: Nav.currentChoice(o)?.color || "#cfe3f2", on: !!o.saved
        }))
    }

    component Sample: FloatingWindow {
        id: sample
        required property string name
        readonly property var spot: stage.spots[name] || {width: 200, height: 140}
        title: "Studio sample " + name
        implicitWidth: spot.width
        implicitHeight: spot.height
        minimumSize: Qt.size(spot.width, spot.height)
        maximumSize: Qt.size(spot.width, spot.height)
        color: Qt.darker(stage.app.base, 1.15)
    }
    component Mono: Text {
        font.family: "JetBrains Mono"; font.pixelSize: 13
        color: stage.app.ink; textFormat: Text.PlainText; elide: Text.ElideRight
    }
    LazyLoader {
        active: stage.up && stage.ready && stage.pair
        Sample {
            id: back
            name: "back"
            visible: true
            Column {
                x: 18; y: 15; width: parent.width - 30; spacing: 7
                Mono { width: parent.width; text: "Tricks to land"; font.weight: Font.Bold; color: stage.app.accent }
                Repeater {
                    model: ["✓ Ollie", "✓ Kickflip", "  Heelflip", "  360 flip", "  Hardflip"]
                    Mono { required property string modelData; width: back.width - 30; text: modelData; opacity: modelData[0] === "✓" ? 1 : .7 }
                }
            }
        }
    }
    LazyLoader {
        active: stage.up && stage.ready && (stage.backed || !stage.pair)
        Sample {
            id: front
            name: "front"
            visible: !stage.away
            Row {
                id: head
                x: 13; y: 9; height: 38; spacing: 5
                A.Mark { width: 38; height: 38; name: stage.lead.mark; tint: stage.lead.color }
                Mono { width: front.width - 70; height: parent.height; verticalAlignment: Text.AlignVCenter; text: stage.lead.name; font.weight: Font.Bold; font.pixelSize: 19; color: stage.lead.color }
            }
            Mono {
                id: says
                x: 22; y: 56; width: parent.width - 40; visible: !!text
                text: stage.lead.says; wrapMode: Text.Wrap; maximumLineCount: 3; opacity: .82
            }
            Column {
                y: says.visible ? says.y + says.height + 16 : 54
                x: 22; width: parent.width - 38; spacing: 7
                Repeater {
                    model: Math.max(0, Math.min(stage.lines.length, Math.floor((front.height - 34 - parent.y) / 25)))
                    Item {
                        id: line
                        required property int index
                        readonly property var it: stage.lines[index] || ({})
                        width: parent.width; height: 18
                        Mono { width: 92; text: line.it.name || ""; opacity: .66 }
                        Mono { x: 98; width: parent.width - x; text: line.it.value || ""; color: line.it.color || stage.app.ink; font.weight: line.it.on ? Font.Bold : Font.Normal }
                    }
                }
            }
            // The Deck's own colors, along the foot.
            Row {
                x: 22; y: parent.height - 27; spacing: 6
                Repeater {
                    model: stage.app.palette.rainbow || []
                    Rectangle { required property string modelData; width: 20; height: 9; radius: 3; color: modelData }
                }
            }
        }
    }
}
