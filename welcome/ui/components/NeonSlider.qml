import QtQuick
import QtQuick.Effects
import qs

// A neon slider: a dim track, a rainbow-lit fill, a hex knob with a white-hot core, the value in the HUD font.
// `moved(v)` while dragging (live preview), `committed(v)` on release / key (the owner's command).
FocusScope {
    id: sl
    property string label: ""
    property real from: 0
    property real to: 1
    property real step: 0.05
    property real value: 0.5
    property string unit: ""
    property bool pick: false
    property real pickValue: NaN
    signal moved(real v)
    signal committed(real v)
    implicitHeight: 58
    implicitWidth: 360
    activeFocusOnTab: true
    // Qt reads a slider's range from these names.
    readonly property real minimumValue: from
    readonly property real maximumValue: to
    readonly property real stepSize: step
    function nudge(by) { value = snap(value + by); moved(value); commitTimer.restart(); Accessible.announce(fmt(value)) }
    Accessible.role: Accessible.Slider
    Accessible.name: label + ", " + fmt(value)
    Accessible.onIncreaseAction: nudge(step)
    Accessible.onDecreaseAction: nudge(-step)

    // "%" over 0..1 is a fraction shown as percent (glass); over a wider range the value already is a percent (volume)
    function fmt(v) { return unit === "%" ? (to <= 1 ? Math.round(v * 100) : Math.round(v)) + " %" : (Math.round(v * 100) / 100) + (unit ? " " + unit : "") }
    function snap(v) { var s = Math.round((v - from) / step) * step + from; return Math.max(from, Math.min(to, Math.round(s * 1000) / 1000)) }
    readonly property real frac: (value - from) / (to - from)

    Row {
        id: head
        width: parent.width
        Text { text: sl.label.toUpperCase(); font.family: Theme.fontHud; font.pixelSize: 12 * Theme.ts; font.letterSpacing: 2.2
               color: sl.activeFocus ? Theme.fg : Theme.label; width: parent.width - val.width }
        Text { id: val; text: sl.fmt(sl.value); font.family: Theme.fontHud; font.pixelSize: 15 * Theme.ts; color: Theme.hot }
    }
    Item {
        id: track
        anchors.top: head.bottom
        anchors.topMargin: 14
        width: parent.width
        height: 22
        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: parent.width; height: 4; color: Theme.alpha(Theme.fg, 0.12) }
        Rectangle {
            id: fill
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(2, sl.frac * parent.width); height: 4
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.rb(4) }
                GradientStop { position: 0.5; color: Theme.rb(5) }
                GradientStop { position: 1.0; color: Theme.rb(6) }
            }
            layer.enabled: true
            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.5; shadowOpacity: 0.8
                                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 12; autoPaddingEnabled: true }
        }
        // ticks + the BrOS pick mark
        Repeater {
            model: 11
            Rectangle { x: index / 10 * track.width - 0.5; y: 15; width: 1; height: index % 5 === 0 ? 6 : 3; color: Theme.alpha(Theme.fg, 0.25) }
        }
        Star {
            visible: !isNaN(sl.pickValue)
            size: 12
            x: (sl.pickValue - sl.from) / (sl.to - sl.from) * track.width - 6
            y: -14
        }
        Item {
            id: knob
            width: 22; height: 22
            x: sl.frac * track.width - 11
            anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "⬢"; font.pixelSize: 22; color: Theme.alpha(Theme.bg, 0.9)
                   style: Text.Outline; styleColor: Theme.accent }
            Rectangle { anchors.centerIn: parent; width: 6; height: 6; radius: 3; color: Theme.hot }
            scale: drag.pressed || sl.activeFocus ? 1.25 : 1
            Behavior on scale { SpringAnimation { spring: Theme.spring; damping: Theme.damping; epsilon: 0.002 } }
        }
        MouseArea {
            id: drag
            anchors.fill: parent
            anchors.margins: -10
            cursorShape: Qt.PointingHandCursor
            preventStealing: true
            function at(mx) { return sl.snap(sl.from + Math.max(0, Math.min(1, (mx - 10) / track.width)) * (sl.to - sl.from)) }
            onPressed: m => { sl.forceActiveFocus(); var v = at(m.x); if (v !== sl.value) { sl.value = v; sl.moved(v) } }
            onPositionChanged: m => { if (pressed) { var v = at(m.x); if (v !== sl.value) { sl.value = v; sl.moved(v) } } }
            onReleased: sl.committed(sl.value)
        }
    }
    Keys.onLeftPressed: nudge(-step)
    Keys.onRightPressed: nudge(step)
    Timer { id: commitTimer; interval: 450; onTriggered: sl.committed(sl.value) }
}
