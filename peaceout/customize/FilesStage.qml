import QtQuick

// Only examples. The settings window never asks for a real filename or a session snapshot.
Item {
    id: stage
    required property var studio
    required property var option
    required property var candidate
    property bool resting: false
    readonly property bool ready: backdrop.status === Image.Ready
    readonly property bool enabledApps: studio.options(studio.page).find(o => o.key === "peaceout.reopen")?.current !== false
    readonly property bool reopen: enabledApps && (candidate === true || candidate === "on")
    readonly property bool compact: width < 590 || height < 308
    readonly property int duration: studio.calm || resting ? 0 : 200

    component Caption: Text {
        font.family: "Inter"
        font.weight: Font.DemiBold
        font.pixelSize: 16
        color: "#ecf8ff"
    }
    component Panel: Rectangle {
        required property string heading
        required property color ink
        height: stage.compact ? parent.height : 280
        radius: 9
        color: "#f0071120"
        border.width: 2
        border.color: ink
        Caption {
            x: 12; y: stage.compact ? 4 : 11
            font.pixelSize: stage.compact ? 13 : 16
            text: parent.heading; color: parent.ink
        }
    }

    Item {
        anchors.centerIn: parent
        width: stage.compact ? stage.width : 760; height: stage.compact ? stage.height : 394
        scale: Math.min(stage.width / width, stage.height / height)
        clip: true
        Image {
            id: backdrop
            anchors.fill: parent
            source: Qt.resolvedUrl("../../longboard/decks/hyperborea/wallpaper.jpg")
            sourceSize.width: 1120
            fillMode: Image.PreserveAspectCrop
            mipmap: true
        }
        Rectangle { anchors.fill: parent; color: "#44061121" }
        Item {
            width: parent.width; height: stage.compact ? parent.height - 86 : 280
            y: stage.reopen ? (stage.compact ? 6 : 12) : 34
            opacity: stage.reopen ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: stage.duration } }
            Behavior on y { NumberAnimation { duration: stage.duration; easing.type: Easing.OutCubic } }
            Panel {
                id: paper
                x: stage.compact ? 8 : 22; width: stage.compact ? Math.round(parent.width * 0.39) : 246
                heading: stage.compact ? "Zathura · PDF" : "Zathura"; ink: "#73f4e7"
                Rectangle {
                    x: stage.compact ? 7 : 11; y: stage.compact ? 24 : 42
                    width: parent.width - 2*x; height: stage.compact ? parent.height - y - 7 : 198
                    color: "#eef7fa"
                    Image {
                        x: stage.compact ? 4 : 14; y: x
                        width: parent.width - 2*x; height: stage.compact ? parent.height - 2*y : 94
                        source: backdrop.source; sourceSize.width: 400
                        fillMode: Image.PreserveAspectCrop; mipmap: true
                    }
                    Caption { visible: !stage.compact; x: 14; y: 119; color: "#183e58"; text: "Northern Lights"; font.pixelSize: 21 }
                    Repeater {
                        model: stage.compact ? [] : [185, 175, 118]
                        Rectangle {
                            required property int index
                            required property int modelData
                            x: 14; y: 154 + 11 * index; height: 4; width: modelData; color: "#7196a7"
                        }
                    }
                }
                Caption { visible: !stage.compact; x: 16; y: 249; text: "Field guide.pdf" }
            }
            Panel {
                x: stage.compact ? paper.x + paper.width + 8 : 281
                width: parent.width - x - paper.x
                heading: stage.compact ? "mpv · Paused" : "mpv"; ink: "#ff9ed6"
                Image {
                    x: stage.compact ? 7 : 11; y: stage.compact ? 24 : 42
                    width: parent.width - 2*x; height: stage.compact ? parent.height - y - 7 : 198
                    source: Qt.resolvedUrl("../../longboard/decks/vaporwave/wallpaper.jpg")
                    sourceSize.width: 900; fillMode: Image.PreserveAspectCrop; mipmap: true
                    Rectangle {
                        anchors.centerIn: parent; width: 64; height: 64; radius: 32
                        scale: Math.min(1, parent.height / 82)
                        color: "#d10a0d1e"; border.color: "#ffb1db"; border.width: 2
                        Rectangle { x: 20; y: 18; width: 8; height: 28; color: "white" }
                        Rectangle { x: 36; y: 18; width: 8; height: 28; color: "white" }
                    }
                }
                Caption { visible: !stage.compact; x: 16; y: 249; text: "Sunset drive.mp4" }
                Caption { visible: !stage.compact; x: 379; y: 249; text: "Paused"; color: parent.ink }
            }
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: stage.reopen ? parent.height - height - (stage.compact ? 6 : 12) : (parent.height-height)/2
            width: Math.min(parent.width - 16, stage.reopen ? 554 : 456); height: stage.compact ? 66 : 80
            color: "#eb071420"; radius: 10; border.color: "#7887edef"
            Behavior on y { NumberAnimation { duration: stage.duration; easing.type: Easing.OutCubic } }
            Column {
                anchors.centerIn: parent; spacing: 6
                Caption {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: stage.reopen ? "Local files reopen after a restart" : "Zathura and mpv stay closed"
                    font.pixelSize: stage.compact ? 16 : 21
                }
                Caption {
                    anchors.horizontalCenter: parent.horizontalCenter
                    color: "#9ce6e5"; font.pixelSize: stage.compact ? 14 : 16
                    text: stage.reopen ? "BrOS saves full file paths on this PC. Off forgets them."
                         : stage.enabledApps ? "BrOS won’t save their file paths." : "Turn on Bring my apps back first."
                }
            }
        }
    }
}
