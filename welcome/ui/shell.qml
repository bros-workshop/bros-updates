import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Io
import qs
import qs.components
import qs.stages
import "Glyphs.js" as G

// Welcome: the guided first run of BrOS. One overlay layer over the live desktop; it draws a coach card, a gem
// rail and a few marks, and lets everything else through (input mask), so the desktop is the preview.
// The engine (`bro welcome serve`, Python) owns the option model and runs the owners' commands.
ShellRoot {
    id: root
    readonly property bool firstLogin: Quickshell.env("WELCOME_FIRST_FRAME") === "1"
    property bool firstPaint: firstLogin
    property var routeIds: []
    property var statusMap: ({})
    property var chapterList: []
    property string cur: ""
    property var ch: null
    property var info: ({})
    property string toast: ""
    property bool toastBad: false
    property real scan: 0
    property string railExtra: ""
    property string sampleWant: ""          // "", "samples", "moves"
    property bool closing: false
    property bool demoOpen: false           // a "try it" surface this chapter opened (a lock screen preview) is up
    property bool aside: false              // Apps, Steam or settings, opened from here, has the screen and the keys
    property bool moreHere: false
    property int page: 0                    // the options page shown (long chapters page instead of clipping)
    property var pages: []                  // [{y, end, title}]
    property real pagerKeep: 0              // the pager's height this chapter visit: it only grows, so paging never reflows it
    // the chapter's body options in runs of the same tab
    readonly property var groups: {
        var out = [];
        if (!ch) return out;
        ch.options.forEach(function (o) {
            if (o.inline || o.footer) return;
            var t = o.tab || "";
            if (!out.length || out[out.length - 1].tab !== t) out.push({ tab: t, options: [] });
            out[out.length - 1].options.push(o);
        });
        return out;
    }
    property var summary: []
    readonly property string stage: ch ? ch.stage : "ring"
    readonly property int idx: routeIds.indexOf(cur)
    readonly property bool isFirst: idx <= 0
    readonly property bool isLast: idx >= routeIds.length - 1

    // ---------------------------------------------------------------- engine
    Connections {
        target: Engine
        function onEvent(ev) {
            if (ev.event === "ready") root.boot();
            if (ev.event === "demo" && ev.chapter === root.cur) root.demoOpen = ev.open;
        }
    }
    function boot() {
        Engine.call("state", {}, function (r) {
            if (!r.ok) { Engine.failure(r.error); return; }
            applyState(r);
            var want = Quickshell.env("WELCOME_CHAPTER");
            go(want && want !== "" ? want : r.resume);
        });
    }
    function applyState(r) {
        info = r;
        Theme.pal = r.palette;
        Theme.guide = r.state.guide || "lilbro";
        Theme.bigText = r.state.text_size === "big";
        Theme.lessMotion = r.state.motion === "less";
        Theme.send = r.send || "full-send";
        routeIds = r.progress.chapters;
        statusMap = r.progress.status;
        chapterList = r.chapters.filter(function (c) { return r.progress.chapters.indexOf(c.id) >= 0; });
    }
    function refreshState(cb) { Engine.call("state", {}, function (r) { if (r.ok) applyState(r); if (cb) cb(); }); }
    function go(id) {
        if (!id) return;
        Engine.call("goto", { chapter: id }, function () {});
        Engine.call("chapter", { chapter: id }, function (r) {
            if (!r.ok && Engine.starting) { Engine.failure(r.error); return; }
            if (!r.ok) { say("couldn't open " + id + ": " + r.error, true); return; }
            if (cur !== id) { page = 0; pages = []; pagerKeep = 0; demoOpen = aside = false; paginate.restart(); }
            moreHere = false;
            ch = r.chapter;
            Engine.opened();
            // A new chapter is a new page: say where the tour is.
            if (cur !== id) scene.Accessible.announce([ch.title, ch.sub].filter(Boolean).join(". "));
            cur = id;
            toast = "";
            refreshState();
            // The new account already has the ring. Put the fully lit
            // choices on its first frame instead of fading an empty card in.
            if (firstPaint && id === "hello") content.opacity = 1;
            else enter.restart();
            if (id === "done") { loadSummary(); appsView.refresh(); }
        });
    }
    function refresh() {
        Engine.call("chapter", { chapter: cur, more: moreHere }, function (r) { if (r.ok && cur === r.chapter.id) ch = r.chapter; });
    }
    function say(t, bad) { toast = t; toastBad = !!bad; toastTimer.restart(); scene.Accessible.announce(t); }
    Timer { id: toastTimer; interval: 6000; onTriggered: root.toast = "" }

    function next() {
        if (cur === "hello" && (info.state || {}).route === "mike") {
            say("applying BrOS picks…");
            Engine.call("picks_apply", {}, function (r) {
                if (r.ok) say("applied the recommendations: " + r.applied.length + " BrOS picks" + (r.problems.length ? " (" + r.problems.length + " skipped)" : ""));
                Engine.call("mark", { chapter: cur, status: "done" }, function () {});
                refreshState(function () { go(root.routeIds[1]); });
            });
            return;
        }
        Engine.call("mark", { chapter: cur, status: "done" }, function () {});
        if (cur === "done" || isLast) { finish(); return; }
        refreshState(function () { go(root.info.nextStop); });
    }
    function skip() {
        Engine.call("mark", { chapter: cur, status: "skipped" }, function () {});
        if (isLast) { finish(); return; }
        refreshState(function () { go(root.info.nextStop); });
    }
    function back() { if (!isFirst) go(routeIds[idx - 1]); }
    function finish() {
        Engine.call("mark", { chapter: "done", status: "done" }, function () {});
        closing = true;
        finalRing.ignite();
        quitTimer.start();
    }
    Timer { id: quitTimer; interval: Theme.calm ? 900 : 2600; onTriggered: root.quit() }
    // what Welcome opened goes away with it (the engine releases on quit; its janitor covers a crash)
    function quit() {
        if (quitting) return;
        quitting = true;
        Engine.stopping = true;
        if (!Engine.ready) { Qt.quit(); return; }
        quitLater.start();                               // never hang on a stuck engine
        Engine.call("release", { scope: "" }, function () { Engine.call("quit", {}, function () {}); Qt.quit() });
    }
    property bool quitting: false
    Timer { id: quitLater; interval: 2500; onTriggered: Qt.quit() }
    function closeDemo() { Engine.call("release", { scope: "chapter:" + root.cur }, function () {}); root.demoOpen = false }

    function switchTour(value) {
        Engine.call("local", { key: "route", value: value }, function (r) {
            if (!r.ok) { say(r.error, true); return; }
            refreshState(function () {
                if (cur === "done" && info.nextStop !== "done") go(info.nextStop);
                else {
                    moreHere = false;
                    page = 0;
                    refresh();
                }
            });
        });
    }
    function pick(optId, value) {
        if (optId === "route") { switchTour(value); return; }
        // optimistic: show it selected now, the owner's truth arrives with the refresh
        var c = JSON.parse(JSON.stringify(ch));
        for (var i = 0; i < c.options.length; i++) if (c.options[i].id === optId) c.options[i].current = value;
        ch = c;
        if (cur === "hello") {
            var keyMap = { guide: "guide", text_size: "text_size", motion: "motion" };
            Engine.call("local", { key: keyMap[optId], value: value }, function () {
                refreshState(function () { if (optId === "guide") refresh(); });
            });
            if (optId === "guide") Theme.guide = value;
            if (optId === "text_size") Theme.bigText = value === "big";
            if (optId === "motion") Theme.lessMotion = value === "less";
            return;
        }
        Engine.call("set", { chapter: cur, option: optId, value: value }, function (r) {
            if (r.superseded) return;
            if (!r.ok) say(r.error, true);
            else if (lilbro.visible) lilbro.bounce();
            refresh();
            refreshState();
        });
    }
    function tryIt(optId, value) {
        var o = ch.options.find(function (x) { return x.id === optId; });
        if (o && o.try_action === "open-sample") { reopen.restart(); return; }
        if (o && o.try_action === "close-sample") { reopenB.restart(); return; }
        Engine.call("try", { chapter: cur, option: optId, value: value }, function (r) {
            if (!r.ok) say(r.error, true);
            else if (r.tried && cur === "wallpaper") say("trying it — Next keeps it, Back undoes it");
        });
    }
    Timer { id: reopen; interval: 700 }
    Timer { id: reopenB; interval: 2600 }
    function openTour(id) {
        Engine.call("action", { chapter: "done", option: id }, function (r) {
            if (r.ok && r.pid > 0) root.quit();
            else root.say("Couldn’t open the tour. Try again from Welcome.", true);
        });
    }
    function action(optId) {
        Engine.call("action", { chapter: cur, option: optId }, function (r) {
            if (!r.ok) say(r.error, true);
            else if (cur === "done" && r.pid > 0) aside = true;
        });
    }
    function undoChapter() {
        Engine.call("undo_chapter", { chapter: cur }, function (r) {
            say(r.ok ? (r.problems.length ? "put back, with problems: " + r.problems[0] : "put back how it was") : r.error, !r.ok || r.problems.length);
            refresh(); refreshState();
        });
    }
    // ---------------------------------------------------------------- pages (a long chapter pages instead of clipping)
    Timer { id: paginate; interval: 80; onTriggered: root.repaginate() }
    function pageable(k) { return k.pageable !== undefined && k.visible && k.height > 0 }
    function repaginate() {
        var H = body.height;
        if (H <= 0 || !root.ch) return;
        var kids = leaves();
        kids.sort(function (a, b) { return a.py - b.py || a.x - b.x; });
        var rows = [];
        kids.forEach(function (k) {
            var r = rows.length ? rows[rows.length - 1] : null;
            if (r && Math.abs(k.py - r.y) < 2) { r.end = Math.max(r.end, k.py + k.height); r.items.push(k); }
            else rows.push({ y: k.py, end: k.py + k.height, items: [k] });
        });
        var pg = [];
        rows.forEach(function (r) {
            var tab = r.items[0].tab || "";
            var last = pg.length ? pg[pg.length - 1] : null;
            if (!last || (tab !== "" && tab !== last.tab) || r.end - last.y > H + 0.5) pg.push({ y: r.y, end: r.end, tab: tab, names: [] });
            else last.end = r.end;
            last = pg[pg.length - 1];
            r.items.forEach(function (k) { if (k.opt && k.opt.label) last.names.push(String(k.opt.label)); });
        });
        pg.forEach(function (q) {
            q.title = q.tab !== "" ? q.tab : (q.names.length > 2 ? q.names.slice(0, 2).join(" · ") + " +" + (q.names.length - 2)
                                                                  : (q.names.join(" · ") || "more"));
        });
        if (JSON.stringify(pg.map(function (q) { return [q.y, q.end, q.title]; })) !== JSON.stringify(pages.map(function (q) { return [q.y, q.end, q.title]; })))
            pages = pg;
        if (page >= pages.length) page = Math.max(0, pages.length - 1);
    }
    function leaves() {
        var out = [];
        for (var i = 0; i < opts.children.length; i++) {
            var c = opts.children[i];
            if (c.isGroup) { for (var j = 0; j < c.children.length; j++) if (pageable(c.children[j])) out.push(c.children[j]); }
            else if (pageable(c)) out.push(c);
        }
        return out;
    }
    // the pager's chips: consecutive pages that share a title are one tab
    function pagerTabs() {
        var t = [];
        pages.forEach(function (q, i) {
            var l = t.length ? t[t.length - 1] : null;
            if (l && l.title === q.title) l.last = i; else t.push({ title: q.title, first: i, last: i });
        });
        return t;
    }
    function onPg(k) {
        return pages.length <= 1 || !pages[page] || (k.py >= pages[page].y - 1 && k.py + k.height <= pages[page].end + 1);
    }
    function pageOf(k) {
        for (var i = 0; i < pages.length; i++) if (k.py >= pages[i].y - 1 && k.py < pages[i].end) { page = i; return; }
    }

    // ---------------------------------------------------------------- measuring (tests: every label vs. what could cover it)
    function rectOf(it) {
        var p = it.mapToItem(scene, 0, 0);
        return { x: Math.round(p.x * 10) / 10, y: Math.round(p.y * 10) / 10, w: Math.round(it.width * 10) / 10, h: Math.round(it.height * 10) / 10 };
    }
    function shownChain(it) {
        for (var q = it; q; q = q.parent) { if (!q.visible || q.opacity < 0.02) return false; }
        return true;
    }
    function measure() {
        var labels = [];
        var appsFl = null;
        function walk(it, inBody) {
            for (var i = 0; i < it.children.length; i++) {
                var c = it.children[i];
                if (c.objectName === "viewport-apps") appsFl = c;
                var ib = inBody || c === body;
                var n = c.objectName || "";
                if (n.indexOf("lbl:") === 0 && shownChain(c) && String(c.text || "") !== "") {
                    var inApps = false;
                    for (var q = c; q; q = q.parent) if (q.objectName === "viewport-apps") { inApps = true; break; }
                    if (inApps) {
                        var ar = rectOf(appsFl), lr = rectOf(c);
                        if (lr.y + lr.h <= ar.y || lr.y >= ar.y + ar.h) { walk(c, ib); continue; }    // scrolled out of sight
                    }
                    labels.push({ kind: n.slice(4), text: String(c.text), rect: rectOf(c), inBody: ib, truncated: !!c.truncated, inApps: inApps,
                                  wraps: c.wrapMode !== undefined && c.wrapMode !== Text.NoWrap,
                                  implicitWidth: Math.round(c.implicitWidth), width: Math.round(c.width) });
                }
                walk(c, ib);
            }
        }
        walk(card, false);
        var occ = [];
        function add(name, it) { if (it && shownChain(it) && it.width > 0 && it.height > 0) occ.push({ name: name, rect: rectOf(it) }); }
        add("header", head); add("lilbro", lilbro); add("rail", rail); add("foot", foot); add("pager", pager);
        var pills = [];
        for (var i = 0; i < scene.children.length; i++) if (scene.children[i].objectName === "occ:toast") add("toast", scene.children[i]);
        return { screen: { w: scene.ww, h: scene.hh }, chapter: root.cur, stage: root.stage, card: rectOf(card), docked: card.docked,
                 sampleBeam: { x: sampleBeam.to.x, y: sampleBeam.to.y },
                 compact: card.compact, viewport: body.visible ? rectOf(body) : null, contentHeight: opts.height, pages: root.pages.length,
                 page: root.page, pageTitles: root.pages.map(function (q) { return q.title; }), occluders: occ, labels: labels,
                 apps: appsView.visible ? rectOf(appsView) : null, appsScrolls: !!appsFl && appsFl.contentHeight > appsFl.height + 2,
                 blocks: leaves().map(function (k) { return { id: k.opt ? k.opt.id : "block", x: k.x, y: k.py, w: k.width, h: k.height, onPage: onPg(k) }; }) };
    }
    function loadSummary() {
        Engine.call("summary", {}, function (r) { if (r.ok) summary = r.summary; });
    }

    // ---------------------------------------------------------------- the overlay
    // A normal first launch can go straight from Drop In to the controls.
    // A slow engine still gets the existing loading and recovery screen.
    Timer { id: slowStart; interval: 900; running: root.firstLogin && Engine.starting }
    PanelWindow {
        id: win
        visible: !slowStart.running || Engine.failed
        color: "transparent"
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-welcome"
        WlrLayershell.keyboardFocus: root.firstLogin && Engine.starting && !Engine.failed ? WlrKeyboardFocus.OnDemand
                                    : !root.aside && (root.stage === "ring" || root.stage === "apps") ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.OnDemand
        screen: {
            var fm = Hyprland.focusedMonitor;
            for (var i = 0; i < Quickshell.screens.length; i++)
                if (fm && Quickshell.screens[i].name === fm.name) return Quickshell.screens[i];
            return Quickshell.screens[0];
        }
        mask: Region {
            item: card
            Region { item: rail }
            Region { item: tourMenu }
            Region { item: pause.visible ? pause : dimCatcher }
            Region { item: dimCatcher }
        }

        Item {
            id: scene
            anchors.fill: parent
            focus: true
            Accessible.role: Accessible.Pane
            Accessible.name: "Welcome to BrOS"
            readonly property real ww: width
            readonly property real hh: height

            // The layer exists well before it has a chapter. Report just
            // the first swap with the controls fully visible, even in calm mode.
            Connections {
                target: scene.Window.window
                enabled: root.firstPaint
                function onFrameSwapped() {
                    if (Engine.starting || !root.ch || !content.visible || content.opacity < 1 || root.quitting) return;
                    // An engine that took long enough to show the loading
                    // card can swap a frame before the route delegate exists.
                    if (root.cur === "hello" && !root.leaves().some(function (item) {
                        return item.opt && item.opt.id === "route" && item.width > 0 &&
                               item.height > 0 && item.opacity === 1 && item.onPage;
                    })) return;
                    root.firstPaint = false;
                    Engine.call("presented", {});
                }
            }

            Keys.onPressed: function (e) {
                if (Engine.starting) {
                    if (e.key === Qt.Key_Escape) root.quit();
                    if (Engine.failed && (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab)) return;
                    e.accepted = true;
                    return;
                }
                if ((e.modifiers & Qt.ControlModifier) && e.key === Qt.Key_Right || e.key === Qt.Key_PageDown) { root.next(); e.accepted = true; }
                else if ((e.modifiers & Qt.ControlModifier) && e.key === Qt.Key_Left || e.key === Qt.Key_PageUp) { root.back(); e.accepted = true; }
                else if ((e.modifiers & Qt.ControlModifier) && e.key === Qt.Key_Z) { root.undoChapter(); e.accepted = true; }
                else if ((root.cur === "hello" || pause.visible) && (e.key === Qt.Key_Left || e.key === Qt.Key_Right)) {
                    root.switchTour(e.key === Qt.Key_Left ? "quick" : "full"); e.accepted = true;
                }
                else if (e.key === Qt.Key_Escape) { pause.visible = !pause.visible; e.accepted = true; }
            }

            // the cinematic dim for the opening and closing (the desktop stays visible underneath)
            Rectangle {
                id: dim
                anchors.fill: parent
                color: Theme.bg
                opacity: root.closing ? 0.42 : (root.stage === "ring" && !root.aside ? 0.62 : 0.0)
                Behavior on opacity { NumberAnimation { duration: Theme.calm ? 120 : 600; easing.type: Easing.InOutQuad } }
            }
            Item { id: dimCatcher; width: 0; height: 0 }       // (no input outside the card)

            // ------------------------------------------------ stage marks
            Beam {
                id: barBeam
                visible: root.stage === "bar"
                from: Qt.point(card.x + card.width * 0.5, card.y)
                to: Qt.point(scene.ww * 0.72, 22)
            }
            Beam {
                id: sampleBeam
                pulseSize: 16
                // Run along the empty seam between panes, outside both text areas.
                visible: sampleA.visible && sampleB.visible && !enter.running
                from: Qt.point(card.x + card.width, scene.hh * 0.485)
                to: Qt.point(from.x + (scene.ww - from.x) * 0.16, from.y)
            }
            GestureGlyph {
                visible: root.stage === "cube" && !!info.rig && info.rig.touchpad
                x: scene.ww * 0.62 - width / 2
                y: scene.hh * 0.62
                width: 260; height: 170
                dir: "horizontal"
            }
            Column {
                visible: root.stage === "plasma"
                x: scene.ww * 0.56; y: scene.hh * 0.44
                spacing: 8
                Text { Accessible.role: Accessible.StaticText; Accessible.name: text; text: "move your mouse over here"; color: Theme.alpha(Theme.fg, 0.7); font.family: Theme.fontHud; font.pixelSize: 18; font.letterSpacing: 3 }
                Text { text: "⟶  ⟶  ⟶"; color: Theme.alpha(Theme.accent, 0.6); font.pixelSize: 22 }
            }
            Column {
                visible: root.stage === "pointer"
                x: scene.ww * 0.56; y: scene.hh * 0.40
                spacing: 8
                Text { text: G.g("cursor"); font.family: Theme.fontGlyph; font.pixelSize: 64; color: Theme.hot; style: Text.Outline; styleColor: Theme.accent }
                Text { Accessible.role: Accessible.StaticText; Accessible.name: text; text: "move your mouse — that's the new cursor"; color: Theme.alpha(Theme.fg, 0.75); font.family: Theme.fontHud; font.pixelSize: 17; font.letterSpacing: 2.5 }
            }

            // ------------------------------------------------ the coach card
            // Under 860 logical px the
            // header goes compact; a long chapter pages its options (the pager names every option) instead of
            // clipping them; the toast lives in lil bro's speech line, never over an option; while something the
            // tour opened is up (a move's window, a lock screen preview) the card docks to a pill at the screen edge.
            GlassCard {
                id: card
                // A slow first launch has its own spinner. Keep the desktop
                // ring from showing through it while it waits for a chapter.
                solid: root.firstLogin && Engine.starting
                scanlines: root.scan
                readonly property bool compact: scene.hh < 860
                readonly property bool centered: root.stage === "ring"
                readonly property bool wide: root.stage === "apps" || (!!root.ch && !!root.ch.wide)
                readonly property bool strip: root.stage === "moves"
                readonly property bool docked: root.aside || (strip && movesView.docked) || (root.demoOpen && !strip && !centered)
                readonly property real pillH: 48
                // the docked pill sits in the larger free band above or below what it yields to
                readonly property var avoid: strip ? movesView.surface : null
                readonly property real dockY: {
                    var bottom = scene.hh - pillH - 6;
                    if (root.aside) return 6;         // over the bar, so the window keeps its last lines
                    if (!avoid) return bottom;
                    if (avoid.y + avoid.h <= bottom - 2) return bottom;
                    if (avoid.y >= pillH + 12) return Math.max(6, avoid.y - pillH - 6);
                    return bottom;
                }
                width: docked ? Math.min(980, scene.ww - 80)
                       : centered ? Math.min(900, scene.ww - 120) : (wide ? scene.ww - (compact ? 100 : 140) : (strip ? Math.min(1120, scene.ww - 120)
                       : (root.stage === "plasma" ? 470 : Math.max(540, Math.min(660, scene.ww * 0.36)))))
                readonly property bool split: root.stage === "samples"
                height: docked ? pillH : split ? scene.hh * 0.85
                        : strip ? (compact ? 252 : 330)
                        : (centered ? Math.min(scene.hh - (compact ? 90 : 150), content.implicitHeight + 70) : scene.hh - (compact ? 112 : 160))
                x: docked || centered || strip ? (scene.ww - width) / 2 : split ? 12 : (compact ? 40 : 70)
                y: docked ? dockY : split ? scene.hh * 0.06 : strip ? scene.hh - height - (compact ? 74 : 96)
                   : (centered ? Math.max(compact ? 24 : 50, (scene.hh - 70 - height) / 2) : (compact ? 36 : 62))
                opacity: root.closing ? 0 : 1
                Behavior on width { enabled: !root.firstPaint; SpringAnimation { spring: Theme.spring; damping: Theme.damping * 2; epsilon: 0.5 } }
                Behavior on height { enabled: !root.firstPaint; SpringAnimation { spring: Theme.spring; damping: Theme.damping * 2; epsilon: 0.5 } }
                Behavior on x { enabled: !root.firstPaint; SpringAnimation { spring: Theme.spring; damping: Theme.damping * 2; epsilon: 0.5 } }
                Behavior on y { enabled: !root.firstPaint; SpringAnimation { spring: Theme.spring; damping: Theme.damping * 2; epsilon: 0.5 } }
                Behavior on opacity { NumberAnimation { duration: 500 } }

                Column {
                    anchors.centerIn: parent
                    visible: Engine.starting
                    enabled: Engine.starting
                    spacing: 22
                    Ring {
                        anchors.horizontalCenter: parent.horizontalCenter
                        size: card.compact ? 84 : 128
                        RotationAnimator on rotation {
                            running: Engine.starting && !Engine.failed && !Theme.calm
                            from: 0; to: 360; duration: 2200; loops: Animation.Infinite
                        }
                    }
                    Text {
                        Accessible.role: Accessible.Heading; Accessible.name: text; onTextChanged: Accessible.announce(text)
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: Engine.failed ? "Welcome couldn’t open" : "Getting your desktop ready"
                        color: Theme.hot; font.family: Theme.fontUi; font.pixelSize: card.compact ? 26 : 32; font.bold: true
                    }
                    Row {
                        anchors.horizontalCenter: parent.horizontalCenter
                        visible: Engine.failed
                        spacing: 12
                        NeonButton { text: "Try again"; primary: true; onClicked: Engine.retry() }
                        NeonButton { text: "Skip for now"; quiet: true; onClicked: root.quit() }
                    }
                }
                Item {
                    id: content
                    visible: !Engine.starting
                    enabled: !Engine.starting
                    objectName: "card-content"
                    anchors.fill: parent
                    anchors.margins: card.docked ? 0 : (card.compact || card.strip ? 24 : Theme.pad)
                    anchors.leftMargin: card.docked ? 18 : (card.compact || card.strip ? 26 : Theme.pad)
                    anchors.rightMargin: card.docked ? 12 : (card.compact || card.strip ? 26 : Theme.pad)
                    anchors.topMargin: card.docked ? 0 : (card.compact || card.strip ? 18 : Theme.pad - 4)
                    implicitHeight: head.implicitHeight + opts.height + (pager.visible ? pager.height + 8 : 0) + foot.height + 40
                    opacity: 0
                    transform: Translate { id: slide; x: 0 }

                    Column {
                        id: head
                        objectName: "occ:header"
                        visible: !card.docked && !(card.strip && card.compact)
                        width: parent.width
                        height: visible ? implicitHeight : 0
                        spacing: card.compact ? 6 : 10
                        Ring {
                            id: heroRing
                            visible: root.stage === "ring"
                            size: card.compact ? 76 : 150
                            anchors.horizontalCenter: parent.horizontalCenter
                            LilBro.Visor {
                                id: helloVisor
                                size: heroRing.size
                                visible: root.cur === "hello" && Theme.guide === "lilbro" && heroRing.sweep === 360
                            }
                        }
                        Row {
                            spacing: 12
                            visible: root.stage !== "ring"
                            x: card.strip ? (parent.width - width) / 2 : 0
                            LilBro { id: lilbro; objectName: "occ:lilbro"; visible: Theme.guide === "lilbro" && root.stage !== "ring"; size: card.compact ? 34 : 44 }
                            Column {
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 3
                                Text {
                                    Accessible.role: Accessible.StaticText; Accessible.name: text
                                    visible: !!root.ch && root.ch.kicker !== ""
                                    text: root.ch ? (String(root.idx).padStart(2, "0") + "  ·  " + root.ch.kicker) : ""
                                    font.family: Theme.fontHud; font.pixelSize: 13 * Theme.ts; font.letterSpacing: 3.2
                                    color: Theme.accent
                                }
                                // lil bro's line; a toast takes it over for a few seconds (never over the options)
                                Text {
                                    Accessible.role: Accessible.StaticText; Accessible.name: toasting ? root.toast : text
                                    id: speech
                                    objectName: "toast"
                                    readonly property bool toasting: root.toast !== ""
                                    visible: toasting || (Theme.guide === "lilbro" && !!root.ch && root.ch.lilbro !== "" && root.stage !== "ring")
                                    text: toasting ? (root.toastBad ? "✕  " : "✓  ") + root.toast : (root.ch ? "“" + root.ch.lilbro + "”" : "")
                                    font.family: toasting ? Theme.fontUi : Theme.fontHud; font.pixelSize: 14 * Theme.ts
                                    font.weight: toasting ? Font.DemiBold : Font.Normal
                                    color: toasting ? (root.toastBad ? Theme.bad : Theme.good) : Theme.alpha(Theme.fg, 0.8)
                                    width: Math.min(implicitWidth, card.width - 2 * Theme.pad - 60)
                                    elide: Text.ElideRight
                                }
                            }
                        }
                        Text {
                            Accessible.role: Accessible.Heading; Accessible.name: text
                            visible: !card.strip
                            width: parent.width
                            text: root.ch ? root.ch.title : ""
                            horizontalAlignment: card.centered ? Text.AlignHCenter : Text.AlignLeft
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            font.family: Theme.fontUi
                            font.pixelSize: (card.centered ? (card.compact ? 40 : 54) : (card.compact ? 32 : 42)) * Theme.ts
                            font.weight: Font.Black
                            font.letterSpacing: -0.5
                            color: Theme.hot
                            layer.enabled: true
                            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.55; shadowOpacity: 0.35 + root.scan * 0.5
                                                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 24; autoPaddingEnabled: true }
                        }
                        Text {
                            Accessible.role: Accessible.StaticText; Accessible.name: text
                            visible: !card.strip
                            width: parent.width
                            text: root.ch ? root.ch.sub : ""
                            horizontalAlignment: card.centered ? Text.AlignHCenter : Text.AlignLeft
                            wrapMode: Text.WordWrap
                            maximumLineCount: card.compact ? 2 : 4
                            elide: Text.ElideRight
                            font.family: Theme.fontUi; font.pixelSize: (card.compact ? 14 : 16) * Theme.ts
                            lineHeight: 1.15
                            color: Theme.muted
                        }
                        Chip {
                            visible: !!root.ch && !!root.ch.hasMore
                            text: root.moreHere ? "Essentials only" : "More here"
                            glyph: G.g(root.moreHere ? "bolt" : "tune")
                            selected: root.moreHere
                            small: card.compact
                            onClicked: {
                                root.moreHere = !root.moreHere
                                root.page = 0
                                root.pagerKeep = 0
                                root.refresh()
                            }
                        }
                        Row {
                            visible: root.cur === "hello" && !!root.info.rig
                            anchors.horizontalCenter: parent.horizontalCenter
                            spacing: 8
                            Repeater {
                                model: root.info.rig ? [root.info.rig.tier === "potato" ? "lightweight setup" : root.info.rig.tier + " rig", root.info.rig.touchpad ? "touchpad ✓" : "no touchpad: keys instead",
                                                        root.info.rig.battery ? "laptop" : "desktop",
                                                        root.info.rig.monitors + (root.info.rig.monitors === 1 ? " screen" : " screens")] : []
                                Rectangle {
                                    width: rt.implicitWidth + 18; height: 24
                                    color: Theme.alpha(Theme.bg, 0.45)
                                    border.color: Theme.alpha(Theme.rb(index * 2 + 3), 0.75)
                                    Text { Accessible.role: Accessible.StaticText; Accessible.name: text; id: rt; anchors.centerIn: parent; text: modelData; color: Theme.fg; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 1.4 }
                                }
                            }
                        }
                        Text {
                            Accessible.role: Accessible.StaticText; Accessible.name: text
                            visible: root.stage === "ring" && (root.toast !== "" || (Theme.guide === "lilbro" && !!root.ch && root.ch.lilbro !== ""))
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            text: root.toast !== "" ? (root.toastBad ? "✕  " : "✓  ") + root.toast : (root.ch ? "“" + root.ch.lilbro + "”" : "")
                            font.family: Theme.fontHud; font.pixelSize: 15 * Theme.ts
                            color: root.toast !== "" ? (root.toastBad ? Theme.bad : Theme.good) : Theme.alpha(Theme.accent, 0.95)
                        }
                        Item { width: 1; height: card.compact ? 2 : 6 }
                    }

                    // the pager: a long chapter shows one page of options at a time, and names them all here
                    // one chip per tab (a tab taller than the card spans several pages: a ‹ n/m › stepper walks
                    // them); the row wraps so it never runs past the card at compact sizes.
                    // Its height must not change while paging (the options area below it sets the page breaks):
                    // chips keep their bold width, the stepper's slot is reserved whenever any tab spans pages (it
                    // only fades on one-page tabs), and within a chapter visit the pager only ever grows, so a new
                    // set of page titles can't flip it back and forth between one and two rows.
                    Flow {
                        id: pager
                        objectName: "pager"
                        anchors.top: head.bottom
                        width: parent.width
                        visible: !card.docked && body.visible && root.pages.length > 1
                        height: visible ? Math.max(implicitHeight, root.pagerKeep) : 0
                        spacing: 6
                        readonly property var tabs: visible ? root.pagerTabs() : []
                        readonly property int maxSpan: tabs.reduce(function (m, t) { return Math.max(m, t.last - t.first + 1); }, 1)
                        onImplicitHeightChanged: if (visible && implicitHeight > root.pagerKeep) root.pagerKeep = implicitHeight
                        onVisibleChanged: if (visible && implicitHeight > root.pagerKeep) root.pagerKeep = implicitHeight
                        onWidthChanged: root.pagerKeep = 0
                        Repeater {
                            model: pager.tabs
                            Chip {
                                small: true
                                text: modelData.title
                                selected: root.page >= modelData.first && root.page <= modelData.last
                                onClicked: if (!selected) root.page = modelData.first
                            }
                        }
                        Row {
                            id: stepper
                            objectName: "pager-stepper"
                            readonly property var cur: pager.tabs.filter(function (t) { return root.page >= t.first && root.page <= t.last; })[0]
                            readonly property bool live: !!cur && cur.last > cur.first
                            visible: pager.visible && pager.maxSpan > 1
                            opacity: live ? 1 : 0
                            enabled: live
                            spacing: 4
                            Chip { small: true; text: "‹"; Accessible.name: "Earlier choices"; enabled_: stepper.live && root.page > stepper.cur.first; onClicked: if (enabled_) root.page-- }
                            Chip {
                                small: true; selected: true
                                Accessible.name: "Page " + text.replace("/", "of")
                                width: Math.max(implicitWidth, widest.implicitWidth + 4)
                                text: stepper.live ? (root.page - stepper.cur.first + 1) + " / " + (stepper.cur.last - stepper.cur.first + 1) : ""
                                Chip { id: widest; visible: false; small: true; selected: true; text: pager.maxSpan + " / " + pager.maxSpan }
                            }
                            Chip { small: true; text: "›"; Accessible.name: "More choices"; enabled_: stepper.live && root.page < stepper.cur.last; onClicked: if (enabled_) root.page++ }
                        }
                    }

                    // the options (or a stage's own view)
                    Flickable {
                        id: body
                        objectName: "viewport"
                        anchors.top: pager.visible ? pager.bottom : head.bottom
                        anchors.topMargin: pager.visible ? 10 : 0
                        anchors.bottom: foot.top
                        anchors.bottomMargin: 10
                        width: parent.width
                        contentHeight: opts.height
                        clip: true
                        interactive: false
                        boundsBehavior: Flickable.StopAtBounds
                        visible: !card.docked && root.stage !== "apps" && root.stage !== "moves"
                        implicitHeight: opts.height
                        contentY: root.pages.length > 1 && root.pages[root.page] ? root.pages[root.page].y : 0
                        Behavior on contentY { NumberAnimation { duration: Theme.calm ? 0 : 260; easing.type: Easing.OutCubic } }
                        onHeightChanged: paginate.restart()
                        WheelHandler {
                            enabled: root.pages.length > 1
                            onWheel: function (ev) {
                                if (ev.angleDelta.y < 0 && root.page < root.pages.length - 1) root.page++;
                                else if (ev.angleDelta.y > 0 && root.page > 0) root.page--;
                            }
                        }
                        // options grouped by their tab (a tab always starts a new row and a new page)
                        Column {
                            id: opts
                            width: body.width
                            spacing: card.compact ? 16 : 22
                            onHeightChanged: paginate.restart()
                            NeonButton {
                                id: continueFull
                                visible: root.cur === "done" && (root.info.state || {}).route === "quick" && !!root.info.remainingFull
                                text: "Continue with Full  ·  " + (root.info.remainingFull || 0) + " more stops"
                                glyph: G.g("route")
                                property bool pageable: true
                                property string tab: ""
                                readonly property real py: y
                                opacity: root.onPg(continueFull) ? 1 : 0
                                enabled: opacity > 0
                                onClicked: root.switchTour("full")
                            }
                            Summary { id: summaryView; visible: root.cur === "done"; width: opts.width; items: root.summary; property bool pageable: true; property string tab: ""
                                      readonly property real py: y
                                      opacity: root.onPg(summaryView) ? 1 : 0; onHeightChanged: paginate.restart() }
                            Repeater {
                                id: groupRep
                                model: root.groups
                                Flow {
                                    id: grp
                                    property bool isGroup: true
                                    width: opts.width
                                    spacing: opts.spacing
                                    onHeightChanged: paginate.restart()
                                    Repeater {
                                        model: modelData.options
                                        onItemAdded: paginate.restart()
                                        OptionView {
                                            id: ovd
                                            opt: modelData
                                            property bool pageable: true
                                            property string tab: modelData.tab || ""
                                            readonly property real py: y + grp.y
                                            moves: movesView.steps.length
                                            compact: card.compact
                                            maxHeight: body.height
                                            readonly property bool half: modelData.span === "half" && opts.width >= 760 || (modelData.layout === "chips" || modelData.type === "toggle") && !modelData.opt_in && !modelData.text
                                                                         && (modelData.type === "toggle" || (modelData.choices && modelData.choices.length <= 4
                                                                             && modelData.choices.every(function (c) { return String(c.label || c.value).length <= 11; })))
                                                                         && opts.width >= 480
                                            readonly property bool third: half && modelData.span !== "half" && opts.width >= 1000
                                            avail: third ? (opts.width - 2 * opts.spacing) / 3 : (half ? (opts.width - opts.spacing) / 2
                                                   : ((modelData.layout === "chips" || modelData.text) && opts.width >= 1000 ? (opts.width - opts.spacing) / 2 : opts.width))
                                            busy: Engine.busy
                                            siblings: {
                                                var m = {};
                                                if (root.ch) root.ch.options.forEach(function (o) { m[o.id] = o.current; });
                                                return m;
                                            }
                                            readonly property bool onPage: root.onPg(ovd)
                                            opacity: shown && onPage ? 1 : 0
                                            enabled: onPage && shown
                                            property bool shown: false
                                            Behavior on opacity { enabled: !root.firstPaint; NumberAnimation { duration: Theme.fade } }
                                            Component.onCompleted: {
                                                // Bright controls on the first frame, including
                                                // the handoff from the delayed engine screen.
                                                if (root.firstPaint) shown = true;
                                                else showTimer.start();
                                            }
                                            Timer { id: showTimer; interval: 120 + index * Theme.stagger; onTriggered: ovd.shown = true }
                                            onActiveFocusChanged: if (activeFocus && !onPage) root.pageOf(ovd)
                                            onHeightChanged: paginate.restart()
                                            onVisibleChanged: paginate.restart()
                                            onPick: v => root.pick(modelData.id, v)
                                            onTryIt: v => root.tryIt(modelData.id, v)
                                            onPreviewed: v => Engine.call("preview", { chapter: root.cur, option: modelData.id, value: v }, function () {})
                                            onAction: root.action(modelData.id)
                                        }
                                    }
                                }
                            }
                            Flow {
                                id: inlineOpts
                                width: opts.width
                                spacing: 34
                                property bool pageable: true
                                property string tab: ""
                                readonly property real py: y
                                opacity: root.onPg(inlineOpts) ? 1 : 0
                                visible: !!root.ch && root.ch.options.some(function (o) { return o.inline; })
                                Repeater {
                                    model: root.ch ? root.ch.options.filter(function (o) { return o.inline; }) : []
                                    OptionView {
                                        opt: modelData
                                        avail: 250
                                        onPick: v => root.pick(modelData.id, v)
                                    }
                                }
                            }
                        }
                    }
                    Apps {
                        id: appsView
                        visible: !card.docked && root.stage === "apps"
                        anchors.top: head.bottom
                        anchors.bottom: foot.top
                        anchors.bottomMargin: 12
                        width: parent.width
                        onChanged: root.railExtra = "installing in the background"
                        onSaid: (t, bad) => root.say(t, bad)
                        onOpened: root.aside = true
                    }
                    Moves {
                        id: movesView
                        visible: root.stage === "moves"
                        anchors.top: card.docked ? parent.top : head.bottom
                        anchors.bottom: card.docked ? parent.bottom : foot.top
                        anchors.bottomMargin: card.docked ? 0 : 6
                        width: parent.width
                        touchpad: !info.rig || info.rig.touchpad
                        done: (info.moves || {})
                        onVisibleChanged: if (visible) start()
                        onStepDone: (id, how) => { Engine.call("move", { step: id, status: how }, function () {}); if (how === "done" && lilbro.visible) lilbro.cheer() }
                        onWantSample: on => root.sampleWant = on ? "moves" : ""
                        onFinished: if (lilbro.visible) lilbro.cheer()
                        onContinueTour: root.next()
                    }

                    // docked for a chapter's demo (a lock screen preview): one line, and the way back
                    Row {
                        id: demoBar
                        visible: card.docked && !card.strip
                        anchors.fill: parent
                        spacing: 14
                        Text { anchors.verticalCenter: parent.verticalCenter; text: G.g("player-play"); font.family: Theme.fontGlyph; font.pixelSize: 22; color: Theme.accent }
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 22 - 14 * 2 - demoButtons.width
                            spacing: 1
                            Text { Accessible.role: Accessible.Heading; Accessible.name: root.ch ? root.ch.title : ""; width: parent.width; elide: Text.ElideRight; text: root.ch ? root.ch.title.toUpperCase() : ""
                                   font.family: Theme.fontHud; font.pixelSize: 11 * Theme.ts; font.letterSpacing: 2.2; color: Theme.accent }
                            Text { Accessible.role: Accessible.StaticText; Accessible.name: text; width: parent.width; elide: Text.ElideRight; color: Theme.fg; font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts
                                   text: root.aside ? "Come back here when you're done." : root.ch && root.ch.demo_note ? root.ch.demo_note : "trying it — nothing is locked or changed. Esc or close preview when you're done." }
                        }
                        Row {
                            id: demoButtons
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            NeonButton { text: root.aside ? "back to Welcome" : "close preview"; glyph: G.g(root.aside ? "left" : "close"); primary: true
                                         onClicked: root.aside ? root.aside = false : root.closeDemo() }
                        }
                    }

                    // ------------------------------------------------ footer
                    Item {
                        id: foot
                        objectName: "occ:foot"
                        visible: !card.docked && !card.strip
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: visible ? 44 : 0
                        Row {
                            id: footLeft
                            spacing: 8
                            anchors.verticalCenter: parent.verticalCenter
                            CheckBox {
                                visible: root.cur === "hello" || root.cur === "done"
                                text: "don't show this again"
                                note: card.compact ? "" : "bro welcome opens it any time"
                                checked: root.info.state ? root.info.state.dont_show_again !== false : true
                                onToggled: c => Engine.call("local", { key: "dont_show_again", value: c }, function () { root.refreshState(); })
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            NeonButton { visible: !root.isFirst; text: "back"; glyph: G.g("left"); quiet: true; onClicked: root.back() }
                            NeonButton { visible: root.cur !== "hello" && root.cur !== "done"; text: "skip"; quiet: true; onClicked: root.skip() }
                            NeonButton { visible: !!root.ch && root.ch.changed; text: card.compact && !card.wide ? "put it back" : "put this chapter back"; glyph: G.g("undo"); quiet: true; onClicked: root.undoChapter() }
                        }
                        Row {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 10
                            NeonButton {
                                visible: root.cur === "done" && appsView.steamReady && !appsView.steam.signed_in
                                text: "sign in to Steam"; glyph: G.g("brand-steam")
                                enabled_: appsView.steam.prewarm !== "needs-network" && !appsView.signingIn
                                onClicked: appsView.signIn()
                            }
                            NeonButton {
                                visible: root.stage === "apps"
                                text: "use BrOS picks"; glyph: G.g("star"); quiet: true
                                onClicked: appsView.picksOnly()
                            }
                            NeonButton {
                                visible: root.stage === "apps"
                                property var tot: appsView.total()
                                text: tot.n === 0 && appsView.queued ? "on their way" : "install " + tot.n + (tot.n === 1 ? " app" : " apps") + (tot.mb ? " · " + appsView.fmt(tot.mb) : "")
                                enabled_: tot.n > 0
                                onClicked: appsView.install()
                            }
                            Repeater {
                                model: root.cur === "hello" && root.ch ? root.ch.tours || [] : []
                                NeonButton {
                                    text: modelData === "house" ? "BrOS tour" : "Linux tutorial"
                                    quiet: true
                                    onClicked: root.openTour(modelData)
                                }
                            }
                            // a chapter's own "try it" (Bouncer: the lock screen in a window, nothing locks)
                            Repeater {
                                model: root.ch ? root.ch.options.filter(function (o) { return o.footer; }) : []
                                NeonButton {
                                    text: modelData.label
                                    glyph: G.g("player-play")
                                    enabled_: modelData.available
                                    onClicked: root.action(modelData.id)
                                }
                            }
                            NeonButton {
                                primary: true
                                text: root.cur === "hello" ? "let's go" : (root.cur === "done" ? "welcome home" : "next")
                                glyph: G.g("right")
                                onClicked: root.next()
                            }
                        }
                    }
                }
            }

            // a toast while the card is a strip or docked (no speech line there): a pill just above it
            Rectangle {
                objectName: "occ:toast"
                visible: root.toast !== "" && (card.strip && (card.docked || card.compact))
                x: card.x + (card.width - width) / 2
                y: card.y - height - 8
                width: Math.min(card.width, stripToast.implicitWidth + 28); height: 30
                color: Theme.alpha(Theme.bg, 0.94)
                border.color: Theme.alpha(root.toastBad ? Theme.bad : Theme.good, 0.7)
                Text {
                    Accessible.role: Accessible.StaticText; Accessible.name: text
                    id: stripToast
                    anchors.verticalCenter: parent.verticalCenter
                    x: 14; width: parent.width - 28
                    text: root.toast
                    elide: Text.ElideRight
                    color: root.toastBad ? Theme.bad : Theme.good
                    font.family: Theme.fontUi; font.pixelSize: 13
                }
            }

            GemRail {
                id: rail
                objectName: "occ:rail"
                visible: root.stage !== "ring" && !root.closing && !card.docked
                Chip {
                    id: tourMenu
                    anchors.right: parent.left
                    anchors.rightMargin: 16
                    anchors.verticalCenter: parent.verticalCenter
                    small: true
                    text: ({ quick: "Quick", full: "Full" })[(root.info.state || {}).route] || "Tour"
                    glyph: G.g("route")
                    onClicked: pause.visible = true
                }
                chapters: root.chapterList
                status: root.statusMap
                current: root.cur
                extra: [root.railExtra, appsView.steamChip].filter(function (v) { return v.length; }).join("  ·  ")
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: card.compact ? 16 : 30
                onJump: id => root.go(id)
            }

            // the final beat: the ring in the middle and "welcome home, bro."
            Item {
                anchors.fill: parent
                visible: root.closing
                Ring { id: finalRing; size: 260; anchors.centerIn: parent; anchors.verticalCenterOffset: -40 }
                Text {
                    Accessible.role: Accessible.StaticText; Accessible.name: text; onVisibleChanged: if (visible) Accessible.announce(text)
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: finalRing.y + finalRing.height + 30
                    text: Theme.guide === "lilbro" ? "welcome home, bro." : "You're all set."
                    font.family: Theme.fontUi; font.pixelSize: 46; font.weight: Font.Black; color: Theme.hot
                    layer.enabled: true
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.8; shadowOpacity: 0.8
                                                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 32; autoPaddingEnabled: true }
                }
            }

            // pause card (Esc)
            Rectangle {
                id: pause
                visible: false
                // taking five puts away whatever the tour has open (a move's window, a preview); the step stays
                onVisibleChanged: if (visible) { movesView.pauseAll(); if (root.demoOpen) root.closeDemo() }
                anchors.fill: parent
                color: Theme.alpha(Theme.bg, 0.55)
                MouseArea { anchors.fill: parent }
                GlassCard {
                    width: 540; height: 360
                    anchors.centerIn: parent
                    Column {
                        anchors.fill: parent; anchors.margins: 30; spacing: 14
                        Text { Accessible.role: Accessible.Heading; Accessible.name: text; onVisibleChanged: if (visible) Accessible.announce(text); text: "Take five."; font.family: Theme.fontUi; font.pixelSize: 34; font.weight: Font.Black; color: Theme.hot }
                        Text { Accessible.role: Accessible.StaticText; Accessible.name: text; width: parent.width; wrapMode: Text.WordWrap; text: "Quit any time — bro welcome picks up right here."; color: Theme.muted; font.family: Theme.fontUi; font.pixelSize: 15 }
                        Row {
                            spacing: 10
                            Repeater {
                                model: ["quick", "full"]
                                Chip {
                                    text: index ? "Full" : "Quick"
                                    selected: (root.info.state || {}).route === modelData
                                    onClicked: { root.switchTour(modelData); pause.visible = false }
                                }
                            }
                        }
                        CheckBox {
                            text: "don't show this again at login"
                            checked: root.info.state ? root.info.state.dont_show_again !== false : true
                            onToggled: c => Engine.call("local", { key: "dont_show_again", value: c }, function () { root.refreshState(); })
                        }
                        Row {
                            spacing: 8
                            NeonButton { text: "resume"; primary: true; onClicked: pause.visible = false }
                            NeonButton { text: "put everything back"; quiet: true; onClicked: { pause.visible = false; Engine.call("undo_all", {}, function (r) { root.say(r.ok ? "everything's back how it was" : r.error, !r.ok); root.refresh(); }) } }
                            NeonButton { text: "quit"; quiet: true; onClicked: root.quit() }
                        }
                    }
                }
            }
        }
    }

    // the chapter entrance: content slides in on the spring, the house scanlines run over the lit edge
    ParallelAnimation {
        id: enter
        SequentialAnimation {
            PropertyAction { target: content; property: "opacity"; value: 0 }
            PropertyAction { target: slide; property: "x"; value: Theme.calm ? 0 : 26 }
            ParallelAnimation {
                NumberAnimation { target: content; property: "opacity"; to: 1; duration: Theme.fade }
                SpringAnimation { target: slide; property: "x"; to: 0; spring: Theme.spring; damping: Theme.damping; epsilon: 0.1 }
            }
        }
        SequentialAnimation {
            PropertyAction { target: root; property: "scan"; value: Theme.calm ? 0 : 1 }
            NumberAnimation { target: root; property: "scan"; to: 0; duration: 750; easing.type: Easing.InQuad }
        }
        ScriptAction { script: { if (root.stage === "ring" && root.cur === "hello") heroRing.ignite(); if (root.stage === "samples") sampleBeam.replay(); if (root.stage === "bar") barBeam.replay(); } }
    }

    // ---------------------------------------------------------------- sample windows (real toplevels)
    SampleWindow { id: sampleA; tag: "a"; visible: !root.closing && root.stage === "samples" && !reopen.running }
    SampleWindow { id: sampleB; tag: "b"; visible: !root.closing && root.stage === "samples" && !reopenB.running }
    SampleWindow { tag: "lesson"; visible: !root.closing && root.stage === "moves" && root.sampleWant === "moves" }

    // ---------------------------------------------------------------- a deck ride / Send change while open (hooks/deck, hooks/send)
    FileView {
        path: Quickshell.env("WELCOME_STATE") + "/nudge"
        watchChanges: true
        printErrors: false
        onFileChanged: root.refreshState(function () { root.refresh(); })
    }

    // ---------------------------------------------------------------- a jump request from `bro welcome --chapter X`
    FileView {
        path: Quickshell.env("WELCOME_STATE") + "/request.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            const r = JSON.parse(text())
            if (r.route) root.switchTour(r.route)
            if (r.chapter && r.chapter !== root.cur) root.go(r.chapter)
            if (r.chapter) root.aside = false
        }
    }

    // ---------------------------------------------------------------- test / automation handle (qs ipc call welcome …)
    IpcHandler {
        target: "welcome"
        function go(id: string): void { root.go(id) }
        function next(): void { root.next() }
        function back(): void { root.back() }
        function skip(): void { root.skip() }
        function pick(option: string, json: string): void { root.pick(option, JSON.parse(json)) }
        function tryit(option: string, json: string): void { root.tryIt(option, JSON.parse(json)) }
        function undo(): void { root.undoChapter() }
        function guide(g: string): void { root.cur === "hello" ? root.pick("guide", g) : Engine.call("local", { key: "guide", value: g }, function () { root.refreshState(function () { root.refresh(); }); }); Theme.guide = g }
        function moveDone(id: string): void { movesView.complete("done") }
        function apps(which: string): void { if (which === "mike") appsView.picksOnly(); else if (which === "install") appsView.install() }
        function cheer(): void { lilbro.cheer() }
        function dontShow(on: bool): void { Engine.call("local", { key: "dont_show_again", value: on }, function () { root.refreshState(); }) }
        function steamSignIn(): void { appsView.signIn() }
        function pause(on: bool): void { pause.visible = on }
        function where(): string { return JSON.stringify({ chapter: root.cur, stage: root.stage, busy: Engine.busy, toast: root.toast,
                                                           move: movesView.visible ? movesView.step.id : "", phase: movesView.phase, docked: card.docked, page: root.page, pages: root.pages.length,
                                                           dontShow: root.info.state ? root.info.state.dont_show_again : null,
                                                           steam: appsView.steam, steamChip: appsView.steamChip,
                                                           current: root.ch ? root.ch.options.map(function (o) { return [o.id, o.current]; }) : [] }) }
        function quit(): void { root.quit() }
        function crash(): void { Qt.exit(9) }
        function measure(): string { return JSON.stringify(root.measure()) }
        function page(n: int): void { root.page = Math.max(0, Math.min(n, root.pages.length - 1)) }
        function say(t: string): void { root.say(t, false) }
        function moveNext(): void { movesView.finishStep() }
        function moveSkip(): void { movesView.complete("skipped") }
        function moves(): string { return JSON.stringify({ step: movesView.step.id, phase: movesView.phase, owned: movesView.owned, shelf: movesView.shelfOpen,
                                                           docked: movesView.docked, surface: movesView.surface, left: movesView.secsLeft }) }
        function action(option: string): void { root.action(option) }
        function demo(): bool { return root.demoOpen }
    }
}
