import QtQuick
import QtQuick.Shapes
import qs

// The BrOS pick: LongBoard's five-point star filled with the deck rainbow (same shape as wallpick.py's).
Shape {
    id: st
    property real size: 15
    width: size; height: size
    preferredRendererType: Shape.CurveRenderer
    antialiasing: true
    ShapePath {
        strokeWidth: 0.8
        strokeColor: Theme.alpha(Theme.hot, 0.55)
        fillGradient: LinearGradient {
            x1: 0; y1: 0; x2: 0; y2: st.size
            GradientStop { position: 0.0; color: Theme.rb(0) }
            GradientStop { position: 0.25; color: Theme.rb(2) }
            GradientStop { position: 0.5; color: Theme.rb(3) }
            GradientStop { position: 0.75; color: Theme.rb(4) }
            GradientStop { position: 1.0; color: Theme.rb(6) }
        }
        PathPolyline {
            path: {
                var pts = [];
                var w = st.size;
                for (var i = 0; i <= 10; i++) {
                    var r = (i % 2 === 0) ? w / 2 : w / 2 * 0.45;
                    var a = -Math.PI / 2 + i * Math.PI / 5;
                    pts.push(Qt.point(w / 2 + r * Math.cos(a), w / 2 + r * Math.sin(a) + 0.5));
                }
                return pts;
            }
        }
    }
}
