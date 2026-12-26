import QtQuick
import Quickshell.Io

// The real bar as wide as this is, in the colors it has now (PlateSheet.qml). Scale it with the desktop it is on.
Item {
    id: bar
    required property var studio
    // What `bro-wallpaper choices shades` says: the colors, and the picture in use.
    property var found: null
    property var plan: null
    readonly property bool ready: sheet.item?.ready === true
    height: 36

    Process {
        command: [bar.studio.rootPath + "/longboard/bin/bro-wallpaper", "choices", "shades"]
        running: true
        stdinEnabled: true
        onStarted: { write("{}\n"); stdinEnabled = false }
        stdout: SplitParser { onRead: line => { try { bar.found = JSON.parse(line) } catch (e) {} } }
    }
    FileView {
        path: bar.studio.rootPath + "/longboard/customize/plates/plates.json"
        onLoaded: { try { bar.plan = JSON.parse(text()).bar } catch (e) {} }
    }
    Loader {
        id: sheet
        active: !!bar.plan && !!bar.found
        sourceComponent: PlateSheet { scene: "bar"; plan: bar.plan; colors: bar.found.bar[bar.found.mode] || bar.found.bar.dark; calm: true }
    }
    Loader {
        anchors.fill: parent
        active: bar.ready
        sourceComponent: Item {
            PlatePart { sheet: bar.plates; name: "fill"; x: 113; width: tools.x - x }
            // The plate's own clock stands still, so this one has the time it is drawn at.
            Item { width: 113; height: 36; clip: true; PlatePart { sheet: bar.plates; name: "left" } }
            Text {
                id: clock
                x: 118; height: 35; verticalAlignment: Text.AlignVCenter
                text: Qt.formatDateTime(new Date(), "HH:mm dddd MM/dd/yy")
                color: bar.plates?.colors.secondary ?? "white"; font.family: "Inter"; font.pixelSize: 16
            }
            PlatePart { sheet: bar.plates; name: "left"; skip: 289; x: clock.x + clock.width + 4 }
            PlatePart { id: tools; sheet: bar.plates; name: "tools"; x: right.x - width }
            PlatePart { id: right; sheet: bar.plates; name: "right"; x: parent.width - width }
        }
    }
    readonly property var plates: sheet.item
}
