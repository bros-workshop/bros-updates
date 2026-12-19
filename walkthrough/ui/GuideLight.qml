import QtQuick
import qs

// Welcome owns the face, blink and color cycle. The glass highlights, light
// spill and slight tilt belong to the projection in the practice room.
Item {
    id: light
    required property bool facingLeft
    required property bool paused
    property real lift: 0
    SequentialAnimation on lift {
        running: light.visible && !Theme.less && !light.paused
        loops: Animation.Infinite
        NumberAnimation { from: 0; to: -.026; duration: 1800; easing.type: Easing.InOutSine }
        NumberAnimation { to: 0; duration: 1800; easing.type: Easing.InOutSine }
    }
    Item {
        width: parent.width; height: width
        y: light.lift * height
        rotation: light.facingLeft ? -8 : 8
        Canvas {
            width: parent.width*1.48; height: width
            anchors.centerIn: parent
            property color hue: Theme.accent
            onHueChanged: requestPaint()
            onPaint: {
                const c = getContext("2d")
                c.reset()
                const r = width/2
                const halo = c.createRadialGradient(r,r,0,r,r,r)
                halo.addColorStop(0,"#00000f")
                halo.addColorStop(.56,"#09091b")
                halo.addColorStop(.61,Qt.alpha(hue,.45))
                halo.addColorStop(1,Qt.alpha(hue,0))
                c.fillStyle = halo
                c.fillRect(0,0,width,height)
            }
        }
        Loader {
            id: face
            anchors.fill: parent
            source: "file://" + Theme.root + "/welcome/ui/components/LilBro.qml"
            onLoaded: {
                item.size = Qt.binding(() => face.width)
                item.lean = light.facingLeft ? -.64 : .64
            }
        }
        Canvas {
            anchors.fill: parent
            onPaint: {
                const c = getContext("2d")
                c.reset()
                c.scale(width/400,height/400)
                c.translate(200,200)
                const rim = c.createRadialGradient(0,0,0,0,0,184)
                rim.addColorStop(0,"transparent")
                rim.addColorStop(.70,"transparent")
                rim.addColorStop(.746,"#40141938")
                rim.addColorStop(.76,"#81000926")
                rim.addColorStop(.80,"#0e11172a")
                rim.addColorStop(.93,"#04ffffff")
                rim.addColorStop(.98,"#85ffffff")
                rim.addColorStop(1,"transparent")
                c.fillStyle = rim
                c.fillRect(-185,-185,370,370)
                c.beginPath()
                c.arc(0,0,132,0,Math.PI*2)
                c.clip()
                const glass = c.createLinearGradient(-15,-134,16,124)
                glass.addColorStop(0,"#65ffffff")
                glass.addColorStop(.32,"#11a3cdff")
                glass.addColorStop(.33,"#00a3cdff")
                glass.addColorStop(.78,"#00a3cdff")
                glass.addColorStop(1,"#269a8aff")
                c.fillStyle = glass
                c.fillRect(-134,-134,268,268)
                c.strokeStyle = "#85ffffff"
                c.lineWidth = 3
                c.beginPath()
                c.arc(0,0,120,3.95,4.55)
                c.stroke()
            }
        }
    }
}
