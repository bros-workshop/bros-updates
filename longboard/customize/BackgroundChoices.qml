import QtQuick
import "../../studio/ui" as S
import "../../studio/ui/adaptive" as A

// What else there is to choose for the picture in use, under it: how it fits and whether it moves. For a set, which panel
// is on which desktop. Each tile is drawn from the picture itself.
Item {
    id: below
    required property var stage
    property var host: null
    readonly property var app: stage.studio
    readonly property var set: stage.inUse?.kind === "set" || stage.mode !== "single" && stage.worn(stage.mode).length > 1 ? stage.worn(stage.mode) : null
    readonly property int rowHeight: Math.floor((height - 14) / 2)
    readonly property int across: Math.floor((width + 6) / 6) - 6
    readonly property int tall: Math.min(rowHeight - 25, Math.round(across / stage.shape) + 25)

    component Heading: A.Label { height: 24; font.pixelSize: 12; font.weight: Font.Bold; font.letterSpacing: 1.1; color: "#8fb4c6"; verticalAlignment: Text.AlignTop }
    component Choices: Row {
        id: line
        property string key: ""
        readonly property var field: below.stage.fields[key] || ({})
        readonly property var now: below.stage.fields[key]?.current
        property int tall: below.tall
        spacing: 6
        Repeater {
            model: (line.field.choices || []).filter(c => c.value !== "keep").length
            A.Chip {
                id: tile
                required property int index
                readonly property var choice: (line.field.choices || []).filter(c => c.value !== "keep")[index] || ({})
                // "Keep current" is what the desktop does anyway.
                readonly property bool on: line.now === choice.value || line.now === "keep" && below.stage.found.fill === choice.value
                width: below.across; height: line.tall; padding: 2; picked: on
                enabled: !!below.host && !below.host.writing
                Accessible.name: (line.field.label || "") + ", " + (choice.label || "")
                hint: choice.help || ""
                onClicked: below.stage.put(below.host, line.key, choice.value)
                contentItem: Item {
                    Loader {
                        id: face
                        width: parent.width; height: parent.height - 23; clip: true
                        sourceComponent: below.stage.face
                        onLoaded: { item.key = line.key; item.value = Qt.binding(() => tile.choice.value) }
                    }
                    Loader {
                        anchors.fill: face; active: line.key === "live.wallpaper" && tile.choice.value === "blossoms"
                        sourceComponent: Petals { moving: tile.hovered && !below.app.calm }
                    }
                    Loader {
                        anchors.fill: face
                        active: line.key === "live.wallpaper" && tile.choice.value === "auto" && !!below.stage.found.living && tile.hovered && !below.app.calm
                        sourceComponent: S.VideoPreview { movie: below.app.localUrl(below.stage.found.living); running: true; fillMode: Image.PreserveAspectCrop }
                    }
                    A.Label {
                        y: face.height; width: parent.width; height: parent.height - y; horizontalAlignment: Text.AlignHCenter
                        text: tile.choice.label || ""; font.pixelSize: 13; font.weight: Font.DemiBold; color: tile.on ? tile.accent : "#ecf8ff"
                    }
                }
            }
        }
    }
    component Petals: Item {
        id: petals
        property bool moving: false
        property real drift: 0
        clip: true
        NumberAnimation on drift { running: petals.moving; from: 0; to: 1; duration: 5200; loops: Animation.Infinite }
        Repeater {
            model: 11
            Rectangle {
                required property int index
                readonly property real fall: (index * .618 + petals.drift) % 1
                readonly property real size: 5 + index % 3 * 2
                x: ((index * .377 + fall * .22) % 1) * petals.width; y: fall * (petals.height + 10) - 8
                width: size; height: size * .66; radius: size / 3; rotation: index * 47 + petals.drift * 360
                color: index % 2 ? "#ffb3d1" : "#ff86b6"; opacity: .95
            }
        }
    }

    Column {
        visible: !below.set; spacing: 14
        Column {
            Heading { text: "FIT" }
            Choices { key: "noctalia.wallpaper_fill" }
        }
        Column {
            Heading { text: "MOTION" }
            Choices { key: "live.wallpaper" }
        }
    }
    Column {
        visible: !!below.set; spacing: 14; width: parent.width
        Column {
            width: parent.width
            Item {
                width: parent.width; height: 24
                Heading { text: "ACROSS YOUR DESKTOPS" }
                A.Label { anchors.right: parent.right; height: 24; verticalAlignment: Text.AlignTop; text: "Drag a panel to another desktop"; font.pixelSize: 13; color: "#a7ccdb" }
            }
            PanelOrder { width: parent.width; room: below.height - 24 - 14 - 84; stage: below.stage; list: below.set || []; onMoved: list => below.stage.put(below.host, "wallpapers." + below.stage.mode, list) }
        }
        Choices { key: "wallpapers.mode"; tall: 84 }
    }
}
