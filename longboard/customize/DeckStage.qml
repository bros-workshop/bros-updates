import QtQuick
import QtQuick.Window
import Quickshell.Io

// A Deck's colors on what wears them: the bar with the Shelf open, a BrOS window, or notices. They are the real ones,
// taken apart by color (PlateSheet.qml), so they follow a color while it is still being dragged. The owner works out what
// every part of the shell makes of it (lib/longboard/shades.py). The terminal and the lock screen draw themselves.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer, or the color being made.
    required property var candidate
    property bool resting: false
    readonly property bool terminal: option.key.startsWith("palette.terminal.")
    readonly property var live: terminal ? {command: [studio.rootPath + "/bin/bro", "term", "preview", "--follow"], guest_glass: true, on: true}
        : option.key === "motif" ? {command: [studio.rootPath + "/bin/bro", "lock", "preview", "--follow"], on: true} : null
    // What stands in for the terminal colors a Deck leaves out.
    readonly property var stands: terminal ? found?.terminal[option.key.split(".")[2]] : undefined
    property var plans: ({})
    property var found: null
    readonly property string scene: ["palette.good", "palette.warn", "palette.bad"].includes(option.key) ? "notices"
        : ["palette.bg", "palette.surface", "palette.fg", "palette.muted"].includes(option.key) && !!found && found.source !== "deck" ? "apps" : "bar"
    readonly property bool ready: !!live || !!found && sheet.item?.ready === true
    // A look that follows the time of day shows both.
    readonly property bool turning: ready && scene === "bar" && found.mode === "auto" && !found.same && !studio.calm
        && !resting && visible && Window.active
    property bool night: true
    readonly property var worn: !found ? null : scene !== "bar" ? found.windows
        : found.bar[found.mode === "auto" ? night ? "dark" : "light" : found.mode] || found.bar.dark
    readonly property string says: !found ? "" : scene === "apps" ? "BrOS’s windows wear this. The bar has its own colors now."
        : option.key === "noctalia.mode" && candidate !== "dark" && found.same ? "These colors are the same in light and dark." : ""
    onTurningChanged: night = true
    Timer { running: stage.turning; interval: 2400; repeat: true; onTriggered: stage.night = !stage.night }

    // One question at a time, and always the newest. With none waiting, the choices not looked at yet are asked for, so
    // that every tile wears its colors and answers at once.
    property var seen: ({})
    property var bands: ({})
    property string asked: ""
    property bool again: false
    // A set of colors that waits for another choice is shown as if that were made.
    function ifit(value) {
        return JSON.stringify(Object.assign(option.for ? {[option.for.key]: option.for.value} : {},
            value === undefined || value === null ? {} : {[option.key]: value}))
    }
    readonly property string question: ifit(candidate)
    function ask() {
        if (seen[question]) { found = seen[question]; return }
        if (!owner.up || asked) { again = true; return }
        send(question)
    }
    function send(text) {
        again = false
        asked = text
        owner.write(text + "\n")
    }
    function heard(said) {
        const about = asked, choice = option.choices?.find(c => ifit(c.value) === about)
        asked = ""
        if (!said.error) {
            if (!option.choices || about === question) found = said
            if (choice) {
                const look = said.bar, one = look[said.mode] || look.dark
                seen[about] = said
                bands = Object.assign({}, bands, {[choice.value]: said.mode === "auto"
                    ? [look.dark.surface, look.dark.secondary, look.light.secondary, look.light.surface]
                    : [one.surface, one.surface_container, one.secondary, one.on_surface]})
            }
        }
        if (again) return ask()
        const next = said.error ? null : option.choices?.find(c => !seen[ifit(c.value)])
        if (next) send(ifit(next.value))
    }
    onQuestionChanged: ask()
    readonly property string about: option.key + studio.generation
    onAboutChanged: { seen = {}; bands = {}; ask() }
    Process {
        id: owner
        command: [stage.studio.rootPath + "/longboard/bin/bro-wallpaper", "choices", "shades"]
        running: stage.visible && stage.option.key !== "motif"
        stdinEnabled: true
        // Asked any sooner, it would answer twice.
        property bool up: false
        onStarted: { up = true; stage.asked = ""; stage.ask() }
        onExited: up = false
        stdout: SplitParser { onRead: line => { try { stage.heard(JSON.parse(line)) } catch (e) {} } }
    }
    FileView {
        path: stage.studio.rootPath + "/longboard/customize/plates/plates.json"
        onLoaded: { try { stage.plans = JSON.parse(text()) } catch (e) {} }
    }

    Rectangle {
        id: frame
        anchors.fill: parent
        clip: true
        color: stage.scene === "apps" && stage.found ? stage.found.windows.bg : "black"
        Image {
            // The top of the screen, as it is.
            x: (frame.width - width) / 2
            width: Math.max(Screen.width, frame.width); height: Math.max(Screen.height, frame.height)
            visible: stage.scene !== "apps" && !stage.live
            source: stage.found?.picture ? stage.studio.localUrl(stage.found.picture) : ""
            sourceSize.width: Math.ceil(width * Screen.devicePixelRatio)
            fillMode: Image.PreserveAspectCrop; asynchronous: true
        }
        Loader {
            id: sheet
            // Another scene has other plates.
            readonly property string scene: stage.scene
            active: !stage.live && !!stage.found && !!stage.plans[scene]
            sourceComponent: PlateSheet {
                scene: sheet.scene; plan: stage.plans[sheet.scene]; colors: stage.worn; calm: stage.studio.calm
                length: stage.turning ? 600 : 140
            }
        }
        Loader {
            // A window ends above what is said about it.
            anchors { fill: parent; bottomMargin: stage.scene === "apps" ? caption.height + 14 : 0 }
            clip: true
            active: stage.ready && !stage.live
            sourceComponent: ({bar: bar, apps: apps, notices: notices})[stage.scene]
        }
        Text {
            id: caption
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 9 }
            text: stage.says; visible: !!text; wrapMode: Text.Wrap
            color: stage.studio.ink; style: Text.Outline; styleColor: "#b0000000"
            font.family: stage.studio.face; font.pixelSize: 13
        }
    }

    Component {
        id: bar
        Item {
            id: desk
            readonly property real zoom: Math.min(1, width / 518, Math.max(.7, height / 476))
            readonly property real wide: width / zoom
            // The right end of the bar, from the first place where a cut goes between two of its parts.
            readonly property real from: [565, 653, 765, 878, 987, 1107].find(x => 345 + 1280 - x <= wide) ?? 1107
            Item {
                width: desk.wide; height: desk.height / desk.zoom
                scale: desk.zoom; transformOrigin: Item.TopLeft
                PlatePart { sheet: desk.stageSheet; name: "fill"; x: 345; width: tools.visible ? tools.x - x : right.x - x }
                PlatePart { sheet: desk.stageSheet; name: "left" }
                PlatePart { id: tools; sheet: desk.stageSheet; name: "tools"; skip: Math.min(421, desk.from - 565); x: right.x - width; visible: desk.from < 987 && sheet.ready }
                PlatePart { id: right; sheet: desk.stageSheet; name: "right"; skip: Math.max(0, desk.from - 987); x: parent.width - width }
                PlatePart {
                    id: shelf
                    sheet: desk.stageSheet; name: "shelf"; x: Math.round((parent.width - width) / 2); y: 36
                    Text {
                        anchors { right: parent.right; rightMargin: 26; top: parent.top; topMargin: 16 }
                        text: stage.found?.title || ""; color: stage.worn?.on_surface || "white"
                        font { family: "Inter"; pixelSize: 11 }
                    }
                }
            }
            readonly property var stageSheet: sheet.item
        }
    }
    Component {
        id: apps
        Item {
            id: window
            readonly property var stageSheet: sheet.item
            Item {
                width: 593; height: window.height / scale
                scale: Math.min(1, window.width / width); transformOrigin: Item.TopLeft
                x: Math.max(0, (window.width - width) / 2)
                PlatePart { id: head; sheet: window.stageSheet; name: "top" }
                PlatePart { sheet: window.stageSheet; name: "list"; y: head.height }
            }
        }
    }
    Component {
        id: notices
        Item {
            id: corner
            readonly property var stageSheet: sheet.item
            PlatePart {
                sheet: corner.stageSheet; name: "cards"; anchors.centerIn: parent
                scale: Math.min(1, corner.width / width, corner.height / height)
            }
        }
    }
}
