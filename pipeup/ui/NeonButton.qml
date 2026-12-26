import QtQuick
import QtQuick.Effects
import qs

// An action: chamfered, `primary` = filled with the accent under a rainbow edge and a halo, otherwise a quiet
// outline. The key that triggers it rides on the right as a keycap.
FocusScope {
    id: b
    property string text: ""
    property string key: ""
    property bool primary: false
    property bool ready: true          // false: shown dimmed; pressing it nudges instead of acting
    signal activated()
    implicitWidth: row.implicitWidth + 40
    implicitHeight: 42
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: activated()
    readonly property bool hot: ma.containsMouse || activeFocus
    opacity: ready ? 1 : 0.45
    Behavior on opacity { NumberAnimation { duration: Theme.fade } }

    Chamfer {
        anchors.fill: parent
        cut: 11
        rainbowEdge: b.primary
        edge: b.hot ? Theme.hot : Theme.muted
        edgeOpacity: b.primary ? 1 : (b.hot ? 0.85 : 0.5)
        fill: b.primary ? Theme.alpha(Theme.accent, b.hot ? 0.38 : 0.26) : (b.hot ? Theme.alpha(Theme.fg, 0.08) : Theme.alpha(Theme.bg, 0.25))
        doubleEdge: b.activeFocus
        inset: 4
        layer.enabled: b.primary && b.ready
        layer.effect: MultiEffect {
            shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.75; shadowOpacity: b.hot ? 0.95 : 0.6
            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 24; autoPaddingEnabled: true
        }
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 10
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: b.text
            font.family: Theme.fontUi
            font.pixelSize: 15
            font.weight: b.primary ? Font.Bold : Font.Medium
            color: b.primary || b.hot ? Theme.hot : Theme.alpha(Theme.fg, 0.8)
        }
        Keycap {
            anchors.verticalCenter: parent.verticalCenter
            visible: b.key !== ""
            key: b.key
            tint: b.primary ? Theme.hot : Theme.label
        }
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: b.activated()
    }
    Keys.onSpacePressed: event => { if (!event.isAutoRepeat) b.activated() }
    Keys.onReturnPressed: b.activated()
    Keys.onEnterPressed: b.activated()
}
