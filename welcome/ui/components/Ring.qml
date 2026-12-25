import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import qs

// The BrOS ring (Drop In's splash, Peace Out's center): ignites clockwise from 12 o'clock with a white-hot head,
// then breathes. `ignite()` replays it.
Item {
    id: r
    property real size: 260
    property real thickness: size * 0.045
    property real sweep: 360
    property real breathe: 1.0
    width: size; height: size

    function ignite() {
        if (Theme.calm) { sweep = 360; return }
        igniteAnim.restart()
    }

    Shape {
        id: arc
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        antialiasing: true
        layer.enabled: true
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 1.0; shadowOpacity: 0.75 * r.breathe
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 64; autoPaddingEnabled: true }
        ShapePath {
            strokeWidth: r.thickness
            fillColor: "transparent"
            capStyle: ShapePath.FlatCap
            strokeGradient: ConicalGradient {
                centerX: r.size / 2; centerY: r.size / 2; angle: 90
                GradientStop { position: 0.00; color: Theme.rb(0) }
                GradientStop { position: 0.17; color: Theme.rb(6) }
                GradientStop { position: 0.33; color: Theme.rb(5) }
                GradientStop { position: 0.50; color: Theme.rb(4) }
                GradientStop { position: 0.67; color: Theme.rb(3) }
                GradientStop { position: 0.83; color: Theme.rb(2) }
                GradientStop { position: 1.00; color: Theme.rb(0) }
            }
            PathAngleArc { centerX: r.size / 2; centerY: r.size / 2; radiusX: r.size / 2 - r.thickness; radiusY: r.size / 2 - r.thickness
                           startAngle: -90; sweepAngle: r.sweep }
        }
        // the white-hot core line
        ShapePath {
            strokeWidth: r.thickness * 0.28
            fillColor: "transparent"
            strokeColor: Theme.alpha(Theme.hot, 0.75)
            PathAngleArc { centerX: r.size / 2; centerY: r.size / 2; radiusX: r.size / 2 - r.thickness; radiusY: r.size / 2 - r.thickness
                           startAngle: -90; sweepAngle: r.sweep }
        }
    }
    // the igniting head
    Rectangle {
        visible: r.sweep > 0 && r.sweep < 359
        width: r.thickness * 2.2; height: width; radius: width / 2
        color: Theme.hot
        x: r.size / 2 + (r.size / 2 - r.thickness) * Math.cos((r.sweep - 90) * Math.PI / 180) - width / 2
        y: r.size / 2 + (r.size / 2 - r.thickness) * Math.sin((r.sweep - 90) * Math.PI / 180) - height / 2
        layer.enabled: true
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.hot; shadowBlur: 1; shadowOpacity: 1
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 24; autoPaddingEnabled: true }
    }
    SequentialAnimation {
        id: igniteAnim
        PropertyAction { target: r; property: "sweep"; value: 0 }
        PauseAnimation { duration: 180 }
        NumberAnimation { target: r; property: "sweep"; to: 360; duration: 1100; easing.type: Easing.InOutCubic }
    }
    // one breath in 4.8 s. 20 steps a second is as fine as the glow's own shades
    property int step: 0
    Timer {
        interval: 50; repeat: true; running: !Theme.calm && r.visible
        onTriggered: { r.step = (r.step + 1) % 96; r.breathe = 0.85 + 0.15 * Math.cos(r.step * Math.PI / 48) }
    }
}
