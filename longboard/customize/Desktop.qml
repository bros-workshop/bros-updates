import QtQuick
import QtQuick.Window

// The desktop with nothing open, as large as the screen: your picture and the real bar. A stage that needs a desktop to
// show something on shrinks this one.
Item {
    id: desktop
    required property var studio
    readonly property alias found: bar.found
    readonly property alias plan: bar.plan
    readonly property alias plates: bar.plates
    readonly property bool ready: picture.status === Image.Ready && bar.ready
    width: Screen.width; height: Screen.height

    Image {
        id: picture
        anchors.fill: parent
        source: bar.found?.picture ? desktop.studio.localUrl(bar.found.picture) : ""
        sourceSize.width: 1600
        fillMode: Image.PreserveAspectCrop; asynchronous: true; mipmap: true
    }
    DesktopBar { id: bar; width: parent.width; studio: desktop.studio }
}
