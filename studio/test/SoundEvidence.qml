import QtQuick
import QtTest
import Quickshell

Item {
    id: audit
    required property var app
    required property var win
    required property var grid
    required property var scroll
    required property var frame
    property var work: []
    property int index: Number(Quickshell.env("STUDIO_SOUND_OFFSET") || 0)
    readonly property var completed: JSON.parse(Quickshell.env("STUDIO_SOUND_COMPLETED") || "[]")
    property int total: 0
    readonly property bool fallback: Quickshell.env("STUDIO_SOUND_MODE") === "--sound-fallbacks"
    readonly property var cases: ({"pack": ["studio-sample"], "welcome_chime": ["pack", "strings"],
        "sound-login": ["pack", "custom"], "sound-lock": ["pack", "studio-sample"]})
    function findText(item, text) {
        if (item.text === text) return item;
        for (const child of item.children) {
            const found = findText(child, text);
            if (found) return found;
        }
        return null;
    }
    property var subject
    property var tile
    property double start: 0
    property int readyMs: -1
    property string firstSource: ""
    readonly property string dir: Quickshell.env("STUDIO_EVIDENCE_DIR")
    TestEvent { id: pointer }
    function fail(message) {
        console.error("SOUND_FAIL", index, message);
        Qt.quit();
    }
    function selectNext() {
        if (index === total) {
            console.log("SOUND_DONE", index, win.width, win.height);
            Qt.quit();
            return;
        }
        subject = work[index - completed.length];
        app.choose(app.page, subject.option);
        position.restart();
    }
    Timer {
        running: true; repeat: true; interval: 100
        onTriggered: {
            if (app.page.id !== "boombox") return;
            const opts = app.options(app.page).filter(o => o.choices_from);
            if (!opts.length || opts.some(o => !o.providerDone)) return;
            if (opts.some(o => !o.choices?.length)) return audit.fail("empty provider");
            const rows = [];
            for (const option of opts)
                for (const choice of option.choices)
                    if (!audit.fallback || audit.cases[option.key]?.includes(choice.value)) rows.push({option, choice});
            audit.total = rows.length;
            const done = new Set(audit.completed.map(s => JSON.stringify(s)));
            audit.work = rows.filter(s => !done.has(JSON.stringify([s.option.key, s.choice.value])));
            if (audit.work.length + audit.completed.length !== audit.total) return audit.fail("provider inventory changed");
            stop();
            audit.selectNext();
        }
    }
    Timer {
        id: position; interval: 65
        onTriggered: {
            const i = grid.model.findIndex(c => c.value === audit.subject.choice.value);
            grid.positionViewAtIndex(i, GridView.Contain);
            grid.forceLayout();
            audit.tile = grid.itemAtIndex(i);
            if (!audit.tile) return audit.fail("tile missing");
            const bottom = audit.tile.mapToItem(scroll.contentItem, 0, audit.tile.height).y;
            scroll.contentY = Math.max(0, bottom + 3 - scroll.height);
            pointer.mouseMove(scroll, 1, 1, -1, Qt.NoButton, Qt.NoModifier);
            audit.start = Date.now();
            pointer.mouseMove(audit.tile, audit.tile.width/2, audit.tile.height/2, -1, Qt.NoButton, Qt.NoModifier);
            audit.readyMs = -1;
            audit.firstSource = "";
            sample.start();
        }
    }
    Timer {
        id: sample; interval: 10; repeat: true
        onTriggered: {
            const key = audit.subject.option.key, value = audit.subject.choice.value;
            if (!audit.tile.hovered || app.page.id !== "boombox" || app.option.key !== key
                || app.shown.value !== value) return audit.fail("hover subject changed");
            const image = frame.auditImage;
            const elapsed = Date.now() - audit.start;
            const ready = image.visible && image.opacity > .99 && image.status === Image.Ready
                && image.subject === app.mediaKey && image.source.toString() === app.still && !!app.still;
            if (ready && audit.readyMs < 0) {
                audit.readyMs = elapsed;
                audit.firstSource = app.still;
            }
            if (audit.readyMs >= 0 && (!ready || audit.firstSource !== app.still))
                return audit.fail("decoded front layer changed during hold");
            if (audit.readyMs >= 0 && Quickshell.env("STUDIO_SOUND_MODE") === "--sound-latency") {
                console.log("SOUND_LATENCY", JSON.stringify([key, value, audit.readyMs]));
                stop(); audit.index++; audit.selectNext(); return;
            }
            if (elapsed < 3000) return;
            let caption = "", textRect = [];
            const play = audit.findText(frame, "▶  Play");
            if (audit.fallback && value === "pack" && ["welcome_chime","sound-login"].includes(key)) {
                caption = "The current pack has no " + (key === "welcome_chime" ? "welcome" : "login") + " sound.";
                const label = audit.findText(frame, caption);
                if (!ready || !app.still || frame.waveform || !label?.visible || !play || play.visible || frame.audition)
                    return audit.fail("incorrect silent stage");
                const pt = label.mapToItem(win.contentItem, 0, 0);
                textRect = [pt.x, pt.y, label.width, label.height];
            } else if (!ready || (audit.fallback && !play?.visible))
                return audit.fail("no decoded front layer or Play control");
            const top = image.mapToItem(win.contentItem, 0, 0);
            const clip = scroll.mapToItem(win.contentItem, 0, 0);
            const duration = app.shown.waveform?.duration_ms ?? app.soundPreview.duration_ms ?? 0;
            const row = {key, value, source: caption ? "" : decodeURIComponent(image.source.toString().slice(7)),
                caption, textRect, play: !!play?.visible,
                duration, ready: audit.readyMs, held: elapsed, window: [win.width, win.height],
                rect: [top.x, top.y, image.width, image.height], clip: [clip.y, clip.y + scroll.height]};
            stop();
            if (!win.contentItem.grabToImage(grab => {
                if (!grab.saveToFile(audit.dir + "/" + audit.index + ".png"))
                    return audit.fail("window capture failed");
                console.log("SOUND_FRAME", JSON.stringify(row));
                audit.index++;
                audit.selectNext();
            })) audit.fail("window grab failed");
        }
    }
}
