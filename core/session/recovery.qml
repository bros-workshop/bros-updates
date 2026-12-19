import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Wayland

ShellRoot {
    id: recovery
    // The empty-desktop picture is always below applications, even during
    // the initial Wayland enumeration or when a client appears mid-retry.
    readonly property bool hasApps: ToplevelManager.toplevels.values.length > 0

    // Wait for the initial list of windows before requesting keyboard focus.
    Timer { id: settled; running: true; interval: 300 }

    component Shelf: Canvas {
        property color edge: "#86faff"
        onPaint: {
            const c = getContext("2d"), w = width, h = height, k = 11
            c.reset()
            c.beginPath()
            c.moveTo(k, 1); c.lineTo(w-k, 1); c.lineTo(w-1, k); c.lineTo(w-1, h-k)
            c.lineTo(w-k, h-1); c.lineTo(k, h-1); c.lineTo(1, h-k); c.lineTo(1, k)
            c.closePath()
            c.fillStyle = "#161a22"; c.fill()
            c.lineWidth = 2; c.strokeStyle = edge; c.stroke()
        }
    }
    component Copy: Text {
        font.family: "Inter"
        color: "#f3f6ff"
        textFormat: Text.PlainText
    }
    component Retry: Button {
        id: button
        property bool showKey: false
        implicitWidth: showKey ? 266 : 142
        implicitHeight: showKey ? 58 : 44
        text: "Try again"
        onClicked: Qt.exit(42)
        Keys.onReturnPressed: clicked()
        Keys.onEnterPressed: clicked()
        background: Shelf { opacity: button.down ? 0.65 : 1 }
        contentItem: Row {
            spacing: 16
            leftPadding: button.showKey ? 14 : 0
            Rectangle {
                visible: button.showKey
                anchors.verticalCenter: parent.verticalCenter
                width: 72; height: 32; radius: 5; color: "#58e4e4"
                Copy { anchors.centerIn: parent; text: "Enter"; color: "#0b171d"; font.bold: true; font.pixelSize: 17 }
            }
            Copy {
                anchors.verticalCenter: parent.verticalCenter
                width: button.showKey ? 130 : button.availableWidth
                horizontalAlignment: Text.AlignHCenter
                text: button.text; font.bold: true; font.pixelSize: button.showKey ? 22 : 17
                color: button.hovered ? "#86faff" : "#f3f6ff"
            }
        }
    }

    PanelWindow {
        visible: recovery.hasApps
        anchors { top: true; right: true }
        margins { top: 22; right: 22 }
        readonly property real factor: Math.min(1.7, Math.max(1, screen.height / 1200))
        implicitWidth: Math.round(416 * factor)
        implicitHeight: Math.round(174 * factor)
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "bros-shelf-retry"
        WlrLayershell.layer: WlrLayer.Top
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
        Shelf {
            width: 416; height: 174
            transformOrigin: Item.TopLeft
            scale: parent.width / 416
            edge: "#455968"
            Rectangle { x: 2; y: 20; width: 4; height: parent.height - 40; color: "#58e4e4" }
            Copy { x: 26; y: 20; text: "The Top Shelf stopped."; font.pixelSize: 23; font.bold: true }
            Copy { x: 26; y: 60; text: "Your apps are still open."; font.pixelSize: 18; color: "#b9c4d9" }
            Retry { anchors { right: parent.right; bottom: parent.bottom; margins: 20 } }
        }
    }
    PanelWindow {
        visible: !recovery.hasApps
        anchors { top: true; bottom: true; left: true; right: true }
        color: "#0b0d12"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "bros-desktop-retry"
        WlrLayershell.layer: WlrLayer.Bottom
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        Item {
            anchors.centerIn: parent
            width: 720; height: 720
            scale: Math.min(parent.width, parent.height) / 720
            Image {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 117; width: 240; height: 240
                source: "file://" + Quickshell.env("HYPRBRO_ROOT") + "/dropin/brand/house/BrOS-badge-1024.png"
                mipmap: true
            }
            Copy { anchors.horizontalCenter: parent.horizontalCenter; y: 360; text: "The desktop stopped."; font.pixelSize: 32; font.bold: true }
            Copy { anchors.horizontalCenter: parent.horizontalCenter; y: 412; text: "BrOS tried to bring it back."; font.pixelSize: 21; color: "#b9c4d9" }
        }
    }
    // A bottom layer cannot receive Enter before a pointer click. Only the
    // action needs focus, and it goes away as soon as any app opens.
    PanelWindow {
        visible: !settled.running && !recovery.hasApps
        readonly property real unit: Math.min(screen.width, screen.height) / 720
        implicitWidth: Math.ceil(266 * unit)
        implicitHeight: Math.ceil(58 * unit)
        anchors.top: true
        margins.top: Math.round(screen.height / 2 + 124 * unit)
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "bros-desktop-retry-action"
        WlrLayershell.layer: WlrLayer.Top
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
        Retry {
            anchors.centerIn: parent
            scale: parent.width / 266
            showKey: true
            focus: true
        }
    }
}
