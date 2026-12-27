import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs

// The same bar clock reaches both stages. The scene only changes on the
// resting one. A fresh layer namespace lets the compositor acknowledge it.
ShellRoot {
    id: root
    property var scene: ({})
    property var clock: ({})
    property var queued: null
    property real elapsed: 0
    readonly property var card: scene.deck || ({})
    readonly property bool here: clock.deck === card.name
    readonly property string music: here ? clock.music || "" : ""
    property real now: 0            // seconds into the scene
    property bool up: false         // a window is open
    readonly property real studio: music === "studio" ? now + 8 : -1
    readonly property bool message: scene.music === "roulette" || scene.music === "outro"
    readonly property bool opener: music === "studio" ? studio >= 10 && studio < 38.5
        : music === "gamergirl" ? now >= 4 && now < 10
        : music === "business" ? now >= .5
        : music === "hyperborea" ? now >= 2 && now < 6
        : music === "vaporwave" || music === "zalgo" ? now >= 2 && now < 6
        : music === "hackerman" || music === "hellfire" ? now >= 2 && now < 10 : false
    readonly property bool holdWindow: here && (clock.fill === "V2" ? elapsed < 1 : clock.holdWindow === true)
    readonly property bool player: music === "gamergirl" || music === "hyperborea"
    readonly property int frame: Math.max(0, Math.min(119, Math.floor(elapsed * 60)))
    function levels(key) {
        const f = clock[key]?.[frame] || []
        const out = []
        for (let i=0; i<f.length; i+=2) out.push(Math.max(f[i],f[i+1] || 0))
        return out
    }
    FileView {
        path: Quickshell.env("FILM_SCENE")
        watchChanges: true
        onFileChanged: reload()
        onLoaded: {
            root.scene = JSON.parse(text())
            Theme.pal = root.card.palette
            console.log("FILM scene",root.card.name,root.scene.serial)
            root.tick()
        }
    }
    FileView {
        path: Quickshell.env("FILM_CLOCK")
        watchChanges: true
        onFileChanged: reload()
        onLoaded: { root.queued = JSON.parse(text()); root.tick() }
    }
    function tick() {
        // This callback prepares the next frame. Pick the nearest
        // refresh instead of always falling one refresh behind.
        const at = Date.now()
        let bar = clock
        if (queued?.start && at+8 >= queued.start) {
            if (clock.start !== queued.start) console.log("FILM bar",queued.number,at-queued.start)
            bar = queued
            queued = null
        }
        // The time goes first and the window last: a new bar beside the old bar's time
        // is two seconds off, and that opened windows and captions for one frame.
        const into = bar.start ? Math.max(0,(at-bar.start)/1000) : 0
        now = (bar.index || 0) * 2 + into
        elapsed = into
        if (bar !== clock) clock = bar
        // Business hands its window on to the roulette, so Little Bro keeps his seat through the ride.
        up = message || opener || holdWindow || up && scene.music === "business"
    }
    // A hidden window may stop receiving frame callbacks while its stage
    // runs. The clock still has to map its first window on the downbeat.
    Timer { running: !!root.queued?.start; interval: 4; repeat: true; onTriggered: root.tick() }
    FrameAnimation { running: true; onTriggered: root.tick() }
    // Instantiate a new surface after each ride, with the new wallpaper in its first buffer.
    Variants {
        model: root.scene.serial ? [root.scene.serial] : []
        PanelWindow {
            required property var modelData
            WlrLayershell.layer: WlrLayer.Background
            WlrLayershell.namespace: "bro-showoff-backdrop-" + modelData
            exclusionMode: ExclusionMode.Ignore
            anchors { top: true; bottom: true; left: true; right: true }
            color: Theme.bg
            Image {
                anchors.fill: parent
                fillMode: Image.PreserveAspectCrop
                source: Theme.url(root.card.wallpaper || "")
                // Decode once at the largest size used in this scene.
                // Allow for the 16:9 wallpaper's crop on taller screens.
                // Binding to the changing output would block the bar timer.
                sourceSize.width: root.scene.music === "studio" ? Number(Quickshell.env("FILM_TRAY_WIDTH") || -1)
                                                               : Number(Quickshell.env("FILM_WIDTH") || 1280)
                asynchronous: false
                onStatusChanged: if (status === Image.Ready) console.log("FILM wallpaper",root.card.name,Date.now())
            }
            // The player's cover, at its own size: its window finds it in the cache.
            Image { visible: false; source: Theme.url(root.card.wallpaper || ""); sourceSize.width: 512; asynchronous: true }
        }
    }
    function type(spans, t, cps) {
        let left = Math.max(0, Math.floor(t*cps)), out = ""
        for (const sp of spans || []) {
            if (left<=0) break
            const txt = sp.text.slice(0,left)
            left -= txt.length
            out += '<span style="color:' + (sp.fg || "#ffffff") + '">' + txt.replace(/&/g,"&amp;").replace(/</g,"&lt;") + '</span>'
        }
        return '<pre style="margin:0">❯ ' + out + (Math.floor(t*2)%2===0 ? "█" : "") + '</pre>'
    }
    function terminal() {
        if (music === "outro" && now >= 4) return type(scene.ending,now-4,14)
        if (music === "hackerman") return type(scene.typed,now-2,16)
        if (music === "hellfire") return now<3.6 ? type(scene.typed,now-2,16) : scene.output
        if (music === "zalgo") return now<4 ? type(scene.typed,now-2,18) : scene.output
        return scene.pages?.[0] || ""
    }
    Loader {
        active: root.up
        sourceComponent: SampleWin {
            kind: root.player ? "tunes" : "term"
            // Some layouts of Top Shelf show the window's name. The stage's own names would also cost it the focus.
            title: root.player ? "BrOS radio" : message ? "Messages" : "Terminal"
            deck: root.card
            track: root.scene.track || ""
            specCols: 12; specRows: 10
            specLevels: root.player ? root.levels("levels") : []
            specPeaks: root.player ? root.levels("peaks") : []
            message: root.message && !(root.music === "outro" && root.now>=4) ? root.scene.message : null
            termHtml: root.player ? "" : root.terminal()
            Text {
                id: broken
                anchors.centerIn: parent
                visible: root.music==="zalgo" && root.now>=4
                font.family: Theme.fontDisplay; font.pixelSize: 34
                color: Theme.fg
                text: root.scene.track || ""
                ZalgoMix { anchors.fill: parent; label: broken; tick: Math.floor(root.now*12) }
            }
        }
    }
    PanelWindow {
        id: fingers
        readonly property var cur: {
            const sw = root.clock.fill==="V3" && root.here ? [{at:0,ms:330,left:true},{at:1,ms:330,left:false}]
                : root.music==="studio" ? [{at:22,ms:600,left:true}]
                : root.clock.music==="hyperborea" ? [{at:8,ms:1250,left:true},{at:10,ms:1250,left:false}] : [];
            for (var i = 0; i < sw.length; i++)
                if (root.now >= sw[i].at - 0.12 && root.now < sw[i].at + sw[i].ms / 1000 + 0.35) return sw[i];
            return null;
        }
        visible: cur !== null
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff-film-fingers"
        exclusionMode: ExclusionMode.Ignore
        anchors { bottom: true; left: true; right: true }
        margins { bottom: 34 }
        implicitHeight: 64
        color: "transparent"
        mask: Region {}
        Item {
            anchors.fill: parent
            readonly property real k: fingers.cur ? Math.max(0, Math.min(1, (root.now - fingers.cur.at) / (fingers.cur.ms / 1000))) : 0
            readonly property real ease: 1 - Math.pow(1 - k, 2)
            readonly property real fade: fingers.cur ? Math.min(1, (root.now - (fingers.cur.at - 0.12)) / 0.12,
                                                             (fingers.cur.at + fingers.cur.ms / 1000 + 0.35 - root.now) / 0.3) : 0
            opacity: Math.max(0, fade)
            Repeater {
                model: 3
                Rectangle {
                    width: 22; height: 22; radius: 11
                    color: Theme.alpha(Theme.fg, 0.85)
                    border.width: 2; border.color: Theme.alpha(Theme.accent, 0.9)
                    y: 21 + (index === 1 ? -7 : 0)
                    x: parent.width / 2 + (index - 1) * 40 - 11 + (fingers.cur && fingers.cur.left ? 90 - 180 * parent.ease : -90 + 180 * parent.ease)
                }
            }
        }
    }
    readonly property real guideTime: studio-11
    readonly property int caption: guideTime>=0 && guideTime<2 ? 1 : studio>=32 && studio<34 ? 2
        : studio>=34 && studio<35 ? 3 : 0
    PanelWindow {
        visible: root.caption>0
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff-guide"
        exclusionMode: ExclusionMode.Ignore
        anchors { left: true; bottom: true }      // Studio has the right half
        implicitWidth: 570; implicitHeight: 208
        color: "transparent"
        mask: Region {}
        Loader {
            x: 18; y: 74
            visible: root.caption===1
            source: Theme.url(Theme.root + "/welcome/ui/components/LilBro.qml")
            onLoaded: { item.size = 88; item.lean = .75 }
            property bool cheering: root.guideTime>=.5
            onCheeringChanged: if (cheering && item) item.cheer()
        }
        Caption {
            x: 124; width: 396
            anchors.verticalCenter: parent.verticalCenter
            property int step: root.caption
            // The panel hides between captions. Forget the last one there, or
            // it flashes at full strength when the panel shows the next.
            onStepChanged: if (step) show({kicker:["","Studio","Undo","Close"][step],title:["","Super+S","Ctrl+Z","Super+Q"][step]})
                           else { shown = ({}); slide = 1 }
        }
    }
    PanelWindow {
        // Even transparent full-screen shell layers block the pet.
        // Keep the power-off layer unmapped through his nod at 64.3.
        visible: root.music === "outro" && root.clock.index>=4
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff-power"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        color: "transparent"
        mask: Region {}
        PowerRing { clock: root.clock }
    }
}
