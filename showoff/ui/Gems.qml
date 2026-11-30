import QtQuick
import qs

// Where the show is: one faceted gem per act (lit = done, the current one glows) and a hairline that fills across
// the current act. Glanceable, no numbers.
Row {
    id: r
    property var acts: []
    property int cur: -1
    property real progress: 0          // 0..1 of the current act
    spacing: 16
    Repeater {
        model: r.acts
        Item {
            width: 26; height: 26
            readonly property bool done: index < r.cur
            readonly property bool now: index === r.cur
            Rectangle {
                anchors.centerIn: parent
                width: 12; height: 12; rotation: 45
                color: parent.now ? Theme.hot : parent.done ? Theme.rb(index) : "transparent"
                border.width: 1.5
                border.color: parent.now ? Theme.accent : Theme.rb(index)
                opacity: parent.done || parent.now ? 1 : 0.55
                Behavior on color { ColorAnimation { duration: 300 } }
            }
            Rectangle {
                visible: parent.now
                anchors.centerIn: parent
                width: 26; height: 26; rotation: 45
                color: "transparent"
                border.width: 1; border.color: Theme.alpha(Theme.accent, 0.55)
            }
            Rectangle {
                visible: parent.now
                anchors.top: parent.bottom; anchors.topMargin: 6; anchors.left: parent.left
                height: 2; width: parent.width * r.progress
                color: Theme.accent
            }
        }
    }
}
