import QtQuick
import qs

// Only the real view is loaded. No shell, settings backend, live radio
// readings or navigation handlers. Keyboard focus stays with the tour.
Rectangle {
    id: panel
    required property bool plugged
    property var missing: []    // parts this PC doesn't have
    color: "#fa0d1626"
    radius: 15
    border.color: "#648db3da"
    // studio/test/t_toggles.py compares these with the home Toggles really opens on.
    readonly property var names: ({
        "": [["wifi","Wi-Fi","Networks"], ["bluetooth","Bluetooth","Pair devices"], ["mixer","Mixer","App volume"],
            ["hardware","Hardware","Devices"], ["afterglow","Afterglow","Night light"]],
        "Sound and alerts": [["boombox","Boombox","Sounds"], ["notifications","Notifications","History"],
            ["notices","Notices","Quiet time"], ["osd","Popups","Which ones"], ["bigbro","Big Bro","Assistant"],
            ["speakeasy","Speak Easy","Talk to type"],
            ["highfive","High Five","Hand gestures"], ["arcade","Arcade","Game sound"]],
        "Desktop": [["shortcuts","Shortcuts","Key bindings"], ["caps","Caps Lock","Key behavior"],
            ["launcher","Launcher","Frequent apps"], ["fit","Fit","Mouse buttons"], ["drip","Drip","Which windows"],
            ["motion","Less motion","Calmer screen"], ["reader","Read Aloud","Spoken screen"], ["studio","Studio","Live changes"]],
        "This computer": [["saving","Send","Energy"], ["clock","Clock","Date and time"], ["keyboard","Keyboard","Layout"], ["updates","BrOS","Updates"],
            ["boot","Drop In","Startup timing"], ["roam","Roam","Wi-Fi roaming"], ["apps","Apps","App manager"],
            ["peek","Quick Peek","Look at files"], ["backpack","Backpack","Your files"]],
        "Privacy and help": [["privacy","Privacy","Your data"], ["password","Bouncer","Passwords"], ["home-base","Home Base","Swipe at home"],
            ["walkthrough","Walk Through","Tutorial"], ["report","Bro Signal","Support"]]
    })
    function cards(rows) { return rows.filter(row => missing.indexOf(row[0]) < 0).map(row => ({id:row[0],title:row[1],detail:row[2]})) }
    readonly property var catalog: ({
        first: cards(names[""]),
        groups: Object.keys(names).filter(title => title).map(title => ({title: title, cards: cards(names[title])}))
    })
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
        id: view
        anchors.fill: parent; anchors.margins: 2
        focus: false
        Component.onCompleted: setSource("file://" + Theme.root + "/studio/ui/toggles/Home.qml", {
            catalog: panel.catalog, readings: Qt.binding(() => panel.readings),
            changing: "", message: Qt.binding(() => panel.plugged ? "Just connected · Practice headset" : "")
        })
    }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; hoverEnabled: true }
    Rectangle {
        readonly property rect spot: view.item ? view.item.quickSpot("hardware") : Qt.rect(0,0,0,0)
        x: view.x + spot.x - 4; y: view.y + spot.y - 4
        width: spot.width + 8; height: spot.height + 8
        radius: 13; color: "transparent"; border.width: 3; border.color: "#ffd28a"
        opacity: panel.plugged ? .94 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.less ? 0 : 320 } }
    }
}
