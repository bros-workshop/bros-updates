import QtQuick
import QtTest
import Quickshell
import Quickshell.Io

// Trying things on, by hand: test_tryon.py watches what the effects program shows and what is saved at each AT line.
Item {
    id: journey
    required property var studio
    required property var host
    property var windowRef
    readonly property var fitting: studio.fitting
    property int step: 0
    // How long this step has waited. A busy computer takes its time over each save, so the limit is a step's.
    property int ticks: 0
    onStepChanged: ticks = 0
    property int rest: 0
    property bool strayed: false
    TestEvent { id: events }
    function find(item, match) {
        if (!item.visible || !item.opacity) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function word(text) { return find(host, item => item.text === text) }
    // New tiles all lie in one spot until the next frame, so only one that is on top where it stands can be clicked.
    function tile(value) {
        return find(host, item => item.modelData?.value === value && !!item.clicked && item.parent.childAt(item.x + 1, item.y + 1) === item)
    }
    function fail(why) {
        console.error("TRYON_FAIL", step, why, studio.status, JSON.stringify(fitting.worn), fitting.error)
        stop.stop()
        Qt.quit()
    }
    // The watcher looks at the files and says so before anything else happens.
    property int asked: 0
    FileView { id: looked; path: Quickshell.env("TRYON_LOOKED"); blockLoading: true; printErrors: false }
    function at(name) { console.log("AT", name); asked++; step++ }
    function click(item) {
        if (!item?.enabled) return false
        // A save makes the rows again, and this can come before the next frame has placed them.
        for (let place = item; place; place = place.parent) place.forceLayout?.()
        events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
        rest = 2
        step++
        return true
    }
    function key(code) { events.keyClick(code, Qt.NoModifier, -1); rest = 2; step++ }
    function calm() { return !fitting.wearing && !fitting.busy && !word("Keep") && !word("Put back") }
    function worn(name) { return fitting.wearing && !fitting.busy && !!word("Trying on " + name) }
    Timer {
        id: stop
        interval: 70; repeat: true; running: true
        onTriggered: {
            if (journey.asked) {
                looked.reload()
                if (Number(looked.text()) < journey.asked) return
            }
            // The trip ends itself. This only catches one that never will, so a busy computer gets its time.
            if (++journey.ticks > 2400) return fail("timeout")
            if (journey.rest-- > 0 || !studio.pages.length || host.writing || studio.page.facts_pending) return
            switch (step) {
            case 0: host.openPage("mouse"); step++; return
            case 1:
                if (studio.page.id !== "mouse" || !fitting.answered) return
                if (!fitting.live) return fail(fitting.why)
                if (!calm() || word("Save")) return fail("Nothing is tried, and there is a button for it")
                return at("start")
            case 2: click(tile("hellfire")); return
            case 3:
                if (!worn("Hellfire")) return
                if (!word("Keep") || !word("Put back")) return fail("No way out")
                if (!word("Torch") || word("Petal amount")) return fail("Hellfire's settings do not lead")
                return at("hellfire")
            case 4: click(word("Put back")); return
            case 5: if (calm()) at("start"); return
            case 6: click(tile("sakura")); return
            case 7: if (worn("Sakura")) key(Qt.Key_Escape); return
            case 8:
                if (!calm()) return
                if (studio.page.id !== "mouse" || !host.editing) return fail("Escape left the page")
                return at("start")
            case 9: click(tile("sakura")); return
            case 10: if (worn("Sakura")) { fitting.wear("sakura.amount", 0.9); rest = 2; step++ } return
            case 11: if (worn("Sakura   ·   Petal amount 0.9")) at("sakura"); return
            case 12: click(word("Keep")); return
            case 13: if (calm() && studio.option.current === "sakura") at("kept"); return
            // A look at another page, and Undo is still there.
            case 14:
                if (!strayed) { strayed = true; host.openPage("workspaces"); rest = 4; return }
                if (studio.page.id !== "mouse") { host.openPage("mouse"); rest = 2; return }
                if (fitting.live) click(word("Undo"))
                return
            case 15: if (calm() && studio.option.current !== "sakura" && !fitting.kept.length) at("start"); return
            case 16: click(tile("hellfire")); return
            case 17: if (worn("Hellfire")) { host.openPage("workspaces"); rest = 4; step++ } return
            case 18:
                if (studio.page.id !== "workspaces" || fitting.helper) return
                if (word("Keep")) return fail("A page that cannot try things on says Keep")
                return at("start")
            case 19: host.openPage("mouse"); step++; return
            case 20:
                if (studio.page.id !== "mouse" || !fitting.live) return
                fitting.manner("now"); rest = 4; step++; return
            case 21: if (fitting.atOnce) click(tile("hellfire")); return
            case 22:
                if (word("Keep") || word("Put back")) return fail("Nothing waits for Keep now")
                if (fitting.kept.length && studio.option.current === "hellfire") at("applied")
                return
            case 23: click(word("Undo")); return
            case 24: if (!fitting.wearing && !fitting.kept.length && studio.option.current !== "hellfire") at("start"); return
            // Gone from the page before the save had its moment.
            case 25: click(tile("hellfire")); rest = 0; return
            case 26: host.openPage("workspaces"); rest = 6; step++; return
            case 27: if (studio.page.id === "workspaces" && !fitting.helper) at("applied"); return
            case 28: host.openPage("mouse"); step++; return
            case 29: if (studio.page.id === "mouse" && fitting.live) { fitting.manner("try"); rest = 4; step++ } return
            case 30: if (!fitting.atOnce) click(tile("sakura")); return
            case 31: if (worn("Sakura")) { console.log("TRYON_PASS"); step++; windowRef.close() } return
            }
        }
    }
}
