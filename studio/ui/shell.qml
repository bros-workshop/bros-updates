import QtQuick
import "Nav.js" as Nav
import "Glyphs.js" as G
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

ShellRoot {
    id: app
    property string rootPath: Quickshell.env("HYPRBRO_ROOT")
    property var ridingDeck: ({})
    property var pages: []
    property var page: ({})
    property var option: ({})
    property var choice: ({})
    property var palette: ({})
    property string face: "Inter"
    property bool calm: true
    property color base: palette.bg || "#0b1018"
    property color panel: palette.surface || "#171e29"
    property color ink: palette.fg || "#eef3ff"
    property color dim: palette.muted || "#acb8c9"
    property color accent: palette.accent || "#45ded7"
    property var errors: ({})
    property var pending: ({})
    property var loadingChoices: ({})
    property var providers: []
    property int providerJobs: 0
    readonly property var featuredProviders: ["longboard.name", "wallpapers.wallpaper.deck", "boombox.pack", "fit.look"]
    property int generation: 0
    property int revision: 0
    property string status: ""
    property var spin: null
    property var spinJob: null
    property var history: ({})
    property bool closing: false
    property bool home: !Quickshell.env("STUDIO_PAGE")
    readonly property bool showroom: home && !search.text
    property var collapsed: ({})
    property bool choiceDraft: false
    property var hoverChoice: null
    property var renderImage: ""
    property var soundPreview: ({})
    property bool playingSound: false
    readonly property var shown: hoverChoice || choice
    property int mediaGeneration: 0
    property var mediaJob: null
    readonly property bool soundVolume: option.sound_control === "volume"
    readonly property real soundLevel: soundVolume ? Number(rangeLoader.item?.candidate ?? option.current ?? 0) : 100
    readonly property var soundValue: ["custom", "import-directory"].includes(option.sound_control) ? rangeLoader.item?.candidateText ?? option.current ?? ""
        : ["event", "enabled"].includes(option.sound_control) ? !!option.current : shown.value ?? null
    readonly property bool controlPlay: !!soundPreview.image && soundPreview.playable && (!soundVolume || soundLevel > 0 && (option.draft_audition || soundLevel === option.current))
    readonly property string mediaKey: JSON.stringify([page.id, option.key, (shown.value === undefined ? option.current : shown.value), showroom, generation, soundValue])
    readonly property var lockStates: ["idle", "playing", "alerts", "password", "wrong"]
    property int displayedState: 0
    property double inspectedAt: 0
    property var nextPoseJob: null
    property string nextPoseImage: ""
    property bool poseDue: false
    property bool carouselReady: false
    readonly property bool carouselActive: carouselReady && win.active && !spin && !calm && !showroom
    onCarouselActiveChanged: {
        if (carouselActive) schedulePose();
        else lockCycle.stop();
    }
    function schedulePose() {
        if (!carouselActive) return;
        poseDue = false;
        lockCycle.interval = displayedState === 0 && !completedLap
            ? Math.max(1, 5000 - (Date.now() - inspectedAt)) : 3000;
        lockCycle.restart();
        if (nextPoseImage || nextPoseJob) return;
        const gen = mediaGeneration;
        const state = lockStates[(displayedState + 1) % lockStates.length];
        nextPoseJob = run(["render", page.id, option.key, JSON.stringify((shown.value === undefined ? option.current : shown.value)), state], r => {
            if (gen !== mediaGeneration) return;
            nextPoseJob = null;
            if (!r.ok) {
                carouselReady = false;
                mark(page, option, "Preview unavailable: " + r.error);
                return;
            }
            nextPoseImage = r.image;
            if (poseDue && carouselActive) advancePose();
        });
    }
    function advancePose() {
        poseDue = true;
        if (!nextPoseImage) return;
        displayedState = (displayedState + 1) % lockStates.length;
        if (!displayedState) completedLap = true;
        renderImage = nextPoseImage;
        nextPoseImage = "";
        report.restart();
        schedulePose();
    }
    Timer { id: lockCycle; onTriggered: app.advancePose() }
    property bool completedLap: false
    LiveSession { id: demoSession; studio: app; focused: win.active }
    onMediaKeyChanged: {
        if (demoSession.sessionId) {
            if (showroom || page.id !== demoSession.pageId)
                demoSession.close();
            else if (!numericOption && shown.value !== undefined && (!shown.opt_in || !hoverChoice))
                demoSession.update(option.key, shown.value, true);
            else
                demoSession.clearSubject();
        }
        carouselReady = false;
        inspectedAt = Date.now();
        if (nextPoseJob?.running) nextPoseJob.signal(15);
        nextPoseJob = null;
        nextPoseImage = "";
        completedLap = false;
        displayedState = 0;
        mediaGeneration++;
        renderImage = "";
        soundPreview = {};
        mediaDelay.restart();

    }
    Timer {
        id: mediaDelay
        interval: !option.sound_control ? 140 : ["custom", "import-directory"].includes(option.sound_control) ? 60 : 0
        onTriggered: {
            if (mediaJob?.running)
                mediaJob.signal(15);
            if (showroom || (numericOption && !soundVolume) || !page.id || !option.key)
                return;
            const args = option.can_render && shown.can_render !== false ? ["render", page.id, option.key, JSON.stringify((shown.value === undefined ? option.current : shown.value) ?? null), "idle"] : option.can_audition && !shown.waveform && !shown.silent_reason ? ["sound", page.id, option.key, JSON.stringify(soundValue)] : null;
            if (!args)
                return;
            const gen = mediaGeneration, p = page, o = option;
            mediaJob = run(args, r => {
                if (gen !== mediaGeneration)
                    return;
                mediaJob = null;
                if (r.ok) {
                    if (errors[rowId(p, o)]?.startsWith("Preview unavailable:"))
                        mark(p, o, "");
                    if (p.id === "bouncer") {
                        renderImage = r.image;
                        carouselReady = true;
                    } else
                        soundPreview = r;
                    report.restart();
                } else if (!o.choices_from) {
                    mark(p, o, "Preview unavailable: " + r.error);
                    report.restart();
                }
            });
        }
    }
    function revertOption() {
        if (spin) {
            finishSpin(false);
            return;
        }
        const prior = history[token];
        if (prior)
            write((prior.source === "default" || prior.source === "deck" && option.scope === "machine") && option.can_unset ? "unset" : "set", prior.value, true);
    }
    function keepChoice() {
        if (spin) {
            finishSpin(true);
            return;
        }
        if (!option.can_set || choice.value === undefined)
            return;
        const v = selectedValue();
        if (Array.isArray(v) && v.length < (option.min ?? 0)) {
            mark(page, option, "Choose at least " + option.min + ".");
            return;
        }
        write("set", v);
    }
    Timer {
        id: spinDeadline
        interval: 15000
        onTriggered: finishSpin(false)
    }
    Timer {
        id: audioEnd
        interval: app.soundPreview.duration_ms || app.shown.waveform?.duration_ms || 1500
        onTriggered: app.playingSound = false
    }
    function audition() {
        if (playingSound)
            return;
        if (option.key === "pack") {
            startSpin();
            playingSound = true;
            audioEnd.restart();
            return;
        }
        const p = page, o = option;
        playingSound = true;
        audioEnd.restart();
        run(["audition", p.id, o.key, JSON.stringify(option.sound_control ? (soundVolume ? soundLevel : soundValue) : choice.value ?? null)], r => {
            if (!r.ok) {
                mark(p, o, r.error);
                playingSound = false;
            }
        });
    }
    readonly property string token: rowId(page, option)
    readonly property bool numericOption: ["slider", "number"].includes(option.type)
    function rowId(p, o) {
        return JSON.stringify([p.id, o.key]);
    }
    function run(args, callback) {
        const job = processComponent.createObject(app, {
            command: ["python3", "-IB", rootPath + "/studio/model.py"].concat(args),
            reply: callback
        });
        job.running = true;
        return job;
    }
    Component {
        id: processComponent
        Process {
            id: job
            required property var reply
            stdout: StdioCollector {
                id: output
            }
            stderr: StdioCollector {
                id: diagnostic
            }
            onExited: (code, exitStatus) => {
                let result;
                try {
                    result = JSON.parse(output.text);
                } catch (e) {
                    result = {
                        ok: false,
                        error: diagnostic.text.trim().slice(-220) || "Studio could not read this option."
                    };
                }
                reply(result);
                destroy();
            }
        }
    }
    function mark(p, o, msg) {
        const copy = Object.assign({}, errors);
        copy[rowId(p, o)] = String(msg || "").slice(0, 360);
        errors = copy;
    }
    function localUrl(s) {
        return s ? "file://" + s.split("/").map(encodeURIComponent).join("/") : "";
    }
    function scrollOffset(view) {
        return [view.contentX - view.originX, view.contentY - view.originY];
    }
    function restoreScroll(view, offset) {
        view.contentX = view.originX + Math.min(Math.max(0, offset[0]), Math.max(0, view.contentWidth - view.width));
        view.contentY = view.originY + Math.min(Math.max(0, offset[1]), Math.max(0, view.contentHeight - view.height));
    }
    // Assigning a new JS array resets Qt's item view, even when it only
    // carries updated values for the same rows.
    function syncView(view) {
        if (view.shownKey)
            view.positions[view.shownKey] = scrollOffset(view);
        view.shownKey = view.scrollKey;
        view.model = view.nextModel;
        view.forceLayout();
        restoreScroll(view, view.positions[view.shownKey] || [0, 0]);
    }
    function choose(p, o, v, draft = false) {
        choiceDraft = draft;
        if (spin && (p !== page || o !== option || v !== choice.value))
            finishSpin(false);
        if ((page.id !== p.id || option.key !== o.key) && stageScroll.scrollKey)
            stageScroll.positions[stageScroll.scrollKey] = scrollOffset(stageScroll);
        if (page.id !== p.id) {
            history = {};
            collapsed = (p.sections || []).reduce((state, section) => {
                if (section.collapsed)
                    state[section.title] = true;
                return state;
            }, {});
        }
        if (option.key !== o.key || page.id !== p.id)
            playingSound = false;
        hoverChoice = null;
        page = p;
        option = o;
        providerSchedule.restart();
        const choices = o.choices || [];
        choice = choices.find(c => c.value === v) || choices.find(c => c.value === o.current || (Array.isArray(o.current) && o.current.indexOf(c.value) >= 0)) || choices[0] || {};
    }
    function options(p) {
        return (p.sections || []).reduce((all, s) => all.concat(s.options || []), []);
    }
    function firstOption(p) {
        return (p.sections || []).find(s => !s.collapsed)?.options[0] || options(p)[0] || {};
    }
    function sectionClosed(section) {
        return !search.text.trim() && !!collapsed[section];
    }
    function openPage(id) {
        // The rail model can still hold the page as it was before providers loaded.
        const p = pages.find(candidate => candidate.id === id);
        if (!p)
            return;
        home = false;
        if (p.id === "boombox") {
            const pack = options(p).find(o => o.key === "pack");
            if (pack && !(pack.choices || []).some(c => c.waveform))
                pack.providerDone = false;
        }
        search.clear();
        choose(p, options(p).find(o => o.key === Nav.featuredOptions[id]) || firstOption(p));
        if (p.after_try?.status)
            recover(p);
    }
    function recover(p) {
        run(["preview-status", p.id], r => {
            if (page.id !== p.id || spin)
                return;
            if (r.preview_active)
                spin = {
                    p: p,
                    o: option,
                    v: option.current,
                    local: false
                };
            else if (!r.ok)
                mark(p, option, r.error);
        });
    }
    function matches(o, q) {
        return [o.label, o.help, o.key].concat((o.choices || []).map(c => [c.label, c.help, c.value].join(" "))).join(" ").toLowerCase().includes(q);
    }
    function rows(q) {
        let items = [];
        const query = q.trim().toLowerCase();
        for (const p of query ? pages : [page])
            for (const s of p.sections || [])
                for (const o of s.options || [])
                    if (!query || matches(o, query))
                        items.push({
                            p: p,
                            o: o,
                            section: query ? p.title : s.title
                        });
        return items;
    }
    function testValue() {
        const raw = Quickshell.env("STUDIO_TEST_VALUE");
        if (raw === "true" || raw === "false")
            return raw === "true";
        return raw;
    }
    property bool waitingFactsRequest: false
    Timer {
        interval: 300
        running: win.visible && !!option.facts_waiting
        repeat: true
        onTriggered: {
            if (app.waitingFactsRequest)
                return;
            app.waitingFactsRequest = true;
            app.refreshFacts(page, generation, () => { app.waitingFactsRequest = false; });
        }
    }
    function refreshFacts(p, gen, done) {
        run(["facts", p.id], reply => {
            if (done) done();
            if (gen !== generation) return;
            const index = pages.findIndex(existing => existing.id === p.id);
            if (index < 0) return;
            const fresh = Object.assign({}, pages[index], {
                fact_error: reply.fact_error || reply.error || "",
                facts_pending: false
            });
            const active = page.id === p.id;
            const follow = active && choice.value === option.current;
            for (const o of options(fresh))
                if (reply.values?.[o.key]) Object.assign(o, reply.values[o.key]);
            const next = pages.slice();
            next[index] = fresh;
            pages = next;
            if (active) {
                page = fresh;
                option = Object.assign({}, options(fresh).find(o => o.key === option.key) || option);
                if (follow) choice = (option.choices || []).find(c => c.value === option.current) || choice;
            }
            revision++;
            report.restart();
        });
    }
    function load(init) {
        run(["model", "--structure"], r => {
            if (!r.ok) {
                status = r.error;
                return;
            }
            const old = page.id, key = option.key, value = choice.value;
            ridingDeck = r.riding_deck || {};
            pages = (r.pages || []).map(p => Object.assign(p, {facts_pending: !!p.store.get}));
            palette = r.palette || {};
            face = r.font || "Inter";
            calm = !!r.less_motion;
            const wanted = init ? Quickshell.env("STUDIO_PAGE") : old;
            const p = pages.find(x => x.id === wanted) || pages[0] || {};
            if (wanted && wanted !== p.id)
                status = "Page unavailable: " + wanted;
            const k = init ? Quickshell.env("STUDIO_TEST_KEY") : key;
            choose(p, options(p).find(o => o.key === k) || firstOption(p), init ? testValue() : value);
            if (init && p.after_try?.status)
                recover(p);
            if (init)
                search.text = Quickshell.env("STUDIO_TEST_SEARCH") || "";
            generation++;
            loadingChoices = {};
            providers = [];
            providerJobs = 0;
            queueProviders();
            if (init && Quickshell.env("STUDIO_TEST_SPIN") === "1")
                startSpin();
            report.restart();
        });
    }
    function queueProviders() {
        if (!pages.length)
            return;
        // Facts for other pages can wait. Rebuilding their rows during a drag
        // costs an input frame even though none of those values are visible.
        for (const p of search.text ? pages : showroom ? [] : [page]) {
            if (p.facts_pending && !p.facts_requested) {
                p.facts_requested = true;
                refreshFacts(p, generation);
            }
        }
        const queue = [];
        for (const p of pages)
            for (const o of options(p)) {
                const id = rowId(p, o), featured = featuredProviders.indexOf(p.id + "." + o.key);
                const wanted = search.text || (showroom ? featured >= 0 : p.id === page.id);
                if (!o.choices_from || !wanted || o.providerDone || loadingChoices[id])
                    continue;
                const priority = p.id === page.id && o.key === option.key ? -2 : featured < 0 ? 100 : featured;
                queue.push({
                    p,
                    o,
                    priority
                });
            }
        providers = queue.sort((a, b) => a.priority - b.priority);
        while (providerJobs < 3 && providers.length)
            nextProvider(generation);
    }
    Timer {
        id: providerSchedule
        interval: 0
        onTriggered: queueProviders()
    }
    onShowroomChanged: providerSchedule.restart()
    function nextProvider(gen) {
        if (gen !== generation || !providers.length)
            return;
        const {
            p,
            o
        } = providers.shift();
        const id = rowId(p, o);
        providerJobs++;
        loadingChoices = Object.assign({}, loadingChoices, {
            [id]: true
        });
        const args = ["choices", p.id, o.key];
        if (p.id === "boombox" && !showroom)
            args.push("--waveforms");
        run(args, r => {
            if (gen !== generation)
                return;
            providerJobs--;
            o.providerDone = true;
            loadingChoices = Object.assign({}, loadingChoices, {
                [id]: false
            });
            if (r.ok && errors[rowId(p, o)]?.startsWith("Could not load choices"))
                mark(p, o, "");
            if (!r.ok)
                mark(p, o, "Could not load choices: " + r.error);
            else {
                o.choices = r.choices || [];
                o.current = r.current;
                o.source = r.source;
                o.changed_from_default = r.changed_from_default;
                if (page.id === p.id && option.key === o.key)
                    choose(p, o, choice.value ?? Quickshell.env("STUDIO_TEST_VALUE"));
                revision++;
            }
            nextProvider(gen);
            report.restart();
        });
    }
    function snapshot(p, o) {
        // Several wallpaper galleries share a setter. Only one gallery owns the active item.
        const active = o.inherits_choices ? null : o.current ?? options(p).find(x => o.set && JSON.stringify(x.set) === JSON.stringify(o.set) && x.source === "now" && x.current != null)?.current;
        return {
            value: active,
            source: o.source
        };
    }
    function write(op, value, undoing, approved, targetPage, targetOption) {
        const p = targetPage || page, o = targetOption || option, id = rowId(p, o);
        if (o.map_target === "output" && (o.source !== "now" || p.facts_pending || p.fact_error))
            return;
        if (Object.values(pending).some(Boolean))
            return;
        const message = o.confirmation?.[op];
        if (message && !approved) {
            confirmDialog.message = message;
            confirmDialog.proceed = () => write(op, value, undoing, true, p, o);
            confirmDialog.open();
            return;
        }
        const prior = snapshot(p, o);
        pending = Object.assign({}, pending, {
            [id]: true
        });
        const args = [op, p.id];
        if (op !== "defaults")
            args.push(o.key);
        if (op === "set")
            args.push(JSON.stringify(value));
        if (message)
            args.push("--confirmed");
        run(args, r => {
            pending = Object.assign({}, pending, {
                [id]: false
            });
            mark(p, o, r.ok ? "" : r.error);
            if (r.ok && ["set", "unset"].includes(op)) {
                const next = Object.assign({}, history);
                if (undoing)
                    delete next[id];
                else if (!next[id])
                    next[id] = prior;
                history = next;
            }
            if (r.ok && o.map_target === "output") {
                const stored = options(p).find(entry => entry.key === o.key);
                if (stored) stored.source = "pending";
                if (page.id === p.id && option.key === o.key)
                    option = Object.assign({}, option, {source: "pending"});
            }
            if (op === "action") {
                if (r.ok)
                    status = String(r.output || "Done.").slice(0, 360);
                load(false);
            } else if (r.ok) {
                load(false);
            }
        });
    }
    function selectedValue(v = choice.value) {
        const o = option;
        if (["multi", "order", "pool"].includes(o.type)) {
            const vs = Array.isArray(o.current) ? o.current : [];
            return vs.includes(v) ? vs.filter(x => x !== v) : vs.concat([v]);
        }
        return v;
    }
    CandidateRenderer {
        id: choiceRenderer
        studio: app
        option: app.option
        requested: !app.showroom && !app.numericOption && !app.option.sound_control
        candidate: {
            if (["pool", "multi", "order"].includes(app.option.type))
                return (app.hoverChoice || app.choiceDraft) && app.shown.value !== undefined
                    ? app.selectedValue(app.shown.value) : (app.option.current ?? null);
            if (app.option.type === "map") return app.option.current || {};
            if (app.option.type === "text") return rangeLoader.item?.candidateText ?? app.option.current;
            return app.shown.value === undefined ? app.option.current : app.shown.value;
        }
    }
    readonly property var preview: shown.preview || option.preview || ({})
    readonly property string silentCaption: soundVolume && soundLevel === 0 ? "Boombox volume is zero." : (shown.silent_reason || soundPreview.silent_reason || "")
    readonly property string still: silentCaption ? localUrl(option.preview?.image || rootPath + "/boombox/customize/silent-cue.webp") : (choiceRenderer.image || localUrl(renderImage || soundPreview.image || shown.waveform?.image || preview.idle || preview.image))
    readonly property string loop: option.can_render_candidate && ["multi", "order", "pool"].includes(option.type)
        ? "" : localUrl(preview.loop || preview.anim || preview.animation)
    readonly property bool choiceCanTry: !option.sound_control && choice.try !== false && !choice.silent_reason && !(shown.value === choice.value && soundPreview.silent_reason) && (option.can_try || option.can_audition || !!loop)
    function startSpin() {
        if (spin || !choiceCanTry)
            return;
        const p = page, o = option, v = choice.value === undefined ? o.current : choice.value;
        hoverChoice = null;
        spin = {
            p: p,
            o: o,
            v: v,
            prior: snapshot(p, o),
            local: !o.can_try && !o.can_audition
        };
        spinDeadline.restart();
        if (spin.local) {
            demo.visible = true;
            return;
        }
        spinJob = run([o.can_audition ? "audition" : "try", p.id, o.key, JSON.stringify(v ?? null)], r => {
            if (!spin || spin.o !== o)
                return;
            spinJob = null;
            if (!r.ok) {
                mark(p, o, r.error);
                const done = spin.done;
                finishSpin(false, done);
                return;
            }
            if (spin.finish)
                spin.finish();
        });
    }
    function finishSpin(keep, done) {
        const s = spin;
        if (s && spinJob?.running && s.p.after_try) {
            s.done = done;
            s.finish = () => finishSpin(keep, done);
            return;
        }
        if (!s) {
            if (done)
                done();
            return;
        }
        spinDeadline.stop();
        spin = null;
        demo.visible = false;
        if (spinJob && spinJob.running && !s.p.after_try)
            spinJob.signal(15);
        spinJob = null;
        const ownerDecision = !!s.p.after_try;
        if (!ownerDecision && !keep) {
            if (done)
                done();
            return;
        }
        const pool = ["pool", "order", "multi"].includes(s.o.type);
        const value = pool && keep ? [s.v] : s.v;
        if (!ownerDecision && s.o.confirmation?.set) {
            write("set", value, false, false, s.p, s.o);
            if (done)
                done();
            return;
        }
        run([!ownerDecision ? "set" : keep ? "keep" : "revert", s.p.id, s.o.key, JSON.stringify(value)], r => {
            if (!r.ok)
                mark(s.p, s.o, r.error);
            else if (keep) {
                const id = rowId(s.p, s.o);
                if (page.id === s.p.id && !history[id])
                    history = Object.assign({}, history, {
                        [id]: s.prior || snapshot(s.p, s.o)
                    });
                load(false);
            }
            if (done)
                done();
        });
    }
    Component.onCompleted: load(true)
    component Caption: Text {
        color: app.dim
        font.family: app.face
        font.pixelSize: 12
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }
    component ButtonFace: Button {
        id: btn
        property bool picked: false
        property bool emphatic: false
        implicitHeight: 34
        leftPadding: 10
        rightPadding: 10
        contentItem: Text {
            text: btn.text
            font.family: app.face
            font.pixelSize: 13
            color: btn.emphatic ? app.base : btn.picked ? app.accent : app.ink
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 5
            color: btn.emphatic ? app.accent : btn.hovered || btn.picked ? Qt.lighter(app.panel, 1.3) : app.panel
            border.color: btn.visualFocus || btn.picked ? app.accent : Qt.lighter(app.panel, 1.65)
        }
        opacity: enabled ? 1 : 0.48
    }
    Window {
        id: win
        title: "BrOS Studio"
        visible: true
        width: Math.min(1280, Screen.width)
        height: Math.min(760, Screen.height - 32)
        minimumWidth: 800
        minimumHeight: 520
        color: app.base
        onWidthChanged: report.restart()
        onHeightChanged: report.restart()
        onClosing: e => {
            demoSession.close();
            if (spin && !closing) {
                e.accepted = false;
                closing = true;
                finishSpin(false, () => Qt.quit());
            } else
                Qt.quit();
        }
        Shortcut {
            sequence: "/"
            enabled: !search.activeFocus && !(win.activeFocusItem instanceof TextInput)
            onActivated: search.forceActiveFocus()
        }
        Shortcut {
            sequence: "Space"
            enabled: !showroom && !search.activeFocus && !(win.activeFocusItem instanceof TextInput) && !spin && (option.can_try || option.can_audition || !!loop)
            onActivated: startSpin()
        }
        Shortcut {
            sequence: "Return"
            enabled: !showroom && !(win.activeFocusItem instanceof TextInput) && (choicesGrid.activeFocus || choicesGrid.currentItem?.activeFocus || !!spin)
            onActivated: keepChoice()
        }
        Shortcut {
            sequence: "Ctrl+F"
            onActivated: search.forceActiveFocus()
        }
        Shortcut {
            sequence: "Escape"
            enabled: !(option.map_target === "output" && rangeLoader.item?.adding)
            onActivated: {
                if (spin || history[token])
                    revertOption();
                else if (search.text)
                    search.clear();
                else
                    win.close();
            }
        }
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: win.width < 1050 ? 14 : 24
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Caption {
                    text: "BrOS"
                    font.pixelSize: 22
                    color: app.accent
                    font.bold: true
                }
                Caption {
                    text: "Studio"
                    font.pixelSize: 24
                    color: app.ink
                }
                Item {
                    Layout.fillWidth: true
                }
                TextField {
                    id: search
                    onTextChanged: providerSchedule.restart()
                    placeholderText: "Search options and choices"
                    Layout.preferredWidth: Math.min(win.width * 0.29, 360)
                    color: app.ink
                    placeholderTextColor: app.dim
                    selectByMouse: true
                    background: Rectangle {
                        color: app.panel
                        radius: 6
                        border.color: search.activeFocus ? app.accent : Qt.lighter(app.panel, 1.6)
                    }
                    onAccepted: if (rowList.count) {
                        const item = rowList.model[0];
                        choose(item.p, item.o);
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 1
                color: Qt.lighter(app.panel, 1.6)
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: win.width < 1050 ? 10 : 20
                ListView {
                    id: rail
                    Layout.preferredWidth: Math.min(164, win.width * 0.14)
                    Layout.fillHeight: true
                    clip: true
                    spacing: 2
                    readonly property string scrollKey: "pages"
                    property string shownKey: ""
                    property var positions: ({})
                    readonly property var nextModel: Nav.sorted(pages).map(p => ({
                                p: p,
                                group: Nav.info(p)[0]
                            }))
                    function refreshModel() { syncView(rail); }
                    onNextModelChanged: Qt.callLater(refreshModel)
                    header: ButtonFace {
                        text: "Showroom"
                        contentItem: RowLayout {
                            Caption {
                                text: G.g("apps")
                                font.family: "Symbols Nerd Font Mono"
                                color: app.accent
                                font.pixelSize: 17
                            }
                            Caption {
                                text: "Showroom"
                                color: app.ink
                                Layout.fillWidth: true
                                font.bold: true
                            }
                        }
                        picked: showroom
                        width: rail.width
                        onClicked: {
                            if (spin)
                                finishSpin(false);
                            history = {};
                            search.clear();
                            home = true;
                        }
                    }
                    section.property: "group"
                    section.delegate: Caption {
                        required property string section
                        text: section.toUpperCase()
                        height: 25
                        font.letterSpacing: 1.4
                    }
                    delegate: ButtonFace {
                        id: area
                        required property var modelData
                        property var entry: Nav.info(modelData.p)
                        width: ListView.view.width
                        implicitHeight: entry[2] ? 42 : 32
                        picked: !showroom && page.id === modelData.p.id && !search.text
                        contentItem: RowLayout {
                            spacing: 7
                            Rectangle {
                                width: 3
                                Layout.fillHeight: true
                                radius: 1
                                color: app.accent
                                visible: area.picked
                            }
                            Caption {
                                text: G.g(area.entry[3])
                                font.family: "Symbols Nerd Font Mono"
                                color: area.picked ? app.accent : app.dim
                                font.pixelSize: 17
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Caption {
                                    text: area.entry[1]
                                    color: area.picked ? app.accent : app.ink
                                    font.pixelSize: 14
                                    Layout.fillWidth: true
                                }
                                Caption {
                                    text: area.entry[2]
                                    visible: !!text
                                    font.pixelSize: 10
                                    Layout.fillWidth: true
                                }
                            }
                        }
                        onClicked: openPage(modelData.p.id)
                    }
                    ScrollBar.vertical: ScrollBar {}
                }
                Loader {
                    id: lobby
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: showroom
                    active: showroom
                    sourceComponent: Component {
                        Showroom {
                            studio: app
                            onBrowse: pageId => openPage(pageId)
                        }
                    }
                }
                ColumnLayout {
                    visible: !showroom
                    Layout.maximumWidth: Math.min(win.width * 0.225, 335)
                    Layout.preferredWidth: Layout.maximumWidth
                    Layout.fillHeight: true
                    spacing: 10
                    Caption {
                        Layout.fillWidth: true
                        text: search.text ? "Search results" : Nav.info(page)[1]
                        font.pixelSize: win.width < 1050 ? 23 : 31
                        color: app.ink
                    }
                    ListView {
                        id: rowList
                        Layout.fillHeight: true
                        Layout.fillWidth: true
                        clip: true
                        spacing: 4
                        readonly property string scrollKey: search.text.trim() ? "search:" + search.text.trim().toLowerCase() : page.id || ""
                        property string shownKey: ""
                        property var positions: ({})
                        readonly property var nextModel: {
                            revision;
                            return rows(search.text);
                        }
                        function refreshModel() { syncView(rowList); }
                        onNextModelChanged: Qt.callLater(refreshModel)
                        snapMode: ListView.SnapToItem
                        section.property: "section"
                        section.delegate: ButtonFace {
                            required property string section
                            text: (sectionClosed(section) ? "▸  " : "▾  ") + section.toUpperCase()
                            width: rowList.width
                            height: 26
                            contentItem: Caption {
                                text: parent.text
                                font.letterSpacing: 1
                            }
                            background: Item {}
                            onClicked: collapsed = Object.assign({}, collapsed, {
                                [section]: !collapsed[section]
                            })
                        }
                        delegate: ButtonFace {
                            id: settingRow
                            required property var modelData
                            property var current: {
                                revision;
                                return Nav.currentChoice(modelData.o);
                            }
                            width: ListView.view.width
                            visible: !sectionClosed(modelData.section)
                            height: visible ? 41 : 0
                            picked: modelData.p.id === page.id && modelData.o.key === option.key
                            contentItem: RowLayout {
                                spacing: 5
                                Rectangle {
                                    width: 5
                                    height: 5
                                    radius: 3
                                    color: app.accent
                                    visible: {
                                        revision;
                                        return !!modelData.o.changed_from_default;
                                    }
                                }
                                Image {
                                    source: localUrl(settingRow.current?.preview?.image)
                                    visible: !!source.toString()
                                    Layout.preferredWidth: 27
                                    Layout.preferredHeight: 21
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                }
                                Caption {
                                    Layout.fillWidth: true
                                    color: settingRow.picked ? app.accent : app.ink
                                    text: (errors[rowId(modelData.p, modelData.o)] ? "! " : "") + Nav.label(modelData.o.label || modelData.o.key)
                                }
                                Caption {
                                    Layout.maximumWidth: settingRow.width * 0.34
                                    text: {
                                        revision;
                                        return Nav.currentLabel(modelData.o);
                                    }
                                }
                            }
                            ToolTip.visible: hovered
                            ToolTip.text: Nav.label(modelData.o.label) + " · " + Nav.currentLabel(modelData.o)
                            onClicked: {
                                const o = modelData.o;
                                const match = search.text ? (o.choices || []).find(c => [c.label, c.value].join(" ").toLowerCase().includes(search.text.toLowerCase())) : null;
                                choose(modelData.p, o, match ? match.value : undefined);
                            }
                        }
                        ScrollBar.vertical: ScrollBar {}
                    }
                    Caption {
                        visible: !!search.text && !rowList.count
                        text: "No matching options"
                        Layout.fillWidth: true
                    }
                    ButtonFace {
                        visible: !!page.drop
                        Layout.fillWidth: true
                        text: "Add files…"
                        onClicked: files.open()
                    }
                    Dialogs.FileDialog {
                        id: files
                        fileMode: Dialogs.FileDialog.OpenFiles
                        onAccepted: {
                            const p = page, o = option;
                            run(["import", p.id].concat(selectedFiles.map(f => decodeURIComponent(f.toString().replace(/^file:\/\//, "")))), r => {
                                if (r.ok)
                                    load(false);
                                else
                                    mark(p, o, r.error);
                            });
                        }
                    }
                    ButtonFace {
                        text: page.reset_label || "Machine defaults…"
                        visible: !!page.id
                        onClicked: resetDialog.open()
                        Layout.fillWidth: true
                    }
                }
                Rectangle {
                    id: stage
                    visible: !showroom
                    Layout.minimumWidth: win.width * 0.48
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: app.panel
                    radius: 8
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: win.width < 1050 ? 12 : 14
                        spacing: 5
                        Flickable {
                            id: stageScroll
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            contentWidth: width
                            contentHeight: stageLayout.implicitHeight
                            boundsBehavior: Flickable.StopAtBounds
                            readonly property string scrollKey: page.id && option.key ? rowId(page, option) : ""
                            property var positions: ({})
                            function switchPosition() {
                                restoreScroll(stageScroll, positions[scrollKey] || [0, 0]);
                            }
                            onScrollKeyChanged: Qt.callLater(switchPosition)
                            ScrollBar.vertical: ScrollBar {}
                            ColumnLayout {
                                id: stageLayout
                                width: stageScroll.width
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    Caption {
                                        Layout.fillWidth: true
                                        color: app.ink
                                        font.pixelSize: win.width < 1050 ? 22 : 27
                                        text: Nav.label(option.label)
                                    }
                                    Caption {
                                        color: app.accent
                                        text: ({
                                                "deck": "This deck",
                                                "all-decks": "Every deck",
                                                "user": "This account",
                                                "machine": "This machine"
                                            })[option.scope] || ""
                                    }
                                }
                                RowLayout {
                                    visible: Array.isArray(page.live_preview)
                                    Layout.fillWidth: true
                                    ButtonFace {
                                        text: demoSession.sessionId ? "Close live preview" : "Live preview"
                                        onClicked: {
                                            if (demoSession.sessionId) demoSession.close();
                                            else demoSession.update(option.key, (shown.value === undefined ? option.current : shown.value) ?? null, false);
                                        }
                                    }
                                    Caption { Layout.fillWidth: true; text: demoSession.error }
                                }
                                PreviewFrame {
                                    id: frame
                                    Layout.fillWidth: true
                                    visible: option.map_target !== "output" && (!numericOption || soundVolume) && !liveFrame.visible && option.type !== "readonly"
                                    Layout.preferredHeight: stageScroll.width * 9 / 16
                                    Rectangle {
                                        anchors.fill: parent
                                        color: app.base
                                        opacity: spin ? 0.65 : 0
                                    }
                                    Rectangle {
                                        id: demo
                                        visible: false
                                        focus: visible
                                        anchors.fill: parent
                                        anchors.margins: Math.max(10, parent.width * 0.045)
                                        radius: 6
                                        color: app.base
                                        border.color: app.accent
                                        border.width: 2
                                        MotionPreview {
                                            anchors.margins: 3
                                            movie: loop
                                            requested: demo.visible
                                            fillMode: Image.PreserveAspectCrop
                                        }
                                        onVisibleChanged: if (!visible && win.visible)
                                            frame.forceActiveFocus()
                                    }
                                    studio: app
                                    caption: silentCaption || (typeof preview === "string" ? preview.replace(/^none:\s*/, "") : Nav.label(shown.label || option.label))
                                    audition: option.sound_control ? controlPlay : page.id === "boombox" && ((option.key === "pack" && shown.value !== "off") || !!shown.waveform || !!soundPreview.image)
                                    playingSound: app.playingSound
                                    durationMs: app.soundPreview.duration_ms || app.shown.waveform?.duration_ms || 1500
                                    onPlay: app.audition()
                                }
                                Image {
                                    id: liveFrame
                                    property string readySubject: ""
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: stageScroll.width * 9 / 16
                                    visible: !!demoSession.image && readySubject === demoSession.subject
                                    onStatusChanged: {
                                        if (status === Image.Ready) readySubject = demoSession.subject;
                                        else if (status === Image.Null || status === Image.Error) readySubject = "";
                                    }
                                    source: demoSession.image
                                    asynchronous: true
                                    cache: false
                                    retainWhileLoading: true
                                    fillMode: Image.PreserveAspectFit
                                }
                                NumberPreview {
                                    visible: app.numericOption && !app.soundVolume && !app.showroom && !liveFrame.visible
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: stageScroll.width * 9 / 16
                                    studio: app
                                    option: app.option
                                    candidate: rangeLoader.item?.candidate ?? Number(option.current ?? option.min ?? 0)
                                }
                                Row {
                                    Layout.alignment: Qt.AlignHCenter
                                    spacing: 7
                                    visible: page.id === "bouncer" && !!option.can_render && !!renderImage
                                    Accessible.name: ["Idle", "Now playing", "Notifications and low battery", "Password entry", "Wrong password"][displayedState]
                                    Repeater {
                                        model: 5
                                        Rectangle {
                                            required property int index
                                            width: 6
                                            height: 6
                                            radius: 3
                                            color: index === displayedState ? app.accent : app.dim
                                        }
                                    }
                                }
                                Caption {
                                    visible: option.type === "readonly"
                                    textFormat: Text.PlainText
                                    Layout.fillWidth: true
                                    font.pixelSize: 17
                                    wrapMode: Text.Wrap
                                    elide: Text.ElideNone
                                    text: page.facts_pending ? "Loading…" : page.fact_error ? "Unavailable" : Nav.currentLabel(option) || "Unavailable"
                                }
                                Caption {
                                    Layout.fillWidth: true
                                    visible: !!text
                                    text: page.id !== "bouncer" ? "" : option.key === "background_quality"
                                        ? "No visible change in a still: affects smoothness and power."
                                        : ["others", "ambient"].includes(option.key) ? "Secondary monitor" : ""
                                    color: app.dim
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    visible: option.map_target !== "output"
                                    Caption {
                                        text: [Nav.label(shown.label), shown.pick ? "★ BrOS pick" : "", shown.opt_in ? "Opt-in" : ""].filter(Boolean).join(" · ")
                                        visible: !!text
                                        font.pixelSize: 15
                                        color: app.ink
                                        Layout.maximumWidth: stageScroll.width * 0.55
                                    }
                                    Caption {
                                        Layout.fillWidth: true
                                        text: soundVolume ? "Volume tick at " + soundLevel + "% of its reference level"
                                            : soundPreview.cue_name ? "Previewing " + soundPreview.cue_name + " from this folder."
                                            : option.sound_control === "custom" && !option.draft_audition && soundPreview.image && soundValue !== option.current
                                                ? "Keep this WAV path to audition the cue." : shown.help || option.help || ""
                                        ToolTip.visible: helpHover.hovered && truncated
                                        ToolTip.text: text
                                        HoverHandler {
                                            id: helpHover
                                        }
                                    }
                                }
                                GridView {
                                    id: choicesGrid
                                    readonly property bool stripTiles: option.tiles?.size === "strip" || (option.choices || []).some(c => c.preview?.strip)
                                    property bool tiles: stripTiles || option.layout === "tiles" || (option.choices || []).some(c => c.preview?.image || c.preview?.detail || c.preview?.loop || c.preview?.anim || c.preview?.animation)
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: stripTiles ? 82 : tiles ? 60 : Math.min(108, contentHeight)
                                    flow: tiles ? GridView.FlowTopToBottom : GridView.FlowLeftToRight
                                    visible: count > 0
                                    cellWidth: width / Math.max(1, Math.floor(width / (stripTiles ? 160 : tiles ? 106 : 140)))
                                    cellHeight: stripTiles ? 76 : tiles ? 55 : 36
                                    clip: true
                                    readonly property string scrollKey: stageScroll.scrollKey
                                    property string shownKey: ""
                                    property var positions: ({})
                                    readonly property var nextModel: {
                                        revision;
                                        return option.choices || [];
                                    }
                                    function refreshModel() { syncView(choicesGrid); }
                                    onNextModelChanged: Qt.callLater(refreshModel)
                                    delegate: ButtonFace {
                                        id: tile
                                        required property int index
                                        required property var modelData
                                        width: choicesGrid.cellWidth - 4
                                        height: choicesGrid.cellHeight - 4
                                        picked: choice.value === modelData.value
                                        readonly property string movie: localUrl(modelData.preview?.loop || modelData.preview?.anim || modelData.preview?.animation)
                                        readonly property string strip: localUrl(modelData.preview?.strip)
                                        readonly property string detail: localUrl(modelData.preview?.detail)
                                        text: (modelData.pick ? "★  " : "") + (Array.isArray(option.current) && option.current.includes(modelData.value) ? "✓  " : "") + Nav.label(modelData.label || modelData.value) + (modelData.opt_in ? " · Opt-in" : "")
                                        contentItem: ColumnLayout {
                                            spacing: 2
                                            Rectangle {
                                                visible: choicesGrid.tiles && !modelData.preview?.image && !tile.movie && !tile.strip && !tile.detail
                                                Layout.fillWidth: true
                                                Layout.fillHeight: true
                                                radius: 4
                                                color: Qt.tint(app.base, Qt.alpha(app.accent, 0.13))
                                                Caption {
                                                    anchors.centerIn: parent
                                                    text: G.g(modelData.preview?.glyph || Nav.info(page)[3])
                                                    font.family: "Symbols Nerd Font Mono"
                                                    color: app.accent
                                                    font.pixelSize: 22
                                                }
                                            }
                                            Item {
                                                visible: choicesGrid.tiles && (!!modelData.preview?.image || !!tile.movie || !!tile.strip || !!tile.detail)
                                                Layout.fillWidth: true
                                                Layout.fillHeight: true
                                                Image {
                                                    anchors.fill: parent
                                                    source: tile.detail || (tile.strip ? "" : localUrl(modelData.waveform?.image || modelData.preview?.image))
                                                    fillMode: Image.PreserveAspectFit
                                                    asynchronous: true
                                                }
                                                BarStrip {
                                                    anchors.fill: parent
                                                    source: tile.detail ? "" : tile.strip
                                                    focusRegion: modelData.preview?.strip_focus || [480, 320]
                                                    tile: true
                                                    visible: !!source
                                                }
                                                MotionPreview {
                                                    movie: tile.movie
                                                    requested: tile.hovered && !app.calm && !modelData.opt_in
                                                    suspended: spin
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                            }
                                            Caption {
                                                Layout.fillWidth: true
                                                text: tile.text
                                                color: tile.picked ? app.accent : app.ink
                                                horizontalAlignment: Text.AlignHCenter
                                            }
                                        }
                                        onHoveredChanged: {
                                            if (!spin && hovered)
                                                hoverChoice = modelData;
                                            else if (hoverChoice === modelData)
                                                hoverChoice = null;
                                        }
                                        Keys.onLeftPressed: {
                                            choicesGrid.currentIndex = Math.max(0, index - 1);
                                            choicesGrid.currentItem.forceActiveFocus();
                                            choose(page, option, choicesGrid.currentItem.modelData.value, true);
                                        }
                                        Keys.onRightPressed: {
                                            choicesGrid.currentIndex = Math.min(choicesGrid.count - 1, index + 1);
                                            choicesGrid.currentItem.forceActiveFocus();
                                            choose(page, option, choicesGrid.currentItem.modelData.value, true);
                                        }
                                        Keys.onUpPressed: {
                                            choicesGrid.currentIndex = Math.max(0, index - Math.round(choicesGrid.width / choicesGrid.cellWidth));
                                            choicesGrid.currentItem.forceActiveFocus();
                                            choose(page, option, choicesGrid.currentItem.modelData.value, true);
                                        }
                                        Keys.onDownPressed: {
                                            choicesGrid.currentIndex = Math.min(choicesGrid.count - 1, index + Math.round(choicesGrid.width / choicesGrid.cellWidth));
                                            choicesGrid.currentItem.forceActiveFocus();
                                            choose(page, option, choicesGrid.currentItem.modelData.value, true);
                                        }
                                        Keys.onReturnPressed: keepChoice()
                                        onClicked: {
                                            choicesGrid.currentIndex = index;
                                            choose(page, option, modelData.value, true);
                                        }
                                    }
                                    ScrollBar.vertical: ScrollBar {
                                        policy: choicesGrid.tiles ? ScrollBar.AlwaysOff : ScrollBar.AsNeeded
                                    }
                                    ScrollBar.horizontal: ScrollBar {
                                        policy: choicesGrid.tiles && choicesGrid.contentWidth > choicesGrid.width + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                                    }
                                }
                                Loader {
                                    Layout.fillWidth: true
                                    id: rangeLoader
                                    sourceComponent: option.map_target === "output" ? outputEditor : option.type === "map" ? (Array.isArray(option.entries) && Array.isArray(option.values) ? fixedMapEditor : mapEditor) : option.type === "text" ? inputEditor : numericOption ? rangeEditor : option.type === "toggle" ? toggleEditor : null
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: !!text
                            wrapMode: Text.Wrap
                            color: app.ink
                            text: errors[token] || choiceRenderer.error || (pending[token] ? (page.id === "boot"
                                ? "Applying boot settings. Rebuilding the startup image can take a minute or two."
                                : "Waiting for " + (page.title || "the component") + "…") : loadingChoices[token] ? "Loading choices…" : "") || page.fact_error || option.notice || ((option.type && !["choice", "multi", "pool", "order", "map", "text", "slider", "number", "toggle", "action", "readonly"].includes(option.type)) ? "Set this with: " + option.manual_command : "")
                            font.pixelSize: 13
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 5
                            ButtonFace {
                                visible: !spin && ((!!option.choices_from && !!errors[token]) ||
                                                   (option.map_target === "output" && !!page.fact_error))
                                text: "Retry"
                                onClicked: load(false)
                            }
                            ButtonFace {
                                visible: !!spin
                                text: "Keep it"
                                emphatic: true
                                onClicked: finishSpin(true)
                            }
                            ButtonFace {
                                visible: !!spin
                                text: "Go back"
                                onClicked: finishSpin(false)
                            }
                            ButtonFace {
                                visible: !spin && choiceCanTry
                                text: "Take it for a spin"
                                onClicked: startSpin()
                            }
                            ButtonFace {
                                visible: !spin && !!option.can_set && choicesGrid.count > 0
                                enabled: !pending[token]
                                emphatic: true
                                text: ["pool", "multi", "order"].includes(option.type) ? (Array.isArray(option.current) && option.current.includes(choice.value) ? "Remove" : "Add") : "Keep it"
                                onClicked: keepChoice()
                            }

                            ButtonFace {
                                visible: option.type === "order" && Array.isArray(option.current) && option.current.indexOf(choice.value) > 0
                                text: "Move earlier"
                                onClicked: {
                                    const list = option.current.slice(), i = list.indexOf(choice.value);
                                    list.splice(i - 1, 0, list.splice(i, 1)[0]);
                                    write("set", list);
                                }
                            }
                            ButtonFace {
                                visible: !spin && option.type === "pool" && choice.value !== undefined
                                text: "Only this"
                                onClicked: write("set", [choice.value])
                            }
                            ButtonFace {
                                visible: option.type === "action"
                                text: option.button || option.label || "Run"
                                onClicked: write("action")
                            }
                            ButtonFace {
                                visible: !!history[token] && !spin
                                text: "Go back"
                                onClicked: revertOption()
                            }
                            ButtonFace {
                                visible: !!option.can_unset && !spin
                                enabled: option.map_target !== "output" || (!!rangeLoader.item?.ready && Object.keys(option.current || {}).length > 0)
                                text: option.unset_label || (option.map_target === "output" ? "Reset all displays" : "Deck default")
                                onClicked: write("unset")
                            }
                        }
                    }
                }
            }
            Caption {
                Layout.fillWidth: true
                text: status
                visible: !!text
            }
        }
        Dialog {
            id: confirmDialog
            property string message
            property var proceed
            anchors.centerIn: parent
            width: Math.min(win.width - 40, 430)
            modal: true
            title: "Confirm change"
            standardButtons: Dialog.Cancel | Dialog.Ok
            contentItem: Caption {
                text: confirmDialog.message
                wrapMode: Text.Wrap
                elide: Text.ElideNone
            }
            onAccepted: proceed()
            onClosed: proceed = null
        }
        Dialog {
            id: resetDialog
            anchors.centerIn: parent
            modal: true
            title: page.reset_prompt || "Reset " + (page.title || "") + " to machine defaults?"
            standardButtons: Dialog.Cancel | Dialog.Ok
            onAccepted: write("defaults")
        }
    }
    Component {
        id: inputEditor
        TextEditor {
            option: app.option
            borderColor: app.dim
            fallbackColor: app.accent
            onDraft: value => { if (page.live_preview) demoSession.update(option.key, value, false); }
            onSubmit: value => write(value === "" && option.empty_is_value !== true ? "unset" : "set", value)
            onInvalid: message => mark(page, app.option, message)
        }
    }
    Component {
        id: fixedMapEditor
        Flow {
            spacing: 5
            Repeater {
                model: option.entries || []
                ButtonFace {
                    required property var modelData
                    text: modelData.label + " · " + (option.current?.[modelData.value] || "Default")
                    onClicked: {
                        const result = Object.assign({}, option.current || {});
                        const next = option.values.indexOf(result[modelData.value]) + 1;
                        if (next < option.values.length)
                            result[modelData.value] = option.values[next];
                        else
                            delete result[modelData.value];
                        write("set", result);
                    }
                }
            }
        }
    }
    Component {
        id: outputEditor
        OutputEditor { studio: app }
    }
    Component {
        id: mapEditor
        ColumnLayout {
            id: rules
            property var entries: option.current || {}
            property var apps: []
            Component.onCompleted: loadApps()
            function loadApps() {
                run(["apps"], r => { if (r.ok) apps = r.apps || []; });
            }
            property string selectedMatcher: ""
            function changeField(name, value) {
                const key = appName.editText.trim();
                if (!key)
                    return;
                selectedMatcher = key;
                const result = Object.assign(Object.create(null), entries);
                const rule = Object.assign({}, result[key]);
                if (value === undefined)
                    delete rule[name];
                else
                    rule[name] = value;
                if (Object.keys(rule).length)
                    result[key] = rule;
                else
                    delete result[key];
                write("set", result);
            }
            Caption {
                Layout.fillWidth: true
                text: option.placeholder || "App class"
                wrapMode: Text.Wrap
            }
            ComboBox {
                id: appName
                editable: true
                Layout.fillWidth: true
                model: Array.from(new Set(Object.keys(rules.entries).concat(rules.apps)))
                currentIndex: rules.selectedMatcher ? model.indexOf(rules.selectedMatcher) : model.length ? 0 : -1
                Accessible.name: option.placeholder || "App class"
                onActivated: rules.selectedMatcher = currentText
            }
            Flow {
                Layout.fillWidth: true
                spacing: 4
                Repeater {
                    model: option.fields || []
                    delegate: Column {
                        id: fieldEditor
                        required property var modelData
                        readonly property var field: modelData
                        readonly property bool numeric: field.type === "number"
                        readonly property var saved: rules.entries[appName.editText]?.[field.name]
                        Label { text: fieldEditor.field.label; color: app.ink }
                        ComboBox {
                            id: fieldInput
                            Accessible.name: fieldEditor.field.label
                            model: (fieldEditor.field.choices || []).map(String)
                            currentIndex: model.indexOf(String(fieldEditor.saved))
                            onActivated: index => rules.changeField(fieldEditor.field.name, fieldEditor.field.choices[index])
                        }
                        TextField {
                            visible: fieldEditor.numeric
                            Accessible.name: fieldEditor.field.label
                            width: fieldInput.width
                            placeholderText: String(fieldEditor.field.min ?? "") + "–" + String(fieldEditor.field.max ?? "")
                            text: fieldEditor.saved === undefined ? "" : String(fieldEditor.saved)
                            selectByMouse: true
                            onAccepted: {
                                const field = fieldEditor.field;
                                const raw = text.trim();
                                const value = Number(raw);
                                const increments = (value - (field.min ?? 0)) / field.step;
                                if (!raw || !Number.isFinite(value) || value < field.min || value > field.max ||
                                    (field.step > 0 && Math.abs(increments - Math.round(increments)) > 1e-7)) {
                                    mark(page, option, "Enter " + field.label + " between " + field.min + " and " + field.max + " in steps of " + field.step + ".");
                                    return;
                                }
                                rules.changeField(field.name, value);
                            }
                        }
                        ButtonFace {
                            text: "Reset " + fieldEditor.field.label
                            enabled: fieldEditor.saved !== undefined
                            onClicked: rules.changeField(fieldEditor.field.name, undefined)
                        }
                    }
                }
                ButtonFace {
                    text: "Remove app"
                    enabled: !!rules.entries[appName.editText]
                    onClicked: {
                        const result = Object.assign(Object.create(null), rules.entries);
                        delete result[appName.editText];
                        write("set", result);
                    }
                }
            }
        }
    }
    Component {
        id: rangeEditor
        RowLayout {
            readonly property real candidate: slider.value
            readonly property bool draftVolume: app.soundVolume && !!option.draft_audition
            Slider {
                id: slider
                Layout.fillWidth: true
                from: option.min ?? 0
                to: option.max ?? 100
                snapMode: Slider.SnapAlways
                stepSize: option.step || 1
                value: Number(option.current ?? from)
                onMoved: if (page.live_preview) demoSession.update(option.key, value, false)
                onPressedChanged: if (!pressed && value !== Number(option.current ?? from)) {
                    if (page.live_preview) demoSession.update(option.key, value, true);
                    else if (!parent.draftVolume) write("set", value);
                }
                Keys.onReleased: event => {
                    if ([Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].includes(event.key)) {
                        if (page.live_preview) demoSession.update(option.key, value, false);
                        else if (!parent.draftVolume) write("set", value);
                    }
                }
            }
            Connections {
                target: demoSession
                function onSessionIdChanged() {
                    if (!demoSession.sessionId) slider.value = Qt.binding(() => Number(option.current ?? slider.from));
                }
            }
            ButtonFace {
                visible: !!page.live_preview || parent.draftVolume
                enabled: parent.draftVolume ? slider.value !== option.current : demoSession.candidate !== undefined && demoSession.candidate !== option.current
                text: "Keep it"
                onClicked: write("set", slider.value)
            }
            Caption {
                text: Number(slider.value.toPrecision(12)) + (option.unit || "")
            }
        }
    }
    Component {
        id: toggleEditor
        RowLayout {
            readonly property bool hasDraft: !!page.live_preview && typeof demoSession.candidate === "boolean"
            ButtonFace {
                readonly property bool value: parent.hasDraft ? demoSession.candidate : !!option.current
                text: value ? "On" : "Off"
                picked: value
                onClicked: {
                    if (page.live_preview) demoSession.update(option.key, !value, true);
                    else write("set", !value);
                }
            }
            ButtonFace {
                visible: parent.hasDraft && demoSession.candidate !== option.current
                text: "Keep it"
                onClicked: write("set", demoSession.candidate)
            }
        }
    }
    Connections {
        target: lobby.item
        function onPreviewReadyChanged() {
            report.restart();
        }
    }
    Timer {
        id: report
        interval: 80
        onTriggered: if (Quickshell.env("STUDIO_TEST_LAYOUT") === "1")
            console.log("STUDIO_LAYOUT " + JSON.stringify({
                width: win.width,
                height: win.height,
                stageWidth: showroom ? lobby.width : stage.width,
                stageHeight: showroom ? lobby.height : stage.height,
                showroom: showroom,
                showroomReady: !!lobby.item?.previewReady,
                showroomPictures: lobby.item?.previewCount || 0,
                stageFits: showroom || Array.from(stageLayout.children).filter(x => x.visible).every(x => x.x >= -1 && x.y >= -1 && x.x + x.width <= stageLayout.width + 1 && x.y + x.height <= stageLayout.height + 1),
                factsPending: !!page.facts_pending,
                optionCount: (rowList.model || []).filter(x => !sectionClosed(x.section)).length,
                scrollExtent: rowList.contentHeight,
                viewport: rowList.height,
                page: page.id,
                key: option.key,
                value: choice.value,
                rows: rowList.count,
                search: search.text,
                spin: !!spin,
                composed: !!renderImage,
                pose: lockStates[displayedState],
                demoRect: demo.visible ? [demo.mapToItem(win.contentItem, 0, 0).x, demo.mapToItem(win.contentItem, 0, 0).y, demo.width, demo.height] : null,
                stageImage: still,
                wave: !!shown.waveform,
                error: errors[token] || ""
            }))
    }
}
