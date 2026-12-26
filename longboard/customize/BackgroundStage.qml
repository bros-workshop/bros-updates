import QtQuick
import QtQuick.Window
import Quickshell.Io

// The desktop with the picture being looked at: the file itself, in its fit, under the real bar. A set shows the desktop
// this window is on, and a tray with one panel for each desktop.
Item {
    id: stage
    required property var studio
    required property var option
    // The choice under the pointer, or the one in use.
    required property var candidate
    property bool resting: false
    // The page changes values in place, so whatever reads one goes through this.
    readonly property var fields: {
        studio.revision
        studio.moves
        const all = {}
        for (const o of studio.options(studio.page)) all[o.key] = o
        return all
    }
    readonly property var inUse: item(fields["wallpaper.deck"]?.current)
    readonly property string mode: fields["wallpapers.mode"]?.current || "single"
    readonly property string fill: {
        const set = option.key === "noctalia.wallpaper_fill" ? candidate : fields["noctalia.wallpaper_fill"]?.current
        return set && set !== "keep" ? set : found.fill || "crop"
    }
    readonly property var screens: found.screens?.length ? found.screens
        : [{name: Screen.name, x: 0, y: 0, width: Screen.width, height: Screen.height, scale: 1, desktop: 1}]
    readonly property var screen: screens.find(s => s.name === Screen.name) || screens[0]
    readonly property real shape: screen.width / Math.max(1, screen.height)
    readonly property bool ready: (front ? second : first).status === Image.Ready
    property var found: ({})

    Process {
        command: [stage.studio.rootPath + "/longboard/bin/bro-wallpaper", "choices", "stage"]
        running: true
        stdout: StdioCollector { onStreamFinished: { try { stage.found = JSON.parse(text) } catch (e) {} } }
    }

    function item(id) { return (fields["wallpaper.deck"]?.choices || []).find(c => c.value === id) || null }
    function panels(it) { return it.files.map((file, i) => ({file, small: it.thumbs?.[i] || file, width: it.sizes?.[i]?.[0], height: it.sizes?.[i]?.[1]})) }
    // Paths of this Deck's own lists, with the sizes their owner gave.
    readonly property var known: {
        const all = {}
        for (const it of fields["wallpaper.deck"]?.choices || []) for (const p of panels(it)) all[p.file] = p
        for (const mode in found.sets || {}) for (const p of found.sets[mode]) all[p.file] = Object.assign({small: p.file}, all[p.file] || {}, p)
        return all
    }
    function sized(file) { return known[file] || {file, small: file, width: screen.width, height: screen.height} }
    // What every desktop shows in one of the three ways. A Deck without such a set shows its one picture everywhere.
    function worn(mode) {
        const list = mode === "single" ? [] : fields["wallpapers." + mode]?.current || []
        if (list.length > 1) return list.map(sized)
        return inUse?.kind === "picture" ? panels(inUse) : found.pictures?.length ? [sized(found.pictures[0].file)] : inUse ? panels(inUse).slice(0, 1) : []
    }
    readonly property string shownMode: {
        const seen = option.key === "wallpaper.deck" ? item(candidate) || inUse : null
        const way = seen ? seen.kind === "set" ? seen.mode : "single" : option.key === "wallpapers.mode" ? candidate || mode : ordering ? option.key.slice(11) : mode
        return shown.length > 1 ? way : "single"
    }
    readonly property var shown: {
        if (option.key === "wallpaper.deck") {
            const it = item(candidate) || inUse
            return it ? panels(it) : worn(mode)
        }
        return worn(option.key === "wallpapers.mode" ? candidate || mode : ordering ? option.key.slice(11) : mode)
    }
    readonly property bool ordering: option.type === "order"
    readonly property bool lacking: (ordering || option.key === "wallpapers.mode" && !!candidate && candidate !== "single") && shown.length < 2 && !!found.pictures

    // The real desktop follows where it can be tried on. Otherwise the setting opens with this choice ready to save.
    function put(host, key, value) {
        const o = fields[key]
        if (!o || !host || host.writing) return
        if (studio.fitting.on && o.try_on !== false) { studio.fitting.wear(key, value); return }
        if (o.type === "order") { studio.write("set", value, false, false, studio.page, o); return }
        host.select(key)
        if (studio.option.key === key) studio.choose(studio.page, studio.option, value, true)
    }

    // Which panel a desktop shows, and which desktops a panel is on (walls.panel_for).
    function panelOn(desktop, count) { return desktop > count && found.rule === "first" ? 0 : (desktop - 1) % Math.max(1, count) }
    function desktopsOf(panel, count) {
        const on = []
        for (let d = 1; d <= Math.max(found.desktops || 3, count); d++) if (panelOn(d, count) === panel) on.push(d)
        return on
    }
    readonly property int here: panelOn(screen.desktop || 1, shown.length)
    // The panel under the pointer in the row it is dragged in.
    property int pointed: -1
    readonly property int big: ordering && pointed >= 0 && pointed < shown.length ? pointed : here
    readonly property var want: shown[big] || null

    // One picture gives way to the next in a short fade.
    property int front: 0
    onWantChanged: {
        const now = front ? second : first
        if (!want) return
        if (now.what?.file === want.file) { fade.stop(); art.progress = 0; return }
        if (fade.running) fade.complete()
        const next = front ? first : second
        next.what = want
        if (next.status === Image.Ready) turn(next)
    }
    function turn(picture) {
        if (picture === (front ? second : first) || picture.what?.file !== want?.file || fade.running) return
        if (studio.calm || !(front ? second : first).what) land()
        else fade.start()
    }
    function land() { front = 1 - front; art.progress = 0 }
    NumberAnimation { id: fade; target: art; property: "progress"; from: 0; to: 1; duration: 220; easing.type: Easing.InOutQuad; onFinished: stage.land() }
    component Picture: Image {
        id: picture
        property var what: null
        visible: false; asynchronous: true; mipmap: true
        source: what ? stage.studio.localUrl(what.file) : ""
        sourceSize.width: Math.min(what?.width || 1, Math.ceil(Math.max(640, frame.width) * Screen.devicePixelRatio))
        onStatusChanged: if (status === Image.Ready) stage.turn(picture)
    }
    Picture { id: first }
    Picture { id: second }

    Rectangle {
        id: frame
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * stage.shape))
        height: Math.floor(width / stage.shape)
        color: "black"
        WallpaperArt {
            id: art
            anchors.fill: parent
            visible: stage.ready
            readonly property var one: ({image: first, width: first.what?.width, height: first.what?.height})
            readonly property var two: ({image: second, width: second.what?.width, height: second.what?.height})
            from: stage.front ? two : one
            to: fade.running ? stage.front ? one : two : from
            fill: stage.fill; screen: stage.screen; screens: stage.screens
        }
        DesktopBar {
            studio: stage.studio
            width: stage.screen.width / (stage.screen.scale || 1)
            scale: frame.width / width; transformOrigin: Item.TopLeft
        }
        Rectangle {
            id: tray
            readonly property var desk: stage
            readonly property int gap: stage.shownMode === "continuation" ? 0 : 7
            readonly property real tall: Math.min(104, frame.height * .22, ((frame.width - 60) / Math.max(1, stage.shown.length) - gap) / stage.shape)
            visible: stage.shown.length > 1 && stage.ready && !stage.ordering
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Math.round(frame.height * .035) }
            width: row.width + 16; height: tall + 16
            radius: 8; color: "#d9091422"; border.color: "#3a5a72"
            Row {
                id: row
                anchors.centerIn: parent; spacing: tray.gap
                Repeater {
                    model: stage.shown.length
                    Panel {
                        required property int index
                        stage: tray.desk; what: stage.shown[index] || null; count: stage.shown.length; at: index
                        height: tray.tall; width: height * stage.shape
                        picked: index === stage.big
                    }
                }
            }
        }
        Text {
            visible: stage.lacking
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 22 }
            text: "This Deck has no set like that. Pick one under Picture."
            color: "white"; style: Text.Outline; styleColor: "#c0000000"
            font.family: "Inter"; font.pixelSize: 17; font.weight: Font.DemiBold
        }
        Rectangle { anchors.fill: parent; color: "transparent"; border.color: Qt.tint(stage.studio.panel, Qt.alpha(stage.studio.accent, .48)) }
    }

    // The picture in use, small, for tiles that show it another way. It stays while the big one looks at others.
    readonly property var own: { const all = worn(mode); return all[panelOn(screen.desktop || 1, all.length)] || null }
    Image {
        id: mine
        visible: false; asynchronous: true; mipmap: true
        source: stage.own ? stage.studio.localUrl(stage.own.file) : ""
        sourceSize.width: Math.min(stage.own?.width || 1, 640)
    }
    // A choice drawn with the picture in use: the tiles of the page ask for it by the setting's key.
    readonly property real tileShape: option.key === "wallpapers.mode" ? .27 : 0
    readonly property Component face: ["noctalia.wallpaper_fill", "wallpapers.mode", "wallpaper.deck"].includes(option.key) ? drawing : null
    Component {
        id: drawing
        Item {
            id: small
            property string key: stage.option.key
            property var value
            WallpaperArt {
                visible: small.key !== "wallpapers.mode" && mine.status === Image.Ready
                anchors.fill: parent
                from: ({image: mine, width: stage.own?.width, height: stage.own?.height})
                fill: small.key !== "noctalia.wallpaper_fill" ? "crop" : small.value && small.value !== "keep" ? small.value : stage.found.fill || "crop"
                screen: stage.screen; screens: stage.screens
            }
            Rectangle { visible: small.key === "wallpapers.mode"; anchors.fill: parent; color: "#091422" }
            Row {
                id: desks
                visible: small.key === "wallpapers.mode"
                readonly property var list: visible ? stage.worn(small.value) : []
                readonly property int count: Math.max(3, list.length)
                anchors.centerIn: parent
                spacing: small.value === "continuation" && list.length > 1 ? 0 : 4
                Repeater {
                    model: desks.visible ? desks.count : 0
                    Image {
                        required property int index
                        readonly property var what: desks.list[stage.panelOn(index + 1, desks.list.length)]
                        width: (small.width - 12 - (desks.count - 1) * desks.spacing) / desks.count; height: width / stage.shape
                        source: what ? stage.studio.localUrl(what.small) : ""
                        asynchronous: true; mipmap: true; sourceSize.width: 320; fillMode: Image.PreserveAspectCrop; clip: true
                    }
                }
            }
        }
    }
    // In place of tiles: the panels themselves, to drag.
    readonly property Component instead: ordering ? strip : null
    Component {
        id: strip
        PanelRow { stage: tray.desk }
    }
    // Under the picture: what else there is to say about the one in use.
    readonly property Component under: option.key === "wallpaper.deck" ? choices : null
    Component { id: choices; BackgroundChoices { stage: tray.desk } }
}
