import QtQuick
import QtQuick.Window
import Quickshell.Io

// The desktop with nothing open, as large as the screen: your picture, and the real bar (PlateSheet.qml) in the colors it
// has now. A stage that needs a desktop to show something on shrinks this one.
Item {
    id: desktop
    required property var studio
    property var found: null
    property var plan: null
    readonly property bool ready: picture.status === Image.Ready && !!plates?.ready
    width: Screen.width; height: Screen.height

    Process {
        command: [desktop.studio.rootPath + "/longboard/bin/bro-wallpaper", "choices", "shades"]
        running: true
        stdinEnabled: true
        onStarted: { write("{}\n"); stdinEnabled = false }
        stdout: SplitParser { onRead: line => { try { desktop.found = JSON.parse(line) } catch (e) {} } }
    }
    FileView {
        path: desktop.studio.rootPath + "/longboard/customize/plates/plates.json"
        onLoaded: { try { desktop.plan = JSON.parse(text()).bar } catch (e) {} }
    }
    Image {
        id: picture
        anchors.fill: parent
        source: desktop.found?.picture ? desktop.studio.localUrl(desktop.found.picture) : ""
        sourceSize.width: 1600
        fillMode: Image.PreserveAspectCrop; asynchronous: true; mipmap: true
    }
    Loader {
        id: sheet
        active: !!desktop.plan && !!desktop.found
        sourceComponent: PlateSheet { scene: "bar"; plan: desktop.plan; colors: desktop.found.bar[desktop.found.mode] || desktop.found.bar.dark; calm: true }
    }
    Loader {
        anchors.fill: parent
        active: sheet.item?.ready === true
        sourceComponent: Item {
            PlatePart { sheet: desktop.plates; name: "fill"; x: 345; width: tools.x - x }
            PlatePart { sheet: desktop.plates; name: "left" }
            PlatePart { id: tools; sheet: desktop.plates; name: "tools"; x: right.x - width }
            PlatePart { id: right; sheet: desktop.plates; name: "right"; x: parent.width - width }
        }
    }
    readonly property var plates: sheet.item
}
