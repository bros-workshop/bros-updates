import QtQuick
import "../../longboard/customize"

// A game in its window on your desktop, or over all of it. The game is real and plays itself.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer.
    required property var candidate
    property bool resting: false
    readonly property bool ready: desktop.ready
    readonly property bool full: candidate === "on"
    // One window, tiled: under the bar, with the desktop's gaps.
    readonly property var live: !ready ? null : ({
        command: studio.page.guest, on: true, guest_glass: true, fills: true,
        place: Qt.rect(screen.x + gap * 10 * zoom, screen.y + gap * 46 * zoom,
                       screen.width - gap * 20 * zoom, screen.height - gap * 56 * zoom)
    })
    readonly property real zoom: screen.width / desktop.width
    property real gap: full ? 0 : 1
    Behavior on gap { NumberAnimation { duration: stage.studio.calm ? 0 : 220; easing.type: Easing.OutCubic } }
    Item {
        id: screen
        readonly property real shape: desktop.width / Math.max(1, desktop.height)
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * shape)); height: Math.floor(width / shape)
        clip: true
        Desktop { id: desktop; studio: stage.studio; scale: stage.zoom; transformOrigin: Item.TopLeft }
    }
}
