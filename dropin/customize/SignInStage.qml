import QtQuick
import QtQuick.Window
import Quickshell.Io

// The sign-in screen: its own theme (greeter/theme), made for the Deck in use, with nobody behind it to answer. A password
// is typed, the ring goes back to where the desktop starts, and it begins again. The transition starts in the splash.
Item {
    id: stage
    required property var studio
    required property var option
    // On or off, or the transition.
    required property var candidate
    property bool resting: false
    property var made: null
    readonly property bool crossing: option.key === "dropin.handover"
    readonly property bool off: !crossing && candidate === false
    readonly property bool ready: !!made
    readonly property bool moving: visible && !resting && !studio.calm && Window.active
    // From the splash's last seconds to the page, or the page alone.
    property bool booting: false
    property bool booted: false
    property bool page: false
    onCandidateChanged: begin()
    onReadyChanged: begin()
    onMovingChanged: if (!page && !booting) begin()
    property bool built: false
    Component.onCompleted: { built = true; begin() }
    function begin() {
        if (!built) return
        page = false; booting = false; booted = false
        pace.restart()
    }
    Timer {
        id: pace
        interval: stage.booting ? 350 : 1
        onTriggered: {
            if (!stage.ready || stage.off || !stage.visible) return
            if (stage.crossing && stage.moving && !stage.booting) return stage.booting = true
            stage.booting = false
            stage.page = true
        }
    }
    Process {
        command: ["python3", "-B", stage.studio.rootPath + "/dropin/lib/studio_stage.py", "signin"]
        running: true
        stdout: StdioCollector { onStreamFinished: { try { stage.made = JSON.parse(text) } catch (e) {} } }
    }

    // What SDDM gives a theme, by the names it uses.
    readonly property var config: Object.assign({}, made?.config, {ambient: String(moving)})
    readonly property bool primaryScreen: true
    QtObject { id: keyboard; property bool capsLock: false; property bool numLock: false }
    ListModel { id: userModel; property int lastIndex: 0; ListElement { name: "you"; realName: "You"; icon: ""; needsPassword: true } }
    ListModel { id: sessionModel; property int lastIndex: 0; ListElement { name: "Hyprland" } }
    QtObject {
        id: sddm
        signal loginFailed()
        signal loginSucceeded()
        signal informationMessage(string message)
        readonly property bool canSuspend: true
        readonly property bool canReboot: true
        readonly property bool canPowerOff: true
        function login() { if (stage.moving) hands.after = true }
    }

    Rectangle {
        id: screen
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * 16 / 9)); height: Math.floor(width * 9 / 16)
        color: "black"; clip: true
        Loader {
            anchors.fill: parent
            // It also fills the wait for a page that is not made yet.
            active: (stage.crossing || !stage.made) && !stage.off && stage.visible
            sourceComponent: SplashStage {
                studio: stage.studio
                option: ({key: "dropin.plymouth"})
                candidate: { stage.studio.revision; return stage.studio.options(stage.studio.page).find(o => o.key === "dropin.plymouth")?.current ?? "torus" }
                resting: !visible || stage.resting
                ending: stage.booting ? stage.candidate : ""
                visible: !stage.made || stage.booting && !stage.booted
                onEnded: { stage.booted = true; pace.restart() }
            }
        }
        // Nothing in it can be pressed or typed into.
        FocusScope {
            enabled: false
            width: 1280; height: 720
            scale: screen.width / width; transformOrigin: Item.TopLeft
            Loader {
                id: theme
                anchors.fill: parent
                active: stage.page
                source: stage.made ? "file://" + stage.made.dir + "/Main.qml" : ""
                // Without motion, only the finished page.
                opacity: stage.moving || hands.settled ? 1 : 0
                onLoaded: hands.play()
            }
        }
        Text {
            anchors.centerIn: parent
            visible: stage.off
            width: parent.width * .7; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
            text: "The standard sign-in screen"
            color: "#c8c8c8"; font { family: stage.studio.face; pixelSize: 15 }
        }
    }
    Timer {
        id: hands
        property int beat: 0
        property bool settled: false
        // The ring is back: the desktop would start here.
        property bool after: false
        interval: 120; repeat: true
        running: false
        function play() { beat = 0; settled = false; after = false; running = true }
        function field(item) {
            for (const child of item?.children || []) {
                const found = child.objectName === "password" ? child : field(child)
                if (found) return found
            }
            return null
        }
        onTriggered: {
            beat++
            if (beat > 18) settled = true
            if (!stage.moving) { if (settled) stop(); return }
            // A transition ends on the page. The sign-in screen is used.
            if (stage.crossing) { if (beat > 42) stage.begin(); return }
            const pw = field(theme.item)
            if (beat > 30 && beat <= 38 && pw) pw.text += "•"
            else if (beat === 42) pw?.accepted()
            else if (after && beat > 55) stage.begin()
        }
    }
    onPageChanged: if (!page) hands.running = false
}
