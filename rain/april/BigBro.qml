import QtQuick
import "words.js" as W

// Big Bro at Free speed. The joke is in the waiting.
Card {
    id: card
    name: "bigbro-premium"
    look: .15; wants: 520; spot: [.62, .66]
    title: W.bigbro.title; tiny: finished ? W.bigbro.tiny : ""
    buttons: finished ? W.bigbro.buttons : []
    body: finished ? W.bigbro.body : ""
    property real age: 0
    property real begun: -1
    property bool holds: false
    function ask() { touch(); if (begun < 0) { begun = age; hold(true) } }
    function hold(on) { if (holds !== on) { holds = on; show.acts += on ? 1 : -1 } }
    Component.onDestruction: hold(false)
    readonly property real since: begun < 0 ? -1 : age - begun
    // Four letters a second. "It's", and then a second and a half, long enough to believe it.
    readonly property int first: { const s = since - 2; if (s < 0) return 0; const n = Math.floor(s * 4) + 1; return Math.min(n, 4) + Math.max(0, Math.min(W.bigbro.first[1].length, Math.floor((s - 1 - 1.5) * 9))) }
    readonly property int firstAll: 4 + W.bigbro.first[1].length
    readonly property real secondAt: 2 + 1 + 1.5 + W.bigbro.first[1].length / 9 + 1
    readonly property int second: Math.max(0, Math.min(W.bigbro.second.length, Math.floor((since - secondAt) * 12)))
    Connections {
        target: show
        function onBeat(dt) {
            card.age += dt
            card.untouched = card.finished ? card.untouched : 0
            if (card.begun < 0 && card.age >= 3) { card.begun = card.age; card.hold(true) }
            // Others may come once his first line is out.
            if (card.first >= card.firstAll) card.hold(false)
            if (!card.finished && card.second >= W.bigbro.second.length && card.since > card.secondAt + W.bigbro.second.length / 12 + .6) { card.finished = true; card.answered = true }
        }
    }
    Column {
        width: parent.width; spacing: 10
        Text { text: W.bigbro.label; color: card.dim; font.family: show.hud; font.pixelSize: 12; font.letterSpacing: 1.4 }
        Item {
            width: parent.width; height: 42
            Edge { width: parent.width - ask.width - 10; height: 42; cut: 11; edgeWidth: 1.2; hues: [show.pal.accent]; fill: show.alpha(show.pal.bg, .7)
                Text { x: 16; anchors.verticalCenter: parent.verticalCenter; text: W.bigbro.question; color: show.pal.fg; font.family: show.face; font.pixelSize: 16 } }
            Btn { id: ask; anchors.right: parent.right; height: 42; implicitHeight: 42; look: 0; lead: true; label: W.bigbro.ask; opacity: card.begun < 0 ? 1 : .45; onActivated: card.ask() }
        }
        Row {
            visible: card.since >= 0 && card.first === 0; spacing: 2; height: visible ? 22 : 0
            Text { text: W.bigbro.status; color: card.dim; font.family: show.face; font.pixelSize: 15; font.italic: true }
            Text { text: ".".repeat(Math.max(0, Math.min(3, Math.floor(card.since / .6)))); color: card.dim; font.family: show.face; font.pixelSize: 15 }
        }
        Text { visible: card.first > 0; width: parent.width; wrapMode: Text.WordWrap; text: (W.bigbro.first[0] + W.bigbro.first[1]).slice(0, card.first) + (card.first < card.firstAll ? "▏" : ""); color: show.mix(show.pal.accent, "#ffffff", .55); font.family: show.face; font.pixelSize: 19; font.weight: Font.DemiBold }
        Text { visible: card.second > 0; width: parent.width; wrapMode: Text.WordWrap; text: W.bigbro.second.slice(0, card.second); color: show.mix(show.pal.accent, "#ffffff", .55); font.family: show.face; font.pixelSize: 19; font.weight: Font.DemiBold }
    }
}
