import QtQuick
import QtQuick.Window
import "../../dropin/customize" as Boot

// What a restart ends on: the real sign-in screen, or the boot animation going straight to the desktop.
Item {
    id: stage
    required property var studio
    required property var option
    required property var candidate
    property bool resting: false
    readonly property bool asks: candidate !== "off"
    readonly property bool ready: true
    readonly property bool moving: visible && !resting && !studio.calm && Window.active
    // A computer without the sign-in theme's parts, or one still making them.
    Image {
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * 16 / 9)); height: Math.floor(width * 9 / 16)
        visible: stage.asks && !signIn.item?.ready
        source: "file://" + stage.studio.rootPath + "/bouncer/customize/password/login-form.png"
        asynchronous: true; mipmap: true; sourceSize.width: 1600; fillMode: Image.PreserveAspectCrop
    }
    Loader {
        id: signIn
        anchors.fill: parent
        opacity: item?.ready ? 1 : 0
        active: stage.asks
        sourceComponent: Boot.SignInStage {
            studio: stage.studio
            option: ({key: "dropin.greeter"})
            candidate: true
            resting: stage.resting
        }
    }
    Rectangle {
        visible: !stage.asks
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * 16 / 9)); height: Math.floor(width * 9 / 16)
        color: "black"; clip: true
        Loader {
            anchors.fill: parent
            active: !stage.asks && stage.moving
            sourceComponent: Boot.SplashStage {
                studio: stage.studio
                option: ({key: "dropin.plymouth"})
                candidate: "torus"
                resting: !stage.moving
            }
        }
        Image {
            id: desktop
            anchors.fill: parent
            asynchronous: true; sourceSize.width: 1600; fillMode: Image.PreserveAspectCrop
            source: "file://" + stage.studio.rootPath + "/showoff/film/clips/desktop-golden-era.jpg"
            opacity: stage.moving && !arrival.there ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: stage.moving ? 700 : 0; easing.type: Easing.OutCubic } }
        }
        // The computer starts, then the desktop is there. Then it starts again.
        Timer {
            id: arrival
            property bool there: false
            running: !stage.asks && stage.moving; repeat: true
            interval: there ? 5200 : 3400
            onTriggered: there = !there
            onRunningChanged: there = false
        }
    }
}
