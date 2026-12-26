    // Included inside a private instance of Studio's actual shell. It does what a hand does there: open a page, point,
    // click, Keep, Ctrl+Z. The director plays the desktop's answer on the same beat, so the owners (film/owner.py) only
    // say yes, and nothing is written while the film runs.
    property bool filmPainted: false
    property var filmBar: ({})
    property var nextBar: null
    property int filmStep: -1
    property var filmTodo: []
    // The pages the act visits, opened once behind the curtain: their facts, pictures and shaders are then at hand.
    property var filmTour: ["mouse", "bruddy", "kickflip", "topshelf"]
    property int filmPages: -1
    property bool filmHold: false
    property int filmFrames: 0
    // Qt drops a page's pictures soon after the page closes. Hold these, and Little Bro's page opens with every head
    // in place. The width is the tile's own, so the page finds the same pictures.
    property var filmHeads: []
    Instantiator {
        model: app.filmHeads
        delegate: Image {
            required property var modelData
            asynchronous: true
            sourceSize.width: 440
            source: app.localUrl(modelData.preview?.tile || modelData.preview?.idle || modelData.preview?.image)
        }
    }
    Image {
        asynchronous: true
        sourceSize.width: 520
        source: app.localUrl(app.rootPath + "/qoopa/assets/house-stock.jpg")
    }
    // The one who draws him on his page takes a moment to start. This one is up before the act and ends with it.
    property alias filmFigure: figure
    property alias filmLines: figureLines
    Process {
        id: figure
        command: ["python3", "-IB", app.rootPath + "/bruddy/tools/stage.py"]
        running: true
        stdinEnabled: true
        stdout: SplitParser { id: figureLines }
    }
    Connections {
        target: win.surface
        function onFrameSwapped() { app.filmFrames++ }
    }
    Timer {
        running: !app.filmPainted; interval: 40; repeat: true
        onTriggered: {
            if (!app.pages.length || app.page.facts_pending || fittingRoom.offered && !fittingRoom.live) return
            // A still page stops drawing by itself.
            if (app.filmFrames < 6) { win.surface.update(); return }
            app.filmFrames = 0
            if (app.page.id === "bruddy") app.filmHeads = app.filmField("head").choices
            if (++app.filmPages < app.filmTour.length) { adaptiveView.openPage(app.filmTour[app.filmPages]); return }
            app.filmPainted = app.filmHold = true
            win.surface.hide()
            win.title = "BrOS Studio"
            console.log("FILM Studio painted")
        }
    }
    FileView {
        path: Quickshell.env("FILM_CLOCK")
        watchChanges: true
        onFileChanged: reload()
        onLoaded: { app.nextBar = JSON.parse(text()); app.cueStudio() }
    }
    Timer { running: app.filmPainted; interval: 8; repeat: true; onTriggered: app.cueStudio() }
    // A save lands in the page at once instead of in a file.
    function filmSave(p, o, value) {
        if (!p || !o) return
        o.current = value
        delete o.saved
        revision++
    }
    function filmField(key) { return options(page).find(o => o.key === key) }
    readonly property var filmPage: adaptiveView.film.item
    function filmPoint(id, key, v) {
        if (page.id !== id || home) adaptiveView.openPage(id)
        if (!filmPage) return
        filmPage.reveal(key, false)
        filmPage.tab(key, v, true)
    }
    function filmClick(id, key, v) {
        filmPoint(id, key, v)
        if (filmPage) { filmPage.tap(key, v); filmPage.set(key, v) }
        else if (fittingRoom.live) fittingRoom.wear(key, v)
        else filmTodo = filmTodo.concat([() => fittingRoom.wear(key, v)])
    }
    // Open a page at a setting, ahead of the beat that uses it.
    function filmOpen(id, key) {
        adaptiveView.openPage(id)
        filmTodo = filmTodo.concat([() => filmPage?.reveal(key, false)])
    }
    function filmUndo(id, key, v) {
        if (page.id !== id || home) adaptiveView.openPage(id)
        filmTodo = filmTodo.concat([() => {
            if (!fittingRoom.offered) { filmPage.undo(); return }
            if (v !== undefined) filmSave(page, filmField(key), v)
            fittingRoom.undo()
            if (filmPage) filmPage.reveal(key, false)
        }])
    }
    function cueStudio() {
        if (nextBar?.start && Date.now() >= nextBar.start) {
            filmBar = nextBar
            nextBar = null
        }
        if (!filmPainted || filmBar.music !== "studio") return
        // A page's owner answers a few milliseconds after the page opens.
        if (filmTodo.length && (!fittingRoom.offered || fittingRoom.live)) {
            const todo = filmTodo
            filmTodo = []
            for (const act of todo) act()
        }
        const ms = filmBar.index * 2000 + Date.now() - filmBar.start + 8000
        const step = Math.floor(ms / 25)
        if (step <= filmStep) return
        function at(s) { return filmStep < s * 40 && s * 40 <= step }
        if (at(12)) win.surface.show()
        if (at(14)) filmPoint("topshelf", "meter_layout", "twin-dials")
        if (at(17)) filmClick("topshelf", "meter_layout", "twin-dials")
        if (at(17.75)) fittingRoom.keep()
        if (at(18)) filmPoint("topshelf", "pill_finish", "crystal")
        if (at(19)) filmClick("topshelf", "pill_finish", "crystal")
        if (at(19.75)) fittingRoom.keep()
        if (at(20)) adaptiveView.search()
        for (let i = 1; i <= 5; i++) if (at(20 + i * .125)) adaptiveView.query.text = "mouse".slice(0, i)
        if (at(21)) filmClick("mouse", "effect", "sakura")
        if (at(22)) filmClick("mouse", "effect", "hellfire")
        if (at(23)) filmClick("mouse", "effect", "dryice")
        // A page needs a moment to open, so each opens ahead of the beat that changes something on it.
        if (at(23.5)) { fittingRoom.putBack(); filmPoint("bruddy", "head", "hellfire") }
        if (at(24)) filmClick("bruddy", "head", "hellfire")
        if (at(25)) filmClick("bruddy", "head", "aurora")
        if (at(26)) filmClick("bruddy", "head", "gamergirl")
        if (at(27)) filmClick("bruddy", "head", "business")
        if (at(28)) { adaptiveView.openPage("kickflip"); adaptiveView.select("flick") }
        if (at(29)) filmClick("kickflip", "flick", "momentum")
        if (at(29.75)) fittingRoom.keep()
        if (at(32)) filmUndo("kickflip", "flick", "one")
        // Ctrl+Z held down: the heads run back through every one he tried.
        if (at(32.2)) filmOpen("bruddy", "head")
        for (let i = 0; i < 4; i++) if (at(32.5 + i * .075)) filmUndo("bruddy", "head")
        if (at(32.8)) filmOpen("topshelf", "pill_finish")
        if (at(33)) filmUndo("topshelf", "pill_finish", "clear")
        if (at(33.5)) filmUndo("topshelf", "meter_layout", "labels-right")
        if (at(34)) win.close()
        filmStep = step
    }
