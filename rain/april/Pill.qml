import QtQuick
import QtQuick.Effects
import "words.js" as W

// The way out. It is never a joke, and once it is here it never moves.
Item {
    id: pill
    property point from: Qt.point(-1, -1)
    property real carried: 0                    // how far Little Bro still has to push it
    readonly property bool solid: true
    width: words.width + 44; height: 42
    readonly property real homeX: Math.round((show.width - width) / 2)
    readonly property real homeY: show.height - height - 14
    x: homeX - carried; y: homeY
    Rectangle {
        anchors.fill: parent; radius: height / 2; color: show.alpha(show.mix(show.pal.bg, show.pal.surface, .4), .97); border.color: area.containsMouse ? "#ffffff" : show.pal.accent; border.width: 2
        layer.enabled: !show.plain
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: show.pal.accent; shadowBlur: 1; shadowOpacity: .7; shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 32; autoPaddingEnabled: true }
    }
    Text { id: words; anchors.centerIn: parent; text: W.pill; color: show.pal.fg; font.family: show.face; font.pixelSize: 16; font.weight: Font.DemiBold }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: show.finish("pill") }
    Component.onCompleted: if (from.x >= 0 && !show.calm) fly.start()
    function pat() { if (!show.calm) patted.restart() }
    SequentialAnimation {
        id: patted
        NumberAnimation { target: pill; property: "scale"; to: .93; duration: 90; easing.type: Easing.OutQuad }
        NumberAnimation { target: pill; property: "scale"; to: 1; duration: 260; easing.type: Easing.OutBack }
    }
    ParallelAnimation {
        id: fly
        NumberAnimation { target: pill; property: "x"; from: pill.from.x - pill.width / 2; to: pill.homeX; duration: 620 / show.speed; easing.type: Easing.InOutCubic }
        NumberAnimation { target: pill; property: "y"; from: pill.from.y - 20; to: pill.homeY; duration: 620 / show.speed; easing.type: Easing.InBack }
        NumberAnimation { target: pill; property: "scale"; from: 1.9; to: 1; duration: 620 / show.speed; easing.type: Easing.OutCubic }
        onFinished: { pill.x = Qt.binding(() => pill.homeX - pill.carried); pill.y = Qt.binding(() => pill.homeY) }
    }
}
