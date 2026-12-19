import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs

// A deck's desktop for the show: the scene that runs inside one deck stage (showoff/film/show.py starts one stage per
// deck). Everything here is a function of the film clock, so every deck's stage is doing the same thing at the same
// instant and a wipe from one deck to another lands mid-action. The clock is wall time from film time 0, an epoch
// in milliseconds given either up front (FILM_T0) or later through a file (FILM_T0_FILE, written when the whole
// show is ready); until it is known the scene holds at its start.
ShellRoot {
    id: root
    property var scene: ({ deck: {}, track: "", pages: [], page_seconds: 8 })
    readonly property var card: scene.deck || ({})
    property var spec: ({ fps: 60, pre: 0, frames: [], peaks: [] })
    property real t0: parseFloat(Quickshell.env("FILM_T0") || "0")
    property real now: -99                      // film seconds
    readonly property int frame: Math.max(0, Math.min(spec.frames.length - 1, Math.floor((now + spec.pre + lead) * spec.fps)))
    // The light bars read their data a little ahead of the film clock: the data itself takes 2 to 3 frames to rise after
    // a hit (its own smoothing, measured against the score), and a frame drawn now is on the glass about 3 refreshes later.
    readonly property real lead: 0.085
    readonly property int page: scene.pages && scene.pages.length
        ? Math.floor(Math.max(0, now - (scene.page_offset || 0)) / (scene.page_seconds || 8)) % scene.pages.length : 0

    FileView { id: sceneFile; path: Quickshell.env("FILM_SCENE") || ""; blockLoading: true }
    FileView { id: cardFile; path: Quickshell.env("FILM_DECK") || ""; blockLoading: true }
    FileView { id: specFile; path: Quickshell.env("FILM_SPECTRUM") || ""; blockLoading: true }
    FileView {
        id: clockFile
        path: Quickshell.env("FILM_T0_FILE") || ""
        watchChanges: true
        onFileChanged: reload()
        onLoaded: { var v = parseFloat(text()); if (v > 0) { root.t0 = v; console.log("FILM clock " + v); } }
    }
    Component.onCompleted: {
        if (sceneFile.path.toString() !== "") scene = JSON.parse(sceneFile.text());
        else scene = { deck: JSON.parse(cardFile.text()), track: "", pages: [], page_seconds: 8 };   // the measurement rig
        Theme.pal = card.palette;
        try { spec = JSON.parse(specFile.text()); } catch (e) { console.log("FILM no spectrum: " + e); }
        console.log("FILM ready deck=" + card.name + " frames=" + spec.frames.length + " pages=" + (scene.pages || []).length);
    }
    // The player shows fewer, fatter columns than the score's analysis has bands: each column is the loudest of its bands.
    readonly property int cols: 12
    function levels(frames) {
        if (!frames || !frames.length) return [];
        var f = frames[frame], per = f.length / cols, out = [];
        for (var i = 0; i < cols; i++) {
            var m = 0;
            for (var j = Math.floor(i * per); j < Math.floor((i + 1) * per); j++) m = Math.max(m, f[j]);
            out.push(m);
        }
        return out;
    }
    readonly property bool logFrames: Quickshell.env("FILM_FRAMELOG") === "1"      // the live rig's measurement
    FrameAnimation {
        running: true
        property real last: 0
        onTriggered: {
            var w = Date.now();
            root.now = root.t0 > 0 ? (w - root.t0) / 1000 : -99;
            if (root.logFrames && root.now > -1) console.log("FILMF " + root.now.toFixed(4) + " " + (w - last));
            last = w;
        }
    }

    SampleWin {
        kind: "tunes"; openFx: "none"; closeFx: "none"; deck: root.card
        track: root.scene.track || ""
        glitchMix: !!root.scene.track_glitch
        mixTick: glitchMix && !Theme.less ? Math.floor(Math.max(0, root.now) * 12) : 0
        specCols: root.cols; specRows: 10
        specLevels: root.levels(root.spec.frames)
        specPeaks: root.levels(root.spec.peaks)
    }
    // One sentence typed live (scene.typed: { at, cps, spans, accent }): from `at` the terminal holds its page and a
    // prompt types the sentence a character at a time, in the colors the real highlighter gives it.
    readonly property var typed: scene.typed || null
    readonly property bool typing: typed !== null && now >= typed.at
    readonly property int typedPage: typed === null || !scene.pages || !scene.pages.length ? 0
        : Math.floor(Math.max(0, typed.at - (scene.page_offset || 0)) / (scene.page_seconds || 8)) % scene.pages.length
    readonly property int typedCount: typing ? Math.floor((now - typed.at) * typed.cps) : 0
    readonly property string typedHtml: {
        if (!typing) return "";
        var left = typedCount, out = "", total = 0;
        for (var i = 0; i < typed.spans.length && left > 0; i++) {
            var sp = typed.spans[i], txt = sp.text.slice(0, left);
            left -= txt.length;
            out += '<span style="color:' + (sp.fg || "#ffffff") + '">' + txt.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</span>";
        }
        for (var j = 0; j < typed.spans.length; j++) total += typed.spans[j].text.length;
        var caret = typedCount < total || Math.floor(now * 2) % 2 === 0 ? '<span style="color:' + typed.accent + '">\u2588</span>' : "";
        return '<pre style="margin:0">\n<span style="color:' + typed.accent + ';font-weight:bold">\u276f </span>' + out + caret + "</pre>";
    }

    // The terminal. With scene.burn = { close: t, open: t } (film seconds) it closes at one and comes back at the
    // other: its title names the window effects, and the stage's Drip rules play them (burn out, portal in).
    readonly property var burn: scene.burn || null
    readonly property bool termBack: burn !== null && now >= burn.open
    Loader {
        id: termLoader
        property bool ready: false
        active: ready && (root.act >= -2 || !(root.burn !== null && root.now >= root.burn.close && root.now < root.burn.open))
        Component.onCompleted: later.start()
        Timer { id: later; interval: 350; onTriggered: termLoader.ready = true }
        sourceComponent: SampleWin {
            kind: "term"; deck: root.card
            openFx: root.termBack ? "portal" : "none"
            closeFx: root.burn !== null && !root.termBack ? (root.burn.fx || "burn") : "none"
            message: root.riding ? root.scene.message : null
            termHtml: root.act >= -1 && root.scene.exchange ? root.scene.exchange : (root.scene.pages && root.scene.pages.length ? root.scene.pages[root.typing && root.act < -1 ? root.typedPage : root.page] : "") + (root.act < -1 ? root.typedHtml : "")
        }
    }

    // The cube's other faces (scene.cube): a picture window on workspace 2 and a second terminal page on 3. The
    // stage's window rules send them there by title.
    Loader {
        active: root.scene.cube === true
        sourceComponent: SampleWin { kind: "pics"; openFx: "none"; closeFx: "none"; deck: root.card }
    }
    Loader {
        active: root.scene.cube === true
        sourceComponent: SampleWin {
            kind: "term"; openFx: "face"; closeFx: "none"; deck: root.card
            termHtml: root.scene.pages && root.scene.pages.length ? root.scene.pages[(root.page + 1) % root.scene.pages.length] : ""
        }
    }

    PanelWindow {
        WlrLayershell.layer: WlrLayer.Background
        WlrLayershell.namespace: "bro-showoff-backdrop"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        color: Theme.bg
        Image { anchors.fill: parent; fillMode: Image.PreserveAspectCrop; source: Theme.url(root.card.wallpaper || "")
                sourceSize.width: parent.width * 1.5 }
    }

    // Three fingers on the touchpad, drawn as plainly as possible: three dots that travel with each swipe that turns
    // the cube (scene.swipes: [{ at, ms, left }]).
    PanelWindow {
        id: fingers
        readonly property var cur: {
            var sw = root.scene.swipes || [];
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

    // Bruddy introduces one shortcut per bar before Big Bro opens.
    readonly property real guideTime: now - (scene.notices ?? 1e6) + 4
    Loader {
        active: root.guideTime >= -1 && root.guideTime < 7.7
        sourceComponent: PanelWindow {
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "bro-showoff-guide"
            exclusionMode: ExclusionMode.Ignore
            anchors { right: true; bottom: true }
            implicitWidth: 570; implicitHeight: 208
            color: "transparent"
            mask: Region {}
            Item {
                anchors.fill: parent
                opacity: Math.max(0, Math.min(1, root.guideTime*4, (7.7-root.guideTime)*4))
                Loader {
                    x: 18; y: 74
                    source: Theme.url(Theme.root + "/welcome/ui/components/LilBro.qml")
                    onLoaded: { item.size = 88; item.lean = .75 }
                    property bool cheering: root.guideTime >= 4
                    onCheeringChanged: if (cheering && item) item.cheer()
                }
                Caption {
                    x: 124; width: 396
                    anchors.verticalCenter: parent.verticalCenter
                    property int step: Math.max(0, Math.min(2, Math.floor(root.guideTime/2)))
                    function teach() {
                        show({kicker: ["System", "Apps", "Studio"][step], title: ["Super", "Alt", "Super+S"][step]})
                    }
                    Component.onCompleted: teach()
                    onStepChanged: teach()
                }
            }
        }
    }

    readonly property bool riding: act >= 6 && act < 11
    readonly property real act: now - (scene.roulette ?? 1e6)
    // Parked stages may have no frame callbacks. Wake the worker by wall clock
    // so that a cold shader compile finishes before the first wipe.
    Timer {
        id: warmup
        running: root.scene.roulette !== undefined && root.t0 > 0 && !actor.active && root.act < -20
        interval: Math.max(1, root.t0 + (root.scene.roulette - 20)*1000 - Date.now())
        onTriggered: actor.warmed = true
    }
    Loader {
        id: actor
        property bool warmed: false
        active: root.scene.roulette !== undefined && (warmed || root.scene.warmActor || root.act >= -20) && root.act < 15.5
        sourceComponent: PanelWindow {
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "bro-showoff-actor"
            exclusionMode: ExclusionMode.Ignore
            anchors { bottom: true; left: true; right: true }
            implicitHeight: 300
            color: "transparent"
            mask: Region {}
            FilmFrame {
                width: 336; height: 300
                x: root.act >= 13 ? parent.width - 150 :
                    parent.width * (root.riding ? .58 + .34 * (root.act-6)/5 : .67) - 150
                y: root.riding ? -41 : 23
                opacity: root.act >= 0 ? 1 : 0
                command: ["python3", "-IB", Theme.root + "/showoff/film/roulette.py", root.scene.deck.name]
                property bool primed: false
                onStatusChanged: if (!primed && status === Image.Ready) {
                    primed = true
                    console.log("FILM actor", root.card.name, (Date.now() - root.t0)/1000)
                }
                request: String(Math.max(0, root.act))
            }
        }
    }

    // The sync mark: a white block in the corner for the six frames around film time -1 s. Offline cuts find it in
    // each take and line the takes up on it; it is never inside a cut itself.
    PanelWindow {
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff-film-sync"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; left: true }
        implicitWidth: 24; implicitHeight: 24
        color: "transparent"
        mask: Region {}
        Rectangle { anchors.fill: parent; color: "#ffffff"; visible: root.now >= -1.0 && root.now < -0.9 }
    }
}
