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
    readonly property string scene: [option.key, candidate, ready].join()
    onSceneChanged: if (ready && !studio.calm && !launcher) arrive.restart()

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
    Accessible.name: (launcher ? "Launcher" : level ? "Volume" : "Message") + ", " + spot.join(" ")
}
