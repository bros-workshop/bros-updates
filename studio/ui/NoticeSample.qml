import QtQuick
import QtQuick.Window
import Quickshell.Io
import "adaptive" as A

// Your screen as notices land on it. The cards come from the desktop's own renderer (notices/bin/cards.py) and keep the
// receiver's places and times (core/lib/notices); the original style is a film of the desktop's own notice.
Item {
    id:sample
    required property var controls
    readonly property var app:controls.app
    readonly property bool compact:controls.narrow
    function choice(key){
        const value=controls.inspected?.key===key?controls.inspected.value:controls.value(key)
        return controls.fields[key]?.choices?.find(c=>c.value===value)
    }
    readonly property var seconds:controls.fields["notices.duration"]?.base_seconds
    function holdTime(level){return Number((seconds[level]*percent/100).toFixed(1))+" s"}
    readonly property real percent:Number(controls.value("notices.duration"))||100
    readonly property var style:choice("notices.enabled")
    readonly property bool original:style?.value===false
    readonly property var corner:choice("notices.position")
    readonly property var click:choice("notifications.click")
    readonly property bool timing:!original&&(controls.showing==="notices.duration"||controls.draft["notices.duration"]!==undefined)
    readonly property bool clicking:!original&&controls.inspected?.key==="notifications.click"
    readonly property var swipe:choice("notifications.swipe")
    readonly property bool swiping:!original&&controls.inspected?.key==="notifications.swipe"

    property var drawn:({cards:[],gap:0})
    // The cards on screen, oldest first. A split has room for one.
    property var up:[]
    readonly property int first:compact?1:0
    readonly property bool ready:drawn.cards.length>0
    readonly property bool moving:visible&&Window.active&&!app.calm&&!still.over
    readonly property string round:[ready,moving,percent,compact,original,clicking,clicking&&click?.value,swiping,swiping&&swipe?.value].join()
    onRoundChanged:{late=false;begin()}
    function lasts(card){return drawn.cards[card].seconds*10*percent}
    function begin(){
        beat.stop();press.stop();pull.stop();details.shown=false;hand.shown=false;hand.pulled=0
        const both=drawn.cards.map((c,i)=>i).slice(first)
        up=both
        if(!moving||!ready||original)return
        if(clicking)press.start()
        else if(swiping)pull.start()
        else after(first,lasts(first))
    }
    function after(step,wait){beat.step=step;beat.interval=Math.max(1,wait);beat.start()}
    Timer {
        id:beat
        property int step
        onTriggered:{
            // each card leaves when its time is up, then both arrive again
            if(step===0){sample.up=[1];sample.after(1,sample.lasts(1)-sample.lasts(0)+(sample.late?900:0))}
            else if(step===1){sample.up=[];sample.after(2,1400)}
            else if(step===2){sample.up=[sample.first];sample.late=true;sample.after(sample.first?1:3,sample.first?sample.lasts(1):900)}
            else {sample.up=[0,1];sample.after(0,sample.lasts(0)-900)}
        }
    }
    // The first round starts with both cards; from then on the second comes a moment after the first.
    property bool late:false
    // Nobody has pointed at anything for a minute: the cards stay as they are.
    Timer {
        id:still;interval:60000;running:sample.visible&&sample.Window.active
        property bool over:false
        function wake(){over=false;restart()}
        onTriggered:over=true
    }
    Connections {
        target:sample.controls
        function onInspectedChanged(){still.wake()}
        function onShowingChanged(){still.wake()}
        function onDraftChanged(){still.wake()}
    }
    Process {
        command:["python3","-I","-B",sample.app.rootPath+"/notices/bin/cards.py"]
        running:true
        stdout:StdioCollector {onStreamFinished:{try{sample.drawn=JSON.parse(text)}catch(e){}}}
    }

    // The height at which the whole screen fits, with the words under it.
    readonly property real fitted:(width-24)*desk.height/Math.max(1,desk.width)+102
    Column {
        anchors.centerIn:parent;width:parent.width-24;spacing:sample.compact?4:8
        Item {
            id:frame
            width:parent.width;height:Math.min(width*desk.height/Math.max(1,desk.width),sample.height-(sample.compact?38:102))
            clip:true
            readonly property string at:sample.original?"top-right":sample.corner?.value||"top-right"
            readonly property bool atRight:at.endsWith("right")
            readonly property bool atBottom:at.startsWith("bottom")
            // The whole screen while a corner or a click is on show, else close enough to read.
            readonly property bool whole:!sample.compact&&(sample.controls.inspected?.key==="notices.position"||sample.clicking)
            Item {
                id:desk
                width:sample.Screen.width||1280;height:sample.Screen.height||720
                readonly property real fit:frame.width/width
                readonly property real close:Math.max(fit,Math.min(1,frame.width*.74/514,frame.height*.92/Math.max(1,stack.height+30)))
                transformOrigin:Item.TopLeft
                scale:frame.whole?fit:close
                x:frame.atRight?frame.width-width*scale:0
                y:frame.atBottom?frame.height-height*scale:0
                Behavior on scale {Glide {}}
                Behavior on x {Glide {}}
                Behavior on y {Glide {}}
                Image {
                    anchors.fill:parent
                    asynchronous:true;sourceSize.width:1600;fillMode:Image.PreserveAspectCrop
                    source:sample.app.localUrl(sample.app.ridingDeck?.wallpaper)
                }
                Image {
                    id:details
                    // The notice log, as it opens: a window like any other, under the cards.
                    property bool shown:false
                    anchors.fill:parent;anchors.margins:10
                    mipmap:true;fillMode:Image.PreserveAspectFit
                    verticalAlignment:Image.AlignBottom
                    source:sample.app.localUrl(sample.app.rootPath+"/notices/customize/previews/log.png")
                    opacity:shown?1:0;scale:shown?1:.7
                    Behavior on opacity {Appear {}}
                    Behavior on scale {Appear {}}
                }
                Column {
                    id:stack
                    // the receiver's margin
                    x:frame.atRight?parent.width-width-22:22
                    y:frame.atBottom?parent.height-height-22:22
                    spacing:-sample.drawn.gap
                    opacity:sample.up.length&&!sample.original?1:0
                    Behavior on opacity {enabled:!sample.app.calm;Appear {}}
                    // what is leaving stays drawn until it has faded
                    property var last:[]
                    readonly property var now:sample.up.length?sample.up:last
                    Connections {target:sample;function onUpChanged(){if(sample.up.length)stack.last=sample.up}}
                    Repeater {
                        model:frame.atBottom?stack.now.slice().reverse():stack.now
                        Image {
                            id:card
                            required property int modelData
                            readonly property var what:sample.drawn.cards[modelData]
                            width:what?.width||0;height:what?.height||0
                            source:what?.image||"";mipmap:true
                            readonly property real gone:modelData===1&&sample.swipe?.value===true?hand.pulled:0
                            x:gone*(width+30);opacity:1-gone*.8
                            Image {
                                id:edge
                                anchors.fill:parent;source:card.what?.lit||"";mipmap:true;opacity:0
                                SequentialAnimation {
                                    running:sample.moving&&!!card.what?.lit&&!sample.clicking
                                    NumberAnimation {target:edge;property:"opacity";to:1;duration:900;easing.type:Easing.InOutSine}
                                    NumberAnimation {target:edge;property:"opacity";to:0;duration:900;easing.type:Easing.InOutSine}
                                }
                            }
                        }
                    }
                }
                AnimatedImage {
                    visible:sample.original
                    // filmed on a 1280 × 720 screen, flush with its edge
                    width:sourceSize.width/1.5;height:sourceSize.height/1.5
                    x:parent.width-width;y:10/1.5
                    source:sample.original?sample.app.localUrl(sample.app.rootPath+"/notices/customize/previews/original.gif"):""
                    paused:!sample.moving
                    onStatusChanged:if(status===AnimatedImage.Ready&&!sample.moving)currentFrame=Math.floor(frameCount/2)
                }
                Image {
                    id:hand
                    property bool shown:false
                    // how far two fingers have gone across the touchpad
                    property real pulled:0
                    // the pointer in the look it has on this desktop (adaptive/DeskPointer.qml)
                    // on the newest card, once every card is up (a running animation keeps the place it started with)
                    readonly property real full:sample.drawn.cards.slice(sample.first).reduce((h,c)=>h+c.height-sample.drawn.gap,sample.drawn.gap)
                    readonly property real aim:frame.atBottom?desk.height-22-full+60:22+full-70
                    readonly property var looks:["rainbow","deck","neon","pink","chrome","phosphor","brimstone","ice","crosstalk","twotone"]
                    readonly property string look:sample.app.pages.flatMap(p=>sample.app.options(p)).find(o=>o.key==="fit.look")?.current||""
                    width:60;height:60;opacity:shown?1:0
                    source:"adaptive/cursors.png";mipmap:true
                    sourceClipRect:Qt.rect(96*Math.max(0,looks.indexOf(look)),0,96,96)
                    Behavior on opacity {NumberAnimation {duration:160}}
                    Row {
                        x:58+hand.pulled*70;y:26;spacing:7
                        visible:sample.swiping
                        opacity:hand.pulled?1:.45
                        Repeater {
                            model:2
                            Rectangle {width:20;height:20;radius:10;y:index?-5:0;color:"#59ffffff";border.width:2;border.color:"white"
                                required property int index}
                        }
                    }
                }
            }
        }
        A.Label {
            width:parent.width;height:sample.compact?22:30
            font.pixelSize:sample.compact?15:20;font.weight:Font.DemiBold
            horizontalAlignment:Text.AlignHCenter
            text:[sample.style?.label,sample.original?"Always top right":sample.corner?.label,sample.seconds&&!sample.original?
                "Info "+sample.holdTime("good")+"   ·   Alerts "+sample.holdTime("warn"):""].filter(t=>t).join("   ·   ")
        }
        Item {
            visible:!sample.compact;width:parent.width;height:34
            A.Label {
                visible:!sample.timing;width:parent.width;height:22;color:"#b9ddea"
                horizontalAlignment:Text.AlignHCenter
                text:sample.original?"The corner, the time and clicks are for BrOS cards":sample.swiping?"Two-finger swipe   ·   "+(sample.swipe?.label||""):"Click   ·   "+(sample.click?.label||"")
            }
            // How long each kind stays, out of the longest it can, running down with the cards.
            Column {
                visible:sample.timing&&sample.ready;width:parent.width;spacing:2
                Repeater {
                    model:sample.timing?sample.drawn.cards:[]
                    Row {
                        id:row
                        required property var modelData
                        required property int index
                        height:16;spacing:10
                        A.Label {width:56;height:16;font.pixelSize:14;text:row.index?"Alerts":"Info";color:row.modelData.color}
                        Rectangle {
                            id:track
                            y:5;width:(frame.width-66)*row.modelData.seconds*sample.percent/2000;height:6;radius:3;color:"#2b405e"
                            Rectangle {
                                id:left
                                property real part:1
                                height:6;radius:3;width:parent.width*part;color:row.modelData.color
                                readonly property string life:sample.up.includes(row.index)+sample.round
                                onLifeChanged:run()
                                Component.onCompleted:run()
                                function run(){
                                    runs.stop()
                                    part=sample.up.includes(row.index)?1:0
                                    if(part&&sample.moving)runs.start()
                                }
                                NumberAnimation {id:runs;target:left;property:"part";to:0;duration:row.modelData.seconds*10*sample.percent}
                            }
                        }
                    }
                }
            }
        }
    }
    component Glide:NumberAnimation {duration:sample.app.calm?0:380;easing.type:Easing.OutCubic}
    // the desktop's own curve for something that appears
    component Appear:NumberAnimation {duration:sample.app.calm?0:300;easing.type:Easing.BezierSpline;easing.bezierCurve:[.15,0,.1,1,1,1]}
    // A hand clicks the newest card.
    SequentialAnimation {
        id:press
        loops:Animation.Infinite
        ScriptAction {script:{sample.up=[sample.first,1].slice(sample.first);details.shown=false;hand.x=desk.width*.5;hand.y=desk.height*.62;hand.shown=true}}
        PauseAnimation {duration:500}
        ParallelAnimation {
            NumberAnimation {target:hand;property:"x";to:stack.x+190;duration:650;easing.type:Easing.InOutCubic}
            NumberAnimation {target:hand;property:"y";to:hand.aim;duration:650;easing.type:Easing.InOutCubic}
        }
        NumberAnimation {target:hand;property:"scale";to:.82;duration:90}
        ScriptAction {script:{sample.up=sample.up.slice(0,-1);details.shown=sample.click?.value==="open"}}
        NumberAnimation {target:hand;property:"scale";to:1;duration:120}
        PauseAnimation {duration:1900}
    }
    // Two fingers swipe over the newest card. It goes with them, or stays where it is.
    SequentialAnimation {
        id:pull
        loops:Animation.Infinite
        ScriptAction {script:{sample.up=[sample.first,1].slice(sample.first);hand.pulled=0;hand.x=desk.width*.5;hand.y=desk.height*.62;hand.shown=true}}
        PauseAnimation {duration:400}
        ParallelAnimation {
            NumberAnimation {target:hand;property:"x";to:stack.x+190;duration:650;easing.type:Easing.InOutCubic}
            NumberAnimation {target:hand;property:"y";to:hand.aim;duration:650;easing.type:Easing.InOutCubic}
        }
        PauseAnimation {duration:250}
        NumberAnimation {target:hand;property:"pulled";from:0;to:1;duration:420;easing.type:Easing.InOutCubic}
        ScriptAction {script:{if(sample.swipe?.value===true)sample.up=sample.up.slice(0,-1);hand.pulled=0}}
        PauseAnimation {duration:1700}
    }
}
