import QtQuick
import "words.js" as W

// Blue has moved to its own plan. Its border is the picture.
Card {
    id: card
    name: "rgb"
    look: .1; wants: 460; stays: true; spot: [.74, .62]; edge: 5
    readonly property var short_: ["#ff3b3b", "#ff6a2a", "#ff9a1f", "#ffc91a", "#e6df22", "#9fdc2c", "#45da5a"]
    hues: card.blue ? show.rainbow : short_
    property bool blue: false
    property int cents: 499
    property int offer: 0
    property real clock: 0
    property var lines: []
    title: W.rgb.title; body: blue ? W.rgb.body.replace("#8d8d8d", "#5a9bff") : W.rgb.body; tiny: W.rgb.tiny
    buttons: blue ? [[W.rgb.deal, "no"]] : [[W.rgb.pay, "buy"], [W.rgb.haggle, "haggle"]]
    primary: blue ? 0 : offer ? 1 : 0
    onPressed: kind => {
        if (kind !== "haggle" || blue) return
        answered = true
        ++offer
        if (!show.calm) knock.restart()
        if (offer === 4) { blue = true; if (!show.calm) run.restart(); close.restart() }
    }
    onIgnored: s => { if (!offer && (s === 6 || s === 12)) lines = lines.concat([W.rgb.lines[s / 6 - 1]]) }
    Timer { id: close; interval: 3000 / show.speed; onTriggered: card.leave() }
    NumberAnimation { id: run; target: card; property: "shift"; from: 0; to: 7; duration: 1100 / show.speed; easing.type: Easing.InOutSine }
    Connections { target: show; function onBeat(dt) { if (card.offer) return; card.clock += dt; if (card.clock >= .5) { card.clock -= .5; card.cents += 7 } } }
    Column {
        width: parent.width; spacing: 7
        Item {
            width: parent.width; height: Math.max(46, price.height)
            Text {
                id: price
                width: parent.width - (up.visible ? 34 : 0); wrapMode: Text.WordWrap; transformOrigin: Item.Left
                text: card.offer ? W.rgb.offers[card.offer - 1] : W.rgb.price(card.cents)
                color: card.offer === 4 ? "#7db4ff" : card.offer ? "#ffe07a" : "#ff8a5c"; font.family: show.face; font.pixelSize: card.offer ? 24 : 29; font.weight: Font.Black
                NumberAnimation { id: knock; target: price; property: "scale"; from: 1.12; to: 1; duration: 240; easing.type: Easing.OutBack }
            }
            Text { id: up; visible: !card.offer; x: price.implicitWidth + 10; y: 2; text: "▲"; color: "#ff5a4a"; font.pixelSize: 20
                SequentialAnimation on y { running: !show.calm && up.visible; loops: Animation.Infinite; NumberAnimation { to: -2; duration: 250 } NumberAnimation { to: 4; duration: 250 } } }
        }
        Repeater { model: card.lines; Text { required property string modelData; width: parent.width; wrapMode: Text.WordWrap; text: modelData; color: show.mix(show.pal.muted, show.pal.fg, .5); font.family: show.face; font.pixelSize: 14; font.italic: true } }
    }
}
