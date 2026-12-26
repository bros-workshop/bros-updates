import QtQuick
import "words.js" as W

// The sacred cow: canceling from a terminal. Whatever is pressed, the right nonsense comes out.
Card {
    id: card
    name: "cancel"
    look: .62; wants: 620; stays: !finished; spot: [.3, .56]; tint: "#2d7dff"
    title: W.cancel.title; body: W.cancel.body; tiny: W.cancel.tiny
    buttons: finished ? [[W.cancel.button, "cancel"]] : []
    property int round: 0
    property int typed: 0
    property var past: []
    property real wait: 0                       // before the next line may be typed
    property bool tutorial: false
    property bool played: false
    property real pace: 0
    readonly property var rounds: W.cancel.rounds
    readonly property var now: round < rounds.length ? rounds[round] : null
    readonly property string line: now ? now[0] + now[1].slice(0, typed) : ""
    function key() {
        touch(); played = true; tutorial = false
        if (now && wait <= 0) type(1)
    }
    function back() { touch(); if (now && typed > 0) --typed }
    function paste() { touch(); if (now && wait <= 0) type(now[1].length) }
    function enter() { key() }
    function type(n) {
        typed = Math.min(now[1].length, typed + n)
        if (typed < now[1].length) return
        // It runs itself.
        const said = now[2]
        past = past.concat([["$ " + now[0] + now[1], 0], [said[0], 1]].concat(round < 5 && said[1] ? [[said[1], 2]] : []))
        ++round; typed = 0; wait = round < 6 ? (tutorial ? .55 : .28) : 1
    }
    Connections {
        target: show
        function onBeat(dt) {
            if (card.leaving || card.finished) return
            if (card.wait > 0) {
                card.wait -= dt
                if (card.wait <= 0 && card.round === 6) {
                    card.past = card.past.concat([[W.cancel.rounds[5][2][1], 2]])
                    card.finished = card.answered = true; card.untouched = 0
                    if (show.field === card) show.leaveField()
                }
                return
            }
            if (!card.tutorial && show.field !== card && card.untouched >= 5) card.tutorial = true
            // A round every two seconds.
            if (card.tutorial && card.now) { card.pace += card.now[1].length / 1.35 * dt; const n = Math.floor(card.pace); if (n) { card.pace -= n; card.type(n) } }
        }
    }
    Column {
        width: parent.width; spacing: 6
        Text { visible: card.tutorial; text: W.cancel.tutorial; color: show.mix(card.tint, "#1c1930", .25); font.family: show.face; font.pixelSize: 14; font.weight: Font.Bold; font.italic: true }
        Rectangle {
            id: term
            readonly property bool live: show.field === card
            width: parent.width; height: 214; radius: 6; color: "#0c0e14"; border.width: 2; border.color: live ? card.tint : "#2b2f3b"; clip: true
            Column {
                x: 14; width: parent.width - 28; anchors.bottom: parent.bottom; anchors.bottomMargin: 12; spacing: 3
                Repeater {
                    model: card.past
                    Text {
                        required property var modelData
                        width: parent.width; wrapMode: Text.WrapAnywhere; text: modelData[0]; font.family: show.mono; font.pixelSize: 13
                        color: ["#8b93a7", "#ff7b86", "#ffd479"][modelData[1]]
                    }
                }
                Text {
                    visible: !!card.now && card.wait <= 0; width: parent.width; wrapMode: Text.WrapAnywhere; font.family: show.mono; font.pixelSize: 13; color: "#e8ecf4"
                    text: "$ " + card.line + (blink.on ? "█" : " ")
                }
            }
            Timer { id: blink; property bool on: true; interval: 450; repeat: true; running: !show.calm && !card.finished; onTriggered: on = !on }
            MouseArea { anchors.fill: parent; cursorShape: Qt.IBeamCursor; onClicked: { card.touch(); if (!card.finished) show.enter(card) } }
        }
    }
}
