import QtQuick
import QtQuick.Window
import Quickshell.Io
import "../../longboard/customize"

// The desktop entrance over your own desktop: its own shader (tools/entrance-shader.py), taking as long as it will.
Item {
    id: stage
    required property var studio
    required property var option
    // The style under the pointer, or the seconds under the slider.
    required property var candidate
    property bool resting: false
    property var look: null
    readonly property bool ready: !!look && desktop.ready && (wordmark.status === Image.Ready || !look.wordmark)
    readonly property bool moving: ready && visible && !resting && !studio.calm && Window.active
    function chosen(name, usual) {
        studio.revision
        const key = "dropin." + name
        return option.key === key ? candidate : studio.options(studio.page).find(o => o.key === key)?.current ?? usual
    }
    readonly property string kind: chosen("entrance", "iris")
    readonly property real seconds: Math.max(.2, Number(chosen("entrance_duration", 1.6)) || 1.6)
    readonly property bool marked: chosen("entrance_wordmark", true) !== false
    // How long the ring waits first. A longer look at it when the wordmark is what changes.
    readonly property real wait: kind === "none" ? .5 : option.key === "dropin.entrance_wordmark" ? 1.6 : .8
    property real t: 0
    property real u: 0
    onKindChanged: start()
    onMarkedChanged: start()
    onMovingChanged: start()
    // Without motion, the frame that shows it best.
    function start() {
        t = moving ? 0 : wait
        u = moving ? 0 : option.key === "dropin.entrance_wordmark" ? 0 : kind === "iris" ? .42 : Math.min(.9, .85 / seconds)
    }
    FrameAnimation {
        running: stage.moving
        onTriggered: {
            stage.t += frameTime
            if (stage.t > stage.wait) stage.u = Math.min(1, stage.u + (stage.kind === "none" ? 1 : frameTime / stage.seconds))
            if (stage.u >= 1) { if (over < 0) over = stage.t; if (stage.t > over + 1.4) { over = -1; stage.start() } }
            else over = -1
        }
        property real over: -1
    }

    Process {
        command: ["python3", "-B", stage.studio.rootPath + "/dropin/lib/studio_stage.py", "entrance"]
        running: true
        stdout: StdioCollector { onStreamFinished: { try { stage.look = JSON.parse(text) } catch (e) {} } }
    }
    Item {
        id: screen
        readonly property real shape: desktop.width / Math.max(1, desktop.height)
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * shape)); height: Math.floor(width / shape)
        clip: true
        Desktop { id: desktop; studio: stage.studio; scale: screen.width / width; transformOrigin: Item.TopLeft }
        Image { id: wordmark; source: stage.look?.wordmark ? stage.studio.localUrl(stage.look.wordmark) : ""; visible: false }
        Rectangle { anchors.fill: parent; visible: stage.kind === "none" && stage.moving && stage.u < 1; color: stage.look?.bg || "black" }
        ShaderEffect {
            function rgb(name) { const c = Qt.color(name || "black"); return Qt.vector3d(c.r, c.g, c.b) }
            readonly property var stops: stage.look?.rainbow || []
            anchors.fill: parent
            visible: stage.ready && stage.kind !== "none" && stage.u < 1
            fragmentShader: Qt.resolvedUrl("entrance.frag.qsb")
            property var wm: wordmark
            property vector2d res: Qt.vector2d(width * Screen.devicePixelRatio, height * Screen.devicePixelRatio)
            property real u: stage.u
            property real hold: stage.t
            property int mode: stage.kind === "iris" ? 0 : 1
            property vector3d bg: rgb(stage.look?.bg)
            property vector3d fg: rgb(stage.look?.fg)
            property int nstops: Math.min(8, stops.length)
            property real dur: stage.seconds
            // Lines drawn for a whole screen would vanish in a smaller one.
            property real u_px: Math.max(1, res.x / desktop.width)
            property vector2d wm_px: Qt.vector2d(wordmark.implicitWidth, wordmark.implicitHeight)
            property real wm_ref: stage.look?.wordmark_ref || 1080
            property real wm_on: stage.marked && stage.look?.wordmark ? 1 : 0
            property vector3d stop0: rgb(stops[0])
            property vector3d stop1: rgb(stops[1])
            property vector3d stop2: rgb(stops[2])
            property vector3d stop3: rgb(stops[3])
            property vector3d stop4: rgb(stops[4])
            property vector3d stop5: rgb(stops[5])
            property vector3d stop6: rgb(stops[6])
            property vector3d stop7: rgb(stops[7])
        }
    }
}
