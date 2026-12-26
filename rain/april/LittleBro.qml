import QtQuick
import "words.js" as W

// Little Bro, with a lanyard and a sign. rain/april/pet.py draws him and acts; this shows his frames, and draws the sign he
// holds. Where he can't be drawn, he doesn't come, and the button that works does.
Item {
    id: bro
    property string name; property real born
    property bool answered: false
    property bool leaving: false
    property var solids: [body, board]
    anchors.fill: parent
    readonly property var wire: show.wire
    readonly property int tall: show.petTall
    readonly property real k: tall / 96
    property var shot: ({})
    property var line: null
    property string bubble: ""
    property var sides: ["", ""]
    property bool waiting: false
    property double asked: 0
    property var sold: null                     // the plan chart, once he goes to click it
    property bool pushes: false                 // the button that works was not here yet, and he brings it
    // where the sign fell
    property point hand: Qt.point(-200, 0)
    property real fall: 0
    property real flip: 0
    property int facing: 1

    function say(message) { waiting = true; asked = Date.now(); wire.write(JSON.stringify(message) + "\n") }
    function next() {
        if (waiting || !wire) return
        const dt = Math.min(.2, (Date.now() - asked) / 1000) * show.speed
        const it = plea; plea = null
        say(Object.assign({dt: dt, pill: show.pillUp}, it || {}))
    }
    property var plea: null                     // what to tell him with the next frame
    property int pace: 42
    Timer { interval: bro.pace; repeat: true; running: !!bro.wire && !show.frozen; onTriggered: bro.next() }
    Connections {
        target: bro.wire
        function onHeard(text) {
            let reply
            try { reply = JSON.parse(text) } catch (e) { return }
            bro.waiting = false
            if (reply.error) return bro.absent(reply.error)
            if (reply.sides) bro.sides = reply.sides
            for (const what of reply.events || []) bro.happened(what)
            if (!reply.sign) return
            bro.pace = reply.wait
            bro.shot = reply; bro.line = reply.say || null
            if (reply.say?.img) bro.bubble = reply.say.img
            const [x, y, turned, fell, side] = reply.sign
            if (!fell) { bro.hand = Qt.point(x, y); bro.facing = side }
            bro.flip = turned; bro.fall = fell
            if (reply.pill !== undefined && bro.pushes && show.pill) show.pill.carried = reply.pill
        }
        function onGone() { bro.absent("gone") }
    }
    function happened(what) {
        if (what === "pill") bro.pushes = !!show.dropPill()
        else if (what === "pat" && show.pill) show.pill.pat()
        else if (what === "press" && sold) sold.press()
        else if (what === "gone") goodbye.start()
    }
    NumberAnimation { id: goodbye; target: bro; property: "opacity"; to: 0; duration: 500; onFinished: bro.destroy() }   // the sign he left behind
    function absent(why) {
        console.info("Little Bro stays home:", why)
        if (!show.ended) { if (!show.pillUp) show.dropPill(); show.spare() }
        bro.destroy()
    }
    // The plan chart was left alone. He sets his sign down and declines it.
    function fetch(card) {
        if (leaving || !shot.img) return false
        sold = card
        const at = card.mapToItem(bro, card.decline.x, card.decline.y)
        plea = {now: "press", x: at.x, y: at.y}
        return true
    }
    // The plan chart is here. He stands beside it, where he and his sign hide none of it.
    function beside(card) { if (!leaving) plea = {now: "aside", x: Math.max(50 * k, card.edge + 24 - 116 * k)} }
    function stays() { return !leaving && !!shot.img }
    function off() { if (!leaving && shot.img) { leaving = true; answered = true; plea = {now: "leave"}; if (!show.pillUp) show.dropPill() } }
    // The reveal. He puts the sign down, and keeps the lanyard.
    function afterwards() {
        if (show.quiet || !stays()) return destroy()
        leaving = true; solids = []
        parent = show.last
        plea = {now: "after"}
    }
    Component.onCompleted: {
        show.pet = this
        if (!wire) return Qt.callLater(absent, "no wire")
        wire.start()
        say(show.petSetup)
    }
    Component.onDestruction: { if (show.pet === bro) show.pet = null; if (wire) wire.stop() }
    Connections { target: show; function onBeat() { if (show.t - bro.born >= 6) bro.answered = true } }

    Item {
        // The sign: a card on a stick, leaning away from his face. Put down, it rests on the end of the stick and one corner.
        id: sign
        visible: !!bro.shot.img && bro.sides[0] !== ""
        readonly property real down: bro.fall * bro.fall
        readonly property real rests: Math.atan2(76 * bro.k - 7, 84)
        x: bro.hand.x + bro.facing * 22 * down; y: bro.hand.y + (show.height - 5 - 18 * bro.k * Math.cos(rests) - bro.hand.y) * down
        rotation: bro.facing * ((show.calm ? 15 : 15 + 1.4 * Math.sin(show.t * 2.1)) * (1 - down) + rests * 180 / Math.PI * down)
        transformOrigin: Item.TopLeft
        Rectangle { x: -2.5; y: -58 * bro.k; width: 5; height: 76 * bro.k; radius: 2; color: "#c98f4e"; border.width: 1; border.color: "#7a4f22" }
        Item {
            id: board
            readonly property bool solid: true
            width: 168; height: 38; x: -width / 2; y: -58 * bro.k - height + 7
            transform: Scale { origin.x: board.width / 2; xScale: Math.max(.03, Math.abs(Math.cos(Math.PI * bro.flip))) }
            Image { anchors.fill: parent; source: bro.sides[bro.flip < .5 ? 0 : 1]; smooth: true; mipmap: true }
            MouseArea { anchors.fill: parent; enabled: !bro.leaving; cursorShape: Qt.PointingHandCursor; onClicked: bro.off() }
        }
    }
    Image {
        id: figure
        visible: !!bro.shot.img; source: bro.shot.img || ""; cache: false; retainWhileLoading: true
        x: bro.shot.x || 0; y: bro.shot.y || 0; width: bro.shot.w || 0; height: bro.shot.h || 0
    }
    Item {
        // He is smaller than the light around him.
        id: body
        x: (bro.shot.foot || [-200])[0] - width / 2; y: show.height - bro.tall - 4; width: 52 * bro.k; height: bro.tall
        MouseArea { anchors.fill: parent; enabled: !bro.leaving; cursorShape: Qt.PointingHandCursor; onClicked: bro.off() }
    }
    Image {
        visible: !!bro.line; source: bro.bubble; cache: false; retainWhileLoading: true
        x: bro.line ? bro.line.x : 0; y: bro.line ? bro.line.y : 0; width: bro.line ? bro.line.w : 0; height: bro.line ? bro.line.h : 0
    }
}
