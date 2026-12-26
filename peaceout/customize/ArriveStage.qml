import QtQuick
import QtQuick.Window
import Quickshell.Io
import "../../longboard/customize"

// The desktop after a restart: three windows come back into their places. Every loop is another morning, from the same
// entrances peaceout/lib/glide.py takes one of.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer.
    required property var candidate
    property bool resting: false
    property var entrances: []
    property var edges: []
    readonly property bool ready: desktop.ready && entrances.length > 0
    readonly property bool moving: ready && visible && !resting && !studio.calm && Window.active
    onCandidateChanged: again()
    onMovingChanged: again()

    property var way: ({across: 0, down: 0, size: 100, ms: 300, curve: [.2, .9, .2, 1]})
    property var lit: ["#ffd27a", "#ff8f6b"]
    property int turn: 1
    property string last: ""
    function again() {
        for (const w of windows.children) if (w.rest) w.rest()
        if (!moving) return
        if (candidate !== "place") {
            const others = entrances.filter(e => e.name !== last)
            const next = others[Math.floor(Math.random() * others.length)]
            const reach = .85 + Math.random() * .35, light = edges.find(e => new Date().getHours() < e.until)
            last = next.name
            turn = Math.random() < .5 ? 1 : -1
            way = Object.assign({}, next, {ms: next.ms * (.9 + Math.random() * .22), across: next.across * reach, down: next.down * reach})
            lit = light.colors.map(c => "#" + c)
        } else way = {across: 0, down: 0, size: 100, ms: 220, curve: [.2, .9, .2, 1]}
        // Apps open at their own speed.
        const order = [0, 1, 2].sort(() => Math.random() - .5)
        let at = 500
        for (const i of order) { windows.children[i].come(at); at += 180 + Math.random() * 520 }
        loop.interval = at + way.ms + 2200
        loop.restart()
    }
    Timer { id: loop; onTriggered: stage.again() }
    FileView {
        path: stage.studio.rootPath + "/peaceout/lib/glide.json"
        onLoaded: { try { const all = JSON.parse(text()); stage.edges = all.edges; stage.entrances = all.entrances } catch (e) {} }
    }

    component Back: Item {
        id: back
        required property string picture
        property real side: 0
        property real level: 0
        property real dx: 0
        property real dy: 0
        property real glow: 0
        function come(after) {
            opacity = 0
            const w = stage.way, flip = w.turn ? stage.turn : 0
            dx = desktop.width * (side * w.across)
            dy = desktop.height * (w.turn ? side * flip * w.down : w.down)
            scale = w.size / 100
            glow = w.name ? 1 : 0
            wait.duration = after
            arrive.restart()
        }
        function rest() { arrive.stop(); opacity = 1; dx = dy = glow = 0; scale = 1 }
        transform: Translate { x: back.dx; y: back.dy }
        SequentialAnimation {
            id: arrive
            PauseAnimation { id: wait }
            ParallelAnimation {
                NumberAnimation { target: back; property: "opacity"; to: 1; duration: 200 }
                NumberAnimation { target: back; property: "dx"; to: 0; duration: stage.way.ms; easing.type: Easing.BezierSpline; easing.bezierCurve: stage.way.curve.concat([1, 1]) }
                NumberAnimation { target: back; property: "dy"; to: 0; duration: stage.way.ms; easing.type: Easing.BezierSpline; easing.bezierCurve: stage.way.curve.concat([1, 1]) }
                NumberAnimation { target: back; property: "scale"; to: 1; duration: stage.way.ms; easing.type: Easing.BezierSpline; easing.bezierCurve: stage.way.curve.concat([1, 1]) }
                NumberAnimation { target: back; property: "glow"; to: 0; duration: 900 }
            }
        }
        Rectangle { anchors.fill: parent; radius: 14; color: "#3a334a" }
        Rectangle {
            anchors.fill: parent; radius: 14; opacity: back.glow
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: stage.lit[0] }
                GradientStop { position: 1; color: stage.lit[1] }
            }
        }
        Rectangle {
            anchors { fill: parent; margins: 2 }
            radius: 12; color: "#14111b"; clip: true
            Image { anchors { fill: parent; margins: 3 } source: Qt.resolvedUrl("arrive/" + back.picture + ".png"); mipmap: true; asynchronous: true }
        }
    }

    Item {
        id: screen
        readonly property real shape: desktop.width / Math.max(1, desktop.height)
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * shape)); height: Math.floor(width / shape)
        clip: true
        Desktop {
            id: desktop
            studio: stage.studio; scale: screen.width / width; transformOrigin: Item.TopLeft
            Item {
                id: windows
                readonly property real gap: 6
                // Below the bar, split the way the windows were.
                x: 8; y: 35 + 8; width: desktop.width - 16; height: desktop.height - y - 8
                visible: stage.ready
                Back { picture: "browser"; side: -1; width: (windows.width - windows.gap) * .55; height: windows.height }
                Back { picture: "terminal"; side: 1; x: windows.width * .55 + windows.gap; width: windows.width - x; height: (windows.height - windows.gap) * .4 }
                Back { picture: "files"; side: 1; x: windows.width * .55 + windows.gap; y: windows.height * .4 + windows.gap; width: windows.width - x; height: windows.height - y }
            }
        }
    }
}
