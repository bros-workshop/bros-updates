import QtQuick
import Quickshell
import qs
import "../Glyphs.js" as G

// Real toplevels, with compositor-controlled glass. Both apps show the same fictional
// folder using local deck art. No access to personal files or a running terminal.
FloatingWindow {
    id: sw
    required property string tag
    readonly property bool files: tag !== "b"
    readonly property var pictures: ["golden-era", "hackerman", "hellfire", "hyperborea", "vaporwave", "zalgo"]
    title: "bro-welcome-sample-" + tag
    color: files ? Theme.surface : Theme.bg
    implicitWidth: 680
    implicitHeight: 320

    Item {
        id: pane
        anchors.fill: parent
        readonly property bool compact: height < 380 || width < 810
        readonly property int pad: compact ? 16 : 24
        readonly property int typeSize: (compact ? 14 : 16) * Theme.ts
        readonly property color ink: Window.active ? Theme.accent : Theme.label

        Rectangle {
            id: head
            width: parent.width
            height: pane.compact ? 48 : 60
            color: Theme.alpha(Theme.fg, 0.045)
            Row {
                x: pane.pad
                anchors.verticalCenter: parent.verticalCenter
                spacing: 14
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: G.g(sw.files ? "folder" : "terminal")
                    font.family: Theme.fontGlyph; font.pixelSize: 22
                    color: pane.ink
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: sw.files ? "Files" : "Terminal"
                    font.family: Theme.fontUi; font.pixelSize: pane.typeSize + 1; font.bold: true
                    color: Theme.fg
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: sw.files ? "Home   ›   Pictures   ›   Wallpapers" : "~/Pictures/Wallpapers"
                    font.family: Theme.fontUi; font.pixelSize: pane.typeSize
                    color: Theme.label
                }
            }
            Text {
                anchors.right: parent.right; anchors.rightMargin: pane.pad
                anchors.verticalCenter: parent.verticalCenter
                text: pane.Window.active ? "ACTIVE" : "INACTIVE"
                color: pane.ink
                font.family: Theme.fontHud; font.pixelSize: 12 * Theme.ts; font.letterSpacing: 2
            }
            Rectangle {
                anchors.bottom: parent.bottom; width: parent.width; height: 1
                color: Theme.alpha(pane.ink, 0.45)
            }
        }

        Item {
            id: browser
            visible: sw.files
            anchors.top: head.bottom
            anchors.bottom: parent.bottom
            width: parent.width
            Rectangle {
                id: places
                height: parent.height
                width: pane.compact ? 148 : 204
                color: Theme.alpha(Theme.bg, 0.38)
                Column {
                    y: pane.pad
                    width: parent.width
                    spacing: 4
                    Repeater {
                        model: [["folder", "Home"], ["drive", "Downloads"], ["photo", "Pictures"], ["wave-sine", "Music"], ["movie", "Videos"]]
                        Rectangle {
                            width: places.width; height: pane.compact ? 34 : 42
                            color: index === 2 ? Theme.alpha(Theme.accent, 0.16) : "transparent"
                            Row {
                                x: pane.pad; spacing: 10
                                anchors.verticalCenter: parent.verticalCenter
                                Text { text: G.g(modelData[0]); color: Theme.rb(index + 2); font.family: Theme.fontGlyph; font.pixelSize: pane.typeSize + 1 }
                                Text { text: modelData[1]; color: Theme.fg; font.family: Theme.fontUi; font.pixelSize: pane.typeSize - 1 }
                            }
                        }
                    }
                }
            }
            Grid {
                id: gallery
                anchors.left: places.right; anchors.right: parent.right
                anchors.top: parent.top; anchors.bottom: parent.bottom
                anchors.margins: pane.pad
                columns: 3
                spacing: pane.compact ? 12 : 18
                Repeater {
                    model: browser.visible ? sw.pictures : []
                    Column {
                        width: Math.floor((gallery.width - 2 * gallery.spacing) / 3)
                        height: Math.floor((gallery.height - gallery.spacing) / 2)
                        spacing: 5
                        Image {
                            width: parent.width
                            height: parent.height - caption.height - parent.spacing
                            source: "file://" + Quickshell.env("WELCOME_DIR") + "/../longboard/decks/" + modelData + "/wallpaper.jpg"
                            sourceSize.width: 480
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            clip: true
                        }
                        Text {
                            id: caption
                            width: parent.width
                            text: modelData + ".jpg"
                            horizontalAlignment: Text.AlignHCenter
                            font.family: Theme.fontUi; font.pixelSize: pane.typeSize - 1
                            color: Theme.fg
                        }
                    }
                }
            }
        }
        Column {
            visible: !sw.files
            anchors.top: head.bottom; anchors.topMargin: pane.pad
            x: pane.pad
            spacing: pane.compact ? 4 : 8
            component Prompt: Row {
                property string command: ""
                spacing: 12
                Text { text: "~/Pictures/Wallpapers"; font.family: "JetBrains Mono"; font.pixelSize: pane.typeSize; color: Theme.accent }
                Text { text: "❯"; font.family: "JetBrains Mono"; font.pixelSize: pane.typeSize; color: Theme.good }
                Text { text: parent.command; font.family: "JetBrains Mono"; font.pixelSize: pane.typeSize; color: Theme.fg }
                Rectangle { visible: !parent.command; width: 9; height: pane.typeSize + 2; color: pane.Window.active ? Theme.fg : "transparent"; border.color: Theme.fg }
            }
            Prompt { command: "ls -1" }
            Repeater {
                model: sw.pictures
                Text { text: modelData + ".jpg"; font.family: "JetBrains Mono"; font.pixelSize: pane.typeSize; color: Theme.fg }
            }
            Prompt {}
        }
    }
}
