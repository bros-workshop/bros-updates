//@ pragma Env QSG_RENDER_LOOP = threaded
//@ pragma Env QT_FFMPEG_DECODING_HW_DEVICE_TYPES = vaapi
import QtQuick
import QtMultimedia
import Quickshell
import Quickshell.Io

// The live show's clip player: one window (title bro-showoff-clips, black when idle) on the show's stage that plays
// pre-rendered clips on the film clock. Film time 0 is the wall-clock instant FILM_T0 (epoch ms).
//
//   FILM_CLIPS     JSON playlist, sorted by "at":
//                  [{"file": "/abs.mp4", "at": s, "from": s (0), "seconds": s (to the end), "hold": false}, ...]
//   FILM_FRAMELOG  1: log every frame tick ("CLIPSF <film s> <ms since the last>") and every video frame handed
//                  over to the picture ("CLIPSP <film s> <entry> <n> <ms off its place in the cycle>")
//   FILM_LEAD_MS   how long a change made on a frame tick takes to reach this stage's output (3 refreshes less 4.7 ms,
//                  measured: showoff/film/clips_test.py); raise it to show every clip earlier
//   FILM_PHASE_MS  where in the refresh cycle a clip is set running, after the tick (0.65 of a refresh)
//   FILM_REFRESH   the stage's refresh rate, Hz (60; a faster one is also worked out from the frame ticks)
//   FILM_PLL       0: leave the playback rate alone (diagnosis)
//
// How a clip starts on its frame: the next entries are loaded early into spare slots and parked, decoded, on their
// first wanted frame. On the tick whose picture lands on screen at the entry's "at", its slot is put on top and, a
// set part of a refresh later, set running; from there Qt hands over one frame per refresh in the middle of the
// cycle, where a few ms of jitter cannot push it into the neighboring refresh. If those hand-overs creep toward
// the edge of the cycle (two clocks never quite agree, and a loaded compositor's clock slips), the playback rate is
// leaned on by up to 4% until they are back. Opening the player's window on the stage costs nothing between clips:
// it stops rendering unless a clip is playing or one is due within 2.5 s. Do not put the window away on a hidden
// workspace within 2 s of its next entry: it needs the stage's frame ticks to time the cue.
//
// The stage should give the window the whole monitor, bare: the float, full-monitor rule live.py gives the deck
// windows, matched on the title. Start the player at least 2 s ahead of its first cue (started late, it joins in).
//
// Console: "CLIPS <film s> start <file>" per cue (the film time its first frame is due on screen); diagnostics
// start with "CLIPSD".
ShellRoot {
    id: root
    settings.watchFiles: false                      // never reload in the middle of a show

    function num(name, fallback) {
        var v = parseFloat(Quickshell.env(name));
        return isNaN(v) ? fallback : v;
    }
    readonly property real t0: num("FILM_T0", 0)
    readonly property real fixedHz: num("FILM_REFRESH", 0)
    property real hz: fixedHz > 0 ? fixedHz : 60
    readonly property real tickMs: 1000 / hz                    // ms per refresh
    readonly property real lead: num("FILM_LEAD_MS", 3 * tickMs - 4.7)    // a change made on a tick is on screen this much later
    readonly property real phase: num("FILM_PHASE_MS", 0.65 * tickMs)   // how long after the tick a clip is set running
    readonly property bool lockPhase: Quickshell.env("FILM_PLL") !== "0"
    readonly property bool logFrames: Quickshell.env("FILM_FRAMELOG") === "1"
    readonly property string listPath: Quickshell.env("FILM_CLIPS") || ""

    property var list: []                           // entries, times in ms
    property int next: 0                            // the first entry not yet cued
    property int current: -1                        // the entry on screen, -1 when black
    property bool ended: true                       // the current entry has run out (held or gone)
    property var ticks: []                          // recent frame ticks, ms of film time
    property real grid: 0                           // where in the cycle they fall
    property real faster: 0                         // a refresh rate above 60 the ticks suggest
    property int fasterFor: 0                       // ... for this many ticks in a row
    property var releases: []                       // [{slot, entry, due}]
    property var drift: []                          // phase lock: recent hand-over errors, ms
    property real playTick: 0                       // the tick the current clip was set running on
    property var firing: null                       // the cue this tick has called: {slot, tick, entry, run, prev}
    property int priming: 0                         // the warm-up: 0 not yet, 1 loading, 2 running, 3 done

    FileView { id: listFile; path: root.listPath; blockLoading: true }

    function film() { return Date.now() - t0; }
    function fixed(ms) { return (ms / 1000).toFixed(3); }
    function note(text) { console.log("CLIPSD " + fixed(film()) + " " + text); }

    Component.onCompleted: {
        var raw = [];
        try { raw = JSON.parse(listFile.text()); } catch (e) { note("cannot read the playlist " + listPath + ": " + e); }
        if (!t0) note("FILM_T0 is not set: film time 0 is the epoch, nothing will be on time");
        var base = listPath.substring(0, listPath.lastIndexOf("/") + 1);
        list = raw.map(function (r) {
            var file = r.file.startsWith("/") ? r.file : base + r.file;
            return {
                file: file,
                url: "file://" + file.split("/").map(encodeURIComponent).join("/"),
                at: r.at * 1000,
                from: (r.from || 0) * 1000,
                length: r.seconds > 0 ? r.seconds * 1000 : 0,     // 0: to the end of the file
                hold: r.hold === true,
                cueAt: r.at * 1000,                               // moves only when the player joins late
                skipped: false
            };
        }).sort(function (a, b) { return a.at - b.at; });
        note("ready " + list.length + " entries, lead " + lead.toFixed(1) + " ms, phase " + phase.toFixed(1) + " ms");
        assign();
        if (list.length) {
            priming = 1;
            warm.load(-2, list[0].url, 0);
        }
    }

    // ---------------------------------------------------------------- slots
    function slotOf(i) {
        for (var s of [a, b, c]) if (s.entry === i) return s;
        return null;
    }

    // The film time an entry is over, given the slot that holds it (which knows the file's length).
    function endOf(e, s) {
        var inFile = s.fileFrames > 0 ? s.fileFrames * 1000 / s.fps - e.from : 0;
        var len = e.length > 0 ? (inFile > 0 ? Math.min(e.length, inFile) : e.length) : inFile;
        return len > 0 ? e.at + len : Infinity;
    }

    // Where entry i should start. On time: its "at", at its "from". Late: a little ahead of now, as far into the
    // file as the film has got by then. Null when its time is gone.
    function plan(i, margin) {
        var e = list[i], now = film(), step = 1000 / 60;
        if (i + 1 < list.length && list[i + 1].at <= now) return null;
        var late = e.at - lead >= now + margin ? 0 : Math.ceil((now + lead + 700 - e.at) / step);
        if (late <= 0) return { at: e.at, from: e.from };
        if (e.length > 0 && late * step >= e.length) {
            if (!e.hold) return null;                             // else only its last frame is left to hold
            return { at: now + lead + 700, from: e.from + e.length - step };
        }
        return { at: e.at + late * step, from: e.from + late * step };
    }

    function prepare(i, s) {
        var p = plan(i, 150);
        if (!p) {
            list[i].skipped = true;
            note("skip " + list[i].file + " (its time has passed)");
            return false;
        }
        list[i].cueAt = p.at;
        if (p.at !== list[i].at) note("joining " + list[i].file + " late, at " + fixed(p.at) + ", " + fixed(p.from) + " s in");
        s.load(i, list[i].url, p.from);
        note("load " + list[i].file + " from " + fixed(p.from));
        return true;
    }

    function assign() {
        while (next < list.length && list[next].skipped) next++;
        for (var s of [a, b, c]) {
            if (s.entry >= 0 || releases.some(r => r.slot === s)) continue;
            for (var i = next; i < list.length; i++) {
                if (list[i].skipped || slotOf(i)) continue;
                if (prepare(i, s)) break;
            }
        }
    }

    function release(s, after) {
        if (s && s.entry !== -1) releases.push({ slot: s, entry: s.entry, due: film() + after });
    }

    function sweep() {
        var now = film(), keep = [];
        for (var r of releases) {
            if (r.slot.entry !== r.entry) continue;
            if (now >= r.due) r.slot.unload(); else keep.push(r);
        }
        releases = keep;
    }

    // ---------------------------------------------------------------- the frame grid
    function wrap(d) { return d - tickMs * Math.round(d / tickMs); }

    // Ticks are never early, but late by anything up to half a refresh, in spells. So the grid is taken from the
    // early edge of the recent ones, which is where the stage's own refresh keeps them.
    function addTick(t) {
        if (ticks.length && t - ticks[ticks.length - 1] > 100) ticks = [];     // we slept, or were put away
        ticks.push(t);
        if (ticks.length > 60) ticks.shift();
        if (fixedHz <= 0 && hz === 60 && ticks.length >= 30) lookForFasterScreen();
        var x = 0, y = 0;
        for (var v of ticks) {
            var ang = 2 * Math.PI * v / tickMs;
            x += Math.cos(ang);
            y += Math.sin(ang);
        }
        var mean = Math.atan2(y, x) * tickMs / (2 * Math.PI);
        var dev = ticks.map(v => wrap(v - mean)).sort((p, q) => p - q);
        grid = mean + dev[Math.floor(dev.length / 5)];
    }

    // A busy stage delays ticks, which can look like a slower screen but never like a faster one: only a rate above
    // 60 that holds for a second and a half is believed. Anything else is what FILM_REFRESH is for.
    function lookForFasterScreen() {
        var span = [];
        for (var i = 1; i < ticks.length; i++) span.push(ticks[i] - ticks[i - 1]);
        span.sort((p, q) => p - q);
        var seen = 1000 / Math.max(1, span[Math.floor(span.length / 2)]);
        var match = 0;
        for (var r of [75, 90, 100, 120, 144, 165, 180, 240])
            if (Math.abs(r - seen) / r < 0.08 && (!match || Math.abs(r - seen) < Math.abs(match - seen))) match = r;
        fasterFor = match && match === faster ? fasterFor + 1 : 0;
        faster = match;
        if (fasterFor >= 90) {
            hz = match;
            note("the stage refreshes at " + hz + " Hz");
        }
    }

    // the grid point this tick belongs to (a tick is seldom early and often late)
    function snap(t) { return grid + tickMs * Math.floor((t - grid + 0.18 * tickMs) / tickMs); }

    // ---------------------------------------------------------------- warm-up
    // Before Qt has video running, a change on screen can come through a refresh sooner than it does afterwards,
    // which would show the very first cue's first picture early. So the first clip also runs, unseen under a black
    // sheet, from a second or two before that cue until just after it.
    function warmUp() {
        if (priming === 1 && warm.state_ === "ready") {
            var first = next < list.length ? list[next].cueAt - film() : Infinity;
            if (first < 2400) {
                priming = 2;
                warm.shown = true;
                warm.start();
            }
        } else if (priming === 2 && current >= 0) {
            priming = 3;
            release(warm, 300);
        }
        if (priming < 3 && warm.state_ === "broken") {
            priming = 3;
            warm.unload();
        }
    }

    // ---------------------------------------------------------------- cues
    function cue(i, s, g) {
        var e = list[i], prev = current >= 0 ? slotOf(current) : null;
        var end = endOf(e, s);
        var count = Math.max(1, Math.round((end - e.cueAt) * s.fps / 1000));    // frames this entry shows
        var cut = i + 1 < list.length && list[i + 1].at <= end + tickMs / 2;
        s.pauseAfter = (!cut && s.startFrame + count < s.fileFrames) ? count - 1 : 0;
        current = i;
        next = i + 1;
        ended = false;
        drift = [];
        s.rate = 1;
        playTick = g;
        firing = { slot: s, tick: g, entry: i, run: count, prev: prev };
        // Not here: Qt usually runs the tick just after the frame's scene sync, but on a cold start just before it,
        // and a change made here would then be on screen a refresh early. After the event, both look the same.
        Qt.callLater(fire);
    }

    function fire() {
        var f = firing;
        if (!f) return;
        firing = null;
        var s = f.slot, e = list[f.entry];
        if (s.entry !== f.entry) return;
        for (var other of [a, b, c]) other.shown = other === s;
        if (f.run > 1 && s.startFrame < s.fileFrames - 1) {
            // Ticks come just after the stage's own refresh: this wait sits in the idle part of the cycle.
            var go = t0 + f.tick + phase + s.startDelay;
            while (Date.now() < go) {}
            s.start();
        }
        console.log("CLIPS " + fixed(f.tick + lead) + " start " + e.file);
        note("cue " + f.entry + " wanted " + fixed(e.cueAt) + " frame " + s.startFrame + " run " + f.run + " set running "
             + (film() - f.tick).toFixed(0) + " ms after the tick");
        if (f.prev && f.prev !== s) release(f.prev, 200);
    }

    function finish(s) {
        var e = list[current];
        ended = true;
        note("end " + e.file + (e.hold ? ", holding its last frame" : ""));
        if (e.hold) return;     // its last frames may still be on their way: it stops by count, or runs out and stays
        var gone = current;
        Qt.callLater(() => { if (s.entry === gone) s.shown = false; });
        release(s, 200);
        current = -1;
    }

    function frame() {
        var t = film();
        addTick(t);
        var g = snap(t);
        if (priming < 3) warmUp();
        var cur = current >= 0 ? slotOf(current) : null;
        // a frozen-short entry whose hand-over count fell behind (a skipped frame) is stopped by the clock instead
        if (cur && cur.pauseAfter > 0 && cur.state_ === "playing" && g >= playTick + (cur.pauseAfter + 1) * 1000 / cur.fps - 1)
            cur.freeze();
        while (next < list.length && list[next].skipped) next++;
        if (next < list.length && ticks.length >= 20) {
            var s = slotOf(next), e = list[next];
            var due = e.cueAt - lead;
            if (s && s.state_ === "ready" && !e.hold && e.cueAt > endOf(e, s) - 500 / s.fps) {
                e.skipped = true;                       // joined past the end of its file
                s.unload();
            } else if (g > due + 2.5 * tickMs) {        // missed: load it again further along
                if (s && s.state_ !== "loading") { s.unload(); prepare(next, s); }
                else if (!s) assign();
            } else if (s && s.state_ === "ready" && g >= due - tickMs / 2) {
                cue(next, s, g);
                cur = s;
            }
        }
        if (cur && !ended) {
            var end = endOf(list[current], cur);
            var cutting = next < list.length && !list[next].skipped && list[next].at <= end + tickMs / 2;
            if (!cutting && g >= end - lead - tickMs / 2) finish(cur);
        }
        sweep();
        assign();
    }

    // Phase lock: where after the tick grid do the frames arrive, against where they should? Qt applies a change of
    // rate without a jump, so a few percent for a moment moves the hand-overs by a few ms and nothing else.
    function handedOver(s) {
        if (current < 0 || s.entry !== current || ticks.length < 20) return;
        if (logFrames) console.log("CLIPSP " + fixed(film()) + " " + current + " " + s.pushes + " " + wrap(film() - grid - phase).toFixed(1));
        if (!lockPhase || s.pushes < 3) return;
        drift.push(wrap(film() - grid - phase));
        if (drift.length < 8) return;
        var x = 0, y = 0;                                           // the ends of the cycle meet: average round it
        for (var d of drift) {
            x += Math.cos(2 * Math.PI * d / tickMs);
            y += Math.sin(2 * Math.PI * d / tickMs);
        }
        var mid = Math.atan2(y, x) * tickMs / (2 * Math.PI);
        var near = drift.map(d => wrap(d - mid)).sort((p, q) => p - q);
        var off = wrap(mid + (near[3] + near[4]) / 2);              // the median: a late delivery or two do not count
        drift = [];
        var rate = Math.abs(off) <= 0.12 * tickMs ? 1 : 1 + Math.max(-0.035, Math.min(0.035, off / 280));
        if (rate !== 1 && s.rate === 1) note("phase " + off.toFixed(1) + " ms off, leaning on the rate");
        if (Math.abs(rate - s.rate) > 0.002 || (rate === 1 && s.rate !== 1)) s.rate = rate;
    }

    function failed(s, why) {
        var i = s.entry;
        if (i < 0) return;
        note("cannot play " + list[i].file + ": " + why);
        list[i].skipped = true;
        if (current === i) current = -1;
        s.unload();
    }

    // Frame ticks (and so rendering) only while a clip runs or a cue is near; otherwise the player sleeps.
    property bool awake: true
    Timer {
        interval: 50; repeat: true; running: true
        onTriggered: {
            var cur = root.current >= 0 ? root.slotOf(root.current) : null;
            root.awake = (cur !== null && (!root.ended || cur.state_ === "playing")) || root.releases.length > 0
                || (root.next < root.list.length && root.list[root.next].cueAt - root.film() < 2500);
            if (!root.awake) { root.sweep(); root.assign(); }
        }
    }

    FloatingWindow {
        title: "bro-showoff-clips"
        color: "black"
        implicitWidth: 1920
        implicitHeight: 1080

        FrameAnimation {
            running: root.awake
            property real last: 0
            onTriggered: {
                var w = Date.now();
                if (root.logFrames) console.log("CLIPSF " + ((w - root.t0) / 1000).toFixed(4) + " " + (w - last));
                last = w;
                root.frame();
            }
        }

        ClipSlot { id: warm; anchors.fill: parent; loops: MediaPlayer.Infinite }      // the warm-up's own, and
        Rectangle { anchors.fill: parent; color: "black" }                              // the sheet that hides it
        ClipSlot { id: a; anchors.fill: parent; onPushed: root.handedOver(a); onBroke: why => root.failed(a, why) }
        ClipSlot { id: b; anchors.fill: parent; onPushed: root.handedOver(b); onBroke: why => root.failed(b, why) }
        ClipSlot { id: c; anchors.fill: parent; onPushed: root.handedOver(c); onBroke: why => root.failed(c, why) }
    }
}
