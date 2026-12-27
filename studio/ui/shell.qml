import QtQuick
import "Nav.js" as Nav
import "Glyphs.js" as G
import "onepage" as P
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: app
    readonly property bool adaptive: Quickshell.env("STUDIO_ADAPTIVE") === "1"
    property string rootPath: Quickshell.env("HYPRBRO_ROOT")
    property var ridingDeck: ({})
    property var homeHighlights: []
    // What this window shows, and what the other one has: Studio is what you can see, Toggles is the rest.
    readonly property var windowed: Quickshell.env("STUDIO_SURFACE") ? ["--window", Quickshell.env("STUDIO_SURFACE")] : []
    property var pages: []
    property var elsewhere: []
    // Pages for hardware this PC doesn't have. A search says so.
    property var absent: []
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
    property int loadRequest: 0
    property string partialDeck: ""
    readonly property string rideId: rowId({id: "longboard"}, {key: "name"})
    readonly property bool appRules: adaptive && page.id === "drip" && option.key === "per_app"
    readonly property bool deckPicker: page.id === "longboard" && option.key === "name"
    property int revision: 0
    // A number that moved changes no list, only what its row says.
    property int moves: 0
    property string status: ""
    property var spin: null
    property var spinJob: null
    property int tries: 0
    property var history: ({})
    // The one-scroll pages' Undo steps, by page.
    property var trails: ({})
    property bool closing: false
    property bool home: !Quickshell.env("STUDIO_PAGE")
    readonly property bool showroom: home && !search.filtering
    property var collapsed: ({})
    property bool choiceDraft: false
    property var hoverChoice: null
    property var renderImage: ""
    property var soundPreview: ({})
    readonly property bool playingSound: auditionJob !== null
    readonly property var shown: hoverChoice || choice
    property int mediaGeneration: 0
    property var mediaJob: null
    readonly property bool soundVolume: option.sound_control === "volume"
    readonly property real soundLevel: soundVolume ? Number(rangeLoader.item?.candidate ?? option.current ?? 0) : 100
    readonly property var soundValue: ["custom", "import-directory"].includes(option.sound_control) ? rangeLoader.item?.candidateText ?? option.current ?? ""
        : ["event", "enabled"].includes(option.sound_control) ? !!option.current : shown.value ?? null
    readonly property bool controlPlay: !!soundPreview.image && soundPreview.playable && (!soundVolume || soundLevel > 0 && (option.draft_audition || soundLevel === option.current))
    // Hover draws the waveform. Only Play can start the selected sound.
    readonly property bool canPlaySound: !!option.can_audition && !showroom && !search.filtering
        && !pending[token] && !loadingChoices[token] && (option.sound_control ? controlPlay
            : choiceCanTry && (option.key !== "pack" || !!choice.value && choice.value !== "off"))
    onSoundLevelChanged: if (playingSound) stopAudition()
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
    readonly property alias fitting: fittingRoom
    Fitting { id: fittingRoom; studio: app }
    // A trial changes values on the page's own rows. Show them without reading anything again.
    function reread(decides = true) {
        const now = options(page).find(o => o.key === option.key);
        if (now) {
            const follow = choice.value === option.current || now.saved;
            option = Object.assign({}, now);
            if (follow) choice = (option.choices || []).find(c => c.value === option.current) || choice;
        }
        if (decides) revision++;
        else moves++;
    }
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
            if (showroom || guestDraws || (numericOption && !soundVolume) || !page.id || !option.key)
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
    function undoUsesReset(o, prior) {
        return !!prior && !!o.can_unset && (prior.source === "default"
            || (prior.source === "deck" && o.scope === "machine"));
    }
    function revertOption() {
        if (spin) {
            finishSpin(false);
            return;
        }
        const prior = history[token];
        if (prior)
            write(undoUsesReset(option, prior) ? "unset" : "set", prior.value, true);
    }
    // An inherited value may be pinned by selecting its tile deliberately.
    // Passive previews and an already saved choice have nothing to write.
    readonly property bool canKeepChoice: !pending[token] && !!option.can_set && choice.value !== undefined
        && !(page.id === "boot" && page.facts_pending)
        && (!deckPicker || (choice.value !== option.current && choiceDraft && option.providerDone))
        && (!option.show_saved_choice || (!page.facts_pending && !page.fact_error
            && !!Nav.currentChoice(option) && choice.value !== option.current))
        && (option.type !== "choice" || option.inherited_default === undefined
            || (sharedChoice(option)
                ? (choiceDraft || choice.value !== option.current) && (option.inherited_default || choice.value !== option.undo_value)
                : choice.value !== option.current || (choiceDraft && option.inherited_default)))
    function keepChoice() {
        if (spin) {
            finishSpin(true);
            return;
        }
        if (!canKeepChoice)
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
    property var auditionJob: null
    function stopAudition() {
        const job = auditionJob;
        auditionJob = null;
        if (job?.running)
            job.signal(15);
    }
    // A stage with its own Play button passes what it shows.
    function audition(shownThere) {
        if (playingSound) {
            stopAudition();
            return;
        }
        if (!canPlaySound && shownThere === undefined)
            return;
        const p = page, o = option;
        hoverChoice = null;
        const value = shownThere !== undefined ? shownThere : soundVolume ? soundLevel : o.sound_control ? soundValue : choice.value ?? null;
        mark(p, o, "");
        // The owner may still be starting or draining after the nominal WAV duration.
        const job = run(["audition", p.id, o.key, JSON.stringify(value)], r => {
            if (auditionJob !== job)
                return;
            auditionJob = null;
            if (!r.ok)
                mark(p, o, r.error);
        });
        auditionJob = job;
    }
    readonly property string token: rowId(page, option)
    readonly property bool numericOption: ["slider", "number"].includes(option.type)
    function rowId(p, o) {
        return JSON.stringify([p.id, o.key]);
    }
    function run(args, callback) {
        const job = processComponent.createObject(app, {
            command: ["python3", "-IB", rootPath + "/core/lib/run.py", rootPath + "/studio/model.py"].concat(args),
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
    // The setting somebody asked for, when it is a part of the one that opened.
    property string sought: ""
    function choose(p, o, v, draft = false) {
        const lead = o.opens && options(p).find(x => x.key === o.opens);
        if (lead) { sought = o.key; o = lead; v = v ?? o.current; }
        else if (page.id !== p.id || option.key !== o.key) sought = "";
        if (auditionJob)
            stopAudition();
        choiceDraft = draft;
        if (spin && (p !== page || o !== option || v !== choice.value))
            finishSpin(false);
        if ((page.id !== p.id || option.key !== o.key) && stageScroll.scrollKey)
            stageScroll.positions[stageScroll.scrollKey] = scrollOffset(stageScroll);
        if (page.id !== p.id) {
            history = history[rideId] ? {[rideId]: history[rideId]} : {};
            collapsed = (p.sections || []).reduce((state, section) => {
                if (section.collapsed)
                    state[section.title] = true;
                return state;
            }, {});
        }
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
        return p.pinned && options(p).find(o => o.key === p.pinned[0]) || (p.sections || []).find(s => !s.collapsed)?.options[0] || options(p)[0] || {};
    }
    function sectionClosed(section) {
        return !search.filtering && !!collapsed[section];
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
        const before = tries;
        run(["preview-status", p.id], r => {
            // The answer is old when something was tried on since it was asked for.
            if (page.id !== p.id || spin || tries !== before)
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
    function matches(o, query) {
        const terms = [o.label, o.help, o.key].concat((o.choices || []).map(c => [c.label, c.help, c.value].join(" ")));
        return terms.some(term => Nav.searchKey(term).includes(query));
    }
    function rows(q) {
        const items = [];
        const query = Nav.searchKey(q);
        const results = query ? pages.map(p => ({p, rank: Nav.matchRank(p, query)}))
            .sort((a, b) => b.rank - a.rank) : [{p: page, rank: 2}];
        for (const {p, rank} of results) {
            const wholePage = rank > 0;
            for (const s of p.sections || []) {
                const wholeSection = wholePage || Nav.searchKey(s.title).includes(query);
                for (const o of s.options || [])
                    if (wholeSection || matches(o, query))
                        items.push({
                            p: p,
                            o: o,
                            section: query ? p.id : s.title
                        });
            }
        }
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
            if (index < 0) {
                // A page of the other window, read here because a picture needs it.
                elsewhere = elsewhere.map(q => q.id !== p.id ? q : filled(q, reply));
                revision++;
                return;
            }
            const fresh = filled(pages[index], reply);
            const active = page.id === p.id;
            const follow = active && choice.value === option.current;
            fitting.redress(fresh);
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
    function filled(p, reply) {
        const fresh = Object.assign({}, p, {
            fact_error: reply.fact_error || reply.error || "",
            state: reply.state || null,
            facts_pending: false
        });
        for (const o of options(fresh))
            if (reply.values?.[o.key]) Object.assign(o, reply.values[o.key]);
        // The page's words name the key this desktop has, not the one it shipped with.
        if (reply.key && reply.key !== p.key) {
            fresh.key = reply.key;
            for (const o of options(fresh))
                for (const text of ["label", "card_help", "help"])
                    if (o[text]) o[text] = o[text].replace(p.key, reply.key);
        }
        return fresh;
    }
    // Any installed page, whichever window its settings are in.
    function known(id) {
        return pages.find(p => p.id === id) || elsewhere.find(p => p.id === id);
    }
    // Asks its owner once.
    function ask(p) {
        if (!p?.facts_pending || p.facts_requested) return;
        p.facts_requested = true;
        refreshFacts(p, generation);
    }
    function load(init, resetKey = "", done) {
        const request = ++loadRequest;
        run(["model", "--structure"].concat(windowed), r => {
            if (request !== loadRequest) {
                if (done) done();
                return;
            }
            if (!r.ok) {
                status = r.error;
                if (done) done();
                return;
            }
            // After reset or undo, follow the value the owner restored.
            const old = page.id, key = option.key, value = resetKey === token ? undefined : choice.value;
            if (ridingDeck.name !== r.riding_deck?.name) {
                // Never replay an old per-Deck edit into another theme.
                const ride = history[rideId];
                history = ride?.savedDeck === r.riding_deck?.name ? {[rideId]: ride} : {};
                if (partialDeck !== r.riding_deck?.name) partialDeck = "";
            }
            ridingDeck = r.riding_deck || {};
            homeHighlights = r.home_highlights || [];
            const unread = p => Object.assign(p, {facts_pending: !!p.reads});
            pages = (r.pages || []).map(unread);
            elsewhere = (r.elsewhere || []).map(unread);
            absent = r.absent || [];
            for (const p of pages) { fitting.carry(p); fitting.redress(p); }
            palette = r.palette || {};
            face = r.font || "Inter";
            calm = !!r.less_motion;
            const wanted = init ? Quickshell.env("STUDIO_PAGE") : old;
            const p = pages.find(x => x.id === wanted) || pages[0] || {};
            if (wanted && wanted !== p.id)
                status = "Page unavailable: " + wanted;
            const k = init ? Quickshell.env("STUDIO_KEY") || Quickshell.env("STUDIO_TEST_KEY") : key;
            choose(p, options(p).find(o => o.key === k) || firstOption(p), init ? testValue() : value);
            if (init && k && wanted === p.id && option.key !== k && sought !== k)
                status = "Setting unavailable: " + k;
            if (init && p.after_try?.status)
                recover(p);
            if (init)
                search.text = Quickshell.env("STUDIO_TEST_SEARCH") || "";
            generation++;
            loadingChoices = {};
            providers = [];
            providerJobs = 0;
            queueProviders();
            if (done) done();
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
        for (const p of search.filtering ? pages : showroom ? [] : [page]) {
            ask(p);
        }
        const queue = [];
        for (const p of pages)
            for (const o of options(p)) {
                const id = rowId(p, o), featured = featuredProviders.indexOf(p.id + "." + o.key);
                const wanted = search.filtering || adaptiveView.searching || (showroom ? featured >= 0 : p.id === page.id);
                // A shelf of another setting has nothing of its own to read.
                if (!o.choices_from || o.opens || !wanted || o.providerDone || loadingChoices[id])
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
    onShowroomChanged: {
        if (showroom)
            stopAudition();
        providerSchedule.restart();
    }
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
                    choose(p, o, deckPicker ? o.current : choice.value ?? Quickshell.env("STUDIO_TEST_VALUE"));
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
            value: o.undo_value ?? active,
            source: o.source
        };
    }
    // A saved shared choice can differ from the active deck override.
    function sharedChoice(o) {
        return o.scope === "all-decks" && o.type === "choice" && o.inherited_default !== undefined;
    }
    readonly property bool cursorLooks: page.id === "fit" && option.key === "look" && sharedChoice(option)
    readonly property bool cursorSizes: page.id === "fit" && option.key === "size" && sharedChoice(option)
    readonly property bool cursorGallery: cursorLooks || cursorSizes
    // Fit renders the Files sample and a comparison strip in one 640 x 360 image.
    // Use the five pictures as the actual controls instead of repeating the strip.
    function sizeSample(value) {
        const i = [32, 48, 64, 72, 96].indexOf(value);
        return cursorSizes && i >= 0 ? Qt.rect(128 * i + 12, 208, 104, 104) : Qt.rect(0, 0, 0, 0);
    }
    readonly property bool cursorDraft: cursorGallery && (choiceDraft || choice.value !== option.current)
    function cancelCursorPreview() {
        if (spin)
            finishSpin(false);
        choose(page, option);
    }
    readonly property string settingNotice: {
        if (!cursorGallery)
            return option.notice || "";
        if (hoverChoice || spin || choiceDraft || shown.value !== option.current) {
            const caption = option.key === "size" ? shown.value + " px" : shown.label || shown.value;
            const note = option.current_deck_pick || (hoverChoice ? "Select to try it." : "Save makes it your shared choice.");
            return "Previewing " + caption + ". " + note;
        }
        if (!option.current_deck_pick) {
            const label = cursorSizes ? option.current + " px" : shown.label || option.current;
            return option.inherited_default ? "Using " + label + ". No shared choice."
                : "Using your shared choice of " + label + ".";
        }
        const line = history[token] && option.after_save ? option.after_save : option.notice;
        return line + (option.follow_hint ? "\n" + option.follow_hint : "");
    }
    signal defaultsRestored(string pageId)
    signal jobStarted(string pageId)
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
        const rules = p.id === "drip" && o.key === "per_app";
        const arcade = p.id === "arcade" && ["set", "unset"].includes(op);
        const gameSounds = arcade && o.key === "arcade.sound";
        const singleSound = arcade && ["arcade.survivors.sound", "arcade.cartridges.sound"].includes(o.key);
        // A button that opens another page is a move. Waiting for that window would hold this one.
        if (op === "action" && o.argv?.[0] === "bro" && ["studio", "toggles"].includes(o.argv[1])) {
            adaptiveView.launch(o.argv.slice(1));
            return;
        }
        stopAudition();
        const ride = p.id === "longboard" && o.key === "name" && op === "set";
        const prior = snapshot(p, o);
        pending = Object.assign({}, pending, {
            [id]: true
        });
        const args = [op, p.id];
        if (op === "defaults")
            args.push(...windowed);
        else
            args.push(o.key);
        if (op === "set")
            args.push(JSON.stringify(value));
        if (gameSounds && !undoing)
            args.push("--expected-sound=" + o.arcade_sound_state);
        if (message)
            args.push("--confirmed");
        if (ride || rules || (deckBound(p, o) && ["set", "unset"].includes(op)))
            args.push("--expected-deck", ridingDeck.name || "");
        const finish = () => pending = Object.assign({}, pending, {[id]: false});
        run(args, r => {
            mark(p, o, r.ok ? "" : r.error);
            if (ride) {
                // A failed hook can follow a successful save. Keep the previous Deck
                // available for Undo, including across a retry of the same ride.
                if (r.saved) {
                    partialDeck = r.partial ? value : "";
                    const next = Object.assign({}, history);
                    if (undoing) delete next[id];
                    else if (value !== prior.value && prior.value)
                        next[id] = Object.assign({}, prior, {savedDeck: value});
                    history = next;
                }
                load(false, id, finish);
                return;
            }
            if (gameSounds && !r.ok) {
                // Another writer may have changed a game since this page was read.
                load(false, id, () => {
                    const current = options(pages.find(x => x.id === p.id) || {}).find(x => x.key === o.key);
                    if (history[id] && history[id].value.expected !== current?.arcade_sound_state) {
                        const next = Object.assign({}, history);
                        delete next[id];
                        history = next;
                    }
                    finish();
                });
                return;
            }
            if (!r.ok && args.includes("--expected-deck")) {
                // The Deck may have changed since this page was read.
                load(false, id, finish);
                return;
            }
            // Compare follow-up edits with the saved choices, even on a slow reload.
            const waitForReadback = rules || gameSounds || singleSound || (p.id === "topshelf" && op !== "action");
            if (!waitForReadback || !r.ok) finish();
            if (r.ok && op === "defaults") defaultsRestored(p.id);
            if (r.ok && ["set", "unset"].includes(op)) {
                const next = Object.assign({}, history);
                // The all-games switch replaces both overrides. An independent
                // edit must never leave a group Undo that can erase that edit.
                if (gameSounds)
                    for (const key of ["arcade.survivors.sound", "arcade.cartridges.sound"])
                        delete next[rowId(p, {key})];
                if (singleSound)
                    delete next[rowId(p, {key: "arcade.sound"})];
                if (o.window_group)
                    for (const sibling of options(p))
                        if (sibling.window_group === o.window_group && sibling.key !== o.key)
                            delete next[rowId(p, sibling)];
                if (undoing)
                    delete next[id];
                else {
                    // Keep the original restore point but move the last edit
                    // to the end, even when the user revisits a control.
                    const restore = rules ? prior : next[id] || prior;
                    delete next[id];
                    // The group receipt includes absent keys. Even a previously
                    // inherited master must restore the exact three assignments.
                    next[id] = r.sound_undo ? {value: r.sound_undo} : restore;
                }
                history = next;
            }
            if (r.ok && o.map_target === "output") {
                const stored = options(p).find(entry => entry.key === o.key);
                if (stored) stored.source = "pending";
                if (page.id === p.id && option.key === o.key)
                    option = Object.assign({}, option, {source: "pending"});
            }
            if (op === "action") {
                if (r.job_started)
                    jobStarted(p.id);
                else if (r.ok)
                    status = String(r.output || "Done.").slice(0, 360);
                load(false);
            } else if (r.ok) {
                const follow = (undoing || op === "unset") && o.inherited_default !== undefined;
                load(false, follow || (op === "set" && sharedChoice(o)) ? id : "", waitForReadback ? finish : undefined);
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
        requested: !app.appRules && !app.showroom && !app.numericOption && !app.option.sound_control && !app.guestDraws
        candidate: {
            if (["pool", "multi", "order"].includes(app.option.type))
                return (app.hoverChoice || app.choiceDraft) && app.shown.value !== undefined
                    ? app.selectedValue(app.shown.value) : (app.option.current ?? null);
            if (app.option.type === "map") return app.option.current || {};
            if (app.option.type === "text")
                return (rangeLoader.item?.candidateText ?? app.option.current) || (app.option.empty_is_value ? "" : undefined);
            return app.shown.value === undefined ? app.option.current : app.shown.value;
        }
    }
    // The page's own program draws the choice: a still of it would be made for nobody.
    property bool guestDraws: false
    onGuestDrawsChanged: if (!guestDraws) mediaDelay.restart()
    readonly property var preview: shown.preview || option.preview || ({})
    readonly property string silentCaption: soundVolume && soundLevel === 0 ? "Boombox volume is zero." : (shown.silent_reason || soundPreview.silent_reason || "")
    readonly property string still: silentCaption ? localUrl(option.preview?.image || rootPath + "/boombox/customize/silent-cue.webp") : (choiceRenderer.image || localUrl(renderImage || soundPreview.image || shown.waveform?.image || preview.idle || preview.image))
    readonly property string loop: option.can_render_candidate && ["multi", "order", "pool"].includes(option.type)
        ? "" : localUrl(preview.loop || preview.anim || preview.animation)
    readonly property bool choiceCanTry: !option.sound_control && choice.try !== false && !choice.silent_reason && !(shown.value === choice.value && soundPreview.silent_reason) && (option.can_try || option.can_audition || !!loop)
    function startSpin() {
        if (option.can_audition) {
            audition();
            return;
        }
        if (spin || !choiceCanTry || (cursorLooks && choice.value === option.current))
            return;
        const p = page, o = option, v = choice.value === undefined ? o.current : choice.value;
        hoverChoice = null;
        tries++;
        spin = {
            p: p,
            o: o,
            v: v,
            prior: snapshot(p, o),
            local: !o.can_try
        };
        spinDeadline.restart();
        if (spin.local) {
            demo.visible = true;
            return;
        }
        const tryArgs = ["try", p.id, o.key, JSON.stringify(v ?? null)];
        if (deckBound(p, o))
            tryArgs.push("--expected-deck", ridingDeck.name || "");
        spinJob = run(tryArgs, r => {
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
    // A per-Deck edit names the Deck this page was read on (the model's deck_bound pages).
    function deckBound(p, o) {
        return !!o.deck_bound && o.scope === "deck";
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
                load(false, sharedChoice(s.o) ? id : "");
            }
            if (done)
                done();
        });
    }
    Component.onCompleted: load(true)
    component Caption: Text {
        Accessible.role: Accessible.StaticText
        Accessible.name: text
        Accessible.ignored: { if (!text) return true; for (let p = parent; p; p = p.parent) if (p instanceof AbstractButton) return true; return false }  // a control says its own
        color: app.dim
        font.family: app.face
        font.pixelSize: 12
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }
    component ButtonFace: Button {
        id: btn
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        property bool picked: false
        property bool emphatic: false
        property bool previewed: false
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
            border.color: btn.visualFocus ? app.accent : btn.previewed ? app.ink
                : btn.picked ? app.accent : Qt.lighter(app.panel, 1.65)
            border.width: btn.previewed ? 2 : 1
        }
        opacity: enabled ? 1 : 0.48
    }
    component CursorAction: ButtonFace {
        opacity: enabled ? 1 : 0.72
        background: Rectangle {
            radius: 4
            color: parent.emphatic ? app.accent : parent.hovered && parent.enabled ? Qt.lighter(app.panel, 1.3) : "transparent"
            border.color: parent.visualFocus ? app.accent : parent.enabled ? app.dim : "transparent"
        }
    }
    // A normal tiled window. Quickshell's own type can leave a part of it clear of the compositor's blur.
    FloatingWindow {
        id: win
        readonly property bool active: winRoot.Window.active
        readonly property Item activeFocusItem: winRoot.Window.activeFocusItem
        // The toolkit's own window, inside Quickshell's.
        readonly property var surface: winRoot.Window.window
        function close() { surface.close() }
        title: adaptiveView.toggles ? "BrOS Toggles" : "BrOS Studio"
        implicitWidth: Math.min(1280, screen?.width ?? 1280)
        implicitHeight: Math.min(760, (screen?.height ?? 792) - 32)
        minimumSize: Qt.size(app.adaptive ? 560 : 800, 520)
        // The page paints its own ground, except where it opens on the desktop.
        color: app.adaptive ? "transparent" : app.base
        BackgroundEffect.blurRegion: Region {
            width: win.width
            height: win.height
            Region {
                readonly property rect gap: adaptiveView.mirror
                x: gap.x; y: gap.y; width: gap.width; height: gap.height
                intersection: Intersection.Subtract
            }
        }
        onWidthChanged: report.restart()
        onHeightChanged: report.restart()
        Item { id: winRoot; anchors.fill: parent }
        Connections {
            target: winRoot.Window.window
            function onClosing(e) {
                if (pending[rideId]) {
                    e.accepted = false;
                    return;
                }
                stopAudition();
                demoSession.close();
                if (spin && !closing) {
                    e.accepted = false;
                    closing = true;
                    finishSpin(false, () => Qt.quit());
                } else if (!closing && fittingRoom.finish(() => Qt.quit())) {
                    e.accepted = false;
                    closing = true;
                } else
                    Qt.quit();
            }
        }
        StudioView {
            id: adaptiveView
            anchors.fill: parent
            visible: app.adaptive
            studio: app
            live: demoSession
            covered: confirmDialog.visible || resetDialog.visible || adaptiveView.editor.askingAboutDeck
            onRefreshRequested: providerSchedule.restart()
            onImportRequested: files.open()
            onDefaultsRequested: resetDialog.open()
            onExitRequested: win.close()
        }
        Shortcut {
            sequence: "/"
            enabled: !adaptiveView.editor.askingAboutDeck && !search.activeFocus && !(win.activeFocusItem instanceof TextInput)
            onActivated: app.adaptive ? adaptiveView.search() : search.forceActiveFocus()
        }
        Shortcut {
            sequence: "Space"
            autoRepeat: false
            enabled: !app.adaptive && !showroom && !search.filtering && !search.activeFocus && !(win.activeFocusItem instanceof TextInput) && !spin && (option.can_try || option.can_audition || !!loop)
            onActivated: startSpin()
        }
        Shortcut {
            sequence: "Return"
            enabled: (!app.adaptive || adaptiveView.detail) && !showroom && !search.filtering && !(win.activeFocusItem instanceof TextInput) && (choicesGrid.activeFocus || choicesGrid.currentItem?.activeFocus || !!spin)
            onActivated: keepChoice()
        }
        Shortcut {
            sequence: "Ctrl+F"
            enabled: !adaptiveView.editor.askingAboutDeck
            onActivated: app.adaptive ? adaptiveView.search() : search.forceActiveFocus()
        }
        Shortcut {
            sequence: "Escape"
            enabled: !(option.map_target === "output" && rangeLoader.item?.adding)
                && !adaptiveView.editor.rules?.choosing && !adaptiveView.editor.askingAboutDeck
            onActivated: {
                if (app.playingSound)
                    app.stopAudition();
                else if (app.adaptive)
                    adaptiveView.back();
                else if (search.text)
                    search.clear();
                else if (cursorGallery && (spin || cursorDraft))
                    cancelCursorPreview();
                else if (spin || history[token])
                    revertOption();
                else
                    win.close();
            }
        }
        ColumnLayout {
            visible: !app.adaptive || (adaptiveView.detail && !app.appRules)
            anchors.fill: parent
            anchors.margins: win.width < 1050 ? 14 : 24
            anchors.topMargin: app.adaptive ? adaptiveView.detailY : anchors.margins
            anchors.leftMargin: anchors.margins + (app.adaptive ? adaptiveView.detailX : 0)
            spacing: 12
            RowLayout {
                visible: !app.adaptive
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
                    readonly property bool filtering: !!text.trim()
                    onFilteringChanged: if (filtering) app.stopAudition()
                    // A stable ID keeps the preview while the pointer travels to Open setting
                    // or a provider replaces the result objects with fresh saved values.
                    property string selectedId: ""
                    readonly property var result: {
                        const rows = filtering ? rowList.nextModel : [];
                        return (selectedId && rows.find(row => rowId(row.p, row.o) === selectedId)) || rows[0] || null;
                    }
                    function moveResult(by) {
                        if (!result)
                            return;
                        const rows = rowList.nextModel;
                        const at = Math.max(0, Math.min(rows.length - 1, rows.indexOf(result) + by));
                        selectedId = rowId(rows[at].p, rows[at].o);
                        rowList.positionViewAtIndex(at, ListView.Contain);
                    }
                    Keys.onDownPressed: moveResult(1)
                    Keys.onUpPressed: moveResult(-1)
                    function matchingChoice(o) {
                        const q = Nav.searchKey(text);
                        return q && (o.choices || []).find(c => Nav.searchKey([c.label, c.value].join(" ")).includes(q));
                    }
                    function openResult(row) {
                        if (!row)
                            return;
                        const match = matchingChoice(row.o);
                        home = false;
                        clear();
                        onePage.arrival = row.o.key;
                        choose(row.p, row.o, match ? match.value : undefined);
                        const section = row.p.sections.find(s => s.options?.includes(row.o));
                        if (section && collapsed[section.title])
                            collapsed = Object.assign({}, collapsed, { [section.title]: false });
                        rowList.revealId = rowId(row.p, row.o);
                        Qt.callLater(rowList.refreshModel);
                        const index = rail.model?.findIndex(entry => entry.p.id === row.p.id) ?? -1;
                        if (index >= 0)
                            rail.positionViewAtIndex(index, ListView.Contain);
                        if (row.p.after_try?.status)
                            recover(row.p);
                    }
                    onTextChanged: {
                        selectedId = "";
                        providerSchedule.restart();
                    }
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
                    onAccepted: if (filtering) openResult(result)
                }
            }
            Rectangle {
                visible: !app.adaptive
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
                    visible: !app.adaptive
                    Layout.preferredWidth: Math.min(164, Math.max(128, win.width * 0.14))
                    Layout.fillHeight: true
                    clip: true
                    spacing: 2
                    readonly property string scrollKey: search.filtering ? "results" : "pages"
                    property string shownKey: ""
                    property var positions: ({})
                    // Handing a list its rows copies every page they hold. Only the older layout shows this one.
                    readonly property var nextModel: app.adaptive ? [] : Nav.sorted(pages).map(p => ({
                                p: p,
                                group: Nav.info(p)[0]
                            }))
                    function refreshModel() { syncView(rail); }
                    onScrollKeyChanged: Qt.callLater(refreshModel)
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
                        leftPadding: win.width < 1050 ? 5 : 9
                        rightPadding: leftPadding
                        Accessible.name: entry[1] + (entry[2] ? ", " + entry[2] : "")
                        picked: !showroom && (search.filtering ? search.result?.p.id : page.id) === modelData.p.id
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
                                visible: win.width >= 1050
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
                                    font.weight: Font.DemiBold
                                    fontSizeMode: Text.HorizontalFit
                                    minimumPixelSize: 12
                                    color: area.picked ? app.accent : app.ink
                                    font.pixelSize: 14
                                    Layout.fillWidth: true
                                }
                                Caption {
                                    text: area.entry[2]
                                    fontSizeMode: Text.HorizontalFit
                                    minimumPixelSize: 10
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
                    active: showroom && !app.adaptive
                    sourceComponent: Component {
                        Showroom {
                            studio: app
                            onBrowse: pageId => openPage(pageId)
                        }
                    }
                }
                Loader {
                    id: onePage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    active: !app.adaptive && !showroom && !search.filtering && !!page.one_page
                    visible: active
                    readonly property var studio: app
                    sourceComponent: P.OnePage { app: onePage.studio; onDefaultsRequested: resetDialog.open() }
                    property string arrival: Quickshell.env("STUDIO_KEY") || ""
                    onLoaded: { item.arrival = arrival; arrival = ""; item.forceActiveFocus(); }
                }
                ColumnLayout {
                    visible: !app.adaptive && !showroom && !onePage.active
                    Layout.maximumWidth: Math.min(win.width * 0.225, 335)
                    Layout.preferredWidth: Layout.maximumWidth
                    Layout.fillHeight: true
                    spacing: 10
                    Caption {
                        Layout.fillWidth: true
                        text: search.filtering ? "Search results" : Nav.info(page)[1]
                        font.pixelSize: win.width < 1050 ? 23 : 31
                        font.weight: Font.DemiBold
                        minimumPixelSize: 15
                        fontSizeMode: Text.HorizontalFit
                        color: app.ink
                    }
                    Caption {
                        Layout.fillWidth: true
                        Layout.topMargin: -10
                        visible: !!text
                        text: search.filtering ? "" : Nav.info(page)[2]
                        font.pixelSize: 13
                    }
                    Caption {
                        id: savedLegend
                        Layout.fillWidth: true
                        visible: !!text
                        text: {
                            revision;
                            if (search.filtering || !options(page).some(o => o.show_saved_choice))
                                return "";
                            if (page.facts_pending)
                                return "Reading your saved choices…";
                            return !page.fact_error && options(page).some(o => o.show_saved_choice && o.changed_from_default && Nav.currentChoice(o))
                                ? "●  Different from default" : "";
                        }
                        color: page.facts_pending ? app.ink : app.accent
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                        elide: Text.ElideNone
                    }
                    ListView {
                        id: rowList
                        Layout.fillHeight: true
                        Layout.fillWidth: true
                        clip: true
                        // Collapsed rows still contribute ListView spacing. Keep the first
                        // section visible when the compact Boot page otherwise barely scrolls.
                        spacing: page.id === "boot" && height < 450 ? 2 : 4
                        readonly property string scrollKey: search.text.trim() ? "search:" + search.text.trim().toLowerCase() : page.id || ""
                        property string shownKey: ""
                        property var positions: ({})
                        readonly property var nextModel: {
                            revision;
                            return app.adaptive ? [] : rows(search.text);
                        }
                        // Providers may refresh more than once after opening a deep result.
                        // Keep it visible until the user starts scrolling or chooses another setting.
                        property string revealId: ""
                        onMovementStarted: revealId = ""
                        function refreshModel() {
                            const atStart = scrollKey !== shownKey ? !positions[scrollKey]?.[1] : atYBeginning;
                            syncView(rowList);
                            if (atStart)
                                positionViewAtBeginning();
                            if (revealId) {
                                if (search.filtering || app.token !== revealId) {
                                    revealId = "";
                                    return;
                                }
                                const index = model.findIndex(r => rowId(r.p, r.o) === revealId);
                                if (index >= 0) {
                                    currentIndex = index;
                                    positionViewAtIndex(index, ListView.Center);
                                    forceLayout();
                                }
                            }
                        }
                        onNextModelChanged: Qt.callLater(refreshModel)
                        // Snapping to the first row scrolls its section label above the viewport.
                        snapMode: ListView.NoSnap
                        section.property: "section"
                        section.delegate: ButtonFace {
                            required property string section
                            id: sectionHeader
                            readonly property bool result: search.filtering
                            readonly property var entry: result ? Nav.info(pages.find(p => p.id === section) || {}) : []
                            text: result ? entry[1] : (sectionClosed(section) ? "▸  " : "▾  ") + section.toUpperCase()
                            Accessible.name: result && entry[2] ? text + ", " + entry[2] : text
                            width: rowList.width
                            height: result ? 42 : 26
                            topPadding: 0
                            bottomPadding: 0
                            contentItem: ColumnLayout {
                                spacing: 0
                                Caption {
                                    Layout.fillWidth: true
                                    text: sectionHeader.text
                                    font.letterSpacing: sectionHeader.result ? 0 : 1
                                    font.weight: sectionHeader.result ? Font.DemiBold : Font.Normal
                                    font.pixelSize: sectionHeader.result ? 15 : 12
                                    color: sectionHeader.result ? app.ink : app.dim
                                }
                                Caption {
                                    Layout.fillWidth: true
                                    visible: !!text
                                    text: sectionHeader.result ? sectionHeader.entry[2] : ""
                                    font.pixelSize: 11
                                }
                            }
                            background: Item {}
                            onClicked: {
                                if (result)
                                    openPage(section);
                                else
                                    collapsed = Object.assign({}, collapsed, {
                                        [section]: !collapsed[section]
                                    });
                            }
                        }
                        delegate: ButtonFace {
                            id: settingRow
                            hoverEnabled: true
                            required property var modelData
                            // Never present a fallback as a saved choice while its owner is unavailable.
                            readonly property bool waitingForSaved: {
                                revision;
                                return !!modelData.o.show_saved_choice && (!!modelData.p.facts_pending
                                    || !!modelData.p.fact_error || !Nav.currentChoice(modelData.o));
                            }
                            readonly property string savedLabel: {
                                revision;
                                return waitingForSaved ? "" : Nav.currentLabel(modelData.o);
                            }
                            property var current: {
                                revision;
                                return waitingForSaved ? null : Nav.currentChoice(modelData.o);
                            }
                            width: ListView.view.width
                            visible: !sectionClosed(modelData.section)
                            height: visible ? 41 : 0
                            picked: search.filtering ? !!search.result && rowId(search.result.p, search.result.o) === rowId(modelData.p, modelData.o)
                                : modelData.p.id === page.id && modelData.o.key === option.key
                            readonly property bool shortLabel: width < 250 && !search.filtering && !!modelData.o.short_label
                            contentItem: RowLayout {
                                spacing: 5
                                Rectangle {
                                    width: 5
                                    height: 5
                                    radius: 3
                                    color: app.accent
                                    visible: {
                                        revision;
                                        return !settingRow.waitingForSaved && !!modelData.o.changed_from_default;
                                    }
                                }
                                Image {
                                    source: localUrl(settingRow.current?.preview?.image)
                                    visible: !!source.toString() && (!search.filtering || settingRow.width >= 220)
                                    Layout.preferredWidth: 27
                                    Layout.preferredHeight: 21
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                }
                                Caption {
                                    Layout.fillWidth: true
                                    color: settingRow.picked ? app.accent : app.ink
                                    wrapMode: search.filtering ? Text.Wrap : Text.NoWrap
                                    maximumLineCount: search.filtering ? 2 : 1
                                    text: (errors[rowId(modelData.p, modelData.o)] ? "! " : "")
                                        + Nav.label(settingRow.shortLabel ? modelData.o.short_label : modelData.o.label || modelData.o.key)
                                }
                                Caption {
                                    Layout.maximumWidth: settingRow.width * (settingRow.shortLabel ? 0.47 : 0.34)
                                    visible: !search.filtering || settingRow.width >= 275
                                    text: settingRow.savedLabel
                                }
                            }
                            ToolTip.visible: hovered
                            ToolTip.text: [Nav.label(modelData.o.label), settingRow.savedLabel].filter(Boolean).join(" · ")
                            function previewResult() {
                                if (search.filtering)
                                    search.selectedId = rowId(modelData.p, modelData.o);
                            }
                            onHoveredChanged: if (hovered) previewResult()
                            onVisualFocusChanged: if (visualFocus) previewResult()
                            onClicked: {
                                if (search.filtering)
                                    search.openResult(modelData);
                                else
                                    choose(modelData.p, modelData.o);
                            }
                        }
                        ScrollBar.vertical: ScrollBar {}
                    }
                    Caption {
                        visible: search.filtering && !rowList.count
                        text: "No matching options"
                        Layout.fillWidth: true
                    }
                    ButtonFace {
                        visible: !search.filtering && !!page.drop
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
                        visible: !search.filtering && !!page.id
                        onClicked: resetDialog.open()
                        Layout.fillWidth: true
                    }
                }
                // Searching is read-only. Keep the draft intact until a result is opened.
                Rectangle {
                    id: resultPane
                    visible: search.filtering
                    Layout.minimumWidth: win.width * 0.48
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: app.panel
                    radius: 8
                    readonly property var row: visible ? search.result : null
                    readonly property var entry: Nav.info(row?.p || {})
                    readonly property var sample: {
                        revision;
                        const o = row?.o || {};
                        const choice = search.matchingChoice(o) || Nav.currentChoice(o);
                        return choice?.preview || o.preview || {};
                    }
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: win.width < 1050 ? 14 : 20
                        spacing: 6
                        Caption {
                            Layout.fillWidth: true
                            text: resultPane.row ? resultPane.entry[1] : "No results"
                            color: app.ink
                            font.pixelSize: win.width < 1050 ? 22 : 27
                            font.weight: Font.DemiBold
                        }
                        Caption {
                            Layout.fillWidth: true
                            text: resultPane.entry[2]
                            visible: !!text
                            font.pixelSize: 14
                        }
                        Item {
                            Layout.fillHeight: true
                            Layout.fillWidth: true
                            Image {
                                id: resultArt
                                anchors.fill: parent
                                source: app.localUrl(resultPane.sample.idle || resultPane.sample.image)
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                            }
                            Caption {
                                anchors.centerIn: parent
                                visible: resultArt.status !== Image.Ready
                                text: G.g(resultPane.row ? resultPane.entry[3] : "search")
                                color: app.accent
                                font.family: "Symbols Nerd Font Mono"
                                font.pixelSize: Math.min(68, Math.max(20, parent.height / 2))
                            }
                        }
                        Caption {
                            Layout.fillWidth: true
                            text: resultPane.row?.o.label || "Try a different search."
                            textFormat: Text.PlainText
                            font.pixelSize: 18
                            color: app.ink
                            wrapMode: Text.Wrap
                        }
                        Caption {
                            Layout.fillWidth: true
                            text: resultPane.row?.o.help || ""
                            textFormat: Text.PlainText
                            visible: !!text
                            wrapMode: Text.Wrap
                            maximumLineCount: 4
                        }
                        ButtonFace {
                            id: openSetting
                            text: "Open setting"
                            visible: !!resultPane.row
                            onClicked: search.openResult(resultPane.row)
                        }
                    }
                }
                Rectangle {
                    id: stage
                    visible: !showroom && !search.filtering && !onePage.active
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
                            // What is typed or picked stays in view, under a picture that leaves room for it.
                            readonly property real pictureRoom: (revision, app.adaptive) && (option.type === "text" || !!option.choices?.length)
                                ? Math.max(120, height - 210) : Infinity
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
                                                "all-decks": cursorLooks ? "" : page.id === "fit" ? "Shared preference" : "Every deck",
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
                                Image {
                                    visible: cursorSizes
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Math.min(196, stageScroll.width * 196 / 640)
                                    source: cursorSizes ? app.still : ""
                                    sourceClipRect: Qt.rect(0, 0, 640, 196)
                                    fillMode: Image.PreserveAspectFit
                                    Accessible.name: "Rainbow sample in Files"
                                }
                                PreviewFrame {
                                    id: frame
                                    Layout.fillWidth: true
                                    visible: !cursorSizes && option.map_target !== "output" && (!numericOption || soundVolume) && !liveFrame.visible && option.type !== "readonly"
                                    // Keep the cursor's shared choice and the effective Deck choice in view together.
                                    Layout.preferredHeight: cursorLooks
                                        ? Math.max(125, Math.min(stageScroll.width * 9 / 16, stageScroll.height - choicesGrid.implicitHeight - 78))
                                        : stageScroll.width * 9 / 16
                                    Layout.maximumHeight: app.adaptive && option.type === "map" && option.map_target !== "output"
                                        ? Math.max(80, stageScroll.height - 318) : stageScroll.pictureRoom
                                    Rectangle {
                                        anchors.fill: parent
                                        color: cursorLooks ? app.panel : app.base
                                        z: 1
                                        opacity: spin ? (cursorLooks ? 1 : 0.65) : 0
                                    }
                                    Rectangle {
                                        id: demo
                                        z: 2
                                        visible: false
                                        focus: visible
                                        anchors.fill: parent
                                        anchors.margins: cursorLooks ? 0 : Math.max(10, parent.width * 0.045)
                                        anchors.leftMargin: cursorLooks ? Math.max(0, (frame.width - frame.height * 16 / 9) / 2) : Math.max(10, parent.width * 0.045)
                                        anchors.rightMargin: anchors.leftMargin
                                        radius: 6
                                        color: app.base
                                        border.color: app.accent
                                        border.width: 2
                                        MotionPreview {
                                            anchors.margins: 3
                                            movie: loop
                                            requested: demo.visible
                                            fillMode: cursorLooks ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                                        }
                                        onVisibleChanged: if (!visible && win.visible)
                                            frame.forceActiveFocus()
                                    }
                                    studio: app
                                    caption: silentCaption || (typeof preview === "string" ? preview.replace(/^none:\s*/, "") : Nav.label(shown.label || option.label))
                                    audition: app.playingSound || app.canPlaySound
                                    playingSound: app.playingSound
                                    durationMs: app.soundPreview.duration_ms || app.shown.waveform?.duration_ms || 1500
                                    onPlay: app.audition()
                                }
                                Image {
                                    id: liveFrame
                                    property string readySubject: ""
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: stageScroll.width * 9 / 16
                                    Layout.maximumHeight: stageScroll.pictureRoom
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
                                GridLayout {
                                    columns: option.show_saved_choice ? 1 : 2
                                    rowSpacing: 2
                                    Layout.fillWidth: true
                                    visible: option.map_target !== "output"
                                    Caption {
                                        text: {
                                            if (cursorSizes) return "";
                                            const label = Nav.label(shown.label);
                                            if (page.id === "boot" && option.type === "choice") {
                                                if (shown.value === option.current && option.inherited_default !== undefined)
                                                    return label + " (" + (option.inherited_default ? option.reset_origin : "yours") + ")";
                                                if (shown.pick) return label + " · ★ Recommended";
                                            }
                                            if (option.type !== "choice" || !option.show_saved_choice)
                                                return [label, shown.pick ? "★ BrOS pick" : "", shown.opt_in ? "Opt-in" : ""].filter(Boolean).join(" · ");
                                            const saved = Nav.currentChoice(option);
                                            if (page.facts_pending || page.fact_error || !saved)
                                                return "Preview · " + label;
                                            if (shown.value !== choice.value)
                                                return "Preview · " + label + " · Saved " + Nav.label(saved.label);
                                            return shown.value === option.current ? "Saved · " + label
                                                : "Unsaved · " + Nav.label(saved.label) + " → " + label;
                                        }
                                        visible: !!text
                                        font.pixelSize: 15
                                        color: app.ink
                                        Layout.maximumWidth: stageScroll.width * (option.show_saved_choice ? 1 : 0.55)
                                        wrapMode: option.show_saved_choice ? Text.Wrap : Text.NoWrap
                                        elide: option.show_saved_choice ? Text.ElideNone : Text.ElideRight
                                    }
                                    Caption {
                                        Layout.fillWidth: true
                                        color: option.show_saved_choice || cursorSizes ? app.ink : app.dim
                                        wrapMode: option.show_saved_choice || cursorSizes ? Text.Wrap : Text.NoWrap
                                        elide: option.show_saved_choice || cursorSizes ? Text.ElideNone : Text.ElideRight
                                        text: cursorSizes ? "Rainbow sample. Try bro cursor size 56 with any number from 16 to 128."
                                            : soundVolume ? "Volume tick at " + soundLevel + "% of its reference level"
                                            : soundPreview.cue_name ? "Previewing " + soundPreview.cue_name + " from this folder."
                                            : option.sound_control === "custom" && !option.draft_audition && soundPreview.image && soundValue !== option.current
                                                ? "Save this sound to hear it." : shown.help || option.help || ""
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
                                    readonly property int lookColumns: width >= 410 ? 5 : width >= 325 ? 4 : 3
                                    implicitHeight: cursorGallery ? Math.ceil(count / lookColumns) * cellHeight : 0
                                    Layout.preferredHeight: cursorGallery ? implicitHeight : stripTiles ? 82 : tiles ? 60 : Math.min(108, contentHeight)
                                    flow: tiles && !cursorGallery ? GridView.FlowTopToBottom : GridView.FlowLeftToRight
                                    visible: count > 0
                                    cellWidth: cursorGallery ? Math.floor(width / lookColumns)
                                        : width / Math.max(1, Math.floor(width / (stripTiles ? 160 : tiles ? 106 : 140)))
                                    cellHeight: cursorSizes ? Math.min(131, cellWidth + 24) : cursorLooks ? 64 : stripTiles ? 76 : tiles ? 55 : 36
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
                                        readonly property bool savedLook: cursorGallery && option.undo_value === modelData.value
                                        leftPadding: cursorGallery ? 3 : 10
                                        rightPadding: leftPadding
                                        Accessible.name: savedLook ? text + ", shared choice" : text
                                        picked: choice.value === modelData.value
                                        previewed: !!option.show_saved_choice && hoverChoice?.value === modelData.value && !picked
                                        ToolTip.visible: hovered && page.id === "boot" && !!modelData.pick
                                        ToolTip.text: "★ Recommended. The reset button shows the default."
                                        readonly property string movie: localUrl(modelData.preview?.loop || modelData.preview?.anim || modelData.preview?.animation)
                                        readonly property string strip: localUrl(modelData.preview?.strip)
                                        readonly property string detail: localUrl(modelData.preview?.detail)
                                        text: (modelData.pick ? "★  " : "") + (Array.isArray(option.current) && option.current.includes(modelData.value) ? "✓  " : "") + (cursorSizes ? modelData.value + " px" : Nav.label(modelData.label || modelData.value)) + (modelData.opt_in ? " · Opt-in" : "")
                                            + (option.show_saved_choice && option.default === modelData.value ? " (default)" : "")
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
                                                    anchors.rightMargin: tile.savedLook ? Math.min(parent.width / 2, sharedBadge.width) : 0
                                                    sourceClipRect: app.sizeSample(modelData.value)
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
                                                    anchors.rightMargin: tile.savedLook ? Math.min(parent.width / 2, sharedBadge.width) : 0
                                                    movie: tile.movie
                                                    requested: tile.hovered && !app.calm && !modelData.opt_in
                                                    suspended: spin
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                            }
                                            Caption {
                                                Layout.fillWidth: true
                                                text: tile.text
                                                font.pixelSize: 12
                                                fontSizeMode: cursorGallery ? Text.HorizontalFit : Text.FixedSize
                                                minimumPixelSize: 10
                                                color: tile.picked ? app.accent : app.ink
                                                horizontalAlignment: Text.AlignHCenter
                                            }
                                        }
                                        Rectangle {
                                            id: sharedBadge
                                            visible: tile.savedLook
                                            z: 5
                                            anchors.top: parent.top
                                            anchors.right: parent.right
                                            anchors.margins: 2
                                            width: sharedTag.implicitWidth + 7
                                            height: sharedTag.implicitHeight + 4
                                            radius: 3
                                            color: app.accent
                                            Caption {
                                                id: sharedTag
                                                anchors.centerIn: parent
                                                text: "Shared"
                                                font.pixelSize: 10
                                                color: app.base
                                                font.bold: true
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
                                Caption {
                                    Layout.fillWidth: true
                                    visible: !!text
                                    color: app.ink
                                    wrapMode: Text.Wrap
                                    elide: Text.ElideNone
                                    textFormat: Text.PlainText
                                    text: {
                                        if (page.id !== "boot" || option.type !== "choice" || !option.reset_target)
                                            return "";
                                        const pick = (option.choices || []).find(c => c.pick);
                                        if (!pick || pick.label === option.reset_target)
                                            return "";
                                        return "★ BrOS recommends " + Nav.label(pick.label)
                                            + ". Reset uses " + option.reset_target + " (" + option.reset_origin + ").";
                                    }
                                }
                                Loader {
                                    Layout.fillWidth: true
                                    id: rangeLoader
                                    active: !app.appRules
                                    sourceComponent: option.map_target === "output" ? outputEditor : option.type === "map" ? (Array.isArray(option.entries) && Array.isArray(option.values) ? fixedMapEditor : mapEditor) : option.type === "text" ? inputEditor : numericOption ? rangeEditor : option.type === "toggle" ? toggleEditor : null
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: !!text || cursorLooks
                            // Reserve the second line for the optional command across hover, try and save.
                            Layout.minimumHeight: cursorLooks ? Math.ceil(font.pixelSize * 2.95) : implicitHeight
                            wrapMode: Text.Wrap
                            color: app.ink
                            textFormat: Text.PlainText
                            text: errors[token] || choiceRenderer.error || (pending[token] ? (page.id === "boot"
                                ? "Applying boot settings. Rebuilding the startup image can take a minute or two."
                                : "Waiting for " + (page.title || "the component") + "…") : loadingChoices[token] ? "Loading choices…" : "") || page.fact_error || settingNotice || ((option.type && !["choice", "multi", "pool", "order", "map", "text", "slider", "number", "toggle", "action", "readonly"].includes(option.type)) ? "Set this with: " + option.manual_command : "")
                            font.pixelSize: 13
                        }
                        Flow {
                            Layout.fillWidth: true
                            visible: cursorGallery
                            spacing: 5
                            CursorAction {
                                visible: cursorLooks && choiceCanTry
                                enabled: !spin && !pending[token] && choice.value !== option.current
                                text: "Try it"
                                onClicked: startSpin()
                            }
                            CursorAction {
                                text: spin ? "Keep it" : "Save"
                                enabled: app.canKeepChoice
                                emphatic: enabled
                                onClicked: keepChoice()
                            }
                            CursorAction {
                                text: "Cancel preview"
                                enabled: (cursorDraft || !!spin) && !pending[token]
                                onClicked: cancelCursorPreview()
                            }
                            CursorAction {
                                text: "Undo"
                                enabled: !!history[token] && !spin && !pending[token]
                                onClicked: revertOption()
                            }
                            CursorAction {
                                text: "Clear shared choice"
                                enabled: !!option.can_unset && !option.inherited_default && !spin && !pending[token]
                                onClicked: write("unset")
                            }
                        }
                        Flow {
                            Layout.fillWidth: true
                            visible: !cursorGallery
                            spacing: 5
                            ButtonFace {
                                visible: !spin && ((!!option.choices_from && !!errors[token]) ||
                                                   (option.map_target === "output" && !!page.fact_error))
                                text: "Retry"
                                onClicked: deckPicker && partialDeck && partialDeck === option.current
                                    ? write("set", option.current) : load(false)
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
                                visible: !spin && !option.can_audition && choiceCanTry
                                text: "Try it"
                                onClicked: startSpin()
                            }
                            ButtonFace {
                                visible: !spin && !!option.can_set && choicesGrid.count > 0 && !rangeLoader.item?.typed
                                enabled: app.canKeepChoice
                                emphatic: enabled
                                opacity: enabled ? 1 : (page.id === "boot" || option.show_saved_choice) ? 0.8 : 0.48
                                text: ["pool", "multi", "order"].includes(option.type) ? (Array.isArray(option.current) && option.current.includes(choice.value) ? "Remove" : "Add") : "Save"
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
                                // When pinning the current deck choice, Reset already undoes this save.
                                // Retain Escape and the history for real local changes.
                                visible: !!history[token] && !spin && !(page.id === "boot"
                                    && option.inherited_default === false && undoUsesReset(option, history[token]))
                                text: "Undo"
                                onClicked: revertOption()
                            }
                            Caption {
                                visible: !!option.can_unset && !spin && !!option.inherited_default
                                text: option.unset_label || ""
                                color: app.ink
                                textFormat: Text.PlainText
                                font.pixelSize: 13
                                height: 34
                                Accessible.description: option.unset_description || ""
                            }
                            ButtonFace {
                                visible: !!option.can_unset && !spin && !option.inherited_default
                                enabled: !option.inherited_default && (option.map_target !== "output"
                                    || (!!rangeLoader.item?.ready && Object.keys(option.current || {}).length > 0))
                                text: option.unset_label || (option.map_target === "output" ? "Reset all displays" : "Deck default")
                                Accessible.description: option.unset_description || ""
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
                run(["apps"], r => { if (rules && r.ok) rules.apps = r.apps || []; });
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
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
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
            readonly property real candidate: slider.amount
            readonly property bool draftVolume: app.soundVolume && !!option.draft_audition
            Slider {
                id: slider
                Layout.fillWidth: true
                readonly property real home: Nav.place(option, Number(option.current ?? option.min ?? 0))
                readonly property real amount: Nav.at(option, value)
                from: option.stops ? 0 : option.min ?? 0
                to: option.stops ? option.stops.length - 1 : option.max ?? 100
                snapMode: Slider.SnapAlways
                stepSize: option.stops ? 1 : option.step || 1
                value: home
                onMoved: if (page.live_preview) demoSession.update(option.key, amount, false)
                onPressedChanged: if (!pressed && value !== home) {
                    if (page.live_preview) demoSession.update(option.key, amount, true);
                    else if (!parent.draftVolume) write("set", amount);
                }
                Keys.onReleased: event => {
                    if ([Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].includes(event.key)) {
                        if (page.live_preview) demoSession.update(option.key, amount, false);
                        else if (!parent.draftVolume) write("set", amount);
                    }
                }
            }
            Connections {
                target: demoSession
                function onSessionIdChanged() {
                    if (!demoSession.sessionId) slider.value = Qt.binding(() => slider.home);
                }
            }
            ButtonFace {
                visible: !!page.live_preview || parent.draftVolume
                enabled: parent.draftVolume ? slider.amount !== option.current : demoSession.candidate !== undefined && demoSession.candidate !== option.current
                text: "Save"
                onClicked: write("set", slider.amount)
            }
            Caption {
                text: Nav.amount(option, slider.amount)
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
                text: "Save"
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
