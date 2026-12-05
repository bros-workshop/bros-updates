import QtQuick
import qs

// The black bars. `amount` 0 = open frame, 1 = cinema: each bar `size` tall, with a neon hairline on its inner edge
// and faint scanlines (house style: CRT, subtle).
Item {
    id: lb
    property real barSize: 120
    property real amount: 0
    Behavior on amount { NumberAnimation { duration: Theme.bars; easing.type: Easing.InOutCubic } }
    readonly property real h: barSize * amount

    component Bar: Item {
        id: bar
        property bool isTop: true
        width: lb.width; height: lb.h
        y: isTop ? 0 : lb.height - lb.h
        visible: lb.h > 0.5
        Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.94) }
        Image {
            anchors.fill: parent; source: Theme.scanlines; fillMode: Image.Tile; opacity: 0.10; smooth: false
            visible: status === Image.Ready
        }
        Rectangle {
            width: parent.width; height: 1.5
            y: bar.isTop ? parent.height - height : 0
            opacity: Math.min(1, lb.amount * 1.4)
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.alpha(Theme.rb(0), 0.0) }
                GradientStop { position: 0.15; color: Theme.rb(0) }
                GradientStop { position: 0.35; color: Theme.rb(2) }
                GradientStop { position: 0.55; color: Theme.rb(4) }
                GradientStop { position: 0.75; color: Theme.rb(5) }
                GradientStop { position: 0.9; color: Theme.rb(6) }
                GradientStop { position: 1.0; color: Theme.alpha(Theme.rb(6), 0.0) }
            }
        }
    }
    Bar { isTop: true }
    Bar { isTop: false }
}
