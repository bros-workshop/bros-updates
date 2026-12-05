import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs

// Show Off's stage UI: plays the reel (plan.json from showoff/lib/showoff/reel.py) on the show's own compositor.
// Backdrop layer = the deck's wallpaper (crossfades on a deck change); overlay layer = the CRT curtain, the open
// and outro titles, the lower-third captions, the act gems, the stills gallery, and the input catcher (any key,
// click, scroll or a real pointer move ends the show); three sample windows are real toplevels for Drip and the
// deck. Side effects on the stage go through hyprctl (only ever the stage's own instance: the env says which).
// The supervisor (bro show off) reads "SHOWOFF-END <reason>" from this log and tears the stage down.
ShellRoot {
    id: root
    property var plan: ({ acts: [], cues: [], decks: {}, total: 0 })
    property int nextCue: 0
    property real t0: 0
    property int actIdx: -1
    property var deck: ({})
    property bool ending: false
    property string endReason: ""
    property var wins: ({ term: null, tunes: null, pics: null })
    property var procs: ({})
    property bool armed: false             // input ends the show only after a short grace (the Enter that started it)
    property string titleText: ""
    property string titleSub: ""
    property bool titleOn: false
    property string titleSay: ""

    FileView {
        id: planFile
        path: Quickshell.env("SHOWOFF_PLAN") || ""
        blockLoading: true
    }

    function log(s) { console.log("SHOWOFF " + ((Date.now() - t0) / 1000).toFixed(2) + " " + s) }
    function now() { return (Date.now() - t0) / 1000 }

    Component.onCompleted: {
        try { plan = JSON.parse(planFile.text()); } catch (e) { console.log("SHOWOFF-END badplan " + e); Qt.quit(); return; }
        t0 = Date.now();
        log("start total=" + plan.total + " motion=" + plan.motion + " acts=" + plan.acts.map(a => a.id).join(","));
        crt.warmUp();
        advance();
        graceTimer.start();
    }
    Timer { id: graceTimer; interval: 1200; onTriggered: root.armed = true }

    // ------------------------------------------------------------------ the clock: one single-shot timer to the next cue
    Timer { id: cueTimer; repeat: false; onTriggered: root.advance() }
    function advance() {
        if (ending) return;
        var t = now();
        while (nextCue < plan.cues.length && plan.cues[nextCue].t <= t + 0.012) {
            var c = plan.cues[nextCue++];
            try { run(c); } catch (e) { log("cue failed " + c.do + ": " + e); }
            if (ending) return;
        }
        updateAct(t);
        var nextT = nextCue < plan.cues.length ? plan.cues[nextCue].t : plan.total;
        var nextA = actIdx + 1 < plan.acts.length ? plan.acts[actIdx + 1].start : plan.total;
        cueTimer.interval = Math.max(1, Math.round((Math.min(nextT, nextA) - t) * 1000));
        cueTimer.restart();
    }
    function updateAct(t) {
        var i = actIdx;
        while (i + 1 < plan.acts.length && plan.acts[i + 1].start <= t + 0.012) i++;
        if (i === actIdx) return;
        actIdx = i;
        var a = plan.acts[i];
        log("act " + a.id);
        actProgress.stop();
        gems.progress = 0;
        actProgress.duration = Math.max(1, a.dur * 1000);
        actProgress.restart();
        if (a.id === "open") {
            titleText = "BrOS"; titleSub = "the show off"; titleSay = a.say || ""; titleOn = true;
            caption.show({});
        } else if (a.id === "outro") {
            titleText = a.title; titleSub = a.line; titleSay = a.say || ""; titleOn = true;
            caption.show({});
        } else {
            var after = titleOn;
            titleOn = false;
            if (after) { captionLater.card = a; captionLater.restart(); } else caption.show(a);
        }
    }
    Timer { id: captionLater; property var card; interval: Theme.less ? 500 : 380; onTriggered: caption.show(card) }
    NumberAnimation { id: actProgress; target: gems; property: "progress"; from: 0; to: 1 }

    // ------------------------------------------------------------------ cues
    function run(c) {
        log("cue " + c.do + (c.deck ? " " + c.deck : "") + (c.win ? " " + c.win : "") + (c.fx ? " fx=" + c.fx : "")
            + (c.close ? " close=" + c.close : "") + (c.ws ? " ws=" + c.ws : "") + (c.id ? " id=" + c.id : ""));
        switch (c.do) {
        case "deck": setDeck(plan.decks[c.deck]); break;
        case "caption": caption.show(c); break;
        case "caption-off": caption.show({}); break;
        case "open": openWin(c.win, c.fx, c.close); break;
        case "close": closeWin(c.win, c.close); break;
        case "fire": hypr(["eval", 'if hl.get_config("plugin.drip.enabled") ~= nil then hl.config({ plugin = { drip = { fire = "' + c.fire + '" } } }) end']); break;
        case "move": hypr(["dispatch", 'hl.dsp.window.move({ window = "title:^(bro-showoff-' + c.win + '-.*)$", workspace = "' + c.ws + '", follow = false })']); break;
        case "workspace": hypr(["dispatch", 'hl.dsp.focus({ workspace = "' + c.ws + '" })']); break;
        case "spawn": spawn(c); break;
        case "kill": kill(c.id); break;
        case "gallery": gallery.start(c.items, c.every); break;
        case "gallery-off": gallery.stop(); break;
        case "end": finish("done"); break;
        }
    }

    function setDeck(d) {
        if (!d) return;
        deck = d;
        Theme.pal = d.palette;
        backdrop.show(d.wallpaper);
        var rainbow = (d.palette.rainbow || []).join(" ");
        // one eval, in order: the deck's own fragment first, then the stage's adjustments on top of it
        var lua = (d.fragment ? 'dofile([==[' + d.fragment + ']==]) ' : '') + 'if hl.get_config("plugin.drip.enabled") ~= nil then hl.config({ plugin = { drip = { fire = "' + d.fire
            + '", palette = "' + rainbow + '", glitch_opt_in = ' + (!Theme.less && d.name === "zalgo")
            + ' } } }) end '
            + 'if hl.get_config("plugin.kickflip.enabled") ~= nil then hl.config({ plugin = { kickflip = { palette = "' + rainbow
            + '", accent = "' + (d.palette.accent || "") + '", accent2 = "' + (d.palette.accent2 || "") + '", bg = "' + (d.palette.bg || "")
            + '", backdrop = "' + d.backdrop + '" } } }) '
            + 'if hl.get_config("plugin.kickflip.wallpapers") ~= nil then hl.config({ plugin = { kickflip = { wallpapers = [==[' + (d.walls || []).join(";") + ']==] } } }) end end';
        if (Theme.less) lua += ' hl.config({ animations = { enabled = false } })';
        // the windows tile above the caption band (the lower third stays the caption's)
        var sz = plan.size || [1600, 900], W = sz[0], H = sz[1];   // the stage's size (the overlay may not be sized yet)
        lua += ' hl.config({ general = { gaps_out = { top = ' + Math.round(H * 0.07) + ', right = ' + Math.round(W * 0.04)
            + ', bottom = ' + Math.round(H * 0.36) + ', left = ' + Math.round(W * 0.04) + ' } } })';
        hypr(["eval", lua]);
        for (var k in wins) if (wins[k]) wins[k].deck = d;
    }

    Component { id: winComp; SampleWin {} }
    function openWin(kind, fx, close) {
        if (wins[kind]) return;
        var w = winComp.createObject(root, { kind: kind, openFx: fx || "none", closeFx: close || "burn", deck: deck });
        var m = wins; m[kind] = w; wins = m;
    }
    function closeWin(kind, close) {
        var w = wins[kind];
        if (!w) return;
        var m = wins; m[kind] = null; wins = m;
        if (close && close !== w.closeFx) {
            w.closeFx = close;                 // the title names the close effect; give the compositor a beat to see it
            Qt.callLater(function () { closeLater.createObject(root, { target: w }); });
        } else {
            w.destroy();
        }
    }
    Component { id: closeLater; Timer { property var target; interval: 120; running: true; onTriggered: { if (target) target.destroy(); destroy(); } } }

    Component { id: procComp; Process {} }
    // a shipped runtime: its output goes to this log (the show's evidence), tagged with the act
    Component { id: runComp; Process { id: rp; property string tag: ""
        stdout: SplitParser { onRead: data => root.log("[" + rp.tag + "] " + data) }
        stderr: SplitParser { onRead: data => root.log("[" + rp.tag + "] " + data) } } }
    Component { id: ctlComp; Process { id: pr; property string what: ""; stdout: SplitParser { onRead: data => { if (data.trim() !== "ok") root.log("hyprctl " + pr.what + ": " + data) } } } }
    function hypr(args) {
        var p = ctlComp.createObject(root, { command: ["hyprctl"].concat(args), what: args.join(" ").slice(0, 90) });
        p.exited.connect(function () { p.destroy(); });
        p.running = true;
    }
    // a shipped runtime's window fills the stage (a rule alone isn't enough once the plugins are loaded):
    // ask for fullscreen as soon as it has mapped, twice, in case it maps late
    Component { id: fullLater; Timer { property string cls; property int left: 3; interval: 250; repeat: true; running: true
        onTriggered: { root.hypr(["dispatch", 'hl.dsp.window.fullscreen({ window = "class:^(' + cls + ')$", mode = "fullscreen", action = "set" })']); if (--left <= 0) destroy(); } } }
    function spawn(c) {
        kill(c.id);
        var envs = {};
        if (c.deckfile && deck.deckfile) envs.HYPRBRO_DECK = deck.deckfile;
        var p = runComp.createObject(root, { command: c.argv, environment: envs, tag: c.id });
        var m = procs; m[c.id] = p; procs = m;
        p.running = true;
        if (c.cls) fullLater.createObject(root, { cls: c.cls });
    }
    function kill(id) {
        var p = procs[id];
        if (!p) return;
        var m = procs; delete m[id]; procs = m;
        p.running = false;
        p.destroy(500);
    }

    function finish(reason) {
        if (ending) return;
        ending = true;
        endReason = reason;
        cueTimer.stop();
        log("finish " + reason);
        for (var id in procs) kill(id);
        crt.collapse(reason !== "done");
    }
    function interrupt(why) {
        if (!armed || ending) return;
        finish("interrupt:" + why);
    }

    // ------------------------------------------------------------------ the backdrop (the deck's wallpaper)
    PanelWindow {
        id: backdrop
        WlrLayershell.layer: WlrLayer.Background
        WlrLayershell.namespace: "bro-showoff-backdrop"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        color: Theme.bg
        function show(src) {
            var top = wa.opacity > 0.5 ? wb : wa, bottom = top === wa ? wb : wa;
            top.source = Theme.url(src);
            top.opacity = 1; bottom.opacity = 0;
        }
        Image { id: wa; anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true; opacity: 0
                sourceSize.width: backdrop.width; Behavior on opacity { NumberAnimation { duration: Theme.less ? 1200 : 700; easing.type: Easing.InOutQuad } } }
        Image { id: wb; anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true; opacity: 0
                sourceSize.width: backdrop.width; Behavior on opacity { NumberAnimation { duration: Theme.less ? 1200 : 700; easing.type: Easing.InOutQuad } } }
    }

    // ------------------------------------------------------------------ the overlay
    PanelWindow {
        id: overlay
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-showoff"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        color: "transparent"

        Item {
            anchors.fill: parent
            focus: true
            Keys.onPressed: function (e) { root.interrupt("key"); e.accepted = true; }
        }
        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.BlankCursor
            property real x0: -1
            property real y0: -1
            onPressed: root.interrupt("click")
            onWheel: root.interrupt("scroll")
            onPositionChanged: function (m) {
                if (x0 < 0 || !root.armed) { x0 = m.x; y0 = m.y; return; }
                if (Math.abs(m.x - x0) + Math.abs(m.y - y0) > 48) root.interrupt("pointer");
            }
        }

        // a soft vignette under the caption so text holds over any wallpaper
        Rectangle {
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            height: parent.height * 0.42
            opacity: root.actIdx > 0 && !root.titleOn ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 500 } }
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 1; color: Theme.alpha("black", 0.55) }
            }
        }

        Rectangle {                     // the windows step back while the stills play
            anchors.fill: parent
            color: Theme.bg
            opacity: gallery.opacity * 0.72
        }
        Gallery {
            id: gallery
            anchors.centerIn: parent
            anchors.verticalCenterOffset: -parent.height * 0.10
            width: Math.min(parent.width * 0.52, parent.height * 0.5 * 16 / 9); height: width * 9 / 16
        }

        Caption {
            id: caption
            anchors.left: parent.left; anchors.bottom: parent.bottom
            anchors.leftMargin: Math.max(28, parent.width * 0.04); anchors.bottomMargin: Math.max(28, parent.height * 0.07)
            slide: 1
        }

        // the open and the outro: a dim scrim so the wordmark reads over windows and wallpaper
        Rectangle {
            anchors.fill: parent
            color: "black"
            opacity: root.titleOn ? 0.42 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.less ? 700 : 420 } }
        }
        // the wordmark
        Column {
            id: title
            anchors.centerIn: parent
            spacing: 16
            opacity: root.titleOn ? 1 : 0
            scale: root.titleOn || Theme.less ? 1 : 1.04
            Behavior on opacity { NumberAnimation { duration: Theme.less ? 700 : 420 } }
            Behavior on scale { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: root.titleText
                color: Theme.hot
                font.family: Theme.fontDisplay; font.pixelSize: Math.min(overlay.width * 0.085, 150)
                style: Text.Outline; styleColor: Theme.alpha(Theme.accent, 0.45)
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(overlay.width * 0.36, 620); height: 3
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.15; color: Theme.rb(0) }
                    GradientStop { position: 0.38; color: Theme.rb(1) }
                    GradientStop { position: 0.62; color: Theme.rb(3) }
                    GradientStop { position: 0.85; color: Theme.rb(5) }
                    GradientStop { position: 1.0; color: "transparent" }
                }
                Image { anchors.fill: parent; source: Theme.scanlines; fillMode: Image.Tile; opacity: 0.3; smooth: false }
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: root.titleSub.toUpperCase()
                color: Theme.mix(Theme.accent, Theme.hot, 0.3)
                font.family: Theme.fontHud; font.pixelSize: Math.min(overlay.width * 0.016, 26); font.letterSpacing: 6
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: root.titleSay
                color: Theme.label
                font.family: Theme.fontMono; font.pixelSize: Math.min(overlay.width * 0.011, 18)
                topPadding: 18
            }
        }

        Gems {
            id: gems
            anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.rightMargin: Math.max(28, parent.width * 0.04); anchors.bottomMargin: Math.max(34, parent.height * 0.07)
            acts: root.plan.acts.filter(a => a.id !== "open" && a.id !== "outro")
            cur: {
                var a = root.plan.acts[root.actIdx];
                if (!a) return -1;
                if (a.id === "outro") return acts.length;
                return acts.findIndex(x => x.id === a.id);
            }
            opacity: root.actIdx > 0 && !root.ending ? 0.9 : 0
            Behavior on opacity { NumberAnimation { duration: 400 } }
        }

        Text {
            anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: Math.max(20, parent.width * 0.02)
            text: "any key ends the show"
            color: Theme.label
            font.family: Theme.fontHud; font.pixelSize: 14; font.letterSpacing: 2
            opacity: root.armed && !root.ending ? 0.7 : 0
            Behavior on opacity { NumberAnimation { duration: 600 } }
        }

        Crt {
            id: crt
            onCollapsed: {
                console.log("SHOWOFF-END " + root.endReason);
                quitTimer.start();
            }
        }
    }
    Timer { id: quitTimer; interval: 60; onTriggered: Qt.quit() }
}
