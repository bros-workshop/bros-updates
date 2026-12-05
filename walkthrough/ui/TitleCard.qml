import QtQuick
import qs

// The chapter's opening card, the cards in between, and the end card with what's next.
Item {
    id: c
    property string kicker: ""
    property string title: ""
    property string body: ""
    property bool end: false
    property var next: null           // {title, say, auto}
    property bool shown: false
    signal keepGoing()
    signal doneForNow()
    readonly property real k: Math.max(0.75, Math.min(1.3, (parent ? parent.height : 1000) / 1000)) * Theme.ts
    width: Math.min(parent ? parent.width * 0.62 : 1100, 1180 * k)
    height: col.implicitHeight
    opacity: shown ? 1 : 0
    property real rise: shown ? 0 : 18
    Behavior on opacity { NumberAnimation { duration: Theme.less ? 300 : 520; easing.type: Easing.OutCubic } }
    Behavior on rise { enabled: !Theme.less; NumberAnimation { duration: 620; easing.type: Easing.OutCubic } }
    transform: Translate { y: c.rise }

    // its own smoked glass, so a card reads the same over any window and on any screen size
    Chamfer {
        x: -44 * c.k; y: -38 * c.k
        width: c.width + 88 * c.k; height: col.implicitHeight + 76 * c.k
        cut: 26 * c.k
        fill: Theme.alpha(Theme.bg, 0.78)
    }

    Column {
        id: col
        width: parent.width
        spacing: 18 * c.k
        Item {
            width: kick.implicitWidth; height: kick.implicitHeight
            Text {
                id: kick
                text: c.kicker.toUpperCase()
                color: Theme.accent
                font.family: Theme.fontHud; font.pixelSize: 17 * c.k; font.letterSpacing: 6 * c.k
            }
            Image { anchors.fill: kick; source: Theme.scanlines; fillMode: Image.Tile; opacity: 0.3; smooth: false; visible: status === Image.Ready }
        }
        Text {
            width: parent.width
            text: c.title
            color: Theme.hot
            font.family: Theme.fontDisplay; font.pixelSize: 50 * c.k
            wrapMode: Text.WordWrap
            style: Text.Outline; styleColor: Theme.alpha(Theme.accent, 0.35)
        }
        Rectangle {
            width: 180 * c.k; height: 2
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Theme.rb(0) }
                GradientStop { position: 0.33; color: Theme.rb(2) }
                GradientStop { position: 0.66; color: Theme.rb(4) }
                GradientStop { position: 1; color: Theme.rb(6) }
            }
        }
        Text {
            width: parent.width * 0.86
            text: c.body
            color: Theme.alpha(Theme.fg, 0.94)
            font.family: Theme.fontUi; font.pixelSize: 24 * c.k
            lineHeight: 1.3
            wrapMode: Text.WordWrap
        }
        Item { width: 1; height: 10 * c.k; visible: c.end }
        Item {
            id: nextBox
            visible: c.end && !!c.next && !!c.next.title
            width: Math.min(parent.width, 760 * c.k); height: nb.implicitHeight + 44 * c.k
            Chamfer { anchors.fill: parent; fill: Theme.alpha(Theme.bg, 0.9) }
            Column {
                id: nb
                x: 28 * c.k; y: 22 * c.k
                width: parent.width - 56 * c.k
                spacing: 8 * c.k
                Text { text: "NEXT UP"; color: Theme.label; font.family: Theme.fontHud; font.pixelSize: 14 * c.k; font.letterSpacing: 4 * c.k }
                Text { text: c.next ? c.next.title : ""; color: Theme.hot; font.family: Theme.fontHud; font.pixelSize: 30 * c.k }
                Text { text: c.next ? c.next.say : ""; color: Theme.mix(Theme.accent, Theme.hot, 0.35); font.family: Theme.fontMono; font.bold: true; font.pixelSize: 19 * c.k }
                Text {
                    visible: !!c.next && !!c.next.auto
                    text: "Starts by itself in a moment. Esc stops here; bro tutorial picks it up later."
                    color: Theme.label; font.family: Theme.fontUi; font.pixelSize: 15 * c.k
                }
            }
        }
        Row {
            id: buttons
            visible: c.end
            spacing: 14 * c.k
            CardButton {
                visible: !!c.next && !!c.next.title
                label: "Keep going"; hint: "Enter"; hot: true
                onClicked: c.keepGoing()
            }
            CardButton {
                label: !!c.next && !!c.next.title ? "Done for now" : "Done"; hint: "Esc"
                onClicked: c.doneForNow()
            }
        }
    }
    property alias buttonRow: buttons

    component CardButton: Item {
        id: btn
        property string label
        property string hint
        property bool hot: false
        signal clicked()
        width: t.implicitWidth + h.implicitWidth + 58 * c.k
        height: 50 * c.k
        Chamfer {
            anchors.fill: parent; cut: 12 * c.k; inset: 4
            fill: btn.hot ? Theme.alpha(Theme.mix(Theme.bg, Theme.accent, ma.containsMouse ? 0.42 : 0.3), 0.95)
                          : Theme.alpha(Theme.mix(Theme.bg, Theme.fg, ma.containsMouse ? 0.16 : 0.06), 0.92)
        }
        Row {
            anchors.centerIn: parent
            spacing: 12 * c.k
            Text { id: t; text: btn.label; color: Theme.hot; font.family: Theme.fontHud; font.pixelSize: 19 * c.k; anchors.verticalCenter: parent.verticalCenter }
            Text { id: h; text: btn.hint; color: Theme.label; font.family: Theme.fontMono; font.pixelSize: 13 * c.k; anchors.verticalCenter: parent.verticalCenter }
        }
        MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: btn.clicked() }
    }
}
