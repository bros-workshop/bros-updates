import QtQuick

// studio/share/afterglow-ramp.json contains kelvin, linear RGB and matched
// light at the whole-percent rows of Qoopa's generated afterglow_table.h.
Canvas {
    id: art
    property var curve: []
    property int warmth: 30
    property int softness: -1
    readonly property var tone: curve[warmth] || [6500,1,1,1,1]
    readonly property int kelvin: Math.round(tone[0])
    readonly property real floorLight: .20 / (.2126*tone[1] + .7152*tone[2] + .0722*tone[3])
    readonly property real light: Math.min(1,Math.max(floorLight, softness < 0 ? tone[4] :
        1-.45*Math.pow(softness/100,1.2)*Math.min(1,warmth/5)))
    onToneChanged: requestPaint()
    onLightChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    function channel(c, scale) {
        const x = c <= .04045 ? c/12.92 : Math.pow((c+.055)/1.055,2.4)
        const v = x*scale/(1+(1/light-1)*x)
        return v <= .0031308 ? v*12.92 : 1.055*Math.pow(v,1/2.4)-.055
    }
    function tint(r,g,b) { return Qt.rgba(channel(r,tone[1]),channel(g,tone[2]),channel(b,tone[3]),1) }
    onPaint: {
        const c=getContext("2d"), w=width, h=height
        c.reset()
        if (w<4 || h<4) return
        const horizon=h*.62, x=w*.68
        const sky=c.createLinearGradient(0,0,0,h)
        sky.addColorStop(0,tint(.035,.08,.22)); sky.addColorStop(.36,tint(.43,.43,.91))
        sky.addColorStop(.61,tint(1,.85,.93)); sky.addColorStop(.63,tint(.16,.43,.64))
        sky.addColorStop(1,tint(.025,.079,.19))
        c.fillStyle=sky;c.fillRect(0,0,w,h)
        const halo=c.createRadialGradient(x,horizon*.81,1,x,horizon*.81,h*.73)
        halo.addColorStop(0,tint(1,1,1));halo.addColorStop(1,"#00000000")
        c.fillStyle=halo;c.fillRect(0,0,w,horizon)
        c.fillStyle=tint(1,1,1)
        c.beginPath(); c.arc(x,horizon*.74,.14*h,0,2*Math.PI);c.fill()
        for(let j=0;j<35;++j) {
            const k=(j*47%35)/35
            c.fillRect((j*29%35)/35*w,k*h*.34,j%5===0?2:1,1)
        }
        function ridge(list,color) {
            c.beginPath();c.moveTo(0,h)
            for(let i=0;i<list.length;i+=2)c.lineTo(w*list[i],h*list[i+1])
            c.lineTo(w,h);c.closePath();c.fillStyle=color;c.fill()
        }
        for(let i=0;i<20;++i) {
            c.fillStyle=Qt.alpha(tint(1,.97,.90),.87-i/25)
            const y=horizon+i*.017*h, d=h*(.02+(i*17%13)/92)
            c.fillRect(x-d+(i%3-1)*h*.019,y,d*2,Math.max(1,h*.005))
        }
        ridge([0,.36,.11,.5,.27,.29,.43,.54,.52,.47,.62,.64,.84,.64,.94,.36,1,.44],tint(.15,.17,.41))
        c.fillStyle=sky;c.fillRect(.52*w,horizon,.34*w,h-horizon)
        for(let j=0;j<16;++j) {
            const d=h*(.02+(j*17%13)/145)
            c.fillStyle=Qt.alpha(tint(1,.99,.91),.85-j/22)
            c.fillRect(x-d+(j%3-1)*h*.019,horizon+h*(.01+j*.022),d*2,Math.max(1,h*.004))
        }
        ridge([0,.48,.14,.62,.28,.54,.47,.68,.60,.68,.49,.74,.35,.77,.57,.91,.67,1,
               .82,.89,.72,.78,.89,.66,1,.5],tint(.04,.075,.17))
        const colors=[[1,1,1],[.72,.87,.98],[.19,1,.86],[1,.65,.92],[1,.81,.35]]
        colors.forEach((rgb,j)=>{
            c.fillStyle=tint(rgb[0],rgb[1],rgb[2])
            c.fillRect(w*.044+j*w*.044,h*.82,w*.032,h*.055)
        })
    }
}
