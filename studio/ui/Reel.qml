import QtQuick

// A short recording of the real thing for a tile: one picture with its frames stacked, each 300 by 86.
// The page holds the clock, so all its tiles move in the same repaint.
Item {
    id: reel
    required property string film
    property int fps: 12
    // The frame that says the most, shown while nothing moves.
    property int rest: 0
    // Seconds since the reels of the page started, below 0 when they rest.
    property real clock: -1
    readonly property int frames: Math.max(1, Math.round(sheet.implicitHeight / 86))
    readonly property int frame: clock < 0 ? Math.min(rest, frames - 1) : Math.floor(clock * fps + 0.01) % frames
    clip: true
    Image {
        id: sheet
        // A hair closer than it must be, so no neighbor shows at the edge.
        readonly property real closer: Math.max(reel.width / 300, reel.height / 86) * 1.02
        source: reel.film; asynchronous: true
        width: 300 * closer; height: implicitHeight * closer
        x: (reel.width - width) / 2
        y: (reel.height - 86 * closer) / 2 - reel.frame * 86 * closer
    }
}
