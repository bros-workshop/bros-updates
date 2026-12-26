import QtQuick
import QtQuick.Window

// Your own wallpaper with a real message, or a real level, where it will show. Pictures of the desktop shell's own popups
// (popups/), so what stands there is what comes up. It comes in once for each pick and stays.
Item {
    id: stage
    required property var studio
    required property var option
    required property var candidate
    property bool resting: false
    readonly property bool launcher: option.key === "apps"
    readonly property bool level: option.key === "levels"
    readonly property var spot: String(candidate || "top_center").split("_")
    readonly property bool ready: launcher ? shot.status === Image.Ready : card.status === Image.Ready
    readonly property string pictures: studio.rootPath + "/studio/customize/popups/"
    readonly property string pose: [option.key, candidate, ready].join()
    onPoseChanged: if (ready && !studio.calm && !launcher) arrive.restart()

    Rectangle {
        id: frame
        readonly property real shape: Screen.width / Math.max(1, Screen.height)
        // The popups keep their size against a 1280 wide desktop, at least half as large as they really are.
        readonly property real unit: Math.max(width / 1280, .5)
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * shape))
        height: Math.floor(width / shape)
        color: "black"; clip: true
        border.color: Qt.tint(stage.studio.panel, Qt.alpha(stage.studio.accent, .48))
        Image {
            id: scene
            anchors.fill: parent; anchors.margins: 1
            visible: !stage.launcher
            source: stage.studio.localUrl(stage.studio.ridingDeck?.desktop || stage.studio.ridingDeck?.wallpaper
                || stage.studio.rootPath + "/qoopa/assets/house-stock.jpg")
            asynchronous: true; mipmap: true; sourceSize.width: 1400; fillMode: Image.PreserveAspectCrop
        }
        Image {
            id: shot
            anchors.fill: parent; anchors.margins: 1
            visible: stage.launcher
            source: visible ? stage.studio.localUrl(stage.pictures + "apps-" + stage.candidate + ".jpg") : ""
            asynchronous: true; mipmap: true; retainWhileLoading: true; fillMode: Image.PreserveAspectFit
        }
        Image {
            id: bar
            visible: !stage.launcher
            x: 1; y: 1; width: parent.width - 2; height: width * implicitHeight / Math.max(1, implicitWidth)
            source: visible ? stage.studio.localUrl(stage.pictures + "bar.png") : ""
            asynchronous: true; mipmap: true
        }
        Image {
            id: card
            visible: !stage.launcher
            source: visible ? stage.studio.localUrl(stage.pictures + (stage.level ? "level.png" : "message.png")) : ""
            asynchronous: true; mipmap: true
            // The pictures are at twice the size.
            width: implicitWidth / 2 * frame.unit; height: implicitHeight / 2 * frame.unit
            // Measured on a 1280 wide desktop: from the side, from the bar, from the bottom. The message's picture holds its glow.
            readonly property var gap: stage.level ? [20, 6, 6] : [23.5, 3, -10]
            property real slide: 0
            x: ({left: gap[0] * frame.unit, center: (parent.width - width) / 2, right: parent.width - width - gap[0] * frame.unit})[stage.spot[1]] ?? 0
            y: (stage.spot[0] === "bottom" ? parent.height - height - gap[2] * frame.unit : bar.height + gap[1] * frame.unit)
                + slide * (stage.spot[0] === "bottom" ? 1 : -1)
            Behavior on x { enabled: !stage.studio.calm; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
            ParallelAnimation {
                id: arrive
                NumberAnimation { target: card; property: "slide"; from: 26; to: 0; duration: 320; easing.type: Easing.OutCubic }
                NumberAnimation { target: card; property: "opacity"; from: 0; to: 1; duration: 220 }
            }
        }
    }
    // The tiles are the same desktop, with the card larger than life so its place reads at a glance.
    readonly property Component face: launcher ? null : small
    Component {
        id: small
        Item {
            id: tile
            property var value
            readonly property var at: String(value || "top_center").split("_")
            clip: true
            Rectangle { anchors.fill: parent; color: "#050a12" }
            Image {
                anchors.fill: parent
                source: scene.source; asynchronous: true; mipmap: true; sourceSize.width: 1400; fillMode: Image.PreserveAspectCrop
                opacity: .42
            }
            Image {
                id: top
                width: parent.width; height: width * implicitHeight / Math.max(1, implicitWidth)
                source: bar.source; asynchronous: true; mipmap: true
            }
            Image {
                readonly property real edge: tile.width * (stage.level ? .03 : .012)
                width: tile.width * (stage.level ? .42 : .5); height: width * implicitHeight / Math.max(1, implicitWidth)
                source: card.source; asynchronous: true; mipmap: true
                x: ({left: edge, center: (tile.width - width) / 2, right: tile.width - width - edge})[tile.at[1]] ?? 0
                y: tile.at[0] === "bottom" ? tile.height - height - edge : top.height + edge
                Rectangle {
                    // The message's picture holds its glow.
                    anchors.fill: parent; anchors.margins: stage.level ? 0 : parent.width * .025
                    color: Qt.alpha(stage.studio.accent, .16); border.color: stage.studio.accent; border.width: 1.5; radius: 3
                }
            }
        }
    }
    Accessible.name: (launcher ? "Launcher" : level ? "Volume" : "Message") + ", " + spot.join(" ")
}
