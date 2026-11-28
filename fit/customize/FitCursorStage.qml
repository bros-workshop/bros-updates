import QtQuick

Rectangle {
    id: stage
    required property var studio
    required property var option
    required property real candidate
    readonly property int angle: Math.round(Math.max(0, Math.min(50, candidate)))
    readonly property bool goofy: studio.options(studio.page).find(o => o.key === "stance")?.current === "goofy"
    readonly property real length: Math.min(width * 0.4, height * 0.73)
    readonly property real tipX: width * (goofy ? 0.63 : 0.37)
    readonly property real tipY: height * 0.13
    color: studio.base
    radius: 8
    border.color: Qt.tint(studio.panel, Qt.alpha(studio.accent, 0.4))
    clip: true
    Accessible.name: "Cursor lean " + angle + " degrees from vertical"

    Canvas {
        id: guides
        anchors.fill: parent
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections {
            target: stage
            function onAngleChanged() { guides.requestPaint(); }
            function onGoofyChanged() { guides.requestPaint(); }
        }
        onPaint: {
            const c = getContext("2d");
            c.reset();
            const side = stage.goofy ? -1 : 1;
            const a = Math.PI * stage.angle / 180;
            const l = stage.length;
            c.translate(stage.tipX, stage.tipY);
            c.scale(side, 1);
            c.strokeStyle = stage.studio.dim;
            c.lineWidth = 1;
            c.setLineDash([4, 5]);
            c.beginPath(); c.moveTo(0, -8); c.lineTo(0, l * 1.06); c.stroke();
            c.setLineDash([]);
            c.strokeStyle = stage.studio.accent;
            c.beginPath(); c.moveTo(0, 0); c.lineTo(l * Math.sin(a), l * Math.cos(a)); c.stroke();
            c.beginPath(); c.arc(0, 0, l * 0.96, Math.PI / 2 - a, Math.PI / 2); c.stroke();
        }
    }

    Item {
        // The stock sharp-pointer atlas uses a common hotspot (14,7) in every 112 px cell.
        width: stage.length
        height: width
        x: stage.tipX - width * (stage.goofy ? 98 : 14) / 112
        y: stage.tipY - height * 7 / 112
        clip: true
        transform: Scale { origin.x: stage.length / 2; xScale: stage.goofy ? -1 : 1 }
        Image {
            width: parent.width * 8
            height: parent.height * 7
            x: -(stage.angle % 8) * parent.width
            y: -Math.floor(stage.angle / 8) * parent.height
            source: Qt.resolvedUrl("previews/tilt-atlas.webp")
            fillMode: Image.Stretch
        }
    }

    Text {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: 14
        text: stage.angle + "° from vertical"
        font.family: stage.studio.face
        font.pixelSize: 17
        color: stage.studio.ink
    }
}
