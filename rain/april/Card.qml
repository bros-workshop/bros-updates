import QtQuick
import QtQuick.Effects
import "words.js" as W

// One fake card. `look` runs from 0, a perfect house dialog, to 1, the kind of pop-up that has a starburst.
Item {
    id: card
    property string name: ""
    property real look: .3
    property real born: 0
    property bool counts: true                  // a full card, one of the four that fit
    property bool stays: false                  // it doesn't give up by itself
    property bool answered: false               // the next beat may come
    property bool leaving: false
    property bool finished: false
    property string parting: ""
    property string said: ""                    // shown in place of everything else, on the way out
    property string badge: ""
    property real untouched: 0
    property real wants: 440                    // its width, where there is room
    property var spot: [.5, .45]                // where its middle goes, as parts of the free screen
    property string title: ""
    property string body: ""
    property string tiny: ""
    property var link: null                     // [words, section of the terms]
    property var buttons: []                    // [label, kind]
    property int primary: 0
    property bool sparkle: false
    property real own: 0                        // a card that draws itself: its height. What it draws goes in `canvas`
    property alias canvas: canvasItem.data
    property var hues: show.rainbow
    property real edge: 1.6
    property real shift: 0
    property real full: 1                       // its size on this screen
    property color tint: show.loud[Math.abs(name.length * 7) % show.loud.length]
    default property alias content: slot.data
    readonly property bool house: look < .2
    readonly property color ink: house ? show.pal.fg : "#1c1930"
    readonly property color dim: house ? show.mix(show.pal.muted, show.pal.fg, .35) : "#6d6885"
    readonly property bool solid: opacity > .3
    readonly property real pad: (house ? 34 : 26)
    readonly property alias column: column
    readonly property alias frameItem: frame
    signal ignored(real seconds)                // once a second while nobody touches it
    signal pressed(string kind, var button)

    width: Math.min(wants, (show.width - 32) / scale)
    height: own || column.height + 2 * pad - (house ? 4 : 6)
    x: Math.round(Math.max(16, Math.min(show.width - width - 16, spot[0] * show.width - width / 2)))
    y: Math.round(Math.max(show.ceiling + 12, Math.min(show.height - height - 16, show.barHeight + spot[1] * (show.height - show.barHeight) - height / 2)))
    property bool settled: false
    Timer { interval: 350; running: true; onTriggered: card.settled = true }
    Behavior on y { enabled: card.settled && !show.calm; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
    transformOrigin: Item.Center; scale: full
    Component.onCompleted: { if (counts) show.came(card); if (!show.calm) enter.start(); else opacity = 1 }
    Component.onDestruction: if (counts) show.went(card)
    opacity: show.calm ? 1 : 0
    ParallelAnimation {
        id: enter
        NumberAnimation { target: card; property: "opacity"; from: 0; to: 1; duration: 160 }
        SpringAnimation { target: card; property: "scale"; from: (card.house ? .92 : .8) * card.full; to: card.full; spring: 3.4; damping: card.house ? .26 : .19; epsilon: .002 }
    }

    // ---- answers
    function touch() { untouched = 0; show.touch() }
    function dismiss() {                        // the X, or a decline
        touch()
        if (leaving) return
        show.closedByHand(card)
        leave()
    }
    function press(button, kind) {
        touch()
        if (leaving || held.running) return
        if (kind === "no") return dismiss()
        if (!W.truth[kind]) return pressed(kind, button)
        button.told = W.truth[kind]
        answered = true
        held.restart()
    }
    Timer { id: held; interval: 500 / show.speed; onTriggered: card.leave() }
    function giveUp() {
        if (leaving || said !== "") return
        said = parting || show.anyParting()
        answered = true
        farewell.restart()
    }
    Timer { id: farewell; interval: 1500 / show.speed; onTriggered: card.leave() }
    function leave() {
        if (leaving) return
        leaving = answered = true
        if (show.calm) destroy(); else exit.start()
    }
    SequentialAnimation {
        id: exit
        ParallelAnimation {
            NumberAnimation { target: card; property: "opacity"; to: 0; duration: 140; easing.type: Easing.InQuad }
            NumberAnimation { target: card; property: "scale"; to: .94 * card.full; duration: 140; easing.type: Easing.InQuad }
        }
        ScriptAction { script: card.destroy() }
    }
    property int second: 0
    Connections {
        target: show
        function onBeat(dt) {
            if (card.leaving || card.said !== "" || held.running) return
            if (show.performing > 0 && show.field !== card) return
            card.untouched += dt
            const whole = Math.floor(card.untouched)
            if (whole !== card.second) { card.second = whole; if (whole > 0) card.ignored(whole) }
            if (!card.stays && card.untouched >= 12) card.giveUp()
        }
    }

    // ---- the frame
    HoverHandler { onPointChanged: card.untouched = Math.min(card.untouched, 4) }
    MouseArea { anchors.fill: parent; onPressed: { show.touch(); show.leaveField(); card.untouched = 0 } }   // clicks don't fall through
    Item {
        id: frame
        anchors.fill: parent; visible: !card.own
        Loader {
            anchors.fill: parent
            sourceComponent: card.house ? glass : paper
        }
        Component {
            id: glass
            Edge {
                fill: show.alpha(show.mix(show.pal.bg, show.pal.surface, .35), .93); doubleEdge: true; edgeWidth: card.edge; hues: card.hues; shift: card.shift
                layer.enabled: !show.plain
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: show.pal.accent; shadowBlur: 1; shadowOpacity: .55; shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 48; autoPaddingEnabled: true }
                Image { anchors.fill: parent; anchors.margins: 3; source: show.asset("grain.png"); fillMode: Image.Tile; opacity: .45 }
                Image { anchors.fill: parent; anchors.margins: 2; source: show.asset("scanlines.png"); fillMode: Image.Tile; smooth: false; opacity: .05 }
            }
        }
        Component {
            id: paper
            Rectangle {
                radius: 24 * (1 - card.look)
                color: show.mix("#faf9ff", "#ffef8a", Math.max(0, card.look - .5) * 1.7)
                border.width: card.look > .45 ? 2 + 4 * (card.look - .45) : 0; border.color: card.tint
                layer.enabled: !show.plain
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: card.look > .45 ? card.tint : "#000000"; shadowBlur: 1; shadowOpacity: .6; shadowHorizontalOffset: 0; shadowVerticalOffset: 6; blurMax: 40; autoPaddingEnabled: true }
                Rectangle {
                    // A stripe of brand, for a brand that has none.
                    visible: card.look > .25; width: parent.width - 2 * parent.border.width; height: 6 + 6 * card.look; x: parent.border.width; y: parent.border.width
                    topLeftRadius: parent.radius; topRightRadius: parent.radius
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: card.tint }
                        GradientStop { position: 1; color: show.loud[(show.loud.indexOf(String(card.tint)) + 2 + show.loud.length) % show.loud.length] }
                    }
                }
            }
        }
    }
    Item { id: canvasItem; anchors.fill: parent }
    Column {
        id: column
        visible: !card.own
        x: card.pad; y: card.pad - (card.house ? 6 : 0)
        width: card.width - 2 * card.pad
        spacing: 12
        Item {
            width: parent.width; height: Math.max(heading.height, 24)
            Sparkle { id: star; visible: card.sparkle; width: 24; height: 24; y: 3 }
            Text {
                id: heading
                x: card.sparkle ? 32 : 0; width: parent.width - x - 34
                text: card.title; wrapMode: Text.WordWrap; color: card.ink; font.family: show.face; font.pixelSize: card.house ? 24 : 21; font.weight: Font.Bold
                lineHeight: 1.05
            }
        }
        Text {
            visible: card.said !== ""
            width: parent.width; text: card.said; wrapMode: Text.WordWrap; color: card.ink; font.family: show.face; font.pixelSize: 17
            topPadding: 6; bottomPadding: 10
        }
        Text {
            id: words
            visible: card.said === "" && text !== ""
            width: parent.width; text: card.body; wrapMode: Text.WordWrap; color: show.mix(card.ink, card.dim, card.house ? .15 : .35); font.family: show.face; font.pixelSize: 15; lineHeight: 1.18
            textFormat: text.indexOf("<font") >= 0 ? Text.StyledText : Text.PlainText
        }
        Item {
            id: slot
            visible: card.said === "" && childrenRect.height > 0
            width: parent.width; height: childrenRect.height
        }
        Flow {
            visible: card.said === "" && card.buttons.length > 0
            width: parent.width; spacing: 10; topPadding: 4
            Repeater {
                model: card.buttons
                Btn {
                    required property var modelData
                    required property int index
                    maximum: column.width
                    label: modelData[0]; kind: modelData[1]; lead: index === card.primary; look: card.look; tint: card.house ? show.pal.accent : card.tint; hues: card.hues
                    onActivated: card.press(this, kind)
                }
            }
        }
        Text {
            visible: card.said === "" && card.link !== null
            width: parent.width; wrapMode: Text.WordWrap
            text: card.link ? card.link[0] : ""; color: card.house ? show.pal.accent : show.mix(card.tint, "#1c1930", .35); font.family: show.face; font.pixelSize: 12; font.underline: true
            MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.PointingHandCursor; onClicked: { card.touch(); show.openTerms(card.link[1]) } }
        }
        Text {
            visible: card.said === "" && text !== ""
            width: parent.width; text: card.tiny; wrapMode: Text.WordWrap; color: card.dim; opacity: .9; font.family: show.face; font.pixelSize: 11
        }
    }
    Close { z: 5; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: card.house ? 16 : 14 + 4 * card.look; ink: card.dim; onActivated: card.dismiss() }

    Rectangle {
        // The AI has reached this one too.
        visible: card.badge !== ""; anchors.right: parent.right; anchors.bottom: parent.top; anchors.bottomMargin: -13; anchors.rightMargin: 44
        width: tag.width + 34; height: 26; radius: 13; rotation: 3; color: "#6a3dff"; border.color: "white"; border.width: 2
        Sparkle { x: 9; anchors.verticalCenter: parent.verticalCenter; width: 14; height: 14; plain: true }
        Text { id: tag; x: 27; anchors.verticalCenter: parent.verticalCenter; text: card.badge; color: "white"; font.family: show.face; font.pixelSize: 12; font.weight: Font.Bold }
        scale: visible ? 1 : 0
        Behavior on scale { enabled: !show.calm; SpringAnimation { spring: 5; damping: .22 } }
    }
}
