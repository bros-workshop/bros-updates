import QtQuick
import qs

// The body of a wait: what is happening, a bar with a short fact beside it, and a way out. A button beside the way
// out appears only while the card needs an answer. The caller changes all of it while the card is up.
FocusScope {
    id: w
    property var request: ({})
    readonly property real progress: request.progress === undefined ? -1 : request.progress
    readonly property bool counting: progress >= 0
    readonly property bool asking: !!request.accept
    signal accepted()
    signal canceled()
    implicitHeight: col.implicitHeight
    focus: true
    function submit() { if (asking) accepted() }

    Column {
        id: col
        width: parent.width
        spacing: 16

        Text {
            width: parent.width
            text: w.request.prompt || ""
            wrapMode: Text.Wrap
            font.family: Theme.fontUi
            font.pixelSize: 15
            lineHeight: 1.25
            color: Theme.label
        }
        // the bar: the deck's rainbow fills a dark slot; with nothing to count, a short piece of it travels
        Item {
            width: parent.width
            height: 8
            visible: !w.asking
            Rectangle {
                id: slot
                anchors.fill: parent
                radius: 4
                clip: true
                color: Theme.alpha(Theme.bg, 0.7)
                border.width: 1
                border.color: Theme.alpha(Theme.muted, 0.4)
                Rectangle {
                    id: fill
                    property real travel: 0
                    readonly property real room: slot.width - 2
                    y: 1; height: parent.height - 2
                    radius: 3
                    x: w.counting ? 1 : 1 + (room - width) * travel
                    width: w.counting ? Math.max(height, room * Math.min(1, w.progress)) : room * 0.22
                    Behavior on width { enabled: w.counting; NumberAnimation { duration: Theme.fade; easing.type: Easing.OutCubic } }
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Theme.rb(4) }
                        GradientStop { position: 0.6; color: Theme.rb(5) }
                        GradientStop { position: 1.0; color: Theme.mix(Theme.rb(6), Theme.hot, 0.35) }
                    }
                    SequentialAnimation on travel {
                        running: !w.counting && !w.asking
                        loops: Animation.Infinite
                        NumberAnimation { from: 0; to: 1; duration: Theme.calm ? 3600 : 1500; easing.type: Easing.InOutSine }
                        NumberAnimation { from: 1; to: 0; duration: Theme.calm ? 3600 : 1500; easing.type: Easing.InOutSine }
                    }
                }
            }
        }
        Item {
            width: parent.width
            height: 42
            visible: !!(w.request.cancel || w.request.accept || w.request.detail)   // not way.visible: hidden, it never came back
            Text {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                text: w.request.detail || ""
                font.family: Theme.fontUi
                font.pixelSize: 13
                font.features: ({ "tnum": 1 })
                color: Theme.alpha(Theme.label, 0.9)
            }
            Row {
                anchors.right: parent.right
                spacing: 12
                NeonButton {
                    id: way
                    visible: text !== ""
                    text: w.request.cancel || ""
                    key: w.asking ? "Esc" : ""
                    onActivated: w.canceled()
                }
                NeonButton {
                    visible: w.asking
                    text: w.request.accept || ""
                    key: "Enter"
                    primary: true
                    onActivated: w.accepted()
                }
            }
        }
    }
}
