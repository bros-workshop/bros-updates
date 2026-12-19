import QtQuick
import QtQuick.Controls

// One accessible slider. The six full-height stops share the same input surface,
// so a drag can cross the gaps without dropping the pointer or committing a value.
Slider {
    id:level
    required property var editor
    from:0;to:5;stepSize:1;snapMode:Slider.SnapAlways
    value:Number(editor.adjustment??editor.opt.current??3)
    enabled:!editor.blocked&&!!editor.opt.can_set
    activeFocusOnTab:true
    padding:0
    implicitHeight:editor.compact?62:92
    readonly property bool muted:!editor.audio?.cartridges||value===0
    readonly property int saved:editor.audio?.volume.current??-1
    readonly property color accent:muted?"#ffc092":"#66f4e1"
    readonly property var ramp:editor.app.palette?.rainbow||[]
    Accessible.role:Accessible.Slider
    Accessible.name:editor.opt.label||"Cartridge volume"
    Accessible.description:editor.cartridgeStatus+" Choose a level from 0 to 5, then select Keep."
    Accessible.onIncreaseAction:if(enabled)editor.step(1)
    Accessible.onDecreaseAction:if(enabled)editor.step(-1)
    onMoved:editor.change(Math.round(value))
    Keys.onPressed:event=>{
        if(event.key===Qt.Key_Home||event.key===Qt.Key_End){
            editor.change(event.key===Qt.Key_Home?0:5)
            event.accepted=true
        }
    }
    // The slider's travel is measured from the first center to the last.
    handle:Item {
        width:level.width/6;height:level.height
        x:level.visualPosition*(level.width-width)
    }
    HoverHandler {id:pointer}
    // The default Qt slider also moves on a secondary click.
    MouseArea {anchors.fill:parent;acceptedButtons:Qt.RightButton|Qt.MiddleButton}
    background:Item {
        // A single cut-glass track, with a distinct marker at the chosen stop.
        Canvas {
            id:track
            anchors.fill:parent
            readonly property real position:level.visualPosition
            readonly property color tint:level.accent
            readonly property bool focused:level.activeFocus
            onWidthChanged:requestPaint()
            onHeightChanged:requestPaint()
            onPositionChanged:requestPaint()
            onTintChanged:requestPaint()
            onFocusedChanged:requestPaint()
            onPaint:{
                const c=getContext("2d"),w=width,h=height
                c.reset()
                if(w<12||h<12)return
                function plate(x,y,a,b,cut,fill,edge,line){
                    c.beginPath()
                    c.moveTo(x+cut,y);c.lineTo(x+a-cut,y);c.lineTo(x+a,y+cut)
                    c.lineTo(x+a,y+b-cut);c.lineTo(x+a-cut,y+b)
                    c.lineTo(x+cut,y+b);c.lineTo(x,y+b-cut);c.lineTo(x,y+cut)
                    c.closePath()
                    c.fillStyle=fill;c.fill()
                    c.strokeStyle=edge;c.lineWidth=line;c.stroke()
                }
                const glow=c.createLinearGradient(0,0,0,h)
                glow.addColorStop(0,"#1c334a");glow.addColorStop(1,"#0b1928")
                plate(1,1,w-2,h-2,11,glow,"#456781",1)
                const left=(w-w/6)*position
                plate(left+4,4,w/6-8,h-8,8,Qt.alpha(tint,.17),focused?"white":tint,focused?2.5:1.5)
                c.fillStyle=tint
                c.fillRect(left+w/12-10,3,20,3)
            }
        }
        Repeater {
            model:6
            delegate:Item {
                id:stop
                required property int index
                width:level.width/6;height:level.height
                x:(level.mirrored?5-index:index)*width
                readonly property bool chosen:index===level.value
                readonly property bool kept:index===level.saved
                readonly property bool pointed:pointer.hovered&&pointer.point.position.x>=x&&pointer.point.position.x<x+width
                Rectangle {
                    visible:stop.pointed&&!stop.chosen
                    x:8;y:7;width:parent.width-16;height:parent.height-14;radius:4
                    color:"#18aeffff"
                }
                Text {
                    anchors.horizontalCenter:parent.horizontalCenter
                    y:5;height:parent.height*.49
                    verticalAlignment:Text.AlignVCenter;text:stop.index
                    font.family:"Inter";font.pixelSize:level.editor.compact?18:23
                    font.weight:stop.chosen?Font.Bold:Font.DemiBold
                    color:stop.chosen?level.accent:"#d9e6f2"
                    Accessible.ignored:true
                }
                Text {
                    visible:stop.kept
                    x:parent.width/2+11;y:5;height:parent.height*.49
                    text:"✓";color:stop.chosen?level.accent:"#b2dadd"
                    verticalAlignment:Text.AlignVCenter;font.weight:Font.Bold;font.pixelSize:15
                    Accessible.ignored:true
                }
                // Follow the active Deck's ramp. Muting retains the selected
                // number and the saved check, but extinguishes the whole strip.
                Row {
                    x:10;y:parent.height-height-10;width:parent.width-20
                    height:parent.height*.32;spacing:2
                    Repeater {
                        model:5
                        Rectangle {
                            required property int index
                            readonly property int n:stop.index*5+index
                            readonly property var colors:level.ramp.length?level.ramp:["#34cdee","#54ebdc","#9cd68e","#ffd078","#f488b1"]
                            readonly property real at:n*(colors.length-1)/29
                            readonly property color low:colors[Math.floor(at)]
                            readonly property color high:colors[Math.ceil(at)]
                            width:(parent.width-4*parent.spacing)/5
                            height:Math.round(3+(parent.height-3)*n/29)
                            y:parent.height-height;radius:1
                            color:level.muted?"#536479":stop.index>level.value?"#314b60":Qt.tint(low,Qt.alpha(high,at-Math.floor(at)))
                        }
                    }
                }
            }
        }
    }
}
