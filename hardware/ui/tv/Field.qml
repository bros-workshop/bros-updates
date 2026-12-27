import QtQuick
import ".."

Item {
    id: field
    required property var owner
    readonly property var box: owner.box
    readonly property color accent: owner.colors[owner.edge]
    readonly property real k: Math.max(.7,Math.min(width/1280,height/720,1.45))
    Rectangle { anchors.fill: parent; color: "#050a13" }
    Canvas {
        anchors.fill: parent
        readonly property var redraw: [width,height,field.owner.edges,field.owner.edge]
        onRedrawChanged: requestPaint()
        onAvailableChanged: requestPaint()
        onPaint: {
            const c = getContext("2d"), k = field.k, r = field.box
            c.reset()
            const l=r.x, t=r.y, w=r.width, h=r.height
            const glow=c.createRadialGradient(width/2,height/2,0,width/2,height/2,width*.62)
            glow.addColorStop(0,"#1b3651");glow.addColorStop(1,"#091726")
            c.fillStyle=glow; c.fillRect(l,t,w,h)
            function line(x,y,x1,y1,color,weight) {
                c.strokeStyle=color; c.lineWidth=weight
                c.beginPath();c.moveTo(x,y);c.lineTo(x1,y1);c.stroke()
            }
            const gap=Math.round(32*k)
            for(let x=Math.round(width/2)%gap;x<width;x+=gap)
                line(x+.5,0,x+.5,height,"rgba(115,176,219,.08)",1)
            for(let y=Math.round(height/2)%gap;y<height;y+=gap)
                line(0,y+.5,width,y+.5,"rgba(115,176,219,.08)",1)
            c.fillStyle="rgba(148,214,248,.3)"
            for(let x=Math.round(width/2)%gap;x<width;x+=gap)
                for(let y=Math.round(height/2)%gap;y<height;y+=gap) c.fillRect(x,y,1.5,1.5)
            c.save()
            c.beginPath();c.rect(0,0,width,t);c.rect(0,t,l,h);c.rect(l+w,t,width-l-w,h);c.rect(0,t+h,width,height-t-h);c.clip()
            for(let x=-height;x<width;x+=Math.round(17*k))
                line(x,height,x+height,0,"rgba(100,145,197,.09)",2)
            c.restore()
            for(let i=0;i<4;i++) {
                c.save()
                c.translate(i>1?l+w:l,i===0||i===3?t+h:t)
                c.rotate((i-1)*Math.PI/2)
                const len=i%2?w:h, tone=field.owner.colors[i], hot=field.owner.edge===i
                c.fillStyle=tone
                for(let n=4;n>0;n--) {
                    c.globalAlpha=(hot?.055:.032)*(5-n)
                    c.fillRect(0,0,len,Math.round(k*(2+n*5)))
                }
                c.globalAlpha=1
                c.fillRect(0,0,len,Math.max(3,Math.round(k*(hot?6:4))))
                c.fillStyle=hot?"#ffffff":"#e4faff"
                c.fillRect(0,0,len,2)
                c.fillStyle=tone
                for(let n=1;n<40;n++) c.fillRect(Math.round(n*len/40),4,n%5===0?2:1,(n%5===0?13:5)*k)
                c.restore()
            }
            for(let i=0;i<4;i++) {
                c.save()
                c.translate(i%2?l+w:l,i>1?t+h:t)
                c.scale(i%2?-1:1,i>1?-1:1)
                c.fillStyle="#ffffff"
                c.fillRect(0,0,36*k,6*k);c.fillRect(0,0,6*k,36*k)
                c.fillStyle="#ffe472"
                c.fillRect(11*k,11*k,11*k,11*k)
                c.restore()
            }
        }
    }
    Repeater {
        model: 4
        delegate: Item {
            id: rail
            required property int index
            readonly property bool horizontal: index%2===1
            readonly property real mid: (horizontal ? field.box.width : field.box.height)/2
            readonly property bool chosen: field.owner.edge === index
            readonly property color tone: field.owner.colors[index]
            readonly property real band: Math.round(42*field.k)
            x: field.box.x+(index===2?field.box.width-band:0)
            y: field.box.y+(index===3?field.box.height-band:0)
            width: horizontal ? field.box.width : band
            height: horizontal ? band : field.box.height
            Rectangle {
                id: grip
                objectName: "grip-"+rail.index
                anchors.centerIn: parent
                width: rail.horizontal?94*field.k:36*field.k
                height: rail.horizontal?36*field.k:94*field.k
                radius: 5
                color: rail.chosen || drag.containsMouse ? rail.tone : "#0b1a2b"
                border.color: rail.chosen ? "white" : rail.tone
                border.width: 2
                Row {
                    anchors.centerIn: parent
                    rotation: rail.horizontal?90:0
                    spacing: 3*field.k
                    Repeater {
                        model: 3
                        Rectangle {
                            width: 3*field.k; height: 22*field.k
                            color: rail.chosen || drag.containsMouse ? "#091725" : rail.tone
                        }
                    }
                }
            }
            MouseArea {
                id: drag
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: rail.horizontal ? Qt.SizeVerCursor : Qt.SizeHorCursor
                preventStealing: true
                property real origin
                property real initial
                function coordinate(mouse) {
                    const p=mapToItem(field,mouse.x,mouse.y)
                    return rail.horizontal?p.y:p.x
                }
                onPressed: mouse=>{
                    field.owner.pick(rail.index)
                    origin=coordinate(mouse)
                    initial=field.owner.edges[rail.index]
                }
                onPositionChanged: mouse=>{
                    if(pressed) field.owner.adjust(rail.index,initial+(coordinate(mouse)-origin)*(rail.index>1?-1:1))
                }
                onWheel: event=>field.owner.adjust(rail.index,field.owner.edges[rail.index]+(event.angleDelta.y>0?1:-1))
            }
        }
    }
}
