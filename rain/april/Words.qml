import QtQuick
import "words.js" as W

// Every card that is only words, boxes and buttons.
Card {
    id: card
    property var spec: ({})
    readonly property var places: ({account: [.24, .36, .35, 430], extras: [.76, .34, .45, 420], "share-everything": [.30, .62, .5, 460], clock: [.8, .02, .5, 404],
                                    "ai-trash": [.64, .30, .65, 446], broguard: [.5, .4, .55, 420]})
    readonly property var place: places[name] || [.5, .5, .5, 420]
    look: place[2]; wants: place[3]; spot: name === "clock" && show.setup.clock ? [show.setup.clock, .02] : [place[0], place[1]]
    title: name === "clock" ? W.vibe(show.setup.hour ?? new Date().getHours()) : spec.title || ""
    body: spec.body || ""
    tiny: spec.tiny || ""
    link: spec.link || null
    buttons: spec.buttons || []
    parting: spec.parting || ""
    stays: !!spec.stays
    sparkle: !!spec.sparkle
    tint: ({account: "#6a3dff", extras: "#ff7a00", "share-everything": "#00a86b", clock: "#2d7dff", "ai-trash": "#7a4dff", broguard: "#e0243f"})[name] || "#ff2d78"

    // ---- boxes
    ListModel { id: boxes }
    Component.onCompleted: { for (const label of spec.boxes || []) boxes.append({label: label, on: true}) }
    property int insisted: 0
    property int extra: 0
    function flip(i) {
        touch()
        const stubborn = (spec.stubborn || []).includes(i) || i >= (spec.boxes || []).length
        boxes.setProperty(i, "on", !boxes.get(i).on)
        if (stubborn) back.createObject(card, {i: i})
    }
    Component {
        id: back
        Timer {
            property int i
            interval: 450 / show.speed; running: true
            onTriggered: {
                boxes.setProperty(i, "on", true)
                if (card.spec.again && (card.spec.stubborn || []).includes(i)) boxes.setProperty(i, "label", card.spec.again[Math.min(card.insisted++, card.spec.again.length - 1)])
                destroy()
            }
        }
    }

    // ---- left alone
    property bool aiHere: false
    property string aside: ""
    onIgnored: s => {
        if (name === "clock") { if (s >= 6 && s % 6 === 0) title = W.cards.clock.titles[Math.min(s / 6 - 1, 1)] }
        else if (spec.more && s >= 6 && (s - 6) % spec.every === 0 && extra < spec.more.length) boxes.append({label: spec.more[extra++], on: true})
        else if (name === "ai-trash" && s >= 6) {
            if (!aiHere) aiHere = true
            else for (const other of show.cards) if (other !== card && !other.badge && !other.leaving) { other.badge = spec.badge; return }
            if (aiHere) show.spread = 100
        }
    }
    onPressed: (kind, button) => {
        if (kind !== "ask" || aside) return
        aside = spec.answers[Math.floor(Math.random() * spec.answers.length)]
        body = aside; answered = true; stays = true
        later.start()
    }
    Timer { id: later; interval: 2000 / show.speed; onTriggered: card.leave() }

    Column {
        width: parent.width; spacing: boxes.count > 6 ? 3 : 9
        Rectangle {
            visible: !!card.spec.strip; width: parent.width; height: visible ? strip.height + 20 : 0; radius: 10; color: "#efe7ff"; border.color: "#6a3dff"; border.width: 2
            Rectangle { id: tag; x: 12; y: 12; width: fresh.width + 14; height: 20; radius: 10; color: "#ff2d78"; Text { id: fresh; anchors.centerIn: parent; text: card.spec.strip ? card.spec.strip[0] : ""; color: "white"; font.family: show.face; font.pixelSize: 11; font.weight: Font.Black; font.letterSpacing: .6 } }
            Text { id: strip; x: tag.x + tag.width + 12; y: 10; width: parent.width - x - 12; wrapMode: Text.WordWrap; text: card.spec.strip ? card.spec.strip[1] : ""; color: "#2f1e66"; font.family: show.face; font.pixelSize: 14; font.weight: Font.Medium }
        }
        Repeater {
            model: boxes
            Item {
                id: row
                required property string label
                required property bool on
                required property int index
                width: parent.width; height: 24
                Rectangle {
                    width: 20; height: 20; y: 2; radius: 5; color: row.on ? card.tint : "white"; border.color: row.on ? Qt.darker(card.tint, 1.3) : "#a49dbd"; border.width: 2
                    Text { anchors.centerIn: parent; visible: row.on; text: "✓"; color: "white"; font.pixelSize: 14; font.weight: Font.Black }
                }
                Text { x: 30; anchors.verticalCenter: parent.verticalCenter; width: parent.width - x; elide: Text.ElideRight; text: row.label; color: card.ink; font.family: show.face; font.pixelSize: 14 }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: card.flip(row.index) }
                Component.onCompleted: if (row.index >= (card.spec.boxes || []).length && !show.calm) pop.start()
                NumberAnimation { id: pop; target: row; property: "scale"; from: .6; to: 1; duration: 240; easing.type: Easing.OutBack }
            }
        }
        Rectangle {
            visible: !!card.spec.boxed; width: parent.width; height: visible ? boxed.height + 18 : 0; radius: 8; color: "#f0ebff"; border.color: "#c9b8ff"
            Sparkle { x: 10; anchors.verticalCenter: parent.verticalCenter; width: 16; height: 16 }
            Text { id: boxed; x: 36; anchors.verticalCenter: parent.verticalCenter; width: parent.width - x - 10; wrapMode: Text.WordWrap; text: card.spec.boxed || ""; color: "#4a3a86"; font.family: show.face; font.pixelSize: 13; font.italic: true }
        }
        Text { visible: card.aiHere; width: parent.width; text: card.spec.added || ""; color: "#7a4dff"; font.family: show.face; font.pixelSize: 14; font.weight: Font.Bold }
    }
}
