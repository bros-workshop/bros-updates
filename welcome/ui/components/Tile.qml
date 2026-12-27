import QtQuick
import QtQuick.Effects
import Quickshell
import qs

// A picture tile (16:9 by default): chamfered, the picture inside, label + one line under it, the BrOS pick star
// top-right, a "showing" badge, an optional "try it" button. Without a picture it draws a glyph plate in the
// deck's colors (Fit's glass look, flattened).
FocusScope {
    id: tile
    property string title: ""
    property string sub: ""
    property string image: ""
    property string anim: ""
    property bool optInMotion: false
    property bool previewRequested: false
    // The pager disables off-page options while fading them out. Drop both
    // media sources there and when Welcome gives another window the keys.
    readonly property bool playing: anim !== "" && !Theme.calm && visible && enabled
                                    && Window.active && Window.visibility !== Window.Hidden
                                    && Window.visibility !== Window.Minimized
                                    && (optInMotion ? previewRequested : hot)
    readonly property bool moving: playing && (film.movie ? film.ready : animImg.status === Image.Ready)
    onAnimChanged: previewRequested = false
    property string glyph: ""
    property int glyphPx: 0
    property int index_: 0
    property bool selected: false
    property bool pick: false
    property bool tryable: false
    property string tryText: "see it live"
    property bool busy: false
    property real ratio: 16 / 9
    property bool showSub: true
    property int subLines: 1
    property bool enabled_: true
    signal clicked()
    signal tried()
    implicitWidth: 200
    implicitHeight: pic.height + 9 + labels.implicitHeight + 6
    activeFocusOnTab: enabled_
    Accessible.role: Accessible.RadioButton
    Accessible.name: title + (pick ? ", BrOS pick" : "")
    Accessible.description: sub
    Accessible.checkable: true
    Accessible.checked: selected
    Accessible.onPressAction: if (enabled_) clicked()
    opacity: enabled_ ? 1 : 0.4
    readonly property bool hot: selected || ma.containsMouse || activeFocus

    Item {
        id: pic
        width: parent.width
        height: Math.round(width / tile.ratio)
        scale: ma.pressed ? 0.97 : (ma.containsMouse && !Theme.calm ? 1.02 : 1.0)
        Behavior on scale { SpringAnimation { spring: Theme.spring; damping: Theme.damping; epsilon: 0.002 } }

        // the glyph plate: a chamfered smoked plate tinted by the deck color (no mask needed)
        Chamfer {
            anchors.fill: parent
            visible: tile.image === ""
            cut: 14
            rainbowEdge: false
            edgeWidth: 0
            fill: Theme.alpha(Theme.mix(Theme.bg, Theme.rb(tile.index_ * 2), 0.14), 0.92)
        }
        Image {
            anchors.fill: parent
            visible: tile.image === ""
            source: Theme.asset("scanlines.png"); fillMode: Image.Tile; opacity: 0.22; smooth: false
        }
        // the picture, chamfered through a mask
        Image {
            id: img
            anchors.fill: parent
            source: tile.image === "" ? "" : (tile.image.startsWith("/") ? "file://" + tile.image : tile.image)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            sourceSize.width: 480
            visible: false
        }
        // a film (a Deck's desktop) plays in Studio's player, which is there only while it plays
        Loader {
            id: film
            anchors.fill: parent
            readonly property string movie: tile.playing && tile.anim.endsWith(".mp4") ? "file://" + tile.anim : ""
            readonly property bool ready: !!item && item.ready
            asynchronous: true
            onMovieChanged: {
                source = "";
                if (movie) setSource("file://" + Quickshell.env("WELCOME_DIR") + "/../studio/ui/VideoPreview.qml",
                                     { movie: movie, running: true, fillMode: Image.PreserveAspectCrop });
            }
        }
        ShaderEffectSource {
            id: filmed
            anchors.fill: parent
            sourceItem: film.movie ? film : null
            hideSource: true
            visible: false
        }
        AnimatedImage {
            id: animImg
            anchors.fill: parent
            source: tile.playing && !film.movie ? "file://" + tile.anim : ""
            fillMode: Image.PreserveAspectCrop
            playing: tile.playing
            asynchronous: true
            visible: false
        }
        Chamfer {
            id: mask
            anchors.fill: parent
            cut: 14
            fill: "black"
            rainbowEdge: false
            edgeWidth: 0
            visible: false
            layer.enabled: true
        }
        MultiEffect {
            anchors.fill: parent
            visible: tile.moving
            source: film.movie ? filmed : animImg
            maskEnabled: true
            maskSource: mask
        }
        MultiEffect {
            anchors.fill: parent
            visible: tile.image !== "" && img.status === Image.Ready && !tile.moving
            source: img
            maskEnabled: true
            maskSource: mask
            brightness: tile.hot ? 0.03 : -0.05
        }
        Text {
            id: gl
            visible: tile.image === ""
            anchors.centerIn: parent
            text: tile.glyph
            font.family: Theme.fontGlyph
            font.pixelSize: tile.glyphPx > 0 ? tile.glyphPx * 0.8 : Math.min(parent.height * 0.44, 60)
            color: tile.selected ? Theme.hot : Theme.mix(Theme.rb(tile.index_ * 2), Theme.hot, 0.25)
            layer.enabled: true
            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.rb(tile.index_ * 2); shadowBlur: 0.8; shadowOpacity: 0.95
                                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 26; autoPaddingEnabled: true }
        }
        Chamfer {
            anchors.fill: parent
            cut: 14
            fill: "transparent"
            rainbowEdge: tile.selected
            edge: tile.hot ? Theme.accent : Theme.muted
            edgeOpacity: tile.selected ? 1 : (tile.hot ? 0.85 : 0.3)
            edgeWidth: tile.selected ? 2 : 1
            doubleEdge: tile.selected || tile.activeFocus
            inset: 5
            layer.enabled: tile.selected
            layer.effect: MultiEffect {
                shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.7; shadowOpacity: 0.7
                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 28; autoPaddingEnabled: true
            }
        }
        Star { visible: tile.pick; size: 20; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 9 }
        Chip {
            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8
            z: 2
            visible: tile.optInMotion && tile.anim !== "" && !Theme.calm && tile.enabled_
            small: true
            text: tile.previewRequested ? "Stop preview" : "Play preview"
            onClicked: tile.previewRequested = !tile.previewRequested
            onVisibleChanged: if (!visible) tile.previewRequested = false
        }
        Rectangle {
            visible: tile.busy
            anchors.fill: parent
            color: Theme.alpha(Theme.bg, 0.45)
            Text {
                anchors.centerIn: parent
                text: "●  ●  ●"
                color: Theme.hot
                font.pixelSize: 14
                SequentialAnimation on opacity { running: tile.busy; loops: Animation.Infinite
                    NumberAnimation { to: 0.3; duration: 380 } NumberAnimation { to: 1; duration: 380 } }
            }
        }
        Rectangle {
            id: tryBtn
            Accessible.role: Accessible.Button
            Accessible.name: tile.tryText + ", " + tile.title
            Accessible.onPressAction: tile.tried()
            visible: tile.tryable && (ma.containsMouse || tryMa.containsMouse || tile.activeFocus)
            anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 8
            width: tryRow.implicitWidth + 16; height: 26
            color: Theme.alpha(Theme.bg, 0.78)
            border.color: tryMa.containsMouse ? Theme.hot : Theme.accent
            border.width: 1
            Row {
                id: tryRow
                anchors.centerIn: parent
                spacing: 5
                Text { text: "▶"; color: Theme.hot; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter }
                Text { text: tile.tryText; color: Theme.hot; font.family: Theme.fontUi; font.pixelSize: 12; font.weight: Font.DemiBold }
            }
            MouseArea { id: tryMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: tile.tried() }
        }
    }
    Column {
        id: labels
        anchors.top: pic.bottom
        anchors.topMargin: 9
        width: parent.width
        spacing: 2
        Text {
            objectName: "lbl:tile"
            width: parent.width
            text: tile.title
            wrapMode: Text.Wrap
            maximumLineCount: 2
            lineHeight: 0.95
            elide: Text.ElideRight
            font.family: Theme.fontUi
            font.pixelSize: 14 * Theme.ts
            font.weight: Font.Bold
            color: tile.selected ? Theme.hot : Theme.fg
        }
        Text {
            visible: tile.showSub && tile.sub !== ""
            width: parent.width
            text: tile.sub
            wrapMode: tile.subLines > 1 ? Text.Wrap : Text.NoWrap
            elide: Text.ElideRight
            maximumLineCount: tile.subLines
            font.family: Theme.fontUi
            font.pixelSize: 12 * Theme.ts
            color: Theme.muted
        }
    }
    MouseArea {
        id: ma
        anchors.fill: pic
        hoverEnabled: true
        enabled: tile.enabled_
        cursorShape: Qt.PointingHandCursor
        onClicked: { tile.forceActiveFocus(); tile.clicked() }
        z: -1
    }
    Keys.onReturnPressed: tile.clicked()
    Keys.onSpacePressed: tile.tryable ? tile.tried() : tile.clicked()
}
