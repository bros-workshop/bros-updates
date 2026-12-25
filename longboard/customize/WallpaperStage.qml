import QtQuick
import QtQuick.Window
import Quickshell.Io

// The Wallpapers page on your own pictures: how one becomes the next, and how one fits the screen.
// The shell's own shader draws it (tools/wallpaper-shader.py). A picture moves only while the page is in use.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer, or the number under the slider.
    required property var candidate
    property bool resting: false
    readonly property bool fits: option.key === "noctalia.wallpaper_fill"
    readonly property bool panels: option.key === "wallpapers.transition_ms"
    readonly property var pair: (panels ? found.panels : found.pictures) || []
    readonly property int ms: Math.max(0, Number(panels ? candidate : found.ms) || 0)
    readonly property bool ready: pair.length === 2 && here.status === Image.Ready && next.status === Image.Ready
    readonly property bool moving: ready && !fits && !resting && !studio.calm && visible && Window.active
    // The compositor's own numbers: Qt rounds a scale like 1.5 up.
    readonly property var screens: found.screens?.length ? found.screens
        : [{name: Screen.name, x: 0, y: 0, width: Screen.width, height: Screen.height, scale: 1}]
    readonly property var screen: screens.find(s => s.name === Screen.name) || screens[0]
    property var found: ({})
    property bool turned: false
    // Without motion, halfway is the only frame that shows a change.
    readonly property string scene: [option.key, candidate, ms, moving, studio.calm, ready].join()
    onSceneChanged: {
        show.stop()
        art.u_progress = studio.calm && !fits ? .5 : 0
        if (moving) show.start()
    }

    Process {
        command: [stage.studio.rootPath + "/longboard/bin/bro-wallpaper", "choices", "stage"]
        running: true
        stdout: StdioCollector { onStreamFinished: { try { stage.found = JSON.parse(text) } catch (e) {} } }
    }

    // Each change gets new numbers, in the shell's ranges (randomizeParams in qoopa/src/shell/wallpaper/wallpaper.cpp).
    function deal() {
        const between = (low, high) => low + Math.random() * (high - low)
        art.u_direction = Math.floor(between(0, 4))
        art.u_centerX = between(.2, .8)
        art.u_centerY = between(.2, .8)
        art.u_stripeCount = Math.round(between(4, 24))
        art.u_angle = between(0, 360)
        const cells = {honeycomb: [.02, .06], pixel: [.02, .05], diamond: [.0345, .069]}[candidate]
        if (cells) art.u_cellSize = between(cells[0], cells[1])
    }
    SequentialAnimation {
        id: show
        loops: Animation.Infinite
        PauseAnimation { duration: 350 }
        ScriptAction { script: stage.deal() }
        NumberAnimation { target: art; property: "u_progress"; from: 0; to: 1; duration: Math.max(1, stage.ms); easing.type: Easing.InOutCubic }
        PauseAnimation { duration: 900 }
        ScriptAction { script: { stage.turned = !stage.turned; art.u_progress = 0 } }
    }

    component Picture: Image {
        property var what
        visible: false
        asynchronous: true
        mipmap: true
        source: what ? stage.studio.localUrl(what.file) : ""
        sourceSize.width: Math.min(what?.width || 1, Math.ceil(frame.width * Screen.devicePixelRatio) * (stage.fits ? 2 : 1))
    }
    Picture { id: here; what: stage.pair[0] }
    Picture { id: next; what: stage.pair[1] }

    Rectangle {
        id: frame
        readonly property real shape: stage.screen.width / Math.max(1, stage.screen.height)
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * shape))
        height: Math.floor(width / shape)
        color: "black"
        border.color: Qt.tint(stage.studio.panel, Qt.alpha(stage.studio.accent, .48))
        ShaderEffect {
            id: art
            anchors.fill: parent
            anchors.margins: 1
            visible: stage.ready
            fragmentShader: Qt.resolvedUrl("wallpaper.frag.qsb")
            readonly property var from: stage.pair[stage.turned ? 1 : 0]
            readonly property var to: stage.pair[stage.turned ? 0 : 1]
            property var u_source1: stage.turned ? next : here
            property var u_source2: stage.turned ? here : next
            property real u_imageWidth1: from?.width || 1
            property real u_imageHeight1: from?.height || 1
            property real u_imageWidth2: to?.width || 1
            property real u_imageHeight2: to?.height || 1
            // The names follow the shell's own order (config_types.h).
            readonly property var effects: ["fade", "wipe", "disc", "stripes", "zoom", "honeycomb", "vortex", "pixel", "diamond", "golden", "melt", "crt"]
            property real effect: stage.fits || stage.panels ? 0 : Math.max(0, effects.indexOf(stage.candidate))
            property real u_fillMode: Math.max(0, ["center", "crop", "fit", "stretch", "repeat", "span"]
                .indexOf(stage.fits && stage.candidate !== "keep" ? stage.candidate : stage.found.fill || "crop"))
            property real u_progress: 0
            property real u_sourceKind1: 0
            property real u_sourceKind2: 0
            property color u_sourceColor1: "black"
            property color u_sourceColor2: "black"
            property color u_fillColor: "black"
            property real u_screenWidth: stage.screen.width
            property real u_screenHeight: stage.screen.height
            property real u_aspectRatio: frame.shape
            property real u_smoothness: .3
            property real u_direction: 0
            property real u_centerX: .5
            property real u_centerY: .5
            property real u_stripeCount: 12
            property real u_angle: 0
            property real u_cellSize: .05
            // Span: one picture over every screen, each at its place.
            readonly property rect all: {
                const s = stage.screens, x = Math.min(...s.map(o => o.x)), y = Math.min(...s.map(o => o.y))
                return Qt.rect(x, y, Math.max(...s.map(o => o.x + o.width / o.scale)) - x, Math.max(...s.map(o => o.y + o.height / o.scale)) - y)
            }
            property point u_spanOffset: Qt.point(stage.screen.x - all.x, stage.screen.y - all.y)
            property size u_spanMonitorSize: Qt.size(stage.screen.width / stage.screen.scale, stage.screen.height / stage.screen.scale)
            property size u_spanTotalSize: Qt.size(all.width, all.height)
        }
        Text {
            anchors { left: parent.left; bottom: parent.bottom; margins: 9 }
            visible: stage.fits && stage.ready
            padding: 5
            text: stage.pair[0]?.width + " × " + stage.pair[0]?.height + " picture, " + stage.screen.width + " × " + stage.screen.height + " screen"
            color: stage.studio.ink
            style: Text.Outline
            styleColor: "#b0000000"
            font.family: stage.studio.face
            font.pixelSize: 13
        }
    }
}
