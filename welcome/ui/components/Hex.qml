import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import qs

// A Peace Out puck: a faceted glass hexagon lit in its own color, glyph inside, label under it. Selected =
// double tron edge, white-hot glyph with a halo.
FocusScope {
    id: hx
    property string glyph: ""
    property string title: ""
    property string sub: ""
    property color tint: Theme.accent
    property bool selected: false
    property bool pick: false
    property real size: 96
    signal clicked()
    implicitWidth: Math.max(size * 1.15, 120)
    implicitHeight: size + 62
    activeFocusOnTab: true
    Accessible.role: Accessible.RadioButton
    Accessible.name: title + (pick ? ", BrOS pick" : "")
    Accessible.description: sub
    Accessible.checkable: true
    Accessible.checked: selected
    Accessible.onPressAction: clicked()
    readonly property bool hot: selected || ma.containsMouse || activeFocus

    Item {
        id: puck
        width: hx.size; height: hx.size * 0.87
        anchors.horizontalCenter: parent.horizontalCenter
        scale: hx.selected ? 1.08 : (ma.containsMouse ? 1.04 : 1.0)
        Behavior on scale { SpringAnimation { spring: Theme.spring; damping: Theme.damping; epsilon: 0.002 } }
        Shape {
            id: hexShape
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            antialiasing: true
            layer.enabled: hx.hot
            layer.effect: MultiEffect {
                shadowEnabled: true; shadowColor: hx.tint; shadowBlur: 0.8; shadowOpacity: hx.selected ? 0.9 : 0.5
                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 32; autoPaddingEnabled: true
            }
            ShapePath {
                strokeWidth: hx.selected ? 2 : 1.3
                strokeColor: Theme.alpha(hx.tint, hx.hot ? 1 : 0.55)
                fillColor: Theme.alpha(Theme.mix(Theme.bg, hx.tint, hx.selected ? 0.22 : 0.08), 0.82)
                joinStyle: ShapePath.MiterJoin
                PathPolyline {
                    path: {
                        var w = puck.width, h = puck.height, p = [];
                        p.push(Qt.point(w * 0.25, 0)); p.push(Qt.point(w * 0.75, 0)); p.push(Qt.point(w, h / 2));
                        p.push(Qt.point(w * 0.75, h)); p.push(Qt.point(w * 0.25, h)); p.push(Qt.point(0, h / 2)); p.push(Qt.point(w * 0.25, 0));
                        return p;
                    }
                }
            }
            ShapePath {
                strokeWidth: hx.selected || hx.activeFocus ? 1 : 0
                strokeColor: Theme.alpha(Theme.hot, hx.selected || hx.activeFocus ? 0.55 : 0)
                fillColor: "transparent"
                PathPolyline {
                    path: {
                        var w = puck.width, h = puck.height, i = 7, p = [];
                        p.push(Qt.point(w * 0.25 + i * 0.6, i)); p.push(Qt.point(w * 0.75 - i * 0.6, i)); p.push(Qt.point(w - i, h / 2));
                        p.push(Qt.point(w * 0.75 - i * 0.6, h - i)); p.push(Qt.point(w * 0.25 + i * 0.6, h - i)); p.push(Qt.point(i, h / 2));
                        p.push(Qt.point(w * 0.25 + i * 0.6, i));
                        return p;
                    }
                }
            }
        }
        Text {
            anchors.centerIn: parent
            text: hx.glyph
            font.family: Theme.fontGlyph
            font.pixelSize: hx.size * 0.36
            color: hx.selected ? Theme.hot : hx.tint
            style: hx.selected ? Text.Outline : Text.Normal
            styleColor: Theme.alpha(hx.tint, 0.6)
        }
        Star { visible: hx.pick; size: 16; anchors.right: parent.right; anchors.top: parent.top; anchors.rightMargin: 6 }
    }
    Column {
        anchors.top: puck.bottom
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width
        spacing: 2
        Text { objectName: "lbl:hex"; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: hx.title; font.family: Theme.fontUi
               font.pixelSize: 14 * Theme.ts; font.weight: Font.Bold; color: hx.selected ? Theme.hot : Theme.fg }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: hx.sub; font.family: Theme.fontUi
               font.pixelSize: 11 * Theme.ts; color: Theme.muted; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight }
    }
    MouseArea { id: ma; anchors.fill: puck; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: { hx.forceActiveFocus(); hx.clicked() } }
    Keys.onReturnPressed: hx.clicked()
    Keys.onSpacePressed: hx.clicked()
}
