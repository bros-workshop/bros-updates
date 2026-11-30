import QtQuick
import qs

// Bouncer's tube, as a curtain over the stage: warmUp() = a white-hot line opens out of black into the picture;
// collapse() = the picture squashes into the line, the line pinches to a dot, phosphor afterglow, black.
// Less motion: a plain fade both ways (no line, no flash).
Item {
    id: crt
    anchors.fill: parent
    property real open: 0          // 0 black, 1 picture
    property real lineW: 0         // the white-hot line's width (0..1 of the screen)
    property real lineA: 0
    property real dot: 0
    signal collapsed()

    function warmUp() { Theme.less ? fadeIn.restart() : warm.restart() }
    function collapse(fast) { fast ? quick.restart() : (Theme.less ? fadeOut.restart() : fold.restart()) }

    // black halves that part from the middle
    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                height: parent.height / 2 * (1 - crt.open); color: "black" }
    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                height: parent.height / 2 * (1 - crt.open); color: "black" }
    // the scanlined line
    Rectangle {
        anchors.centerIn: parent
        width: parent.width * crt.lineW
        height: Math.max(2, parent.height * 0.006 + parent.height * crt.open * 0.02)
        opacity: crt.lineA
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.12; color: Theme.alpha(Theme.accent, 0.9) }
            GradientStop { position: 0.5; color: Theme.hot }
            GradientStop { position: 0.88; color: Theme.alpha(Theme.accent2, 0.9) }
            GradientStop { position: 1.0; color: "transparent" }
        }
        Image { anchors.fill: parent; source: Theme.scanlines; fillMode: Image.Tile; opacity: 0.35; smooth: false }
    }
    // the dot and its afterglow
    Rectangle {
        anchors.centerIn: parent
        width: 10 + 30 * crt.dot; height: width; radius: width / 2
        opacity: crt.dot
        color: Theme.hot
        Rectangle { anchors.centerIn: parent; width: parent.width * 3; height: width; radius: width / 2
                    color: Theme.alpha(Theme.accent, 0.18) }
    }
    // a full black sheet for the fades (less motion) and the end
    Rectangle { id: sheet; anchors.fill: parent; color: "black"; opacity: 0 }

    SequentialAnimation {
        id: warm
        ScriptAction { script: { crt.open = 0; crt.lineW = 0; crt.lineA = 0; crt.dot = 0; sheet.opacity = 0 } }
        PauseAnimation { duration: 250 }
        ParallelAnimation {
            NumberAnimation { target: crt; property: "lineA"; to: 1; duration: 90 }
            NumberAnimation { target: crt; property: "lineW"; to: 1; duration: 420; easing.type: Easing.OutExpo }
        }
        PauseAnimation { duration: 120 }
        ParallelAnimation {
            NumberAnimation { target: crt; property: "open"; to: 1; duration: 620; easing.type: Easing.OutCubic }
            NumberAnimation { target: crt; property: "lineA"; to: 0; duration: 700; easing.type: Easing.InQuad }
        }
    }
    SequentialAnimation {
        id: fadeIn
        ScriptAction { script: { crt.open = 1; crt.lineA = 0; crt.dot = 0; sheet.opacity = 1 } }
        NumberAnimation { target: sheet; property: "opacity"; to: 0; duration: 900; easing.type: Easing.InOutQuad }
    }
    SequentialAnimation {
        id: fold
        ScriptAction { script: { crt.lineW = 1 } }
        ParallelAnimation {
            NumberAnimation { target: crt; property: "open"; to: 0; duration: 260; easing.type: Easing.InCubic }
            NumberAnimation { target: crt; property: "lineA"; to: 1; duration: 200 }
        }
        ParallelAnimation {
            NumberAnimation { target: crt; property: "lineW"; to: 0; duration: 240; easing.type: Easing.InExpo }
            NumberAnimation { target: crt; property: "dot"; to: 1; duration: 200 }
        }
        NumberAnimation { target: crt; property: "lineA"; to: 0; duration: 60 }
        NumberAnimation { target: crt; property: "dot"; to: 0; duration: 520; easing.type: Easing.OutQuad }
        ScriptAction { script: { sheet.opacity = 1; crt.collapsed() } }
    }
    SequentialAnimation {
        id: fadeOut
        NumberAnimation { target: sheet; property: "opacity"; to: 1; duration: 600; easing.type: Easing.InOutQuad }
        ScriptAction { script: crt.collapsed() }
    }
    SequentialAnimation {
        id: quick
        ScriptAction { script: { warm.stop(); fadeIn.stop(); fold.stop(); fadeOut.stop() } }
        NumberAnimation { target: sheet; property: "opacity"; to: 1; duration: Theme.less ? 220 : 160 }
        ScriptAction { script: crt.collapsed() }
    }
}
