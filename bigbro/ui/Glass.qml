import QtQuick
import qs

// Two polished edges with a dark gap between them. The translucent rim picks up the
// wallpaper through the same compositor blur used for the Top Shelf island.
Item {
    id: lens
    property real reveal: 1
    readonly property real corner: Math.min(height / 2, 26)
    readonly property color tangent: Theme.spectrum[Theme.spectrum.length - 1]
    Rectangle {
        anchors.fill: parent
        anchors.margins: -2
        radius: lens.corner + 2
        color: "transparent"
        border.color: "#80000000"
    }
    Rectangle {
        anchors.fill: parent
        radius: lens.corner
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.alpha(Theme.bright, 0.9) }
            GradientStop { position: 0.024; color: "#68ffffff" }
            GradientStop { position: 0.08; color: Theme.alpha(Theme.spectrum[0], 0.17) }
            GradientStop { position: 0.35; color: Theme.alpha(Theme.accent, 0.14) }
            GradientStop { position: 0.62; color: Theme.alpha(Theme.second, 0.13) }
            GradientStop { position: 0.93; color: Theme.alpha(lens.tangent, 0.18) }
            GradientStop { position: 0.98; color: "#26ffffff" }
            GradientStop { position: 1; color: Theme.alpha(lens.tangent, 0.9) }
        }
        Rectangle {
            anchors.fill: parent
            radius: lens.corner
            gradient: Gradient {
                GradientStop { position: 0; color: "#b2ffffff" }
                GradientStop { position: 0.05; color: "#00ffffff" }
                GradientStop { position: 0.23; color: "#19050815" }
                GradientStop { position: 0.7; color: "#26050815" }
                GradientStop { position: 0.95; color: "#30050815" }
                GradientStop { position: 1; color: "#8affffff" }
            }
        }
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: 1.4
        radius: lens.corner - 1
        color: Theme.alpha(Theme.base, 0.2)
        border.color: "#66000000"
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: 4
        radius: lens.corner - 4
        border.color: Theme.alpha(Theme.ink, 0.13)
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.alpha(Theme.mix(Theme.glass, Theme.accent, 0.13), 0.78) }
            GradientStop { position: 0.18; color: Theme.alpha(Theme.glass, 0.86) }
            GradientStop { position: 0.83; color: Theme.alpha(Theme.base, 0.89) }
            GradientStop { position: 1; color: Theme.alpha(Theme.mix(Theme.glass, lens.tangent, 0.06), 0.82) }
        }
    }
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 3
        width: parent.width - 14
        height: Math.min(66, parent.height * 0.52)
        radius: lens.corner
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.alpha("#ffffff", 0.16 - lens.reveal * 0.1) }
            GradientStop { position: 0.55; color: "#05ffffff" }
            GradientStop { position: 1; color: "#00ffffff" }
        }
    }
    Repeater {
        model: 2
        Rectangle {
            required property int index
            width: lens.width * (index ? 0.28 : 0.4)
            x: lens.width * (index ? 0.65 : 0.06)
            y: index ? lens.height - 2 : 0
            height: 2
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#00ffffff" }
                GradientStop { position: 0.42; color: "#d0ffffff" }
                GradientStop { position: 1; color: "#00ffffff" }
            }
        }
    }
}
