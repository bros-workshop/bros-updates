import QtQuick
import QtQuick.Controls

Rectangle {
    id: stage
    required property var studio
    required property var option
    required property real candidate
    readonly property string key: option.key
    readonly property bool fade: key === "linger"
    readonly property bool brush: key === "brush"
    readonly property bool swirl: key === "swirl"
    readonly property real seconds: Math.max(1.5, candidate)
    // The native dye splat falls to half intensity at r/H = sqrt(ln(2) * splat_radius/100).
    readonly property real halfDiameter: 2 * Math.sqrt(Math.LN2 * Math.max(.1, candidate) / 100)
    readonly property int index: swirl ? Math.round(Math.max(0, Math.min(120, candidate)) / 5)
                                      : fade ? 7 : Math.round((Math.max(30, Math.min(300, candidate)) - 30) / 10)
    readonly property int columns: swirl ? 5 : 7
    readonly property int rows: swirl ? 5 : 4
    property real elapsed: 0
    property double started: 0
    property bool playing: false
    color: "#121212"
    border.color: Qt.tint(studio.panel, Qt.alpha(studio.accent, .45))
    radius: 8
    clip: true

    function resetFade() {
        playing = false;
        elapsed = 0;
    }
    function replay() {
        started = Date.now();
        elapsed = 0;
        playing = true;
    }
    onCandidateChanged: {
        resetFade();
        if (fade && visible && !studio.calm) autoFade.restart();
    }
    Timer {
        id: autoFade
        interval: 200
        onTriggered: if (stage.fade && stage.visible && stage.Window.active && !stage.studio.calm) stage.replay()
    }
    onKeyChanged: resetFade()
    onVisibleChanged: if (!visible) resetFade()
    Timer {
        running: stage.playing && stage.fade && stage.visible && stage.Window.active
        interval: stage.studio.calm ? 200 : 33
        repeat: true
        onTriggered: {
            stage.elapsed = Math.min((Date.now() - stage.started) / 1000, stage.seconds);
            if (stage.elapsed >= stage.seconds) stage.playing = false;
        }
    }
    Connections {
        target: stage.Window.window
        function onActiveChanged() { if (!stage.Window.active) stage.resetFade(); }
    }

    Item {
        id: sample
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height * 16 / 9)
        height: width * 9 / 16
        clip: true
        visible: !stage.brush
        Image {
            // All cells use one native simulation trajectory, palette and clock.
            source: Qt.resolvedUrl(stage.swirl ? "../previews/swirl-steps.webp" : "../previews/brightness-steps.webp")
            width: parent.width * stage.columns
            height: parent.height * stage.rows
            x: -(stage.index % stage.columns) * parent.width
            y: -Math.floor(stage.index / stage.columns) * parent.height
            fillMode: Image.Stretch
            opacity: stage.fade ? Math.pow(1/255, stage.elapsed / stage.seconds) : 1
        }
    }

    Canvas {
        id: footprint
        anchors.fill: parent
        visible: stage.brush
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onVisibleChanged: requestPaint()
        Connections {
            target: stage
            function onHalfDiameterChanged() { footprint.requestPaint(); }
        }
        onPaint: {
            const c = getContext("2d");
            c.reset();
            if (!visible) return;
            const x = width / 2, y = height * .42;
            const sigma = height * Math.sqrt(Math.max(.1, stage.candidate) / 100);
            const r = stage.halfDiameter * height / 2;
            const g = c.createRadialGradient(x, y, 0, x, y, 2.6 * sigma);
            for (let i = 0; i <= 24; ++i) {
                const p = i / 24;
                g.addColorStop(p, "rgba(97,224,217," + Math.exp(-Math.pow(2.6 * p, 2)) + ")");
            }
            c.fillStyle = g;
            c.fillRect(0, 0, width, height);
            c.strokeStyle = "#e3f9fa";
            c.lineWidth = 1;
            c.beginPath(); c.arc(x, y, r, 0, 2 * Math.PI); c.stroke();
            c.beginPath(); c.moveTo(x - r, y); c.lineTo(x + r, y); c.stroke();
        }
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Math.max(43, caption.implicitHeight + 18)
        color: "#e81b232f"
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            height: 2
            visible: stage.fade
            color: "#40515e"
            Rectangle {
                width: parent.width * (stage.elapsed / stage.seconds)
                height: parent.height
                color: stage.studio.accent
            }
        }
        Text {
            id: caption
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.right: stage.fade ? replayButton.left : parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.Wrap
            color: stage.studio.ink
            font.family: stage.studio.face
            font.pixelSize: 14
            text: {
                if (stage.brush) return "Half-intensity diameter · " + Math.round(stage.halfDiameter * 1080) + " px on a 1080p screen";
                if (stage.fade) return "Dye fade · " + stage.elapsed.toFixed(1) + " / " + Number(stage.seconds.toFixed(1)) + " s";
                return stage.swirl ? "Classic sample · Swirl " + stage.candidate : "Classic sample · Brightness " + stage.candidate + "%";
            }
        }
        Button {
            id: replayButton
            visible: stage.fade
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            text: stage.playing ? "Restart fade" : "Play fade"
            onClicked: stage.replay()
        }
    }
}
