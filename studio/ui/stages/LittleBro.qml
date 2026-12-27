import QtQuick
import Quickshell.Io
import "../adaptive" as A
import "."

// One desktop at true logical size, seen through a camera. The worker draws him
// with the desktop's own renderer; everything else here is the page around him.
Item {
    id:stage
    property var panel:null
    readonly property var app:panel?.app
    readonly property var setting:panel?.shown
    readonly property string ref:visit?"":setting?.ref||""
    // A visit lives only on this stage. Any setting gets the stage back immediately.
    property string visit:""
    onSettingChanged:if(setting?.ref)visit=""
    readonly property var value:visit||(panel?.shown?.value??(ref?panel.value(ref):null))
    readonly property var field:panel?.fields[ref]||({})
    readonly property string act:visit?"home":({"boombox.bruddy-level":"sound-level","boombox.bruddy-moves":"sound-moves",
        "boombox.bruddy-props":"sound-props","boombox.bruddy-magic":"sound-magic"})[ref]||ref||"rest"
    readonly property bool looks:["head","costume","hat","body","more_skater","build"].includes(act)
    readonly property bool talks:["talk","bubble_style","speaker_name"].includes(act)
    readonly property bool game:act==="games"
    readonly property bool calm:(!!app?.calm&&!playing)||(!!visit&&panel?.value("motion")==="reduced")
    property bool playing:false
    readonly property bool off:panel?.value("enabled")==="off"
    readonly property int tall:Number(panel?.value("height")||72)

    // What he looks like while this control is tried on.
    readonly property string cfg:{
        if(!panel)return ""
        const c={}
        for(const key of ["body","head","costume","hat","more_skater","build","height","motion","idle_moments","talk","bubble_style","speaker_name"])
            c[key]=ref===key&&value!==null&&value!==undefined?value:panel.value(key)
        if(["wandering","getting_around","interactivity","idle_moments","pick"].includes(act))c.motion="normal"
        if(ref==="more_skater")c.body="skater"
        return JSON.stringify(c)
    }

    // The desktop he lives on. At least real size, however small the stage is.
    readonly property real wide:Math.max(1,view.height/480,view.width/1180)
    // When he talks, or the stage is short, the app is laid out to fit the view, so nothing is cut off at its sides.
    readonly property bool strip:view.width>view.height*1.8
    readonly property bool snug:strip||talks
    readonly property int deskWidth:Math.round(view.width/(snug?zoom:wide))
    readonly property int deskHeight:snug?Math.max(talks?0:300,Math.round(view.height/zoom)):Math.round(view.height/wide)
    readonly property int side:deskWidth>=640&&!snug?150:0
    readonly property int inner:10+side
    readonly property int outer:deskWidth-10
    readonly property int rule:deskHeight-10-(deskHeight<420?38:50)
    readonly property int rise:Math.max(100,Math.min(150,deskHeight*.25))
    readonly property int photoWidth:Math.min(170,(outer-inner)*.28)
    readonly property int photoLeft:outer-photoWidth-26
    readonly property int reach:photoLeft-Math.round(tall*.85)
    readonly property int home:Math.round(Math.max(inner+150,(inner+reach)/2+10))
    readonly property string scene:JSON.stringify({desk:[deskWidth,deskHeight],rail:[inner+Math.round(tall*.8),reach,rule],
        shelf:[photoLeft,photoLeft+photoWidth,rule-rise],home:home})

    readonly property real close:Math.max(wide,Math.min(5,view.height/(looks?158:talks?300:190),looks||act==="height"?9:talks?view.width/(strip?350:540):wide))
    readonly property bool roams:["rest","interactivity","wandering","games","screen_awareness","getting_around"].includes(act)
    // Fit the whole furnished tile even on a short stage with the tallest body.
    readonly property real zoom:visit?Math.min(5,view.height/(tall*1.55),view.width/(tall*1.9))
        :roams?(act==="getting_around"?Math.max(wide,Math.min(close,view.width/(tall*6.4))):wide):close
    readonly property real eyeX:act==="height"?home+26:home
    readonly property real eyeY:rule-view.height/zoom*(looks||act==="height"?.36:talks?.36:.22)

    function replay(){playing=true;settle.restart();begin()}
    Timer {id:settle;interval:9000;onTriggered:{stage.playing=false;stage.begin()}}

    property var shot:({})
    property var say:null
    property bool waiting:false
    property bool drawn:true
    property bool stale:true
    property bool failed:false
    property string problem:""
    property int serial:0
    property double asked:0
    readonly property string subject:JSON.stringify([act,value,cfg,scene,calm,Math.round(zoom*dpr*20)/20,app?.ridingDeck?.name||""])
    readonly property real dpr:Screen.devicePixelRatio||1
    onSubjectChanged:soon.restart()
    Timer {id:soon;interval:12;onTriggered:stage.begin()}
    property string started:""
    function begin() {
        if(!panel||!worker.running||view.height<40)return
        if(waiting){stale=true;return}
        stale=false
        const fresh=act+JSON.stringify(value)
        if(fresh!==started&&shot.img){ghost.source=shot.img;ghost.x=shot.x;ghost.y=shot.y;ghost.width=shot.w;ghost.height=shot.h;melt.restart()}
        const same=fresh===started&&(act==="height"||act==="build")
        started=fresh
        send(Object.assign({cfg:JSON.parse(cfg),act:act,value:value,density:Math.min(5,zoom*dpr),
            deck:app.ridingDeck?.name||null,still:calm,dt:0},JSON.parse(scene)))
    }
    function send(message) {
        message.id=++serial
        waiting=true
        drawn=false
        asked=Date.now()
        next.stop()
        worker.write(JSON.stringify(message)+"\n")
    }
    function ask() {
        if(waiting||!drawn||!worker.running)return
        send({dt:Math.min(.16,(Date.now()-asked)/1000)})
    }
    // The next frame is asked for only after this window has put the last one
    // on screen. A hidden window presents nothing, so he stops with it.
    Timer {id:next;onTriggered:stage.ask()}
    Connections {
        target:stage.Window.window
        enabled:!stage.drawn&&!stage.waiting
        function onFrameSwapped() {
            if(stage.drawn||stage.waiting)return
            stage.drawn=true
            if(stage.stale)stage.begin()
            else if(stage.shot.wait>=0){
                next.interval=Math.max(1,stage.shot.wait-(Date.now()-stage.asked))
                next.start()
            }
        }
    }
    Process {
        id:worker
        command:["python3","-IB",stage.app.rootPath+"/bruddy/tools/stage.py"]
        running:!!stage.panel&&stage.visible
        stdinEnabled:true
        onStarted:{stage.waiting=false;stage.begin()}
        onExited:{stage.waiting=false;if(stage.visible)stage.failed=true}
        stdout:SplitParser {
            onRead:line=>{
                let reply
                try{reply=JSON.parse(line)}catch(e){return}
                stage.waiting=false
                if(reply.error){stage.problem=reply.error;stage.failed=true;stage.fit(false);return}
                stage.failed=false
                stage.fit(true)
                if(stage.stale){stage.begin();return}
                stage.shot=reply
                stage.say=reply.say||null
                beat.requestUpdate()
            }
        }
    }
    // Studio leaves the costume and the hat out on a PC that draws him without 3D graphics. The first frame shows which it is,
    // so a page that was built on the other answer is read again.
    property bool fitted:false
    function fit(solid) {
        if(fitted||!solid&&problem!=="no 3D graphics")return
        fitted=true
        if(solid===!panel.fields.costume)app.load(false)
    }
    QtObject {
        id:beat
        function requestUpdate(){pulse.opacity=pulse.opacity===1?.999:1}
    }

    readonly property string caption:visit?"Home preview":ref?(field.label||""):"Little Bro"
    readonly property string detail:{
        if(!panel)return ""
        if(visit)return homes[visit]
        if(!ref)return [panel.label("head",panel.value("head")),panel.label("body",panel.value("body")),tall+" px"].join("  ·  ")
        if(field.type==="action")return ""
        return panel.label(ref,value)+(act==="idle_moments"&&shot.note?"  ·  "+shot.note:"")
    }
    readonly property string help:{
        if(visit)return "Preview only. He still picks his own home."
        if(!ref&&off)return board.rightEdge<190?"He’s off.":"He is off on your desktop."
        if(!ref)return "Point at any setting to see it."
        const choice=(field.choices||[]).find(c=>c.value===value)
        return choice?.help||field.help||""
    }
    // How often something happens, as a stretch of time with marks on it.
    readonly property var rhythm:{
        if(act==="talk")return {span:"1 hour",marks:({chatty:[.04,.2,.36,.53,.7,.87],quippy:[.12,.46,.8],stoic:[.5],off:[]})[value]||[],
            note:({chatty:"up to 6",quippy:"up to 3",stoic:"up to 1",off:"none"})[value]}
        if(act==="wandering")return {span:"10 minutes",marks:({little:[.4,.85],lot:[.1,.22,.32,.44,.55,.65,.77,.88,.97],off:[]})[value]||[],
            note:({little:"a trip every 3 to 6 min",lot:"a trip about every minute",off:"none"})[value]}
        return null
    }

    Rectangle {id:pulse;width:1;height:1;color:"#0a1626"}
    Rectangle {
        id:view
        width:parent.width;height:parent.height-board.height-6
        radius:12;color:"#0a1626";clip:true
        Item {
            id:world
            width:stage.deskWidth;height:stage.deskHeight
            transformOrigin:Item.TopLeft
            property real eyeX:stage.eyeX
            property real eyeY:stage.eyeY
            property bool ready:false
            scale:stage.zoom
            x:stage.visit?view.width/2-stage.home*scale:-Math.max(0,Math.min(width*scale-view.width,eyeX*scale-view.width/2))
            y:stage.visit?view.height/2-(stage.rule-stage.tall*.59)*scale:-Math.max(0,Math.min(height*scale-view.height,eyeY*scale-view.height/2))
            Behavior on scale {enabled:world.ready&&!stage.snug&&!stage.calm;NumberAnimation {duration:420;easing.type:Easing.InOutCubic}}
            Behavior on eyeX {enabled:world.ready&&!stage.snug&&!stage.calm;NumberAnimation {duration:420;easing.type:Easing.InOutCubic}}
            Behavior on eyeY {enabled:world.ready&&!stage.snug&&!stage.calm;NumberAnimation {duration:420;easing.type:Easing.InOutCubic}}
            Timer {running:true;interval:500;onTriggered:world.ready=true}
            Desk {
                visible:!stage.visit
                anchors.fill:parent
                app:stage.app;ruleY:stage.rule;side:stage.side
                photo:Qt.rect(stage.photoLeft,stage.rule-stage.rise,stage.photoWidth,stage.rise-12)
                game:stage.game;hush:stage.talks&&stage.value!=="off"
            }
            // Screen awareness: exactly what he can know, or nothing.
            Column {
                visible:stage.act==="screen_awareness"
                x:stage.inner+22;y:stage.rule-stage.rise-34;spacing:6
                Repeater {
                    model:[["App","Notes"],["Title","Weekend plans"],["Content","Window"]]
                    Rectangle {
                        id:known
                        required property var modelData
                        required property int index
                        width:214;height:27;radius:7;color:"#f20b1a2c"
                        border.color:stage.value?"#ffda86":"#3a5268"
                        opacity:stage.value&&!stage.calm?Math.max(0,Math.min(1,((stage.shot.t||0)-.45-index*.22)*5)):1
                        A.Label {x:10;height:parent.height;width:62;text:known.modelData[0];color:"#9dbccd";font.pixelSize:13}
                        A.Label {x:74;height:parent.height;width:130;text:stage.value?known.modelData[1]:"Private";color:stage.value?"#fff2cf":"#7f9bad";font.pixelSize:13;font.weight:Font.DemiBold}
                    }
                }
            }
            Image {
                id:ghost;opacity:0;smooth:true
                NumberAnimation on opacity {id:melt;running:false;from:1;to:0;duration:stage.calm?0:150}
            }
            Image {
                id:pet
                visible:!!stage.shot.img;source:stage.shot.img||"";cache:false;smooth:true
                // Qt reads a data URL on another thread, and would show nothing until then.
                retainWhileLoading:true
                x:stage.shot.x||0;y:stage.shot.y||0;width:stage.shot.w||0;height:stage.shot.h||0
                opacity:melt.running?1-ghost.opacity*.6:1
                Accessible.role:Accessible.Graphic
                Accessible.name:"Little Bro, "+stage.caption+" "+stage.detail
            }
            Image {
                visible:!!stage.say?.img;source:stage.say?.img||"";cache:false;smooth:true;retainWhileLoading:true
                x:stage.say?.x||0;y:stage.say?.y||0;width:stage.say?.w||0;height:stage.say?.h||0
                Accessible.role:Accessible.StaticText;Accessible.name:stage.say?.text||""
            }
            // His height, measured where he stands.
            Item {
                visible:stage.act==="height"&&!!stage.shot.foot
                x:stage.home+stage.tall*.52;y:stage.rule-stage.measured;height:stage.measured;width:90
                Rectangle {x:0;width:1.2;height:parent.height;color:"#ffda86"}
                Rectangle {x:-5;width:11;height:1.2;color:"#ffda86"}
                Rectangle {x:-5;y:parent.height-1;width:11;height:1.2;color:"#ffda86"}
                A.Label {x:10;y:parent.height/2-12;height:24;text:stage.measured+" px";color:"#ffe6ab";font.pixelSize:15;font.weight:Font.Bold}
                Rectangle {
                    visible:!!stage.saved&&stage.saved!==stage.measured
                    x:-stage.tall*1.05;width:stage.tall*1.05;height:1;y:parent.height-stage.saved;color:"#88b6cfdf"
                }
            }
            Canvas {
                id:hand
                visible:!!stage.shot.cursor
                x:stage.shot.cursor?.[0]||0;y:stage.shot.cursor?.[1]||0;width:18;height:25
                onPaint:{
                    const c=getContext("2d");c.reset();c.beginPath();c.moveTo(1,1);c.lineTo(1,18);c.lineTo(5.4,14.2);c.lineTo(8.4,21);c.lineTo(11.6,19.6);c.lineTo(8.7,13);c.lineTo(14.4,12.6);c.closePath()
                    c.fillStyle="#f7fbff";c.fill();c.lineWidth=1.3;c.strokeStyle="#0a1626";c.stroke()
                }
            }
        }
        Rectangle {anchors.fill:parent;color:"transparent";radius:12;border.width:1;border.color:Qt.alpha("#ffda86",stage.ref?.55:.22)}
        A.Label {
            visible:!!stage.visit&&!board.roomy&&!stage.failed
            x:10;y:7;height:20
            width:Math.max(0,view.width/2-stage.tall*stage.zoom*.8-x)
            text:"Preview only";color:"#a9c6d6";font.pixelSize:12
        }
        Column {
            visible:stage.failed;anchors.centerIn:parent;spacing:10
            Image {anchors.horizontalCenter:parent.horizontalCenter;source:stage.app?.localUrl(stage.app.rootPath+"/bruddy/customize/previews/house.png")||"";height:150;fillMode:Image.PreserveAspectFit}
            A.Label {text:"The live stage needs graphics support.";width:implicitWidth}
        }
        A.Chip {
            visible:!!stage.app?.calm&&!!stage.ref&&!stage.failed
            anchors.right:parent.right;anchors.bottom:parent.bottom;anchors.margins:12
            text:stage.playing?"Playing":"Play";primary:!stage.playing;accent:"#ffda86";enabled:!stage.playing
            onClicked:stage.replay()
        }
    }
    readonly property var homes:({cabin:"Cabin",greenhouse:"Greenhouse",orbit:"Space cabin"})
    readonly property int measured:ref==="height"?Number(value??tall):tall
    readonly property int saved:Number(panel?.fields.height?.current||0)
    Item {
        id:board
        readonly property bool roomy:stage.height>340
        width:parent.width;height:roomy?62:34;anchors.bottom:parent.bottom
        readonly property real rightEdge:preview.visible?preview.x:wake.visible?wake.x:rhythmItem.visible?rhythmItem.x:width
        A.Label {
            visible:!stage.visit
            id:heading;x:4;y:0;height:30;font.pixelSize:board.roomy?19:16;font.weight:Font.DemiBold;fontSizeMode:Text.FixedSize
            text:stage.caption;width:Math.min(implicitWidth,parent.width*.5,board.rightEdge-8)
        }
        A.Label {
            visible:!stage.visit&&(!preview.visible||implicitWidth<=width)
            x:heading.x+heading.width+12;y:0;height:30;font.pixelSize:board.roomy?16:14;color:"#ffda86";font.weight:Font.DemiBold;fontSizeMode:Text.FixedSize
            text:stage.detail;width:Math.max(0,board.rightEdge-x-10)
        }
        A.Label {
            visible:board.roomy;x:4;y:stage.visit?34:30;height:28;width:(stage.visit?parent.width:board.rightEdge)-8
            horizontalAlignment:stage.visit?Text.AlignHCenter:Text.AlignLeft;color:"#a9c6d6"
            font.pixelSize:14;fontSizeMode:Text.FixedSize;text:stage.help
        }
        A.Chip {
            id:preview
            visible:!stage.failed&&!stage.visit&&(!stage.rhythm||stage.width>=640)
            anchors.right:wake.visible?wake.left:rhythmItem.visible?rhythmItem.left:parent.right
            anchors.rightMargin:wake.visible||rhythmItem.visible?8:0
            y:board.roomy?12:0;text:"Preview homes";accent:"#ffda86"
            onClicked:{
                stage.visit="cabin"
                choices.itemAt(0).forceActiveFocus(focusReason)
            }
        }
        Row {
            visible:!!stage.visit
            anchors.horizontalCenter:parent.horizontalCenter;spacing:stage.width<340?2:6
            // Keep the way back clear of the desktop switch, even on a double click.
            A.Chip {
                text:"‹ Back";Accessible.name:"Back";quiet:true;size:stage.width<340?12:13
                width:implicitWidth-10
                onClicked:{stage.visit="";preview.forceActiveFocus(focusReason)}
            }
            Item {width:stage.width<340?2:6;height:1}
            Repeater {
                id:choices
                model:Object.keys(stage.homes)
                A.Chip {
                    required property string modelData
                    text:stage.homes[modelData];size:stage.width<340?12:13
                    picked:stage.visit===modelData;accent:"#ffda86"
                    onClicked:stage.visit=modelData
                }
            }
        }
        A.Chip {
            id:wake
            visible:!stage.visit&&stage.off&&stage.act!=="enabled"&&!stage.rhythm
            anchors.right:parent.right;y:board.roomy?12:0;height:34;primary:true;accent:"#ffda86";text:"Turn him on"
            onClicked:stage.panel.set("enabled","on")
        }
        Item {
            id:rhythmItem
            visible:!!stage.rhythm
            anchors.right:parent.right;y:2;width:Math.min(300,parent.width*.45);height:parent.height
            Rectangle {y:12;width:parent.width;height:6;radius:3;color:"#1b3046"}
            Repeater {
                model:stage.rhythm?.marks||[]
                Rectangle {required property real modelData;x:modelData*(rhythmItem.width-12);y:8;width:14;height:14;radius:7;color:"#ffda86"}
            }
            A.Label {visible:board.roomy;y:28;height:24;width:parent.width*.64;text:stage.rhythm?.note||"";font.pixelSize:13;color:"#dcebf5"}
            A.Label {visible:board.roomy;anchors.right:parent.right;y:28;height:24;width:parent.width*.34;horizontalAlignment:Text.AlignRight;text:stage.rhythm?.span||"";font.pixelSize:13;color:"#9dbccd"}
        }
    }
}
