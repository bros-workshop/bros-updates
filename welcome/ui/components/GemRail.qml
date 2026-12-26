import QtQuick
import QtQuick.Effects
import qs

// The progress rail: Top Shelf's faceted gems, one per chapter of the route. Hollow = ahead, filled in the deck
// color = done, white-hot with a glow = here, dim and slashed = skipped. Click a gem to jump there.
Item {
    id: rail
    property var chapters: []         // [{id, title}]
    property var status: ({})         // id -> todo|seen|done|skipped
    property string current: ""
    property string extra: ""         // e.g. the apps install pill
    signal jump(string id)
    implicitWidth: row.implicitWidth + (extra !== "" ? pill.width + 18 : 0)
    implicitHeight: 34

    Row {
        id: row
        spacing: 9
        anchors.verticalCenter: parent.verticalCenter
        Repeater {
            model: rail.chapters
            Item {
                id: gem
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: modelData.title + ", " + (here ? "you’re here" : st === "done" ? "done" : st === "skipped" ? "skipped" : "ahead")
                Accessible.onPressAction: rail.jump(modelData.id)
                Keys.onReturnPressed: rail.jump(modelData.id)
                Keys.onSpacePressed: rail.jump(modelData.id)
                width: 18; height: 26
                property string st: rail.status[modelData.id] || "todo"
                property bool here: modelData.id === rail.current
                Rectangle {
                    id: diamond
                    anchors.centerIn: parent
                    width: gem.here ? 13 : 10; height: width
                    rotation: 45
                    color: gem.here ? Theme.hot : (gem.st === "done" ? Theme.rb(index) : "transparent")
                    border.color: gem.here ? Theme.hot : (gem.st === "skipped" ? Theme.alpha(Theme.muted, 0.5) : Theme.rb(index))
                    border.width: 1.3
                    opacity: gem.st === "skipped" ? 0.5 : 1
                    Behavior on width { SpringAnimation { spring: Theme.spring; damping: Theme.damping } }
                    layer.enabled: gem.here || gem.st === "done"
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: gem.here ? Theme.hot : Theme.rb(index); shadowBlur: 0.6
                                                shadowOpacity: gem.here ? 0.95 : 0.6; shadowHorizontalOffset: 0; shadowVerticalOffset: 0
                                                blurMax: 14; autoPaddingEnabled: true }
                }
                Rectangle { visible: gem.st === "skipped"; anchors.centerIn: parent; width: 14; height: 1; rotation: -45; color: Theme.muted }
                MouseArea {
                    id: gma
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: rail.jump(modelData.id)
                }
                Rectangle {
                    visible: gma.containsMouse || gem.activeFocus
                    anchors.bottom: parent.top
                    anchors.bottomMargin: 6
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: tip.implicitWidth + 14; height: 24
                    color: Theme.alpha(Theme.bg, 0.92)
                    border.color: Theme.alpha(Theme.accent, 0.6)
                    Text { id: tip; anchors.centerIn: parent; text: modelData.title; color: Theme.fg; font.family: Theme.fontUi; font.pixelSize: 12 }
                }
            }
        }
    }
    Rectangle {
        id: pill
        visible: rail.extra !== ""
        anchors.left: row.right
        anchors.leftMargin: 18
        anchors.verticalCenter: parent.verticalCenter
        width: pillText.implicitWidth + 22; height: 24
        color: Theme.alpha(Theme.bg, 0.8)
        border.color: Theme.alpha(Theme.accent, 0.7)
        Text { id: pillText; Accessible.role: Accessible.StaticText; Accessible.name: text; anchors.centerIn: parent; text: rail.extra; color: Theme.fg; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 1 }
    }
}
