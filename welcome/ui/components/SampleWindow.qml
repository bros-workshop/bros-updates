import QtQuick
import Quickshell
import qs

// A sample window: a real toplevel (Hyprland applies its opacity, blur, border, glow, wobble, open and close
// effects to it), with content to judge legibility on: a title, a paragraph, a terminal block in color.
FloatingWindow {
    id: sw
    property string tag: "a"
    property string heading: "glass check"
    title: "bro-welcome-sample-" + tag
    color: Theme.alpha(Theme.surface, 1.0)
    implicitWidth: 560
    implicitHeight: 400

    Rectangle {
        anchors.fill: parent
        color: Theme.surface
        Column {
            anchors.fill: parent
            anchors.margins: 22
            spacing: 12
            Row {
                spacing: 8
                Repeater { model: 3; Rectangle { width: 11; height: 11; radius: 6; color: Theme.rb(index * 2) } }
                Text { text: "  " + sw.heading; color: Theme.muted; font.family: Theme.fontHud; font.pixelSize: 13; font.letterSpacing: 2 }
            }
            Text { text: sw.tag === "a" ? "This window is the one you're using." : "This one is in the back."
                   color: Theme.fg; font.family: Theme.fontUi; font.pixelSize: 21; font.weight: Font.Bold; width: parent.width; wrapMode: Text.WordWrap }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                color: Theme.alpha(Theme.fg, 0.85)
                font.family: Theme.fontUi; font.pixelSize: 14
                lineHeight: 1.25
                text: "Glass lets the wallpaper and the plasma glow through while the frost keeps text like this easy to read. Pick what feels right — the change is live on this window."
            }
            Rectangle {
                width: parent.width; height: 132
                color: Theme.alpha(Theme.bg, 0.9)
                Column {
                    anchors.fill: parent; anchors.margins: 12; spacing: 3
                    Repeater {
                        model: ["~/hyprbro $ bro what can i say", "  bro make wallpapers infinite", "  bro ride the hellfire deck",
                                "  bro chill   ·   bro send it", "  bro show me around"]
                        Text { text: modelData; color: index === 0 ? Theme.good : Theme.rb(index + 2); font.family: "JetBrains Mono"; font.pixelSize: 13 }
                    }
                }
            }
        }
    }
}
