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

    Component { id: archive; Studio.ReleaseHistory {} }
    function test_browseAndReturn_data() { return [{tag:"wide", w:1180}, {tag:"narrow", w:480}] }
    function test_browseAndReturn(data) {
        const own = three.concat(release("2027.1.0", [["Skipped", ""]]))
        const older = release("2026.11.0", [["Original", ""]])
        let calls = 0
        const app = {calm:true, run:(args, reply)=>{
            compare(args, ["release-history"])
            ++calls
            reply({releases:own.concat(older).map(r=>Object.assign({preview:r.sections[0].heading},r))})
        }}
        const it = createTemporaryObject(archive, test, {width:data.w, height:460,
            controls:{app, narrow:data.w<830, leaflet:own}})
        waitForRendering(it)
        const button = findChild(it,"release-history"), list = findChild(it,"release-list")
        compare(calls,0)
        mouseClick(button)
        tryCompare(list,"count",3)
        keyClick(Qt.Key_Down)
        keyClick(Qt.Key_End)
        compare(list.currentIndex,2)
        keyClick(Qt.Key_Return)
        compare(it.choice.tag,older.tag)
        compare(list.visible,false)
        mouseClick(button)
        mouseClick(list.itemAtIndex(1))
        compare(it.choice.tag,own[1].tag)
        mouseClick(findChild(it,"current-release"))
        compare(it.choice,null)
        compare(findChild(it,"update-tldr").blocks.length,2)
        compare(calls,1)
    }

    function test_wrappedCommand() {
        const notes=release("2026.12.6", [["Three new Decks",""]])
        notes.rows[3][2]="Say bro"
        notes.rows[4][2]="ride Moonshine."
        notes.rows[5][2]="- Try another Deck."
        const app={calm:true,run:(args,reply)=>reply({releases:[notes]})}
        const it=createTemporaryObject(archive,test,{width:480,height:400,
            controls:{app,narrow:true,leaflet:three}})
        waitForRendering(it)
        mouseClick(findChild(it,"release-history"))
        const field=findChild(it,"release-search")
        field.text="moonshine. - try"
        compare(it.results.length,0)
        field.text="BRO  ride moonshine"
        compare(it.results.length,1)
        compare(it.results[0].preview,"Say bro ride Moonshine.")
        compare(it.results[0].match,3)
        compare(it.results[0].matchEnd,4)
        compare(notes.rows[3][2],"Say bro")
    }

    function test_topicSpellings(){
        const notes=release("2026.12.6",[["Network",""]])
        notes.rows[3][2]="Super+G opens Wi‑Fi settings."
        notes.rows[4][2]="Home WiFi"
        notes.rows[5][2]="settings won’t change on 2026.12.6."
        notes.rows[6][2]="Check Wi"
        notes.rows[7][2]="Fi settings."
        notes.rows[8][2]="- Wi-Fi"
        notes.rows[9][2]="- settings"
        notes.rows[10][2]="Kiwi fields and sign‐in."
        const app={calm:true,run:(args,reply)=>reply({releases:[notes]})}
        const it=createTemporaryObject(archive,test,{width:480,height:400,
            controls:{app,narrow:true,leaflet:three}})
        waitForRendering(it)
        mouseClick(findChild(it,"release-history"))
        const field=findChild(it,"release-search")
        for(const query of ["super g","superg","2026126","2026 12 6","wi.fi","wifi - settings"]){
            field.text=query
            compare(it.results.length,0)
        }
        for(const query of ["super+g","2026.12.6","won't","sign-in"]){
            field.text=query
            compare(it.results.length,1)
        }
        field.text="wifi"
        compare(it.results[0].passages.map(p=>p.match),[3,4,6,8])
        for(const query of ["Wi-Fi","wifi","Wi  Fi","wi‑fi","WI‐FI"]){
            field.text=query+" settings"
            compare(it.results[0].passages.map(p=>p.match),[3,4,6])
            compare(it.results[0].preview,notes.rows[3][2])
        }
        keyClick(Qt.Key_Return)
        compare(it.passage.match,3)
        keyClick(Qt.Key_F3)
        compare(it.passage.match,4)
        compare(it.passage.matchEnd,5)
        keyClick(Qt.Key_F3)
        compare(it.passage.match,6)
        compare(it.passage.matchEnd,7)
        keyClick(Qt.Key_F3,Qt.ShiftModifier)
        compare(it.passage.match,4)
    }

    function test_passages_data(){return [{tag:"compact",w:440},{tag:"desktop",w:1180}]}
    function test_passages(data){
        const notes=release("2026.12.5",[["Little Bro",""],["Commands",""]])
        notes.rows[3][2]="Try Little Bro with Little Bro on the desktop."
        notes.rows[4][2]="Give Little"
        notes.rows[5][2]="Bro a hat."
        notes.rows[6][2]="Little"
        notes.rows[7][2]="- Bro starts a new item."
        notes.rows[8][2]="Say bro"
        notes.rows[9][2]="ride"
        notes.rows[10][2]="Moonshine."
        notes.rows[11][2]="Little"
        notes.rows[14][2]="Bro is in another section."
        notes.rows[19][2]="Play with Little Bro."
        const source=JSON.stringify(notes)
        const app={calm:true,run:(args,reply)=>reply({releases:[notes]})}
        const it=createTemporaryObject(archive,test,{width:data.w,height:440,
            controls:{app,narrow:data.w<830,leaflet:three}})
        waitForRendering(it)
        const button=findChild(it,"release-history"),field=findChild(it,"release-search")
        const steps=findChild(it,"match-steps"),view=findChild(it,"update-notes")
        const next=findChild(it,"next-match"),back=findChild(it,"previous-match")
        mouseClick(button)
        field.text="little bro"
        compare(it.results.length,1)
        compare(it.results[0].preview,notes.rows[3][2])
        compare(it.results[0].passages.map(p=>p.match),[2,3,4,19])
        keyClick(Qt.Key_Return)
        verify(steps.visible)
        const tag=findChild(it,"release-context")
        verify(tag.visible && !tag.truncated)
        verify(tag.text.includes("2026.12.5"))
        verify(tag.x+tag.width<=steps.x)
        compare(it.position,1)
        compare(it.passage.match,3)
        button.forceActiveFocus(Qt.TabFocusReason)
        keyClick(Qt.Key_Tab)
        verify(back.activeFocus && back.ringed)
        keyClick(Qt.Key_Tab)
        verify(next.activeFocus && next.ringed)
        keyClick(Qt.Key_F3)
        compare(it.passage.match,4)
        compare(it.passage.matchEnd,5)
        mouseClick(next)
        compare(it.passage.match,19)
        tryVerify(()=>view.contentY>0)
        keyClick(Qt.Key_F3)
        compare(it.passage.match,2)
        tryVerify(()=>view.contentY<2)
        keyClick(Qt.Key_F3,Qt.ShiftModifier)
        compare(it.passage.match,19)
        mouseClick(back)
        compare(it.passage.match,4)
        mouseClick(button)
        verify(!steps.visible)
        compare(field.text,"little bro")
        field.text="bro ride moonshine"
        compare(it.results[0].passages.length,1)
        keyClick(Qt.Key_Return)
        compare(it.passage.match,8)
        compare(it.passage.matchEnd,10)
        verify(!steps.visible)
        keyClick(Qt.Key_F3)
        compare(it.passage.match,8)
        mouseClick(button)
        field.text="little - bro"
        compare(it.results.length,0)
        keyClick(Qt.Key_Escape)
        compare(field.text,"")
        mouseClick(findChild(it,"current-release"))
        verify(!steps.visible)
        compare(JSON.stringify(notes),source)
    }

    function test_searchAndClear() {
        const app = {calm:true,run:(args, reply)=>reply({releases:three})}
        const it = createTemporaryObject(archive,test,{width:480,height:400,
            controls:{app,narrow:true,leaflet:three}})
        waitForRendering(it)
        const button=findChild(it,"release-history"), list=findChild(it,"release-list")
        const field=findChild(it,"release-search")
        mouseClick(button)
        tryCompare(field,"activeFocus",true)
        field.text="  LINE  6 of what LAST "
        tryCompare(list,"count",1)
        verify(list.currentItem.modelData.preview.includes("Line 6 of what Last"))
        keyClick(Qt.Key_Return)
        tryCompare(list,"visible",false)
        const view=findChild(it,"update-notes")
        tryVerify(()=>view.contentY>0)
        compare(it.choice.rows[it.choice.match][2],list.currentItem.modelData.preview)
        mouseClick(button)
        compare(list.count,1)
        field.text="missing word"
        tryCompare(list,"count",0)
        keyClick(Qt.Key_Return)
        verify(list.visible)
        keyClick(Qt.Key_Escape)
        compare(field.text,"")
        tryCompare(list,"count",1)
        field.text="Line 6"
        keyClick(Qt.Key_Down)
        keyClick(Qt.Key_Escape)
        compare(field.text,"")
        field.text="nothing"
        mouseClick(findChild(it,"clear-release-search"))
        compare(field.text,"")
        verify(field.activeFocus)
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
