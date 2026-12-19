import QtQuick
import qs

// Only the real view is loaded. No shell, settings backend, live radio
// readings or navigation handlers. Keyboard focus stays with the tour.
Rectangle {
    id: panel
    required property bool plugged
    color: "#fa0d1626"
    radius: 15
    border.color: "#648db3da"
    readonly property var catalog: ({cards: [
        ["wifi","Wi-Fi","Networks"], ["bluetooth","Bluetooth","Devices"],
        ["mixer","Mixer","Sound"], ["hardware","Hardware","Connected devices"],
        ["afterglow","Afterglow","Warmer at night"], ["caps","Caps Lock","Choose its job"],
        ["shortcuts","Shortcuts","Keys and gestures"], ["privacy","Privacy","Internet access"],
        ["updates","Updates","BrOS releases"], ["password","Password","Sign-in attempts"],
        ["saving","Power saving","Power profiles"], ["report","Report","Support details"],
        ["notices","Notices","Dismiss alerts"], ["fit","Mouse","Primary button"]
    ].map(row => ({id:row[0],title:row[1],detail:row[2]}))})
    readonly property var readings: ({
        wifi: {on:true,connected:true,label:"Connected"},
        bluetooth: {on:true,connected:false,label:"On"},
        mixer: {level:40,label:"Speakers · 40%"},
        hardware: {label:plugged ? "Practice headset connected" : "View connected devices"},
        afterglow: {label:"Off"}
    })
    Loader {
        anchors.fill: parent; anchors.margins: 2
        source: "file://" + Theme.root + "/studio/ui/adaptive/Prism.qml"
    }
    Loader {
        anchors.fill: parent; anchors.margins: 2
        focus: false
        Component.onCompleted: setSource("file://" + Theme.root + "/studio/ui/toggles/Home.qml", {
            catalog: panel.catalog, readings: Qt.binding(() => panel.readings),
            changing: "", message: Qt.binding(() => panel.plugged ? "Just connected · Practice headset" : "")
        })
    }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; hoverEnabled: true }
    Rectangle {
        x: parent.width*.75-12; y: 103
        width: parent.width-x-16; height: (parent.height-164)*.376+9
        radius: 13; color: "transparent"; border.width: 3; border.color: "#ffd28a"
        opacity: panel.plugged ? .94 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.less ? 0 : 320 } }
    }
}
