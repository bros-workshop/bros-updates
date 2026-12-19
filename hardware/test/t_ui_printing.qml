import QtQuick
import QtTest
import Quickshell

ShellRoot {
    id: shell
    readonly property string proof: Quickshell.env("PROOF") || ""
    readonly property string trouble: Quickshell.env("TROUBLE") || ""
    readonly property bool held: Quickshell.env("HELD_JOB") === "1"
    property int layout: 0
    property int step: 0
    property int ticks: 0
    property bool saving: false
    readonly property var ui: loader.item
    Window {
        id: win
        width: shell.layout % 2 ? 1280 : 616
        height: shell.layout % 2 ? 720 : 653
        visible: true
        Loader {
            id: loader
            anchors.fill: parent
            source: "file://" + Quickshell.env("HYPRBRO_ROOT") + "/hardware/ui/Hardware.qml"
            onLoaded: if (shell.layout >= 2) {
                if (shell.held) item.enlarged = true
                else item.glass = false
            }
            focus: true
        }
    }
    TestEvent { id: events }
    function find(root, name) {
        if (root.visible && root.objectName === name) return root
        for (const child of root.children || []) {
            const match = find(child, name)
            if (match) return match
        }
        return null
    }
    function names(root) {
        let out = root.visible && root.objectName.startsWith("print-") ? [root.objectName + (root.enabled ? "+" : "-")] : []
        for (const child of root.children || []) out = out.concat(names(child))
        return out
    }
    function click(name) {
        const target = find(ui, name)
        if (target && target.enabled && events.mouseClick(target, target.width/2, target.height/2,
                                                        Qt.LeftButton, Qt.NoModifier, -1)) advance()
    }
    function capture(name) {
        if (!proof) { advance(); return }
        // The model is available before the first scene graph frame with
        // the delegates' canvases. Wait for paint before grabbing the page.
        if (ticks < 4) return
        saving = true
        const style = held ? (ui.enlarged ? "large" : "held") : (ui.glass ? "glass" : "gallery")
        const path = proof + "/" + style + "-" + win.width + "-" + name + ".png"
        ui.grabToImage(result => {
            if (!result.saveToFile(path)) { console.error("CAPTURE_FAILED"); Qt.quit(); return }
            saving = false
            advance()
        })
    }
    function advance() { step++; ticks = 0 }
    Timer {
        interval: 85; repeat: true; running: true
        onTriggered: {
            const ui = shell.ui
            if (++shell.ticks > 36) {
                console.error("PRINT_UI_FAIL", shell.trouble, shell.names(ui).join(" "), shell.step, shell.layout, ui?.notice, ui?.printing?.status)
                Qt.quit()
                return
            }
            if (!ui?.snapshot || shell.saving || ui.busy) { shell.ticks = 0; return }
            if (shell.ticks < 2) return
            switch (shell.step) {
            case 0: if (ui.findPrinter && ui.glass === (shell.held || shell.layout < 2)) shell.capture("overview"); break
            case 1: shell.click("card-mouse"); break
            case 2: if (shell.find(ui, "open-fit") && shell.find(ui, "open-mouse")) shell.capture("mouse"); break
            case 3: shell.click("back"); break
            case 4: shell.click("card-input"); break
            case 5: if (shell.find(ui, "open-mixer")) shell.capture("mic"); break
            case 6: shell.click("back"); break
            case 7: shell.click("card-dock"); break
            case 8: if (ui.selected?.attached === false) shell.capture("dock"); break
            case 9: shell.click("back"); break
            case 10: shell.click("card-printer"); break
            case 11:
                if (shell.find(ui, "print-release-17")?.text === (shell.held ? "Release" : "Print it again")
                    && shell.find(ui, "print-pause")?.text === "Pause queue") shell.capture("queue")
                break
            case 12: shell.click("print-release-17"); break
            case 13: if (ui.review && shell.find(ui, "print-dismiss")?.activeFocus) shell.capture("release"); break
            case 14:
                if (!shell.held) shell.click("print-dismiss")
                else if (shell.find(ui, "print-dismiss")?.activeFocus && events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.advance()
                break
            case 15:
                if (!ui.review && ui.selected?.queue.jobs[0].state === "Held") {
                    if (shell.held) shell.step = 50
                    else shell.click("print-release-17")
                }
                break
            case 50: shell.click("print-pause"); break
            case 51: if (ui.review?.effect.all_jobs && ui.review.effect.shared) shell.capture("pause-queue"); break
            case 52: shell.click("print-confirm"); break
            case 53:
                if (shell.find(ui, "print-resume")?.text === "Resume queue"
                    && ui.selected?.queue.jobs[0].state === "Held") shell.capture("paused")
                break
            case 54: shell.click("print-resume"); break
            case 55: if (ui.review?.effect.all_jobs) shell.capture("resume-queue"); break
            case 56: shell.click("print-confirm"); break
            case 57:
                if (shell.find(ui, "print-pause") && ui.selected?.queue.jobs[0].state === "Held")
                    shell.click("print-release-17")
                break
            case 58:
                if (ui.review?.choice.job === 17 && !ui.review.effect.all_jobs
                    && shell.find(ui, "print-dismiss")?.activeFocus && events.keyClick(Qt.Key_Tab, Qt.NoModifier, -1)) shell.advance()
                break
            case 59:
                if (shell.find(ui, "print-confirm")?.activeFocus && shell.find(ui, "print-confirm").text === "Release"
                    && events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.step = 17
                break
            case 16: shell.click("print-confirm"); break
            case 17:
                if (shell.trouble) {
                    const release = shell.find(ui, "print-release-17")
                    if ((ui.notice.startsWith("You don’t have") || ui.notice.startsWith("Check the printer")) && release?.enabled === (shell.trouble === "denied")
                        && shell.find(ui, "print-pause")?.enabled) {
                        shell.step = 99
                        shell.ticks = 0
                    }
                    break
                }
                if (!ui.notice && ui.selected?.queue.jobs[0].state === "Waiting") shell.capture("released"); break
            case 18:
                if (shell.held) shell.step = 70
                else shell.click("find-printer")
                break
            case 70: if (shell.find(ui, "print-hold-17")?.text === "Hold") shell.click("print-hold-17"); break
            case 71: if (ui.review?.choice.job === 17 && !ui.review.effect.all_jobs) shell.capture("hold"); break
            case 72: shell.click("print-confirm"); break
            case 73:
                if (ui.selected?.queue.jobs[0].state === "Held"
                    && shell.find(ui, "print-release-17")?.text === "Release") shell.capture("held-again")
                break
            case 74: if (shell.find(ui, "find-printer")) { shell.step = 18; shell.click("find-printer") } break
            case 19: if (ui.review) shell.capture("consent"); break
            case 20:
                if (!shell.held) shell.click("print-confirm")
                else if (shell.find(ui, "print-dismiss")?.activeFocus && events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.step = 60
                break
            case 60: if (!ui.review) shell.click("find-printer"); break
            case 61:
                if (shell.find(ui, "print-dismiss")?.activeFocus && events.keyClick(Qt.Key_Tab, Qt.NoModifier, -1)) shell.advance()
                break
            case 62:
                if (shell.find(ui, "print-confirm")?.activeFocus && events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.step = 21
                break
            case 21: if (shell.find(ui, "print-check")) shell.capture("discovery"); break
            case 22: shell.click("print-check"); break
            case 23: shell.click("print-confirm"); break
            case 24: if (ui.printing.checked?.can_add) shell.capture("checked"); break
            case 25: shell.click("print-add"); break
            case 26: if (ui.review) shell.capture("setup"); break
            case 27: shell.click("print-confirm"); break
            case 28: if (ui.notice.includes("ready to print")) shell.capture("added"); break
            case 29:
                if (events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.advance()
                break
            case 30:
                if (ui.selected?.name.startsWith("Office-printer-") && shell.find(ui, "print-test"))
                    shell.capture("new-queue")
                break
            case 31: shell.click("print-test"); break
            case 32: if (ui.review) shell.capture("test-review"); break
            case 33: shell.click("print-confirm"); break
            case 34:
                if (ui.printing.status !== "verified" || ui.printing.job !== 42) break
                if (ui.notice.includes("Test page sent")) shell.capture("accepted")
                break
            case 35: shell.click("print-received"); break
            case 36:
                if (ui.notice.startsWith("Printed.") && !shell.find(ui, "print-received")) shell.capture("printed")
                break
            case 99: shell.capture(shell.trouble); break
            case 100: shell.click("refresh"); break
            case 101: if (!ui.notice && shell.find(ui, "print-release-17")?.enabled) shell.step = 37; break
            case 37:
                if (shell.proof && !shell.held) { ui.notice = ""; ui.selectedHandle = "hp"; shell.advance(); break }
                shell.step = 39; break
            case 38: if (shell.find(ui, "official-driver")) shell.capture("official"); break
            case 39:
                if (shell.proof && shell.layout < 3) {
                    loader.active = false
                    shell.layout++
                    shell.step = 0
                    shell.ticks = 0
                    loader.active = true
                } else {
                    console.log("PRINT_UI_PASS")
                    Qt.quit()
                }
                break
            }
        }
    }
}
