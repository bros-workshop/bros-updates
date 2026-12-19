import QtQuick
import QtQuick.Controls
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
    readonly property bool multiple:["pool","multi","order"].includes(opt.type)
    readonly property bool mainAction:!!page.main_controls?.length&&opt.type==="action"
        &&(!!page.main_actions||page.id==="updates"&&opt.key==="check")
    readonly property bool supported:(mainAction&&!host.single)||(numeric&&!app.soundVolume)||toggle||multiple||opt.type==="choice"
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
    readonly property bool draft:numeric?adjustment!==undefined:only||app.choiceDraft
    property bool only:false
    readonly property bool currentSpin:!!app.spin
    readonly property bool shared:app.sharedChoice(opt)
    readonly property bool inspecting:!!app.hoverChoice||slider.hovering
    readonly property bool canSave:!blocked&&(!deck||(!comparing&&featured.value===app.choice.value))&&(currentSpin&&!!opt.can_set||draft&&(numeric||mixed&&typeof app.choice.value==="boolean"?!!opt.can_set:app.canKeepChoice))
    readonly property var featured:comparing?editor.savedChoice||({}):app.shown
    readonly property var sample:featured.sample||({})
    readonly property var number:slider.hovering?slider.pointerValue:adjustment??opt.current??opt.min??0
    readonly property var saved:shared&&!opt.inherited_default?opt.undo_value:opt.current
    readonly property bool meterList:page.id==="topshelf"&&opt.key==="meters"
    readonly property bool bank:choices.length>10
    readonly property int columns:compact?(meterList?3:onLock?6:choices.length>8?5:choices.length>6?4:Math.min(3,Math.max(1,choices.length))):bank?3:2
    readonly property int rows:compact?((bank||meterList)&&!onLock&&area.height>=390?3:2):Math.max(2,Math.min(5,Math.floor((area.height-42)/68)))
    readonly property int capacity:columns*rows
    readonly property int pages:Math.max(1,Math.ceil(choices.length/capacity))
    readonly property int visiblePage:Math.max(0,Math.min(pages-1,part))
    property int part:0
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
        return source==="Using "+value?source:source+"   ·   "+value
    }
    function label(value) {
        if(Array.isArray(value)) return value.map(x=>label(x)).join(" + ")||"None"
        const option=choices.find(c=>c.value===value)
        if(option)return String(option.label??value)
        if(value===null||value===undefined)return "Default"
        if(typeof value==="number")return Number(value.toPrecision(8))+(opt.unit||"")
        if(typeof value==="boolean")return value?"On":"Off"
        if(typeof value==="object")return "Custom"
        return String(value).split("/").pop()
    }
    function marked(v,value){return Array.isArray(value)?value.includes(v):value===v}
    function reset() {
        if(!app.adaptive)return
        pointed=-1;focused=-1;app.hoverChoice=null;adjustment=undefined;only=false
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
    onIdKeyChanged:Qt.callLater(reset)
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
        if(only)app.write("set",[app.choice.value])
        else if(numeric)app.write("set",adjustment)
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
        const next=Number((value+n*(opt.step||1)).toPrecision(9))
        change(Math.max(opt.min,Math.min(opt.max,next)))
    }
    function change(v){
        if(blocked)return
        adjustment=v===opt.current?undefined:v
        if(host.live.sessionId)host.live.update(opt.key,v,false)
    }
    A.Chip {
        id:returnButton
        visible:!!host.overviewKey||host.expanded||editor.draft||editor.currentSpin||
                (host.toggles?host.origin!=="toggles":!(editor.grouped&&host.origin==="home"&&page.id==="notices"))
        x:0;y:10;width:compact?92:127
        text:host.toggles&&host.origin==="toggles"?(host.expanded?"‹ Focus":"Cancel"):"‹ "+host.backLabel
        onClicked:host.toggles?host.back():host.leave()
    }
    A.Mark {id:badge;x:returnButton.visible?returnButton.width+1:0;y:2;width:compact?43:49;height:width;name:page.id||""}
    Column {
        id:head;x:badge.x+badge.width+1;width:Math.max(85,actions.x-x-6)
        A.Label {height:30;width:parent.width;font.pixelSize:23;font.weight:Font.DemiBold;text:Nav.pageTitle(editor.page)}
        A.Label {height:21;width:parent.width;font.pixelSize:14;color:"#a7ccdb";text:editor.grouped?"":opt.label||""}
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
        A.Chip {visible:editor.drip&&!host.detail;width:75;size:12;text:"Opening";picked:opt.key==="open_pool";onClicked:host.select("open_pool")}
        A.Chip {visible:editor.drip&&!host.detail;width:71;size:12;text:"Closing";picked:opt.key==="close_pool";onClicked:host.select("close_pool")}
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
            visible:editor.grouped||host.toggles&&!editor.grouped
            readonly property string details:editor.grouped?({"privacy":"Privacy details","updates":"Details & undo","notices":"Quiet time & more"})[page.id]||"":""
            width:details?(compact?145:174):compact?100:editor.grouped?198:124
            text:details||(editor.grouped?"All settings":compact?"Controls":"Page controls")
            onClicked:editor.grouped&&!host.toggles?host.details():host.browse("index",page.id)
        }
        A.Chip {width:compact?67:84;text:host.expanded?"Focus":"More";visible:editor.supported&&!editor.grouped;onClicked:{app.hoverChoice=null;host.expanded=!host.expanded}}
        A.Chip {
            width:39;text:"•••";Accessible.name:"Page actions"
            onClicked:pageMenu.open()
            Menu {
                id:pageMenu;y:parent.height
                MenuItem {text:"Add files…";enabled:!!editor.page.drop;onTriggered:host.importRequested()}
                MenuItem {text:editor.page.reset_label||"Machine defaults…";onTriggered:host.defaultsRequested()}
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
    Row {
        id:linked
        y:56;spacing:7;visible:editor.drip&&!host.detail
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
        readonly property int divider:compact?width:Math.floor(width*.575)
        readonly property int sampleHeight:compact?height-(editor.arcadeAudio?70:numeric?75:editor.rows*69+5+(editor.pages>1?36:0)):height
        Item {
            id:preview;width:area.divider;height:area.sampleHeight
            A.Prism {anchors.fill:parent;edge:badge.glow;beam:true}
            A.Label {
                x:12;y:4;height:32;width:parent.width-24-(editor.deck?sampleNote.width+6:0)
                text:(editor.comparing?"Saved   ·   ":editor.inspecting?"Preview   ·   ":editor.draft?"Draft   ·   ":"")+
                    (editor.arcadeAudio?editor.cartridgeStatus:numeric?editor.label(editor.number):editor.featured.label||editor.label(opt.current))
                color:editor.cartridgeStatus.startsWith("Silent")?"#ffbf8e":"#b6f4ef";font.pixelSize:17;font.weight:Font.DemiBold
            }
            A.Label {
                id:sampleNote;visible:editor.deck
                anchors.right:parent.right;anchors.rightMargin:12;y:4;height:32
                text:editor.sample.warning|| (editor.sample.omitted?"Some settings left out":
                    editor.sample.personal?"Sample with your settings":"Theme sample")
                font.pixelSize:13;color:editor.sample.warning||editor.sample.omitted?"#ffd09b":"#adcbda"
            }
            Item {
                id:art;x:7;y:38;width:parent.width-14;height:parent.height-y-8;clip:true
                Loader {
                    id:visual;anchors.fill:parent
                    active:editor.visible&&area.visible&&editor.supported&&!liveArt.visible
                    sourceComponent:editor.arcadeAudio?cartridgeArt:editor.deck?theme:numeric?meters:picture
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
                    NumberPreview {studio:editor.app;option:editor.opt;candidate:Number(editor.number)}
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
            width:parent.width-x;height:parent.height-y
            readonly property int topSpace:compact||numeric&&!editor.cartridgeLevel?0:43
            A.Label {
                height:37;width:parent.width;visible:!compact&&(!numeric||editor.cartridgeLevel)
                text:editor.cartridgeLevel?"Choose a level":editor.gameSounds?"All games":editor.cartridge?"Cartridge sound":editor.deck?"Choose a Deck":opt.label||"";font.pixelSize:18;font.weight:Font.DemiBold
            }
            Grid {
                id:grid;visible:!numeric;y:controls.topSpace;width:parent.width
                columns:editor.columns;spacing:6
                Repeater {
                    id:tiles
                    model:area.visible&&editor.visible&&!numeric?editor.choices.slice(editor.visiblePage*editor.capacity,(editor.visiblePage+1)*editor.capacity):[]
                    delegate:A.Chip {
                        id:tile;required property var modelData;required property int index
                        readonly property int position:editor.visiblePage*editor.capacity+index
                        readonly property bool kept:!editor.mixed&&editor.marked(modelData.value,editor.saved)
                        readonly property bool proposed:editor.arcadeAudio&&editor.draft&&modelData.value===app.choice.value
                        readonly property bool pointedAt:hovered||activeFocus
                        readonly property string poster:app.localUrl(modelData.preview?.idle||modelData.preview?.image||modelData.waveform?.image)
                        width:Math.floor((grid.width+grid.spacing)/grid.columns-grid.spacing)
                        height:compact?63:Math.min(editor.deck?121:96,Math.floor((controls.height-controls.topSpace-(editor.pages>1?39:0)+6)/editor.rows)-6)
                        padding:3
                        primary:editor.arcadeAudio&&kept&&!editor.draft
                        accent:proposed?"#ffca88":"#63f6f5"
                        picked:pointedAt||editor.arcadeAudio&&kept||editor.draft&&modelData.value===app.choice.value
                        Accessible.name:editor.gameSounds?(modelData.value?"All on":"All off"):modelData.label||editor.label(modelData.value)
                        hint:editor.deck?"":modelData.help||""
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
                                id:thumb;visible:!!tile.poster
                                x:3;y:1;height:parent.height-(editor.meterList&&compact?34:23);width:parent.width-6
                                source:tile.poster;fillMode:editor.deck?Image.PreserveAspectCrop:Image.PreserveAspectFit
                                clip:true
                                asynchronous:true;sourceSize.width:260;mipmap:true
                            }
                            Rectangle {
                                visible:editor.deck&&!!tile.modelData.opt_in
                                x:4;y:2;radius:3;color:"#ed0a1627";width:52;height:19
                                A.Label {anchors.centerIn:parent;text:"Opt-in";color:"#ffd09b";font.pixelSize:12}
                            }
                            A.Label {
                                x:3;y:thumb.visible?thumb.height+1:0;width:parent.width-6-(tile.kept?15:0);height:parent.height-y
                                horizontalAlignment:Text.AlignHCenter;maximumLineCount:thumb.visible&&!(editor.meterList&&compact)?1:2;wrapMode:Text.Wrap
                                text:editor.arcadeAudio?tile.Accessible.name:tile.modelData.label||editor.label(tile.modelData.value)
                                color:tile.primary?"#092032":tile.proposed?tile.accent:"#ecf8ff"
                                font.pixelSize:editor.arcadeAudio?17:compact?13:14;font.weight:Font.DemiBold
                            }
                            A.Label {
                                anchors.right:parent.right;anchors.rightMargin:editor.arcadeAudio?10:0
                                anchors.bottom:parent.bottom;anchors.bottomMargin:editor.arcadeAudio?(parent.height-height)/2:0
                                visible:tile.kept||tile.proposed
                                text:tile.proposed?"Draft":editor.ordered&&Array.isArray(editor.saved)?String(editor.saved.indexOf(tile.modelData.value)+1):"✓"
                                color:tile.primary?"#092032":tile.proposed?tile.accent:"#99cca9";height:23
                                font.pixelSize:tile.proposed?13:editor.arcadeAudio?20:15
                            }
                        }
                    }
                }
            }
            A.Label {
                y:grid.y+grid.implicitHeight+10;width:parent.width
                height:Math.max(0,parent.height-y)
                visible:editor.passwordNotice||(editor.deck&&!editor.compact&&editor.pages===1&&height>=48)
                text:editor.passwordNotice?opt.notice:editor.featured.help||""
                verticalAlignment:editor.passwordNotice?Text.AlignTop:Text.AlignVCenter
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
                visible:!editor.choices.length&&!editor.numeric
                anchors.centerIn:parent;width:parent.width-16;wrapMode:Text.Wrap
                text:editor.blocked?"Reading choices…":"No choices available. Open More for details."
            }
            Loader {
                id:levelPicker;active:editor.cartridgeLevel&&editor.visible&&area.visible
                y:controls.topSpace;width:parent.width
                sourceComponent:A.CartridgeLevel {editor:host.editor}
            }
            Column {
                anchors.centerIn:parent;width:parent.width;visible:numeric&&!editor.cartridgeLevel;spacing:5
                A.Label {visible:!compact;text:opt.label||"";height:34;width:parent.width;font.pixelSize:19}
                Row {
                    width:parent.width;spacing:7
                    A.Chip {width:41;text:"−";onClicked:editor.step(-1)}
                    Slider {
                        id:slider;width:controls.width-96;height:34
                        enabled:!editor.blocked
                        from:numeric?opt.min??0:0;to:numeric?opt.max??1:1;stepSize:opt.step||1
                        value:numeric?Number(editor.adjustment??opt.current??from):0
                        hoverEnabled:true;snapMode:Slider.SnapAlways
                        HoverHandler {id:pointer}
                        readonly property bool hovering:visible&&pointer.hovered&&!pressed
                        readonly property real pointerValue:valueAt(Math.max(0,Math.min(1,(pointer.point.position.x-leftPadding-handle.width/2)/Math.max(1,availableWidth-handle.width))))
                        onMoved:editor.change(Number(value.toPrecision(9)))
                    }
                    A.Chip {width:41;text:"+";onClicked:editor.step(1)}
                }
                A.Label {width:parent.width;height:22;horizontalAlignment:Text.AlignHCenter;text:editor.label(editor.number);color:"#a8dada"}
            }
        }
    }
    Item {
        visible:!host.detail&&!editor.grouped;y:parent.height-63;width:parent.width;height:63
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
                text:app.errors[app.token]||page.fact_error||host.live.error||(editor.passwordNotice?opt.help:opt.notice)||
                    (editor.gameSounds?"You can then change Survivors and Cartridges separately.":
                     editor.cartridge?(editor.draft?"Keep to save this change.":editor.cartridgeLevel?"0 mutes cartridges. 5 is full volume.":"Game sounds changes this switch too."):"")||
                    (editor.deck&&!editor.draft?(app.history[app.token]?"Undo returns to "+editor.label(app.history[app.token].value)+".":"Select a Deck to preview it here."):"")||
                    (editor.shared&&editor.saved!==opt.current? (app.ridingDeck.title||"Deck")+" keeps "+editor.label(opt.current):
                    editor.draft?(editor.only?"Only   ·   ":"Draft   ·   ")+(numeric?editor.label(adjustment):app.choice.label||editor.label(app.choice.value)):
                    app.settingNotice||opt.label||"")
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
                visible:app.playingSound||editor.currentSpin||!!page.live_preview||
                    (opt.can_audition?app.canPlaySound:!numeric&&!toggle&&!!app.choiceCanTry)
                text:editor.currentSpin||app.playingSound?"Stop":opt.can_audition?"Play":page.live_preview?"Live":"Try"
                enabled:app.playingSound||!editor.blocked
                onClicked:editor.play()
            }
            A.Chip {width:66;text:"Reset";enabled:!editor.blocked;visible:!!opt.can_unset&&!opt.inherited_default&&!editor.draft&&!editor.currentSpin;hint:opt.unset_label||"";onClicked:app.write("unset")}
            A.Chip {
                id:undo;width:74;text:editor.draft||editor.currentSpin?"Cancel":"Undo"
                enabled:!editor.blocked&&(editor.draft||editor.currentSpin||!!app.history[app.token])
                onClicked:editor.draft||editor.currentSpin?editor.cancel():app.revertOption()
            }
            A.Chip {
                id:save;primary:!editor.arcadeAudio||enabled;enabled:editor.canSave;width:85
                text:multiple&&editor.draft&&!editor.only?(editor.marked(app.choice.value,opt.current)?"Remove":"Add"):"Keep"
                onClicked:editor.saveDraft()
            }
        }
    }
}
