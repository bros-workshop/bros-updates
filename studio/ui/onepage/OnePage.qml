import QtQuick
import QtQuick.Controls
import "../Nav.js" as Nav
import "../adaptive" as A
// Named so the shell reads the folder. A page picks its stage by file name.
import "../stages" as Stages

// One scroll with every control a page declares in `one_page`, beside one live
// stage. A control may belong to another page. It is still read from and saved
// to its owner, so nothing here keeps a second copy of a setting.
FocusScope {
    id:panel
    required property var app
    property var host:null
    property alias stage:stageLoader.item
    readonly property var page:app.page
    // Only a changed layout rebuilds the controls. Saves replace every page object.
    readonly property string layoutKey:JSON.stringify(page.one_page||null)
    readonly property var layout:JSON.parse(layoutKey)||({groups:[]})
    readonly property bool bar:layout.stage==="TopShelf"
    readonly property var sections:bar?layout.groups.filter(g=>g.piece).concat(layout.groups.filter(g=>!g.piece)):layout.groups
    readonly property bool beside:width>=780&&width/Math.max(1,height)>1.12
    readonly property int gap:beside?16:10
    readonly property real stageWidth:beside?Math.round(width*(bar?.43:width>1500?.56:.53)):width
    readonly property color glow:badge.glow
    readonly property color backdrop:host?"#081322":"black"

    // Where the saved value comes from.
    function resolve(ref) {
        const own=app.options(page).find(o=>o.key===ref)
        if(own)return {page:page,option:own}
        const at=ref.indexOf("."),other=app.known(ref.slice(0,at))
        const option=other&&app.options(other).find(o=>o.key===ref.slice(at+1))
        return option?{page:other,option:option}:null
    }
    readonly property var refs:layout.groups.reduce((all,g)=>all.concat(...g.controls),[])
    readonly property var fields:{
        app.revision
        const found={}
        for(const ref of refs.concat(...Object.values(layout.needs||{}).map(list=>list.map(n=>n.key)))){
            const owner=resolve(ref)
            if(owner)found[ref]=Object.assign({page_id:owner.page.id,loading:owner.option.source==="pending"},owner.option)
        }
        return found
    }
    readonly property var owners:Array.from(new Set(refs.map(r=>resolve(r)?.page).filter(Boolean)))
    onOwnersChanged:Qt.callLater(askOwners)
    Component.onCompleted:Qt.callLater(askOwners)
    Component.onDestruction:silence()
    function askOwners() {
        for(const owner of owners)
            if(owner.facts_pending&&!owner.facts_requested){
                owner.facts_requested=true
                app.refreshFacts(owner,app.generation)
            }
    }

    // A page with `try_on` plays every change on the real thing, and Keep saves them (Fitting.qml). Otherwise a click
    // is a save.
    readonly property var fitting:app.fitting
    readonly property bool tries:fitting.on
    readonly property bool trying:tries&&fitting.wearing&&!fitting.atOnce
    readonly property var editor:barLoader.item
    readonly property string outfit:{
        if(bar&&fitting.picked[fitting.picked.length-1]==="bar")return editor?.outfit||"your bar"
        const keys=fitting.picked.filter(k=>fitting.worn[k])
        if(keys.length!==1)return keys.length+" settings"
        const name=fields[keys[0]]?.label||"",now=label(keys[0],value(keys[0]))
        return name===now?name:name+(String(now).includes(" ")?": ":" ")+now
    }
    // The last thing touched. The stage stays on it.
    property string last:""
    // Pointing at a choice shows it on the real thing until the pointer leaves. A choice in `on_click` moves the windows,
    // and with them the tile under the pointer, so it waits for the click.
    property string peeked:""
    property var done:null
    readonly property var pointed:{
        const field=tries&&fitting.live&&shown&&!sliding&&!same(done,shown)&&!(layout.on_click||[]).includes(shown.ref)?fields[shown.ref]:null
        if(!field||!["choice","toggle","multi","order"].includes(field.type))return null
        const now=value(shown.ref),list=["multi","order"].includes(field.type)
        if(list?!now||now.includes(shown.value):shown.value===now)return null
        if(list&&now.length&&plays.includes(shown.ref))return null
        return {[shown.ref]:list?now.concat([shown.value]):shown.value}
    }
    onPointedChanged:{
        const want=pointed?JSON.stringify(pointed):""
        if(want===peeked)return
        peeked=want
        // A click on the choice has just put it on for good.
        if(!want&&shown&&same(done,shown))return
        fitting.ask({peek:pointed})
    }
    onShownChanged:{
        if(!same(done,shown))done=null
        if(shown&&!sliding)Qt.callLater(play,shown.ref,shown.value)
    }
    // Some settings show only when something happens. Pointing at one makes it happen, once and for a moment.
    readonly property var plays:layout.plays||[]
    // It can't always: the island is off, or notifications are on hold. Then the stage has a picture.
    property bool mute:false
    readonly property bool ready:tries&&fitting.live
    onReadyChanged:if(ready&&shown&&!sliding)Qt.callLater(play,shown.ref,shown.value)
    function play(ref,v){if(ready&&plays.includes(ref))fitting.ask({play:{[ref]:v}},reply=>mute=!reply.ok)}
    function wear(ref,v) {
        last=ref
        done=shown
        fitting.wear(ref,v)
    }
    // Once the strip is there, what was just clicked is still in view.
    onTryingChanged:if(trying)Qt.callLater(()=>{
        const item=cell(last)
        if(!item)return
        const under=item.mapToItem(column,0,0).y+item.height+10-scroll.contentY-scroll.height
        if(under<=0)return
        glide.stop()
        glide.to=scroll.contentY+under
        app.calm?scroll.contentY=glide.to:glide.start()
    })

    // A click shows at once. Saves go out one after another behind it.
    property var drafts:({})
    property var queue:[]
    property var sending:null
    // What Undo steps back through. It waits while another page is open.
    readonly property var trail:app.trails[page.id]||[]
    function track(list){app.trails=Object.assign({},app.trails,{[page.id]:list})}
    function value(ref) {
        if(drafts[ref]!==undefined)return drafts[ref]
        // What is tried on is asked here, so a moving slider does not build every control's field again.
        const on=tries?fitting.worn[ref]:undefined
        if(on)return on.now
        const field=fields[ref]
        return field?field.current??field.default:undefined
    }
    function label(ref,v) {
        const field=fields[ref]
        if(!field)return ""
        const choice=(field.choices||[]).find(c=>c.value===v)
        if(choice)return String(choice.label??choice.value)
        if(typeof v==="boolean")return v?"On":"Off"
        return String(v??"")+(field.unit==="%"?"%":field.unit?" "+field.unit:"")
    }
    function hold(ref,v) {
        const next=Object.assign({},drafts)
        if(v===undefined)delete next[ref]
        else next[ref]=v
        drafts=next
    }
    function set(ref,v,back) {
        const field=fields[ref],now=queue.find(j=>j.ref===ref)?.value??(sending?.ref===ref?sending.value:field?.current??field?.default)
        if(!field||field.loading)return
        if(tries){
            wear(ref,v)
            if(drafts[ref]!==undefined)hold(ref,undefined)
            if(field.type==="slider")play(ref,v)
            return
        }
        if(v===now&&!back){hold(ref,drafts[ref]===undefined?undefined:v);return}
        if(!back){
            const owner=resolve(ref),prior=app.snapshot(owner.page,owner.option)
            const first=drafts[ref]===undefined||prior.value===now
            track(trail.concat([{ref:ref,value:now,reset:first&&app.undoUsesReset(owner.option,prior)}]).slice(-40))
        }
        // A profile can change the inherited value while this page is open.
        hold(ref,bar&&back?.reset?undefined:v)
        queue=queue.filter(j=>j.ref!==ref).concat([{ref:ref,op:back?.reset?"unset":"set",value:v,undoing:!!back}])
        pump()
    }
    // A moving slider.
    function drag(ref,v){tries&&!plays.includes(ref)?wear(ref,v):hold(ref,v)}
    function headerFocus(){
        const first=trying?putBack:backButton.visible?backButton:actions
        first.forceActiveFocus(Qt.TabFocusReason)
    }
    function popupButton(button){
        if(!menu.visible&&!resetShelf.visible)return false
        const arrows=["up","down","left","right"]
        if(resetShelf.visible){
            if(button==="b")resetShelf.close()
            else if(button==="a")(clear.activeFocus?clear:cancel).click()
            else if(arrows.includes(button))(clear.activeFocus?cancel:clear).forceActiveFocus(Qt.TabFocusReason)
        }else if(button==="b")menu.close()
        else if(button==="a")menu.itemAt(menu.currentIndex)?.click()
        else if(arrows.includes(button)){
            const step=button==="up"||button==="left"?-1:1
            let i=menu.currentIndex
            for(let n=0;n<menu.count;n++){
                i=(i+menu.count+step)%menu.count
                const item=menu.itemAt(i)
                if(item.visible&&item.enabled){menu.currentIndex=i;item.forceActiveFocus(Qt.TabFocusReason);break}
            }
        }
        return true
    }
    function undo() {
        if(bar&&fitting.bar){fitting.piece({op:"undo"});return}
        if(tries){trying?fitting.putBack():fitting.undo();return}
        if(!trail.length)return
        const last=trail[trail.length-1]
        track(trail.slice(0,-1))
        reveal(last.ref)
        set(last.ref,last.value,last)
    }
    // An unset asks the owner to resolve the active Deck and profile again.
    function reset(ref) {
        if(tries){
            last=ref
            fitting.ask({unset:ref},()=>{if(fitting.atOnce)fitting.keep()})
            return
        }
        const previous=value(ref)
        track(trail.concat([{ref:ref,value:previous,reset:false}]).slice(-40))
        hold(ref,undefined)
        queue=queue.concat([{ref:ref,op:"unset"}])
        pump()
    }
    function act(ref) {
        queue=queue.concat([{ref:ref,op:"action"}])
        pump()
    }
    function pump() {
        if(sending||!queue.length||Object.values(app.pending).some(Boolean))return
        const job=queue[0],owner=resolve(job.ref)
        queue=queue.slice(1)
        if(!owner)return
        const id=app.rowId(owner.page,owner.option)
        sending=job
        app.write(job.op,job.value,job.undoing,false,owner.page,owner.option)
        if(!app.pending[id]){
            // The app is asking for a confirmation, or cannot take this one.
            sending=null
            hold(job.ref,undefined)
        }
    }
    function settle() {
        if(sending){
            const owner=resolve(sending.ref)
            if(owner&&app.pending[app.rowId(owner.page,owner.option)])return
            if(owner&&app.errors[app.rowId(owner.page,owner.option)]){
                if(!queue.some(j=>j.ref===sending.ref))hold(sending.ref,undefined)
                track(trail.filter(t=>t.ref!==sending.ref))
            }
            sending=null
        }
        pump()
        Qt.callLater(release)
    }
    // An owner may tidy typed text ("hey computer" saves as "Hey Computer").
    function settled(field,v) {
        const tidy=x=>field.type==="text"&&typeof x==="string"?x.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,""):JSON.stringify(x)
        return tidy(field.current)===tidy(v)
    }
    function release() {
        // Let go of a shown value once its owner reports the same one.
        const next={}
        for(const ref in drafts)
            if(sliding===ref||sending?.ref===ref||queue.some(j=>j.ref===ref)||!fields[ref]||fields[ref].loading
                    ||!settled(fields[ref],drafts[ref])&&!resolve(ref)?.page.fact_error)next[ref]=drafts[ref]
        if(Object.keys(next).length!==Object.keys(drafts).length)drafts=next
    }
    property string sliding:""
    Connections {
        target:panel.app
        function onPendingChanged(){panel.settle()}
        function onDefaultsRestored(pageId){
            if(!panel.bar||pageId!==panel.page.id)return
            // Old individual edits cannot undo a reset of the whole page.
            panel.track([])
            panel.drafts={}
            panel.requested=""
            panel.lit=""
            panel.jump(0)
        }
        function onRevisionChanged(){panel.release()}
        function onGenerationChanged(){panel.release();Qt.callLater(panel.askOwners)}
    }
    readonly property string unread:owners.map(p=>p.fact_error||"").find(Boolean)||""
    function problem(ref) {
        const owner=resolve(ref)
        return owner?app.errors[app.rowId(owner.page,owner.option)]||"":""
    }
    // The first thing that keeps this control from having an effect.
    // Some pages fold inactive controls. Keep a direct search hit in place
    // with a way to activate it, even if several conditions apply.
    property string requested:""
    function blocker(ref) {
        for(const need of layout.fold||[])
            if(need.controls.includes(ref)&&!need.is.includes(value(need.key)))return need
        for(const need of (layout.needs||{})[ref]||[]){
            const now=value(need.key)
            if(fields[need.key]&&(need.is?!need.is.includes(now):need.not.includes(now)))return need
        }
        return null
    }
    function fix(need) {
        if(need.set!==undefined)set(need.key,need.set)
        else reveal(need.key)
    }

    // What the stage is showing. Leaving a control returns it to the saved state.
    property var over:null
    property var tabbed:null
    property var tapped:null
    property var shown:null
    readonly property var wanted:sliding?{ref:sliding,value:value(sliding)}:over||tabbed||tapped
    onWantedChanged:wanted?(shown?enter.restart():(shown=wanted)):leave.restart()
    Timer {id:enter;interval:45;onTriggered:if(panel.wanted)panel.shown=panel.wanted}
    Timer {id:leave;interval:260;onTriggered:if(!panel.wanted)panel.shown=null}
    Timer {id:fade;interval:7000;onTriggered:panel.tapped=null}
    function same(a,b){return !!a&&!!b&&a.ref===b.ref&&a.value===b.value}
    property double moved:0
    property var resting:null
    HoverHandler {
        property point last
        onPointChanged:{
            const at=point.position
            if(Math.abs(at.x-last.x)+Math.abs(at.y-last.y)<1)return
            last=at
            panel.moved=Date.now()
            if(panel.resting){panel.over=panel.resting;panel.resting=null}
        }
    }
    function point(ref,v,on){
        const spot={ref:ref,value:v}
        // A control that slides under a resting pointer does not take over from the keyboard.
        if(on&&tabbed&&Date.now()-moved>120){resting=spot;return}
        if(same(resting,spot))resting=null
        if(on)over=spot
        else if(same(over,spot))over=null
    }
    function tab(ref,v,on){
        const spot={ref:ref,value:v}
        if(on){tabbed=spot;over=null}
        else if(same(tabbed,spot))tabbed=null
    }
    function tap(ref,v){tapped={ref:ref,value:v};fade.restart()}

    // Sound plays from its own button only, through its owner's audition.
    property string audible:""
    property var player:null
    function silence(){const job=player;player=null;audible="";if(job?.running)job.signal(15)}
    function listen(ref,v) {
        const id=ref+JSON.stringify(v),again=audible===id,owner=resolve(ref)
        silence()
        if(again||!owner)return
        tap(ref,v)
        audible=id
        app.mark(owner.page,owner.option,"")
        const job=app.run(["audition",owner.page.id,owner.option.key,JSON.stringify(v)],reply=>{
            if(player!==job)return
            player=null;audible=""
            if(!reply.ok)app.mark(owner.page,owner.option,reply.error)
        })
        player=job
    }
    onVisibleChanged:if(!visible)silence()

    // Arriving from search, a command or a reason lands on the control and lights it.
    property string lit:""
    Timer {id:glowing;interval:2600;onTriggered:panel.lit=""}
    function cell(ref) {
        for(let g=0;g<groups.count;g++){
            const found=groups.itemAt(g)?.find(ref)
            if(found)return found
        }
        return null
    }
    function reveal(ref,focus) {
        if(bar&&!editor?.bar&&(!fitting.answered||fitting.live))return false
        if(editor&&editor.reveal(ref,focus))return true
        const item=cell(ref)
        if(!item)return false
        if(bar&&tapped?.ref!==ref)tapped=null
        last=ref
        if(layout.fold&&requested!==ref){
            requested=ref
            Qt.callLater(()=>{if(requested===ref)reveal(ref,focus)})
            return true
        }
        // Focus can request its own scroll. Let the arrival take precedence.
        if(bar&&focus)item.take()
        const y=item.mapToItem(column,0,0).y
        glide.stop()
        // On a stacked bar page put the target just below the fixed preview.
        // Centering it leaves fragments of the preceding row above the title.
        const inset=bar&&!beside?(ref==="meter_layout"?y:8):Math.max(0,Math.min(90,(scroll.height-item.height)/2))
        glide.to=Math.max(0,Math.min(y-inset,column.height-scroll.height+scroll.bottomMargin))
        app.calm?scroll.contentY=glide.to:glide.start()
        lit=ref
        locate()
        glowing.restart()
        if(!bar&&focus)item.take()
        return true
    }
    property string arrival:""
    function arrive() {
        // The editor can be rebuilt while its rows are still being measured.
        if(arrival&&column.height>scroll.height*.5&&reveal(arrival,true))arrival=""
    }
    Timer {running:!!panel.arrival&&panel.visible;interval:60;repeat:true;onTriggered:panel.arrive()}
    function show(item) {
        const y=item.mapToItem(column,0,0).y
        if(y<scroll.contentY+8||y+item.height>scroll.contentY+scroll.height-8){
            glide.stop()
            glide.to=Math.max(0,Math.min(y-scroll.height*.3,column.height-scroll.height+scroll.bottomMargin))
            app.calm?scroll.contentY=glide.to:glide.start()
        }
    }

    Keys.onPressed:event=>{
        if(editor&&editor.key(event.key,event.modifiers)){event.accepted=true;return}
        if(event.modifiers&Qt.ControlModifier&&event.key===Qt.Key_Z)undo()
        else if(event.key===Qt.Key_PageDown||event.key===Qt.Key_PageUp){
            glide.stop()
            scroll.contentY=Math.max(0,Math.min(column.height-scroll.height+scroll.bottomMargin,
                scroll.contentY+(event.key===Qt.Key_PageDown?1:-1)*scroll.height*.8))
        }else return
        event.accepted=true
    }

    Item {
        id:head;width:parent.width;height:panel.bar?38:44
        A.Chip {
            // The window's own "‹ Toggles" already goes back there.
            id:backButton;visible:!!panel.host&&!(panel.host.toggles&&panel.host.backLabel==="Toggles");y:panel.bar?2:5;width:visible?(panel.bar&&panel.host.backLabel==="All controls"?112:panel.bar?76:panel.beside?92:84):0
            text:"‹ "+(panel.host?.backLabel||"Back")
            onClicked:panel.host.back()
        }
        A.Mark {id:badge;x:backButton.visible?backButton.width+(panel.bar?10:4):0;y:panel.bar?2:0;width:panel.bar?34:44;height:width;name:panel.page.id||""}
        A.Label {
            id:title;x:badge.x+badge.width+(panel.bar?10:2);height:head.height;font.pixelSize:panel.bar?21:22;font.weight:Font.DemiBold
            text:Nav.pageTitle(panel.page);width:Math.min(implicitWidth,tools.x-x-8)
        }
        Rectangle {
            visible:panel.bar&&!!panel.fitting.bar&&width>48
            x:title.x+title.width+10;y:7;height:24;width:Math.max(0,Math.min(from.implicitWidth+20,tools.x-x-6))
            radius:12;color:"#1450d8df";border.color:"#4450d8df"
            A.Label {
                id:from;anchors.centerIn:parent;width:parent.width-14
                text:(panel.fitting.bar?.name||"")+(panel.fitting.bar?.changed?", changed":"")
                font.pixelSize:13;color:panel.glow;font.weight:Font.DemiBold
            }
        }
        Row {
            visible:!panel.bar&&panel.beside&&scroll.contentHeight>scroll.height&&width<tools.x-x-20
            x:title.x+title.width+20;y:6;spacing:2
            Repeater {
                model:panel.layout.groups.length
                A.Chip {
                    required property int index
                    text:panel.layout.groups[index].title;quiet:true;height:32
                    picked:panel.section===index
                    onClicked:panel.jump(index)
                }
            }
        }
        Row {
            id:tools;anchors.right:parent.right;y:panel.bar?2:5;spacing:panel.bar?8:6
            A.Chip {
                visible:panel.bar&&!!panel.fitting.bar?.changed
                text:head.width<880?"Go back":"Go back to "+(panel.fitting.bar?.name||"")
                width:Math.min(220,implicitWidth)
                onClicked:panel.editor.act({op:"back"})
            }
            A.Chip {
                visible:panel.bar;text:"Save as…";enabled:!!panel.fitting.bar
                onClicked:panel.editor.saveAs()
            }
            A.Chip {
                width:panel.bar?58:74;text:"Undo";enabled:panel.bar&&panel.fitting.bar?panel.fitting.bar.undo||panel.trying:panel.tries?!panel.trying&&panel.fitting.kept.length>0:panel.trail.length>0
                hint:panel.trail.length&&!panel.tries?(panel.fields[panel.trail[panel.trail.length-1].ref]?.label||"")+" back to "+panel.label(panel.trail[panel.trail.length-1].ref,panel.trail[panel.trail.length-1].value):""
                onClicked:panel.undo()
            }
            A.Chip {
                id:actions
                width:39;enabled:!panel.sending&&!panel.queue.length;text:"•••";Accessible.name:"Page actions"
                onClicked:menu.open()
                Menu {
                    id:menu;y:parent.height
                    MenuItem {
                        text:"Use the Deck’s bar";visible:panel.bar;height:visible?implicitHeight:0
                        onTriggered:panel.editor.act({op:"deck"})
                    }
                    MenuItem {
                        text:panel.page.reset_label||"Machine defaults…"
                        onTriggered:panel.bar?resetShelf.open():panel.defaultsRequested()
                    }
                    MenuItem {
                        text:"Try it on first";checkable:true;autoExclusive:true;checked:!panel.fitting.atOnce
                        visible:panel.fitting.offered&&!!panel.fitting.choice.option;height:visible?implicitHeight:0
                        onTriggered:panel.fitting.manner("try")
                    }
                    MenuItem {
                        text:"Apply right away";checkable:true;autoExclusive:true;checked:panel.fitting.atOnce
                        visible:panel.fitting.offered&&!!panel.fitting.choice.option;height:visible?implicitHeight:0
                        onTriggered:panel.fitting.manner("now")
                    }
                    MenuItem {text:"Reload settings";onTriggered:panel.app.load(false)}
                }
            }
        }
    }
    signal defaultsRequested()
    Popup {
        id:resetShelf
        parent:Overlay.overlay
        anchors.centerIn:parent
        width:Math.min(466,parent.width-40);padding:28
        modal:true;dim:true;focus:true
        closePolicy:Popup.CloseOnEscape
        Overlay.modal: Rectangle {color:"#bb030917"}
        onOpened:cancel.forceActiveFocus(Qt.TabFocusReason)
        onClosed:actions.forceActiveFocus(Qt.TabFocusReason)
        background:A.Prism {edge:panel.glow;body:"#0c1b30";beam:true;rays:0;calm:panel.app.calm}
        contentItem:Column {
            spacing:14
            Row {
                spacing:8
                A.Mark {name:"topshelf";height:38;width:38}
                A.Label {text:"Reset Top Shelf?";height:38;font.pixelSize:23;font.weight:Font.DemiBold}
            }
            A.Label {
                id:warning
                width:parent.width;wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize
                text:"This clears all your Top Shelf changes, including saved meter settings. The bar will use your Deck’s defaults. You can’t undo this."
            }
            Row {
                anchors.right:parent.right;spacing:10
                A.Chip {
                    id:cancel;text:"Cancel";primary:true;accent:panel.glow;width:112;height:38
                    Accessible.description:warning.text
                    KeyNavigation.tab:clear;KeyNavigation.backtab:clear
                    onClicked:resetShelf.close()
                }
                A.Chip {
                    id:clear;text:"Reset Top Shelf";width:148;height:38
                    picked:true;accent:"#ffac94"
                    Accessible.description:warning.text
                    onClicked:{
                        resetShelf.close()
                        if(panel.bar)panel.app.write("defaults")
                    }
                }
            }
        }
    }
    property int section:0
    function locate() {
        let at=0
        const edge=scroll.contentY+(bar?8:scroll.height*.3)
        for(let g=0;g<groups.count;g++)if((groups.itemAt(g)?.y??0)<=edge)at=g
        if(scroll.atYEnd&&groups.count)at=groups.count-1
        // Several groups can be in view. The control someone arrived at says which one it is.
        for(let g=0;lit&&g<groups.count;g++)if(groups.itemAt(g)?.find(lit))at=g
        section=at
    }
    function jump(index) {
        if(bar)tapped=null
        glide.stop()
        glide.to=Math.max(0,Math.min(groups.itemAt(index).y,column.height-scroll.height+scroll.bottomMargin))
        app.calm?scroll.contentY=glide.to:glide.start()
    }

    Item {
        id:theater
        y:panel.bar?48:52;width:panel.stageWidth;visible:!panel.bar
        height:panel.beside?parent.height-y:panel.bar?Math.min(142,(parent.height-y)*.21):Math.max(188,Math.min(width*.62,(parent.height-y)*.46,panel.layout.max_stage_height||Infinity))
        Loader {
            id:stageLoader;anchors.fill:parent
            active:!panel.bar&&panel.visible&&!!panel.layout.stage
            source:panel.layout.stage?"../stages/"+panel.layout.stage+".qml":""
            onLoaded:item.panel=panel
        }
    }
    Flickable {
        id:scroll
        // Room at the edge keeps the arrival light whole.
        x:panel.bar?0:(panel.beside?theater.width+panel.gap:0)-8;y:panel.bar?48:panel.beside?theater.y:theater.y+theater.height+8
        width:parent.width-x;height:parent.height-y-(strip.visible?strip.height+6:0);topMargin:0
        contentWidth:width;contentHeight:column.height
        // Stop at a complete row below the fixed header on short screens.
        bottomMargin:{
            if(!panel.bar||!groups.count)return 18
            const last=groups.itemAt(groups.count-1)
            if(!last)return 18
            const space=height-last.height
            if(space>=18)return Math.min(space,108)
            for(const ref of last.spec.controls){
                const row=last.find(ref)?.parent
                if(row&&space+row.y>=26)return space+row.y-8
            }
            return 18
        }
        interactive:!panel.editor?.hand;clip:true;boundsBehavior:Flickable.StopAtBounds
        onContentYChanged:panel.locate()
        onHeightChanged:panel.locate()
        onContentHeightChanged:if(panel.bar)Qt.callLater(panel.locate)
        ScrollBar.vertical:ScrollBar {policy:scroll.contentHeight>scroll.height?ScrollBar.AlwaysOn:ScrollBar.AlwaysOff;width:8
            background:Rectangle {color:panel.bar?"#182b3d":"transparent";radius:3}
            contentItem:Rectangle {implicitWidth:4;radius:3;color:parent.pressed||parent.hovered?"#79a9bd":"#35566c"}}
        NumberAnimation {id:glide;target:scroll;property:"contentY";duration:280;easing.type:Easing.OutCubic}
        Column {
            id:column;x:panel.bar?0:8;width:scroll.width-(panel.bar?12:24);spacing:panel.beside?20:16
            Loader {
                id:barLoader;width:parent.width;active:panel.bar;visible:active
                property var owner:panel
                sourceComponent:BarEditor {panel:barLoader.owner;viewport:scroll}
            }
            Row {
                visible:!!panel.unread;spacing:10;width:parent.width;height:visible?34:0
                A.Label {width:parent.width-100;height:34;text:panel.unread;color:"#ffa3a0";font.pixelSize:13}
                A.Chip {width:90;text:"Try again";onClicked:panel.app.load(false)}
            }
            Repeater {
                id:groups
                model:panel.layout.groups.length
                Group {
                    required property int index
                    readonly property var group:panel.sections[index]
                    readonly property bool picked:!group.piece||group.piece===panel.editor?.section
                    visible:picked&&spec.controls.length>0
                    width:column.width;panel_:panel
                    spec:!panel.bar?group:Object.assign({},group,{controls:group.controls.filter(k=>!["profile","meter_layout"].includes(k))})
                }
            }
        }
    }
    // Said once, where the buttons are: something is being tried on.
    Rectangle {
        id:strip
        visible:panel.trying
        x:panel.bar?0:scroll.x+8;y:parent.height-height;width:parent.width-x;height:panel.bar?50:55;radius:9
        gradient:Gradient {
            orientation:Gradient.Horizontal
            GradientStop {position:0;color:Qt.alpha(panel.glow,.26)}
            GradientStop {position:1;color:Qt.alpha(panel.glow,.05)}
        }
        A.Label {
            x:14;width:choose.x-x-10;height:parent.height;font.pixelSize:panel.beside?18:16;font.weight:Font.DemiBold
            color:"#f4fbff";text:panel.fitting.error||"Trying on "+panel.outfit
        }
        Row {
            id:choose;anchors.right:parent.right;anchors.rightMargin:10;anchors.verticalCenter:parent.verticalCenter;spacing:7
            A.Chip {id:putBack;objectName:"put-back";height:37;width:98;size:14;text:"Put back";onClicked:panel.fitting.putBack()}
            A.Chip {objectName:"keep";height:37;width:92;size:14;primary:true;accent:panel.glow;text:"Keep";onClicked:panel.fitting.keep()}
        }
    }
    // The edge of the scroll fades into the page.
    Rectangle {
        x:scroll.x;width:scroll.width-12;height:22;anchors.bottom:scroll.bottom;visible:!scroll.atYEnd
        gradient:Gradient {GradientStop {position:0;color:Qt.alpha(panel.backdrop,0)} GradientStop {position:1;color:panel.backdrop}}
    }
}
