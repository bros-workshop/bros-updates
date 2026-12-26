import QtQuick
import QtQuick.Controls

// One thing that came in: a picture shows itself, anything else its name. Click to open, or drag it into another window.
AbstractButton {
    id: tile
    required property var item
    property color edge: "#5eeae8"
    property color side: "#bc90ff"
    property bool calm: false
    property bool fresh: false      // it came while you watched, so it flies in from the phone
    property bool landed: true
    property bool flew: false
    signal show()
    signal ready()                  // whole, and its picture is made
    readonly property bool whole: !!item.path
    readonly property bool picture: whole && !!item.preview     // app.py's own picture of it, never what the phone sent
    readonly property bool made: whole && !item.waits && (!picture || photo.status === Image.Ready || photo.status === Image.Error)
    onMadeChanged: if (made && !landed) ready()
    Component.onCompleted: { landed = !fresh; if (made && !landed) ready() }     // Decided once: later on, it isn't new anymore.
    readonly property bool film: /^video\//.test(item.kind)
    function land() { flew = !calm; landed = true; if (flew) settle.start() }
    readonly property bool lit: hovered || visualFocus || dragger.active
    enabled: whole
    hoverEnabled: true
    Accessible.name: item.name
    Accessible.description: whole ? "Open" : "On its way"
    Keys.onReturnPressed: click()
    readonly property string words: item.size < 1e6 ? Math.max(1, Math.round(item.size / 1e3)) + " KB" : item.size < 1e9 ? (item.size / 1e6).toFixed(item.size < 1e7 ? 1 : 0) + " MB" : (item.size / 1e9).toFixed(1) + " GB"

    ToolTip {   // The whole name. A phone wrote it, so it's plain text only: a tip on its own would read it as a web page.
        visible: tile.hovered && !dragger.active && Array.from(tile.item.name).length > (tile.picture ? 20 : 46)
        delay: 500; width: Math.min(implicitWidth, 420); padding: 10
        background: Rectangle { color: "#0c192b"; border.color: tile.edge }
        contentItem: Ink { objectName: "tip"; text: tile.item.name; pixels: 13; wrapMode: Text.Wrap }
    }

    property real glow: 0
    ParallelAnimation {   // It touches down.
        id: settle
        NumberAnimation { target: tile; property: "glow"; from: 1; to: 0; duration: 620; easing.type: Easing.OutCubic }
        SequentialAnimation {
            NumberAnimation { target: tile; property: "scale"; from: 1; to: .955; duration: 70; easing.type: Easing.OutQuad }
            NumberAnimation { target: tile; property: "scale"; to: 1; duration: 260; easing.type: Easing.OutBack; easing.overshoot: 3 }
        }
    }

    background: Rectangle {
        color: "#0c192b"
        border.width: tile.lit || tile.glow > 0 ? 2 : 1
        border.color: tile.visualFocus ? "white" : tile.lit ? tile.edge : Qt.alpha(tile.edge, .28 + .72 * tile.glow)
        Repeater {   // The light under it when it lands
            model: tile.glow > 0 ? 3 : 0
            delegate: Rectangle { required property int index; anchors.centerIn: parent; width: parent.width + 4 + index * 6 * (1.6 - tile.glow); height: width; color: "transparent"; border.width: 3; border.color: Qt.alpha(tile.edge, tile.glow * (.4 - index * .12)) }
        }
    }
    contentItem: Item {
        Image {
            id: photo
            anchors.fill: parent
            anchors.margins: tile.lit ? 2 : 1
            readonly property bool good: tile.picture && status !== Image.Error
            opacity: good && tile.landed ? 1 : 0; visible: opacity > 0
            Behavior on opacity { enabled: !tile.flew; NumberAnimation { duration: 320 } }
            source: tile.picture ? tile.item.preview : ""
            sourceSize: Qt.size(420, 420)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            Mark { visible: tile.film; anchors.centerIn: parent; width: 44; height: 44; kind: "play"; tint: "white" }
        }
        Column {
            visible: !photo.good && (tile.landed || !tile.whole)
            anchors.centerIn: parent
            width: parent.width - 24
            spacing: 8
            Mark { kind: tile.item.kind; tint: tile.edge; width: 38; height: 38; anchors.horizontalCenter: parent.horizontalCenter }
            Ink {
                width: parent.width; objectName: "name"; text: brief(tile.item.name, 46); pixels: 13; font.weight: Font.DemiBold; Accessible.name: tile.item.name
                horizontalAlignment: Text.AlignHCenter; maximumLineCount: 4; elide: Text.ElideRight; wrapMode: Text.Wrap
            }
            Ink { width: parent.width; text: tile.words; pixels: 12; color: "#a9bcd2"; horizontalAlignment: Text.AlignHCenter; visible: tile.whole }
        }
        Rectangle {   // A photo's name only while you point at it.
            visible: photo.visible && tile.lit
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 2 }
            height: 30; color: "#d8060d19"
            Ink { anchors { fill: parent; leftMargin: 10; rightMargin: 34 } text: tile.item.name; pixels: 12; wrapMode: Text.NoWrap; elide: Text.ElideMiddle }
        }
        AbstractButton {
            visible: tile.whole && tile.landed && tile.lit
            anchors { right: parent.right; bottom: parent.bottom; margins: 2 }
            width: 32; height: 30
            hoverEnabled: true
            Accessible.name: "Show in its folder"
            ToolTip.visible: hovered; ToolTip.text: "Show in its folder"; ToolTip.delay: 400
            contentItem: Mark { kind: "file"; tint: parent.hovered ? "white" : tile.edge; anchors.centerIn: parent; width: 18; height: 18 }
            onClicked: tile.show()
        }
        Rectangle {   // On its way: a line that fills.
            visible: !tile.landed
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 10 }
            height: 5; color: "#26374e"
            Rectangle { height: parent.height; width: parent.width * (tile.item.size ? tile.item.have / tile.item.size : 0); color: tile.edge }
        }
    }
    DragHandler { id: dragger; enabled: tile.whole; target: null; dragThreshold: 8 }
    Drag.active: dragger.active
    Drag.dragType: Drag.Automatic
    Drag.supportedActions: Qt.CopyAction
    Drag.mimeData: whole ? ({ "text/uri-list": item.uri + "\r\n" }) : ({})
    Drag.imageSource: picture ? item.preview : ""
    Drag.imageSourceSize: Qt.size(96, 96)
}
