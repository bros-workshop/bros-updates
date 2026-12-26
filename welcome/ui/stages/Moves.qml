import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import qs
import qs.components
import "../Glyphs.js" as G

// The moves: a game tutorial. Each move is detected from Hyprland's own event socket (in-process, no polling),
// every step has a skip and, after 25 s or two misses, a hint. Keyboard-only rigs get key variants of the
// gestures. The panic key is taught for real: Bail closes Welcome; Welcome's unbail hook brings it back here.
//
// Each step owns what
// appeared *during* it as its target (the search bar, the shortcut sheet, the shelf, the terminal: by the address
// Hyprland's openwindow event gave, never by class alone; the workspace the cube left). While one is open the
// card docks to a slim pill at the screen edge, so it never stands in front of it; once the move is done the
// step lingers a few seconds ("nailed it", keep it open / next move), then the engine puts it all away
// (owned.py: closes those addresses after re-checking pid and class, goes back to the workspace). Skipping,
// pausing, leaving the chapter and quitting put it away too; a crash is cleaned by the engine's janitor.
Item {
    id: mv
    property bool touchpad: true
    property var done: ({})               // step id -> "done" | "skipped"
    property int at: 0
    property string sampleAddr: ""
    property bool hint: false
    property bool lockSeen: false
    property string phase: "try"          // try | nailed | advancing
    property var owned: []                // addresses this step owns (still open)
    property bool shelfOpen: false
    property bool sampleFull: false
    property var surface: null            // the latest owned window's box (monitor-relative), for docking
    property int secsLeft: 0                  // the linger countdown
    property bool holding: false          // "keep it open"
    readonly property bool hasOpen: owned.length > 0 || shelfOpen
    readonly property bool docked: visible && (hasOpen || sampleFull || (phase === "nailed" && step.id === "cube"))
    readonly property string scope: "moves:" + step.id
    signal stepDone(string id, string how)
    signal wantSample(bool on)
    signal finished()
    signal continueTour()

    readonly property var steps: [
        { id: "flames", title: "Flick it into the flames", glyph: "swipe-up", gesture: "up",
          say: touchpad ? "Three fingers up on the sample window. It closes — and burns." : "Press SUPER + Q on the sample window. It closes — and burns.",
          keys: "SUPER + Q", sample: true },
        { id: "closer", title: "Bring it closer", glyph: "swipe-down", gesture: "down",
          say: touchpad ? "Three fingers down: fullscreen. Three fingers down again to come back." : "SUPER + F: fullscreen. SUPER + F again to come back.",
          keys: "SUPER + F", sample: true },
        { id: "cube", title: "Kick the cube", glyph: "swipe", gesture: "horizontal",
          say: touchpad ? "Three fingers sideways. Your desktop turns." : "SUPER + CTRL + → turns the cube.", keys: "SUPER + CTRL + →", linger: 2 },
        { id: "launcher", title: "Find an app", glyph: "apps", keys: launcherKey,
          say: (launcherKey ? "Press " + launcherKey : "Open the app launcher") + ". Type “Files” to find it. Press Esc to come back." },
        { id: "search", title: "Ask anything", glyph: "search", say: "Press SUPER + G. Try “def prism” for a definition or “etym prism” for its origin. Esc closes Search.", keys: "SUPER + G",
          owns: /^(hypr-search)$/ },
        { id: "shortcuts", title: "Every shortcut", glyph: "keyboard", say: "Press Super and question mark to see every shortcut — you can change them right there. Esc closes it.", keys: "SUPER + ?",
          owns: /^(hypr-shortcuts)$/ },
        { id: "shelf", title: "The shelf", glyph: "apps", say: "SUPER + X opens the shelf: meters, battery, the deck.", keys: "SUPER + X", shelf: true },
        { id: "talk", title: "Talk to your computer", glyph: "terminal", say: "SUPER + Return opens the BrOS terminal. Type:  bro what can i say", keys: "SUPER + Return",
          owns: /^(hyprbro-term|kitty)$/, holdFor: true },
        { id: "dial", title: "The dial", glyph: "power", say: "SUPER + ALT + C (or the bar's power button). Spin your pointer round the ring. Esc to stay.", keys: "SUPER + ALT + C" },
        { id: "brb", title: "Brb", glyph: "lock", say: "SUPER + L locks. Slide (or type your password) to get back in.", keys: "SUPER + L" },
        { id: "panic", title: "The panic key", glyph: "shield", say: "SUPER + CTRL + ALT + B: every effect off, instantly. Then SUPER + CTRL + ALT + SHIFT + B brings it all back.", keys: "SUPER + CTRL + ALT + B" }
    ]
    readonly property var step: steps[Math.min(at, steps.length - 1)]

    function start() {
        at = 0;
        while (at < steps.length && done[steps[at].id]) at++;
        if (at >= steps.length) { finished(); return; }
        enter();
    }
    function enter() {
        hint = false;
        misses = 0;
        phase = "try";
        owned = []; shelfOpen = false; sampleFull = false; surface = null; holding = false;
        hintTimer.restart();
        // a sample window the last move closed comes back for the next one
        wantSample(false);
        if (step.sample) remap.restart();
        talkSeen = false;
        if (step.id === "cube" && Hyprland.focusedWorkspace)
            Engine.call("own", { kind: "workspace", workspace: Hyprland.focusedWorkspace.id, scope: scope }, function () {});
        if (step.id === "launcher") launcherKey = "";
        Engine.call("lesson", { step: step.id }, function (reply) {
            if (mv.step.id === "launcher") mv.launcherKey = reply.launcher || "";
        });
    }
    // the move happened (or was skipped): linger while what it opened is still up, then put it all away
    function complete(how) {
        if (phase !== "try") return;
        var id = step.id;
        var d = Object.assign({}, done); d[id] = how; done = d;
        stepDone(id, how);
        if (how === "done" && (hasOpen || step.linger)) {
            phase = "nailed";
            secsLeft = step.linger || (Theme.calm ? 8 : 6);
            holding = false;
            linger.restart();
            return;
        }
        finishStep();
    }
    function finishStep() {
        if (phase === "advancing") return;
        phase = "advancing";
        linger.stop();
        putAway();
        at++;
        while (at < steps.length && done[steps[at].id]) at++;
        if (at >= steps.length) { wantSample(false); Engine.call("lesson", { step: "" }, function () {}); finished(); return; }
        advanceDelay.restart();
    }
    // close this step's windows, the shelf, go back to the workspace (the engine re-checks every address)
    function putAway() {
        Engine.call("release", { scope: "moves:" + step.id }, function () {});
        owned = []; shelfOpen = false; sampleFull = false; surface = null;
    }
    // pause card, leaving the chapter: everything the moves opened goes away; the step itself stays where it was
    function pauseAll() {
        linger.stop();
        Engine.call("release", { scope: "moves:" }, function () {});
        owned = []; shelfOpen = false; surface = null;
        if (phase === "nailed") finishStep();
    }
    function own(addr) {
        if (owned.indexOf(addr) >= 0) return;
        owned = owned.concat([addr]);
        Engine.call("own", { kind: "window", address: addr, scope: scope }, function (r) {
            if (r.ok && r.rect) mv.surface = r.rect;
            else if (!r.ok || !r.owned) mv.owned = mv.owned.filter(function (a) { return a !== addr; });
        });
    }
    function gone(addr) {
        var i = owned.indexOf(addr);
        if (i < 0) return;
        owned = owned.filter(function (a) { return a !== addr; });
        Engine.call("forget", { kind: "window", address: addr }, function () {});
        if (phase === "nailed" && !hasOpen) finishStep();
    }
    function keepOpen() { holding = true; linger.stop(); }

    Timer { id: advanceDelay; interval: 900; onTriggered: mv.enter() }
    Timer { id: remap; interval: 350; onTriggered: mv.wantSample(true) }
    Timer { id: hintTimer; interval: 25000; onTriggered: mv.hint = true }
    Timer {
        id: linger
        interval: 1000; repeat: true
        onTriggered: { mv.secsLeft--; if (mv.secsLeft <= 0) mv.finishStep(); }
    }
    property int misses: 0
    property string launcherKey: ""
    property bool talkSeen: false
    onVisibleChanged: if (!visible) pauseAll()

    // ---------------------------------------------------------------- detection (Hyprland socket2, in-process)
    Connections {
        target: Hyprland
        enabled: mv.visible
        function onRawEvent(ev) {
            var n = ev.name, d = ev.data || "";
            if (mv.debug) console.info("welcome event " + n + " >> " + d + " (step " + mv.step.id + ", " + mv.phase + ")");
            var f = d.split(",");
            if (n === "openwindow" && d.indexOf("bro-welcome-sample-lesson") >= 0) mv.sampleAddr = f[0];
            if (n === "closewindow") mv.gone(f[0]);
            if (n === "closelayer" && /^noctalia-(panel|attached-panel)/.test(d) && mv.shelfOpen) {
                mv.shelfOpen = false;
                Engine.call("forget", { kind: "shelf" }, function () {});
                if (mv.phase === "nailed" && !mv.hasOpen) mv.finishStep();
            }
            if (!mv.visible || mv.phase === "advancing" || advanceDelay.running) return;
            var s = mv.step.id;
            // a window this step asked for: it's the step's to put away (address from this very event)
            if (n === "openwindow" && mv.step.owns && f.length >= 3 && mv.step.owns.test(f[2]) && mv.phase !== "advancing") mv.own(f[0]);
            if (mv.phase !== "try") return;
            if (s === "flames" && n === "closewindow" && mv.sampleAddr !== "" && d.indexOf(mv.sampleAddr) === 0) mv.complete("done");
            else if (s === "closer" && n === "fullscreen" && d === "1") { mv.closerIn = true; mv.sampleFull = true; }
            else if (s === "closer" && n === "fullscreen" && d === "0" && mv.closerIn) { mv.closerIn = false; mv.sampleFull = false; mv.complete("done"); }
            else if (s === "cube" && (n === "kickflip" && d.indexOf("begin") === 0 || n === "workspacev2")) mv.complete("done");
            else if (s === "search" && n === "openwindow" && f[2] === "hypr-search") mv.complete("done");
            else if (s === "shortcuts" && n === "openwindow" && f[2] === "hypr-shortcuts") mv.complete("done");
            else if (s === "shelf" && n === "openlayer" && /^noctalia-(panel|attached-panel)/.test(d)) {
                mv.shelfOpen = true;
                Engine.call("own", { kind: "shelf", scope: mv.scope + ":shelf" }, function () {});
                mv.complete("done");
            }
            else if (s === "talk" && n === "openwindow" && /^(hyprbro-term|kitty)$/.test(f[2] || "")) mv.talkSeen = true;
            else if (s === "dial" && n === "closelayer" && d.indexOf("hyprbro-peace") === 0) mv.complete("done");
            else if (s === "brb" && (n === "closelayer" || n === "openlayer") && d.indexOf("hyprbro-bouncer") === 0) { if (n === "closelayer") mv.complete("done"); }
            else if (n === "closewindow" || n === "openwindow") { mv.misses++; if (mv.misses >= 2) mv.hint = true; }
        }
    }
    property bool closerIn: false
    readonly property bool debug: Quickshell.env("WELCOME_DEBUG_EVENTS") === "1"
    // Lingo's "said" marker (requested: lingo writes the last sentence it understood); until it exists, a
    // "done" button shows once the terminal opened.
    FileView {
        id: said
        path: Quickshell.env("WELCOME_STATE") + "/../lingo/said"
        watchChanges: true
        printErrors: false
        onFileChanged: { reload(); if (mv.step.id === "talk" && /what can i say/.test(text())) mv.complete("done") }
    }

    // A completed lesson can also be revisited from the rail or resumed after Bail.
    Column {
        visible: mv.at >= mv.steps.length
        anchors.centerIn: parent
        spacing: 16
        Pips { anchors.horizontalCenter: parent.horizontalCenter }
        NeonButton {
            text: "Continue to your setup"
            glyph: G.g("right")
            primary: true
            onClicked: mv.continueTour()
        }
    }

    // ---------------------------------------------------------------- the mission strip
    Row {
        id: strip
        visible: !mv.docked && mv.at < mv.steps.length
        anchors.fill: parent
        spacing: 26
        Item {
            width: Math.min(150, mv.height * 0.75); height: parent.height
            GestureGlyph {
                visible: mv.touchpad && !!mv.step.gesture
                anchors.centerIn: parent
                width: parent.width; height: parent.width * 0.7
                dir: mv.step.gesture || "right"
                fingers: 3
            }
            Text {
                visible: !(mv.touchpad && !!mv.step.gesture)
                anchors.centerIn: parent
                text: G.g(mv.step.glyph)
                font.family: Theme.fontGlyph; font.pixelSize: 66
                color: Theme.hot
                style: Text.Outline; styleColor: Theme.alpha(Theme.accent, 0.7)
            }
        }
        Column {
            width: parent.width - Math.min(150, mv.height * 0.75) - 26
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            Text { Accessible.role: Accessible.StaticText; Accessible.name: text; objectName: "lbl:move"; text: ("MOVE " + (mv.at + 1) + " OF " + mv.steps.length); font.family: Theme.fontHud; font.pixelSize: 12 * Theme.ts
                   font.letterSpacing: 2.6; color: Theme.muted }
            Text { Accessible.role: Accessible.Heading; Accessible.name: text; objectName: "lbl:move-title"; text: mv.step.title; font.family: Theme.fontUi; font.pixelSize: 28 * Theme.ts; font.weight: Font.Black; color: Theme.hot }
            Text { Accessible.role: Accessible.StaticText; Accessible.name: text; onTextChanged: if (visible) Accessible.announce(mv.step.title + ". " + text); width: parent.width; text: mv.step.say; wrapMode: Text.WordWrap; font.family: Theme.fontUi; font.pixelSize: 16 * Theme.ts; color: Theme.fg }
            Row {
                spacing: 10
                // the keys, lit like a keyboard row
                Repeater {
                    model: mv.step.keys && (mv.hint || !mv.touchpad || !mv.step.gesture) ? mv.step.keys.split(" + ") : []
                    Rectangle {
                        width: Math.max(38, kt.implicitWidth + 18); height: 30
                        color: Theme.alpha(Theme.accent, 0.25)
                        radius: 5
                        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 3; color: Theme.accent }
                        Text { Accessible.role: Accessible.StaticText; Accessible.name: text; id: kt; anchors.centerIn: parent; text: modelData; color: Theme.hot; font.family: Theme.fontHud; font.pixelSize: 13 }
                    }
                }
                NeonButton { visible: mv.step.id === "launcher"; text: "I found it"; primary: true; onClicked: mv.complete("done") }
                NeonButton { visible: mv.step.id === "talk" && mv.talkSeen; text: "I typed it"; primary: true; onClicked: mv.complete("done") }
                NeonButton { text: "skip this one"; quiet: true; onClicked: mv.complete("skipped") }
                NeonButton { visible: !mv.hint && !!mv.step.gesture && mv.touchpad; text: "hint"; quiet: true; onClicked: mv.hint = true }
            }
            Pips {}
        }
    }

    // ---------------------------------------------------------------- docked: one line at the screen edge
    Row {
        id: pill
        visible: mv.docked
        anchors.fill: parent
        spacing: 14
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: mv.phase === "nailed" ? G.g("check") : G.g(mv.step.glyph)
            font.family: Theme.fontGlyph; font.pixelSize: 24
            color: mv.phase === "nailed" ? Theme.good : Theme.hot
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 24 - 14 * 3 - pillButtons.width
            spacing: 1
            Text {
                Accessible.role: Accessible.StaticText; Accessible.name: text
                objectName: "lbl:move-docked"
                width: parent.width; elide: Text.ElideRight
                text: "MOVE " + (mv.at + 1) + " OF " + mv.steps.length + "  ·  " + mv.step.title.toUpperCase()
                font.family: Theme.fontHud; font.pixelSize: 11 * Theme.ts; font.letterSpacing: 2.2; color: Theme.accent
            }
            Text {
                Accessible.role: Accessible.StaticText; Accessible.name: text; onTextChanged: if (visible && mv.phase !== "nailed") Accessible.announce(text)
                width: parent.width; elide: Text.ElideRight
                text: mv.phase === "nailed"
                      ? (mv.hasOpen ? (mv.holding ? "nailed it. close it when you're done, or go on." : "nailed it. putting it away in " + mv.secsLeft + " s")
                                    : "nailed it. taking you back in " + mv.secsLeft + " s")
                      : mv.step.say
                font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts; color: Theme.fg
            }
        }
        Row {
            id: pillButtons
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            NeonButton { visible: mv.phase === "nailed" && mv.hasOpen && !mv.holding; text: "keep it open"; quiet: true; onClicked: mv.keepOpen() }
            NeonButton { visible: mv.phase === "nailed"; text: "next move"; glyph: G.g("right"); primary: true; onClicked: mv.finishStep() }
            NeonButton { visible: mv.phase === "try" && mv.step.id === "talk" && mv.talkSeen; text: "I typed it"; primary: true; onClicked: mv.complete("done") }
            NeonButton { visible: mv.phase === "try"; text: "skip this one"; quiet: true; onClicked: mv.complete("skipped") }
        }
    }

    component Pips: Row {
        spacing: 7
        Repeater {
            model: mv.steps
            Rectangle {
                width: 22; height: 5
                color: mv.done[modelData.id] === "done" ? Theme.rb(index) : (index === mv.at ? Theme.hot : Theme.alpha(Theme.fg, 0.15))
                opacity: mv.done[modelData.id] === "skipped" ? 0.35 : 1
            }
        }
    }
}
