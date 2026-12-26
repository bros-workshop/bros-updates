import QtQuick
import QtQuick.Shapes
import qs

// One controller button as its maker prints it, with the ring that fills while it's held.
Item {
    id: pad
    required property var button        // {at, mark}
    required property string maker
    property bool held: false
    property int milliseconds: 700
    property real filled: 0
    readonly property color tint: maker === "xbox" ? (button.mark === "A" ? "#7bd45c" : "#f0655a")
                                : maker === "playstation" ? (button.mark === "cross" ? "#8fb7ff" : "#ff8a86") : Theme.ink
    readonly property bool shape: button.mark === "cross" || button.mark === "circle"
    implicitWidth: 38
    implicitHeight: implicitWidth
    onHeldChanged: {
        fill.stop()
        if (held) fill.restart()
        else filled = 0
    }
    NumberAnimation { id: fill; target: pad; property: "filled"; from: 0; to: 1; duration: pad.milliseconds }
    Rectangle {
        anchors.fill: parent
        anchors.margins: pad.width * 0.1
        radius: width / 2
        color: Theme.mix(Theme.base, pad.tint, pad.held ? 0.3 : 0.12)
        border.width: Math.max(1, pad.width / 30)
        border.color: Theme.alpha(pad.tint, 0.55)
    }
    Ink {
        visible: !pad.shape && !!pad.button.mark
        anchors.fill: parent
        horizontalAlignment: Text.AlignHCenter
        text: pad.button.mark || ""
        color: pad.tint
        font.pixelSize: pad.width * 0.46
        font.weight: Font.Bold
    }
    Rectangle {
        visible: pad.button.mark === "circle"
        anchors.centerIn: parent
        width: pad.width * 0.38; height: width; radius: width / 2
        color: "transparent"
        border.width: Math.max(1.5, pad.width * 0.055)
        border.color: pad.tint
    }
    Repeater {
        model: pad.button.mark === "cross" ? 2 : 0
        Rectangle {
            required property int index
            anchors.centerIn: parent
            width: pad.width * 0.46; height: Math.max(1.5, pad.width * 0.055); radius: height / 2
            rotation: index ? 45 : -45
            antialiasing: true
            color: pad.tint
        }
    }
    // A maker we don't know: where the button sits says it better than a letter would.
    Repeater {
        model: pad.button.mark ? 0 : [["north", 0, -1], ["east", 1, 0], ["south", 0, 1], ["west", -1, 0]]
        Rectangle {
            required property var modelData
            readonly property bool me: modelData[0] === pad.button.at
            width: pad.width * (me ? 0.22 : 0.16); height: width; radius: width / 2
            x: (pad.width - width) / 2 + modelData[1] * pad.width * 0.2
            y: (pad.height - height) / 2 + modelData[2] * pad.height * 0.2
            color: me ? pad.tint : "transparent"
            border.width: Math.max(1, pad.width / 34)
            border.color: Theme.alpha(pad.tint, me ? 1 : 0.5)
        }
    }
    Shape {
        anchors.fill: parent
        visible: pad.filled > 0
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.amber
            strokeWidth: pad.width * 0.085
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: pad.width / 2; centerY: pad.height / 2
                radiusX: pad.width * 0.455; radiusY: radiusX
                startAngle: -90
                sweepAngle: 360 * pad.filled
            }
        }
    }
}
