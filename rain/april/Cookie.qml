import QtQuick
import "words.js" as W

// A wide notice along the bottom. One more partner every second.
Card {
    id: card
    name: "cookie"
    property int partners: 1482
    look: .25; wants: Math.min(980, show.width - 60); spot: [.5, 2]; tint: "#6a3dff"
    title: W.cookie.title
    body: W.cookie.body(partners.toLocaleString(Qt.locale("en_US"), "f", 0))
    link: [W.cookie.link, 8]
    tiny: W.cookie.tiny
    parting: W.cookie.parting
    Timer { interval: 1000 / show.speed; repeat: true; running: !card.answered && !show.frozen; onTriggered: ++card.partners }
    Row {
        width: parent.width; spacing: 14
        Btn { label: W.cookie.accept; kind: "yes"; lead: true; size: 17; look: .25; tint: card.tint; implicitHeight: 48; breathe: true; onActivated: card.press(this, kind) }
        Btn { anchors.verticalCenter: parent.verticalCenter; label: W.cookie.reject + "  (" + card.partners.toLocaleString(Qt.locale("en_US"), "f", 0) + ")"; kind: "no"; size: 12; look: .25; opacity: .6; onActivated: card.press(this, kind) }
    }
}
