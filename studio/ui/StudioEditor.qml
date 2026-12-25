import QtQuick
import QtQuick.Controls
import QtQuick.Window
import Quickshell
import "Nav.js" as Nav
import "StudioRoutes.js" as Routes
import "adaptive" as A

Item {
    id:editor
    required property var host
    readonly property var app:host.studio
    readonly property var page:app.page
    readonly property var opt:app.option
    readonly property string idKey:app.token
    readonly property bool numeric:app.numericOption
    readonly property bool toggle:opt.type==="toggle"
    readonly property bool cartridgeLevel:page.id==="arcade"&&opt.key==="arcade.cartridges.volume"&&numeric
    readonly property bool cartridge:cartridgeLevel||page.id==="arcade"&&opt.key==="arcade.cartridges.sound"&&toggle
    readonly property bool gameSounds:page.id==="arcade"&&opt.key==="arcade.sound"&&toggle
    readonly property bool arcadeAudio:cartridge||gameSounds
    readonly property var audio:{
        app.revision
        return arcadeAudio?Routes.arcadeAudio(page):null
    }
    readonly property bool mixed:gameSounds&&!!audio?.mixed
    readonly property var cartridgeValue:cartridgeLevel?number:featured.value??opt.current
    readonly property string cartridgeStatus:{
        if(!arcadeAudio)return ""
        app.revision
        if(page.fact_error||opt.source==="failed")return "Cartridge settings unavailable"
        if(page.facts_pending||opt.source==="pending")return "Reading cartridge settings…"
        if(!audio)return "Game sound settings unavailable"
        if(gameSounds)return "Set sound for all games together."
        const sound=cartridgeLevel?audio.cartridges:cartridgeValue
        const volume=cartridgeLevel?cartridgeValue:audio.volume.current
        if(typeof sound!=="boolean"||typeof volume!=="number")return "Cartridge settings unavailable"
        if(!sound&&volume===0)return "Silent · Turn sound on and raise the volume."
        if(!sound)return "Silent · Turn Cartridge sound on."
        if(volume===0)return "Silent · Raise Cartridge volume above 0."
        return cartridgeLevel?"This volume affects cartridges only.":"Sound is on for all cartridges."
    }
    // On this page a change plays on the real thing as it is made.
    readonly property var fitting:app.fitting
    readonly property bool painting:(fitting.on||!!ownStage)&&opt.type==="text"&&(["color","color-alpha","color-list"].includes(opt.format)||!!opt.color_names)
    readonly property bool fits:fitting.on&&!!opt.can_set&&opt.try_on!==false&&(numeric||toggle||painting||["choice","pool"].includes(opt.type))
    readonly property bool trying:fits&&fitting.wearing&&!fitting.atOnce
    readonly property var belongs:{
        app.revision
        return Nav.belongs(page,opt)
    }
    // A setting of something that is not picked. It can be changed, but nothing shows it yet.
    readonly property bool idle:!!belongs&&!belongs.counts&&!page.facts_pending
    readonly property color tint:belongs?.color||"#63f6f5"
    // The symbol the page leads with: the thing a setting belongs to, or the pick itself.
    readonly property var crest:{
        app.revision
        app.moves
        const pick=page.pinned?.includes(opt.key)?Nav.currentChoice(opt):null
        return belongs?.mark?belongs:pick?.mark?pick:null
    }
    readonly property var worn:{
        app.revision
        app.moves
        return outfit()
    }
    function outfit() {
        // What the strip says is being tried: the picked thing, the one in hand first, then the one change on top of it or
        // how many.
        const all=app.options(page), keys=fitting.picked.filter(k=>fitting.worn[k])
        const picks=all.filter(o=>keys.includes(o.key)&&o.choices?.some(c=>c.color))
        const lead=picks.find(o=>o.key===opt.key)||picks[0], pick=lead&&Nav.currentChoice(lead)
        const rest=all.filter(o=>keys.includes(o.key)&&o!==lead), one=rest[0], home=one&&Nav.belongs(page,one)
        const what=rest.length>1?rest.length+" settings":one?(one.short_label||one.label)+(Nav.dots(one).length?"":" "+Nav.currentLabel(one)):""
        const whose=pick?.label||(rest.length>1&&home&&rest.every(o=>Nav.belongs(page,o)?.id===home.id)?home.name:"")
        return {name:[whose,what].filter(Boolean).join("   ·   "),mark:pick?.mark||home?.mark||"",color:pick?.color||home?.color||"#63f6f5"}
    }
    readonly property rect mirror:open?Qt.rect(area.x+preview.x+art.x,area.y+preview.y+art.y,art.width,art.height):Qt.rect(0,0,0,0)
    readonly property bool mirrored:fits&&(page.mirror===true||!!page.stage)
    // The picture gives way to the real desktop while the pointer is on it. A page with a stage keeps it open: its
    // sample windows stand there.
    readonly property bool staged:fits&&!!page.stage&&area.visible&&!!fitting.live
    readonly property bool open:staged||fits&&page.mirror===true&&!idle&&area.visible&&!!fitting.live&&(inside.hovered||plate.opacity<1)
    // On this page the picture is the real program, following whatever is under the pointer.
    // Part of a stage that a program draws (EveningStage.qml), or the page's own program.
    readonly property var slot:numeric||ownStage?visual.item?.live??null:null
    readonly property string ownStage:/\.qml$/.test(opt.preview?.stage||"")?opt.preview.stage:""
    readonly property bool hosts:(slot?true:Array.isArray(page.guest)&&opt.guest!==false)&&supported&&!grouped
    readonly property bool guestHeld:!!hosted.item?.holdsKeys
    Binding {target:app;property:"guestDraws";value:editor.visible&&editor.hosts&&!hosted.item?.failed&&!host.expanded}
    // A color of something that cannot be tried on: the owner's drawing wears it until it is saved.
    readonly property bool swatch:painting&&!fits
    // The colors that stand in for blank ones.
    readonly property var stands:fits?fitting.stands[opt.key]:visual.item?.stands
    // Words are typed onto it.
    readonly property bool worded:opt.type==="text"&&(Array.isArray(page.guest)&&opt.guest!==false||!!ownStage&&!painting)
    readonly property var candidate:page.facts_pending||page.fact_error?null:numeric?number:worded||swatch?adjustment??opt.current??"":featured.value??opt.current??null
    // Several picks of a pool play in turn. A page that is being tried on starts with one at a time.
    property bool mixing:false
    readonly property bool multiple:["pool","multi","order"].includes(opt.type)
    readonly property bool mainAction:!!page.main_controls?.length&&opt.type==="action"
        &&(!!page.main_actions||page.id==="updates"&&opt.key==="check")
    readonly property bool supported:(mainAction&&!host.single)||(numeric&&!app.soundVolume)||toggle||multiple||painting||worded||opt.type==="choice"
    readonly property bool grouped: (mainAction||!!page.main_controls?.includes(opt.key)) && !host.detail && !host.single
    property alias group:mainPane.item
    readonly property bool compact:host.split||width<840
    readonly property bool deck:app.deckPicker
    readonly property bool partial:deck&&!!app.partialDeck&&app.partialDeck===saved
    readonly property var savedChoice:choices.find(c=>c.value===saved)
    readonly property bool sampleReady:!!visual.item?.ready
    readonly property bool comparing:deck&&compare.visible&&(compare.pressed||compare.held)
    readonly property bool perApp:page.id==="drip"&&opt.key==="per_app"
    readonly property var rules:rulePane.item
    readonly property bool passwordNotice:page.id==="password"&&!!opt.notice
    readonly property bool drip:page.id==="drip"&&opt.type==="pool"
    readonly property bool ordered:opt.type==="order"
    readonly property int orderIndex:ordered&&Array.isArray(opt.current)?opt.current.indexOf(app.choice.value):-1
    readonly property bool onLock:page.id==="bouncer"&&opt.key==="background"
    readonly property var choices:{
        app.revision
        if(toggle&&!opt.choices?.length)return [{label:"Off",value:false},{label:"On",value:true}]
        return opt.choices||[]
    }
    readonly property bool blocked:host.writing||!!page.facts_pending||!!page.fact_error||["pending","failed"].includes(opt.source)||!!app.loadingChoices[idKey]
    readonly property bool draft:fits?false:numeric||worded||swatch?adjustment!==undefined:only||app.choiceDraft
    property bool only:false
    readonly property bool currentSpin:!!app.spin
    readonly property bool shared:app.sharedChoice(opt)
    readonly property bool inspecting:!!app.hoverChoice||slider.hovering&&slider.pointerValue!==Number(adjustment??opt.current)
    readonly property bool canSave:!blocked&&(!deck||(!comparing&&featured.value===app.choice.value))&&(currentSpin&&!!opt.can_set||draft&&(numeric||worded||swatch||mixed&&typeof app.choice.value==="boolean"?!!opt.can_set:app.canKeepChoice))
    // While a pool is tried on, what stands in the window is what is worn, not the tile last clicked. No tile stands for a
    // look that matches none.
    readonly property var featured:comparing?editor.savedChoice||({}):fits&&(opt.type==="pool"||opt.unmatched)&&!app.hoverChoice?Nav.currentChoice(opt)||({}):app.shown
    readonly property var sample:featured.sample||({})
    readonly property var number:slider.hovering?slider.pointerValue:adjustment??opt.current??opt.min??0
    readonly property var saved:opt.saved?opt.saved.value:shared&&!opt.inherited_default?opt.undo_value:opt.current
    readonly property bool meterList:page.id==="topshelf"&&opt.key==="meters"
    readonly property bool bank:choices.length>10
    readonly property int columns:compact?(meterList?3:onLock?6:staged&&choices.length===4?4:choices.length>8?5:choices.length>6?4:Math.min(3,Math.max(1,choices.length))):bank?3:2
    readonly property int rows:compact?(page.pinned?Math.min(2,Math.ceil(choices.length/columns)):(bank||meterList)&&!onLock&&area.height>=390?3:2):Math.max(2,Math.min(5,Math.floor((area.height-42)/68)))
    readonly property int capacity:columns*rows
    readonly property int pages:Math.max(1,Math.ceil(choices.length/capacity))
    readonly property int visiblePage:Math.max(0,Math.min(pages-1,part))
    property int part:0
    // The recordings on the tiles move while someone is choosing, and for a moment when a page opens.
    readonly property bool lively:visible&&area.visible&&!app.calm&&Window.active&&(overControls.hovered||pointed>=0||focused>=0||hello.running)
    property real clock:-1
    property double began:0
    onLivelyChanged:{began=Date.now();clock=lively?0:-1}
    Timer {id:hello;interval:6000}
    Timer {interval:41;repeat:true;running:editor.lively&&editor.choices.some(c=>c.preview?.reel);onTriggered:editor.clock=(Date.now()-editor.began)/1000}
    property var adjustment:undefined
    property int pointed:-1
    property int focused:-1
    property alias tiles:tiles
    property alias keep:save
    property alias compareButton:compare
    property alias retryButton:retry
    property alias tryButton:audition
    property alias undo:undo
    property alias currentStage:preview
    readonly property var range:cartridgeLevel?levelPicker.item:slider
    property alias controls:controls
    function savedSummary() {
        const source=Routes.source(page,opt)
        if(blocked)return source
        if(meterList&&Array.isArray(saved))
            return source+"   ·   "+saved.length+(saved.length===1?" meter":" meters")
        const value=label(saved)
        return opt.zero&&saved===0?value:source==="Using "+value||opt.unmatched&&value===Nav.unmatched(opt)?source:source+"   ·   "+value
    }
    function label(value) {
        if(painting&&opt.color_names){const own=Object.keys(value||{}).length;return own?own+" of your own":"The Deck’s"}
        if(painting&&Array.isArray(value)&&value.length)return value.length+(value.length>1?" colors":" color")
        if(/^#[\da-f]{6}00$/i.test(value))return "None"
        if(painting&&!value?.length&&opt.blank)return opt.blank
        if(opt.unmatched&&(value===""||value==null))return Nav.unmatched(opt)
        if(Array.isArray(value)) return value.map(x=>label(x)).join(" + ")||"None"
        const option=choices.find(c=>c.value===value)
        if(option)return String(option.label??value)
        if(value===null||value===undefined)return "Default"
        if(typeof value==="number")return Nav.amount(opt,value)
        if(typeof value==="boolean")return value?"On":"Off"
        if(typeof value==="object")return "Custom"
        if(value==="")return "Default"
        return String(value).split("/").pop()
    }
    function sentence(text) {return Nav.sentence(text)}
    function marked(v,value){return Array.isArray(value)?value.includes(v):value===v}
    function reset() {
        if(!app.adaptive)return
        pointed=-1;focused=-1;app.hoverChoice=null;adjustment=undefined;only=false
        mixing=opt.type==="pool"&&Array.isArray(opt.current)&&opt.current.length>1
        const at=choices.findIndex(c=>marked(c.value,saved))
        part=Math.max(0,Math.floor(at/capacity))
    }
    function cancel(){
        if(currentSpin){app.finishSpin(false);return}
        if(app.playingSound)app.stopAudition()
        if(host.live.sessionId)host.live.close()
        app.choose(page,opt,shared&&!opt.inherited_default?saved:undefined)
        reset()
        editor.forceActiveFocus()
    }
    function hover(){
        const position=pointed>=0?pointed:focused
        if(!visible||host.detail||app.spin||host.writing)return
        app.hoverChoice=choices[position]||null
    }
    onPointedChanged:hover()
    onFocusedChanged:hover()
    onIdKeyChanged:{hello.restart();Qt.callLater(reset)}
    onCapacityChanged:Qt.callLater(revealCurrent)
    onChoicesChanged:Qt.callLater(revealCurrent)
    function revealCurrent(){
        if(draft||inspecting)return
        const at=choices.findIndex(c=>marked(c.value,saved))
        part=Math.max(0,Math.floor(at/capacity))
    }
    Connections {
        target:editor.app
        function onGenerationChanged(){editor.reset()}
    }
    function move(at){
        if(!choices.length)return
        const pos=Math.max(0,Math.min(at,choices.length-1))
        pointed=-1
        part=Math.floor(pos/capacity)
        tiles.itemAt(pos%capacity)?.forceActiveFocus(Qt.TabFocusReason)
        focused=pos
    }
    function pick(c){
        if(c.disabled||blocked)return
        if(fits){
            const now=Array.isArray(opt.current)?opt.current:[]
            const rest=now.filter(v=>v!==c.value)
            fitting.wear(opt.key,opt.type!=="pool"?c.value:!mixing?[c.value]:now.includes(c.value)?rest.length?rest:now:now.concat([c.value]))
            pointed=-1;focused=-1;editor.forceActiveFocus()
            if(!app.calm)stage.play(opt.type==="pool"?c.value:"")
            return
        }
        if((deck||arcadeAudio&&!mixed)&&c.value===saved){cancel();return}
        if(app.spin){app.finishSpin(false,()=>pick(c));return}
        app.choose(page,opt,c.value,true)
        only=false
        if(toggle&&!opt.choices?.length)app.choice=c
        pointed=-1;focused=-1;editor.forceActiveFocus()
    }
    function moveSelected(delta){
        if(blocked||currentSpin||!opt.can_set||orderIndex<0)return
        const target=orderIndex+delta
        if(target<0||target>=opt.current.length)return
        const list=opt.current.slice()
        list.splice(target,0,list.splice(orderIndex,1)[0])
        app.write("set",list)
    }
    function saveDraft(){
        if(!canSave)return
        // No words of your own: back to the ones that come with it.
        if(worded){app.write(adjustment===""&&opt.empty_is_value!==true?"unset":"set",adjustment);return}
        if(only)app.write("set",[app.choice.value])
        else if(numeric||swatch)app.write("set",adjustment)
        // A mixed group can be switched to the already-saved parent value.
        // Use the same guarded write, history and expected-state checks.
        else if(mixed)app.write("set",app.choice.value)
        else app.keepChoice()
    }
    function play(){
        if(app.spin){app.finishSpin(false);return}
        if(app.playingSound){app.stopAudition();return}
        if(page.live_preview&&(numeric||toggle||!app.choiceCanTry)){
            host.live.update(opt.key,numeric?number:(app.choice.value??opt.current),true)
        }else if(opt.can_audition)app.audition()
        else app.startSpin()
    }
    function step(n){
        const value=Number(adjustment??opt.current??opt.min)
        if(opt.stops){
            const at=Nav.place(opt,value)
            change(Nav.at(opt,n>0?Math.floor(at)+1:Math.ceil(at)-1))
            return
        }
        const next=Number((value+n*(opt.step||1)).toPrecision(9))
        change(Math.max(opt.min,Math.min(opt.max,next)))
    }
    function change(v){
        if(blocked)return
        if(fits){fitting.wear(opt.key,v);if(!app.calm)encore.restart();return}
        adjustment=v===opt.current?undefined:v
        if(host.live.sessionId)host.live.update(opt.key,v,false)
    }
    // A slider plays its result once it is still.
    Timer {id:encore;interval:450;onTriggered:stage.play()}
    Stage {
        id:stage
        editor:parent
        room:host.mirror
        wanted:editor.staged&&!host.detail&&!host.covered&&!pageMenu.visible
    }
    // Loaded by name: a machine without the toolkit's compositor module keeps the pictures.
    Loader {
        id:nest
        readonly property bool wanted:editor.visible&&editor.hosts&&!!editor.Window.window
        onWantedChanged:if(wanted&&!source.toString())setSource("GuestHost.qml",{window:editor.Window.window})
    }
    // A hosted program sleeps when nobody has touched Studio for a minute, and wakes at the next move.
    Timer {
        id:rest;interval:60000;running:!!hosted.item||editor.deck||!!editor.ownStage
        property bool over:false
        function wake(){over=false;restart()}
        onTriggered:over=true
    }
    HoverHandler {
        id:hands;enabled:!!hosted.item||editor.deck||!!editor.ownStage
        // The point itself changes with every frame drawn under a still pointer.
        readonly property point at:point.scenePosition
        onAtChanged:rest.wake()
    }
    onCandidateChanged:rest.wake()
    A.Chip {
        id:returnButton
        visible:!!host.overviewKey||host.expanded||editor.draft||editor.currentSpin||
                (host.toggles?host.origin!=="toggles":!(editor.grouped&&host.origin==="home"&&page.id==="notices"))
        x:0;y:10;width:compact?92:127
        text:host.toggles&&host.origin==="toggles"?(host.expanded?"‹ Focus":"Cancel"):"‹ "+host.backLabel
        onClicked:host.toggles?host.back():host.leave()
    }
    A.Mark {id:badge;x:returnButton.visible?returnButton.width+1:0;y:2;width:compact?43:49;height:width;name:editor.crest?.mark||page.id||"";tint:editor.crest?.color||""}
    Column {
        id:head;x:badge.x+badge.width+1;width:Math.max(85,(switchTo.visible&&compact?switchTo.x:actions.x)-x-6)
        A.Label {height:30;width:parent.width;font.pixelSize:23;font.weight:Font.DemiBold;text:Nav.pageTitle(editor.page)}
        A.Label {height:21;width:parent.width-(invite.visible&&compact?invite.width+8:0);font.pixelSize:14;color:"#a7ccdb";text:editor.grouped?"":(editor.belongs?.mark&&editor.belongs.id!==opt.key?editor.belongs.name+"   ·   ":"")+(opt.label||"")}
    }
    A.Label {
        id:invite;visible:fits&&page.mirror===true&&!page.stage&&!editor.idle&&!!fitting.live&&!editor.open&&area.visible
        width:implicitWidth;height:compact?21:32
        x:compact?actions.x-width-10:area.divider-width-12;y:compact?31:area.y+4
        text:"Move your pointer in here";font.pixelSize:13;color:"#adcbda"
    }
    // A setting of something that is not picked offers to pick it.
    A.Chip {
        id:switchTo;objectName:"switch-to";visible:editor.idle&&!editor.draft&&!host.detail&&area.visible
        height:32;accent:editor.tint;picked:true;text:"Switch to "+(editor.belongs?.name||"")
        x:compact?actions.x-width-7:area.divider-width-7;y:compact?11:area.y+3
        onClicked:{
            const to=editor.belongs
            if(editor.fits){fitting.wear(to.key,to.value);return}
            host.select(to.key)
            // Where nothing can be tried on, the pick is ready to save.
            if(app.option.key===to.key&&["choice","toggle"].includes(app.option.type))app.choose(app.page,app.option,to.value,true)
        }
    }
    Row {
        id:actions;enabled:!host.writing;y:10;spacing:5;anchors.right:parent.right
        A.Chip {
            visible:editor.cartridge&&!host.detail
            width:compact?82:100
            enabled:!editor.blocked&&!editor.draft
            text:editor.cartridgeLevel?"Sound ›":"Volume ›"
            Accessible.name:editor.cartridgeLevel?"Cartridge sound":"Cartridge volume"
            onClicked:host.select(editor.cartridgeLevel?"arcade.cartridges.sound":"arcade.cartridges.volume")
        }
        A.Chip {visible:editor.drip&&editor.fits&&!host.detail;width:compact?90:104;size:12;text:"Mix several";picked:editor.mixing;hint:"Each pick joins in, and they take turns";onClicked:editor.mixing=!editor.mixing}
        A.Chip {
            id:compare;visible:editor.deck&&!host.detail&&editor.draft
            width:126;size:12;text:editor.comparing?"Saved":"Hold to compare"
            property bool held:false
            Keys.onReturnPressed:event=>{ if(!event.isAutoRepeat) held=true }
            Keys.onReleased:event=>{ if(event.key===Qt.Key_Return&&!event.isAutoRepeat) held=false }
            onActiveFocusChanged:if(!activeFocus)held=false
            Accessible.description:"Hold to see your saved Deck"
            enabled:!editor.blocked&&!!editor.savedChoice
        }
        A.Chip {
            visible:editor.grouped&&!!host.behind()
            readonly property string details:editor.grouped?({"privacy":"Privacy details","updates":"Details & undo"})[page.id]||"":""
            width:details?(compact?145:174):compact?100:198
            text:details||"All settings"
            onClicked:host.details()
        }
        A.Chip {width:compact?67:84;text:host.expanded?"Focus":"More";visible:editor.supported&&!editor.grouped&&!fitting.offered;onClicked:{app.hoverChoice=null;host.expanded=!host.expanded}}
        A.Chip {
            width:39;text:"•••";Accessible.name:"Page actions"
            onClicked:pageMenu.open()
            Menu {
                id:pageMenu;y:parent.height
                palette {window:"#152235";base:"#152235";windowText:"#d3dff1";text:"#d3dff1";buttonText:"#d3dff1";highlight:"#285067";highlightedText:"#ffffff";light:"#344960";mid:"#344960";dark:"#0a1424"}
                MenuItem {text:"Add files…";visible:!!editor.page.drop;height:visible?implicitHeight:0;onTriggered:host.importRequested()}
                MenuItem {text:editor.page.reset_label||"Machine defaults…";onTriggered:host.defaultsRequested()}
                MenuItem {
                    text:"Try it on first";checkable:true;autoExclusive:true;checked:!fitting.atOnce
                    visible:fitting.offered&&!!fitting.choice.option;height:visible?implicitHeight:0
                    onTriggered:fitting.manner("try")
                }
                MenuItem {
                    text:"Apply right away";checkable:true;autoExclusive:true;checked:fitting.atOnce
                    visible:fitting.offered&&!!fitting.choice.option;height:visible?implicitHeight:0
                    onTriggered:fitting.manner("now")
                }
                MenuItem {text:"Reload settings";onTriggered:editor.app.load(false)}
            }
        }
    }
    Loader {
        id:mainPane
        active:editor.visible&&editor.grouped
        y:58;width:parent.width;height:parent.height-y
        sourceComponent:MainControls {editorView:editor}
    }
    Loader {
        id:rulePane
        active:editor.visible&&editor.perApp
        y:58;width:parent.width;height:parent.height-y
        sourceComponent:A.DripRules {studio:editor.app}
    }
    // The stage shows a setting by moving, on a pick and again on Play.
    A.Chip {
        id:playIt;objectName:"play-stage";visible:editor.fits&&!!fitting.live&&stage.playable&&!editor.idle&&!host.detail&&area.visible
        height:compact?30:28;size:13;text:"▶  Play";accent:editor.tint;z:2
        x:compact?actions.x-width-7:area.divider-width-7;y:compact?11:area.y+5
        onClicked:stage.play(editor.opt.type==="pool"&&editor.opt.current?.length===1?editor.opt.current[0]:"")
    }
    Row {
        id:linked
        y:56;spacing:7;visible:editor.drip&&!host.detail&&!editor.fits
        anchors.horizontalCenter:parent.horizontalCenter
        A.Chip {text:"Edit weights";onClicked:host.select(opt.key==="open_pool"?"random_open":"random_close")}
        A.Chip {text:"Use weights";onClicked:host.select(opt.key==="open_pool"?"weighted_open":"weighted_close")}
        A.Chip {text:"Per app";onClicked:host.select("per_app")}
        A.Chip {
            text:"Only this effect";picked:editor.only
            enabled:!editor.blocked&&!editor.currentSpin&&app.choice.value!==undefined
            onClicked:editor.only=!editor.only
        }
    }
    Row {
        id:orderTools
        y:56;spacing:8;visible:editor.ordered&&!host.detail
        anchors.horizontalCenter:parent.horizontalCenter
        enabled:!editor.blocked&&!editor.currentSpin&&!!opt.can_set
        A.Chip {
            text:"‹ Move earlier";enabled:editor.orderIndex>0
            onClicked:editor.moveSelected(-1)
        }
        A.Label {
            height:34;width:Math.min(190,editor.width-296);horizontalAlignment:Text.AlignHCenter
            text:editor.orderIndex<0?"Select an item":editor.label(app.choice.value)+"   ·   "+(editor.orderIndex+1)+" / "+opt.current.length
        }
        A.Chip {
            text:"Move later ›";enabled:editor.orderIndex>=0&&editor.orderIndex+1<opt.current.length
            onClicked:editor.moveSelected(1)
        }
    }
    Item {
        id:area;visible:!host.detail&&!editor.grouped;y:linked.visible||orderTools.visible?96:58;width:parent.width;height:parent.height-y-70
        // A page about whole screens gives them more room, in the shape of the screen.
        readonly property int divider:compact?width:Math.floor(width*(editor.deck||Array.isArray(page.guest)&&!page.guest_app?.66:.575))
        readonly property int sampleHeight:!compact&&(editor.deck||editor.hosts&&!editor.slot&&!page.guest_app)?Math.min(height,Math.ceil((divider-14)*Math.min(.8,Screen.height/Math.max(1,Screen.width)))+46):compact?height-(editor.arcadeAudio?70:editor.worded?(editor.choices.length?89:45):numeric?75:editor.painting?opt.format==="color-list"||opt.color_names?156:112:editor.rows*69+5+(editor.pages>1?36:0)):height
        Item {
            id:preview;width:area.divider;height:area.sampleHeight
            A.Prism {anchors.fill:parent;edge:badge.glow;beam:true;opacity:plate.opacity}
            A.Label {
                x:12;y:4;height:32;width:parent.width-24-(editor.deck?sampleNote.width+6:0)
                // The list and the slider already say a number.
                visible:!editor.mirrored||!numeric&&!painting&&!compact
                text:(editor.comparing?"Saved   ·   ":editor.inspecting?"Preview   ·   ":editor.draft?"Draft   ·   ":"")+
                    (editor.arcadeAudio?editor.cartridgeStatus:numeric?editor.label(editor.number):editor.worded||editor.swatch?editor.label(editor.candidate):editor.fits&&opt.type==="pool"&&!editor.inspecting?editor.label(opt.current):editor.featured.label||editor.label(opt.current))
                color:editor.cartridgeStatus.startsWith("Silent")?"#ffbf8e":editor.featured.color||editor.belongs?.color||"#b6f4ef";font.pixelSize:17;font.weight:Font.DemiBold
            }
            A.Label {
                id:sampleNote;visible:editor.deck
                anchors.right:parent.right;anchors.rightMargin:12;y:4;height:32
                text:editor.sample.warning|| (editor.sample.omitted?"Some settings left out":
                    editor.sample.personal?editor.sample.desktop?"Your own settings go on top":"Sample with your settings":
                    editor.sample.desktop?"":"Theme sample")
                font.pixelSize:13;color:editor.sample.warning||editor.sample.omitted?"#ffd09b":"#adcbda"
            }
            Rectangle {
                id:frame;visible:editor.open;anchors.fill:art;anchors.margins:-1;color:"transparent"
                border.color:Qt.alpha(editor.featured.color||editor.belongs?.color||badge.glow,.7)
            }
            Item {
                id:art;x:7;y:editor.mirrored&&compact?6:38;width:parent.width-14;height:parent.height-y-8;clip:true
                HoverHandler {id:inside;enabled:editor.fits&&page.mirror===true&&!page.stage}
                // Something to look through, for the settings that need it. It lies behind the sample windows.
                Loader {
                    anchors.fill:parent;active:editor.staged&&!!Nav.behind(page,opt)
                    sourceComponent:Image {
                        asynchronous:true;sourceSize.width:1240;fillMode:Image.PreserveAspectCrop
                        source:app.localUrl(Nav.behind(page,opt).replace("{root}",Quickshell.env("HYPRBRO_ROOT")))
                    }
                }
                // Covers the opening. The picture sits on it, and both fade together.
                Rectangle {
                    id:plate;anchors.fill:parent;z:-1;color:"#0b1a2b";visible:opacity>0&&editor.mirrored
                    opacity:editor.staged||inside.hovered&&editor.fits&&!editor.idle&&fitting.live&&!host.detail?0:1
                    Behavior on opacity {NumberAnimation {duration:app.calm?0:140}}
                }
                Loader {
                    id:visual;anchors.fill:parent;opacity:plate.opacity
                    active:editor.visible&&area.visible&&editor.supported&&!liveArt.visible&&!editor.staged&&(!!editor.slot||!hosted.item?.shown)
                    sourceComponent:editor.arcadeAudio?cartridgeArt:editor.deck?editor.sample.desktop?desktop:theme:editor.ownStage?owned:numeric?meters:picture
                }
                // The owner's own drawing of this setting: `"preview": {"stage": "COMPONENT/customize/NAME.qml"}`.
                Component {
                    id:owned
                    Loader {
                        readonly property bool ready:!!item?.ready
                        readonly property var live:item?.live??null
                        readonly property var stands:item?.stands
                        readonly property var bands:item?.bands
                        Component.onCompleted:setSource(app.localUrl(app.rootPath+"/"+editor.ownStage),{studio:editor.app,
                            option:Qt.binding(()=>editor.opt),candidate:Qt.binding(()=>editor.candidate),resting:Qt.binding(()=>rest.over)})
                    }
                }
                Component {
                    id:cartridgeArt
                    CartridgePreview {
                        studio:editor.app;page:editor.page;option:editor.opt
                        previewGroup:editor.gameSounds&&(editor.draft||editor.inspecting)
                        candidate:editor.page.facts_pending||editor.page.fact_error?undefined:editor.cartridgeValue
                        suppliedImage:editor.cartridgeLevel||editor.gameSounds||candidate===undefined?"":editor.app.still
                    }
                }
                Component {
                    id:desktop
                    // The Deck's own desktop, filmed. A glitching one moves once it is picked, not on the way past.
                    Item {
                        readonly property bool ready:first.status===Image.Ready
                        Image {
                            id:first
                            anchors.fill:parent;asynchronous:true
                            fillMode:Image.PreserveAspectFit
                            source:app.localUrl(editor.sample.desktop)
                        }
                        MotionPreview {
                            movie:app.localUrl(editor.sample.film)
                            requested:!!editor.sample.film&&!app.calm&&(!editor.featured.opt_in||!editor.inspecting)
                            suspended:rest.over
                        }
                    }
                }
                Component {
                    id:theme
                    Item {
                        readonly property bool ready:wall.status===Image.Ready
                        Image {
                            id:wall
                            anchors.fill:parent
                            asynchronous:true;sourceSize.width:1240
                            fillMode:Image.PreserveAspectCrop
                            source:app.localUrl(editor.sample.picture)
                        }
                        A.Label {
                            anchors.centerIn:parent;visible:wall.status!==Image.Ready
                            text:wall.status===Image.Loading||editor.blocked?"Loading preview…":"Picture unavailable"
                        }
                        // A window specimen, using the first workspace and the Deck's resolved colors.
                        Rectangle {
                            id:windowSample
                            visible:!!editor.sample.colors&&wall.status===Image.Ready
                            x:parent.width*.06;y:parent.height*.12
                            width:parent.width*.37;height:parent.height*.47
                            radius:Math.min(height/3,editor.sample.radius||0)
                            color:Qt.alpha(editor.sample.surface||"#172231",editor.sample.opacity??1)
                            border.color:editor.sample.border||"transparent"
                            border.width:Math.min(6,editor.sample.width||0)
                            Row {
                                x:parent.width*.11;y:parent.height*.20;spacing:5
                                Repeater {
                                    model:3
                                    Rectangle {width:7;height:7;radius:4;color:editor.sample.accent||"white"}
                                }
                            }
                            Row {
                                x:parent.width*.11;y:parent.height*.45;spacing:4
                                Repeater {
                                    model:editor.sample.colors||[]
                                    Rectangle {
                                        required property string modelData
                                        width:(windowSample.width*.78+4)/Math.max(1,editor.sample.colors?.length||0)-4
                                        height:windowSample.height*.32;radius:4;color:modelData
                                    }
                                }
                            }
                        }
                        Rectangle {
                            visible:!!editor.sample.colors
                            width:parent.width;height:36;anchors.bottom:parent.bottom
                            color:"#da091422"
                            A.Label {
                                x:12;width:parent.width-24;height:parent.height
                                text:"Windows   ·   "+(editor.sample.blur?"Blur on":"Blur off")+"   ·   "+
                                    Math.round(editor.sample.opacity*100)+"% opacity   ·   "+editor.sample.radius+" px corners"
                                color:"#e3f0fa";font.pixelSize:14
                            }
                        }
                    }
                }
                Component {
                    id:picture
                    PreviewFrame {
                        studio:editor.app
                        caption:studio.silentCaption||editor.featured.label||editor.label(opt.current)
                        audition:false
                    }
                }
                Component {
                    id:meters
                    NumberPreview {studio:editor.app;option:editor.opt;candidate:Number(editor.number);hosted:editor.hosts&&!!hosted.item&&!hosted.item.failed}
                }
                Loader {
                    id:hosted
                    readonly property var place:editor.slot?.place
                    x:place?.x??0;y:place?.y??0;width:place?.width??art.width;height:place?.height??art.height
                    readonly property bool wanted:editor.visible&&area.visible&&editor.hosts&&!!nest.item
                    // The page's own program: another page is another guest.
                    readonly property string call:wanted?JSON.stringify([editor.slot?.command||editor.page.guest,!!(editor.slot||editor.page).guest_app,!!(editor.slot||editor.page).guest_glass]):""
                    onCallChanged:{
                        source=""
                        if(call)setSource("Guest.qml",{studio:editor.app,host:nest.item,command:JSON.parse(call)[0],app:JSON.parse(call)[1],glass:JSON.parse(call)[2]})
                    }
                    Binding {target:hosted.item;property:"say";value:editor.slot?.say||({show:editor.opt.key,value:editor.candidate})}
                    Binding {target:hosted.item;property:"fills";value:!!editor.slot?.fills}
                    Binding {target:hosted.item;property:"look";value:editor.opt.look||null}
                    Binding {target:hosted.item;property:"away";value:editor.slot?!editor.slot.on:editor.featured.guest===false}
                    Binding {target:hosted.item;property:"resting";value:rest.over}
                }
                Image {
                    id:liveArt;anchors.fill:parent
                    visible:!!host.live.image
                    fillMode:Image.PreserveAspectFit
                    source:host.live.image||""
                }
                MotionPreview {movie:editor.app.loop;requested:!!editor.app.spin?.local}
            }
        }
        Item {
            id:controls;x:compact?0:area.divider+15;y:compact?preview.height+6:0
            HoverHandler {id:overControls}
            width:parent.width-x;height:parent.height-y
            readonly property int topSpace:compact||numeric&&!editor.cartridgeLevel?0:43
            A.Label {
                height:37;width:parent.width;visible:!compact&&(!numeric||editor.cartridgeLevel)
                text:editor.cartridgeLevel?"Choose a level":editor.gameSounds?"All games":editor.cartridge?"Cartridge sound":editor.deck?"Choose a Deck":opt.label||"";font.pixelSize:18;font.weight:Font.DemiBold
            }
            Grid {
                id:grid;visible:!numeric&&!editor.worded;y:controls.topSpace;width:parent.width
                columns:editor.columns;spacing:6
                Repeater {
                    id:tiles
                    model:area.visible&&editor.visible&&!numeric&&!editor.worded?editor.choices.slice(editor.visiblePage*editor.capacity,(editor.visiblePage+1)*editor.capacity):[]
                    delegate:A.Chip {
                        id:tile;required property var modelData;required property int index
                        readonly property int position:editor.visiblePage*editor.capacity+index
                        readonly property bool kept:!editor.mixed&&editor.marked(modelData.value,editor.saved)
                        readonly property bool on:editor.fits&&!!opt.saved&&editor.marked(modelData.value,opt.current)
                        readonly property bool proposed:editor.arcadeAudio&&editor.draft&&modelData.value===app.choice.value
                        readonly property bool pointedAt:hovered||activeFocus
                        readonly property string film:app.localUrl(modelData.preview?.reel)
                        // Colors a stage found for this choice (DeckStage.qml).
                        readonly property var bands:visual.item?.bands?.[modelData.value]
                        readonly property string poster:film||app.localUrl(modelData.preview?.tile||modelData.preview?.idle||modelData.preview?.image||modelData.waveform?.image)
                        width:Math.floor((grid.width+grid.spacing)/grid.columns-grid.spacing)
                        height:compact?63:Math.min(editor.deck?121:96,Math.floor((controls.height-controls.topSpace-(editor.pages>1?39:0)+6)/editor.rows)-6)
                        padding:3
                        primary:editor.arcadeAudio&&kept&&!editor.draft
                        accent:proposed?"#ffca88":modelData.color||"#63f6f5"
                        picked:pointedAt||on||editor.fits&&!opt.saved&&kept||editor.arcadeAudio&&kept||editor.draft&&modelData.value===app.choice.value
                        readonly property string title:editor.gameSounds?(modelData.value?"All on":"All off"):modelData.label||editor.label(modelData.value)
                        Accessible.name:title+(editor.fits&&kept?", saved":"")
                        // Once it is on, the stage shows it. The tip would lie over the other tiles.
                        hint:editor.deck||editor.fits&&kept||editor.staged&&on||about.visible?"":Nav.sentence(modelData.help)
                        Accessible.description:editor.arcadeAudio?(kept?"Saved":proposed?"Draft":""):modelData.help||""
                        onHoveredChanged:editor.pointed=hovered?position:editor.pointed===position?-1:editor.pointed
                        onActiveFocusChanged:editor.focused=activeFocus?position:editor.focused===position?-1:editor.focused
                        onClicked:editor.pick(modelData)
                        Keys.onLeftPressed:editor.move(position-1)
                        Keys.onRightPressed:editor.move(position+1)
                        Keys.onUpPressed:editor.move(position-editor.columns)
                        Keys.onDownPressed:editor.move(position+editor.columns)
                        contentItem:Item {
                            Image {
                                id:thumb;visible:!!tile.poster&&!tile.film
                                x:3;y:1;height:parent.height-(editor.meterList&&compact?34:23);width:parent.width-6
                                source:tile.film?"":tile.poster;fillMode:editor.deck||tile.modelData.mark?Image.PreserveAspectCrop:Image.PreserveAspectFit
                                clip:true
                                asynchronous:true;sourceSize.width:260;mipmap:true
                            }
                            Loader {
                                active:!!tile.film
                                x:thumb.x;y:thumb.y;width:thumb.width;height:thumb.height
                                sourceComponent:Reel {film:tile.film;fps:tile.modelData.preview.fps||12;rest:tile.modelData.preview.rest||0;clock:editor.clock<0?-1:editor.clock+tile.index*.37}
                            }
                            Row {
                                visible:!!tile.bands&&!tile.poster
                                x:4;y:3;width:parent.width-8;height:thumb.height-3
                                Repeater {
                                    model:tile.bands||[]
                                    Rectangle {required property string modelData;width:parent.width/4;height:parent.height;color:modelData}
                                }
                            }
                            Rectangle {
                                visible:editor.deck&&!!tile.modelData.opt_in
                                x:4;y:2;radius:3;color:"#ed0a1627";width:52;height:19
                                A.Label {anchors.centerIn:parent;text:"Opt-in";color:"#ffd09b";font.pixelSize:12}
                            }
                            A.Mark {
                                id:symbol;visible:!!tile.modelData.mark;halo:false
                                x:1;width:25;height:25;y:caption.y+(caption.height-height)/2
                                name:tile.modelData.mark||"";tint:tile.modelData.color||""
                            }
                            A.Label {
                                id:caption
                                x:symbol.visible?26:3;y:tile.poster||tile.bands?thumb.height+1:0;width:parent.width-x*(symbol.visible?1:2)-(state.visible?state.width+4:0);height:parent.height-y
                                horizontalAlignment:symbol.visible?Text.AlignLeft:Text.AlignHCenter;maximumLineCount:(tile.poster||tile.bands)&&!(editor.meterList&&compact)?1:2;wrapMode:Text.Wrap
                                text:editor.arcadeAudio?tile.title:tile.modelData.label||editor.label(tile.modelData.value)
                                color:tile.primary?"#092032":tile.proposed||tile.on?tile.accent:"#ecf8ff"
                                font.pixelSize:editor.arcadeAudio?17:compact?13:14;font.weight:Font.DemiBold
                            }
                            A.Label {
                                id:state;width:implicitWidth
                                anchors.right:parent.right;anchors.rightMargin:editor.arcadeAudio?10:tile.modelData.mark?4:0
                                anchors.bottom:parent.bottom;anchors.bottomMargin:editor.arcadeAudio?(parent.height-height)/2:0
                                visible:tile.kept||tile.proposed
                                text:tile.proposed?"Draft":editor.ordered&&Array.isArray(editor.saved)?String(editor.saved.indexOf(tile.modelData.value)+1):editor.trying&&!compact?"Saved":"✓"
                                color:tile.primary?"#092032":tile.proposed?tile.accent:"#99cca9";height:23
                                font.pixelSize:tile.proposed||text==="Saved"?13:editor.arcadeAudio?20:15
                            }
                        }
                    }
                }
            }
            A.Label {
                id:about
                y:grid.y+grid.implicitHeight+10;width:parent.width
                height:Math.max(0,parent.height-y)
                visible:!!editor.passwordNotice||!editor.compact&&!editor.worded&&editor.pages===1&&height>=48
                text:editor.passwordNotice?opt.notice:Nav.sentence(editor.featured.help)
                verticalAlignment:editor.passwordNotice||opt.explain?Text.AlignTop:Text.AlignVCenter
                color:"#b4cddd";font.pixelSize:14
                wrapMode:Text.Wrap;maximumLineCount:Math.max(1,Math.floor(height/18))
            }
            Row {
                visible:editor.pages>1&&!numeric
                y:controls.height-34;anchors.horizontalCenter:parent.horizontalCenter;spacing:8
                A.Chip {text:"‹";width:42;enabled:editor.visiblePage>0;onClicked:editor.move((editor.visiblePage-1)*editor.capacity)}
                A.Label {height:34;text:(editor.visiblePage+1)+" / "+editor.pages}
                A.Chip {text:"›";width:42;enabled:editor.visiblePage+1<editor.pages;onClicked:editor.move((editor.visiblePage+1)*editor.capacity)}
            }
            A.Label {
                visible:!editor.choices.length&&!editor.numeric&&!editor.painting&&!editor.worded
                anchors.centerIn:parent;width:parent.width-16;wrapMode:Text.Wrap
                text:editor.blocked?"Reading choices…":opt.empty||"No choices available. Open More for details."
            }
            Loader {
                active:editor.painting&&editor.visible&&area.visible
                y:controls.topSpace;width:parent.width;height:parent.height-y
                sourceComponent:Colors {editor:host.editor}
            }
            Loader {
                id:levelPicker;active:editor.cartridgeLevel&&editor.visible&&area.visible
                y:controls.topSpace;width:parent.width
                sourceComponent:A.CartridgeLevel {editor:host.editor}
            }
            Loader {
                active:editor.worded&&editor.visible&&area.visible
                y:controls.topSpace;width:parent.width
                sourceComponent:A.Words {editorView:editor}
            }
            Column {
                y:compact?(parent.height-height)/2:0;width:parent.width;visible:numeric&&!editor.cartridgeLevel;spacing:5
                A.Label {visible:!compact;text:opt.label||"";height:37;width:parent.width;font.pixelSize:18;font.weight:Font.DemiBold}
                Row {
                    width:parent.width;spacing:7
                    A.Chip {width:41;text:"−";onClicked:editor.step(-1)}
                    Slider {
                        id:slider;width:controls.width-96;height:34
                        enabled:!editor.blocked
                        from:numeric&&!opt.stops?opt.min??0:0;to:numeric?opt.stops?opt.stops.length-1:opt.max??1:1;stepSize:opt.stops?1:opt.step||1
                        value:numeric?Nav.place(opt,Number(editor.adjustment??opt.current??opt.min??0)):0
                        hoverEnabled:true;snapMode:Slider.SnapAlways;palette.highlight:editor.tint
                        HoverHandler {id:pointer}
                        readonly property bool hovering:visible&&pointer.hovered&&!pressed
                        readonly property real pointerValue:Nav.at(opt,valueAt(Math.max(0,Math.min(1,(pointer.point.position.x-leftPadding-handle.width/2)/Math.max(1,availableWidth-handle.width)))))
                        onMoved:editor.change(Number(Nav.at(opt,value).toPrecision(9)))
                    }
                    A.Chip {width:41;text:"+";onClicked:editor.step(1)}
                }
                A.Label {width:parent.width;height:22;horizontalAlignment:Text.AlignHCenter;text:editor.label(editor.number);color:"#a8dada"}
                A.Label {
                    visible:!compact&&!!opt.help;topPadding:14;width:parent.width
                    text:Nav.sentence(opt.help);color:"#b4cddd";font.pixelSize:14;wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize
                }
            }
        }
    }
    // Said once, where the buttons are: something is being tried on.
    Rectangle {
        visible:editor.trying&&!host.detail
        x:0;y:parent.height-57;width:parent.width;height:55;radius:9
        gradient:Gradient {
            orientation:Gradient.Horizontal
            GradientStop {position:0;color:Qt.alpha(editor.worn.color,.26)}
            GradientStop {position:1;color:Qt.alpha(editor.worn.color,.05)}
        }
        A.Mark {id:wornMark;visible:!!editor.worn.mark;x:6;width:42;height:42;anchors.verticalCenter:parent.verticalCenter;name:editor.worn.mark;tint:editor.worn.color}
        A.Label {
            x:wornMark.visible?54:14;width:choose.x-x-10;height:parent.height;font.pixelSize:compact?16:18;font.weight:Font.DemiBold
            color:"#f4fbff"
            text:fitting.error||"Trying on "+editor.worn.name
        }
        Row {
            id:choose;anchors.right:parent.right;anchors.rightMargin:10;anchors.verticalCenter:parent.verticalCenter;spacing:7
            A.Chip {id:putBack;objectName:"put-back";height:37;width:98;size:14;text:"Put back";onClicked:fitting.putBack()}
            A.Chip {id:wearIt;objectName:"keep";height:37;width:92;size:14;primary:true;accent:editor.worn.color;text:"Keep";onClicked:fitting.keep()}
        }
    }
    Item {
        visible:!host.detail&&!editor.grouped&&!editor.trying;y:parent.height-63;width:parent.width;height:63
        Column {
            y:5;width:buttons.x-10
            A.Label {
                width:parent.width;height:24;font.pixelSize:14
                text:editor.deck&&host.writing?"Checking saved Deck…":editor.mixed?"Saved · Mixed":editor.arcadeAudio&&!editor.draft&&!editor.inspecting?Routes.source(page,opt):
                    editor.savedSummary()
                color:"#b5e9e1"
            }
            A.Label {
                width:parent.width;height:32;font.pixelSize:13;wrapMode:Text.Wrap;maximumLineCount:2
                text:app.errors[app.token]||page.fact_error||host.live.error||fitting.error||(fitting.offered&&!fitting.on?fitting.why:"")||
                    (editor.idle?editor.belongs.name+" isn’t picked, so this waits until it is.":editor.fits&&(compact||!numeric)?Nav.sentence(opt.help):"")||(editor.passwordNotice?opt.help:opt.notice)||
                    (editor.gameSounds?"You can then change Survivors and Cartridges separately.":
                     editor.cartridge?(editor.draft?"Save to use it.":editor.cartridgeLevel?"0 mutes cartridges. 5 is full volume.":"Game sounds changes this switch too."):"")||
                    (editor.deck&&!editor.draft?(app.history[app.token]?"Undo returns to "+editor.label(app.history[app.token].value)+".":"Select a Deck to preview it here."):"")||
                    (editor.shared&&editor.saved!==opt.current? (app.ridingDeck.title||"Deck")+" keeps "+editor.label(opt.current):
                    editor.draft?(editor.only?"Only   ·   ":"Draft   ·   ")+(numeric||editor.worded||editor.swatch?editor.label(adjustment):app.choice.label||editor.label(app.choice.value)):
                    app.settingNotice||(numeric&&compact?Nav.sentence(opt.help):"")||opt.label||"")
                color:app.errors[app.token]?"#ffa3a0":"#aecade"
            }
        }
        Row {
            id:buttons;y:15;anchors.right:parent.right;spacing:6
            A.Chip {
                id:retry;visible:editor.partial&&!editor.draft;enabled:!editor.blocked
                text:"Retry";onClicked:app.write("set",editor.saved)
            }
            A.Chip {
                id:audition;width:69
                visible:!editor.fits&&!!(app.playingSound||editor.currentSpin||!!page.live_preview||
                    (opt.can_audition?app.canPlaySound:!numeric&&!toggle&&!!app.choiceCanTry))
                text:editor.currentSpin||app.playingSound?"Stop":opt.can_audition?"Play":page.live_preview?"Live":"Try"
                enabled:app.playingSound||!editor.blocked
                onClicked:editor.play()
            }
            A.Chip {width:66;text:"Reset";enabled:!editor.blocked;visible:!!opt.can_unset&&!opt.inherited_default&&!editor.draft&&!editor.currentSpin;hint:opt.unset_label||"";onClicked:editor.fits?fitting.wear(opt.key,null):app.write("unset")}
            A.Chip {
                id:undo;width:74;text:editor.draft||editor.currentSpin?"Cancel":"Undo"
                visible:!editor.fits||fitting.kept.length>0
                enabled:!editor.blocked&&(editor.fits?fitting.kept.length>0:editor.draft||editor.currentSpin||!!app.history[app.token])
                onClicked:editor.fits?fitting.undo():editor.draft||editor.currentSpin?editor.cancel():app.revertOption()
            }
            A.Chip {
                id:save;visible:!editor.fits;primary:!editor.arcadeAudio||enabled;enabled:editor.canSave;width:85
                text:multiple&&editor.draft&&!editor.only?(editor.marked(app.choice.value,opt.current)?"Remove":"Add"):editor.currentSpin?"Keep":"Save"
                onClicked:editor.saveDraft()
            }
        }
    }
}
