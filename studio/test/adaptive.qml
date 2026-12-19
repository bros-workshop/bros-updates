import QtQuick
import QtTest

Item {
    id:probe
    required property var windowRef
    required property var detailPane
    required property var studio
    required property var shell
    required property string out
    required property int w
    required property int h
    property int step:0
    property int ticks:0
    property string initial:""
    property string originalDeck:""
    property string candidateDeck:""
    property double start:0
    function indexOfDeck(name) {return ed.choices.findIndex(c=>c.value===name)}
    function ready(name) {
        return !ed.blocked && studio.generation!==generation && studio.option.current===name
            && studio.ridingDeck.name===name && studio.choice.value===name && !ed.draft
    }
    property int generation:0
    property int card:1
    readonly property var ids:["longboard.name","wallpapers.wallpaper.deck","topshelf.meter_layout","drip.open_pool","bouncer.background","boombox.pack","fit.look"]
    property string direct:""
    property bool taking:false
    readonly property var ed:shell.editor
    TestEvent {id:events}
    function fail(reason){console.error("ADAPTIVE_FAIL",step,reason,studio.status,JSON.stringify(studio.errors));Qt.quit()}
    function next(){step++;ticks=0}
    function click(o){
        if(!o||!o.visible||!o.enabled)return fail("missing or disabled")
        if(!events.mouseClick(o,o.width/2,o.height/2,Qt.LeftButton,Qt.NoModifier,-1))fail("click")
    }
    function layoutTiles(root){
        let count=0
        if(root.visible&&root.ref==="meter_layout"&&root.kept!==undefined){
            const top=root.mapToItem(shell,0,0),end=root.mapToItem(shell,root.width,root.height)
            if(top.x<0||top.y<0||end.x>shell.width+1||end.y>shell.height+1)fail("clipped meter layout")
            count++
        }
        for(const child of root.children||[])count+=layoutTiles(child)
        return count
    }
    function shot(name){
        taking=true
        windowRef.contentItem.grabToImage(g=>{
            if(!g.saveToFile(out+"/"+name+".png"))fail("capture")
            taking=false;next()
        })
    }
    Timer {
        running:true;repeat:true;interval:140
        onTriggered:{
            if(probe.taking)return
            if(++probe.ticks>60)return probe.fail("timeout")
            const s=probe.studio, host=probe.shell,e=probe.ed
            switch(probe.step){
            case 0:
                probe.windowRef.width=probe.w;probe.windowRef.height=probe.h
                if(!s.pages.length||s.providerJobs||s.providers.length||probe.ticks<7)return
                console.info("INSTALLED",s.pages.length,s.pages.reduce((n,p)=>n+s.options(p).length,0),host.width,host.height,"cards",host.landing.tiles.count)
                if(probe.direct){
                    if(s.page.id+"."+s.option.key!==probe.direct)return probe.fail("deep link")
                    console.info("DIRECT",host.product,probe.direct,host.detail,s.page.fact_error||"",e.blocked)
                    const pane=probe.direct==="drip.per_app"?e.rules?.viewport:probe.detailPane
                    if(host.detail&&pane)console.info("DETAIL HEIGHT",pane.contentHeight,pane.height)
                    if(probe.direct==="drip.per_app"){
                        if(!pane?.visible||!e.rules.ready||pane.contentHeight>pane.height+1)return probe.fail("app rule layout")
                        const rules=e.rules
                        if(rules.names.length>1)rules.select(rules.names[1])
                        probe.initial=rules.selected
                        probe.generation=s.generation
                        rules.change("duration",rules.saved.duration===3?2:3)
                        if(!rules.draft)return probe.fail("app rule draft")
                        probe.step=98
                        events.keyClick(Qt.Key_Escape,Qt.NoModifier,-1)
                        return
                    }
                    probe.step=99;probe.shot("direct");return
                }
                if(host.landing.tiles.count<probe.ids.length)return probe.fail("featured controls missing")
                probe.shot("showroom")
                break
            case 98:
                if(!e.rules||e.rules.draft||e.rules.selected!==probe.initial||s.generation!==probe.generation||
                        e.rules.value("duration")!==e.rules.saved.duration)return probe.fail("app rule Escape")
                probe.step=99;probe.shot("direct");return
            case 1:probe.click(host.landing.tiles.itemAt(0));probe.next();break
            case 2:
                if(!e.choices.length||s.providerJobs||probe.ticks<5)return
                if(s.page.id!=="longboard"||s.option.key!=="name")return probe.fail("wrong route")
                if(e.blocked||probe.ticks<10||!e.sampleReady)return
                probe.originalDeck=e.saved
                probe.candidateDeck=e.saved==="vaporwave"?"hyperborea":"vaporwave"
                if(probe.indexOfDeck(probe.candidateDeck)<0||!e.sample.picture||!e.sample.colors?.length)
                    return probe.fail("missing Deck sample")
                console.info("SAMPLES",e.choices.map(c=>c.value+"="+(c.sample?.colors?.length??0)).join(","))
                probe.step=29
                probe.shot("theme");break
            case 30:{
                const n=probe.indexOfDeck(probe.candidateDeck)
                e.move(n)
                if(e.draft||e.keep.enabled||e.featured.value!==probe.candidateDeck)
                    return probe.fail("focus changed Deck")
                events.keyClick(Qt.Key_Return,Qt.NoModifier,-1)
                probe.next();break
            }
            case 31:
                if(probe.ticks<4||!e.sampleReady)return
                if(!e.draft||!e.keep.enabled||s.ridingDeck.name!==probe.originalDeck)
                    return probe.fail("Deck draft")
                probe.shot("draft");break
            case 32:{
                const b=e.compareButton
                if(!events.mousePress(b,b.width/2,b.height/2,Qt.LeftButton,Qt.NoModifier,-1))return probe.fail("compare")
                probe.next();break
            }
            case 33:
                if(probe.ticks<4||!e.sampleReady)return
                console.info("COMPARE",e.compareButton.pressed,e.compareButton.enabled,e.comparing,e.featured.value,e.saved,probe.originalDeck,e.keep.enabled,JSON.stringify(s.option.current))
                if(!e.comparing||e.featured.value!==probe.originalDeck||e.keep.enabled)return probe.fail("saved comparison")
                probe.shot("compare");break
            case 34:{
                const b=e.compareButton
                events.mouseRelease(b,b.width/2,b.height/2,Qt.LeftButton,Qt.NoModifier,-1)
                if(e.featured.value!==probe.candidateDeck)return probe.fail("lost draft")
                events.keyClick(Qt.Key_Escape,Qt.NoModifier,-1)
                probe.next();break
            }
            case 35:
                if(!host.editing||e.draft||s.history[s.token]||s.choice.value!==probe.originalDeck)
                    return probe.fail("Escape did not cancel")
                probe.click(e.tiles.itemAt(probe.indexOfDeck(probe.candidateDeck)))
                probe.click(e.undo)
                if(e.draft||s.choice.value!==probe.originalDeck)return probe.fail("button did not cancel")
                console.info("DECK_CANCEL",s.choice.value)
                probe.click(e.tiles.itemAt(probe.indexOfDeck(probe.candidateDeck)))
                probe.generation=s.generation
                probe.start=Date.now()
                probe.click(e.keep)
                if(e.keep.enabled||e.undo.enabled)return probe.fail("duplicate submit")
                probe.next();break
            case 36:
                if(!probe.ready(probe.candidateDeck))return
                if(s.history[s.token]?.value!==probe.originalDeck||!e.undo.enabled||e.partial)
                    return probe.fail("missing Deck Undo")
                console.info("DECK_SAVED",s.choice.value,Date.now()-probe.start,"ms")
                probe.next();break
            case 37:
                if(probe.ticks<5||!e.sampleReady)return
                probe.shot("saved");break
            case 38:
                probe.generation=s.generation
                probe.start=Date.now()
                probe.click(e.undo);probe.next();break
            case 39:
                if(!probe.ready(probe.originalDeck))return
                if(s.history[s.token]||e.undo.enabled||e.keep.enabled)return probe.fail("stale Deck history")
                console.info("DECK_UNDO",s.choice.value,Date.now()-probe.start,"ms")
                probe.step=3;probe.ticks=0;break
            case 3:host.select("motif");probe.next();break
            case 4:
                if(e.blocked||!e.tiles.count)return
                probe.initial=s.option.current
                e.move(1)
                if(!s.hoverChoice||e.draft)return probe.fail("passive preview")
                probe.click(e.tiles.itemAt(1));probe.next();break
            case 5:
                if(!e.keep.enabled)return
                probe.generation=s.generation
                probe.click(e.keep);probe.next();break
            case 6:
                if(s.generation===probe.generation||e.blocked)return
                if(s.option.current===probe.initial||!s.history[s.token])return probe.fail("save")
                console.info("SAVED",s.option.key,s.option.current)
                probe.generation=s.generation
                probe.click(e.undo);probe.next();break
            case 7:
                if(s.generation===probe.generation||e.blocked)return
                if(s.option.current!==probe.initial||s.history[s.token])return probe.fail("undo")
                console.info("UNDO",s.option.key,s.option.current)
                host.browse("directory");probe.next();break
            case 8:probe.shot("directory");break
            case 9:
                host.search()
                host.query.text="wifi"
                probe.next();break
            case 10:
                if(!host.entries.length||probe.ticks<3)return
                console.info("WIFI",host.entries.map(r=>r.id||r.link.subtitle).join(","))
                if(!host.entries.some(r=>r.link?.args[1]==="wifi")||!host.entries.some(r=>r.page?.id==="roam"))return probe.fail("Wi-Fi routing")
                probe.shot("search");break
            case 11:
                host.query.text="kickflip.backdrop"
                if(host.browser.current?.id!=="kickflip.backdrop")return probe.fail("search")
                events.keyClick(Qt.Key_Return,Qt.NoModifier,-1)
                probe.next();break
            case 12:
                if(s.option.key!=="backdrop"||!e.tiles.count||probe.ticks<5)return
                e.move(1)
                if(e.draft||!s.hoverChoice)return probe.fail("focus wrote")
                probe.next();break
            case 13:probe.shot("cube");break
            case 14:
                host.back()
                if(host.mode!=="index"||host.query.text!=="kickflip.backdrop")return probe.fail("return path")
                host.browse("home")
                probe.next();break
            case 15:
                if(probe.ticks<2)return
                probe.click(host.landing.tiles.itemAt(probe.card))
                probe.next();break
            case 16:
                if(probe.ticks<5||!!s.page.facts_pending||!!s.loadingChoices[s.token])return
                if(s.page.id+"."+s.option.key!==probe.ids[probe.card])return probe.fail("card route")
                console.info("FEATURED",s.page.id,s.option.key,e.tiles.count,e.choices.length,"blocked",e.blocked,s.page.fact_error||"")
                if(s.page.one_page){
                    if(!host.paged||host.detail)return probe.fail("expected a one-page editor")
                    if(s.page.id==="topshelf"&&probe.layoutTiles(host)!==7)return probe.fail("missing meter layout")
                    probe.shot(s.page.id)
                    break
                }
                if(e.tiles.count){
                    for(let k=0;k<e.tiles.count;k++){
                        const item=e.tiles.itemAt(k), end=item.mapToItem(host,item.width,item.height)
                        if(end.x>host.width+1||end.y>host.height+1)return probe.fail("offscreen tile")
                    }
                }
                if(["drip","fit"].includes(s.page.id))probe.shot(s.page.id)
                else probe.next()
                break
            case 17:
                if(++probe.card<probe.ids.length){host.browse("home");probe.step=15;probe.ticks=0}
                else probe.next()
                break
            default:console.info("ADAPTIVE_PASS");Qt.quit()
            }
        }
    }
}
