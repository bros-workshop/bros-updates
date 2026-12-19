import QtQuick
import qs

// A small static example. No live theme switch or owner preview runs on selection.
Item {
    id: art
    property var sample: ({})
    property bool compact: false
    property bool immediate: false
    readonly property bool picture: !!sample.image
    readonly property bool lettering: !!sample.fontSize
    readonly property bool frame: !!sample.window
    readonly property bool colorStrip: !!sample.swatches?.length
    visible: picture || lettering || frame
    clip: true

    Row {
        visible: art.picture
        anchors.verticalCenter: parent.verticalCenter
        x: art.compact ? art.width - width : (art.width - width) / 2
        spacing: 8
        Row {
            visible: art.colorStrip
            anchors.verticalCenter: parent.verticalCenter
            spacing: 1
            Repeater {
                model: art.sample.swatches || []
                Rectangle {
                    required property string modelData
                    height: art.compact ? 17 : 22
                    width: art.compact ? 5 : 10
                    radius: 2
                    color: modelData
                }
            }
        }
        Image {
            width: art.colorStrip ? Math.min(art.width - (art.compact ? 52 : 87), height * 1.8) : art.width
            height: art.height
            fillMode: Image.PreserveAspectFit
            horizontalAlignment: art.compact ? Image.AlignRight : Image.AlignHCenter
            source: art.sample.image || ""
            sourceSize.width: art.colorStrip ? 520 : -1
            sourceClipRect: art.sample.pointerX ? Qt.rect(art.sample.pointerX - 51, 209, 102, 102)
                          : art.sample.closeup ? Qt.rect(56, 216, 656, 138) : Qt.rect(0, 0, 0, 0)
            asynchronous: !art.immediate
            mipmap: true
        }
    }
    Text {
        visible: art.lettering
        anchors.fill: parent
        horizontalAlignment: art.compact ? Text.AlignRight : Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        font.family: art.sample.mono ? "monospace" : Theme.face
        font.pointSize: art.sample.fontSize || 11
        color: Theme.ink
        text: art.sample.sample || ""
    }
    Item {
        visible: art.frame
        width: Math.min(parent.width, art.compact ? 96 : 146)
        height: art.height
        x: art.compact ? art.width - width : (art.width - width) / 2
        Rectangle {
            width: parent.width * 0.5
            height: parent.height * 0.78
            radius: height * 0.24
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Theme.second }
                GradientStop { position: 1; color: Theme.bright }
            }
        }
        Rectangle {
            width: parent.width * 0.76
            height: parent.height * 0.88
            anchors.right: parent.right; anchors.bottom: parent.bottom
            radius: art.sample.window === "rounding" ? Math.min(art.sample.value, height / 2) : 7
            border.color: Theme.bright
            border.width: art.sample.window === "border" ? Math.min(art.sample.value, height / 3) : 1
            color: Theme.alpha(Theme.glass, (art.sample.window || "").startsWith("opacity") ? art.sample.value : 0.9)
            Column {
                anchors.centerIn: parent
                spacing: 4
                Rectangle { width: 30; height: 2; radius: 1; color: Theme.ink }
                Rectangle { width: 20; height: 2; radius: 1; color: Theme.secondary }
            }
        }
    }
}
