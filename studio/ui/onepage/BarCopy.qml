import QtQuick
import Quickshell
import Quickshell.Wayland
import "../adaptive" as A

// Parts of the real bar, large. They are cut from a copy of the screen, so there is nothing here that could look
// different from the bar. A copy is taken after each change, for as long as the bar is moving, and with every second beat
// of the meters.
Item {
    id:copy
    required property var panel
    // Which parts, one under the other: "left" or "right" for the ends, or a part's name ("this|that" is the first of
    // them the bar has, or else the last). `deep` is how much of the screen's top each shows.
    property var parts:["left"]
    // Said above it when something else stands beside it.
    property string heading:""
    property real deep:50
    // What drops out of the bar shows for a moment. The copy stays on it.
    property bool moment:false
    property int frames:15
    property real broad:240
    readonly property var screen:QsWindow.window?.screen??null
    // A fullscreen window has no bar above it to copy.
    readonly property bool possible:!!screen&&(QsWindow.window?.height??0)<screen.height-20
    readonly property bool ready:possible&&shot.hasContent
    readonly property var spots:{
        const all=panel?.fitting?.spots||{}
        return all[screen?.name]||all[""]||{}
    }
    readonly property int lines:Math.max(1,Math.min(parts.length,Math.floor(height/92)))
    // The bar shows a red dot while the screen is captured. This one does not count when the shell hears of it first
    // (topshelf/plugin/lib/sharing.luau), so nothing is copied before the owner has said so, and a long copy says so again
    // twice a second. The owner waits two seconds before it counts a copy it has not heard of again.
    property int due:0
    property int want:0
    property bool told:false
    property bool asking:false
    function take(count) {
        if(!visible||!possible){told=false;due=0;return}
        if(due){due=Math.max(due,count);return}
        want=Math.max(want,count)
        tell()
    }
    function tell() {
        if(asking)return
        asking=true
        panel.fitting.ask({copies:true},reply=>{
            asking=false
            told=reply.ok&&visible&&possible
            due=told?Math.max(due,want):0
            want=0
        })
    }
    onFramesChanged:take(frames)
    onVisibleChanged:take(frames)
    onPossibleChanged:take(frames)
    Connections {
        target:copy.panel?.fitting??null
        function onDid(line){if(!line.copies)copy.take(copy.frames)}
    }
    Timer {running:copy.visible&&copy.due>0;interval:32;repeat:true;onTriggered:{
        copy.due--
        shot.captureFrame()
        if(copy.due&&copy.due%15===0)copy.tell()
    }}
    Timer {
        running:copy.visible&&copy.possible&&!copy.due&&!copy.moment&&Qt.application.state===Qt.ApplicationActive
        interval:2000;repeat:true;onTriggered:copy.take(1)
    }
    ScreencopyView {
        id:shot;visible:false
        captureSource:copy.told&&copy.visible&&copy.possible?copy.screen:null
        width:copy.screen?.width??1;height:copy.screen?.height??1
    }
    Repeater {
        model:copy.lines
        Item {
            id:row
            required property int index
            readonly property var names:copy.parts[index].split("|")
            readonly property string part:names.find(p=>copy.spots[p])||names[names.length-1]
            readonly property string says:copy.lines>1?({left:"Left end",right:"Right end"})[part]||"":copy.heading
            readonly property real title:says?24:0
            readonly property real share:copy.height/copy.lines
            readonly property real least:Math.max(copy.lines>1?290:copy.broad,(copy.spots[part]?.[2]??0)+24)
            // A card has to be there whole. Of the bar, the part in the middle is enough.
            readonly property real zoom:Math.min(2.2,Math.max(copy.moment?.4:1,Math.min(width/least,(share-title)/copy.deep)))
            readonly property real wide:width/zoom
            // The part is in the middle of its picture, unless the bar ends before that.
            readonly property real start:{
                const at=copy.spots[part],all=shot.width
                if(!at)return part==="right"?all-wide:part==="center"?(all-wide)/2:0
                const x=at[0]==="start"?at[1]:at[0]==="end"?all-at[1]:all/2+at[1]
                return Math.max(0,Math.min(all-wide,x-wide/2))
            }
            width:copy.width;height:title+copy.deep*zoom
            y:index*share+(share-height)/2
            A.Label {
                visible:row.title>0;height:24;font.pixelSize:14;font.weight:Font.DemiBold;style:Text.Outline;styleColor:"#10172e"
                text:row.says
            }
            Rectangle {anchors.fill:cut;radius:5;color:"#111019"}
            ShaderEffectSource {
                id:cut
                y:row.title;width:row.width;height:copy.deep*row.zoom
                sourceItem:shot;visible:copy.ready
                sourceRect:Qt.rect(row.start,0,row.wide,copy.deep)
            }
        }
    }
}
