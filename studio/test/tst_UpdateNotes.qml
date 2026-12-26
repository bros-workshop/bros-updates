import QtQuick
import QtTest
import "../ui" as Studio

// The TL;DR beside the update notes. test_update_job.py runs this.
TestCase {
    id: test
    name: "UpdateNotes"
    width: 1420; height: 900
    visible: true
    when: windowShown

    function release(tag, headings) {
        const rows = [["title", 0, "BrOS " + tag]], sections = []
        for (const [heading, short] of headings) {
            rows.push(["gap", 0, ""])
            sections.push({row: rows.length, heading, short})
            rows.push(["heading", 0, heading])
            if (short) rows.push(["short", 2, "TL;DR: " + short])
            for (let n = 0; n < 9; n++) rows.push(["text", 2, "Line " + n + " of what " + heading + " does, about as long as a line of notes is."])
        }
        return {tag: "v" + tag, rows, sections}
    }
    readonly property var three: [release("2027.1.1", [["First", "The gist."], ["Second", ""], ["Last", "The end."]])]

    Component {
        id: page
        Studio.UpdateNotes {}
    }
    function open(notes, size, calm=true) {
        const it = createTemporaryObject(page, test, {width: size[0], height: size[1],
            controls: {narrow: size[0] < 830, app: {calm}, leaflet: notes}})
        waitForRendering(it)
        wait(20)
        return it
    }
    function links(item, all=[]) {
        if (item.Accessible?.role === Accessible.Link) all.push(item)
        for (const child of item.children) links(child, all)
        return all
    }
    // How far under the top of the reading area this section's heading is.
    function under(it, n) {
        const view = findChild(it, "update-notes"), words = it.sections[n].heading
        const look = item => item.text === words && item.lead !== undefined ? item : Array.from(item.children).map(look).find(Boolean)
        return look(view.contentItem).mapToItem(view, 0, 0).y
    }

    function test_everySectionInOrder_data() { return [{tag: "beside", size: [1420, 900]}, {tag: "above", size: [600, 900]}] }
    function test_everySectionInOrder(data) {
        const it = open(three, data.size), list = findChild(it, "update-tldr"), view = findChild(it, "update-notes")
        compare(list.visible, true)
        compare(it.beside, data.tag === "beside")
        const rows = links(list)
        compare(rows.map(r => r.text), ["First", "Second", "Last"])
        for (const n of [2, 0, 1]) {
            mouseClick(rows[n], 12, 12)
            compare(it.current, n)
            if (n) verify(Math.abs(under(it, n) - it.inset) < 2, "heading " + n + " is at " + under(it, n))
            else compare(view.contentY, 0)
        }
        verify(view.contentHeight - view.height >= it.place(2) - 1)  // The last one can stay at the top.
    }
    function test_readingMarksTheList() {
        const it = open(three, [1420, 500]), view = findChild(it, "update-notes")
        compare(it.current, 0)
        view.contentY = it.place(1) + 40
        compare(it.current, 1)
        view.contentY = it.place(2)
        compare(it.current, 2)
    }
    function test_keys() {
        const it = open(three, [1420, 500]), list = findChild(it, "update-tldr")
        list.forceActiveFocus(Qt.TabFocusReason)
        keyClick(Qt.Key_Down); keyClick(Qt.Key_Down); keyClick(Qt.Key_Down); keyClick(Qt.Key_Up)
        compare(it.current, 0)
        keyClick(Qt.Key_Return)
        compare(it.current, 1)
    }
    function test_glide() {
        const it = open(three, [1420, 500], false), view = findChild(it, "update-notes")
        it.go(2)
        verify(view.contentY < it.place(2) / 2)
        compare(it.current, 2)
        tryCompare(view, "contentY", it.place(2), 2000)
        it.go(0)
        wait(60)
        view.go(0)  // A key or the wheel takes over.
        const y = view.contentY
        wait(120)
        compare(view.contentY, y)
    }
    function test_oneSectionHasNoList() {
        const it = open([release("2027.1.1", [["Only", "The gist."]])], [1420, 900])
        compare(findChild(it, "update-tldr").visible, false)
        compare(it.column, it.page)
    }
    function test_theTextKeepsItsWidth() {
        const words = [release("2027.1.1", [["Only", ""]])]
        for (const size of [[1420, 900], [1100, 900], [900, 900], [600, 900]]) {
            const alone = open(words, size), listed = open(three, size)
            compare(listed.size, alone.size)
            verify(listed.column >= Math.min(alone.page, listed.words - 1), size[0])
        }
    }
    function test_skippedReleasesNameThemselves() {
        const it = open(three.concat(release("2027.1.0", [["Older", ""]])), [1420, 900]), list = findChild(it, "update-tldr")
        compare(list.entries.map(e => e.name ?? e.heading), ["BrOS 2027.1.1", "First", "Second", "Last", "BrOS 2027.1.0", "Older"])
    }
    function test_aLongListScrollsByItself() {
        const many = Array.from({length: 16}, (_, n) => ["Part " + n, "What part " + n + " does."])
        const it = open([release("2027.1.1", many)], [1420, 500]), view = findChild(it, "update-notes"), list = findChild(it, "update-tldr-list")
        verify(list.interactive)
        it.go(15)
        verify(list.contentY > 0)
        const y = view.contentY = it.place(3)
        for (let n = 0; n < 8; n++) { mouseWheel(list, 60, 60, 0, -600); wait(20) }
        tryVerify(() => list.atYEnd)
        mouseWheel(list, 60, 60, 0, -600)
        wait(50)
        compare(view.contentY, y)
    }
}
