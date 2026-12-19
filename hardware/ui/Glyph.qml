import QtQuick

Canvas {
    id: icon
    required property string symbol
    property color tint: "#68e9fb"
    Accessible.ignored: true
    onSymbolChanged: requestPaint()
    onTintChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    // A Loader or a hidden page can finish layout before its Canvas is drawable.
    onAvailableChanged: if (available) requestPaint()
    onVisibleChanged: if (visible) requestPaint()
    onPaint: {
        const c=getContext("2d")
        c.reset()
        if (width<1||height<1)return
        c.scale(width/32,height/32)
        c.strokeStyle=tint; c.fillStyle=tint; c.lineWidth=2.45
        c.lineCap="round"; c.lineJoin="round"
        function line(a) {
            c.beginPath(); c.moveTo(a[0],a[1])
            for(let i=2;i<a.length;i+=2)c.lineTo(a[i],a[i+1])
            c.stroke()
        }
        if(symbol==="wifi") {
            for(const r of [7,13,19]){
                c.beginPath(); c.arc(16,26,r,-2.35,-.79); c.stroke()
            }
            c.beginPath(); c.arc(16,26,2.2,0,Math.PI*2); c.fill()
        } else if(symbol==="ethernet"){
            line([5,8,27,8,27,22,21,22,21,26,11,26,11,22,5,22,5,8])
            for(const x of [10,14,18,22])line([x,9,x,14])
        } else if(symbol==="bluetooth") {
            line([8,9,23,23,16,29,16,3,23,9,8,23])
        } else if(symbol==="keyboard") {
            line([2,8,30,8,30,24,2,24,2,8])
            c.lineWidth=1.6
            for(const y of [12,16]) for(let x=6;x<=26;x+=4)line([x,y,x+.6,y])
            line([10,20,22,20])
        } else if(symbol==="power") {
            line([11,4,11,11]);line([21,4,21,11]);line([16,21,16,28])
            line([7,11,25,11,25,17,21,21,11,21,7,17,7,11])
        } else if(symbol==="battery") {
            line([3,10,26,10,26,22,3,22,3,10]);line([29,14,29,18])
            line([8,16,12,16]);line([18,16,22,16]);line([20,14,20,18])
        } else if(symbol==="drive") {
            line([8,6,24,6,29,20,29,26,3,26,3,20,8,6]);line([3,20,29,20])
            line([8,23,12,23])
        } else if(symbol==="video") {
            line([3,9,21,9,21,23,3,23,3,9]);line([21,14,29,10,29,22,21,18])
        } else if(symbol==="controller") {
            line([8,10,24,10,27,13,30,24,26,26,20,20,12,20,6,26,2,24,5,13,8,10])
            line([8,15,12,15]);line([10,13,10,17]);line([21,16,21.1,16]);line([24,14,24.1,14])
        } else if(symbol==="touchpad"||symbol==="touchscreen") {
            line([4,5,28,5,28,27,4,27,4,5]);line([4,21,28,21]);line([16,21,16,27])
        } else if(symbol==="stylus") {
            line([5,27,7,20,22,5,27,10,12,25,5,27]);line([18,9,23,14])
        } else if(symbol==="screen") {
            line([3,6,29,6,29,22,3,22,3,6]);line([16,22,16,27]);line([11,27,21,27])
        } else if(symbol==="sound") {
            line([4,12,10,12,17,6,17,26,10,20,4,20,4,12])
            for(const r of [6,11]){
                c.beginPath();c.arc(17,16,r,-.83,.83);c.stroke()
            }
        } else if(symbol==="arrow") {
            line([12,7,21,16,12,25])
        } else {
            line([7,7,25,7,25,25,7,25,7,7]);line([12,12,20,12,20,20,12,20,12,12])
            for (const x of [11,16,21]) {
                line([x,3,x,7]);line([x,25,x,29]);line([3,x,7,x]);line([25,x,29,x])
            }
        }
    }
}
