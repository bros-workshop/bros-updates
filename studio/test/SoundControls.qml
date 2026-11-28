import QtQuick
import QtQuick.Controls
import QtTest
import Quickshell

Item {
    id: t
    required property var app
    required property var win
    required property var frame
    required property var editor
    required property var rail
    property var work: []
    property int index: 0
    property int phase: 0
    property double started: 0
    readonly property bool packControls: Quickshell.env("STUDIO_SOUND_MODE") === "--sound-pack-controls"
    readonly property var row: work[index] || {}
    readonly property string directory: Quickshell.env("STUDIO_EVIDENCE_DIR")
    TestEvent { id: events }
    function find(item, predicate) {
        if (!item) return null;
        if (predicate(item)) return item;
        for (const child of item.children) {
            const found = find(child, predicate);
            if (found) return found;
        }
        return null;
    }
    function click(item) {
        return item && events.mouseClick(item, item.width/2, item.height/2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function fail(msg) {
        console.error("CONTROL_FAIL", index, JSON.stringify(row), msg);
        Qt.quit();
    }
    function response(args, result) {
        if (args[0] !== "audition") return;
        if (!result.ok || args[2] !== row.key) return fail("audition: " + result.error);
        console.log("CONTROL_AUDITION", JSON.stringify([row.key,row.value]));
        index++; next.restart();
    }
    function openRow() {
        if (index === work.length) {
            console.log("SOUND_DONE", index, win.width, win.height);
            Qt.quit();
            return;
        }
        if (row.kind === "volume" && app.option.key === "volume") { phase=1; started=Date.now(); return; }
        const i = rail.model.findIndex(r => r.o.key === row.key);
        rail.positionViewAtIndex(i, ListView.Center);
        rail.forceLayout();
        if (!click(rail.itemAtIndex(i))) return fail("row click");
        phase = 1; started = Date.now();
    }
    Timer {
        interval: 50; repeat: true; running: true
        onTriggered: {
            if (app.page.id !== "boombox") return;
            if (!t.work.length) {
                if (app.providerJobs || app.providers.length || !rail.count) return;
                const rows = [];
                for (const opt of app.options(app.page)) {
                    if (t.packControls) {
                        if (opt.key === "enabled") for (const value of [true,false]) rows.push({key:opt.key,value,kind:"event"});
                        if (opt.key === "import-directory") for (const value of ["","folder","missing"]) rows.push({key:opt.key,value,kind:"custom"});
                        continue;
                    }
                    if (opt.sound_control === "event")
                        for (const value of [true, false]) rows.push({key:opt.key,value,kind:"event"});
                    if (opt.sound_control === "custom")
                        for (const value of ["", "file"]) rows.push({key:opt.key,value,kind:"custom"});
                    if (opt.sound_control === "volume")
                        for (const value of [20, 0, 25, 50, 100]) rows.push({key:opt.key,value,kind:"volume"});
                }
                if (!t.packControls) rows.push({key:"custom-login",value:"missing",kind:"custom"}, {key:"custom-login",value:"invalid",kind:"custom"});
                t.work = Quickshell.env("STUDIO_SOUND_MODE") === "--sound-drafts"
                    ? rows.filter(r => r.kind === "volume" || r.kind === "custom" && r.value === "file")
                    : rows;
                t.openRow(); return;
            }
            if (Date.now()-t.started > 20000) return t.fail("timed out: " + frame.caption + " level " + app.soundLevel + " phase " + t.phase + " current " + app.option.current);
            if (t.phase === 1 && app.option.key !== t.row.key) {
                const i = rail.model.findIndex(r => r.o.key === t.row.key);
                rail.positionViewAtIndex(i, ListView.Center); rail.forceLayout();
                t.click(rail.itemAtIndex(i)); return;
            }
            if (t.phase === 4 || app.option.key !== t.row.key || !editor.item) return;
            const kind = t.row.kind, v = t.row.value;
            if (t.phase === 1) {
                if (kind === "event" && app.option.current !== v) {
                    const toggle = t.find(editor.item, x => x instanceof Button && x.text === (v ? "Off" : "On"));
                    if (!t.click(toggle)) return t.fail("toggle click");
                } else if (kind === "custom") {
                    const input = t.find(editor.item, x => x instanceof TextField);
                    const path = v === "file" ? app.rootPath + "/boombox/packs/glass/" + t.row.key.slice(7) + ".wav"
                        : v === "folder" ? t.directory + "/pack" : v === "missing" ? t.directory + "/missing.wav" : v === "invalid" ? app.rootPath + "/boombox/customize/off.png" : "";
                    input.text = path;
                } else if (kind === "volume" && app.soundLevel !== v) {
                    const slider = t.find(editor.item, x => x instanceof Slider);
                    // Drive the real handle and keep the draft unsaved for the capture.
                    if (!slider.pressed) events.mousePress(slider,slider.handle.x+slider.handle.width/2,slider.height/2,Qt.LeftButton,Qt.NoModifier,-1);
                    const x = slider.leftPadding + slider.handle.width/2 + (slider.availableWidth-slider.handle.width)*v/100;
                    events.mouseMove(slider,x,slider.height/2,-1,Qt.LeftButton,Qt.NoModifier);
                    events.mouseRelease(slider,x,slider.height/2,Qt.LeftButton,Qt.NoModifier,-1);
                }
                t.phase = 2; return;
            }
            if (kind === "event" && app.option.current !== v || kind === "volume" && app.soundLevel !== v) return;
            if (kind === "volume" && app.option.current !== 20) return t.fail("draft changed saved volume");
            const silent = kind === "event" && !v || kind === "volume" && v === 0 || kind === "custom" && !["file","folder"].includes(v);
            const image = frame.auditImage;
            const play = t.find(frame, x => x.text === "▶  Play");
            const caption = silent ? frame.caption : "";
            const text = silent && t.find(frame, x => x.visible && x.text === caption);
            if (silent && kind !== "volume" && !app.soundPreview.silent_reason) return;
            if (!frame.visible || (silent ? !text || !app.still || !caption || frame.waveform || image.status !== Image.Ready || image.source.toString() !== app.still : image.status !== Image.Ready ||
                !image.visible || image.opacity < .99 || image.source.toString() !== app.still || !app.soundPreview.image)) return;
            if (Date.now()-t.started < 600) return;
            if (kind === "volume" && v > 0 && !play?.visible) return t.fail("missing draft Play: " + JSON.stringify([app.option, app.soundPreview, app.controlPlay]));
            const base = image.parent.mapToItem(win.contentItem, 0, 0);
            const pos = text ? text.mapToItem(win.contentItem,0,0) : null;
            const record = {key:t.row.key,value:v,kind,window:[win.width,win.height],duration:app.soundPreview.duration_ms || 0,
                play:!!play?.visible,caption,source:silent ? "" : decodeURIComponent(app.still.slice(7)),
                rect:[base.x, base.y, image.width,image.height],textRect:text ? [pos.x,pos.y,text.width,text.height] : [],elapsed:Date.now()-t.started};
            t.phase=4;
            win.contentItem.grabToImage(grab => {
                if (!grab.saveToFile(t.directory + "/" + t.index + ".png")) return t.fail("window capture");
                console.log("CONTROL_STAGE",JSON.stringify(record));
                if (record.play) {
                    if (!t.click(play)) return t.fail("Play click");
                } else {
                    t.index++;
                    next.restart();
                }
            });
        }
    }
    Timer { id: next; interval: 500; onTriggered: if (Object.values(app.pending).some(Boolean)) restart(); else t.openRow() }
}
