import QtQuick
import QtQml.Models
import Quickshell.Io
import "Nav.js" as Nav

// Trying settings on, like clothes.
//
// The setting's owner holds what is being tried, for as long as its helper lives. The helper lives exactly as long as
// the page is open: that is a binding here, not a step somebody has to remember. Leaving the page, closing Studio or
// losing it ends the helper, and the owner is back at the saved settings by itself.
//
// One line of JSON each way. `wear` puts a few values on top of what is already worn (null = as if never set),
// `off` takes everything off, `keep` saves the whole outfit in one step, `undo` takes a receipt from `keep`.
Item {
    id: fitting
    visible: false
    required property var studio
    // Studio's own setting: "try" waits for Keep, "now" saves each change.
    readonly property var choice: {
        const own = studio.known("studio")
        return {page: own, option: own && studio.options(own).find(o => o.key === "studio.changes")}
    }
    readonly property bool atOnce: choice.option?.current === "now"
    function manner(value) {
        if (choice.option && choice.option.current !== value)
            studio.write("set", value, false, false, choice.page, choice.option)
    }
    readonly property var page: studio.page
    readonly property string owner: studio.adaptive && !studio.home && Array.isArray(page.try_on) ? page.id : ""
    readonly property bool offered: !!owner
    property var helper: null
    property bool answered: false
    property bool live: false
    // Changes on this page play on the real thing. Otherwise the page is an ordinary one with a Save button.
    readonly property bool on: offered && (live || !answered)
    property string why: ""
    // key -> {saved, now}, as the owner reports it: everything that differs from the saved settings.
    property var worn: ({})
    // What a blank setting stands for now, for the ones that can be blank: the Deck's colors.
    property var stands: ({})
    // About where each part of the real thing is on the screen, for a page that shows it large.
    property var spots: ({})
    property var bar: null
    property var book: null
    function piece(request, done) {
        if (owner !== "topshelf") return
        send({piece: request}, reply => {
            if (!reply.ok) return
            if (request.op === "undo" && !wearing) studio.refreshFacts(page, studio.generation)
            if (!request.peek && wearing) {
                if (!live) keep()
                else if (atOnce) settle.restart()
            }
            if (done) done(reply)
        })
    }
    // The keys a person set, in order. A preset moves more than that.
    property var picked: []
    readonly property bool wearing: Object.keys(worn).length > 0
    // Receipts of what was kept while Studio is open, newest last. Each page has its own, and they wait while another
    // page is open.
    property var receipts: ({})
    readonly property var kept: receipts[owner] || []
    function file(list) { receipts = Object.assign({}, receipts, {[owner]: list}) }
    property var draft: ({})
    property bool busy: false
    property var waiting: []
    property string error: ""

    // The helper has answered this line, and everyone who asked knows.
    signal did(var line)
    signal controller(string button, bool held)

    function send(line, done) {
        if (!helper) return
        waiting = waiting.concat([{line, done}])
        next()
    }
    // The page's sample windows, and a move that shows a setting. Whoever owns the settings does both.
    function ask(line, done) {
        if (live && helper) send(line, done)
        else if (done) done({ok: false})
    }
    function next() {
        if (busy || !helper || !waiting.length) return
        const job = waiting[0]
        busy = true
        helper.write(JSON.stringify(job.line) + "\n")
    }
    function heard(text) {
        let reply
        try { reply = JSON.parse(text) } catch (e) { return }
        if (reply.pad) { controller(reply.pad, reply.held); return }
        if (reply.book) book = reply.book
        if (reply.bar) bar = reply.bar
        if (reply.stands) stands = reply.stands
        if (reply.spots && JSON.stringify(reply.spots) !== JSON.stringify(spots)) spots = reply.spots
        if (reply.ended) {
            // Something else saved or changed the Deck. The owner has already gone back.
            undress()
            studio.load(false)
            return
        }
        busy = false
        const job = waiting[0]
        waiting = waiting.slice(1)
        if (reply.live !== undefined) { live = reply.live; answered = true }
        why = reply.why || ""
        // A sample window that could not be placed is no news about the settings.
        if (!job?.line.stage && !job?.line.play && !job?.line.copies && !job?.line.strip && job?.line.pad === undefined) error = reply.ok === false ? reply.error || "" : ""
        if (reply.ok && job?.line.keep) saved()
        // An answer that something newer has already overtaken is not shown.
        else if (reply.worn && (!waiting.length || owner === "topshelf") && !Object.keys(draft).length) dress(reply.worn, reply.picked || [])
        if (job?.done) job.done(reply)
        next()
        if (Object.keys(draft).length && !beat.running) beat.restart()
        if (job) did(job.line)
    }
    // The page follows at once, and then at the pace of the real thing. The handle of a slider is with the hand anyway.
    property var changed: []
    function reread(options) {
        changed = changed.concat(options)
        if (!frame.running) show()
    }
    function show() {
        if (!changed.length) return
        const decides = changed.some(o => Nav.decides(page, o))
        changed = []
        studio.reread(decides)
        frame.restart()
    }
    Timer { id: frame; interval: 32; onTriggered: fitting.show() }
    function alike(a, b) { return a === b || Array.isArray(a) && Array.isArray(b) && JSON.stringify(a) === JSON.stringify(b) }
    function mark(o, on) {
        const now = on[o.key]
        if (now) {
            if (o.saved && alike(o.saved.value, now.saved) && alike(o.current, now.now)) return false
            o.saved = {value: now.saved}
            o.current = now.now
        } else {
            if (!o.saved) return false
            o.current = o.saved.value
            delete o.saved
        }
        return true
    }
    function dress(on, keys) {
        worn = on
        picked = keys
        reread(studio.options(page).filter(o => mark(o, on)))
    }
    // Studio read the page again while something is worn.
    function redress(fresh) {
        if (fresh.id !== owner || !wearing) return
        for (const o of studio.options(fresh)) if (worn[o.key]) {
            o.saved = {value: worn[o.key].saved}
            o.current = worn[o.key].now
        }
    }
    // What was worn is now what is saved. Nothing on the page moves.
    function saved() {
        for (const o of studio.options(page)) delete o.saved
        worn = {}
        picked = []
        studio.reread()
    }
    // The page's own facts take a moment to arrive. Until then it keeps the values it was showing.
    function carry(fresh) {
        if (fresh.id !== owner) return
        const old = studio.options(page)
        for (const o of studio.options(fresh)) if (o.current === undefined || o.current === null) {
            const last = old.find(x => x.key === o.key)
            if (last && !last.saved) o.current = last.current
        }
    }
    function undress() {
        beat.stop()
        settle.stop()
        draft = {}
        worn = {}
        picked = []
        let changed = false
        for (const p of studio.pages) for (const o of studio.options(p)) if (mark(o, {})) changed = true
        if (changed) studio.reread()
    }
    // A drag sends its newest value at most every 32 ms, and never before the last one has landed.
    function wear(key, value) {
        if (!offered) return
        error = ""
        const o = studio.options(page).find(x => x.key === key)
        draft = Object.assign({}, draft, {[key]: value})
        if (o && value !== null && !alike(o.current, value)) {
            const saved = o.saved ? o.saved.value : o.current
            worn = Object.assign({}, worn, {[key]: {saved, now: value}})
            if (!picked.includes(key)) picked = picked.concat([key])
            mark(o, worn)
            reread([o])
        }
        if (atOnce) settle.restart()
        if (!beat.running) flush()
    }
    function flush() {
        const keys = Object.keys(draft)
        if (!keys.length || busy || !helper) return
        const values = draft
        draft = {}
        beat.restart()
        send({wear: values})
    }
    Timer { id: beat; interval: 32; onTriggered: fitting.flush() }
    // Apply right away saves once the hand is still, so a drag is one step to undo.
    Timer { id: settle; interval: 350; onTriggered: fitting.keep() }
    function putBack() {
        if (!wearing) return
        settle.stop()
        undress()
        send({off: true})
    }
    function keep(done) {
        settle.stop()
        if (!wearing) return
        if (Object.keys(draft).length) {
            const values = draft
            draft = {}
            send({wear: values})
        }
        send({keep: true}, reply => {
            if (!reply.ok) return
            if (reply.receipt) file(kept.concat([reply.receipt]))
            studio.refreshFacts(page, studio.generation)
            if (done) done()
        })
    }
    function undo() {
        if (!kept.length) return
        const receipt = kept[kept.length - 1]
        file(kept.slice(0, -1))
        send({undo: receipt}, reply => { undress(); studio.refreshFacts(page, studio.generation) })
    }
    // Under Apply right away, a change made in the last blink still has to be saved.
    readonly property bool unsaved: atOnce && wearing && !!helper
    function finish(done) {
        if (!unsaved) return false
        keep(done)
        return true
    }
    onAtOnceChanged: if (atOnce && wearing) settle.restart()
    // The page whose helper is running. It follows the owner once the last change is in.
    property string serving: ""
    onOwnerChanged: {
        const last = unsaved ? Object.keys(draft).length ? [{wear: draft}, {keep: true}] : [{keep: true}] : []
        const leaving = last.length ? helper : null
        for (const line of last) leaving.write(JSON.stringify(line) + "\n")
        bar = null; book = null
        waiting = []; busy = false; undress(); live = answered = false; why = error = ""
        // It reads to the end of its input and exits. Closing it at once would take the change along.
        if (leaving) { helper = null; leaving.stdinEnabled = false }
        else serving = owner
    }

    Instantiator {
        model: fitting.serving ? [fitting.serving] : []
        delegate: Process {
            id: wearer
            required property string modelData
            stdinEnabled: true
            // Once: the page can be another one before this helper has finished.
            Component.onCompleted: {
                command = fitting.page.try_on.map(arg => arg.replace("{root}", fitting.studio.rootPath))
                running = true
            }
            stdout: SplitParser { onRead: text => { if (fitting.helper === wearer) fitting.heard(text) } }
            onStarted: { fitting.helper = wearer; fitting.send({hello: modelData === "topshelf" ? fitting.Window.window?.screen?.name || true : true}); fitting.flush() }
            onExited: {
                // Setting `serving` takes this helper away, and every name in here with it.
                const all = fitting
                if (all.helper === wearer) {
                    all.helper = null; all.waiting = []; all.busy = false
                    all.live = false; all.answered = true; all.undress()
                }
                // Its page was left with a last change to save, and can be open again by now: that needs a new helper.
                else all.serving = ""
                all.serving = all.owner
            }
        }
        onObjectRemoved: (index, object) => { if (fitting.helper === object) fitting.helper = null }
    }
}
