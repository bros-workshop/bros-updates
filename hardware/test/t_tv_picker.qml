import QtQuick
import QtTest
import Quickshell

ShellRoot {
    id: test
    readonly property string mode: Quickshell.env("TV_CASE")
    readonly property bool entry: ["single", "multiple", "offline"].includes(mode)
    property int step: 0
    Window {
        id: win
        width: test.entry ? 1248 : 1920
        height: test.entry ? 639 : 1080
        visible: true
        Loader {
            id: view
            anchors.fill: parent
            focus: true
            Component.onCompleted: {
                const root = Quickshell.env("HYPRBRO_ROOT")
                const ui = "file://" + root + "/hardware/ui/"
                if (test.entry) setSource(ui + "Hardware.qml", {initialPage:"display-fit-tv"})
                else setSource(ui + "tv/TvCalibration.qml", {rootPath:root, port:"HDMI-A-1"})
            }
        }
    }
    TestEvent { id: events }
    function find(root, name) {
        if (!root?.visible) return null
        if (root.objectName === name) return root
        for (const child of root.children || []) {
            const hit = find(child, name)
            if (hit) return hit
        }
        return null
    }
    function check(ok, what) {
        if (ok) return
        console.error("TV ERROR", mode, step, what)
        Qt.quit()
        throw new Error(what)
    }
    function click(name) {
        const item = find(view.item, name)
        check(item?.enabled && events.mouseClick(item, item.width/2, item.height/2,
                                                 Qt.LeftButton, Qt.NoModifier, -1), name)
    }
    function run() {
        const p = view.item
        if (!p) return
        if (entry) {
            const page = find(p, "displays")
            if (!page?.state || page.busy || page.requestedFit) return
            check(!page.tvWindow, "must never fall back to another screen")
            if (mode === "multiple") {
                check(page.choosing && find(page, "fit-DP-1") && !find(page, "fit-eDP-1"), "eligible outputs")
                const previous = page.port
                find(page, "fit-DP-1").forceActiveFocus(Qt.TabFocusReason)
                check(page.focusedTv === "DP-1" && page.port === previous, "preview without choosing")
                click("fit-HDMI-A-1")
            }
            if (mode === "offline") check(!find(page, "display-fit-tv"), "unavailable")
            else check(page.port === "HDMI-A-1", "selected TV")
            pass.start()
            return
        }
        if (step === 0 && p.editing && mode.startsWith("start")) {
            const grid = find(p, "grid")
            check(!p.original && !p.saved && !grid.target.offer && grid.box.x === 80, "manual seed only")
            check(grid.note.includes("another fit for this TV") && grid.note.includes("Keep"), "explain source")
            if (mode === "start-reset") {
                events.keyClick(Qt.Key_R, Qt.NoModifier, -1)
                check(grid.box.x === 211 && grid.note.includes("default"), "default edges")
                events.keyClick(Qt.Key_Escape, Qt.NoModifier, -1)
                step = 3
            } else {
                for (let i=0; i<7; ++i) events.keyClick(Qt.Key_Tab, Qt.NoModifier, -1)
                check(win.activeFocusItem.objectName === "try", "keyboard Try")
                events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                step = 2
            }
        } else if (step === 0 && p.idle) {
            check(p.original && !find(p, "grid"), "no grid through existing fit")
            click("adjust")
            step++
        } else if (step === 1 && p.editing) {
            const grid = find(p, "grid")
            check(p.raw && !p.allowed && grid.box.x === 80, "seed the original edges")
            events.keyClick(Qt.Key_Right, Qt.NoModifier, -1)
            check(grid.box.x === 81, "move one pixel")
            click("try")
            check(!p.allowed, "wait for controller")
            step++
        } else if (step === 2 && p.allowed) {
            check(p.live && !find(p, "grid"), "live desktop")
            if (mode === "start-keep") {
                events.keyClick(Qt.Key_Tab, Qt.NoModifier, -1)
                check(win.activeFocusItem.objectName === "keep", "keyboard Keep")
                events.keyClick(Qt.Key_Space, Qt.NoModifier, -1)
            } else if (mode === "keep") click("keep")
            else if (mode === "close") p.stop()
            else events.keyClick(Qt.Key_Escape, Qt.NoModifier, -1)
            step++
        } else if (step === 3 && (p.closed || p.idle)) {
            if (mode === "undo") click("cancel-fit")
            check(p.closed, "close the pipe")
            pass.start()
        }
    }
    Timer { interval: 100; repeat: true; running: !pass.running; onTriggered: test.run() }
    Timer { id: pass; interval: 350; onTriggered: { console.log("TV PASS"); Qt.quit() } }
}
