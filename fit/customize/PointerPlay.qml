import QtQuick

// Things to hover and click with the pointer that is being tried on. Nothing here is drawn as a pointer: the real one
// moves over it. A ring opens where a click landed.
Rectangle {
    id: play
    required property var studio
    required property var option
    required property var candidate
    property bool resting: false
    readonly property bool ready: true
    readonly property bool inHand: studio.fitting?.live === true
    color: studio.base
    gradient: Gradient {
        GradientStop { position: 0; color: Qt.tint(play.studio.base, Qt.alpha(play.studio.accent, .13)) }
        GradientStop { position: .75; color: play.studio.base }
    }
    radius: 8
    border.color: Qt.tint(studio.panel, Qt.alpha(studio.accent, .4))
    clip: true
    Accessible.name: "Play area for the pointer"

    // Without a desktop to try it on, a picture of one.
    Image {
        anchors.fill: parent
        anchors.margins: 1
        visible: !play.inHand
        fillMode: Image.PreserveAspectFit
        source: play.inHand ? "" : play.studio.localUrl(play.studio.rootPath + "/fit/customize/previews/pointer-floppy.png")
    }

    component Words: Text {
        color: play.studio.dim
        font.family: play.studio.face
        font.pixelSize: 15
        textFormat: Text.PlainText
    }
    component Pad: Rectangle {
        id: pad
        property alias text: name.text
        property color tint: play.studio.accent
        width: name.implicitWidth + 52
        height: 54
        radius: height / 2
        color: Qt.tint(play.studio.panel, Qt.alpha(tint, taps.pressed ? .5 : over.hovered ? .28 : .1))
        border.color: Qt.alpha(tint, over.hovered ? 1 : .55)
        border.width: over.hovered ? 2 : 1
        scale: taps.pressed ? .95 : 1
        Behavior on scale { NumberAnimation { duration: play.studio.calm ? 0 : 90 } }
        Words { id: name; anchors.centerIn: parent; color: play.studio.ink; font.pixelSize: 17 }
        HoverHandler { id: over; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: taps }
    }

    Item {
        id: floor
        anchors.fill: parent
        visible: play.inHand
        Words { x: 18; y: 14; text: "Move around in here. Click things." }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            y: parent.height * .4 - height * .5
            spacing: Math.min(34, parent.width * .04)
            Pad { text: "Press me" }
            Pad { text: "Me too"; tint: "#ff8fd0" }
            Pad { text: "+"; width: height; tint: "#ffd27a" }
        }
        // Small enough to need the very tip. A lit one goes out again.
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            y: parent.height * .64 - height * .5
            spacing: 26
            Words { text: "Light them up"; anchors.verticalCenter: parent.verticalCenter }
            Repeater {
                model: ["#64ebd9", "#7fb2ff", "#c79bff", "#ff8fd0", "#ffd27a"]
                Rectangle {
                    id: dot
                    required property color modelData
                    property bool lit: false
                    width: 14; height: 14; radius: 7
                    anchors.verticalCenter: parent.verticalCenter
                    color: lit ? modelData : Qt.alpha(modelData, near.hovered ? .3 : .08)
                    border.color: modelData
                    HoverHandler { id: near; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: dot.lit = !dot.lit }
                }
            }
        }
        Words {
            x: 18
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            text: "A link"
            color: link.hovered ? play.studio.ink : play.studio.accent
            font.underline: true
            HoverHandler { id: link; cursorShape: Qt.PointingHandCursor }
        }
        TextEdit {
            anchors.right: parent.right
            anchors.rightMargin: 18
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            text: "Words to select"
            readOnly: true
            selectByMouse: true
            color: play.studio.dim
            selectionColor: play.studio.accent
            font.family: play.studio.face
            font.pixelSize: 15
            HoverHandler { cursorShape: Qt.IBeamCursor }
        }
    }

    PointHandler {
        enabled: play.inHand
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onActiveChanged: if (active) { ring.x = point.pressPosition.x; ring.y = point.pressPosition.y; opening.restart() }
    }
    Item {
        id: ring
        property real open: 1
        visible: open < 1
        opacity: 1 - open
        Rectangle {
            readonly property real size: play.studio.calm ? 16 : 6 + 34 * ring.open
            x: -size / 2; y: -size / 2; width: size; height: size; radius: size / 2
            color: "transparent"; border.color: play.studio.accent; border.width: 2
        }
        Rectangle { x: -1.5; y: -1.5; width: 3; height: 3; radius: 1.5; color: play.studio.ink }
        NumberAnimation { id: opening; target: ring; property: "open"; from: 0; to: 1; duration: 700; easing.type: Easing.OutQuad }
    }
}
