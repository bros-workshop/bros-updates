import QtQuick

// Scale-independent line drawings. The audio meter follows the real output level, and the clock its time.
Canvas {
    id: icon
    property string name
    property color accent: "#60eae4"
    property real level: -1
    property bool active: true
    property bool crossed: false
    property bool poster: false
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onNameChanged: requestPaint()
    onAccentChanged: requestPaint()
    onLevelChanged: requestPaint()
    onActiveChanged: requestPaint()
    onCrossedChanged: requestPaint()
    onPosterChanged: requestPaint()
    onPaint: {
        const c = getContext("2d")
        c.reset()
        const side = Math.min(width, height)
        if (side < 1) return
        const tint = active ? accent : "#8796b3", pale = active ? "#e5ffff" : "#b7c4db"
        const unit = side / 100, half = width / 2 / unit
        const pen = poster ? 4 : 6
        c.translate(width / 2, height / 2); c.scale(unit, unit)
        c.lineCap = "round"; c.lineJoin = "round"
        function line(points, color, weight) {
            c.beginPath(); c.moveTo(points[0], points[1])
            for (let i=2; i<points.length; i+=2) c.lineTo(points[i],points[i+1])
            c.strokeStyle = color || tint; c.lineWidth = weight || pen; c.stroke()
        }
        function arc(x,y,r,a,b,col,size) {
            c.beginPath(); c.arc(x,y,r,Math.PI*a,Math.PI*b,false)
            c.strokeStyle=col || tint; c.lineWidth=size || pen; c.stroke()
        }
        function dot(x,y,r,col) {
            c.beginPath(); c.arc(x,y,r,0,Math.PI*2,false); c.fillStyle=col || tint; c.fill()
        }
        if (poster && active) {
            const glow = c.createRadialGradient(0,0,1,0,0,65)
            glow.addColorStop(0,Qt.alpha(tint,.33)); glow.addColorStop(1,Qt.alpha(tint,0))
            c.fillStyle=glow; c.fillRect(-half,-50,2*half,100)
            for (let n=-42; n<=44; n+=4) line([-half+8,n,half-8,n],Qt.alpha(tint,.055),.9)
            for (let s of [-1,1]) {
                line([s*(half-8),5,s*(half-22),5,s*(half-29),-2,s*45,-2],Qt.alpha(tint,.25),1)
                dot(s*45,-2,1.8,Qt.alpha(tint,.7))
            }
            c.shadowBlur = 7; c.shadowColor = Qt.alpha(tint,.67)
        }
        switch(name) {
        case "wifi":
        case "roam":
            for (let r of [62,44,26]) arc(0,29,r,1.27,1.73,tint,pen+1)
            dot(0,26,6,pale)
            if (crossed) line([-32,-36,32,35],pale)
            break
        case "bluetooth":
            line([-24,-21,19,17,-3,38,-3,-38,19,-17,-24,21],pale,pen+1)
            arc(-4,0,36,-.20,.20); arc(-4,0,45,-.25,.25,tint,2.1)
            if (crossed) line([-35,-36,33,34],pale)
            break
        case "mixer":
            for (let i=0; i<13; ++i) {
                const x=(i-6)*6.5, h=[6,13,23,12,5,22,37,26,9,16,28,14,6][i]
                const fill = !active ? "#788ba6" : level < 0 ? tint : i < level * .13 ? (i < 6 ? "#70e5ff" : tint) : "#43536f"
                line([x,-h,x,h],fill,3.8)
            }
            break
        case "hardware":
            line([-20,19,-36,19,-36,-27,23,-27,23,-12]);line([-28,-18,14,-18],pale,2)
            line([16,-6,36,-6,36,29,16,29,16,-6]);dot(26,21,2.6,pale)
            line([-25,12,3,12,8,32,-32,32,-25,12],pale);line([-20,22,0,22],tint,2.5)
            break
        case "caps":
            line([-33,-4,0,-38,33,-4,16,-4,16,15,-16,15,-16,-4,-33,-4]);line([-16,31,16,31],pale)
            break
        case "shortcuts":
        case "keyboard":
            line([-42,-24,42,-24,42,25,-42,25,-42,-24])
            for (let i=-2;i<=2;++i) { dot(i*13,-11,2.9,pale);dot(i*13,0,2.9) }
            line([-16,13,16,13],pale,5)
            break
        case "privacy":
            line([0,-39,32,-27,27,10,18,26,0,37,-18,26,-27,10,-32,-27,0,-39])
            line([-14,-1,-3,10,16,-11],pale)
            break
        case "password":
            arc(0,-7,19,1,2);line([-29,-7,29,-7,29,31,-29,31,-29,-7])
            line([0,6,0,18],pale);break
        case "home-base":  // home, and the network it is on
            for (let r of [35,49]) arc(0,13,r,1.32,1.68,pale,4)
            line([-31,14,0,-11,31,14]);line([-22,8,-22,37,22,37,22,8])
            line([-9,23,8,23],pale,4);line([2,17,8,23,2,29],pale,4);break
        case "updates":
            arc(0,0,33,-.20,1.65);line([19,-40,21,-23,5,-22],pale)
            line([0,-16,0,14,-10,4,0,14,10,4]);break
        case "saving":
            line([-33,-22,-33,24,28,24,28,-22,-33,-22]);line([40,-7,40,7])
            line([3,-32,-14,5,11,0,-3,31],pale);break
        case "report":
            arc(0,0,20,.7,1.3);arc(0,0,20,-.3,.3)
            arc(0,0,36,.7,1.3);arc(0,0,36,-.3,.3)
            dot(0,0,6,pale);line([0,0,0,32,-11,32,11,32],pale);break
        case "peek":  // an eye on a file
            line([-38,0,-22,-17,0,-24,22,-17,38,0,22,17,0,24,-22,17,-38,0]);arc(0,0,11,0,2,pale);dot(0,0,4,pale);break
        case "speakeasy":  // a text cursor, with a voice beside it
            line([-9,-32,0,-26,9,-32],pale);line([0,-26,0,26],pale);line([-9,32,0,26,9,32],pale)
            for (const [x,y] of [[16,9],[25,18],[34,7]]) { line([x,-y,x,y]);line([-x,-y,-x,y]) }
            break
        case "highfive":  // an open palm
            line([-25,2,-17,26,-9,35,13,35,23,20,24,-14],pale);line([-25,2,-34,-10],pale)
            for (const [x,y] of [[-15,-25],[-2,-33],[11,-29]]) line([x,2,x,y])
            break
        case "launcher":
            for (const x of [-20, 20]) for (const y of [-20,20]) dot(x,y,13)
            break
        case "osd":
            line([-38,-26,38,-26,38,24,-38,24,-38,-26])
            line([-14,35,14,35],pale)
            line([5,-11,24,-11],pale)
            break
        case "notifications":  // the ones that came before, behind the newest
            line([-36,-8,36,-8,36,30,-36,30,-36,-8]);line([-26,-22,26,-22]);line([-15,-35,15,-35],tint,4)
            line([-21,6,3,6],pale);line([-21,18,17,18],pale,4);break
        case "notices":
            line([-31,21,-22,8,-22,-14,-11,-28,11,-28,22,-14,22,8,31,21,-31,21])
            arc(0,24,10,0,1,pale);dot(0,-35,4);break
        case "fit":
        case "mouse":
            arc(0,-11,24,1,2);arc(0,11,24,0,1)
            line([-24,-12,-24,12]);line([24,-12,24,12]);line([0,-34,0,-10],pale)
            break
        case "clock":
            arc(0,0,34,0,2)
            for (let i=0;i<4;++i) {
                const a=Math.PI*i/2
                line([Math.cos(a)*25,Math.sin(a)*25,Math.cos(a)*27,Math.sin(a)*27],tint,4)
            }
            // With a level, the minutes since midnight. Ten past ten without one.
            const m = level < 0 ? 610 : level, hour = Math.PI*(m/360-.5), minute = Math.PI*(m/30-.5)
            line([Math.cos(hour)*13,Math.sin(hour)*13,0,0,Math.cos(minute)*20,Math.sin(minute)*20],pale);break
        case "zone":
            arc(0,0,34,0,2);line([0,-21,0,1,15,12],pale);break
        case "bruddy":
            arc(0,0,31,0,2);line([-10,-6,-10,4],pale);line([10,-6,10,4],pale)
            line([-10,17,0,21,10,17],pale,4);break
        case "afterglow":
            arc(0,8,26,1,2);line([-40,12,40,12],pale);line([-28,24,28,24]);line([-13,34,13,34])
            for (let i=0;i<=4;++i) {
                const a=Math.PI*i/4
                line([Math.cos(a)*35,8-Math.sin(a)*35,Math.cos(a)*43,8-Math.sin(a)*43],tint,4)
            }
            break
        case "boombox":
            line([-40,-14,40,-14,40,28,-40,28,-40,-14]);arc(-20,7,11,0,2,pale);arc(20,7,11,0,2,pale)
            line([-26,-15,-20,-34,20,-34,26,-15],tint,4);break
        case "arcade":
            line([-24,31,24,31,24,18,-24,18,-24,31]);line([0,17,0,-14],pale);dot(0,-24,10);dot(15,8,3,pale);break
        case "bigbro":
            line([0,-38,31,0,0,38,-31,0,0,-38]);line([-31,0,31,0],tint,2.5);line([0,-38,-10,0,0,38,10,0,0,-38],pale,2.5);break
        case "drip":
            c.beginPath();c.moveTo(0,-36);c.bezierCurveTo(30,-2,26,34,0,34);c.bezierCurveTo(-26,34,-30,-2,0,-36)
            c.strokeStyle=tint;c.lineWidth=pen;c.stroke();arc(-1,12,12,.5,.95,pale,4);break
        case "motion":
            for (const [y,w] of [[-20,26],[0,38],[20,18]]) line([-w,y,w-12,y],y ? tint : pale)
            dot(26,-20,5,pale);dot(36,0,6);dot(18,20,5,pale);break
        case "studio":
        case "@studio":
            line([-36,-22,36,-22],pale,4);dot(-12,-22,8);line([-36,2,36,2],pale,4);dot(18,2,8)
            line([-36,26,36,26],pale,4);dot(-22,26,8);break
        case "boot":
            arc(0,3,31,-.36,1.36);line([0,-36,0,-3],pale);break
        case "apps":
            for (const x of [-19, 19]) for (const y of [-19,19])
                line([x-12,y-12,x+12,y-12,x+12,y+12,x-12,y+12,x-12,y-12],x>0&&y>0?pale:tint);break
        case "backpack":
            line([-26,34,-26,-8,-16,-24,16,-24,26,-8,26,34,-26,34]);arc(0,-26,10,1,2,pale,4)
            line([-14,34,-14,10,14,10,14,34],pale,4);break
        case "walkthrough":
            line([-34,28,-14,28,-14,8,8,8,8,-12,30,-12]);line([18,-26,34,-12,18,2],pale);break
        case "lift":
            arc(0,10,34,1,2);line([0,10,20,-14],pale);dot(0,10,5);break
        case "search":
            arc(-8,-8,24,0,2);line([10,10,32,32]);break
        default:
            line([-34,18,-2,-23,30,18,-34,18]);line([-38,31,34,31],pale)
        }
    }
}
