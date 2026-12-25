import QtQuick
import qs

// Shared fold and header geometry for the instrument and its text preview.
Item {
    id: lens
    required property real openWidth
    required property real openHeight
    required property bool closing
    required property bool luminous
    property real reveal: 0
    property alias casing: glass
    readonly property real contentOpacity: Math.max(0, (reveal - .88) / .12)
    width: 280 + reveal * (openWidth - 280)
    height: 56 + reveal * (openHeight - 56)
    Behavior on reveal {
        enabled: !Theme.calm
        NumberAnimation { duration: lens.closing ? 155 : 310; easing.type: Easing.InOutCubic }
    }
    // Seat the lens across the top edge. Leave its upper arc clear of the header.
    Glass {
        id: glass
        y: 20 * lens.reveal
        width: lens.width
        height: lens.height - y
        reveal: lens.reveal
        opacity: (lens.luminous || lens.closing) ? lens.reveal : 1
    }
}
