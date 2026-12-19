import QtQuick
import QtQuick.Effects
import qs

// The coach card: chamfered smoked glass with a rainbow neon edge, an accent glow and fine grain; the house
// scanlines run over the lit edge on entrance and on every chapter change (subtle, then gone).
Item {
    id: card
    property real cut: Theme.chamfer
    property bool glow: true
    property bool solid: false
    property real scanlines: 0            // 0..1, animated by the owner
    default property alias content: inner.data
    property alias innerItem: inner

    Chamfer {
        id: body
        anchors.fill: parent
        cut: card.cut
        fill: card.solid ? Theme.bg : Theme.alpha(Theme.bg, 0.78)
        doubleEdge: true
        inset: 7
        edgeWidth: 1.6
        layer.enabled: card.glow
        layer.effect: MultiEffect {
            shadowEnabled: true
            shadowColor: Theme.accent
            shadowBlur: 0.9
            shadowOpacity: 0.55
            shadowHorizontalOffset: 0
            shadowVerticalOffset: 0
            blurMax: 40
            autoPaddingEnabled: true
        }
    }
    // sheen: a soft vertical light on the glass
    Rectangle {
        anchors.fill: parent
        anchors.margins: 2
        opacity: 0.07
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.fg }
            GradientStop { position: 0.35; color: "transparent" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    Image {
        anchors.fill: parent
        anchors.margins: 2
        source: Theme.asset("grain.png")
        fillMode: Image.Tile
        opacity: 0.6
    }
    // the house scanlines over the lit parts (entrance / chapter change)
    Image {
        anchors.fill: parent
        source: Theme.asset("scanlines.png")
        fillMode: Image.Tile
        opacity: card.scanlines * 0.45
        visible: opacity > 0.01
        smooth: false
    }
    Item {
        id: inner
        anchors.fill: parent
    }
}
