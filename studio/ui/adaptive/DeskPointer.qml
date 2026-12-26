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
        sakura:["#ff81d3","#ffaccf","#fff0fb"],sparkles:["#ffffff","#e3ebff","#ffffff"],fairydust:["#9e5e1a","#ffb847","#fff2c7"],
        blackhole:["#ffb02e","#ffe2a0","#5c6cff"]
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
            if(effect==="blackhole"){
                // Lines of light bend round a dark disc beside the pointer.
                const R=Math.min(height*.2,end*.2),X=Math.max(R*2.4,end-R*1.5),Y=height*.46
                c.lineWidth=Math.max(1,R*.1)
                for(const i of [-2.5,-1.5,-.5,.5,1.5,2.5]){
                    c.strokeStyle=inks[Math.abs(i)===1.5?1:0];c.beginPath()
                    for(let x=0;x<=width;x+=3){
                        const side=Math.sign(i),far=i*R*.72,d=Math.hypot(x-X,far,R*.8)
                        c.lineTo(x,Y+far+side*R*R*1.7/d*Math.exp(-d*d/(R*R*9)))
                    }
                    c.globalAlpha=.62-.16*Math.abs(i);c.stroke()
                }
                c.globalAlpha=1;c.fillStyle="#05060d";c.beginPath();c.arc(X,Y,R,0,Math.PI*2);c.fill()
                for(let i=0;i<40;i++){
                    const a=i*Math.PI/20,l=.5-.5*Math.cos(a-.5)
                    c.strokeStyle=inks[l>.7?1:0];c.globalAlpha=.35+.65*l;c.lineWidth=R*(.1+.16*l)
                    c.beginPath();c.arc(X,Y,R*1.08,a,a+Math.PI/18);c.stroke()
                }
                return
            }
            for(let i=0;i<17;i++){
                const t=i/16,x=6+(end-6)*t,y=height*(.82-.55*t*(2-t))
                const r=(.8+3.5*t)*Math.min(1,height/48)
                c.globalAlpha=.25+.75*t
                const ink=inks[Math.floor(t*2.9)]
                c.fillStyle=ink
                if(effect==="hackerman"||effect==="zalgo"||effect==="adhd"){
                    if(effect==="hackerman")c.fillRect(x,y,2,4+r*(2+i%4))
                    else c.fillRect(x,y+(i%4)*4,r*4,2)
                }else if(effect==="sparkles"){
                    // Four thin points around a bright middle, a big one now and then.
                    const s=Math.min(1,height/48)*(i%5===3?9:i%2?3:4.5),sx=x+(i*7%5-2)*2,sy=y+(i*5%7-3)*1.6
                    c.fillStyle=ink;c.beginPath();c.moveTo(sx,sy-s)
                    for(const [px,py] of [[s*.66,0],[0,s],[-s*.66,0],[0,-s]])c.quadraticCurveTo(sx,sy,sx+px,sy+py)
                    c.fill()
                }else if(effect==="fairydust"){
                    for(let k=0;k<5;k++){
                        const n=(i*5+k)*2.4,off=((i*5+k)*29%17/17)*height*(.06+.17*t)
                        c.fillStyle=inks[(i+k*2)%3];c.beginPath()
                        c.arc(x+off*Math.cos(n),y+off*Math.sin(n),(k%5?.55:1.1)+.5*t,0,Math.PI*2);c.fill()
                    }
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
        readonly property var looks:["rainbow","deck","neon","pink","chrome","phosphor","brimstone","ice","crosstalk","twotone"]
        readonly property int look:looks.indexOf(pointer.fields["fit.look"]?.current)
        visible:look>=0
        width:pointer.size;height:width;x:parent.width-width;y:parent.height*.27-height*.18
        source:"cursors.png";mipmap:true
        sourceClipRect:Qt.rect(96*Math.max(0,look),pointer.fields["fit.pointer"]?.current==="hand"?96:0,96,96)
        mirror:pointer.fields["fit.stance"]?.current==="goofy"
    }
}
