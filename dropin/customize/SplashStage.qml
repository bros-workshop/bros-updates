import QtQuick
import QtQuick.Window
import Quickshell.Io
import "splash.js" as Splash

// The boot splash on the Boot page: its own script, with the pictures it has for your Deck, from the ring drawing itself to
// the frame that signing in starts from. Then it starts over, and Shuffle goes on to the next one.
Item {
    id: stage
    required property var studio
    required property var option
    // The splash under the pointer, or the pool.
    required property var candidate
    property bool resting: false
    property var made: null
    property var lines: []
    property string source: ""
    readonly property bool ready: field.children.length > 0 || none
    readonly property bool none: candidate === "off"
    readonly property bool moving: visible && !resting && !studio.calm && Window.active
    readonly property var pool: Array.isArray(candidate) ? candidate : candidate === "shuffle" ? made?.rotation || [] : [candidate]
    property int turn: 0
    readonly property string act: pool.length ? pool[turn % pool.length] : ""
    readonly property string scene: made && source && !none && (lines.length || !act.startsWith("verbose")) ? act : ""
    onPoolChanged: turn = 0
    onSceneChanged: play()

    property var calls: null
    property real t: 0
    property int next: 0
    // Seconds until it hands over to the sign-in screen, and until it starts again.
    readonly property real over: act.startsWith("verbose") ? 5.2 : 7.4
    // How it ends, for the sign-in transition (SignInStage.qml): only its last seconds, once.
    property string ending: ""
    signal ended
    function play() {
        for (const sprite of Array.from(field.children)) sprite.destroy()
        calls = null
        t = 0; next = 0
        if (!scene) return
        calls = Splash.start(source, field, scene)
        // Without motion, the frame that shows it best.
        const from = ending ? over - 1.8 : moving ? 0 : scene.startsWith("verbose") ? 4.0 : 3.6
        while (calls && t < from) step()
    }
    function step() {
        const dt = 1 / calls.rate
        t += dt
        for (; next < lines.length && lines[next][0] <= t; next++) {
            const [, what, text] = lines[next]
            if (what === "status") calls.UpdateStatus(text)
            else if (what === "progress") calls.BootProgress(t, Number(text))
            else calls.RootMounted()
        }
        if (t >= over && t - dt < over && ending !== "plain") calls.DisplayMessage("hyprbro:handover")
        calls.Refresh()
    }
    onMovingChanged: if (scene && (ending ? moving : !moving && t < 1.6)) play()
    FrameAnimation {
        property real owed: 0
        running: stage.moving && !!stage.calls
        onTriggered: {
            owed = Math.min(.12, owed + frameTime)
            for (; stage.calls && owed >= 1 / stage.calls.rate; owed -= 1 / stage.calls.rate) stage.step()
            if (stage.ending && stage.t >= stage.over + (stage.ending === "finish" ? .4 : 0)) return stage.ended()
            if (stage.t < stage.over + 1.7) return
            stage.turn++
            if (stage.pool.length < 2) stage.play()
        }
    }

    Process {
        command: ["python3", "-B", stage.studio.rootPath + "/dropin/lib/studio_stage.py", "splash"]
        running: true
        stdout: SplitParser {
            onRead: line => {
                try {
                    const said = JSON.parse(line)
                    if (said.lines) stage.lines = said.lines
                    else { stage.made = said; script.path = said.dir + "/hyprbro.script" }
                } catch (e) {}
            }
        }
    }
    FileView { id: script; onLoaded: stage.source = text() }

    Rectangle {
        id: screen
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * 16 / 9)); height: Math.floor(width * 9 / 16)
        color: stage.none ? "black" : field.color
        clip: true
        Item {
            id: field
            property color color: "black"
            readonly property var sizes: stage.made?.sizes || ({})
            width: 1280; height: 720
            scale: screen.width / width; transformOrigin: Item.TopLeft
            function measure(word) {
                words.font.family = word.family
                words.font.pixelSize = Math.max(1, word.size)
                words.text = word.words
                return {w: Math.ceil(words.advanceWidth), h: Math.ceil(lineof.height)}
            }
            function sprite(image) { return one.createObject(field, {image}) }
        }
        // What the computer says by itself when there is no splash.
        Text {
            visible: stage.none; anchors { left: parent.left; top: parent.top; margins: 14 }
            text: stage.lines.filter(l => l[1] === "status" && l[2][0] === "[").map(l => l[2]).join("\n")
            color: "#c8c8c8"; font { family: "JetBrains Mono"; pixelSize: 11 }
        }
    }
    TextMetrics { id: words }
    FontMetrics { id: lineof; font: words.font }
    Component {
        id: one
        Item {
            id: sprite
            property var image: null
            visible: opacity > 0 && !!image
            Loader {
                sourceComponent: !sprite.image ? null : sprite.image.words !== undefined ? word : picture
            }
            Component {
                id: picture
                Image {
                    readonly property var it: sprite.image
                    source: it?.name ? "file://" + stage.made.dir + "/" + it.name : ""
                    sourceClipRect: it?.cut ? Qt.rect(it.cut[0], it.cut[1], it.tile ? it.tile[0] : it.w, it.tile ? it.tile[1] : it.h) : Qt.rect(0, 0, 0, 0)
                    width: it?.w ?? 0; height: it?.h ?? 0
                    rotation: (it?.turn ?? 0) * 180 / Math.PI
                    fillMode: it?.tile ? Image.Tile : Image.Stretch
                    horizontalAlignment: Image.AlignLeft; verticalAlignment: Image.AlignTop
                    mipmap: true; smooth: true
                }
            }
            Component {
                id: word
                Text {
                    readonly property var it: sprite.image
                    text: it?.words ?? ""; color: it?.color ?? "white"; textFormat: Text.PlainText
                    font { family: it?.family ?? "Sans"; pixelSize: Math.max(1, it?.size ?? 12) }
                }
            }
        }
    }
}
