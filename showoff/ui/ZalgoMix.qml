import QtQuick
import qs

// The pointer's split planes and band slips (fluid/effects/zalgo.c), on the film clock.
// At 12 ticks per second a bar breaks, settles for a beat, then tears again.
Item {
    id: ink
    required property Text label
    required property int tick
    readonly property int phase: tick % 24
    readonly property real energy: phase < 7 ? 1 : phase < 12 ? (12 - phase) / 5
                                            : phase < 19 ? 0 : (phase - 18) / 5
    readonly property real unit: label.font.pixelSize / 20
    readonly property real split: unit * (0.8 + energy * 2.3)
    readonly property var cuts: [0, .32, .44, .54, .69, 1]
    readonly property var slips: [-4, 7, -9, 3, -2]

    Repeater {
        model: ink.slips.length
        Item {
            id: band
            required property int index
            readonly property int jitter: (ink.tick * (index + 2) + index) % 7 - 3
            x: Math.round(ink.unit * ink.energy * (ink.slips[index] + jitter))
            y: Math.round(ink.cuts[index] * ink.height)
            width: ink.width
            height: Math.round(ink.cuts[index + 1] * ink.height) - y
            clip: true
            Repeater {
                model: 3
                Text {
                    required property int index
                    Accessible.ignored: true
                    x: index === 0 ? -ink.split : index === 1 ? ink.split : 0
                    y: -band.y
                    width: ink.width
                    elide: Text.ElideRight
                    text: ink.label.text
                    font: ink.label.font
                    color: index === 0 ? Theme.accent2 : index === 1 ? Theme.accent : Theme.fg
                    opacity: index === 2 ? 1 : .72
                }
            }
        }
    }

    // Little stacks of scan lines above and below the type, without changing its metrics.
    Repeater {
        model: 9
        Column {
            required property int index
            x: ink.label.contentWidth * (index + 1) / 10 + (ink.tick + index * 3) % 5
            y: index % 2 ? ink.height * .82 : ink.height * .18 - height
            spacing: 1
            opacity: .25 + .65 * ink.energy
            Repeater {
                model: 2 + index % 3
                Rectangle {
                    required property int index
                    x: index % 2 * 2
                    width: (index + 2) * ink.unit
                    height: 1
                    color: index % 2 ? Theme.accent : Theme.accent2
                }
            }
        }
    }
}
