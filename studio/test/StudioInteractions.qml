import QtQuick
import QtQuick.Controls
import QtTest
import Quickshell.Io

Item {
    id: fixture
    required property var studio
    property var studioWindow
    required property var rail
    required property var rows
    required property var grid
    required property var stage
    required property var previewFrame
    property bool captureStarted: false
    property bool captureSaved: false
    property int step: 0
    property int ticks: 0
    property var operations: []
    property bool reading: false
    property var scrollBefore: []

    TestEvent { id: events }
    Process {
        id: readJournal
        stdout: StdioCollector { id: journal }
        command: ["cat", studio.rootPath + "/journal.jsonl"]
        onExited: {
            fixture.operations = journal.text.trim().split("\n").filter(x => x.length).map(x => JSON.parse(x))
            fixture.reading = false
        }
    }

    function button(parentItem, label) {
        if (parentItem.visible && parentItem.text === label && parentItem.clicked)
            return parentItem
        for (const child of parentItem.children || []) {
            const found = button(child, label)
            if (found) return found
        }
        return null
    }

    function find(item, test) {
        if (test(item)) return item
        for (const child of item.children || []) {
            const match = find(child, test)
            if (match) return match
        }
        return null
    }

    readonly property string matcher: "class:org.example.Editor"
    function selectRow(key) {
        const page = studio.pages.find(p => p.id === "fixture-controls")
        studio.choose(page, studio.options(page).find(o => o.key === key))
    }

    // A save makes the rows again, and a step can come before the next frame has placed them.
    function settle(item) {
        for (let place = item; place; place = place.parent) place.forceLayout?.()
    }

    function click(item) {
        if (step !== 32) settle(item)   // that step is about the first frame
        return item && item.enabled && events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }

    function openPage(id) {
        for (let i = 0; i < rail.count; i++) {
            if (rail.model[i].p.id === id) {
                rail.positionViewAtIndex(i, ListView.Contain)
                rail.forceLayout()
                return click(rail.itemAtIndex(i))
            }
        }
        return false
    }

    function advance() {
        step++
        ticks = 0
    }

    function fail(message) {
        console.error("STUDIO_INTERACTIONS_FAIL step=" + step + " " + message)
        Qt.quit()
    }

    Timer {
        interval: 100
        running: true
        repeat: true
        onTriggered: {
            if (fixture.reading) return
            fixture.reading = true
            readJournal.running = true
        }
    }

    Timer {
        // Exercise the first frame after the owner finishes rereading both
        // displays. Waiting for a second layout pass used to hide a wrong hit.
        interval: fixture.step === 32 ? 8 : 150
        running: true
        repeat: true
        onTriggered: {
            // A step that works ends itself. This only catches one that never will, so a busy computer gets its time.
            if (++fixture.ticks > (fixture.step === 32 ? 6000 : 500)) {
                fixture.fail(JSON.stringify({page:studio.page.id, value:studio.choice.value, saved:studio.option.current,
                    spin:!!studio.spin, history:studio.history, operations:fixture.operations, errors:studio.errors}))
                return
            }
            // Studio takes one change at a time: the next one waits until the last is saved.
            if (fixture.step < 24 && Object.values(studio.pending).some(Boolean)) return
            let undo = fixture.button(stage, "Undo")
            const count = fixture.operations.length
            switch (fixture.step) {
            case 0:
                if (studio.page.id !== "fixture-a" || studio.option.current !== "a" || grid.count !== 2) return
                if (fixture.click(grid.itemAtIndex(1))) fixture.advance()
                break
            case 1:
                if (fixture.ticks < 4) return
                if (studio.choice.value !== "b" || studio.option.current !== "a" || count !== 0)
                    return fixture.fail("click should stage the choice without calling the owner")
                if (!fixture.captureStarted) {
                    fixture.captureStarted = true
                    previewFrame.grabToImage(result => {
                        fixture.captureSaved = result.saveToFile(studio.rootPath + "/stage-result.png")
                    })
                }
                if (!fixture.captureSaved) return
                if (fixture.click(fixture.button(stage, "Save"))) fixture.advance()
                break
            case 2:
                if (count > 1) return fixture.fail("Save called the owner more than once")
                if (studio.option.current !== "b" || count !== 1 || !undo) return
                if (fixture.operations[0].join("/") !== "set/look/b") return fixture.fail("incorrect Save argv")
                if (fixture.click(undo)) fixture.advance()
                break
            case 3:
                if (studio.option.current !== "a" || count !== 2 || undo) return
                if (fixture.operations[1].join("/") !== "unset/look") return fixture.fail("incorrect Undo argv")
                if (fixture.click(grid.itemAtIndex(1))) fixture.advance()
                break
            case 4:
                if (studio.choice.value === "b" && fixture.click(fixture.button(stage, "Save"))) fixture.advance()
                break
            case 5:
                if (studio.option.current !== "b" || count !== 3 || !undo) return
                if (fixture.openPage("fixture-b")) fixture.advance()
                break
            case 6:
                if (studio.page.id !== "fixture-b") return
                if (Object.keys(studio.history).length) return fixture.fail("page switch retained undo")
                if (fixture.openPage("fixture-a")) fixture.advance()
                break
            case 7:
                if (studio.page.id !== "fixture-a") return
                if (undo) return fixture.fail("previous page kept its Undo button")
                if (fixture.click(fixture.button(stage, "Try it"))) fixture.advance()
                break
            case 8:
                if (!studio.spin || count !== 4) return
                if (fixture.operations[3].join("/") !== "try/look/b") return fixture.fail("incorrect preview argv")
                studioWindow.requestActivate()
                if (events.keyClick(Qt.Key_Escape, Qt.NoModifier, -1)) fixture.advance()
                break
            case 9:
                if (studio.spin || count !== 5) return
                if (fixture.operations[4].join("/") !== "revert/look/b") return fixture.fail("Escape did not revert")
                selectRow("per_app")
                advance()
                break
            case 10: {
                const matcherInput = find(stage, x => x instanceof ComboBox && x.editable && x.Accessible.name === studio.option.placeholder)
                const opening = find(stage, x => x instanceof ComboBox && x.model?.includes("portal"))
                if (!matcherInput || !opening) return
                matcherInput.editText = matcher
                opening.activated(opening.model.indexOf("portal"))
                advance()
                break
            }
            case 11:
            case 12: {
                const rule = studio.option.current?.[matcher]
                if (rule?.open !== "portal" || step === 12 && rule.duration !== 0.5) return
                const duration = find(stage, x => x instanceof ComboBox && x.parent.field?.name === "duration")
                if (!duration || duration.parent.saved !== rule.duration) return
                if (step === 11) duration.activated(duration.model.indexOf("0.5"))
                else {
                    const input = find(stage, x => x instanceof TextField && x.parent.field?.name === "duration")
                    click(input)
                    input.forceActiveFocus()
                    input.text = "1.35"
                    events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                }
                advance()
                break
            }
            case 13: {
                if (studio.option.current?.[matcher]?.duration !== 1.35) return
                const reset = find(stage, x => x.enabled && x.text?.startsWith("Reset ") && x.parent.field?.name === "duration")
                if (reset && click(reset)) advance()
                break
            }
            case 14:
                if (studio.option.current?.[matcher]?.open !== "portal" || "duration" in studio.option.current[matcher]) return
                selectRow("meter_color_overrides")
                advance()
                break
            case 15:
            case 16:
            case 17:
            case 18:
            case 19: {
                const i = step - 15
                if (i && studio.option.current?.gpu !== "deck") return
                const meter = studio.option.entries.find(e => e.value === (i ? "cpu" : "gpu"))
                const label = meter.label + " · " + ["Default", "Default", "deck", "heat", "accent"][i]
                if (click(button(stage, label))) advance()
                break
            }
            case 20:
                if (studio.option.current?.gpu !== "deck" || "cpu" in studio.option.current) return
                selectRow("wallpaper")
                advance()
                break
            case 21:
                if (click(button(stage, "Browse…"))) advance()
                break
            case 22:
                if (ticks === 4) {
                    events.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
                    events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                }
                if (!find(stage, x => x instanceof TextField && x.text === studio.rootPath + "/images/Chosen image.jpg")) return
                if (click(button(stage, "Save"))) advance()
                break
            case 23:
                if (studio.option.current !== studio.rootPath + "/images/Chosen image.jpg") return
                if (openPage("fixture-displays")) advance()
                break
            case 24: {
                const add = button(stage, "+ Add connector")
                if (!add) return
                if (!studio.page.facts_pending || add.enabled)
                    return fail("per-display editor was writable before the owner readback")
                advance()
                break
            }
            case 25:
                studioWindow.requestActivate()
                if (studio.option.current?.["eDP-1"]?.ambient !== "off") return
                if (click(button(stage, "+ Add connector"))) advance()
                break
            case 26: {
                const input = find(stage, x => x.objectName === "connectorName" && x.activeFocus)
                if (!input) return
                input.text = "DP-1.2"
                events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                advance()
                break
            }
            case 27:
                if (click(button(stage, "Ambient · Inherit"))) advance()
                break
            case 28: {
                const tile = button(stage, "lavalamp")
                if (!tile || !button(stage, "mirror")) return
                settle(tile)
                // The gallery takes the focus itself as it opens. Press the arrow once the picture has kept it.
                if (!tile.activeFocus) { tile.forceActiveFocus(); return }
                events.keyClick(Qt.Key_Right, Qt.NoModifier, -1)
                if (!button(stage, "mirror")?.activeFocus) return   // a busy PC redraws the gallery in between: press again
                events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                advance()
                break
            }
            case 29:
                if (studio.option.current?.["DP-1.2"]?.ambient !== "mirror") return
                if (click(button(stage, "Scene · Inherit"))) advance()
                break
            case 30:
                if (click(button(stage, "prism"))) advance()
                break
            case 31:
                if (studio.option.current?.["DP-1.2"]?.background !== "prism") return
                if (click(button(stage, "Inherit"))) advance()
                break
            case 32: {
                if (studio.option.source !== "now" || studio.page.facts_pending) return
                if (studio.option.current?.["DP-1.2"]?.background !== undefined) return
                if (studio.option.current?.["DP-1.2"]?.ambient !== "mirror" ||
                    studio.option.current?.["eDP-1"]?.ambient !== "off") return fail("field reset lost a sibling")
                const laptop = button(stage, "eDP-1")
                const external = button(stage, "DP-1.2")
                if (!laptop?.enabled || !external?.enabled) return
                const center = laptop.mapToItem(external, laptop.width / 2, laptop.height / 2)
                if (external.contains(center)) return fail("connector buttons overlap after readback")
                if (!click(laptop)) return
                if (!laptop.picked) return fail("click went to the wrong connector")
                advance()
                break
            }
            case 33:
                if (!button(stage, "Ambient · off")) return
                if (click(button(stage, "Clear connector"))) advance()
                break
            case 34:
                if (studio.option.source !== "now" || studio.page.facts_pending) return
                if (studio.option.current?.["eDP-1"] !== undefined) return
                if (studio.option.current?.["DP-1.2"]?.ambient !== "mirror") return fail("output removal lost a sibling")
                if (openPage("fixture-scroll")) advance()
                break
            case 35:
                if (studio.option.key !== "scroll-choice" || rows.count !== 25 || grid.count !== 25) return
                rows.positionViewAtIndex(8, ListView.Beginning)
                grid.positionViewAtIndex(12, GridView.Beginning)
                scrollBefore = [rows.contentY - rows.originY, grid.contentX - grid.originX]
                if (scrollBefore.some(x => x <= 0)) return fail("scroll fixture must overflow both views")
                if (click(grid.itemAtIndex(12))) advance()
                break
            case 36:
                if (studio.choice.value !== "tile-12") return
                if (click(button(stage, "Save"))) advance()
                break
            case 37:
                if (studio.option.current !== "tile-12" || ticks < 4) return
                const after = [rows.contentY - rows.originY, grid.contentX - grid.originX]
                if (after.some((x, i) => Math.abs(x - scrollBefore[i]) > 2))
                    return fail("Apply reset a scroll position: " + scrollBefore + " → " + after)
                console.log("STUDIO_INTERACTIONS_PASS")
                Qt.quit()
                break
            }
        }
    }
}
