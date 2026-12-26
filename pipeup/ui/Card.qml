import QtQuick
import QtQuick.Effects
import qs

// The card every Pipe Up dialog sits on: chamfered smoked glass with the deck's rainbow neon edge and an accent halo,
// a white-hot beam along the top edge, and the house scanlines, which run over the lit edge as the card warms up
// and then fade to a hint. Header: who is asking (eyebrow) and what (title).
Item {
    id: card
    property string source: ""
    property string title: ""
    property string meta: ""              // a short fact on the right of the eyebrow ("1,284 lines")
    property real warm: 0                 // 0..1, the entrance; the owner animates it
    default property alias content: body.data
    readonly property alias bodyItem: body

    // the glow and the glass
    Chamfer {
        id: glass
        anchors.fill: parent
        fill: Theme.alpha(Theme.mix(Theme.bg, Theme.surface, 0.35), 0.86)
        doubleEdge: true
        inset: 7
        edgeWidth: 1.6
        layer.enabled: true
        layer.effect: MultiEffect {
            shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 1.0; shadowOpacity: 0.32 + 0.28 * card.warm
            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 48; autoPaddingEnabled: true
        }
    }
    // sheen: soft light falling from the top of the glass, and fine grain so the dark body reads as a material
    Rectangle {
        anchors.fill: parent; anchors.margins: 2
        opacity: 0.07
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.fg }
            GradientStop { position: 0.3; color: "transparent" }
        }
    }
    Image {
        anchors.fill: parent; anchors.margins: 3
        source: Theme.asset("grain.png"); fillMode: Image.Tile; opacity: 0.45
    }
    // the beam: a hairline of the deck's rainbow along the top edge with a white-hot core, under scanlines
    Item {
        id: beam
        x: Theme.chamfer + 18; y: 0
        width: parent.width - x - 40; height: 3
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.alpha(Theme.rb(0), 0) }
                GradientStop { position: 0.18; color: Theme.rb(1) }
                GradientStop { position: 0.5; color: Theme.mix(Theme.rb(3), Theme.hot, 0.55) }
                GradientStop { position: 0.82; color: Theme.rb(5) }
                GradientStop { position: 1.0; color: Theme.alpha(Theme.rb(6), 0) }
            }
            layer.enabled: true
            layer.effect: MultiEffect { blurEnabled: true; blur: 0.35; blurMax: 12; brightness: 0.05; autoPaddingEnabled: true }
        }
        transform: Scale { origin.x: beam.width / 2; xScale: 0.15 + 0.85 * card.warm }
        opacity: 0.35 + 0.65 * card.warm
    }
    // the house scanlines: strong while the card warms up, then a hint you notice on a second look
    Image {
        anchors.fill: parent; anchors.margins: 2
        source: Theme.asset("scanlines.png"); fillMode: Image.Tile; smooth: false
        opacity: 0.05 + 0.4 * (1 - card.warm)
    }

    Column {
        id: header
        x: Theme.pad + 6; y: Theme.pad - 4
        width: parent.width - 2 * Theme.pad - 12
        spacing: 6
        Item {
            width: parent.width
            height: eyebrow.implicitHeight
            Text {
                id: eyebrow
                Accessible.role: Accessible.StaticText
                Accessible.name: card.source
                Accessible.ignored: card.source === ""
                text: card.source === "BrOS" ? "BrOS" : card.source.toUpperCase()
                font.family: Theme.fontHud
                font.pixelSize: 12
                font.letterSpacing: 2.4
                color: Theme.mix(Theme.accent, Theme.hot, 0.15)
            }
            Text {
                anchors.right: parent.right
                anchors.baseline: eyebrow.baseline
                Accessible.role: Accessible.StaticText
                Accessible.name: card.meta
                Accessible.ignored: card.meta === ""
                text: card.meta.toUpperCase()
                font.family: Theme.fontHud
                font.pixelSize: 12
                font.letterSpacing: 1.6
                color: Theme.label
            }
        }
        Text {
            width: parent.width
            Accessible.role: Accessible.Heading
            Accessible.name: text
            text: card.title
            elide: Text.ElideRight
            font.family: Theme.fontUi
            font.pixelSize: 24
            font.weight: Font.Bold
            color: Theme.fg
        }
    }
    Item {
        id: body
        x: Theme.pad + 6; y: header.y + header.height + 14
        width: parent.width - 2 * Theme.pad - 12
        height: parent.height - y - Theme.pad + 6
    }
}
