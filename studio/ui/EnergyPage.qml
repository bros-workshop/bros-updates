import QtQuick
import QtQuick.Controls
import "Nav.js" as Nav
import "adaptive" as A

// Energy on one page: what is true now, what each power level does to each effect, and what happens when you walk away.
// Send says all of it (`bro send settings`). The times are Zone's.
OwnPage {
    id:panel
    scroll:pageScroll;stack:pageStack
    readonly property var times:({ac:["idle","saver","screen_off","suspend"].map(k=>"zone.ac."+k),battery:["idle","saver","screen_off","suspend"].map(k=>"zone.battery."+k)})
    readonly property var rules:[
        {key:"send.auto.on_ac",name:"Plugged in",mark:"plug"},
        {key:"send.auto.on_battery",name:"On battery",mark:"battery"},
        {key:"send.auto.gaming",name:"In games",mark:"games"}]
    readonly property var keeps:({"chill":"send.keep.battery","locked-in":"send.keep.gaming"})
    taken:rules.map(r=>r.key).concat(times.ac,times.battery,Object.values(keeps),["send.automatic"])
    groups:{
        app.revision
        return [{title:"More",closed:true,keys:[].concat(...(page.sections||[]).map(s=>s.options.map(o=>o.key))).filter(k=>!taken.includes(k))}]
    }
    readonly property bool cells:said?said.battery!==false:true
    readonly property var effects:said?.effects||[]
    readonly property bool trying:editorView.trying
    // Undo takes back the newest change, whether it was saved here or kept after trying it on.
    property int receipts:app.fitting.on?app.fitting.kept.length:0
    property bool keptLast:false
    property int before:0
    property string wore:""
    onReceiptsChanged:{if(receipts>before)keptLast=true;before=receipts}
    onSavesChanged:keptLast=false
    readonly property bool takesKept:receipts>0&&(keptLast||!last)
    undoes:(takesKept?fields[wore]:fields[last])?.label||""
    function undo(){
        if(busy||editorView.trying)return
        if(takesKept){app.fitting.undo();keptLast=receipts>0}
        else revert()
    }
    // What is true now changes with it.
    Connections {target:panel.app.fitting;function onDid(line){if(line.wear||line.off||line.undo)panel.look()}}
    // The level in force now can be worn on the real desktop first. The others have nothing to show yet.
    function choose(key,level){
        if(app.fitting.on&&said?.now===key&&!said?.pinned){wore=key;app.fitting.wear(key,level)}
        else save(fields[key],level)
    }
    function kept(level){return [].concat(fields[keeps[level]]?.current||[])}
    function keeping(level,effect){
        const list=kept(level)
        return list.includes("*")||list.includes(effect.key)||effect.key==="hypr"&&list.includes("send")
    }
    // Send's own word for it. A choice made a moment ago counts at once, by the same rule.
    function doing(level,effect){
        const at=effect.at[level], keep=!!keeps[level]&&keeping(level,effect)
        return at.kept===keep?at.now:!keep?at.plain:level==="chill"||said?.power==="locked-in"?"full":effect.at[said?.power||"full-send"].now
    }
    function hold(level,effect){
        const o=fields[keeps[level]], names=effect.key==="hypr"?["hypr","send"]:[effect.key]
        const list=kept(level).includes("*")?effects.map(e=>e.key):kept(level)
        save(o,keeping(level,effect)?list.filter(k=>!names.includes(k)):list.concat([effect.key]))
    }
    property string open:""
    function where(key){
        const at=rules.findIndex(r=>r.key===key||keeps[fields[r.key]?.current]===key)
        if(at>=0)return cards.itemAt(at)
        if(Object.values(keeps).includes(key))return cards.itemAt(1)
        for(let i=0;i<walks.count;i++)if(walks.itemAt(i).keys.includes(key)){open=key;return walks.itemAt(i)}
        return key==="send.automatic"?now:rows.rowFor(key)
    }

    component Words:A.Label {height:implicitHeight;fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;elide:Text.ElideNone}
    component Head:A.Label {height:34;font.pixelSize:18;font.weight:Font.DemiBold;color:Qt.tint("#ffffff",Qt.alpha(panel.tint,.5));verticalAlignment:Text.AlignBottom;bottomPadding:5}
    // One effect as a small lamp: lit, half lit or dark.
    component Lamp:Item {
        id:lamp
        property string doing:"full"
        property color ink:panel.tint
        width:11;height:11
        Rectangle {anchors.fill:parent;radius:6;color:"transparent";border.width:1.5;border.color:lamp.doing==="paused"?"#50667a":lamp.ink}
        Item {
            width:parent.width/2;height:parent.height;clip:true;visible:lamp.doing!=="paused"
            Rectangle {width:lamp.width;height:lamp.height;radius:6;color:lamp.ink}
        }
        Rectangle {anchors.fill:parent;radius:6;color:lamp.ink;visible:lamp.doing==="full"}
    }

    Flickable {
        id:pageScroll
        width:parent.width;height:parent.height-(panel.trying?62:foot.visible?46:0)
        clip:true;boundsBehavior:Flickable.StopAtBounds
        contentWidth:width;contentHeight:pageStack.height+8
        ScrollBar.vertical:ScrollBar {}
        Column {
            id:pageStack
            width:pageScroll.width-14;spacing:panel.narrow?8:13
            Item {
                id:now
                width:parent.width;height:panel.narrow?102:158
                A.Prism {
                    anchors.fill:parent;edge:panel.tint;side:panel.side;body:"#081322";beam:true;calm:panel.app.calm;rays:.6
                    shape:panel.said?.sign||"plug";lamps:panel.said?.lamps||[1,1,1,1]
                    room:Qt.rect(panel.narrow?16:22,8,panel.narrow?170:230,height-16)
                    answer:[panel.said?.title,panel.said?.detail].join()
                }
                Column {
                    x:panel.narrow?196:268;anchors.verticalCenter:parent.verticalCenter;spacing:panel.narrow?3:5
                    width:(automatic.visible?automatic.x-20:parent.width-40)-x
                    A.Label {height:20;font.pixelSize:14;font.weight:Font.DemiBold;text:"Right now";color:Qt.tint("#ffffff",Qt.alpha(panel.tint,.72))}
                    Words {width:parent.width;font.pixelSize:panel.narrow?24:30;font.weight:Font.DemiBold;color:"#f1fcff";text:panel.said?.title||(panel.page.facts_pending?"Reading…":"")}
                    Words {width:parent.width;font.pixelSize:panel.narrow?14:16;color:"#c5dcea";text:panel.said?.detail||"";visible:!!text}
                }
                GlassButton {
                    id:automatic;objectName:"act:send.automatic";page:panel;lead:true
                    visible:!!panel.said?.manual;width:190;height:46;x:parent.width-width-40;anchors.verticalCenter:parent.verticalCenter
                    text:panel.pending("send.automatic")?"One moment…":panel.fields["send.automatic"]?.button||"";enabled:!panel.busy
                    onClicked:panel.act(panel.fields["send.automatic"])
                }
            }
            Item {
                width:parent.width;height:30
                Head {width:parent.width*.4;height:parent.height;text:"When"}
                Row {
                    anchors.right:parent.right;anchors.rightMargin:6;anchors.bottom:parent.bottom;anchors.bottomMargin:6;spacing:18
                    Repeater {
                        model:[["full","Full"],["lighter","Lighter"],["paused","Paused"]]
                        Row {
                            required property var modelData
                            spacing:7
                            Lamp {doing:parent.modelData[0];anchors.verticalCenter:parent.verticalCenter}
                            A.Label {text:parent.modelData[1];font.pixelSize:13;color:"#b9cfdd"}
                        }
                    }
                }
            }
            Grid {
                id:deck
                width:parent.width;columns:panel.narrow?1:3;spacing:panel.narrow?9:14
                Repeater {
                    id:cards;model:panel.rules
                    Item {
                        id:card
                        required property var modelData
                        readonly property var opt:panel.fields[modelData.key]||({})
                        readonly property string level:opt.current||""
                        readonly property var pick:opt.choices?.find(c=>c.value===level)
                        readonly property color ink:pick?.color||panel.tint
                        readonly property bool here:panel.said?.now===modelData.key
                        readonly property bool found:[modelData.key,panel.keeps[level]].includes(panel.found)
                        readonly property bool useless:modelData.key==="send.auto.on_battery"&&!panel.cells
                        readonly property bool keepable:!!panel.keeps[level]&&panel.effects.some(e=>e.at[level]?.plain!=="full")
                        readonly property var held:keepable?panel.effects.filter(e=>e.at[level].plain!=="full"&&panel.keeping(level,e)):[]
                        width:(deck.width-(deck.columns-1)*deck.spacing)/deck.columns
                        height:body.height+(panel.narrow?20:32);opacity:useless?.55:1
                        A.Prism {
                            anchors.fill:parent;edge:card.ink;side:panel.side;calm:panel.app.calm
                            body:card.here?Qt.tint("#0b1a2b",Qt.alpha(card.ink,.06)):"#0b1828";beam:card.here||card.found;rays:card.here&&!panel.narrow?.35:0
                            answer:[card.level,card.found].join()
                        }
                        Column {
                            id:body
                            x:panel.narrow?16:20;y:panel.narrow?10:16;width:parent.width-2*x;spacing:panel.narrow?7:12
                            Item {
                                width:parent.width;height:panel.narrow?46:32
                                A.Mark {id:sign;name:card.modelData.mark;tint:String(card.ink);width:36;height:36;x:-6;anchors.verticalCenter:parent.verticalCenter}
                                Column {
                                    x:34;width:panel.narrow?150:parent.width-x-90;anchors.verticalCenter:parent.verticalCenter
                                    Words {width:parent.width;font.pixelSize:panel.narrow?17:19;font.weight:Font.DemiBold;text:card.modelData.name;color:"#f1fcff"}
                                    A.Label {visible:panel.narrow&&card.here;height:visible?17:0;font.pixelSize:12;font.weight:Font.Bold;text:"Right now";color:card.ink}
                                }
                                A.Label {visible:!panel.narrow&&card.here;anchors.right:parent.right;height:parent.height;font.pixelSize:13;font.weight:Font.Bold;text:"Right now";color:card.ink}
                                Loader {active:panel.narrow;x:190;width:parent.width-x;height:46;sourceComponent:levels_}
                            }
                            Loader {active:!panel.narrow;visible:active;width:parent.width;height:active?84:0;sourceComponent:levels_}
                            Component {
                                id:levels_
                                Row {
                                    id:tiles;spacing:8
                                    Repeater {
                                        model:card.opt.choices||[]
                                        AbstractButton {
                                            id:tile
                                            required property var modelData
                                            readonly property bool picked:card.level===modelData.value
                                            readonly property color ink:modelData.color||panel.tint
                                            objectName:"level:"+card.modelData.key+":"+modelData.value
                                            width:(tiles.width-16)/3;height:tiles.height
                                            hoverEnabled:true;activeFocusOnTab:true;enabled:!!card.opt.can_set&&!panel.busy;checkable:false
                                            Accessible.role:Accessible.RadioButton;Accessible.name:card.modelData.name+", "+modelData.label
                                            Accessible.checked:picked;Accessible.description:Nav.sentence(modelData.help)
                                            ToolTip.visible:hovered&&!!ToolTip.text;ToolTip.delay:500;ToolTip.text:Nav.sentence(modelData.help)
                                            Keys.onReturnPressed:click()
                                            onActiveFocusChanged:if(activeFocus)panel.reveal(card)
                                            onClicked:panel.choose(card.modelData.key,modelData.value)
                                            background:Item {
                                                A.Prism {
                                                    anchors.fill:parent;edge:tile.ink;side:panel.side;calm:panel.app.calm;rays:tile.picked?.8:.2;beam:tile.picked||tile.hovered
                                                    body:Qt.tint("#0a1828",Qt.alpha(tile.ink,tile.down?.36:tile.picked?.26:tile.hovered?.13:.03));answer:tile.picked
                                                }
                                                Rectangle {anchors.fill:parent;anchors.margins:-3;color:"transparent";radius:7;border.color:"white";border.width:tile.activeFocus&&tile.focusReason!==Qt.MouseFocusReason?2:0}
                                            }
                                            contentItem:Item {
                                                Row {
                                                    visible:panel.narrow;anchors.centerIn:parent;spacing:2
                                                    A.Mark {name:tile.modelData.mark||"";tint:tile.picked?String(tile.ink):"#7b93a6";halo:tile.picked;width:34;height:34}
                                                    A.Label {height:34;text:tile.modelData.label;font.pixelSize:15;font.weight:Font.Bold;color:tile.picked?"#ffffff":"#b3c7d6"}
                                                }
                                                Column {
                                                    visible:!panel.narrow;anchors.centerIn:parent;spacing:0
                                                    A.Mark {name:tile.modelData.mark||"";tint:tile.picked?String(tile.ink):"#7b93a6";halo:tile.picked;width:44;height:44;anchors.horizontalCenter:parent.horizontalCenter}
                                                    A.Label {height:22;text:tile.modelData.label;font.pixelSize:15;font.weight:Font.Bold;color:tile.picked?"#ffffff":"#b3c7d6";anchors.horizontalCenter:parent.horizontalCenter}
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            Grid {
                                id:lights
                                width:parent.width;columns:panel.narrow?4:3;spacing:panel.narrow?6:8
                                Repeater {
                                    model:card.level?panel.effects:[]
                                    AbstractButton {
                                        id:chip
                                        required property var modelData
                                        readonly property string doing:panel.doing(card.level,modelData)
                                        readonly property bool changes:card.keepable&&modelData.at[card.level].plain!=="full"
                                        readonly property bool held:changes&&panel.keeping(card.level,modelData)
                                        readonly property bool lit:doing==="full"
                                        readonly property bool dark:doing==="paused"
                                        objectName:"effect:"+card.modelData.key+":"+modelData.key
                                        width:(lights.width-(lights.columns-1)*lights.spacing)/lights.columns;height:panel.narrow?29:42
                                        hoverEnabled:true;activeFocusOnTab:changes;enabled:!panel.busy||!changes
                                        Accessible.role:changes?Accessible.CheckBox:Accessible.StaticText;Accessible.checked:held
                                        Accessible.name:modelData.name+", "+({full:"full",lighter:"lighter",paused:"paused"})[doing]
                                        Accessible.description:changes?"Keep it":""
                                        Keys.onReturnPressed:click()
                                        onActiveFocusChanged:if(activeFocus)panel.reveal(card)
                                        onClicked:if(changes)panel.hold(card.level,modelData)
                                        background:Rectangle {
                                            radius:7
                                            color:chip.changes&&chip.hovered?Qt.alpha(card.ink,.19):chip.lit?Qt.alpha(card.ink,.12):chip.dark?"transparent":Qt.alpha(card.ink,.05)
                                            border.width:chip.activeFocus&&chip.focusReason!==Qt.MouseFocusReason?2:1
                                            border.color:border.width===2?"white":chip.lit?Qt.alpha(card.ink,.62):chip.dark?"#203345":Qt.alpha(card.ink,.27)
                                        }
                                        contentItem:Item {
                                            Lamp {id:lamp;x:panel.narrow?8:10;anchors.verticalCenter:parent.verticalCenter;doing:chip.doing;ink:card.ink}
                                            A.Label {
                                                x:lamp.x+18;width:(pin.visible?pin.x:parent.width-4)-x;height:parent.height;minimumPixelSize:11
                                                text:chip.modelData.name;font.pixelSize:panel.narrow?13:14;font.weight:chip.lit?Font.DemiBold:Font.Medium
                                                color:chip.lit?"#f1fbff":chip.dark?"#7f95a7":"#bdd1de"
                                            }
                                            Text {
                                                id:pin;visible:chip.held;x:parent.width-width-6;anchors.verticalCenter:parent.verticalCenter
                                                text:String.fromCodePoint(0xf0403);font.family:"Symbols Nerd Font Mono";font.pixelSize:14;color:card.ink
                                            }
                                        }
                                    }
                                }
                            }
                            Words {
                                width:parent.width;font.pixelSize:panel.narrow?13:14;color:panel.problem(card.modelData.key)||panel.problem(panel.keeps[card.level]||"")?"#ffbe95":"#a8c1d3"
                                visible:!panel.narrow||!!card.held.length||text!==""&&card.modelData.key==="send.auto.on_battery"
                                text:panel.problem(card.modelData.key)||panel.problem(panel.keeps[card.level]||"")||(card.useless?"This computer has no battery.":
                                    card.held.length?(card.level==="chill"?"Kept at full: ":"Kept going: ")+card.held.map(e=>e.name).join(", "):
                                    !card.level?"":card.keepable?card.level==="chill"?"Tap an effect to keep it at full.":"Tap an effect to keep it going.":"Everything runs at full.")
                            }
                        }
                    }
                }
            }
            Item {
                width:parent.width;height:panel.narrow?26:34
                Head {width:parent.width*.4;height:parent.height;text:"When you walk away"}
                A.Label {anchors.right:parent.right;anchors.rightMargin:6;width:parent.width*.58;height:parent.height;verticalAlignment:Text.AlignBottom;bottomPadding:6;horizontalAlignment:Text.AlignRight;font.pixelSize:13;color:"#a8c1d3";text:"A film, a game or Caffeine holds all of this back."}
            }
            Repeater {
                id:walks;model:[{name:"Plugged in",mark:"plug",keys:panel.times.ac,rule:"send.auto.on_ac"},{name:"On battery",mark:"battery",keys:panel.times.battery,rule:"send.auto.on_battery"}]
                Column {
                    id:walk
                    required property var modelData
                    readonly property var keys:modelData.keys
                    function time(n){const v=panel.fields[keys[n]]?.current;return typeof v==="number"?v:0}
                    function said(n){return Nav.amount(panel.fields[keys[n]]||{},time(n))}
                    readonly property real idle:time(0)
                    readonly property real asleep:time(3)||Infinity
                    // Chill can skip the saver and go straight to the lock.
                    readonly property bool skips:panel.fields[modelData.rule]?.current==="chill"&&panel.fields["zone.chill"]?.current==="skip"&&!panel.kept("chill").some(k=>["*","zone"].includes(k))
                    readonly property real locks:!idle?Infinity:idle+(skips?0:time(1))
                    readonly property real dark:!time(2)?Infinity:locks+time(2)
                    readonly property bool useless:modelData.mark==="battery"&&!panel.cells
                    // Each step: its name, what ends it, when it starts, and the setting that says so.
                    readonly property var steps:{
                        panel.app.revision
                        const all=[
                            {name:"Awake",mark:"wake_up",from:0,part:time(3)?.25:.27,key:keys[0],says:!idle?"The saver never starts":(skips||!time(1)?"Locks after ":"Saver after ")+said(0),fill:["#0f4a50","#15606a"],ink:"#7ff3ea"},
                            {name:skips||!time(1)?"No saver":"Saver",mark:"stars",from:skips||!time(1)?Infinity:idle||Infinity,part:.19,key:keys[1],says:skips?"Chill skips it":time(1)?"Locks "+said(1)+" later":"Locks right away",fill:["#23407e","#34379a"],ink:"#a9c4ff"},
                            {name:"Locked",mark:"bouncer",from:locks,part:.21,key:keys[2],says:time(2)?"Screen off "+said(2)+" later":"The screen stays on",fill:["#46308c","#5a2c86"],ink:"#d3b6ff"},
                            {name:"Screen off",mark:"dark",from:dark,part:time(3)?.17:.33,key:keys[3],says:time(3)?"Then it sleeps":"Never sleeps",fill:["#1a1f3a","#12172b"],ink:"#a5b1d6"}]
                        if(time(3))all.push({name:"Asleep",mark:"night",from:asleep,part:.18,key:keys[3],says:"After "+said(3)+(panel.narrow?"":" away"),fill:["#0a0e1d","#060913"],ink:"#8296c4"})
                        return all.map(s=>Object.assign(s,{met:s.from<asleep||s.name==="Asleep"}))
                    }
                    readonly property string openKey:keys.includes(panel.open)?panel.open:""
                    width:parent.width;spacing:7;opacity:useless?.55:1
                    Item {
                        width:parent.width;height:panel.narrow?50:74
                        A.Mark {id:face;name:walk.modelData.mark;tint:String(panel.tint);width:36;height:36;x:0;anchors.verticalCenter:bar.verticalCenter}
                        Words {x:36;width:bar.x-x-8;anchors.verticalCenter:bar.verticalCenter;font.pixelSize:panel.narrow?15:17;font.weight:Font.DemiBold;text:walk.modelData.name;color:"#f1fcff"}
                        Row {
                            id:bar
                            x:panel.narrow?132:164;width:parent.width-x;height:parent.height;spacing:3
                            Repeater {
                                id:segments;model:walk.steps
                                AbstractButton {
                                    id:step
                                    required property var modelData
                                    required property int index
                                    readonly property bool shown:walk.openKey===modelData.key&&modelData.name!=="Asleep"
                                    objectName:"time:"+modelData.key+(modelData.name==="Asleep"?":asleep":"")
                                    width:(bar.width-(segments.count-1)*bar.spacing)*modelData.part;height:bar.height
                                    hoverEnabled:true;activeFocusOnTab:modelData.name!=="Asleep"
                                    Accessible.name:walk.modelData.name+", "+modelData.name+". "+modelData.says
                                    Keys.onReturnPressed:click()
                                    onActiveFocusChanged:if(activeFocus)panel.reveal(walk)
                                    onClicked:panel.open=panel.open===modelData.key?"":modelData.key
                                    background:Rectangle {
                                        topLeftRadius:step.index?3:11;bottomLeftRadius:step.index?3:11
                                        topRightRadius:step.index===segments.count-1?11:3;bottomRightRadius:topRightRadius
                                        opacity:step.modelData.met?1:.4
                                        gradient:Gradient {
                                            orientation:Gradient.Horizontal
                                            GradientStop {position:0;color:Qt.lighter(step.modelData.fill[0],step.hovered||step.shown?1.25:1)}
                                            GradientStop {position:1;color:Qt.lighter(step.modelData.fill[1],step.hovered||step.shown?1.25:1)}
                                        }
                                        border.width:step.activeFocus&&step.focusReason!==Qt.MouseFocusReason?2:1
                                        border.color:border.width===2?"white":Qt.alpha(step.modelData.ink,step.shown?.95:step.hovered?.6:.24)
                                        // Light along the top edge, as on the glass.
                                        Rectangle {x:10;width:parent.width-20;y:1;height:1;color:Qt.alpha(step.modelData.ink,.34)}
                                    }
                                    contentItem:Item {
                                        opacity:step.modelData.met?1:.55
                                        A.Mark {id:face2;visible:step.width>112;name:step.modelData.mark;tint:step.modelData.ink;width:panel.narrow?30:38;height:width;x:panel.narrow?1:6;anchors.verticalCenter:parent.verticalCenter}
                                        Column {
                                            x:face2.visible?face2.x+face2.width+(panel.narrow?1:4):panel.narrow?6:12;width:parent.width-x-4;anchors.verticalCenter:parent.verticalCenter;spacing:1
                                            Words {width:parent.width;font.pixelSize:panel.narrow?14:15;font.weight:Font.DemiBold;text:step.modelData.name;color:"#f4fbff"}
                                            Words {width:parent.width;visible:!!text;font.pixelSize:panel.narrow?12:14;text:step.modelData.says;color:Qt.tint("#dbe7f2",Qt.alpha(step.modelData.ink,.45))}
                                        }
                                    }
                                }
                            }
                        }
                    }
                    // The times to pick from open right under the bar.
                    Item {
                        id:drawer
                        readonly property var opt:panel.fields[walk.openKey]||({})
                        readonly property var stops:{
                            const all=(opt.stops||[]).slice()
                            if(typeof opt.current==="number"&&!all.includes(opt.current))all.push(opt.current)
                            return all.sort((a,b)=>opt.zero==="Never"?(a||Infinity)-(b||Infinity):a-b)
                        }
                        visible:!!walk.openKey;x:bar.x;width:parent.width-x;height:visible?times.height+times.y+6:0
                        A.Label {id:asks;height:26;width:parent.width;font.pixelSize:14;color:panel.problem(walk.openKey)?"#ffbe95":"#c5dcea";text:panel.problem(walk.openKey)||Nav.sentence(drawer.opt.help)}
                        Flow {
                            id:times;y:28;width:parent.width;spacing:6
                            Repeater {
                                model:drawer.visible?drawer.stops:[]
                                A.Chip {
                                    required property var modelData
                                    objectName:"stop:"+walk.openKey+":"+modelData
                                    width:Math.max(66,implicitWidth);height:34;size:14;accent:panel.tint
                                    text:Nav.amount(drawer.opt,modelData);picked:drawer.opt.current===modelData;enabled:!!drawer.opt.can_set&&!panel.busy
                                    Accessible.name:(drawer.opt.label||"")+" "+text
                                    onClicked:panel.save(drawer.opt,modelData)
                                }
                            }
                        }
                    }
                }
            }
            SettingRows {id:rows;panel:panel;width:pageStack.width}
        }
    }
    PageFoot {id:foot;panel:panel;y:parent.height-38;width:pageScroll.width-14;visible:!panel.trying&&(!!panel.page.fact_error||!!panel.undoes)}
}
