import QtQuick
import QtQuick.Window
import Quickshell.Io
import "../adaptive" as A
import "Nest.js" as Nest

// The person's own desktop with snow or the midnight show on it. Both are the real program (rain/client.cpp) in a window
// of its own, in their Deck's colors, a different one each time.
Item {
    id:stage
    property var panel:null
    readonly property var app:panel?.app||null
    readonly property bool on:{
        const over=panel?.shown
        const now=over?.ref==="enabled"&&typeof over.value==="boolean"?over.value:panel?.value("enabled")
        return now!==false
    }
    readonly property bool calm:!!app?.calm
    // The page opens on whichever comes next.
    property bool snow:{const now=new Date();return now.getMonth()!==11||now.getDate()<26}
    function pick(which) {
        touch()
        if(snow===which)return
        real.running=false
        refusal=""
        snow=which
    }
    // Two windows come and go in the picture: the snow settles on them, and falls when they close.
    property bool open:false
    Timer {
        interval:stage.open?9000:6500;repeat:true
        running:stage.snow&&!!guest.item?.ready&&!guest.item.resting
        onTriggered:stage.open=!stage.open
    }
    readonly property var panes:[[10,46,625,664],[645,46,625,664]]  // pixels of a desktop 1280 wide
    readonly property string wallpaper:app?.ridingDeck?.wallpaper||(app?app.rootPath+"/qoopa/assets/house-stock.jpg":"")

    // It sleeps a minute after the last touch, and while Studio is not in use.
    property bool resting:false
    function touch(){resting=false;rest.restart()}
    Timer {id:rest;interval:60000;running:stage.visible;onTriggered:stage.resting=true}
    HoverHandler {onPointChanged:stage.touch()}

    property var nest:null
    readonly property bool wants:visible&&!calm&&!!app&&!!Window.window&&GraphicsInfo.api!==GraphicsInfo.Software
    onWantsChanged:if(wants&&!nest)Qt.callLater(settle)
    function settle() {
        if(!Nest.host) {
            // Loaded by name: a machine without the toolkit's compositor module keeps the picture.
            const made=Qt.createComponent("../GuestHost.qml")
            if(made.status===Component.Ready)Nest.keep(made.createObject(Window.window,{window:Window.window}))
        }
        nest=Nest.host
    }

    // The same show on the real screens. It ends with this page.
    property string refusal:""
    Process {
        id:real
        command:stage.app?["python3","-IB",stage.app.rootPath+"/rain/switch.py","play"].concat(stage.snow?["snow"]:[]):[]
        stdinEnabled:true
        stderr:SplitParser {onRead:text=>stage.refusal=text}
    }
    function play() {
        touch()
        refusal=""
        real.running=!real.running
    }

    Rectangle {anchors.fill:parent;radius:12;color:"#0a1626"}
    A.Prism {anchors.fill:parent;edge:stage.panel?.glow||"#ffd166";side:"#ff71b5";beam:true}
    Item {
        id:frame
        readonly property real shape:Screen.width/Math.max(1,Screen.height)
        readonly property int gap:board.short?10:20
        readonly property int room:parent.height-board.height-gap-(board.short?20:30)
        width:Math.floor(Math.min(parent.width-28,room*shape));height:Math.floor(width/shape)
        x:(parent.width-width)/2;y:Math.floor((parent.height-height-gap-board.height)/2)
        Rectangle {anchors.fill:parent;anchors.margins:-1;color:"black";border.color:Qt.alpha(stage.panel?.glow||"#ffd166",.5)}
        Image {
            anchors.fill:parent;source:stage.app?.localUrl(stage.wallpaper)||"";fillMode:Image.PreserveAspectCrop
            sourceSize.width:1400;asynchronous:true;smooth:true
        }
        Image {
            // One moment of it on the house desktop, for less motion and for a machine that can't host the program.
            anchors.fill:parent;visible:stage.on&&!(guest.item?.ready??false)&&(stage.calm||!!guest.item?.failed||!stage.nest)
            source:stage.app&&visible?stage.app.localUrl(stage.app.rootPath+"/rain/customize/holidays/"+(stage.snow?"snow.jpg":"poster.jpg")):""
            fillMode:Image.PreserveAspectCrop;asynchronous:true
        }
        Loader {
            id:guest
            anchors.fill:parent
            readonly property bool wanted:stage.wants&&stage.on&&!!stage.nest
            readonly property var program:["python3","-IB",stage.app?.rootPath+"/rain/switch.py","preview"].concat(stage.snow?["snow"]:[])
            function begin() {
                stage.open=false
                source=""
                if(wanted)setSource("../Guest.qml",{studio:stage.app,host:stage.nest,command:program})
            }
            onWantedChanged:begin()
            onProgramChanged:begin()
            Binding {target:guest.item;property:"resting";value:stage.resting||!stage.Window.active}
            Binding {
                target:guest.item;property:"say";when:stage.snow
                value:"1280;falls"+(stage.open?stage.panes.map((p,i)=>";"+i+",1,"+p.join(",")).join(""):"")
            }
        }
        Repeater {
            model:stage.panes
            Rectangle {
                required property var modelData
                required property int index
                readonly property real unit:frame.width/1280
                x:modelData[0]*unit;y:modelData[1]*unit;width:modelData[2]*unit;height:modelData[3]*unit
                radius:12*unit;color:"#eb101b2c";border.width:Math.max(1,2*unit);border.color:Qt.alpha(stage.app?.accent||"#8fe3ff",.7)
                opacity:stage.snow&&stage.open&&stage.on?1:0;scale:opacity?1:.96
                Behavior on opacity {NumberAnimation {duration:260;easing.type:Easing.OutCubic}}
                Behavior on scale {NumberAnimation {duration:260;easing.type:Easing.OutCubic}}
                Column {
                    x:26*parent.unit;y:28*parent.unit;spacing:16*parent.unit
                    Repeater {
                        model:parent.parent.index?[.42,.7,.66,.3,.72,.58]:[.3,.62,.5,.74,.46]
                        Rectangle {
                            required property real modelData
                            required property int index
                            width:modelData*560*frame.width/1280;height:(index?9:15)*frame.width/1280;radius:height/2;color:index?"#33475f":"#6c86a3"
                        }
                    }
                }
            }
        }
        Rectangle {
            // The bar, so that the picture reads as a desktop.
            readonly property real unit:frame.width/1280
            width:parent.width;height:Math.round(28*unit);color:"#e60d1322"
            Row {
                x:14*parent.unit;anchors.verticalCenter:parent.verticalCenter;spacing:8*parent.unit
                Repeater {
                    model:4
                    Rectangle {
                        required property int index
                        readonly property real unit:frame.width/1280
                        width:(index?8:20)*unit;height:8*unit;radius:height/2;color:index?"#4b5b78":"#ffda86"
                    }
                }
            }
            Text {
                anchors.centerIn:parent;Accessible.ignored:true;text:stage.time
                font.family:"Inter";font.pixelSize:Math.max(7,13*parent.unit);font.weight:Font.DemiBold;color:"#e9f2fb"
            }
        }
    }
    readonly property string time:{
        const now=new Date(),day=snow?new Date(now.getFullYear(),11,25):new Date(now.getFullYear()+(on?1:0),on?0:11,on?1:31)
        return Qt.locale("en_US").toString(day,"ddd, MMM d")+(snow?"    8:15":on?"    12:00":"    11:59")
    }
    Item {
        id:board
        readonly property bool short:stage.height<330
        x:18;width:parent.width-36;height:short?44:58;y:frame.y+frame.height+frame.gap
        Row {
            id:days
            y:0;spacing:8
            Repeater {
                model:[["Christmas",true],["New Year’s Eve",false]]
                A.Chip {
                    required property var modelData
                    height:30;size:board.width<430?13:15;quiet:true;accent:"#ffd166"
                    text:modelData[0];picked:stage.snow===modelData[1]
                    onClicked:stage.pick(modelData[1])
                }
            }
        }
        A.Label {
            y:34;height:24;width:parent.width-button.width-16;visible:!board.short;font.pixelSize:15;color:stage.refusal?"#ffb199":"#c2d9e8"
            text:stage.refusal||(!stage.on?"Holiday effects are off":stage.snow?"Snow behind your windows. It settles on them.":"The show at midnight, never the same twice")
        }
        A.Chip {
            id:button
            anchors.right:parent.right;y:board.short?0:6;height:44;width:Math.max(168,implicitWidth);size:16
            text:real.running?"Stop":"Play on my screens";primary:!real.running;accent:"#ffd166"
            Accessible.description:real.running?"End it":stage.snow?"A minute of snow on your own desktop, now":"See the midnight show now, over your own windows"
            onClicked:stage.play()
        }
    }
}
