import QtQuick
import qs

// A map of the two neighboring sides. Only the compositor turns the desktop.
// The map retreats during the real shortcut so the user's own windows stay visible.
Item {
    id: map
    required property var info
    required property string picture
    required property bool compact
    readonly property var ids: info.ids || []
    readonly property int current: Math.max(0, ids.indexOf(info.at))
    readonly property bool previous: info.asked === "workspace.previous"
    readonly property int neighbor: (current + (previous ? -1 : 1) + ids.length) % Math.max(1,ids.length)
    property real yaw: ids.length < 2 ? 0 : previous ? -.53 : .53
    Behavior on yaw { enabled: !Theme.less; NumberAnimation { duration: 670; easing.type: Easing.InOutCubic } }
    property real retreat: compact ? 1 : 0
    Behavior on retreat { enabled: !Theme.less; NumberAnimation { duration: 510; easing.type: Easing.InOutCubic } }
    Canvas {
        anchors.fill: parent
        opacity: 1 - map.retreat
        onPaint: {
            const c = getContext("2d")
            c.reset()
            for (let i=1;i<=450;i++) {
                const x = (i*701.9)%1600, y = (i*i*91.17)%900
                c.fillStyle = Qt.alpha(Theme.rb(i),.22 + .6*(i%5)/5)
                c.fillRect(x,y,i%4===0 ? 3 : 1.6,1.6)
            }
        }
    }
    Item {
        id: cube
        x: 800 + 504*map.retreat
        y: 350 - 159*map.retreat
        scale: 1 - .58*map.retreat
        // Project a square footprint through a pinhole camera. Each plane is
        // painted once, so the artwork and all edge lights share one perspective.
        Repeater {
            model: 3
            Item {
                id: face
                required property int index
                readonly property real angle: map.yaw - (index-1)*Math.PI/2
                readonly property real cs: Math.cos(angle)
                readonly property real sn: Math.sin(angle)
                readonly property bool main: index === 1
                visible: cs > .2
                width: 800; height: 430
                transform: Matrix4x4 {
                    matrix: Qt.matrix4x4(
                        face.cs, 0, 0, -400*(face.cs+face.sn),
                        0, 1, 0, -215,
                        0, 0, 1, 0,
                        -face.sn/2000, 0, 0, 1-(face.cs-face.sn)*.2)
                }
                Rectangle { anchors.fill: parent; color: "#0c1027" }
                Image {
                    anchors.fill: parent
                    source: map.picture
                    sourceSize.width: 1100
                    fillMode: Image.PreserveAspectCrop
                    mirror: !face.main
                    opacity: face.main ? 1 : .56
                }
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: Theme.alpha(Theme.accent2,.25) }
                        GradientStop { position: .4; color: "#12051324" }
                        GradientStop { position: .78; color: Theme.alpha(Theme.accent,.09) }
                        GradientStop { position: 1; color: Theme.alpha(Theme.accent,.3) }
                    }
                }
                Image { anchors.fill: parent; source: Theme.scanlines; fillMode: Image.Tile; opacity: .12 }
                Rectangle {
                    x: 30; y: 28; width: badge.implicitWidth+42; height: 71; radius: 12
                    color: "#e709101e"; border.color: face.main ? Theme.accent : Theme.accent2; border.width: 2
                    Text {
                        id: badge; anchors.centerIn: parent
                        text: "Workspace " + (map.ids[face.main ? map.current : map.neighbor] || map.info.at || 1)
                        font.family: Theme.fontHud; font.pixelSize: 34; color: "white"
                    }
                }
                Repeater {
                    model: 4
                    Item {
                        required property int index
                        width: index%2 ? face.height : face.width; height: 1
                        x: index===1 ? face.width : 0; y: index===2 ? face.height : 0
                        transformOrigin: Item.TopLeft
                        rotation: index%2 ? 90 : 0
                        id: edge
                        property color light: Theme.rb(index*2+face.index)
                        Rectangle {
                            width: parent.width; height: 35; y: -height/2
                            antialiasing: true
                            gradient: Gradient {
                                GradientStop { position: 0; color: "transparent" }
                                GradientStop { position: .33; color: Qt.alpha(edge.light,.26) }
                                GradientStop { position: .44; color: edge.light }
                                GradientStop { position: .49; color: "white" }
                                GradientStop { position: .51; color: "white" }
                                GradientStop { position: .56; color: edge.light }
                                GradientStop { position: .67; color: Qt.alpha(edge.light,.26) }
                                GradientStop { position: 1; color: "transparent" }
                            }
                        }
                    }
                }
                Rectangle {
                    y: parent.height; width: parent.width; height: 80
                    gradient: Gradient {
                        GradientStop { position: 0; color: Theme.alpha(Theme.accent,.3) }
                        GradientStop { position: 1; color: "transparent" }
                    }
                }
            }
        }
    }
}
