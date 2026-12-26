import QtQuick
import QtQuick.Shapes
import Quickshell.Io
import "../adaptive" as A

// Talking to type, drawn: a letter, the sign and the key. It plays a few times by itself, and holding the mouse button
// holds the key. Nothing here opens the microphone. Below it, the speech kit, for as long as this PC doesn't have it.
Item {
    id: stage
    property var panel: null
    readonly property var app: panel?.app
    readonly property bool calm: !!app?.calm
    readonly property bool off: panel?.value("speakeasy.typing") === false
    readonly property var words: ["Hey,", "are", "we", "still", "on", "for", "tonight?"]
    readonly property color neon: "#5eeae8"
    readonly property string key: app?.page?.key || "Super+E"      // the person's own, from `bro speakeasy get`

    // One round, in seconds: the key goes down, the tube lights, the words come, the key comes up, the letter has them.
    readonly property var at: ({ down: .8, sign: 1, lit: 1.4, talk: 1.8, said: 4.2, up: 4.8, land: 5.3, end: 9 })
    property real clock: 0
    readonly property bool held: clock >= at.down && clock < at.up
    readonly property bool lit: clock >= at.lit && clock < at.up
    readonly property bool landed: clock >= at.land || calm && !hand.pressed && clock === 0
    readonly property int heard: clock < at.talk ? 0 : Math.min(words.length, 1 + Math.floor((clock - at.talk) / (at.said - at.talk) * words.length))
    readonly property string say: off ? "The key does nothing" : clock < at.down ? "Hold " + key : clock < at.lit ? "Wait for the light" : clock < at.up ? "Talk, then let go" : clock < at.land ? "One second" : "It’s in the box"

    NumberAnimation { id: show; target: stage; property: "clock"; from: 0; to: stage.at.end; duration: stage.at.end * 1000; loops: 3 }
    NumberAnimation { id: hold; target: stage; property: "clock"; from: stage.at.down; to: stage.at.said; duration: (stage.at.said - stage.at.down) * 1000 }
    NumberAnimation { id: land; target: stage; property: "clock"; from: stage.at.up; to: stage.at.end; duration: (stage.at.end - stage.at.up) * 1000 }
    function again() {
        show.stop()
        clock = 0
        if (!calm && !off && visible && panel) show.start()
    }
    onPanelChanged: again()
    onAppChanged: ask("status")     // a moment after the panel
    onVisibleChanged: { again(); if (visible) ask("status") }
    onCalmChanged: again()
    onOffChanged: again()
    MouseArea {
        id: hand
        anchors.fill: letter
        enabled: !stage.off
        cursorShape: Qt.PointingHandCursor
        activeFocusOnTab: true
        Accessible.role: Accessible.Button; Accessible.name: "Play it again"; Accessible.onPressAction: stage.again()
        Keys.onSpacePressed: stage.again()
        Keys.onReturnPressed: stage.again()
        onPressed: { show.stop(); land.stop(); hold.restart() }
        function up() {
            hold.stop()
            if (stage.clock >= stage.at.talk) land.restart()
            else stage.clock = 0
        }
        onReleased: up()
        onCanceled: up()
    }

    A.Prism { id: glass; anchors.fill: parent; beam: true }
    Item {
        id: letter
        readonly property bool roomy: height > 250
        readonly property bool tight: height < 160      // the keys sit beside the line, not under it
        x: glass.clear + 8; y: glass.clear + 8; width: parent.width - 2 * x; height: (card.visible ? card.y - 8 : parent.height - y) - y
        clip: true; opacity: stage.off ? .45 : 1
        Rectangle { anchors.fill: parent; radius: 8; color: "#e8121a2a"; border.width: hand.activeFocus ? 2 : 1; border.color: hand.activeFocus ? "#dbe6f4" : "#2b3b56" }
        A.Label { visible: letter.roomy; x: 20; y: 14; text: "New message"; font.pixelSize: 14; font.weight: Font.DemiBold; color: "#dbe6f4" }
        Repeater {
            model: letter.roomy ? [["To", "Sam"], ["Subject", "Tonight"]] : []
            Item {
                required property var modelData
                required property int index
                x: 20; y: 48 + index * 36; width: letter.width - 40; height: 32
                A.Label { height: parent.height; text: modelData[0]; font.pixelSize: 14; color: "#8396ae" }
                A.Label { x: 78; height: parent.height; text: modelData[1]; font.pixelSize: 14 }
                Rectangle { width: parent.width; height: 1; anchors.bottom: parent.bottom; color: "#26344c" }
            }
        }
        A.Label {
            id: text
            x: 20; y: letter.roomy ? 140 : 14; height: 24; font.pixelSize: 17
            text: stage.landed ? stage.words.join(" ") : ""
        }
        Rectangle {
            id: caret
            x: text.x + text.width + 1; y: text.y + 3; width: 2; height: 19; color: "#ecf8ff"
            opacity: stage.held || stage.calm ? 1 : Math.floor(stage.clock * 2) % 2 ? .15 : 1
        }
        // The sign, as speakeasy/src/sign.c draws it.
        Item {
            id: sign
            readonly property bool shown: stage.clock >= stage.at.sign && stage.clock < stage.at.land + .15
            x: text.x - 6; y: text.y + 32 - (shown ? 0 : 5); height: 38
            width: Math.min(letter.width - 28, 40 + (said.text ? said.implicitWidth + 16 : 0))
            opacity: shown ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 130 } }
            Behavior on y { NumberAnimation { duration: 130 } }
            Behavior on width { enabled: sign.shown; NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
            Shape {
                id: facet
                readonly property real w: width - .5
                readonly property real h: height - .5
                anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: 1; strokeColor: Qt.alpha(stage.neon, stage.lit ? .8 : .3)
                    fillGradient: LinearGradient {
                        x2: Math.min(150, facet.width)
                        GradientStop { position: 0; color: stage.lit ? "#f51a4a55" : "#f514202f" }
                        GradientStop { position: 1; color: "#f50d1119" }
                    }
                    startX: 9; startY: .5
                    PathLine { x: facet.w - 4; y: .5 }
                    PathQuad { x: facet.w; y: 4.5; controlX: facet.w; controlY: .5 }
                    PathLine { x: facet.w; y: facet.h - 9 }
                    PathLine { x: facet.w - 9; y: facet.h }
                    PathLine { x: 4.5; y: facet.h }
                    PathQuad { x: .5; y: facet.h - 4; controlX: .5; controlY: facet.h }
                    PathLine { x: .5; y: 9 }
                    PathLine { x: 9; y: .5 }
                }
            }
            Item {
                id: tube
                readonly property color c: stage.lit ? Qt.lighter(stage.neon, 1.25) : "#4b5f78"
                x: 13; y: 9; width: 12; height: 20
                Rectangle { anchors.centerIn: parent; width: 26; height: 34; radius: 13; color: stage.neon; opacity: stage.lit ? .1 + .08 * Math.abs(Math.sin(stage.clock * 7)) : 0 }
                Shape {
                    anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        strokeWidth: 2.6; strokeColor: tube.c; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                        PathSvg { path: "M0,0 Q5,.5 6,4.5 L6,15.5 Q5,19.5 0,20 M12,0 Q7,.5 6,4.5 M6,15.5 Q7,19.5 12,20" }
                    }
                }
            }
            A.Label { id: said; x: 38; height: parent.height; width: parent.width - 48; font.pixelSize: 15; elide: Text.ElideLeft; text: stage.lit && !stage.heard ? "Listening…" : stage.words.slice(0, stage.heard).join(" "); color: stage.heard ? "#ecf8ff" : "#8fa7c0" }
            Rectangle {
                visible: stage.clock >= stage.at.up; width: 70; height: 1.6; y: parent.height - 2; radius: 1; color: "white"
                x: 6 + Math.max(0, parent.width - 82) * Math.max(0, Math.min(1, (stage.clock - stage.at.up) / (stage.at.land - stage.at.up)))
            }
        }
        Row {
            x: letter.tight ? letter.width - width - 14 : 20; y: letter.tight ? 12 : letter.height - height - 14; height: 34; spacing: 7
            Repeater {
                model: stage.key.split("+")
                Rectangle {
                    required property string modelData
                    width: modelData.length > 1 ? 62 : 34; height: 32; radius: 6; y: stage.held ? 2 : 0
                    color: stage.held ? "#1d4a56" : "#1b2940"; border.width: 1; border.color: stage.held ? stage.neon : "#3b5070"
                    A.Label { anchors.fill: parent; horizontalAlignment: Text.AlignHCenter; text: modelData; font.pixelSize: 14; font.weight: Font.DemiBold; color: stage.held ? "#fff" : "#c9d8ea" }
                }
            }
            A.Label { height: 32; leftPadding: 8; text: stage.say; font.pixelSize: 15; color: "#b9cadd" }
        }
    }

    // The speech kit. Its job runs on its own (speakeasy/kit.py), so closing this page changes nothing.
    property var kit: null
    property bool had: true     // nothing arrived since the page opened
    readonly property bool here: kit?.state === "ready"
    readonly property var job: here && kit.other && kit.other.state !== "none" ? kit.other : kit      // what the card is about: the first kit, or the other one
    readonly property bool busy: ["getting", "waiting", "checking"].includes(job?.state)
    readonly property bool full: kit?.have === "full"
    readonly property bool choosing: here && job === kit       // nothing on its way: the other kit is one button
    function mb(count) { return Math.round(count / 1e6) + " MB" }
    function ask(verb) {
        if (!app || kitJob.running) { if (verb !== "status") later.verb = verb; return }
        kitJob.command = ["python3", "-IB", app.rootPath + "/speakeasy/kit.py", verb]
        kitJob.running = true
    }
    Process {
        id: kitJob
        stdout: SplitParser {
            onRead: line => {
                try { stage.kit = JSON.parse(line) } catch (e) { return }
                if (!stage.here || stage.busy) stage.had = false
            }
        }
        onExited: if (later.verb) { const verb = later.verb; later.verb = ""; stage.ask(verb) }
    }
    Timer {
        id: later
        property string verb: ""
        interval: stage.busy ? 400 : 3000; repeat: true
        running: stage.visible && !!stage.kit && (!stage.here || stage.busy)
        onTriggered: stage.ask("status")
    }
    Item {
        id: card
        readonly property bool slim: stage.choosing && stage.full && stage.had       // the way back, for a PC that has it all
        visible: !!stage.kit
        x: letter.x; width: letter.width; height: slim ? 36 : 62; y: parent.height - glass.clear - 8 - height
        Rectangle { anchors.fill: parent; radius: 8; color: "#f00f1a2c"; border.width: 1; border.color: Qt.alpha(stage.neon, .35) }
        Rectangle {
            visible: stage.job?.done > 0
            x: 1; anchors.bottom: parent.bottom; anchors.bottomMargin: 1; height: 4; radius: 2; color: stage.neon
            width: (parent.width - 2) * Math.min(1, (stage.job?.done || 0) / Math.max(1, stage.job?.total || 1))
            Behavior on width { NumberAnimation { duration: 380 } }
        }
        Column {
            x: 16; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 32 - (get.visible ? get.width + 12 : 0); spacing: 3
            A.Label {
                visible: !card.slim
                width: parent.width; font.pixelSize: 15; font.weight: Font.DemiBold
                text: stage.choosing && stage.had && !stage.full ? "The full speech kit has sharper ears" : ({ ready: "The speech kit is here", none: "Typing by voice needs a speech kit", paused: "The speech kit is partway here", failed: "The speech kit stopped",
                         waiting: "Waiting for the connection", checking: "Checking the speech kit" })[stage.job?.state] || "Getting the speech kit"
            }
            A.Label {
                width: parent.width; font.pixelSize: 13; color: "#a9bcd2"
                text: !stage.kit ? "" : stage.choosing && !stage.had ? "Hold " + stage.key + " in any text box and talk."
                    : stage.choosing ? stage.full ? "The small speech kit is " + stage.mb(stage.kit.other?.total) + ". Big Bro can’t hear with it."
                        : stage.mb(stage.kit.other?.total) + ", more memory as you talk. Big Bro hears with it."
                    : stage.job.state === "failed" ? stage.job.say : stage.job.state === "none" ? stage.mb(stage.job.total) + ", once."
                    : stage.mb(stage.job.done) + " of " + stage.mb(stage.job.total)
            }
        }
        A.Chip {
            id: get
            visible: !stage.choosing || stage.had
            anchors.right: parent.right; anchors.rightMargin: card.slim ? 5 : 14; anchors.verticalCenter: parent.verticalCenter
            width: 104; height: card.slim ? 26 : 36; size: card.slim ? 13 : 14; primary: !stage.busy && !(stage.choosing && stage.full); accent: stage.neon
            text: stage.busy ? "Stop" : ({ paused: "Keep going", failed: "Try again" })[stage.job?.state] || (stage.choosing && stage.full ? "Use small" : "Get it")
            onClicked: stage.ask(stage.busy ? "stop" : (stage.here ? stage.kit.other : stage.kit).kit)
        }
    }
}
