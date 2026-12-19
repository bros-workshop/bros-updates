import QtQuick

// The lit glass sits behind the work. The preview itself is never tinted.
Canvas {
    id:glass
    property color edge:"#5eeae8"
    property color side:"#bc90ff"
    property bool beam:false
    onEdgeChanged:requestPaint()
    onSideChanged:requestPaint()
    onWidthChanged:requestPaint()
    onHeightChanged:requestPaint()
    onPaint:{
        const c=getContext("2d"),w=width,h=height
        c.reset()
        if(w<2||h<2)return
        function light(x,y,r,color,alpha) {
            const fade=c.createRadialGradient(x,y,0,x,y,r)
            fade.addColorStop(0,Qt.alpha(color,alpha));fade.addColorStop(1,Qt.alpha(color,0))
            c.fillStyle=fade;c.fillRect(0,0,w,h)
        }
        function facet(points,color,alpha) {
            c.beginPath()
            c.moveTo(points[0]*w,points[1]*h)
            for(let i=2;i<points.length;i+=2)c.lineTo(points[i]*w,points[i+1]*h)
            c.closePath();c.fillStyle=Qt.alpha(color,alpha);c.fill()
        }
        light(0,h*0.08,Math.max(h*1.15,w*0.51),edge,beam?0.20:0.105)
        light(w,h,Math.max(h*0.97,w*0.35),side,beam?0.20:0.09)
        if(beam) {
            facet([0.45,1,0.76,0,0.86,0,0.61,1],edge,0.035)
            facet([0.66,1,0.83,0.19,1,0.76,1,1],side,0.08)
            facet([0.84,0.19,1,0,0.99,0.71],side,0.061)
            facet([0.76,1,0.99,0.74,1,0.75,1,1],edge,0.065)
            const beamLine=c.createLinearGradient(0,0,w,0)
            beamLine.addColorStop(0,Qt.alpha(edge,0.84));beamLine.addColorStop(0.64,Qt.alpha(side,0.18));beamLine.addColorStop(1,Qt.alpha(side,0))
            c.fillStyle=beamLine;c.fillRect(0,0,w,1)
            c.fillStyle=Qt.alpha("#9bdbff",0.028)
            for(let y=3;y<h;y+=4)c.fillRect(w*0.7,y,w*0.3,1)
        } else {
            facet([0,0,0.37,0,0.09,0.83],edge,0.017)
            facet([0.15,0,0.305,0,0,0.44],edge,0.024)
            facet([0.66,0,1,0,0.9,0.38],side,0.028)
            facet([0.88,0,1,0.33,1,0.57,0.82,0.24],side,0.022)
        }
    }
}
