import QtQuick
import QtQuick.Effects
import "words.js" as W

// The one screen that has to be believed. It stays until it is answered.
Item {
    id: card
    property bool quiet: false
    property bool company: false                // Little Bro stands under it, with something to say
    readonly property bool solid: true
    readonly property real k: quiet ? .62 : 1
    width: Math.min(quiet ? 570 : 760, show.width - 40); height: words.height + (quiet ? 56 : 96)
    readonly property real rest: show.barHeight + (show.height - show.barHeight - height) * (quiet ? .5 : .46)
    x: Math.round((show.width - width) / 2)
    y: Math.round(company ? Math.max(show.barHeight + 10, Math.min(rest, show.height - 2.1 * show.petTall - height)) : rest)
    Edge {
        anchors.fill: parent; cut: card.quiet ? 16 : 26; doubleEdge: true; edgeWidth: 2; fill: show.alpha(show.mix(show.pal.bg, show.pal.surface, .35), .96)
        layer.enabled: !show.plain
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: show.pal.accent; shadowBlur: 1; shadowOpacity: card.quiet ? .4 : .8; shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 60; autoPaddingEnabled: true }
        Image { anchors.fill: parent; anchors.margins: 3; source: show.asset("grain.png"); fillMode: Image.Tile; opacity: .45 }
        Image { anchors.fill: parent; anchors.margins: 2; source: show.asset("scanlines.png"); fillMode: Image.Tile; smooth: false; opacity: .05 }
    }
    MouseArea { anchors.fill: parent }
    Column {
        id: words
        anchors.centerIn: parent; width: parent.width - (card.quiet ? 56 : 108); spacing: card.quiet ? 10 : 20
        Text { width: parent.width; text: W.reveal.title; color: show.pal.fg; font.family: show.hud; font.pixelSize: card.quiet ? 27 : 62; font.weight: Font.Bold; horizontalAlignment: card.quiet ? Text.AlignLeft : Text.AlignHCenter }
        Text { width: card.quiet ? parent.width : Math.min(parent.width, 560); anchors.horizontalCenter: parent.horizontalCenter; text: W.reveal.body; wrapMode: Text.WordWrap; lineHeight: 1.2; color: show.mix(show.pal.fg, show.pal.muted, .15); font.family: show.face; font.pixelSize: card.quiet ? 15 : 21; horizontalAlignment: card.quiet ? Text.AlignLeft : Text.AlignHCenter }
        Row {
            spacing: card.quiet ? 8 : 14; topPadding: card.quiet ? 2 : 8; anchors.horizontalCenter: parent.horizontalCenter
            Repeater { model: W.reveal.buttons; Btn { required property string modelData; required property int index; label: modelData; look: 0; lead: index === 0; size: card.quiet ? 13.5 : 16.5; implicitHeight: card.quiet ? 36 : 48; onActivated: show.answer(["got", "knew", "quiet"][index]) } }
        }
    }
    Component.onCompleted: if (!quiet && !show.calm) land.start()
    ParallelAnimation {
        id: land
        NumberAnimation { target: card; property: "opacity"; from: 0; to: 1; duration: 150 }
        SpringAnimation { target: card; property: "scale"; from: .82; to: 1; spring: 3; damping: .22; epsilon: .002 }
    }
}
