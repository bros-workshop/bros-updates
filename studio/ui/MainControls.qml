import QtQuick
import QtQuick.Controls
import "adaptive" as A

Item {
    id:panel
    required property var editorView
    readonly property var app:editorView.app
    readonly property var page:editorView.page
    readonly property var fields:{
        app.revision
        const result={}
        // refreshFacts updates the option objects in place. Give the delegates
        // a new identity so bindings to nested fields see the readback.
        for(const o of app.options(page))result[o.key]=Object.assign({},o)
        return result
    }
    readonly property bool narrow:width<830
    readonly property bool privacy:page.id==="privacy"
    readonly property bool updates:page.id==="updates"
    readonly property bool notices:page.id==="notices"
    readonly property bool overview:privacy||updates
    // System alerts on half a screen: its picture on top, the settings under it two by two.
    readonly property bool paired:notices&&!narrow&&width<1240
    readonly property bool dense:paired?height<720:scroll.height<475
    readonly property bool briefRows:privacy&&scroll.height<page.main_controls.length*78
    readonly property string privacyNote:{
        if(!privacy)return ""
        const options=page.main_controls.map(k=>fields[k])
        return options.find(o=>!known(o)&&o.notice)?.notice||
            options.find(o=>known(o)&&!["off","none"].includes(o.current)&&o.notice)?.notice||""
    }
    readonly property bool needsSource:updates&&!page.facts_pending&&!page.fact_error
        &&fields["update.channel"]?.current==="stable"&&fields["update.source"]?.current===""
    readonly property bool busy:overview ? installing||starting||editorView.host.writing||!!page.facts_pending||!!page.fact_error : editorView.blocked
    readonly property var check:fields["update.result"]||({})
    readonly property var job:check.job||({})
    readonly property bool installing:updates&&["starting","running"].includes(job.state)
    readonly property var finish:check.finish||({})
    readonly property bool restart:updates&&!installing&&!!finish.button
    // The notes lead while an update is offered, going in, or waiting for its restart.
    // The notes of the version on this PC open any time, on the whole page. Its Back returns to the settings.
    readonly property bool opened:updates&&editorView.opt.key==="notes"&&!!check.own_notes?.length&&!installing&&!starting&&!restart
    readonly property var leaflet:(opened?check.own_notes:check.notes)||[]
    readonly property bool reading:updates&&!!leaflet.length
    onOpenedChanged:arrival.restart()
    Timer {
        id:arrival;interval:0;running:true
        onTriggered:{
            if(!panel.opened)return
            if(!panel.editorView.host.overviewKey)panel.editorView.host.overviewKey=panel.page.main_controls[0]
            words.item.start()
        }
    }
    readonly property bool secondaryCheck:updates&&(!!check.offer||restart||installing)
    readonly property bool checking:updates&&!!app.pending[app.rowId(page,{key:"check"})]
    readonly property string checkLabel:checking?"Checking…":fields.check?.label||"Check now"
    property bool starting:false
    property string requesting:""
    property string startError:""
    readonly property bool metered:!!requesting&&requesting===check.offer&&job.state==="metered"
    property bool hideCanceled:false
    Timer {
        interval:6500
        running:panel.job.state==="canceled"&&!panel.hideCanceled
        onTriggered:panel.hideCanceled=true
    }
    function checkNow(){
        if(busy||!fields.check)return
        attempted="check"
        requesting=startError=""
        app.write("action",undefined,false,false,page,fields.check)
    }
    function install(){
        if(busy||!check.offer)return
        const args=["update-install",check.offer]
        if(metered)args.push("--confirmed")
        hideCanceled=false
        requesting=check.offer
        starting=true
        startError=""
        app.run(args,reply=>{
            if(!reply.ok)startError=reply.error||"The updater couldn’t start. Try again."
            app.refreshFacts(page,app.generation,()=>{starting=false})
        })
    }
    Timer {
        interval:1500
        running:panel.visible&&panel.installing&&!panel.starting&&!panel.app.waitingFactsRequest
        onTriggered:{
            const app=panel.app
            app.waitingFactsRequest=true
            app.refreshFacts(panel.page,app.generation,()=>{app.waitingFactsRequest=false})
        }
    }
    function known(o) {
        return !!o && !page.facts_pending && !page.fact_error && !!o.can_set
            && !!o.choices?.some(c=>c.value===o.current)
    }
    readonly property var actions:page.main_actions?app.options(page).filter(o=>o.type==="action"):[]
    property var inspected:null
    property string showing:""
    property string attempted:""
    readonly property var featured:fields[showing]||fields[page.main_controls?.[0]]||({})
    property var draft:({})
    property var order:[]
    function value(key){
        const o=fields[key]
        if(overview)return known(o)?o.current:undefined
        return draft[key]??o?.current??o?.default
    }
    function adjust(key,v){draft=Object.assign({},draft,{[key]:v})}
    function save(o,v){
        if(busy||!o.can_set)return
        if(v===o.current){draft={};return}
        attempted=o.key
        if(!overview)adjust(o.key,v)
        order=order.filter(k=>k!==o.key).concat(o.key)
        app.write("set",v,false,false,page,o)
    }
    readonly property string last:{
        const keys=page.main_controls||[]
        return keys.concat(order).reverse().find(k=>keys.includes(k)&&app.history[app.rowId(page,{key:k})])||""
    }
    function undo(){
        if(busy||!last||(overview&&!known(fields[last])))return
        const o=fields[last], prior=app.history[app.rowId(page,o)]
        attempted=o.key
        app.write(app.undoUsesReset(o,prior)?"unset":"set",prior.value,true,false,page,o)
    }
    Connections {
        target:panel.app
        function onGenerationChanged(){panel.draft={}}
        function onErrorsChanged(){
            if(panel.order.some(k=>panel.app.errors[panel.app.rowId(panel.page,{key:k})])){
                panel.draft={}
            }
        }
    }
    function reveal(item){
        const y=item.mapToItem(stack,0,0).y+stack.y
        if(y<scroll.contentY)scroll.contentY=y
        else if(y+item.height>scroll.contentY+scroll.height)scroll.contentY=y+item.height-scroll.height
    }
    Item {
        id:stage
        readonly property real rail:Math.min(stack.height+18,parent.height*.45)
        // System alerts takes the shape of the screen in it.
        readonly property real fitted:sample.item?.fitted??parent.height
        y:panel.narrow&&panel.reading&&!panel.opened?rail:0
        width:panel.narrow||panel.paired||panel.opened?parent.width:Math.floor(panel.reading?Math.max(parent.width*.68,parent.width-460):parent.width*(panel.notices?.66:.49))
        height:panel.narrow&&!panel.opened?panel.reading?parent.height-rail:Math.min(165,parent.height*.35):
            panel.paired?Math.min(fitted,parent.height-stack.height-62):Math.min(parent.height,fitted)
        A.Prism {
            anchors.fill:parent;edge:"#63f6f5";body:"#081322";beam:true;calm:panel.app.calm
            rays:panel.updates?.2:1
            room:panel.privacy&&words.item?Qt.rect(14,words.item.contentHeight,width-28,height-words.item.contentHeight-14):Qt.rect(0,0,0,0)
            answer:[panel.page.id,panel.job.message,panel.value(panel.attempted)].join()
        }
        Loader {
            anchors.fill:parent;anchors.margins:8
            active:panel.page.id==="bruddy"
            sourceComponent:LittleBroPreview {controls:panel}
        }
        Loader {
            id:words
            anchors.fill:parent;anchors.margins:panel.reading?10:0;active:panel.overview
            sourceComponent:panel.opened?archive:panel.reading?notes:state
            Component {id:archive;ReleaseHistory {controls:panel}}
            Component {id:state;SystemState {controls:panel}}
            Component {id:notes;UpdateNotes {controls:panel}}
        }
        Loader {
            id:sample
            anchors.fill:parent;active:panel.notices
            sourceComponent:NoticeSample {controls:panel}
        }
        Column {
            visible:panel.page.id!=="bruddy"&&!panel.overview&&!panel.notices;anchors.centerIn:parent
            width:parent.width-48;spacing:panel.narrow?5:14
            Image {
                visible:!panel.narrow&&!!source.toString()
                width:parent.width;height:Math.min(width*9/16,stage.height*.58)
                fillMode:Image.PreserveAspectFit
                source:panel.app.localUrl(panel.featured.preview?.image)
                opacity:panel.featured.type==="toggle"&&panel.value(panel.featured.key)===false?0.28:1
            }
            A.Label {
                width:parent.width;height:30;font.pixelSize:21;font.weight:Font.DemiBold
                text:panel.showing?panel.featured.label:"Your preferences"
            }
            A.Label {
                visible:!!panel.showing;width:parent.width;height:implicitHeight
                fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;color:"#b8d4e4";text:panel.featured.help||""
            }
            Repeater {
                model:panel.showing?[]:panel.page.main_controls
                Row {
                    required property string modelData
                    readonly property var opt:panel.fields[modelData]||({})
                    readonly property var current:panel.value(modelData)
                    readonly property bool on:current===true||current==="on"
                    height:26;width:parent.width;spacing:10
                    Rectangle {
                        width:9;height:9;y:9;radius:5;color:parent.on?"#70f0d9":"#7287a2"
                    }
                    A.Label {
                        width:parent.width-19;height:parent.height
                        text:parent.opt.summary?.[parent.on?"on":"off"]||
                             (parent.opt.label+"    "+(parent.opt.choices?.find(c=>c.value===parent.current)?.label??parent.current))
                    }
                }
            }
        }
    }
    Flickable {
        id:scroll
        visible:!panel.opened
        x:panel.narrow||panel.paired?0:stage.width+20;y:panel.narrow&&!panel.reading?stage.height+8:panel.paired?stage.height+16:0
        width:parent.width-x;height:panel.narrow&&panel.reading?stage.rail-10:parent.height-y-46
        clip:true;boundsBehavior:Flickable.StopAtBounds
        contentWidth:width;contentHeight:stack.height
        ScrollBar.vertical:ScrollBar {}
        Grid {
            id:stack;width:scroll.width-14
            columns:panel.paired?2:1;columnSpacing:28
            readonly property real cell:(width-columnSpacing*(columns-1))/columns
            rowSpacing:panel.paired?12:panel.privacy?Math.max(3,Math.min(22,Math.floor(scroll.height/panel.page.main_controls.length)-72))
                :panel.updates||panel.notices?(panel.dense?9:panel.notices&&scroll.height<680?10:22):7
            y:panel.reading?panel.narrow?4:34:panel.overview&&!panel.narrow?Math.min(44,Math.max(0,(scroll.height-height)/2)):
                panel.privacy?Math.max(0,(scroll.height-height)/2):0
            Column {
                width:stack.width;spacing:4
                visible:panel.reading&&(!panel.narrow||!message.text)
                A.Label {
                    width:parent.width;height:implicitHeight
                    font.pixelSize:22;font.weight:Font.DemiBold;color:"#f1fcff"
                    text:panel.check.played?"Preview":panel.restart||panel.job.state==="done"?"Update installed":
                        panel.installing?"Installing BrOS":"Update available"
                }
                A.Label {
                    width:parent.width;height:implicitHeight;font.pixelSize:14;color:"#92e6ed"
                    text:panel.fields["update.version"]?.current&&!panel.check.played?"You’re on "+panel.fields["update.version"].current:""
                    visible:!!text
                }
            }
            Column {
                width:stack.width;spacing:12
                visible:panel.updates&&!!message.text
                A.Label {
                    id:message
                    width:parent.width;height:implicitHeight
                    font.pixelSize:17;font.weight:Font.DemiBold;fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap
                    color:panel.startError||panel.job.state==="failed"?"#ffbe95":"#adfff3"
                    text:panel.startError||((panel.job.state==="metered"&&!panel.metered)||
                        (panel.job.state==="canceled"&&panel.hideCanceled)||panel.job.state==="done"?"":panel.job.message||"")
                }
                ProgressBar {
                    visible:panel.installing;width:parent.width;height:panel.reading?4:6;padding:0
                    indeterminate:true;Accessible.name:message.text
                    background:Rectangle {radius:3;color:"#213c54"}
                    contentItem:Rectangle {
                        id:beam
                        readonly property var colors:panel.app.palette.rainbow||[]
                        radius:3
                        gradient:Gradient {
                            orientation:Gradient.Horizontal
                            GradientStop {position:0;color:beam.colors[0]||"#eb78ff"}
                            GradientStop {position:0.25;color:beam.colors[1]||"#79a9ff"}
                            GradientStop {position:0.5;color:beam.colors[2]||"#75ffed"}
                            GradientStop {position:0.75;color:beam.colors[3]||"#ffe679"}
                            GradientStop {position:1;color:beam.colors[4]||"#ff7c87"}
                        }
                        SequentialAnimation on opacity {
                            running:panel.visible&&panel.installing&&!panel.app.calm
                            loops:Animation.Infinite
                            NumberAnimation {from:1;to:0.48;duration:1100;easing.type:Easing.InOutSine}
                            NumberAnimation {from:0.48;to:1;duration:1100;easing.type:Easing.InOutSine}
                        }
                    }
                }
            }
            A.Label {
                readonly property int minutes:Math.floor((panel.job.seconds||0)/60)
                visible:panel.reading&&panel.installing;width:stack.width;height:implicitHeight
                font.pixelSize:14;color:"#afc8dc"
                text:minutes<1?"Less than a minute so far":minutes===1?"1 minute so far":minutes+" minutes so far"
            }
            Row {
                visible:panel.updates&&!panel.installing
                width:stack.width;spacing:12
                A.Chip {
                    id:cancel
                    visible:panel.metered;width:Math.round(parent.width*.28);height:48
                    text:"Cancel";size:15;enabled:!panel.starting;onClicked:panel.requesting=""
                }
                A.Chip {
                    id:primaryAction
                    width:parent.width-(cancel.visible?cancel.width+parent.spacing:0);height:48;size:16
                    background:Rectangle {
                        color:"transparent";border.width:primaryAction.visualFocus?2:0;border.color:"white"
                        A.Prism {
                            anchors.fill:parent;anchors.margins:parent.border.width;beam:true
                            body:primaryAction.down?"#235669":primaryAction.hovered?"#16495a":"#0c303e"
                        }
                    }
                    contentItem:A.Label {
                        text:primaryAction.text;color:"#adfff3";font.pixelSize:16;font.weight:Font.Bold
                        horizontalAlignment:Text.AlignHCenter
                    }
                    enabled:!panel.busy&&!!panel.fields.check
                    text:panel.metered?"Download and install":panel.restart?panel.finish.button:panel.needsSource?"Choose an update source":
                        panel.starting?"Starting…":panel.startError||panel.job.state==="failed"&&!panel.job.undo?"Try again":
                        panel.check.offer?"Install "+panel.check.tag:panel.checkLabel
                    onClicked:{
                        if(panel.restart&&!panel.check.played){panel.editorView.host.launch(panel.finish.run);return}
                        if(panel.needsSource){panel.editorView.host.select("update.source");return}
                        if(panel.check.offer)panel.install()
                        else panel.checkNow()
                    }
                }
            }
            A.Label {
                visible:panel.updates&&!!text;width:stack.width;height:implicitHeight
                font.pixelSize:14;fontSizeMode:Text.FixedSize;color:"#afc8dc";wrapMode:Text.Wrap
                text:panel.installing||panel.starting||panel.metered?"":panel.check.forecast||""
            }
            Repeater {
                // Settings wait while there is an update to read about and watch.
                model:panel.reading&&(panel.installing||panel.restart||panel.narrow)?0:panel.page.main_controls?.length||0
                Column {
                    id:field
                    opacity:panel.installing?0.48:1
                    required property int index
                    readonly property string key:panel.page.main_controls[index]
                    readonly property var opt:panel.fields[key]||({})
                    readonly property var current:panel.value(key)
                    readonly property bool numeric:opt.type==="slider"||opt.type==="number"
                    readonly property bool binary:opt.type==="toggle"||opt.choices?.length===2
                        &&opt.choices.some(c=>c.value==="off")&&opt.choices.some(c=>c.value==="on")
                    readonly property bool inlineHelp:panel.briefRows&&panel.narrow
                    readonly property string explanation:{
                        if(!panel.briefRows)return opt.brief||opt.help||""
                        const choice=opt.choices?.find(c=>c.value==="on")
                        return choice?.help||opt.help||""
                    }
                    readonly property bool missing:panel.overview&&!panel.known(opt)
                    readonly property bool tiles:opt.layout==="tiles"&&!binary
                    width:stack.cell
                    A.Label {
                        visible:panel.page.id==="bruddy"&&field.key==="talk"
                        width:parent.width;height:30;text:"Speech"
                        color:"#91d8e4";font.pixelSize:17;font.weight:Font.DemiBold
                    }
                    Row {
                        width:parent.width
                        height:field.inlineHelp?Math.max(32,aside.implicitHeight):field.binary?(panel.privacy&&panel.dense?28:36):25
                        A.Label {
                            width:field.inlineHelp?(field.binary?134:205):parent.width-100;height:parent.height
                            font.pixelSize:field.inlineHelp?14:16;font.weight:Font.DemiBold
                            text:field.opt.short_label||field.opt.label||""
                        }
                        A.Label {
                            id:aside;visible:field.inlineHelp
                            width:parent.width-(field.binary?242:field.missing?305:205)
                            height:implicitHeight;anchors.verticalCenter:parent.verticalCenter
                            wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize
                            font.pixelSize:13;color:"#b4cbdf";text:field.inlineHelp?field.explanation:""
                        }
                        Switch {
                            id:power;visible:field.binary&&!field.missing;width:100;height:parent.height;padding:0
                            HoverHandler {cursorShape:Qt.PointingHandCursor}
                            enabled:!!field.opt.can_set&&(!panel.updates||!panel.busy)
                            Accessible.description:field.opt.help||""
                            checked:field.current==="on"||field.current===true
                            text:checked?"On":"Off"
                            indicator:Rectangle {
                                width:48;height:25;radius:13
                                x:power.width-width;y:(power.height-height)/2
                                color:power.checked?"#166266":"#21334b"
                                border.width:power.visualFocus?2:1
                                border.color:power.visualFocus?"white":power.checked?"#64ebd9":"#627797"
                                Rectangle {
                                    width:17;height:17;radius:9;y:4
                                    x:power.visualPosition*(parent.width-width-8)+4
                                    color:power.checked?"#80fff0":"#b1c7da"
                                }
                            }
                            contentItem:A.Label {
                                text:power.text;rightPadding:58
                                horizontalAlignment:Text.AlignRight
                                font.pixelSize:14;color:power.checked?"#77f2e2":"#bbcede"
                            }
                            Accessible.name:field.opt.label||""
                            onActiveFocusChanged:if(activeFocus)panel.reveal(this)
                            onClicked:{
                                const requested=checked
                                if(panel.busy||panel.overview)
                                    checked=Qt.binding(()=>field.current==="on"||field.current===true)
                                if(!panel.busy)panel.save(field.opt,field.opt.type==="toggle"?requested:requested?"on":"off")
                            }
                        }
                        A.Label {
                            visible:field.missing;width:100;height:parent.height;color:"#ffd091"
                            horizontalAlignment:Text.AlignRight
                            text:panel.page.facts_pending?"Reading…":"Unavailable"
                        }
                        A.Label {
                            visible:field.numeric;width:100;height:parent.height;color:"#77f2e2"
                            horizontalAlignment:Text.AlignRight
                            text:field.numeric?field.current+(field.opt.unit==="%"?"%":field.opt.unit?" "+field.opt.unit:""):""
                        }
                    }
                    A.Label {
                        visible:!field.inlineHelp&&!!field.opt.help&&(!!panel.page.main_actions||panel.overview||
                            panel.page.id==="bruddy"&&field.key==="bubble_style"||
                            panel.notices&&(!panel.dense||field.numeric))
                        width:parent.width-4;height:implicitHeight+(panel.privacy?(field.binary?1:5):10)
                        font.pixelSize:14;fontSizeMode:Text.FixedSize;color:"#afc8dc";wrapMode:Text.Wrap
                        text:field.explanation
                    }
                    Slider {
                        id:slider
                        onActiveFocusChanged:{
                            if(activeFocus)panel.reveal(this)
                            if(panel.notices)panel.showing=activeFocus?field.key:""
                        }
                        visible:field.numeric;width:parent.width;height:32
                        from:field.opt.min??0;to:field.opt.max??100;stepSize:field.opt.step||1
                        leftPadding:10;rightPadding:10
                        background:Item {
                            x:slider.leftPadding;y:(slider.height-height)/2
                            width:slider.availableWidth;height:6
                            Rectangle {anchors.fill:parent;radius:3;color:"#2b405e"}
                            Rectangle {
                                height:parent.height;width:slider.visualPosition*parent.width;radius:3
                                gradient:Gradient {
                                    orientation:Gradient.Horizontal
                                    GradientStop {position:0;color:"#80dcfd"}
                                    GradientStop {position:1;color:"#66f1d6"}
                                }
                            }
                        }
                        handle:Rectangle {
                            width:19;height:19;radius:10
                            x:slider.leftPadding+slider.visualPosition*(slider.availableWidth-width)
                            y:(slider.height-height)/2
                            color:slider.pressed?"#7fffe7":"#0e2238"
                            border.width:3;border.color:slider.visualFocus?"white":"#63f6e8"
                        }
                        snapMode:Slider.SnapAlways;value:field.numeric?Number(field.current):0
                        Accessible.name:field.opt.label||""
                        onMoved:{
                            if(panel.busy)value=Number(field.current)
                            else panel.adjust(field.key,Number(value.toPrecision(9)))
                        }
                        onPressedChanged:if(!pressed&&field.key in panel.draft)panel.save(field.opt,panel.draft[field.key])
                    }
                    Row {
                        visible:panel.notices&&field.numeric
                        width:parent.width;height:16
                        A.Label {width:parent.width/2;text:slider.from+"%";font.pixelSize:12;color:"#afc8dc"}
                        A.Label {
                            width:parent.width/2;text:slider.to+"%";font.pixelSize:12;color:"#afc8dc"
                            horizontalAlignment:Text.AlignRight
                        }
                    }
                    Grid {
                        width:parent.width;spacing:6
                        visible:!field.missing
                        columns:field.key==="bubble_style"?2:field.tiles?5:Math.max(1,field.opt.choices?.length||1)
                        Repeater {
                            model:field.binary?0:field.opt.choices?.length||0
                            A.Chip {
                                required property int index
                                readonly property var choice:field.opt.choices[index]
                                width:(parent.width-parent.spacing*(parent.columns-1))/parent.columns
                                height:field.tiles?Math.max(62,Math.min(84,scroll.height*.135)):34
                                Accessible.name:field.opt.label+" "+choice.label
                                text:choice.label;size:13;hint:choice.help||(panel.notices?field.opt.help:"")
                                picked:choice.value===field.current
                                onActiveFocusChanged:if(activeFocus)panel.reveal(this)
                                onClicked:panel.save(field.opt,choice.value)
                                readonly property bool inspecting:hovered||activeFocus
                                onInspectingChanged:{
                                    if(!panel.notices&&!(panel.page.id==="bruddy"&&["talk","bubble_style"].includes(field.key)))return
                                    if(inspecting)panel.inspected={key:field.key,value:choice.value}
                                    else if(panel.inspected?.key===field.key&&panel.inspected.value===choice.value)panel.inspected=null
                                }
                                contentItem:Column {
                                    Image {
                                        visible:field.tiles;width:parent.width;height:parent.height-16
                                        fillMode:Image.PreserveAspectFit
                                        source:panel.app.localUrl(choice.preview?.image)
                                    }
                                    A.Label {
                                        width:parent.width;height:field.tiles?16:parent.height
                                        text:choice.label;horizontalAlignment:Text.AlignHCenter
                                        font.pixelSize:13;font.weight:Font.DemiBold
                                        color:field.current===choice.value?"#72fff0":"#e3ebfa"
                                    }
                                }
                            }
                        }
                    }
                }
            }
            A.Label {
                visible:panel.privacy&&!!text
                width:stack.width;height:implicitHeight
                wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize;font.pixelSize:13;color:"#b4cbdf"
                text:panel.privacyNote
            }
            Repeater {
                model:panel.updates&&!panel.reading?(panel.needsSource?["update.channel"]:["update.channel","update.source"]):[]
                A.Chip {
                    id:link
                    required property string modelData
                    readonly property var option:panel.fields[modelData]||({})
                    width:stack.width;height:46
                    text:option.label||""
                    enabled:!panel.busy
                    onClicked:panel.editorView.host.select(modelData)
                    onActiveFocusChanged:if(activeFocus)panel.reveal(this)
                    contentItem:Row {
                        spacing:8
                        A.Label {width:135;height:parent.height;text:link.option.label||"";font.weight:Font.DemiBold}
                        A.Label {
                            width:parent.width-175;height:parent.height;horizontalAlignment:Text.AlignRight
                            color:"#b4cbdf";text:panel.page.facts_pending?"Reading…":panel.page.fact_error?"Unavailable":
                                link.option.choices?.find(c=>c.value===link.option.current)?.label||link.option.current||
                                (link.modelData==="update.source"?"Choose a source":"Unavailable")
                        }
                        A.Label {width:16;height:parent.height;text:"›";color:"#78ece1";font.pixelSize:24}
                    }
                }
            }
            Row {
                visible:panel.reading&&!panel.installing&&!panel.restart&&!panel.narrow&&!!panel.check.checked_at
                width:stack.width;spacing:8
                A.Label {
                    width:parent.width-again.width-8;height:again.height;font.pixelSize:14;color:"#afc8dc"
                    text:"Checked "+Qt.formatDateTime(new Date((panel.check.checked_at||0)*1000),"MMM d, h:mm AP")
                }
                A.Chip {id:again;width:112;text:panel.checkLabel;enabled:!panel.busy;onClicked:panel.checkNow()}
            }
            A.Label {
                visible:panel.actions.length>0;width:parent.width;height:38
                font.pixelSize:16;font.weight:Font.DemiBold;text:"Tools"
            }
            Repeater {
                model:panel.actions.length
                A.Chip {
                    id:tool
                    required property int index
                    readonly property var option:panel.actions[index]||({})
                    width:stack.width;height:58
                    text:option.label||"";Accessible.description:option.help||""
                    readonly property bool inspecting:hovered||activeFocus
                    onInspectingChanged:{
                        if(inspecting)panel.showing=option.key
                        else if(panel.showing===option.key)panel.showing=""
                    }
                    onActiveFocusChanged:if(activeFocus)panel.reveal(this)
                    onClicked:{
                        if(panel.busy)return
                        panel.attempted=option.key
                        panel.app.write("action",undefined,false,false,panel.page,option)
                    }
                    contentItem:Row {
                        spacing:12
                        Image {
                            width:78;height:parent.height;fillMode:Image.PreserveAspectFit
                            source:panel.app.localUrl(tool.option.preview?.image)
                        }
                        A.Label {
                            width:parent.width-134;height:parent.height
                            text:tool.text;font.weight:Font.DemiBold
                        }
                        A.Label {width:24;height:parent.height;text:"›";color:"#78ece1";font.pixelSize:24}
                    }
                }
            }
        }
    }
    Row {
        visible:!panel.opened
        x:scroll.x;y:parent.height-38;width:scroll.width;spacing:8
        A.Label {
            width:parent.width-revert.width-14;height:34;font.pixelSize:13;color:"#a7ccdb"
            wrapMode:Text.Wrap;maximumLineCount:2
            text:panel.page.fact_error||panel.app.errors[panel.app.rowId(panel.page,{key:panel.attempted})]||
                (panel.busy&&!panel.updates?"Updating…":panel.overview||panel.notices?"":"Changes apply immediately")
        }
        A.Chip {
            id:revert
            visible:!!panel.last||!(panel.overview||panel.notices)
            width:panel.notices?222:panel.overview?182:154
            size:panel.page.main_actions||panel.notices||panel.updates?12:13
            enabled:!!panel.last&&!panel.busy&&(!panel.overview||panel.known(panel.fields[panel.last]))
            text:panel.last?"Undo "+(panel.fields[panel.last]?.short_label||panel.fields[panel.last]?.label):"Undo"
            onClicked:panel.undo()
        }
    }
}
