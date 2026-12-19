import QtQuick

// Transparent stills of Fit's default and grab frames, in looks.ORDER.
Item {
    id:pointer
    required property var fields
    required property real size
    readonly property string effect:fields["mouse.effect"]?.current||"none"
    readonly property var colors:({
        plasma:["#8644ff","#fc5df4","#70efff"],hackerman:["#08794a","#55ff9c","#ceffb4"],
        dryice:["#6395f5","#a9f4ff","#ffffff"],hellfire:["#fa2e26","#ff7f34","#ffdf55"],
        adhd:["#eb4988","#ff6b40","#ffde61"],zalgo:["#ff56d6","#9068ff","#6cfcff"],
        sakura:["#ff81d3","#ffaccf","#fff0fb"]
    })
    Canvas {
        id:trail
        anchors.fill:parent
        visible:!!pointer.colors[pointer.effect]
        onWidthChanged:requestPaint()
        onHeightChanged:requestPaint()
        Connections {target:pointer;function onEffectChanged(){trail.requestPaint()}}
        onPaint:{
            const c=getContext("2d"), effect=pointer.effect, inks=pointer.colors[effect]
            c.reset()
            if(!inks)return
            const end=width-pointer.size*.74
            for(let i=0;i<17;i++){
                const t=i/16,x=6+(end-6)*t,y=height*(.82-.55*t*(2-t))
                const r=(.8+3.5*t)*Math.min(1,height/48)
                c.globalAlpha=.25+.75*t
                const ink=inks[Math.floor(t*2.9)]
                c.fillStyle=ink
                if(effect==="hackerman"||effect==="zalgo"||effect==="adhd"){
                    if(effect==="hackerman")c.fillRect(x,y,2,4+r*(2+i%4))
                    else c.fillRect(x,y+(i%4)*4,r*4,2)
                }else{
                    const light=c.createRadialGradient(x,y,0,x,y,r*5)
                    light.addColorStop(0,ink);light.addColorStop(1,"transparent")
                    c.fillStyle=light
                    c.fillRect(x-r*5,y-r*5,r*10,r*10)
                    c.fillStyle=ink;c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill()
                }
            }
        }
    }
    Image {
        readonly property var looks:["rainbow","deck","neon","pink","chrome","phosphor","brimstone","ice","crosstalk"]
        readonly property int look:looks.indexOf(pointer.fields["fit.look"]?.current)
        visible:look>=0
        width:pointer.size;height:width;x:parent.width-width;y:parent.height*.27-height*.18
        source:"cursors.png";mipmap:true
        sourceClipRect:Qt.rect(96*Math.max(0,look),pointer.fields["fit.pointer"]?.current==="hand"?96:0,96,96)
        mirror:pointer.fields["fit.stance"]?.current==="goofy"
    }
}
