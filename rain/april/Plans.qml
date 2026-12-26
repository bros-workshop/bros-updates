import QtQuick
import QtQuick.Effects
import "words.js" as W

// The last card. Three columns, rigged. The gray one is the desktop they already have, and picking it ends the joke.
Card {
    id: card
    name: "pop-up-limit"
    readonly property real room: show.height - show.barHeight - 16
    readonly property bool roomy: room >= 930 && show.width >= 1220
    readonly property var m: roomy ? {w: 1180, h: 900, names: 300, side: 250, mid: 340, lip: 20, top: 110, head: 150, row: 35, type: 17}
                                   : {w: 960, h: 690, names: 250, side: 200, mid: 280, lip: 14, top: 76, head: 104, row: 27, type: 14}
    readonly property real fit: Math.min(1, room / (m.h + 2 * m.lip), (show.width - 24) / (m.w + 8))
    look: 1; stays: true; wants: m.w; own: m.h; width: m.w; full: fit
    // As low as the button that works allows. That one never moves, so this one makes room.
    readonly property real above: Math.max(show.barHeight + 8 + m.lip * fit, Math.min(show.barHeight + 8 + (room - m.h * fit) / 2, show.height - 66 - (m.lip + m.h) * fit))
    readonly property real edge: (show.width - m.w * fit) / 2
    x: (show.width - m.w) / 2; y: above - m.h * (1 - fit) / 2
    Component.onCompleted: if (show.pet) show.pet.beside(card)
    property int sold: 0
    property real alone: 0
    property bool homely: false                 // the pointer rests on the Free column
    readonly property bool soldOut: sold >= 3
    readonly property point decline: Qt.point(no.x + no.width / 2, no.y + no.height / 2)
    function buy(button) {
        touch(); alone = 0
        if (soldOut || button.told) return
        button.told = W.truth.buy; ++sold; back.which = button; back.restart()
    }
    Timer { id: back; property var which; interval: 500 / show.speed; onTriggered: { which.told = ""; show.buy() } }
    function dismiss() { touch(); show.finish("declined") }
    Connections {
        target: show
        function onTouchedChanged() { card.alone = 0 }
        function onBeat(dt) {
            if (show.performing > 0) return
            card.alone += dt
            if (card.alone >= 10 && !asked.running && !card.called) { card.called = true; if (!(show.pet && show.pet.fetch(card))) press() }
        }
    }
    property bool called: false
    function press() { no.pressed = true; asked.restart() }
    Timer { id: asked; interval: 450 / show.speed; onTriggered: card.dismiss() }

    component Cell: Item {
        id: cell
        property string words: ""
        property bool loud: false
        property bool home: false
        readonly property bool check: words[0] === "✓"
        readonly property bool none: words === "–"
        readonly property string rest: check ? words.slice(2) : none ? "" : words
        height: card.m.row
        Row {
            anchors.centerIn: parent; spacing: 7
            Text { visible: cell.check; anchors.verticalCenter: parent.verticalCenter; text: "✓"; color: cell.loud ? "#00a651" : cell.home ? show.mix("#45da72", "#ffffff", .1) : "#8c8a96"; font.pixelSize: card.m.type * (cell.loud ? 1.35 : cell.home ? 1.2 : .95); font.weight: Font.Black }
            Rectangle { visible: cell.none; anchors.verticalCenter: parent.verticalCenter; width: 14; height: 2; color: cell.home ? show.pal.muted : "#c9c7d2" }
            Text { visible: cell.rest !== ""; anchors.verticalCenter: parent.verticalCenter; text: cell.rest; color: cell.loud ? "#2a1200" : cell.home ? show.pal.fg : "#8c8a96"; font.family: show.face; font.pixelSize: card.m.type * (cell.loud ? 1 : .88); font.weight: cell.loud || cell.home ? Font.Bold : Font.Normal }
        }
    }
    component Column_: Item {
        id: plan
        property int which: 0
        property bool loud: which === 1
        property bool home: false
        readonly property var head: W.plans.heads[which]
        width: loud ? card.m.mid : card.m.side; y: card.m.top; height: card.m.head + 15 * card.m.row
        Column {
            y: loud ? card.m.head * .15 : card.m.head * .16; width: parent.width; spacing: card.roomy ? 5 : 2
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: plan.head[0]; color: plan.loud ? "#b3003c" : plan.home ? show.pal.accent : "#8c8a96"; font.family: plan.home ? show.hud : show.face; font.pixelSize: card.m.type * (plan.loud ? 1.75 : 1.3); font.weight: Font.Black }
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: plan.head[1]; color: plan.loud ? "#7a3a00" : plan.home ? show.pal.fg : "#a5a3ae"; font.family: show.face; font.pixelSize: card.m.type * .8 }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter; anchors.horizontalCenterOffset: plan.loud ? -20 : 0; spacing: 8
                Text { visible: plan.loud; anchors.bottom: price.bottom; text: W.plans.was; color: "#a06a4a"; font.family: show.face; font.pixelSize: card.m.type * 1.05; font.strikeout: true }
                Text { id: price; text: plan.head[2]; color: plan.loud ? "#d0002f" : plan.home ? show.pal.fg : "#8c8a96"; font.family: show.face; font.pixelSize: card.m.type * (plan.loud ? 1.6 : 1.2); font.weight: Font.Black }
            }
            Text { visible: !plan.loud; anchors.horizontalCenter: parent.horizontalCenter; text: plan.head[3]; color: plan.home ? show.pal.fg : "#a5a3ae"; font.family: show.face; font.pixelSize: card.m.type * .8 }
        }
        Column {
            y: card.m.head; width: parent.width
            Repeater { model: W.plans.rows; Cell { required property var modelData; width: plan.width; words: modelData[1 + plan.which]; loud: plan.loud; home: plan.home } }
        }
    }

    canvas: [
        Rectangle {
            id: sheet
            anchors.fill: parent; radius: 10; color: "#fbfaff"; border.width: 4; border.color: "#ff2d78"
            layer.enabled: !show.plain
            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "#000000"; shadowBlur: 1; shadowOpacity: .7; shadowVerticalOffset: 8; blurMax: 48; autoPaddingEnabled: true }
            Column {
                x: 28; y: card.roomy ? 20 : 12; width: card.m.names + card.m.side - (card.roomy ? 90 : 72); spacing: card.roomy ? 8 : 4
                Text { width: parent.width; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 14; text: W.plans.title; color: "#1c1930"; font.family: show.face; font.pixelSize: card.m.type * 1.75; font.weight: Font.Black }
                Text { width: parent.width; wrapMode: Text.WordWrap; text: W.plans.body(show.shown); color: "#5c5674"; font.family: show.face; font.pixelSize: card.m.type * .9 }
            }
            Repeater {
                model: 15
                Rectangle {
                    required property int index
                    x: 4; width: parent.width - 8; y: card.m.top + card.m.head + index * card.m.row; height: card.m.row; color: index % 2 ? "transparent" : "#f0edf8"
                    Text { x: 24; anchors.verticalCenter: parent.verticalCenter; text: W.plans.rows[parent.index][0]; color: "#4b4562"; font.family: show.face; font.pixelSize: card.m.type * .94; font.weight: Font.DemiBold }
                }
            }
        },
        Item {
            // The Free column in the Deck's own colors, for whoever goes looking.
            id: home
            x: card.m.names; y: card.m.top + 4; width: card.m.side; height: card.m.h - card.m.top - 14; opacity: card.homely ? 1 : 0
            Behavior on opacity { enabled: !show.calm; NumberAnimation { duration: 180 } }
            Edge { anchors.fill: parent; cut: 16; fill: show.mix(show.pal.bg, show.pal.surface, .35); doubleEdge: true; edgeWidth: 1.8; inset: 6 }
        },
        Column_ { which: 0; x: card.m.names; opacity: card.homely ? 0 : .75; Behavior on opacity { enabled: !show.calm; NumberAnimation { duration: 180 } } },
        Column_ { which: 0; home: true; x: card.m.names; opacity: card.homely ? 1 : 0; Behavior on opacity { enabled: !show.calm; NumberAnimation { duration: 180 } } },
        Column_ { which: 2; x: card.m.names + card.m.side + card.m.mid; opacity: .75 },
        Item {
            id: middle
            x: card.m.names + card.m.side; y: -card.m.lip; width: card.m.mid; height: card.m.h + 2 * card.m.lip
            Rectangle {
                id: gold
                anchors.fill: parent; radius: 16; border.width: 5; border.color: "#ff7a00"
                gradient: Gradient { GradientStop { position: 0; color: "#ffe14d" } GradientStop { position: .2; color: "#fff3b8" } GradientStop { position: .85; color: "#fff8d8" } GradientStop { position: 1; color: "#ffd84a" } }
                layer.enabled: !show.plain
                layer.effect: MultiEffect { id: glow; shadowEnabled: true; shadowColor: "#ff8a00"; shadowBlur: 1; shadowOpacity: .9; shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 54; autoPaddingEnabled: true }
                Repeater { model: 15; Rectangle { required property int index; x: 5; width: gold.width - 10; y: card.m.lip + card.m.top + card.m.head + index * card.m.row; height: card.m.row; color: index % 2 ? "transparent" : "#30ffb300" } }
                Item {
                    // The ribbon, across its top right corner.
                    anchors.fill: parent; clip: true
                    Rectangle { x: parent.width - 118; y: 24; width: 170; height: 26; rotation: 45; color: "#e0002e"; Text { anchors.centerIn: parent; text: W.plans.ribbon; color: "white"; font.family: show.face; font.pixelSize: 13; font.weight: Font.Black } }
                }
            }
            SequentialAnimation on scale { running: !show.calm; loops: Animation.Infinite; NumberAnimation { to: 1.012; duration: 1100; easing.type: Easing.InOutSine } NumberAnimation { to: 1; duration: 1100; easing.type: Easing.InOutSine } }
            Column_ { which: 1; y: card.m.top + card.m.lip }
            Burst {
                // Bigger numbers are better, so this one is the biggest.
                width: card.roomy ? 104 : 80; height: width; anchors.horizontalCenter: parent.right; anchors.horizontalCenterOffset: 4; y: card.m.lip + card.m.top + card.m.head * .52
                hue: "#e0002e"; words: W.plans.heads[1][3].replace(" ", "\n"); size: card.roomy ? 17 : 13.5; tilt: 10
            }
            Burst { width: card.roomy ? 104 : 84; height: width; x: -width * .42; y: -4; hue: "#6a3dff"; words: W.plans.sticker; size: card.roomy ? 14 : 11.5; tilt: -14 }
            Btn { id: get; anchors.horizontalCenter: parent.horizontalCenter; y: card.m.lip + card.m.top + card.m.head + 15 * card.m.row + 8; implicitHeight: card.roomy ? 58 : 44; look: .75; lead: true; tint: card.soldOut ? "#a5a3ae" : "#e0002e"; size: card.m.type * 1.35; breathe: !card.soldOut; label: card.soldOut ? W.plans.sold : W.plans.premium; onActivated: card.buy(this) }
        },
        Item {
            // Under Free: the way out, as small as these charts dare.
            id: no
            property bool pressed: false
            x: card.m.names; y: card.m.top + card.m.head + 15 * card.m.row; width: card.m.side; height: card.m.h - y - 6
            Rectangle { visible: no.pressed || out.containsMouse; anchors.centerIn: link; width: link.paintedWidth + 16; height: link.height + 8; radius: 5; color: show.alpha(show.pal.accent, no.pressed ? .5 : .22) }
            Text { id: link; y: card.roomy ? 14 : 6; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: W.plans.decline; color: card.homely ? show.pal.fg : "#77747f"; font.family: show.face; font.pixelSize: card.m.type * .86; font.underline: true }
            Text { anchors.top: link.bottom; anchors.topMargin: 5; x: 10; width: parent.width - 20; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; text: W.plans.warning; color: card.homely ? show.mix(show.pal.muted, show.pal.fg, .5) : "#8c8a96"; font.family: show.face; font.pixelSize: card.roomy ? 11 : 9.5 }
        },
        MouseArea {
            x: card.m.names; y: card.m.top; width: card.m.side; height: card.m.h - card.m.top; hoverEnabled: true; onContainsMouseChanged: card.homely = containsMouse
            MouseArea { id: out; x: 0; y: no.y - card.m.top; width: parent.width; height: link.height + 26; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onContainsMouseChanged: if (containsMouse) card.homely = true; onClicked: card.dismiss() }
        },
        Btn { x: card.m.names + card.m.side + card.m.mid + (card.m.side - width) / 2; y: no.y + 8; implicitHeight: 34; look: .5; size: card.m.type * .84; opacity: .65; label: card.soldOut ? W.plans.sold : W.plans.ultra; onActivated: card.buy(this) },
        Text { x: 28; y: no.y + (card.roomy ? 14 : 9); width: card.m.names - 36; text: W.plans.footnote; wrapMode: Text.WordWrap; color: "#77747f"; font.family: show.face; font.pixelSize: card.roomy ? 12 : 10.5 },
        Text { x: 28; y: no.y + (card.roomy ? 36 : 26); width: card.m.names - 40; text: W.plans.tiny; wrapMode: Text.WordWrap; color: "#9a97a5"; font.family: show.face; font.pixelSize: card.roomy ? 11 : 9.5 }
    ]
}
