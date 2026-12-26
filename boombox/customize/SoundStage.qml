import QtQuick
import "../../studio/ui/adaptive" as A

// A sound file of your own. When it is longer than the event, drag over the part that should play.
Item {
    id: stage
    required property var studio
    required property var option
    // The file, and for a long one the second it starts at: /home/me/song.mp3#t=42.5
    required property var candidate
    property bool resting: false
    signal picked(var value)
    readonly property bool ready: true

    readonly property var parts: /^(.+)#t=([\d.]+)$/.exec(candidate || "")
    readonly property string file: parts ? parts[1] : String(candidate || "")
    readonly property bool saved: String(candidate || "") === String(option.current || "")
    property var sample: ({})
    property var job: null
    readonly property bool drawn: !!sample.outline
    readonly property bool cut: drawn && sample.cut
    readonly property real length: sample.length || 0
    readonly property real start: !drawn ? 0 : cut && parts ? Math.max(0, Math.min(Number(parts[2]), sample.seconds - length)) : sample.first
    // The close-up shows the part with some room on both sides.
    readonly property real span: cut ? Math.min(sample.seconds, length * 7) : sample.seconds || 1
    property real edge: 0
    property bool settled: false // The close-up slides within one song. Another file starts in its own place.
    Behavior on edge { enabled: stage.settled && !stage.studio.calm; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

    function look() {
        if (job?.running)
            job.signal(15);
        job = null;
        settled = false;
        sample = {};
        if (!file)
            return;
        const asked = file, key = option.key;
        job = studio.run(["sound", studio.page.id, key, JSON.stringify(file)], reply => {
            if (asked !== stage.file || key !== stage.option.key)
                return;
            stage.job = null;
            stage.sample = reply;
            // A song that was just chosen starts at a loud part. A saved one stays where it is.
            if (reply.cut && !stage.parts && !stage.saved)
                stage.pick(reply.from);
            stage.center();
            stage.settled = true;
        });
    }
    function pick(at) {
        at = Math.max(0, Math.min(at, sample.seconds - length));
        picked(file + "#t=" + Number(at.toFixed(2)));
    }
    function center() {
        edge = cut ? Math.max(0, Math.min(start + length / 2 - span / 2, sample.seconds - span)) : 0;
    }
    function clock(at) {
        const whole = Math.floor(at / 60), rest = (at % 60).toFixed(length < 1 ? 2 : 1);
        return whole + ":" + (rest.length < (length < 1 ? 5 : 4) ? "0" : "") + rest;
    }
    // Typing a path asks once it rests.
    Timer { id: settle; interval: 250; onTriggered: stage.look() }
    onFileChanged: settle.restart()
    Component.onCompleted: look()
    Component.onDestruction: if (job?.running) job.signal(15)
    onStartChanged: if (!closer.pressed) center()

    component Bars: Canvas {
        property real from: 0
        property real room: 1
        property real step: 4
        readonly property string lines: stage.sample.outline || ""
        readonly property var tone: [stage.start, stage.length, stage.studio.accent, stage.studio.dim]
        onLinesChanged: requestPaint()
        onFromChanged: requestPaint()
        onRoomChanged: requestPaint()
        onToneChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const c = getContext("2d");
            c.reset();
            if (!lines)
                return;
            const levels = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_";
            const count = Math.floor(width / step), each = room * 100 / count;
            c.lineWidth = Math.max(1, step - 1.5);
            c.lineCap = "round";
            for (const lit of [false, true]) {
                c.strokeStyle = lit ? stage.studio.accent : Qt.alpha(stage.studio.dim, .5);
                c.beginPath();
                for (let i = 0; i < count; i++) {
                    const at = from + (i + .5) * room / count;
                    if ((at >= stage.start && at <= stage.start + stage.length) !== lit)
                        continue;
                    const first = Math.floor(from * 100 + i * each), last = Math.max(first + 1, Math.floor(from * 100 + (i + 1) * each));
                    let top = 0;
                    for (let k = Math.max(0, first); k < Math.min(last, lines.length); k++)
                        top = Math.max(top, levels.indexOf(lines[k]));
                    const tall = Math.max(.6, (height / 2 - c.lineWidth) * top / 63);
                    c.moveTo((i + .5) * step, height / 2 - tall);
                    c.lineTo((i + .5) * step, height / 2 + tall);
                }
                c.stroke();
            }
        }
    }

    Column {
        anchors.centerIn: parent
        width: parent.width - 48
        spacing: 9
        visible: !stage.drawn
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: !stage.file ? "Play a sound of your own" : stage.job || settle.running ? "Reading " + stage.file.split("/").pop() + "…" : stage.sample.silent_reason || stage.sample.error || ""
            color: stage.studio.ink
            font.family: stage.studio.face; font.pixelSize: 19; font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            visible: !stage.file
            text: "MP3, M4A, OGG, FLAC or WAV. From a whole song, you pick the part."
            color: stage.studio.dim
            font.family: stage.studio.face; font.pixelSize: 15
        }
    }

    Item {
        id: picture
        anchors.fill: parent
        anchors.margins: 14
        visible: stage.drawn
        Item {
            id: close
            width: parent.width
            height: parent.height - y - (whole.visible ? whole.height + 12 : 0) - foot.height - 12
            Rectangle {
                id: chosen
                visible: stage.cut
                x: (stage.start - stage.edge) / stage.span * close.width
                width: stage.length / stage.span * close.width
                height: parent.height
                radius: 7
                color: Qt.alpha(stage.studio.accent, closer.pressed || closer.containsMouse ? .17 : .11)
                border.width: slide.activeFocus ? 2 : 1
                border.color: Qt.alpha(stage.studio.accent, .75)
            }
            Bars {
                anchors.fill: parent
                anchors.topMargin: 8; anchors.bottomMargin: 8
                from: stage.edge
                room: stage.span
            }
            MouseArea {
                id: closer
                anchors.fill: parent
                enabled: stage.cut
                hoverEnabled: true
                preventStealing: true
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                property real grip: 0
                onPressed: mouse => {
                    const at = stage.edge + mouse.x / width * stage.span;
                    const inside = at >= stage.start && at <= stage.start + stage.length;
                    grip = inside ? at - stage.start : stage.length / 2;
                    slide.forceActiveFocus(Qt.MouseFocusReason);
                    if (!inside)
                        stage.pick(at - grip);
                }
                onPositionChanged: mouse => {
                    if (pressed)
                        stage.pick(stage.edge + Math.max(0, Math.min(1, mouse.x / width)) * stage.span - grip);
                }
                onReleased: stage.center()
            }
        }
        // The whole song. A click anywhere takes the close-up there.
        Item {
            id: whole
            visible: stage.cut && stage.sample.seconds > stage.span * 1.3
            anchors.bottom: foot.top; anchors.bottomMargin: 12
            width: parent.width
            height: Math.min(46, parent.height * .2)
            Rectangle {
                x: stage.edge / stage.sample.seconds * parent.width
                width: Math.max(6, stage.span / stage.sample.seconds * parent.width)
                height: parent.height
                radius: 4
                color: Qt.alpha(stage.studio.ink, .1)
            }
            Bars {
                anchors.fill: parent
                step: 3
                room: stage.sample.seconds || 1
            }
            Rectangle {
                x: Math.min(parent.width - width, stage.start / stage.sample.seconds * parent.width)
                width: Math.max(3, stage.length / stage.sample.seconds * parent.width)
                height: parent.height
                radius: 2
                color: stage.studio.accent
            }
            MouseArea {
                anchors.fill: parent
                preventStealing: true
                cursorShape: Qt.PointingHandCursor
                function go(mouse) { stage.pick(mouse.x / width * stage.sample.seconds - stage.length / 2) }
                onPressed: mouse => go(mouse)
                onPositionChanged: mouse => go(mouse)
            }
        }
        Item {
            id: foot
            anchors.bottom: parent.bottom
            width: parent.width
            height: 34
            Text {
                height: parent.height
                width: parent.width - buttons.width - 12
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
                text: !stage.drawn ? "" : stage.cut ? stage.clock(stage.start) + " to " + stage.clock(stage.start + stage.length) + "   ·   " + Number(stage.sample.limit.toFixed(2)) + " s of " + (stage.sample.more ? "the first " : "") + Math.floor(stage.sample.seconds / 60) + ":" + String(Math.floor(stage.sample.seconds % 60)).padStart(2, "0")
                    : "Plays all of it   ·   " + stage.length.toFixed(stage.length < 1 ? 2 : 1) + " s"
                color: stage.studio.ink
                font.family: stage.studio.face; font.pixelSize: 15; font.features: ({ tnum: 1 })
            }
            Row {
                id: buttons
                anchors.right: parent.right
                spacing: 7
                A.Chip {
                    visible: stage.cut && Math.abs(stage.start - stage.sample.from) > .02
                    text: "Loudest part"
                    onClicked: stage.pick(stage.sample.from)
                }
                A.Chip {
                    objectName: "play-sound"
                    width: 84
                    primary: true
                    accent: stage.studio.accent
                    enabled: stage.studio.playingSound || !!stage.sample.playable
                    hint: stage.sample.playable ? "" : "Sound volume is zero"
                    text: stage.studio.playingSound ? "■  Stop" : "▶  Play"
                    onClicked: stage.studio.audition(stage.cut ? stage.file + "#t=" + Number(stage.start.toFixed(2)) : stage.file)
                }
            }
        }
        // The part moves with the arrow keys too.
        Item {
            id: slide
            anchors.fill: close
            activeFocusOnTab: stage.cut
            Accessible.role: Accessible.Slider
            Accessible.name: "Part to play, from " + stage.clock(stage.start)
            readonly property real nudge: Math.max(.01, stage.length / 25)
            Keys.onLeftPressed: event => stage.pick(stage.start - nudge * (event.modifiers & Qt.ShiftModifier ? 10 : 1))
            Keys.onRightPressed: event => stage.pick(stage.start + nudge * (event.modifiers & Qt.ShiftModifier ? 10 : 1))
        }
    }
}
