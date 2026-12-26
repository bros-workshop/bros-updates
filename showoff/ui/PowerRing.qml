import QtQuick
import qs

Item {
    id: ring
    anchors.fill: parent
    required property var clock
    property real t: -1
    visible: t>=0
    FrameAnimation {
        running: ring.clock.music==="outro"
        onTriggered: ring.t=(ring.clock.index-4)*2+(Date.now()-ring.clock.start)/1000
    }
    Crt {
        open: Math.pow(Math.max(0,1-ring.t/.38),2)
        lineW: Math.min(1,Math.max(0,1-(ring.t-.38)/.35))
        lineA: Math.min(1,ring.t*6,Math.max(0,1-(ring.t-.58)/.2))
        dot: Math.max(0,1-Math.abs(ring.t-.7)*4)
    }
    Repeater {
        model: 7
        Rectangle {
            required property int index
            anchors.centerIn: parent
            width: parent.height*(.11+index*.006+.03*Math.exp(-Math.max(0,ring.t-.7)*3))
            height: width; radius: width/2
            color: "transparent"
            border.width: parent.height*.0035
            border.color: Theme.rainbow[index%Theme.rainbow.length]
            opacity: Math.max(0,Math.min(1,(ring.t-.55)*7,(4-ring.t)/2.7))
        }
    }
}
