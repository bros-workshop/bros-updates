import QtQuick
import QtQuick.Controls
import QtQuick.Window
import Quickshell.Io
import "Nav.js" as Nav
import "adaptive" as A

// Wi-Fi roaming on one page: the network you're on, how strong it is where you sit, and how soon your PC moves to a
// stronger access point. Roam says the first part for as long as the page is open (roam/page.py).
OwnPage {
    id:panel
    scroll:pageScroll;stack:pageStack
    taken:["roam.margin","roam.cooldown","roam.on"]
    groups:[{title:"",closed:false,keys:Object.keys(fields).filter(k=>!taken.includes(k))}]
    readonly property color gold:"#ffcf87"
    readonly property var paces:plan.paces||[]
    readonly property var margin:fields["roam.margin"]||({})
    readonly property var wait:fields["roam.cooldown"]||({})
    // What Roam says now.
    property var live:null
    property bool ended:false
    readonly property bool linked:live?.signal!==undefined
    // A choice under the pointer, a slider on its way or a choice being saved shows on the bar at once.
    property var pointed:null
    property var drag:({})
    property var owed:[]
    property var aim:null
    readonly property var picked:aim||paces.find(p=>p.margin===margin.current&&p.cooldown===wait.current)||null
    readonly property real lead:drag["roam.margin"]??pointed?.margin??aim?.margin??margin.current??0
    readonly property real needs:(live?.signal||0)+lead

    Process {
        id:reader
        command:(panel.plan.reads||[]).map(a=>a.replace("{root}",panel.app.rootPath))
        running:panel.visible&&panel.Window.visibility!==Window.Hidden&&command.length>0
        stdinEnabled:true
        stdout:SplitParser {onRead:line=>{try {panel.live=JSON.parse(line)} catch(e) {}}}
        onStarted:panel.ended=false
        onExited:{panel.live=null;panel.ended=true}
    }
    // A saved choice or Roam turned back on changes what it says.
    // A reload replaces the rows before Roam returns the next reading.
    property var lastBand
    onFieldsChanged:{
        const bands=fields["roam.bands"]
        if(bands&&bands.source!=="pending"&&bands.switch?.includes(bands.current))lastBand=bands.current
        if(reader.running)reader.write("\n")
    }

    // A choice sets two numbers. The second is saved when the first is.
    property var pair:null
    onBusyChanged:if(!busy)Qt.callLater(next)
    function next(){
        if(busy||!owed.length){if(!busy)aim=null;return}
        if(problem("roam.margin")||problem("roam.cooldown")){owed=[];aim=null;return}
        const [key,value]=owed[0]
        owed=owed.slice(1)
        if(value===undefined)revert()
        else if(fields[key].current===value)next()
        else {save(fields[key],value);pair.count++}
    }
    function pace(p){
        if(busy||owed.length||p.name===picked?.name||!margin.can_set)return
        aim=p;pair={name:p.name,count:0}
        owed=[["roam.margin",p.margin],["roam.cooldown",p.cooldown]]
        next()
    }
    function tune(o,value){
        drag=({})
        if(value===o.current)return
        pair=null
        save(o,value)
    }
    readonly property bool both:!!pair&&["roam.margin","roam.cooldown"].includes(last)
    undoes:both?pair.name:fields[last]?.label||""
    function undo(){
        if(busy||owed.length)return
        if(both&&pair.count===2)owed=[[last]]
        pair=null
        revert()
    }
    function where(key){
        if(key==="roam.bands")return rows.rowFor(key)
        if(key==="roam.on")return now
        opened=Object.assign({},opened,{fine:true})
        return key==="roam.cooldown"?waits:leads
    }

    component Words:A.Label {height:implicitHeight;fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;elide:Text.ElideNone}
    // An access point, small: yours in the page's color, another in violet.
    component Dot:Rectangle {width:10;height:10;rotation:45;radius:1.5;color:panel.side;border.width:1;border.color:Qt.lighter(panel.side,1.35)}

    // Your signal on one bar, the others of this network on it too, and the mark one of them has to reach.
    component Reach:Item {
        id:reach
        readonly property real at:width*Math.min(100,panel.live?.signal||0)/100
        readonly property bool marked:panel.linked&&!!panel.live.moves&&panel.lead>0
        readonly property bool meets:marked&&panel.needs<=100
        height:62
        Rectangle {id:track;y:12;width:parent.width;height:18;radius:9;color:"#0b1b2b";border.color:"#2a4a63"}
        Rectangle {
            y:track.y;height:track.height;radius:9;width:Math.max(height,reach.at);visible:panel.linked
            gradient:Gradient {
                orientation:Gradient.Horizontal
                GradientStop {position:0;color:Qt.darker(panel.tint,2.6)}
                GradientStop {position:1;color:panel.tint}
            }
            Rectangle {x:9;width:parent.width-18;y:2;height:1;color:Qt.alpha("white",.45)}
            Behavior on width {enabled:!panel.app.calm;NumberAnimation {duration:420;easing.type:Easing.OutCubic}}
        }
        // The lead it takes, from your signal to the mark.
        Rectangle {x:reach.at;width:Math.max(0,mark.x-x);y:track.y+8;height:2;color:Qt.alpha(panel.gold,.55);visible:reach.meets}
        Repeater {
            model:panel.live?.others||[]
            Dot {
                required property real modelData
                x:reach.width*modelData/100-width/2;y:track.y+4
                Behavior on x {enabled:!panel.app.calm;NumberAnimation {duration:420;easing.type:Easing.OutCubic}}
            }
        }
        Item {
            id:mark
            x:reach.width*Math.min(100,panel.needs)/100;opacity:reach.meets?1:0
            Behavior on x {enabled:!panel.app.calm;NumberAnimation {duration:240;easing.type:Easing.OutCubic}}
            Behavior on opacity {enabled:!panel.app.calm;NumberAnimation {duration:160}}
            Rectangle {x:-5;y:4;width:10;height:34;radius:5;color:Qt.alpha(panel.gold,.18)}
            Rectangle {x:-1.5;y:5;width:3;height:32;radius:1.5;color:panel.gold}
        }
        A.Label {
            y:42;height:20;visible:reach.marked;font.pixelSize:14;font.weight:Font.DemiBold;color:panel.gold
            text:reach.meets?"moves at "+Math.round(panel.needs)+"%":"Strong enough that it stays"
            x:Math.max(0,Math.min(reach.width-implicitWidth,reach.meets?mark.x-implicitWidth/2:reach.width))
        }
    }
    component Tuner:Item {
        id:tuner
        property string key
        readonly property var opt:panel.fields[key]||({})
        readonly property real shown:panel.drag[key]??opt.current??0
        height:84
        Rectangle {anchors.fill:parent;anchors.margins:-4;color:Qt.alpha(panel.tint,.10);radius:6;opacity:panel.found===tuner.key?1:0;Behavior on opacity {NumberAnimation {duration:panel.app.calm?0:260}}}
        Words {id:title;x:4;y:8;font.pixelSize:16;font.weight:Font.DemiBold;text:tuner.opt.label||""}
        Words {anchors.right:parent.right;anchors.rightMargin:4;y:8;font.pixelSize:16;font.weight:Font.DemiBold;color:Qt.tint("#ffffff",Qt.alpha(panel.tint,.6));text:tuner.opt.key?Nav.amount(tuner.opt,tuner.shown):""}
        Words {x:4;y:31;width:parent.width-8;font.pixelSize:14;color:panel.problem(tuner.key)?"#ffbe95":"#afc8dc";text:panel.problem(tuner.key)||Nav.sentence(tuner.opt.help)}
        Slider {
            id:bar
            objectName:"tune:"+tuner.key
            y:50;width:parent.width;height:32;from:tuner.opt.stops?0:tuner.opt.min??0;to:tuner.opt.stops?tuner.opt.stops.length-1:tuner.opt.max??1
            stepSize:1;snapMode:Slider.SnapAlways;enabled:!!tuner.opt.can_set&&(pressed||!panel.busy);hoverEnabled:true
            Accessible.name:tuner.opt.label||"";Accessible.description:Nav.amount(tuner.opt,tuner.shown)
            readonly property real place:tuner.opt.key?Nav.place(tuner.opt,tuner.shown):0
            onPlaceChanged:if(!pressed)value=place
            Component.onCompleted:value=place
            onMoved:{
                panel.drag={[tuner.key]:Nav.at(tuner.opt,value)}
                if(!pressed)hold.restart()
            }
            onPressedChanged:if(!pressed){hold.stop();finish()}
            // Holding an arrow key saves once, when it stops.
            Timer {id:hold;interval:380;onTriggered:bar.finish()}
            function finish(){if(panel.drag[tuner.key]!==undefined)panel.tune(tuner.opt,panel.drag[tuner.key])}
            onActiveFocusChanged:if(activeFocus)panel.reveal(tuner)
            background:Item {
                x:bar.leftPadding;y:bar.height/2-3;width:bar.availableWidth;height:6
                Rectangle {anchors.fill:parent;radius:3;color:"#14273a";border.color:"#2f4960"}
                Rectangle {
                    width:bar.handle.x-bar.leftPadding+bar.handle.width/2;height:6;radius:3
                    gradient:Gradient {orientation:Gradient.Horizontal;GradientStop {position:0;color:Qt.darker(panel.tint,2.2)} GradientStop {position:1;color:panel.tint}}
                }
            }
            handle:Rectangle {
                x:bar.leftPadding+bar.visualPosition*(bar.availableWidth-width);y:(bar.height-height)/2
                width:22;height:22;radius:11;color:bar.pressed?"#ffffff":"#f3fbff"
                border.width:bar.activeFocus||bar.hovered?4:3;border.color:bar.visualFocus?"white":panel.tint
            }
        }
    }

    Flickable {
        id:pageScroll
        width:parent.width;height:parent.height-(foot.visible?46:0)
        clip:true;boundsBehavior:Flickable.StopAtBounds
        contentWidth:width;contentHeight:pageStack.height+8
        ScrollBar.vertical:ScrollBar {}
        Item {
            id:pageStack
            width:pageScroll.width-14
            height:panel.narrow?side.y+side.height:Math.max(pageScroll.height-8,side.y+side.height)
            Item {
                id:now
                width:panel.narrow?parent.width:Math.min(540,parent.width*.32);height:panel.narrow?180:parent.height
                A.Prism {
                    anchors.fill:parent;edge:panel.tint;side:panel.side;body:"#081322";beam:true;calm:panel.app.calm;rays:panel.narrow?.6:1
                    shape:"wifi"
                    // The point, then a wave for each step of signal.
                    lamps:[0,1,2,3].map(n=>panel.linked?Math.round(Math.max(0,Math.min(1,(panel.live.signal-[-20,8,33,58][n])/20))*4)/4:0)
                    room:panel.narrow?Qt.rect(18,8,150,height-16):Qt.rect(14,words.y+words.height+8,width-28,height-words.y-words.height-30)
                    answer:[panel.live?.title,panel.live?.band].join()
                }
                Column {
                    id:words
                    x:panel.narrow?184:34;y:panel.narrow?(parent.height-height)/2:30
                    width:panel.narrow?(panel.linked?(parent.width-x-34)*.54:parent.width-x-34):parent.width-68;spacing:panel.narrow?3:6
                    A.Label {height:20;font.pixelSize:14;font.weight:Font.DemiBold;text:"Right now";color:Qt.tint("#ffffff",Qt.alpha(panel.tint,.72))}
                    Words {
                        width:parent.width;font.pixelSize:panel.narrow?25:34;font.weight:Font.DemiBold;color:"#f1fcff";wrapMode:Text.WrapAtWordBoundaryOrAnywhere;maximumLineCount:2;elide:Text.ElideRight
                        text:panel.live?.title||(panel.ended?"Your Wi-Fi can’t be read":"Reading…")
                    }
                    Words {width:parent.width;visible:panel.linked;font.pixelSize:panel.narrow?17:21;font.weight:Font.DemiBold;color:panel.tint;text:panel.linked?panel.live.band+" · "+panel.live.signal+"%":""}
                    Words {width:parent.width;visible:!!text;font.pixelSize:15;color:"#c5dcea";text:panel.live?.detail||""}
                    Item {
                        visible:panel.live?.others!==undefined;width:parent.width;height:count.height
                        Dot {id:dot;x:3;y:5;visible:!!panel.live?.others?.length}
                        Words {
                            id:count;x:dot.visible?24:0;width:parent.width-x;font.pixelSize:15;color:"#c5dcea"
                            readonly property int others:panel.live?.others?.length||0
                            text:others?others+" more access point"+(others>1?"s":"")+" for this network in range":"No other access point for this network in range"
                        }
                    }
                    Words {width:parent.width;visible:!!text;font.pixelSize:15;color:panel.live?.next?panel.gold:"#c5dcea";text:panel.live?.stays||panel.live?.next||""}
                    Item {visible:!panel.narrow&&panel.linked;width:1;height:6}
                    Loader {active:!panel.narrow&&panel.linked;visible:active;width:parent.width;sourceComponent:Reach {}}
                    Loader {active:!panel.narrow&&!!panel.live?.off;visible:active;sourceComponent:on_}
                }
                Column {
                    visible:panel.narrow&&panel.linked;x:words.x+words.width+28;width:parent.width-x-34;anchors.verticalCenter:parent.verticalCenter;spacing:4
                    Loader {active:panel.narrow&&panel.linked;width:parent.width;sourceComponent:Reach {}}
                    Loader {active:panel.narrow&&!!panel.live?.off;visible:active;sourceComponent:on_}
                }
                Component {
                    id:on_
                    GlassButton {
                        objectName:"act:roam.on";page:panel;lead:true;width:190;height:46
                        text:panel.pending("roam.on")?"One moment…":panel.fields["roam.on"]?.button||"";enabled:!panel.busy
                        onClicked:panel.act(panel.fields["roam.on"])
                    }
                }
            }
            Column {
                id:side
                x:panel.narrow?0:now.width+36;y:panel.narrow?now.height+16:18;width:parent.width-x;spacing:0
                Words {width:parent.width;font.pixelSize:panel.narrow?20:24;font.weight:Font.DemiBold;color:"#f1fcff";text:"How eagerly to switch"}
                Words {width:parent.width;topPadding:5;font.pixelSize:15;color:"#b9cfdd";text:panel.plan.about||""}
                Item {width:1;height:panel.narrow?12:18}
                Row {
                    id:tiles
                    width:parent.width;spacing:panel.narrow?9:14
                    Repeater {
                        model:panel.paces
                        AbstractButton {
                            id:tile
                            required property var modelData
                            readonly property bool chosen:panel.picked?.name===modelData.name
                            objectName:"pace:"+modelData.name
                            width:(tiles.width-(panel.paces.length-1)*tiles.spacing)/panel.paces.length;height:panel.narrow?180:196
                            hoverEnabled:true;activeFocusOnTab:true;enabled:!!panel.margin.can_set&&!panel.owed.length&&(!panel.busy||hovered)
                            Accessible.role:Accessible.RadioButton;Accessible.name:modelData.name;Accessible.checked:chosen;Accessible.description:modelData.help
                            Keys.onReturnPressed:click()
                            onHoveredChanged:if(hovered)panel.pointed=modelData;else if(panel.pointed?.name===modelData.name)panel.pointed=null
                            onActiveFocusChanged:{
                                if(activeFocus)panel.reveal(tile)
                                if(focusReason!==Qt.MouseFocusReason)panel.pointed=activeFocus?modelData:null
                            }
                            onClicked:panel.pace(modelData)
                            background:Item {
                                A.Prism {
                                    anchors.fill:parent;edge:panel.tint;side:panel.side;calm:panel.app.calm;rays:tile.chosen?panel.narrow?.35:.8:.2;beam:tile.chosen||tile.hovered
                                    body:Qt.tint("#0a1828",Qt.alpha(panel.tint,tile.down?.30:tile.chosen?.20:tile.hovered?.10:.02));answer:tile.chosen
                                }
                                Rectangle {anchors.fill:parent;anchors.margins:-3;color:"transparent";radius:7;border.color:"white";border.width:tile.activeFocus&&tile.focusReason!==Qt.MouseFocusReason?2:0}
                            }
                            contentItem:Item {
                                // Your signal, and under it the one that's strong enough to move to. The leads are to scale.
                                Item {
                                    id:lead
                                    x:panel.narrow?18:24;y:22;width:parent.width-2*x;height:36
                                    readonly property real mine:width*.5
                                    readonly property real more:width*tile.modelData.margin/63
                                    Rectangle {
                                        width:lead.mine;height:14;radius:7;opacity:tile.chosen?1:.55
                                        gradient:Gradient {orientation:Gradient.Horizontal;GradientStop {position:0;color:Qt.darker(panel.tint,2.6)} GradientStop {position:1;color:panel.tint}}
                                    }
                                    Rectangle {y:22;width:lead.mine+lead.more;height:14;radius:7;color:Qt.alpha(panel.side,tile.chosen?.26:.15)}
                                    Rectangle {
                                        x:lead.mine;y:22;width:lead.more;height:14;topRightRadius:7;bottomRightRadius:7;opacity:tile.chosen?1:.55
                                        gradient:Gradient {orientation:Gradient.Horizontal;GradientStop {position:0;color:Qt.darker(panel.side,1.7)} GradientStop {position:1;color:panel.side}}
                                    }
                                    Rectangle {x:lead.mine;y:-3;width:1;height:42;color:Qt.alpha("white",tile.chosen?.6:.28)}
                                }
                                Column {
                                    x:lead.x;y:74;width:parent.width-2*x;spacing:3
                                    Words {width:parent.width;font.pixelSize:panel.narrow?18:20;font.weight:Font.DemiBold;color:tile.chosen?"#ffffff":"#dbe9f3";text:tile.modelData.name}
                                    Words {width:parent.width;font.pixelSize:14;font.weight:Font.DemiBold;color:tile.chosen?panel.tint:"#9fb9cb";text:tile.modelData.margin+" points · "+Nav.amount({unit:"s"},tile.modelData.cooldown)}
                                    Words {width:parent.width;topPadding:3;font.pixelSize:panel.narrow?13:14;color:"#a8c1d3";text:tile.modelData.help}
                                }
                            }
                        }
                    }
                }
                Words {
                    width:parent.width;topPadding:visible?10:0;font.pixelSize:14;color:"#ffbe95";visible:!panel.opened.fine&&!!text
                    text:panel.problem("roam.margin")||panel.problem("roam.cooldown")||panel.problem("roam.on")
                }
                Item {width:1;height:panel.narrow?6:12}
                SettingRows {id:rows;panel:panel;width:parent.width;previous:({"roam.bands":panel.lastBand})}
                Item {
                    width:parent.width;height:50
                    A.Chip {
                        id:fine;x:-8;y:10;quiet:true;height:36;size:15;accent:panel.tint
                        text:"Fine tune"+(panel.opened.fine?"   ⌄":"   ›");Accessible.description:numbers.text
                        onClicked:panel.opened=Object.assign({},panel.opened,{fine:!panel.opened.fine})
                        onActiveFocusChanged:if(activeFocus)panel.reveal(this)
                    }
                    A.Label {
                        id:numbers;visible:!panel.opened.fine;x:fine.width+4;y:10;height:36;width:parent.width-x-4;horizontalAlignment:Text.AlignRight;font.pixelSize:14;color:"#a8c1d3"
                        text:margin.current===undefined?"":Nav.amount(margin,margin.current)+" stronger · "+Nav.amount(wait,wait.current)+" between tries"
                    }
                }
                Tuner {id:leads;visible:!!panel.opened.fine;width:parent.width;key:"roam.margin"}
                Tuner {id:waits;visible:!!panel.opened.fine;width:parent.width;key:"roam.cooldown"}
            }
        }
    }
    PageFoot {id:foot;panel:panel;y:parent.height-38;width:pageScroll.width-14}
}
