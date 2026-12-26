import QtQuick

// A button. `told` is the truth it shows while its card closes.
Item {
    id: b
    property string label: ""
    property string told: ""
    property string kind: ""
    property bool lead: false
    property real look: .3
    property color tint: show.pal.accent
    property real size: 15
    property real maximum: 1000
    property bool breathe: false
    property var hues: show.rainbow
    signal activated()
    readonly property bool house: look < .2
    readonly property bool hot: area.containsMouse
    implicitWidth: Math.min(maximum, words.implicitWidth + 40)
    implicitHeight: Math.max(40, words.height + 20)
    Edge {
        visible: b.house; anchors.fill: parent; cut: 11; edgeWidth: 1.4
        hues: b.lead ? b.hues : [b.hot ? "#ffffff" : show.pal.muted]
        fill: b.lead ? show.alpha(show.pal.accent, b.hot ? .4 : .27) : show.alpha(show.pal.fg, b.hot ? .09 : .02)
    }
    Rectangle {
        visible: !b.house; anchors.fill: parent; radius: Math.max(2, 20 * (1 - 1.15 * b.look))
        color: b.lead ? (b.hot ? Qt.lighter(b.tint, 1.12) : b.tint) : b.hot ? "#e6e2f4" : "transparent"
        border.width: b.lead ? (b.look > .5 ? 2 : 0) : 1.5; border.color: b.lead ? Qt.darker(b.tint, 1.35) : "#b9b3cf"
        Rectangle {
            visible: b.lead && b.look > .5; x: 3; y: 3; width: parent.width - 6; height: parent.height * .42; radius: parent.radius; color: Qt.rgba(1, 1, 1, .28)
        }
    }
    Text {
        id: words
        anchors.centerIn: parent; width: Math.min(implicitWidth, b.maximum - 32); horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        text: b.told || b.label; font.family: show.face; font.pixelSize: b.size; font.weight: b.lead ? Font.Bold : Font.Medium
        color: b.house ? (b.lead || b.hot ? "#ffffff" : show.alpha(show.pal.fg, .82)) : b.lead ? (.21 * b.tint.r + .72 * b.tint.g + .07 * b.tint.b > .6 ? "#1c1930" : "white") : "#3a3551"
    }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onPressed: show.leaveField(); onClicked: b.activated() }
    SequentialAnimation on scale {
        running: b.breathe && !show.calm; loops: Animation.Infinite
        NumberAnimation { to: 1.05; duration: 620; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1; duration: 620; easing.type: Easing.InOutSine }
    }
}
