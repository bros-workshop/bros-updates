import QtQuick
import QtQuick.Effects
import qs
import "../Glyphs.js" as G

Column {
    id: tour
    required property var opt
    required property int moves
    required property bool compact
    signal choose(string value)
    spacing: compact ? 7 : 12
    property string hover: ""
    property string focused: ""
    property string detail: ""
    readonly property string preview: hover || focused || opt.current
    readonly property var glyphs: ({
        apps: "apps", deck: "palette", sound: "wave-sine", wallpaper: "wallpaper",
        glass: "blur", borders: "sparkle", motion: "shimmer", effects: "fire",
        cube: "cube", cursor: "cursor", icons: "folder", bar: "layout-navbar",
        lock: "lock", saver: "moon", plasma: "water", power: "rocket", report: "shield", moves: "swipe"
    })
    // A ten-second pace per chapter introduction, setting and practice step.
    // Include the opening and closing screens in the time, but not the stop count.
    function estimate(name) {
        const ids = opt.paths[name]
        const beats = 2 + ids.length + opt.counts[name] + (ids.includes("moves") ? moves : 0)
        return "about " + Math.ceil(beats / 6) + " min"
    }

    Row {
        width: parent.width
        spacing: 14
        Repeater {
            model: ["quick", "full"]
            FocusScope {
                id: choice
                width: (tour.width - 14) / 2
                height: tour.compact ? 84 : 110
                activeFocusOnTab: true
                readonly property bool selected: tour.opt.current === modelData
                readonly property bool hot: tour.preview === modelData
                readonly property color tint: index ? Theme.accent2 : Theme.accent
                Accessible.role: Accessible.RadioButton
                Accessible.name: title.text + ", " + duration.text + ", " + subtitle.text
                Accessible.checked: selected
                Accessible.onPressAction: tour.choose(modelData)
                Keys.onReturnPressed: tour.choose(modelData)
                Keys.onSpacePressed: tour.choose(modelData)
                TapHandler { onTapped: tour.choose(modelData) }
                Chamfer {
                    anchors.fill: parent
                    cut: 16
                    doubleEdge: choice.selected || choice.activeFocus
                    rainbowEdge: choice.selected
                    edge: choice.hot ? choice.tint : Theme.muted
                    edgeOpacity: choice.selected || choice.hot ? 1 : 0.55
                    fill: choice.selected || choice.hot ? Theme.alpha(choice.tint, choice.selected ? 0.17 : 0.09)
                                                        : Theme.alpha(Theme.bg, 0.6)
                }
                Text {
                    id: icon
                    anchors.left: parent.left
                    anchors.leftMargin: 19
                    anchors.verticalCenter: parent.verticalCenter
                    text: G.g(index ? "route" : "bolt")
                    font.family: Theme.fontGlyph
                    font.pixelSize: tour.compact ? 31 : 40
                    color: choice.hot || choice.selected ? choice.tint : Theme.label
                }
                Column {
                    anchors.left: icon.right
                    anchors.leftMargin: 16
                    anchors.right: parent.right
                    anchors.rightMargin: 22
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: tour.compact ? 3 : 6
                    Item {
                        width: parent.width
                        height: title.implicitHeight
                        Text {
                            id: title
                            objectName: "lbl:tour"
                            text: index ? "Full" : "Quick"
                            font.family: Theme.fontUi
                            font.weight: Font.Black
                            font.pixelSize: (tour.compact ? 23 : 28) * Theme.ts
                            color: Theme.hot
                        }
                        Text {
                            id: duration
                            objectName: "lbl:time"
                            anchors.right: parent.right
                            anchors.baseline: title.baseline
                            text: tour.estimate(modelData)
                            color: Theme.fg
                            font.family: Theme.fontHud
                            font.pixelSize: (tour.compact ? 16 : 18) * Theme.ts
                        }
                    }
                    Text {
                        id: subtitle
                        objectName: "lbl:tour-detail"
                        text: (index ? "Everything BrOS can do" : "The essentials") + "  ·  " + tour.opt.paths[modelData].length + " stops"
                        color: Theme.fg
                        font.family: Theme.fontUi
                        font.pixelSize: (tour.compact ? 14 : 15) * Theme.ts
                    }
                }
                onActiveFocusChanged: {
                    if (activeFocus) tour.focused = modelData
                    else if (tour.focused === modelData) tour.focused = ""
                }
                HoverHandler {
                    cursorShape: Qt.PointingHandCursor
                    onHoveredChanged: {
                        if (hovered) tour.hover = modelData
                        else if (tour.hover === modelData) tour.hover = ""
                    }
                }
            }
        }
    }
    Row {
        width: parent.width
        Repeater {
            model: tour.opt.paths.full
            Item {
                id: stop
                width: tour.width / tour.opt.paths.full.length
                height: tour.compact ? 38 : 50
                readonly property bool lit: tour.opt.paths[tour.preview].includes(modelData)
                readonly property color tint: Theme.rb(index)
                Rectangle {
                    visible: index > 0
                    anchors.verticalCenter: parent.verticalCenter
                    x: -parent.width / 2
                    width: parent.width
                    height: 2
                    color: Theme.alpha(stop.tint, 0.55)
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: Math.min(stop.width * 0.66, tour.compact ? 26 : 32)
                    height: width
                    rotation: 45
                    color: stop.lit ? Theme.mix(Theme.bg, stop.tint, 0.22) : Theme.surface
                    border.color: stop.lit ? stop.tint : Theme.alpha(Theme.muted, 0.5)
                    layer.enabled: stop.lit
                    layer.effect: MultiEffect {
                        shadowEnabled: true; shadowColor: stop.tint; shadowOpacity: 0.6
                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 12
                    }
                }
                Text {
                    anchors.centerIn: parent
                    text: G.g(tour.glyphs[modelData] || "diamond")
                    font.family: Theme.fontGlyph
                    font.pixelSize: tour.compact ? 16 : 19
                    color: stop.lit ? Theme.hot : Theme.muted
                    opacity: stop.lit ? 1 : 0.6
                    Behavior on opacity { NumberAnimation { duration: Theme.calm ? 0 : 160 } }
                }
                HoverHandler {
                    onHoveredChanged: {
                        if (hovered) tour.detail = modelData
                        else if (tour.detail === modelData) tour.detail = ""
                    }
                }
            }
        }
    }
    Row {
        width: parent.width
        spacing: 8
        Text {
            objectName: "lbl:chapter"
            width: parent.width - extras.width - 8
            anchors.verticalCenter: parent.verticalCenter
            text: tour.detail ? tour.opt.titles[tour.detail] + (tour.opt.paths.quick.includes(tour.detail) ? "  ·  Both tours" : "  ·  Full only")
                              : ""
            color: tour.detail ? Theme.hot : Theme.label
            font.family: Theme.fontUi
            font.pixelSize: 13 * Theme.ts
            elide: Text.ElideRight
        }
        Row {
            id: extras
            spacing: 8
            Repeater {
                model: tour.opt.choices.filter(c => c.value !== "quick" && c.value !== "full")
                Chip {
                    small: true
                    text: modelData.label
                    pick: !!modelData.pick
                    selected: tour.opt.current === modelData.value
                    onClicked: tour.choose(modelData.value)
                }
            }
        }
    }
}
