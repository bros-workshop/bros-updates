import QtQuick
import qs

// One answer, large enough to read from the couch. The full card comes back with the first key.
Item {
    id: couch
    required property var session
    readonly property var card: session.view
    readonly property bool review: !!card.review
    readonly property bool home: card.kind === "home" || !card.title
    readonly property bool busy: session.decoding || session.waiting
    readonly property real fit: Math.min(1, height / 520, width / 1000)
    readonly property color accent: review || card.partial || session.talkError ? Theme.amber : card.kind === "result" ? Theme.good : Theme.bright
    readonly property var picks: session.picks
    readonly property var hands: session.hands
    readonly property bool padPicks: !!hands && picks.length > 1
    function focusApproval() { if (approve.enabled) approve.forceActiveFocus(Qt.TabFocusReason) }
    Ink {
        id: heard
        width: parent.width
        height: 44
        font.pixelSize: 28
        elide: Text.ElideLeft
        color: couch.session.listening ? Theme.amber : Theme.secondary
        text: couch.session.listening && couch.session.transcript ? couch.session.transcript
              : couch.session.request ? "“" + couch.session.request + "”" : ""
    }
    Rectangle {
        visible: couch.review
        anchors.fill: parent
        anchors.topMargin: heard.height + 10
        anchors.leftMargin: -13; anchors.rightMargin: -13
        radius: 22
        color: Theme.alpha(Theme.amber, 0.05)
        border.color: Theme.alpha(Theme.amber, 0.65)
    }
    Column {
        id: words
        x: couch.review ? 16 : 0
        y: heard.height + (couch.review ? 26 : 14)
        width: parent.width - 2*x
        spacing: 16
        opacity: couch.busy ? 0.45 : 1
        Behavior on opacity { enabled: !Theme.calm; NumberAnimation { duration: 140 } }
        Ink {
            width: parent.width
            text: couch.session.talkError || (couch.home ? Theme.w.couchReady : couch.card.title) || ""
            font.pixelSize: Math.round((text.length <= 22 ? 84 : text.length <= 60 ? 62 : 46) * couch.fit)
            font.weight: Font.DemiBold
            font.letterSpacing: -1.5
            lineHeight: 0.98
            color: couch.card.kind === "result" && !couch.session.talkError ? Theme.good : Theme.ink
            wrapMode: Text.Wrap
            maximumLineCount: 3
        }
        Row {
            visible: couch.review && !!couch.card.source && !!couch.card.target
            spacing: 24
            Ink { text: couch.card.source || ""; font.pixelSize: 44; color: Theme.secondary }
            Ink { icon: "arrows-right"; font.pixelSize: 40; color: Theme.amber; height: parent.height }
            Ink { text: couch.card.target || ""; font.pixelSize: 44; font.weight: Font.DemiBold; color: Theme.amber }
        }
        Ink {
            visible: !!text && !couch.home && !(couch.review && couch.card.prompt) && !couch.session.talkError
            width: parent.width
            text: (couch.card.body || couch.card.detail || "").split("\n")[0]
            font.pixelSize: 32
            color: Theme.secondary
            wrapMode: Text.Wrap
            maximumLineCount: 2
        }
        Repeater {
            model: couch.picks
            Item {
                required property var modelData
                required property int index
                width: words.width
                height: 66
                Rectangle {
                    anchors.fill: parent
                    radius: 16
                    readonly property bool here: couch.padPicks && index === couch.session.picked
                    color: Theme.alpha(Theme.bright, here ? 0.16 : 0.06)
                    border.width: here ? 3 : 1
                    border.color: Theme.alpha(Theme.bright, here ? 0.9 : 0.18)
                }
                Ink {
                    x: 22; height: parent.height
                    text: index + 1
                    numeric: true
                    font.pixelSize: 34
                    color: Theme.bright
                }
                Action {
                    anchors.fill: parent
                    anchors.leftMargin: 48
                    row: true
                    zoom: 2.05
                    text: modelData.label || modelData.text
                    enabled: !couch.session.waiting
                    onTriggered: couch.session.send({type: "choose", id: modelData.id})
                }
                PadButton {
                    visible: couch.padPicks && index === couch.session.picked
                    anchors.right: parent.right
                    anchors.rightMargin: 74
                    anchors.verticalCenter: parent.verticalCenter
                    implicitWidth: 52
                    button: couch.hands?.yes || ({})
                    maker: couch.hands?.style || ""
                    held: visible && couch.session.held.hold === "yes"
                    milliseconds: couch.session.held.milliseconds || 700
                }
            }
        }
    }
    Ink {
        id: prompt
        x: words.x
        anchors.bottom: couch.review ? buttons.top : parent.bottom
        anchors.bottomMargin: couch.review ? 14 : 2
        width: words.width
        text: couch.home ? "" : couch.card.prompt || ""
        font.pixelSize: 30
        color: couch.review ? Theme.ink : Theme.bright
        wrapMode: Text.Wrap
        maximumLineCount: 2
    }
    Row {
        id: buttons
        visible: couch.review
        x: words.x
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 18
        spacing: 16
        Ink {
            visible: !!couch.hands
            height: 76
            rightPadding: 6
            text: Theme.w.padHold || ""
            font.pixelSize: 26
            color: Theme.secondary
        }
        PadButton {
            visible: !!couch.hands
            implicitWidth: 76
            button: couch.hands?.yes || ({})
            maker: couch.hands?.style || ""
            held: couch.session.held.hold === "yes"
            milliseconds: couch.session.held.milliseconds || 700
        }
        Action {
            id: approve
            zoom: 2
            enterOnly: true
            approval: true
            solid: true
            tint: Theme.amber
            enabled: couch.review && !couch.session.listening && !couch.session.decoding && !couch.session.waiting && !couch.session.failed
            text: (couch.session.applying ? Theme.w.working : couch.card.confirm) || ""
            onTriggered: couch.session.send({type: "approve", review: couch.card.review})
        }
        Item { visible: !!couch.hands; width: 10; height: 1 }
        PadButton {
            visible: !!couch.hands
            implicitWidth: 76
            button: couch.hands?.no || ({})
            maker: couch.hands?.style || ""
            held: couch.session.held.hold === "no"
            milliseconds: couch.session.held.milliseconds || 700
        }
        Action {
            zoom: 2
            tint: Theme.ink
            enabled: !couch.session.waiting
            text: Theme.w.couchNo || ""
            onTriggered: couch.session.send({type: "home"})
        }
    }
}
