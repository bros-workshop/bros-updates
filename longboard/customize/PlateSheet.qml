import QtQuick

// One picture taken apart by color (plates/, made by longboard/tools/color-plates.py). `colors` names a color for every
// share, and each PlatePart shows a piece of it in those. A new set of colors fades in.
Item {
    id: sheet
    required property string scene
    // This scene's entry in plates.json.
    property var plan: null
    property var colors: null
    property bool calm: false
    readonly property var plates: plan?.plates || []
    readonly property alias images: pictures
    readonly property bool ready: plates.length > 0 && !!shown && pictures.count === 8
        && plates.every((_, i) => pictures.itemAt(i)?.status === Image.Ready)
    property var before: null
    property var shown: null
    property real turn: 1
    visible: false

    onColorsChanged: {
        if (!colors) return
        fade.stop()
        before = shown ? blend() : colors
        shown = colors
        turn = calm || before === colors ? 1 : 0
        if (turn < 1) fade.start()
    }
    NumberAnimation { id: fade; target: sheet; property: "turn"; to: 1; duration: sheet.length; easing.type: Easing.OutQuad }
    property int length: 140
    function blend() {
        const now = {}
        for (const key in shown) {
            const a = Qt.color(before[key] ?? shown[key]), b = Qt.color(shown[key])
            now[key] = Qt.rgba(a.r + (b.r - a.r) * turn, a.g + (b.g - a.g) * turn, a.b + (b.b - a.b) * turn, 1)
        }
        return now
    }
    // What each of a plate's three channels adds to a pixel: red, green, blue and how solid it is.
    readonly property var paints: {
        const now = shown ? turn < 1 ? blend() : shown : {}
        const adds = {own_r: [1, 0, 0, 0], own_g: [0, 1, 0, 0], own_b: [0, 0, 1, 0], wall: [0, 0, 0, -1]}
        return Array.from({length: 8}, (_, i) => {
            const c = [0, 1, 2].map(n => {
                const name = plates[i]?.[n]
                if (!name) return [0, 0, 0, 0]
                if (adds[name]) return adds[name]
                const color = Qt.color(now[name] || "black")
                return [color.r, color.g, color.b, 0]
            })
            const row = n => [c[0][n], c[1][n], c[2][n], n === 3 && !i ? 1 : 0]
            return Qt.matrix4x4(...row(0), ...row(1), ...row(2), ...row(3))
        })
    }
    Repeater {
        id: pictures
        model: 8
        Image {
            required property int index
            // A scene with fewer plates adds nothing for the rest.
            source: sheet.plates.length ? Qt.resolvedUrl("plates/" + sheet.scene + "-" + Math.min(index, sheet.plates.length - 1) + ".png") : ""
            asynchronous: true; mipmap: true; visible: false
        }
    }
}
