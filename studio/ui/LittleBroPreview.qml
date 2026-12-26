import QtQuick
import Quickshell.Io
import "adaptive" as A

Item {
    id:scene
    required property var controls
    function choice(key){
        return controls.inspected?.key===key?controls.inspected.value:controls.value(key)
    }
    readonly property bool beside:height<310&&width>=310
    readonly property string appearance:JSON.stringify({
        deck:controls.app.ridingDeck.name, head:controls.value("head"),
        body:controls.value("body"), more_skater:controls.value("more_skater"),
        build:controls.value("build"), costume:choice("costume")||"none", hat:choice("hat")===true, talk:choice("talk"),
        style:choice("bubble_style"), name:controls.value("speaker_name")!==false, calm:calm, beside:beside
    })
    readonly property string wandering:controls.value("wandering")||"off"
    readonly property bool calm:controls.app.calm||controls.value("motion")==="reduced"
    readonly property real size:Number(controls.value("height")||72)
    readonly property real distance:wandering==="lot"?.29:wandering==="little"?.105:0
    property var sample:({})
    readonly property bool speaking:!!sample.frames
    property int step:0
    property double started:0
    function play(){
        if(!speaking)return
        if(calm){fade.restart();return}
        started=Date.now()
        step=0
        advance.restart()
    }
    Timer {
        id:advance
        interval:Math.max(1,(scene.sample.times?.[scene.step+1]||0)-(Date.now()-scene.started))
        onTriggered:{
            const elapsed=Date.now()-scene.started
            while(scene.step+1<scene.sample.times.length&&scene.sample.times[scene.step+1]<=elapsed)
                scene.step++
            if(scene.step+1<scene.sample.times.length)restart()
        }
    }
    property string sent:""
    property bool waiting:false
    property bool failed:false
    function updateImage(){
        if(!worker.running||waiting||sent===appearance)return
        sent=appearance
        waiting=true
        worker.write(sent+"\n")
    }
    onAppearanceChanged:request.restart()
    Timer {id:request;interval:35;onTriggered:scene.updateImage()}
    Process {
        id:worker
        command:["python3","-IB",scene.controls.app.rootPath+"/bruddy/tools/figure-previews.py","--studio"]
        stdinEnabled:true
        running:true
        onStarted:scene.updateImage()
        onExited:scene.failed=true
        stdout:SplitParser {
            onRead:data=>{
                if(data.startsWith("{")){
                    advance.stop()
                    scene.sample=JSON.parse(data)
                    scene.step=(scene.sample.frames?.length||1)-1
                    return
                }
                scene.waiting=false
                if(data.startsWith("data:"))pet.source=data
                else scene.failed=true
                scene.updateImage()
            }
        }
    }
    Image {
        anchors.fill:parent
        source:scene.controls.app.ridingDeck.wallpaper?scene.controls.app.localUrl(scene.controls.app.ridingDeck.wallpaper):""
        fillMode:Image.PreserveAspectCrop
        sourceSize.width:900
        opacity:.35
        asynchronous:true
    }
    A.Label {
        width:parent.width-(scene.speaking?144:10);height:28;x:10;color:"#91d8e4";font.pixelSize:14
        text:scene.controls.value("enabled")==="on"?"Desktop preview":"Preview  ·  Desktop off"
    }
    // One app filling the screen, the way the desktop looks in use.
    Rectangle {
        id:window
        visible:scene.height>310
        x:10;y:34;width:parent.width-20;height:parent.height-44
        color:"#101c32";radius:8;border.color:"#364f67"
        Column {
            x:26;y:28;spacing:22
            Repeater {
                model:[.34,.52,.27]
                Row {
                    spacing:12
                    Rectangle {width:26;height:26;radius:13;color:"#2b4660"}
                    Column {
                        anchors.verticalCenter:parent.verticalCenter;spacing:7
                        Rectangle {width:window.width*.12;height:5;radius:3;color:"#35506b"}
                        Rectangle {width:window.width*modelData;height:6;radius:3;color:"#243550"}
                    }
                }
            }
        }
        Rectangle {
            x:20;width:parent.width-40;height:46;y:parent.height-height-18
            radius:10;color:"#192a42"
        }
    }
    Rectangle {
        id:rail
        width:window.visible?window.width-60:parent.width*.88;x:(parent.width-width)/2
        y:window.visible?window.y+window.height-66:parent.height-7
        height:3;color:"#335863";radius:2
        Rectangle {
            anchors.centerIn:parent;height:4;radius:2;color:"#72e0cf"
            width:Math.max(10,scene.width*scene.distance*2)
        }
    }
    Image {
        id:saying
        visible:scene.speaking
        source:scene.sample.frames?.[scene.step]||""
        cache:false
        Accessible.name:scene.sample.text||""
        readonly property real room:scene.beside?scene.width-pet.width-12:scene.width-12
        readonly property real ratio:Math.max(0,Math.min(1.3,room/(scene.sample.w||1),
            (rail.y-30)*(scene.beside?1:.60)/(scene.sample.h||1)))
        width:(scene.sample.w||0)*ratio
        height:(scene.sample.h||0)*ratio
        x:scene.beside?pet.x+pet.width*.8:pet.x+(pet.width-width)/2
        y:scene.beside?Math.max(29,pet.y+pet.height*.34-height/2):pet.y-height+pet.height*.10
        NumberAnimation on opacity {id:fade;running:false;from:0;to:1;duration:120}
    }
    A.Chip {
        visible:scene.speaking
        anchors.right:parent.right
        height:28;width:124;text:"Play preview"
        Accessible.name:"Play speech preview"
        onClicked:scene.play()
    }
    Image {
        id:pet
        width:Math.min(scene.size*1.5*(window.visible?1.65:1),rail.width*.40,Math.max(1,rail.y-30-(scene.beside?0:saying.height)))
        height:width*1.42/1.5
        y:rail.y-height+1
        property real progress:0
        readonly property real groupWidth:scene.beside&&scene.speaking?width*.8+saying.width:Math.max(width,saying.width)
        readonly property real travel:Math.max(0,Math.min(scene.width*scene.distance,(scene.width-groupWidth-12)/2))
        x:(scene.width-(scene.beside&&scene.speaking?groupWidth:width))/2+travel*progress
        fillMode:Image.PreserveAspectFit
        SequentialAnimation on progress {
            running:scene.visible&&!scene.calm&&scene.distance>0
            loops:Animation.Infinite
            NumberAnimation {to:1;duration:scene.wandering==="lot"?2300:1700;easing.type:Easing.InOutSine}
            NumberAnimation {to:-1;duration:scene.wandering==="lot"?4600:3400;easing.type:Easing.InOutSine}
            NumberAnimation {to:0;duration:scene.wandering==="lot"?2300:1700;easing.type:Easing.InOutSine}
        }
    }
    A.Label {
        visible:!pet.source.toString()||scene.failed
        width:parent.width;anchors.centerIn:parent;horizontalAlignment:Text.AlignHCenter
        text:scene.failed?"Preview unavailable. Reopen Little Bro to retry.":"Drawing Little Bro…"
    }
    A.Label {
        visible:window.visible&&!scene.speaking
        anchors.right:parent.right;anchors.rightMargin:12
        height:28;color:"#91d8e4";font.pixelSize:14
        text:"Wandering  ·  "+(scene.controls.fields.wandering?.choices?.find(c=>c.value===scene.wandering)?.label||"")
    }
    A.Label {
        visible:window.visible
        width:parent.width;y:rail.y+8;height:30;horizontalAlignment:Text.AlignHCenter
        color:"#a6c6da";font.pixelSize:14
        text:(scene.controls.fields.head?.choices?.find(c=>c.value===scene.controls.value("head"))?.label||"")+"   ·   "+scene.size+" px   ·   Build "+scene.controls.value("build")
    }
}
