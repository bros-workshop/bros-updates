import QtQuick

// One panel of a set with the desktops it is on.
Item {
    id: panel
    required property var stage
    property var what: null
    property int at: 0
    property int count: 1
    property bool picked: false
    readonly property var on: stage.desktopsOf(at, count)
    clip: true
    Image {
        anchors.fill: parent
        source: panel.what ? panel.stage.studio.localUrl(panel.what.small || panel.what.file) : ""
        asynchronous: true; mipmap: true; sourceSize.width: 480; fillMode: Image.PreserveAspectCrop
    }
    Rectangle {
        x: 5; y: 5; width: number.implicitWidth + 12; height: 20; radius: 5
        color: panel.picked ? "#63f6f5" : "#d9091422"
        Text {
            id: number
            anchors.centerIn: parent; text: panel.on.join(" · ")
            color: panel.picked ? "#091924" : "#ecf8ff"; font.family: "Inter"; font.pixelSize: 13; font.weight: Font.Bold
        }
    }
    Rectangle { visible: panel.picked; anchors.fill: parent; color: "transparent"; border.width: 2; border.color: "#63f6f5" }
}
