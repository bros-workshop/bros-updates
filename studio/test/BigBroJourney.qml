import QtQuick
import QtTest

Item {
    id: journey
    required property var studio
    required property var host
    property var windowRef
    required property string out
    readonly property string t3: "bigbro.t3_aloud"
    readonly property string waitKey: "bigbro.voice"
    readonly property string wake: "bigbro.hey_bro"
    readonly property string copies: "copies.check_every_file"
    readonly property string phrase: "bigbro.wake_phrase"
    property int step: -2
    property int ticks: 0
    property bool saving: false
    property size wanted: Qt.size(950,1060)
    TestEvent { id: events }
    function find(item, match) {
        if (!item.visible) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child,match)
            if (found) return found
        }
        return null
    }
    function saved(page, ref) {
        const value=page.fields[ref]?.current
        return typeof value==="boolean" ? page.label(ref,value) : ""
    }
    function fail(why) {
        console.error("BIGBRO_FAIL",step,why,studio.status,JSON.stringify(studio.errors))
        Qt.quit()
    }
    function next() { ticks=0; step++ }
    // A late event from the previous resize can put the old size back, so a
    // step only runs once the window has really settled at the wanted size.
    function sized() {
        if (host.width===wanted.width && host.height===wanted.height) return true
        windowRef.width=wanted.width
        windowRef.height=wanted.height
        return false
    }
    function key(k,mod=Qt.NoModifier) { events.keyClick(k,mod,-1); next() }
    function click(item) {
        if (!item?.enabled) return fail("Control unavailable")
        events.mouseClick(item,item.width/2,item.height/2,Qt.LeftButton,Qt.NoModifier,-1)
        next()
    }
    function shot(name) {
        if (!out) return next()
        saving=true
        windowRef.contentItem.grabToImage(r=>{
            if (!r.saveToFile(out+"/"+name+".png")) return fail("Capture failed")
            saving=false
            next()
        })
    }
    Timer {
        interval: 70; repeat: true; running: true
        onTriggered: {
            if (journey.saving) return
            if (++journey.ticks>110) return fail("timeout at "+host.width+"x"+host.height+", wanted "+wanted.width+"x"+wanted.height)
            if (journey.ticks<3 || !studio.pages.length || host.writing) return
            const page=find(host,item=>item.stage?.wakeError!==undefined)
            if (!sized()) return
            if (step===-2) return next()
            if (step===-1) { host.openPage("bigbro"); return next() }
            if (step===0) {
                if (!page || studio.page.facts_pending) return
                if (page.stage.tool || page.trail.length) return fail("Initial preview")
                return shot("open")
            }
            if (step===1 || step>=5) {
                if (!page || studio.page.facts_pending || Object.keys(page.drafts).length) return
                if (page.unread) return fail(page.unread)
            }
            const sizes=[[560,520],[950,1060],[1366,768],[1920,1080]]
            // The first pass follows a search hit. Repeat with all three
            // saved as on, without moving the pointer to change the preview.
            if (step>=5 && step<13 || step>=21 && step<29) {
                const on=step>=21
                const at=on ? step-21 : step-5
                const [w,h]=sizes[Math.floor(at/2)]
                if (!(at%2)) { wanted=Qt.size(w,h); return next() }
                for (const ref of [t3,waitKey,wake]) {
                    const item=page.cell(ref)
                    const top=item.mapToItem(page,0,0).y
                    if (top<52 || top+item.height>page.height) return fail("Clipped voice control "+ref)
                    if (saved(page,ref)!==(on?"On":"Off")) return fail("Wrong saved setting "+ref)
                }
                if (page.problem(wake)) return fail("Stale error")
                if (!find(page.stage,item=>item.text==="Super+B") ||
                    !find(page.stage,item=>item.text==="What the mic indicators mean") ||
                    !find(page.stage,item=>item.text==="●  Mic on")) return fail("Missing mic key")
                if (find(page.stage,item=>item.truncated)) return fail("Clipped stage copy")
                if (page.trail.length!==(on?3:0)) return fail("Browsing changed a preference")
                return shot((on?"on-":"off-")+w+"x"+h)
            }
            switch (step) {
            case 1: return key(Qt.Key_F,Qt.ControlModifier)
            case 2:
                if (!host.query.activeFocus) return fail("Search focus")
                host.query.text="T3 voice"
                return next()
            case 3:
                if (host.entries[0]?.setting.key!==t3) return fail("Search route")
                return shot("search")
            case 4: return key(Qt.Key_Return)
            case 13:
                if (studio.option.key!==t3 || windowRef.activeFocusItem.ref!==t3) return fail("Arrival")
                return key(Qt.Key_Space)
            case 14:
                if (saved(page,t3)!=="On") return
                return click(page.cell(waitKey))
            case 15:
                if (saved(page,waitKey)!=="On") return
                wanted=Qt.size(560,520)
                return next()
            case 16: return click(page.cell(wake))
            case 17:
                if (!page.problem(wake)) return
                if (saved(page,wake)!=="Off" || page.trail.length!==2) return fail("Rejected wake")
                if (!page.problem(wake).endsWith("needs the full speech kit.") || !find(page.stage,item=>item.text==="Get the full speech kit" && !!item.clicked)) return fail("No kit offer")
                const wakeRow=page.cell(wake)
                if (wakeRow.mapToItem(page,0,wakeRow.height).y>page.height) return fail("Clipped wake error")
                return shot("missing-narrow")
            case 18:
                wanted=Qt.size(950,1060)
                return next()
            case 19: return shot("missing-model")
            case 20: return click(page.cell(wake))
            case 29: return click(page.cell(t3))
            case 30:
                if (saved(page,t3)!=="Off") return
                return key(Qt.Key_Z,Qt.ControlModifier)
            case 31:
                if (saved(page,t3)!=="On") return
                return click(find(page,item=>item.text==="Undo" && !!item.clicked))
            case 32:
                if (saved(page,wake)!=="Off") return
                return key(Qt.Key_Z,Qt.ControlModifier)
            case 33:
                if (saved(page,waitKey)!=="Off") return
                return key(Qt.Key_Z,Qt.ControlModifier)
            case 34:
                if (saved(page,t3)!=="Off") return
                page.reveal(copies,true)
                return next()
            case 35: return shot("copies")
            case 36: return key(Qt.Key_Space)
            case 37:
                if (saved(page,copies)!=="Off") return
                return key(Qt.Key_Z,Qt.ControlModifier)
            case 38:
                if (saved(page,copies)!=="On" || page.trail.length) return
                if (["desk","backup","backlight"].some(ref=>!page.cell(ref)?.visible)) return fail("Missing tool")
                return click(page.cell("backup"))
            case 39: return shot("backup")
            case 40: return click(page.cell("backlight"))
            case 41: return shot("brightness")
            case 42: return click(page.cell("desk"))
            case 43:
                if (page.stage.ref!=="desk" || !page.stage.tool) return fail("Desk preview")
                return shot("desk")
            case 44:
                page.reveal(phrase,true)
                return next()
            case 45:
            case 48: {
                const entry=find(page.cell(phrase),item=>item.placeholderText!==undefined && item.selectByMouse!==undefined)
                if (!entry) return fail("Missing wake phrase entry")
                entry.text=step===45 ? "thank you" : "hey computer"
                return click(find(page.cell(phrase),item=>item.text==="Save" && !!item.clicked))
            }
            case 46:
                if (!page.problem(phrase)) return
                if (!page.problem(phrase).includes("everyday talk")) return fail("Refusal reason")
                if (page.fields[phrase].current!=="Hey Bro") return fail("Refused phrase saved")
                return next()
            case 47: return shot("wake-phrase-refused")
            case 49:
                if (page.fields[phrase].current!=="Hey Computer") return
                if (page.fields[wake].label!=="Listen for “Hey Computer”") return fail("Toggle label "+page.fields[wake].label)
                if (page.stage.phrase!=="Hey Computer" || !find(page.stage,item=>item.text==="“Hey Computer”")) return fail("Stage phrase")
                return shot("wake-phrase")
            case 50:
                page.reset(phrase)
                return next()
            case 51:
                if (page.fields[phrase].current!=="Hey Bro" || page.fields[wake].label!=="Listen for “Hey Bro”") return
                console.info("BIGBRO_PASS")
                Qt.quit()
            }
        }
    }
}
