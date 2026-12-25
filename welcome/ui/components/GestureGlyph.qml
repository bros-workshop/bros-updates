import QtQuick
import QtQuick.Effects
import qs

// Three (or four) fingertips sliding in a direction, drawn in the house neon: the "do it now" cue.
Item {
    id: gg
    property int fingers: 3
    property string dir: "right"          // right | left | up | down | horizontal
    property bool running: true
    width: 220; height: 150
    readonly property bool horiz: dir === "right" || dir === "left" || dir === "horizontal"
    property real t: 0
    NumberAnimation on t { from: 0; to: 1; duration: 1500; loops: Animation.Infinite; running: gg.running && gg.visible && !Theme.calm; easing.type: Easing.InOutCubic }

    // the touchpad outline
    Chamfer {
        anchors.centerIn: parent
        width: parent.width; height: parent.height
        cut: 16
        fill: Theme.alpha(Theme.bg, 0.55)
        rainbowEdge: false
        edge: Theme.muted
        edgeOpacity: 0.45
    }
    Item {
        id: hand
        anchors.centerIn: parent
        width: 1; height: 1
        property real d: (gg.dir === "left" || gg.dir === "up" ? -1 : 1) * (gg.dir === "horizontal" ? Math.sin(gg.t * Math.PI * 2) : (gg.t - 0.5) * 2)
        Repeater {
            model: gg.fingers
            Rectangle {
                width: 18; height: 18; radius: 9
                color: Theme.hot
                opacity: gg.dir === "horizontal" ? 1 : 1 - Math.abs(hand.d) * 0.5
                x: (gg.horiz ? hand.d * 60 : (index - (gg.fingers - 1) / 2) * 26) - 9
                y: (gg.horiz ? (index - (gg.fingers - 1) / 2) * 26 : hand.d * 42) - 9
                layer.enabled: true
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.rb(index * 2 + 3); shadowBlur: 0.8; shadowOpacity: 1
                                            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 20; autoPaddingEnabled: true }
            }
        }
    }
    // the trail arrow
    Text {
        anchors.centerIn: parent
        anchors.horizontalCenterOffset: gg.horiz ? 0 : 70
        anchors.verticalCenterOffset: gg.horiz ? 52 : 0
        text: gg.dir === "right" ? "⟶" : gg.dir === "left" ? "⟵" : gg.dir === "up" ? "⟰" : gg.dir === "down" ? "⟱" : "⟷"
        color: Theme.alpha(Theme.accent, 0.8)
        font.pixelSize: 26
    }
}
