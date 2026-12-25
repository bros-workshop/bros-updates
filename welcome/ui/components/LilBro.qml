import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import qs

// The tutorial guide blinks, leans toward hovered controls and cheers. The opening ring shares the visor.
Item {
    id: lb
    property real size: 46
    property real lean: 0            // -1..1, toward the hovered control
    width: size; height: size

    // the visor: two white-hot LED dashes
    component Visor: Row {
        id: eyes
        required property real size
        property real openness: 1
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -eyes.size * 0.02
        spacing: eyes.size * 0.14
        Repeater {
            model: 2
            Rectangle {
                width: eyes.size * 0.12; height: eyes.size * 0.20 * eyes.openness
                radius: width / 2
                color: Theme.hot
                anchors.verticalCenter: parent.verticalCenter
                layer.enabled: true
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.4; shadowOpacity: 1
                                            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 8; autoPaddingEnabled: true }
            }
        }
    }

    function bounce() { if (!Theme.calm) bounceAnim.restart() }
    function cheer() { if (Theme.calm) { blinkAnim.restart(); return } cheerAnim.restart(); sparks.burst() }

    Item {
        id: body
        anchors.fill: parent
        transform: [
            Rotation { id: spin; origin.x: lb.size / 2; origin.y: lb.size / 2; angle: 0 },
            Translate { id: hop; y: 0 }
        ]
        Shape {
            id: ring
            anchors.fill: parent
            rotation: -ringTurn.angle    // turns the finished picture: the glow is drawn once
            preferredRendererType: Shape.CurveRenderer
            antialiasing: true
            layer.enabled: true
            layer.smooth: true
            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.7; shadowOpacity: 0.85
                                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 18; autoPaddingEnabled: true }
            ShapePath {
                strokeWidth: lb.size * 0.11
                fillColor: Theme.alpha(Theme.bg, 0.92)
                capStyle: ShapePath.RoundCap
                strokeGradient: ConicalGradient {
                    centerX: lb.size / 2; centerY: lb.size / 2; angle: 90
                    GradientStop { position: 0.00; color: Theme.rb(0) }
                    GradientStop { position: 0.17; color: Theme.rb(1) }
                    GradientStop { position: 0.33; color: Theme.rb(2) }
                    GradientStop { position: 0.50; color: Theme.rb(3) }
                    GradientStop { position: 0.67; color: Theme.rb(4) }
                    GradientStop { position: 0.83; color: Theme.rb(6) }
                    GradientStop { position: 1.00; color: Theme.rb(0) }
                }
                PathAngleArc { centerX: lb.size / 2; centerY: lb.size / 2; radiusX: lb.size * 0.40; radiusY: lb.size * 0.40; startAngle: 0; sweepAngle: 360 }
            }
        }
        QtObject { id: ringTurn; property real angle: 0 }
        Visor {
            id: visor
            size: lb.size
            anchors.horizontalCenterOffset: lb.lean * lb.size * 0.08
        }
    }
    Behavior on lean { SpringAnimation { spring: 2.5; damping: 0.3 } }

    // idle: a slow turn of the ring's light, 2 degrees at a time (under a pixel, so 20 steps a second look smooth),
    // and a blink every few seconds. Off when calm.
    Timer { interval: 50; repeat: true; running: !Theme.calm && lb.visible; onTriggered: ringTurn.angle = (ringTurn.angle + 2) % 360 }
    Timer { interval: 4200; repeat: true; running: lb.visible; onTriggered: blinkAnim.restart() }
    SequentialAnimation {
        id: blinkAnim
        NumberAnimation { target: visor; property: "openness"; to: 0.12; duration: 70 }
        NumberAnimation { target: visor; property: "openness"; to: 1; duration: 110 }
    }
    SequentialAnimation {
        id: bounceAnim
        NumberAnimation { target: hop; property: "y"; to: -lb.size * 0.22; duration: 120; easing.type: Easing.OutQuad }
        SpringAnimation { target: hop; property: "y"; to: 0; spring: 4; damping: 0.18 }
    }
    SequentialAnimation {
        id: cheerAnim
        ParallelAnimation {
            NumberAnimation { target: spin; property: "angle"; from: 0; to: 360; duration: 620; easing.type: Easing.OutBack }
            SequentialAnimation {
                NumberAnimation { target: hop; property: "y"; to: -lb.size * 0.35; duration: 200; easing.type: Easing.OutQuad }
                SpringAnimation { target: hop; property: "y"; to: 0; spring: 4; damping: 0.15 }
            }
        }
        PropertyAction { target: spin; property: "angle"; value: 0 }
    }
    // sparks: a burst of rainbow dots
    Item {
        id: sparks
        anchors.centerIn: parent
        width: 1; height: 1
        function burst() { for (var i = 0; i < rep.count; i++) rep.itemAt(i).go() }
        Repeater {
            id: rep
            model: 12
            Rectangle {
                id: sp
                width: 4; height: 4; radius: 2
                color: Theme.rb(index)
                opacity: 0
                property real ang: index / 12 * Math.PI * 2
                function go() { a.restart() }
                ParallelAnimation {
                    id: a
                    NumberAnimation { target: sp; property: "x"; from: 0; to: Math.cos(sp.ang) * lb.size * 0.95; duration: 560; easing.type: Easing.OutCubic }
                    NumberAnimation { target: sp; property: "y"; from: 0; to: Math.sin(sp.ang) * lb.size * 0.95; duration: 560; easing.type: Easing.OutCubic }
                    SequentialAnimation {
                        NumberAnimation { target: sp; property: "opacity"; from: 0; to: 1; duration: 60 }
                        NumberAnimation { target: sp; property: "opacity"; to: 0; duration: 500 }
                    }
                }
            }
        }
    }
}
