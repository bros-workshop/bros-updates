import QtQuick
import QtQuick.Window
import Quickshell.Io

// The Background page on your own pictures: how one becomes the next. A picture moves only while the page is in use.
// BackgroundStage.qml shows which picture it is and how it sits on the screen.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer, or the number under the slider.
    required property var candidate
    property bool resting: false
    readonly property bool panels: option.key === "wallpapers.transition_ms"
    readonly property var pair: (panels ? found.panels : found.pictures) || []
    readonly property int ms: Math.max(0, Number(panels ? candidate : found.ms) || 0)
    readonly property bool ready: pair.length === 2 && here.status === Image.Ready && next.status === Image.Ready
    readonly property bool moving: ready && !resting && !studio.calm && visible && Window.active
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
        art.progress = studio.calm ? .5 : 0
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
        NumberAnimation { target: art; property: "progress"; from: 0; to: 1; duration: Math.max(1, stage.ms); easing.type: Easing.InOutCubic }
        PauseAnimation { duration: 900 }
        ScriptAction { script: { stage.turned = !stage.turned; art.progress = 0 } }
    }

    component Picture: Image {
        property var what
        visible: false
        asynchronous: true
        mipmap: true
        source: what ? stage.studio.localUrl(what.file) : ""
        sourceSize.width: Math.min(what?.width || 1, Math.ceil(frame.width * Screen.devicePixelRatio))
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
        WallpaperArt {
            id: art
            anchors.fill: parent
            anchors.margins: 1
            visible: stage.ready
            readonly property var first: ({image: here, width: stage.pair[0]?.width, height: stage.pair[0]?.height})
            readonly property var second: ({image: next, width: stage.pair[1]?.width, height: stage.pair[1]?.height})
            from: stage.turned ? second : first
            to: stage.turned ? first : second
            fill: stage.found.fill || "crop"
            change: stage.panels ? "fade" : stage.candidate || "fade"
            screen: stage.screen
            screens: stage.screens
        }
    }
}
