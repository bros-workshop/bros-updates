// Test shell for the NESTED kickflip compositor only: a wallpaper (background layer) and a bar (top layer)
// on every output, so faces carry realistic shell layers. Started by test/nested-test.sh with a scratch
// XDG_* environment; never run this against the live session.
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland

ShellRoot {
    Variants {
        model: Quickshell.screens
        delegate: Component {
            Item {
                id: root
                required property var modelData

                PanelWindow {
                    id: wpWin
                    screen: root.modelData
                    WlrLayershell.layer: WlrLayer.Background
                    WlrLayershell.namespace: Quickshell.env("KF_EMPTY_FACES") === "1" ? "noctalia-wallpaper" : "kf-test-wallpaper"
                    anchors { top: true; bottom: true; left: true; right: true }
                    exclusionMode: ExclusionMode.Ignore
                    color: "#0b0d12"
                    // KF_WS_WALLPAPERS="a.jpg;b.jpg;...": a per-workspace wallpaper at rest, like longboard's bro-sendd:
                    // it switches KF_WS_DELAY_MS after the workspace event, with a KF_WS_FADE_MS crossfade
                    property var wsList: (Quickshell.env("KF_WS_WALLPAPERS") || "").split(";").filter(s => s.length > 0)
                    property var hmon: Hyprland.monitorFor(root.modelData)
                    property int wsId: hmon && hmon.activeWorkspace ? hmon.activeWorkspace.id : 1
                    property string target: "file://" + (wsList.length > 0 && wsId > 0 ? wsList[(wsId - 1) % wsList.length] : Quickshell.env("KF_WALLPAPER"))
                    property string shown: target
                    property string previous: target
                    onTargetChanged: switchDelay.restart()
                    Timer {
                        id: switchDelay
                        interval: Number(Quickshell.env("KF_WS_DELAY_MS") || "0") + 1
                        onTriggered: {
                            wpWin.previous = wpWin.shown;
                            wpWin.shown = wpWin.target;
                            fadeIn.restart();
                        }
                    }
                    Image {
                        anchors.fill: parent
                        source: wpWin.previous
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: false
                        smooth: true
                    }
                    Image {
                        id: frontImage
                        anchors.fill: parent
                        source: wpWin.shown
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: false
                        smooth: true
                    }
                    NumberAnimation {
                        id: fadeIn
                        target: frontImage
                        property: "opacity"
                        from: Number(Quickshell.env("KF_WS_FADE_MS") || "0") > 0 ? 0 : 1
                        to: 1
                        duration: Number(Quickshell.env("KF_WS_FADE_MS") || "0")
                    }
                }

                // stand-in for the cursor plasma: a bottom layer named "cursor-fluid" that animates (commits
                // every frame). kickflip must keep it off the faces and must not re-render faces because of it.
                PanelWindow {
                    screen: root.modelData
                    visible: Quickshell.env("KF_FAKE_PLASMA") === "1"
                    WlrLayershell.layer: WlrLayer.Bottom
                    WlrLayershell.namespace: "cursor-fluid"
                    anchors { top: true; bottom: true; left: true; right: true }
                    exclusionMode: ExclusionMode.Ignore
                    color: "transparent"
                    Rectangle {
                        id: blob
                        width: 360; height: 360; radius: 180
                        x: parent.width * 0.5 - 180 + Math.cos(t * 2) * 260
                        y: parent.height * 0.5 - 180 + Math.sin(t * 3) * 160
                        property real t: 0
                        NumberAnimation on t { from: 0; to: 6.283; duration: 4000; loops: Animation.Infinite }
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: "#c0ff00ff" }
                            GradientStop { position: 1.0; color: "#c000ffff" }
                        }
                    }
                }

                PanelWindow {
                    screen: root.modelData
                    WlrLayershell.layer: WlrLayer.Top
                    WlrLayershell.namespace: "kf-test-bar"
                    anchors { top: true; left: true; right: true }
                    implicitHeight: 34
                    exclusiveZone: 34
                    color: "#dd161a22"
                    Row {
                        anchors.left: parent.left
                        anchors.leftMargin: 14
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 10
                        Repeater {
                            model: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
                            delegate: Rectangle { width: 14; height: 14; radius: 7; color: modelData }
                        }
                    }
                    Text {
                        anchors.centerIn: parent
                        text: "HyprBro  ·  kickflip test bar  ·  " + root.modelData.name
                        color: "#e8ecf4"
                        font.pixelSize: 15
                        font.bold: true
                    }
                }
            }
        }
    }
}
