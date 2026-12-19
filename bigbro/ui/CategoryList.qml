import QtQuick
import QtQuick.Controls
import qs

// One picture at a time. The worker owns the list, time of the interruption,
// and the original setting. This player only reports what is on screen.
Item {
    id: panel
    required property var session
    readonly property var card: session.view
    readonly property var item: card.listing || ({})
    readonly property var art: item.picture || ({})
    readonly property var colors: art.swatches || []
    readonly property bool deck: colors.length > 0
    readonly property bool paused: !!item.playing && session.listPaused && !session.waiting
    readonly property bool compact: height < 405
    readonly property color light: item.active ? Theme.good : Theme.bright
    readonly property int gap: compact ? 6 : 10
    function button(role) {
        return (card.choices || []).find(c => c.role === role)
    }
    function choose(row) {
        if (row) session.send({type: "choose", id: row.id})
    }
    component Key: Action {
        required property string role
        property bool stoppedHere: false
        readonly property var info: panel.button(role)
        readonly property bool resume: role === "stop" && panel.paused && !stoppedHere
        visible: !!info
        enabled: !panel.session.waiting && !!info
        text: resume ? Theme.w.listResume : info?.text || ""
        glyph: resume ? "player-play" : info?.icon || ""
        onPressed: {
            stoppedHere = role === "stop" && !panel.paused
            panel.session.interruptList()
        }
        onCanceled: stoppedHere = false
        onTriggered: {
            if (role === "pick") panel.session.send(panel.session.listEvent("list-pick"))
            else if (resume) panel.session.send(panel.session.listEvent("list-resume"))
            else panel.choose(info)
            stoppedHere = false
        }
    }

    Action {
        id: back
        x: -11
        quiet: true
        glyph: "left"
        tint: Theme.secondary
        text: Theme.w.back || ""
        enabled: !panel.session.waiting
        onPressed: panel.session.interruptList()
        onTriggered: panel.session.send({type: "home"})
    }
    Ink {
        x: back.width + 2
        width: parent.width - x
        height: back.height
        horizontalAlignment: Text.AlignRight
        color: Theme.secondary
        text: ((Theme.w.listUsing || "") + "  " + (panel.item.now || ""))
        font.pixelSize: 14
    }
    Ink {
        id: category
        y: back.height + panel.gap
        width: parent.width - counter.width - 14
        text: (panel.item.category || "").toUpperCase()
        small: true
        color: panel.light
    }
    Ink {
        id: counter
        anchors.right: parent.right
        anchors.verticalCenter: category.verticalCenter
        color: Theme.secondary
        text: (panel.paused ? Theme.w.listPaused + "  ·  " : "") + (panel.item.position || "")
        font.pixelSize: 13
        font.weight: Font.DemiBold
    }
    Ink {
        id: name
        y: category.y + category.height + 4
        width: parent.width
        text: panel.item.id ? panel.card.title : ""
        font.pixelSize: panel.compact ? 21 : 25
        minimumPixelSize: 15
        fontSizeMode: Text.Fit
        font.weight: Font.DemiBold
        font.letterSpacing: -0.5
        Accessible.name: panel.item.id ? panel.card.spoken : ""
    }
    Rectangle {
        id: picture
        y: name.y + name.height + panel.gap
        width: parent.width
        height: Math.max(54, caption.y - y - timeline.height - 2 * panel.gap)
        radius: 12
        color: Theme.alpha(panel.light, 0.05)
        border.color: Theme.alpha(panel.light, pickHover.hovered ? 1 : 0.5)
        // Decode one item ahead at exactly the size the visible image uses.
        // The foreground uses the cached image in the same frame as its name.
        Repeater {
            model: 2
            Item {
                id: slot
                required property int index
                readonly property var art: index ? panel.card.nextPicture || ({}) : panel.art
                readonly property bool deck: !!art.swatches?.length
                anchors.fill: parent
                visible: index === 0
                Image {
                    visible: slot.deck
                    anchors.fill: parent
                    anchors.margins: 5
                    anchors.bottomMargin: 16
                    source: slot.deck ? slot.art.image : ""
                    sourceSize.width: 840
                    fillMode: Image.PreserveAspectCrop
                    mipmap: true
                    asynchronous: slot.index === 1
                }
                SettingSample {
                    id: sample
                    anchors.fill: parent
                    anchors.margins: 7
                    sample: slot.deck ? ({}) : slot.art
                    immediate: slot.index === 0
                }
                Ink {
                    visible: !slot.deck && !sample.visible
                    anchors.centerIn: parent
                    width: parent.width - 24
                    horizontalAlignment: Text.AlignHCenter
                    text: panel.item.id ? panel.card.title : ""
                    font.pixelSize: 28
                    font.weight: Font.DemiBold
                    color: panel.light
                }
            }
        }
        Row {
            visible: panel.deck
            x: 8; y: parent.height - 11
            width: parent.width - 16
            spacing: 3
            Repeater {
                model: panel.colors
                Rectangle {
                    required property string modelData
                    width: (parent.width - (panel.colors.length - 1) * 3) / Math.max(1, panel.colors.length)
                    height: 5
                    radius: 2.5
                    color: modelData
                }
            }
        }
        HoverHandler {
            id: pickHover
            cursorShape: Qt.PointingHandCursor
        }
        TapHandler {
            enabled: !panel.session.waiting && !panel.item.active
            onPressedChanged: if (pressed) panel.session.interruptList()
            onTapped: panel.session.send(panel.session.listEvent("list-pick"))
        }
    }
    Row {
        id: timeline
        y: picture.y + picture.height + panel.gap
        width: parent.width
        height: 4
        spacing: 5
        Repeater {
            model: panel.item.count || 0
            Rectangle {
                required property int index
                width: (timeline.width - (panel.item.count - 1) * timeline.spacing) / panel.item.count
                height: 4; radius: 2
                color: index === panel.item.index ? panel.light
                       : Theme.alpha(panel.light, index < panel.item.index ? 0.42 : 0.14)
            }
        }
    }
    Ink {
        id: caption
        anchors.bottom: pick.top
        anchors.bottomMargin: panel.gap
        width: parent.width
        height: panel.compact ? 39 : 53
        text: panel.card.prompt || panel.card.body || ""
        wrapMode: Text.Wrap
        maximumLineCount: panel.compact ? 2 : 3
        verticalAlignment: Text.AlignVCenter
        font.pixelSize: panel.compact ? 14 : 15
        color: Theme.secondary
    }
    Key {
        id: pick
        role: "pick"
        anchors.bottom: controls.top
        anchors.bottomMargin: panel.gap
        width: parent.width - playback.width - 10
        height: panel.compact ? 35 : 41
        enabled: !panel.session.waiting && !panel.item.active
        solid: true
        tint: panel.light
        text: panel.session.waiting ? Theme.w.listWorking || "" : panel.item.active ? Theme.w.listCurrent || "" : info?.text || ""
    }
    Key {
        id: playback
        role: panel.item.playing ? "stop" : panel.item.phase === "more" ? "more"
              : panel.item.phase === "finished" ? "again" : "resume"
        anchors.right: parent.right
        anchors.top: pick.top
        height: pick.height
        width: Math.max(108, implicitWidth)
    }
    Row {
        id: controls
        anchors.bottom: parent.bottom
        width: parent.width
        spacing: 2
        height: 34
        Repeater {
            model: ["back", "slower", "skip", "undo"].filter(r => panel.button(r))
            Key {
                required property string modelData
                role: modelData
                width: (controls.width - Math.max(0, options.count - 1) * controls.spacing) / Math.max(1, options.count)
                height: controls.height
                quiet: true
                tint: modelData === "undo" ? Theme.bright : Theme.secondary
                glyph: width >= 113 ? info?.icon || "" : ""
            }
            id: options
        }
    }
}
