import QtQuick
import QtQuick.Controls
import QtQuick.Window
import "../adaptive" as A
import "."

// A small desktop with a battery of its own. The edges on it are the real ones: the desktop shell's shaders
// (core/tools/low-hp-shader.py), its numbers and its timing (low_battery_rules.h). Move the battery, and your own screens
// follow (core/lib/low_hp.py).
Item {
    id:stage
    property var panel:null
    readonly property var app:panel?.app
    readonly property string ref:panel?.shown?.ref||""
    readonly property var field:panel?.fields[ref]||({})
    function value(key) {
        const over=panel?.shown
        return over?.ref===key&&over.value!==null&&over.value!==undefined?over.value:panel?.value(key)
    }
    readonly property bool on:value("enabled")!==false
    readonly property int from:Number(value("from")??15)
    readonly property real strength:Number(value("strength")??100)/100
    readonly property string paint:String(value("color")||"red")
    readonly property bool rests:value("breathing")==="rest"
    readonly property color hot:paint==="deck"?app?.palette?.accent||"#38d9de":paint[0]==="#"?paint:Qt.rgba(.95,.07,.12,1)

    property int level:8
    property bool plugged:false
    // The gauge ends a little above where the edges start, so there is always a clear place to go.
    readonly property int most:Math.max(20,from+5)
    readonly property bool low:on&&level<=from
    readonly property bool worn:low&&!plugged
    readonly property real depth:from<=5?1:Math.max(0,Math.min(1,(from-level)/(from-5)))
    readonly property bool calm:!!app?.calm

    // The breath, and the way in and out. Nothing moves while the window is not in use or a minute after the last touch.
    property bool resting:false
    readonly property bool awake:visible&&Window.active&&!resting
    property real breath:0
    property real red:worn?1:0
    property real light:1
    property real out:2.9
    readonly property bool letting:out<2.9
    function ease(x){const t=Math.max(0,Math.min(1,x));return t*t*t*(t*(6*t-15)+10)}
    readonly property real full:calm?.6:.5-.5*Math.cos(2*Math.PI*breath)
    readonly property real shown:letting&&plugged?red*(1-ease(out/1.5)):red
    readonly property real glow:letting?ease(out/.35)*(1-ease((out-1.55)/1.25))*light:0
    readonly property real bloom:letting?ease((out-1.2)/.7)*(1-ease((out-1.95)/.95))*light:0
    readonly property real head:{const x=Math.min(1,out/2);return .55*x*x*(3-2*x)+.45*(1-(1-x)*(1-x))}
    NumberAnimation {id:breathing;target:stage;property:"breath";from:0;to:1;duration:6400;loops:Animation.Infinite;running:!stage.calm;paused:running&&!(stage.awake&&stage.shown>0&&!stage.letting)}
    // "Breathe, then rest" stops the third time the edges are full. A new percent starts it again from there.
    readonly property bool still:rests&&worn&&!calm&&!breathing.running
    function breathe() {
        const at=breath%1
        breathing.from=at;breathing.to=rests?Math.ceil(at-.485)+2.5:at+1
        breathing.duration=6400*(breathing.to-at);breathing.loops=rests?1:Animation.Infinite
        breathing.restart()
    }
    function again() {
        if(!rests||!worn||calm)return
        if(red===0){breathing.stop();breath=0}
        breathe()
    }
    onRestsChanged:if(rests)Qt.callLater(again);else if(!calm)breathe()
    onLevelChanged:Qt.callLater(again)
    onCalmChanged:Qt.callLater(again)
    Component.onCompleted:Qt.callLater(again)
    NumberAnimation {id:recovery;target:stage;property:"out";from:0;to:2.9;duration:2900;onFinished:stage.red=0}
    NumberAnimation {id:coming;target:stage;property:"red";to:1;easing.type:Easing.InOutQuad}
    NumberAnimation {id:going;target:stage;property:"red";to:0;duration:350;easing.type:Easing.InOutQuad}
    // Unplugged halfway: the light leaves, and the red comes back from where it is.
    NumberAnimation {id:dimming;target:stage;property:"light";to:0;duration:700;easing.type:Easing.InOutQuad;onFinished:{recovery.stop();stage.out=2.9}}
    function follow() {
        if(!going.running&&!coming.running&&red===(worn?1:0)&&!letting)return
        if(worn){going.stop();coming.duration=red>0?1100:1400;coming.restart()}
        else if(!plugged||calm){coming.stop();going.restart()}
    }
    onWornChanged:{Qt.callLater(again);Qt.callLater(follow)}
    function plug(into) {
        if(into===plugged)return
        const left=shown,was=worn
        recovery.stop();dimming.stop();coming.stop();going.stop()
        if(into){
            red=left;light=1;plugged=true
            if(was&&!calm){out=0;recovery.start()}
            else going.restart()
        }else{
            // `shown` no longer eases by itself, so it goes on from here.
            const playing=letting
            plugged=false;red=left
            if(playing)dimming.start()
            Qt.callLater(follow)
        }
        tell()
    }
    function touch(){resting=false;rest.restart()}
    Timer {id:rest;interval:60000;running:stage.visible;onTriggered:stage.resting=true}
    onRefChanged:touch()
    HoverHandler {onPointChanged:stage.touch()}

    // Your own screens wear this level from the first time you move it. One word at a time, the newest first.
    property bool wearing:false
    property bool asking:false
    property bool stale:false
    function tell() {
        touch()
        wearing=true
        if(!panel?.fitting.live)return
        if(asking){stale=true;return}
        asking=true
        panel.fitting.ask({play:{level:level,plugged:plugged,wear:true}},()=>{asking=false;if(stale){stale=false;tell()}})
    }
    // A setting that is tried on before the battery has moved shows at the level in the picture too.
    Connections {
        target:stage.panel?.fitting||null
        function onLiveChanged(){if(stage.panel.fitting.live)stage.panel.fitting.ask({play:{level:stage.level,plugged:stage.plugged,wear:stage.wearing}})}
    }

    readonly property string told:{
        if(!on)return "Low HP is off"
        if(plugged)return "Plugged in"
        if(!low)return "All clear"
        return depth>=1?"Critical":"Low"
    }
    readonly property string detail:{
        if(ref==="color")return paint==="deck"?"In your Deck’s own color":"The house red"
        if(ref==="strength")return "Strength "+Math.round(strength*100)+"%"
        if(ref==="breathing")return rests?"Three breaths at each new percent, then still":"The edges never stop moving"
        if(!on)return "The battery runs down without the edges"
        if(plugged)return "The edges let go as the power comes back"
        if(!low)return "The edges start at "+from+"%"
        if(still)return "At rest until the next percent"
        return depth>=1?"As far in as they go":"They grow until 5%"
    }

    Rectangle {anchors.fill:parent;radius:12;color:"#0a1626"}
    A.Prism {anchors.fill:parent;edge:stage.panel?.glow||"#ff6b74";side:"#8a7bff";beam:true}

    Item {
        id:frame
        readonly property real shape:Screen.width/Math.max(1,Screen.height)
        // The desktop and its battery sit together in the middle.
        readonly property int gap:board.short?8:22
        readonly property int room:parent.height-board.height-gap-(board.short?20:30)
        width:Math.floor(Math.min(parent.width-28,room*shape));height:Math.floor(width/shape)
        x:(parent.width-width)/2;y:Math.floor((parent.height-height-gap-board.height)/2)
        Rectangle {anchors.fill:parent;anchors.margins:-1;color:"black";border.color:Qt.alpha(stage.panel?.glow||"#ff6b74",.5)}
        // Laid out as a real desktop, 1280 wide, and shown smaller.
        Item {
            id:world
            readonly property real zoom:frame.width/width
            width:1280;height:Math.round(1280/frame.shape)
            scale:zoom;transformOrigin:Item.TopLeft
            Desk {
                anchors.fill:parent
                app:stage.app||null;side:190;ruleY:height-62
                photo:Qt.rect(width-330,height-62-170,280,170)
                charge:stage.level+"%";plugged:stage.plugged
                chargeColor:stage.plugged?"#7dffa8":stage.level<=stage.from?"#ff8f8f":"#c9d8ea"
            }
            Item {
                id:area
                y:28;width:parent.width;height:parent.height-y
                readonly property real fine:world.zoom*Screen.devicePixelRatio
                component Wear:ShaderEffect {
                    anchors.fill:parent
                    // Drawn once for each percent. Only its strength changes after that, as on the real screens.
                    layer.enabled:true
                    layer.textureSize:Qt.size(Math.ceil(area.width*area.fine),Math.ceil(area.height*area.fine))
                    visible:opacity>0
                    fragmentShader:stage.app?stage.app.localUrl(stage.app.rootPath+"/core/customize/low-hp/wear.frag.qsb"):""
                    property size u_size:Qt.size(area.width,area.height)
                    property point u_origin:Qt.point(0,0)
                    property size u_screen:u_size
                    property real u_level:stage.depth
                    property real u_full:0
                    property real u_strength:stage.strength
                    property real u_scale:area.fine
                    property vector3d u_hot:Qt.vector3d(stage.hot.r,stage.hot.g,stage.hot.b)
                    property vector3d u_deep:u_hot.times(.22)
                }
                Wear {opacity:stage.shown}
                Wear {u_full:1;opacity:stage.shown*stage.full}
                ShaderEffect {
                    anchors.fill:parent;visible:stage.glow>0||stage.bloom>0
                    fragmentShader:stage.app?stage.app.localUrl(stage.app.rootPath+"/core/customize/low-hp/light.frag.qsb"):""
                    property size u_size:Qt.size(area.width,area.height)
                    property point u_origin:Qt.point(0,0)
                    property size u_screen:u_size
                    property real u_scale:area.fine
                    property real u_head:stage.head
                    property real u_glow:stage.glow
                    property real u_bloom:stage.bloom
                    property vector3d u_charge:Qt.vector3d(.36,1,.55)
                }
            }
        }
    }

    Item {
        id:board
        readonly property bool short:stage.height<330
        x:18;width:parent.width-36;height:short?54:104;y:frame.y+frame.height+frame.gap
        A.Label {
            id:word;visible:!board.short;height:28;font.pixelSize:21;font.weight:Font.DemiBold
            text:stage.told;color:stage.worn?Qt.lighter(stage.hot,1.45):stage.plugged?"#8dffb4":"#ecf8ff"
        }
        A.Label {
            visible:!board.short;x:word.width+14;height:30;width:parent.width-x
            text:stage.detail;font.pixelSize:15;color:"#c2d9e8";horizontalAlignment:Text.AlignRight
        }
        Slider {
            id:gauge
            y:board.short?4:40;height:board.short?44:56;width:parent.width-cable.width-14;padding:0
            from:1;to:stage.most;stepSize:1;snapMode:Slider.SnapAlways;hoverEnabled:true;activeFocusOnTab:true
            value:stage.level
            Accessible.name:"Battery in the picture";Accessible.description:stage.level+"%, "+stage.told
            onMoved:{stage.level=Math.round(value);stage.tell()}
            // Its own value again after `most` has moved.
            onToChanged:value=Qt.binding(()=>stage.level)
            readonly property real reach:width-14
            // Where the pointer has to be for this percent.
            function at(percent){return handle.width/2+(width-handle.width)*Math.max(0,Math.min(1,(percent-from)/(to-from)))}
            background:Item {
                Rectangle {
                    id:cell;width:gauge.reach;height:parent.height;radius:12;color:"#0c1a2b"
                    border.width:2;border.color:gauge.visualFocus?"white":gauge.hovered||gauge.pressed?"#8fb4c6":"#5b7b90"
                }
                Rectangle {x:cell.width+2;width:7;height:parent.height*.42;y:(parent.height-height)/2;radius:3;color:cell.border.color}
                Rectangle {
                    id:juice
                    x:5;y:5;height:parent.height-10;width:gauge.at(stage.level)-5;radius:8
                    property color tone:stage.plugged?"#3fdc84":stage.level<=stage.from&&stage.on?stage.hot:"#4fb7c9"
                    gradient:Gradient {
                        orientation:Gradient.Horizontal
                        GradientStop {position:0;color:Qt.alpha(Qt.darker(juice.tone,2.4),.95)}
                        GradientStop {position:1;color:Qt.alpha(juice.tone,.92)}
                    }
                    Behavior on tone {enabled:!stage.calm;ColorAnimation {duration:500}}
                }
                // Where the edges start.
                Rectangle {
                    visible:stage.on;x:gauge.at(stage.from);y:5;width:2;height:parent.height-10;color:"#ffffff";opacity:.55
                    A.Label {
                        visible:!board.short&&parent.x+80<gauge.reach&&stage.level<=stage.from;x:7;height:parent.height
                        text:"Starts";font.pixelSize:13;color:"#e6f3fb"
                    }
                }
            }
            handle:Item {
                x:gauge.at(stage.level)-width/2;width:38;height:gauge.height
                Rectangle {anchors.centerIn:parent;width:gauge.pressed?8:6;height:parent.height+8;radius:4;color:"white"}
            }
            A.Label {
                // On the filled side while there is room, else past the handle.
                readonly property bool inside:gauge.at(stage.level)>84
                x:inside?gauge.at(stage.level)-width-14:gauge.at(stage.level)+14;height:gauge.height
                text:(stage.plugged?"":"")+stage.level+"%";font.pixelSize:19;font.weight:Font.Bold;color:"white"
                style:Text.Raised;styleColor:"#90000000"
            }
        }
        A.Chip {
            id:cable
            anchors.right:parent.right;y:gauge.y;height:gauge.height;width:122;size:16
            text:stage.plugged?"Unplug":"Plug in"
            primary:!stage.plugged;accent:"#7dffa8";picked:stage.plugged
            // Said to a screen reader only: a bubble would cover the line above, which tells what is happening.
            Accessible.description:stage.plugged?"Run on the battery again":"Play the power coming back"
            onClicked:stage.plug(!stage.plugged)
        }
    }
}
