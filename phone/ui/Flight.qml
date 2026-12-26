import QtQuick

// One thing on its way from the drawn phone to its tile. No two fly the same: another arc, another tilt, another pace.
Item {
    id: flight
    required property Item tile
    required property Item phone       // where it leaves from
    property url picture
    property string kind: ""
    property color edge: "#5eeae8"
    property color side: "#bc90ff"
    signal away()
    signal landed()

    readonly property real small: phone.width * (.5 + Math.random() * .12)
    readonly property point start: phone.mapToItem(parent, phone.width * (.5 + chance(.1)), phone.height * (.5 + chance(.07)))
    readonly property real tilt: chance(15)
    readonly property real turn: 24 + Math.random() * 30
    readonly property real lift: (Math.random() < .72 ? -1 : .55) * (90 + Math.random() * 190)     // most go over, some under
    readonly property real lean: .22 + Math.random() * .3
    readonly property int pace: 560 + Math.random() * 240
    function chance(most) { return (Math.random() * 2 - 1) * most }

    property real rise: 0      // out of the glass, toward you
    property real way: 0       // and across
    // The grid may still be making room, so the goal is looked up again every step of the way.
    readonly property point goal: { way; return tile && parent ? tile.mapToItem(parent, tile.width / 2, tile.height / 2) : start }
    readonly property point bend: Qt.point(start.x + (goal.x - start.x) * lean, Math.min(start.y, goal.y) + Math.abs(goal.y - start.y) * .3 + lift)
    function along(a, b, c) { return (1 - way) * (1 - way) * a + 2 * way * (1 - way) * b + way * way * c }
    readonly property real size: tile ? small + (tile.width - small) * way : small
    readonly property real up: Math.sin(Math.PI * Math.min(1, way * 1.08))      // how far off the table it is

    width: size; height: size
    x: along(start.x, bend.x, goal.x) - width / 2
    y: along(start.y, bend.y, goal.y) - height / 2
    opacity: Math.min(1, rise * 1.6)
    scale: .35 + .65 * rise + .1 * up
    rotation: tilt * (1 - way) * rise + tilt * .5 * up
    transform: Rotation {
        origin.x: flight.width / 2; origin.y: flight.height / 2
        axis { x: .25; y: 1; z: 0 }
        angle: -flight.turn * flight.up
    }

    Repeater {   // The light it drags along, and its shadow of light on the table.
        model: 4
        delegate: Rectangle {
            required property int index
            anchors.centerIn: parent
            width: parent.width + 6 + index * 9; height: width; radius: 3 + index * 4
            color: "transparent"
            border.width: 5; border.color: Qt.alpha(index % 2 ? flight.side : flight.edge, (.26 - index * .055) * Math.max(flight.up, flight.rise * (1 - flight.way)))
        }
    }
    Rectangle { anchors.fill: parent; color: "#0c192b"; border.width: 1; border.color: Qt.alpha(flight.edge, .5) }
    Image { id: photo; anchors.fill: parent; anchors.margins: 1; source: flight.picture; visible: source != ""; fillMode: Image.PreserveAspectCrop; sourceSize: Qt.size(420, 420) }
    Mark { visible: !photo.visible; anchors.centerIn: parent; width: parent.width * .3; height: width; kind: flight.kind; tint: flight.edge }
    Rectangle {   // A shine that crosses it on the way.
        anchors.fill: parent; clip: true; color: "transparent"
        Rectangle { width: parent.width * .24; height: parent.height * 1.8; rotation: 22; y: -parent.height * .4; x: -width * 2 + (parent.width + width * 4) * flight.way; color: Qt.alpha("white", .2 * flight.up) }
    }
    SequentialAnimation {
        running: true
        NumberAnimation { target: flight; property: "rise"; to: 1; duration: 190; easing.type: Easing.OutBack; easing.overshoot: 1.4 }
        ScriptAction { script: flight.away() }
        NumberAnimation { target: flight; property: "way"; to: 1; duration: flight.pace; easing.type: Easing.BezierSpline; easing.bezierCurve: [.42, .02, .2, 1, 1, 1] }
        ScriptAction { script: { flight.landed(); flight.destroy() } }
    }
}
