import QtQuick
import QtQuick.Effects
import qs

// The well a field sits in: a darker chamfered inset with a neon underline that lights when the field has focus,
// and turns the deck's warning color while the text cannot be accepted. `nudge()` shakes it once (a refused Enter).
Item {
    id: slot
    property bool lit: false
    property bool wrong: false
    default property alias content: inner.data
    implicitHeight: 50
    readonly property color line: wrong ? Theme.warn : Theme.accent

    function nudge() { shake.restart() }

    Chamfer {
        anchors.fill: parent
        cut: 12
        rainbowEdge: false
        edge: slot.lit ? slot.line : Theme.muted
        edgeOpacity: slot.lit ? 0.9 : 0.4
        edgeWidth: 1.2
        fill: Theme.alpha(Theme.mix(Theme.bg, "#000000", 0.35), 0.72)
        Behavior on edgeOpacity { NumberAnimation { duration: Theme.fade } }
    }
    // the lit underline: glows from the center out when focused
    Rectangle {
        id: underline
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        height: 2
        width: (parent.width - 30) * (slot.lit ? 1 : 0)
        color: Theme.mix(slot.line, Theme.hot, 0.25)
        Behavior on width { NumberAnimation { duration: Theme.calm ? 0 : 260; easing.type: Easing.OutCubic } }
        layer.enabled: slot.lit
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: slot.line; shadowBlur: 0.6; shadowOpacity: 0.9
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 16; autoPaddingEnabled: true }
    }
    Item {
        id: inner
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 12
    }
    transform: Translate { id: shift }
    SequentialAnimation {
        id: shake
        NumberAnimation { target: shift; property: "x"; to: Theme.calm ? 0 : -7; duration: 45 }
        NumberAnimation { target: shift; property: "x"; to: Theme.calm ? 0 : 6; duration: 70 }
        NumberAnimation { target: shift; property: "x"; to: Theme.calm ? 0 : -3; duration: 60 }
        NumberAnimation { target: shift; property: "x"; to: 0; duration: 50 }
    }
}
