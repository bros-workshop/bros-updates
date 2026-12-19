import QtQuick

// Cut corners, reflections and subtle scanlines confined to the illuminated zone.
Canvas {
    id: plate
    property color hue: "#61ecea"
    property bool glass: true
    property bool lit: false
    property bool focused: false
    property bool portrait: false
    property bool showcase: false
    property bool line: true
    property real artRight: width
    property real artBottom: height
    onArtRightChanged: requestPaint()
    onArtBottomChanged: requestPaint()
    onHueChanged: requestPaint()
    onLitChanged: requestPaint()
    onGlassChanged: requestPaint()
    onFocusedChanged: requestPaint()
    onPortraitChanged: requestPaint()
    onShowcaseChanged: requestPaint()
    onLineChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    // A Loader or a hidden page can finish layout before its Canvas is drawable.
    onAvailableChanged: if (available) requestPaint()
    onVisibleChanged: if (visible) requestPaint()
    onPaint: {
        const c=getContext("2d"), w=width, h=height
        c.reset()
        if (w<4 || h<4) return
        const k=glass?Math.min(showcase?24:14,h*.18):5
        const dx=focused?2:1
        function path(coords) {
            c.beginPath(); c.moveTo(coords[0], coords[1])
            for(let i=2; i<coords.length; i+=2) c.lineTo(coords[i], coords[i+1])
            c.closePath()
        }
        function facet(coords, strength) {
            path(coords)
            c.fillStyle=Qt.alpha(hue,strength)
            c.fill()
        }
        const cut=[dx,k, k,dx, w-dx,dx, w-dx,h-k, w-k,h-dx, dx,h-dx]
        c.save()
        path(cut); c.clip()
        const base=c.createLinearGradient(0,0,w,h)
        base.addColorStop(0,glass?"#111d31":"#1a2d44")
        base.addColorStop(1,lit?"#182b41":"#0c1728")
        c.fillStyle=base; c.fillRect(0,0,w,h)
        const ax=portrait?w*.5:showcase?w*.5:glass?Math.min(w*.19,73):w*.23
        const ay=portrait?h*.24:showcase?h*.37:h*.48
        const radius=showcase?Math.max(w*.58,h*.6):portrait?w*.62:Math.max(h*1.35,w*.42)
        const haze=c.createRadialGradient(ax,ay,0,ax,ay,radius)
        haze.addColorStop(0,Qt.alpha(hue,showcase?.25:lit?.21:glass?.10:.155))
        haze.addColorStop(1,Qt.alpha(hue,0))
        c.fillStyle=haze; c.fillRect(0,0,w,h)
        c.beginPath()
        c.rect(0, 0, artRight, artBottom)
        c.clip()
        if (glass) {
            facet([0,0,w*.33,0,0,h*.88],.035)
            facet([w*.77,0,w,0,w,h*.44],.052)
            facet([w*.78,h,w,h*.32,w,h],.058)
            facet([w*.92,h,w*.72,h,w,h*.77],.038)
            if(showcase) {
                facet([w*.66,0,w*.86,0,w*.36,h*.66],.034)
                facet([w*.67,h*.08,w*.26,h*.02,w*.32,h*.32],.035)
                facet([0,h*.35,w*.31,h*.54,0,h*.9],.048)
                facet([w*.84,h*.26,w*.58,h*.57,w*.99,h*.45],.032)
                c.fillStyle=Qt.alpha(hue,.045)
                for (let y=5;y<h*.57;y+=4) c.fillRect(0,y,w,1)
                const horizon=c.createLinearGradient(0,0,w,0)
                horizon.addColorStop(0,Qt.alpha(hue,0))
                horizon.addColorStop(.48,Qt.alpha(hue,.7))
                horizon.addColorStop(1,Qt.alpha(hue,0))
                c.fillStyle=horizon;c.fillRect(w*.08,h*.57,w*.84,1)
                c.fillStyle=Qt.alpha(hue,.52)
                for (const p of [[.18,.27],[.68,.19],[.28,.48],[.82,.39],[.24,.16],[.56,.12],[.74,.5],[.81,.14],[.13,.44]]) {
                    const x=p[0]*w,y=p[1]*h
                    c.fillRect(x-2,y-.5,4,1); c.fillRect(x-.5,y-2,1,4)
                }
            }
        } else {
            facet([0,0,w*.42,0,w*.16,h*.61,0,h*.55],.026)
            facet([w*.5,0,w*.72,0,w*.14,h],.017)
        }
        c.restore()
        path(cut)
        c.strokeStyle=focused?"white":Qt.alpha(hue,lit?.85:glass?.36:.23)
        c.lineWidth=focused?2.5:lit?1.7:1
        c.stroke()
        if (line) {
            c.strokeStyle=Qt.alpha(hue,lit?1:.82)
            c.lineWidth=2.5
            c.beginPath()
            if (glass) {
                c.moveTo(dx,h*.59);c.lineTo(dx,k);c.lineTo(k,dx);c.lineTo(w*.29,dx)
            } else {
                c.moveTo(k+1,dx);c.lineTo(w*.24,dx)
            }
            c.stroke()
        }
    }
}
