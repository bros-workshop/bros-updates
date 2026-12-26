import QtQuick
import QtQuick.Effects
import qs
import "../Glyphs.js" as G

// A house checkbox: a small chamfered glass box; checked = lit in the accent with a white-hot check; the label after it.
FocusScope {
    id: cb
    property string text: ""
    property string note: ""
    property bool checked: false
    signal toggled(bool checked)
    implicitWidth: row.implicitWidth + 6
    implicitHeight: 30
    activeFocusOnTab: true
    Accessible.role: Accessible.CheckBox
    Accessible.name: text
    Accessible.description: note
    Accessible.checkable: true
    Accessible.checked: checked
    Accessible.onPressAction: { checked = !checked; toggled(checked) }
    Accessible.onToggleAction: { checked = !checked; toggled(checked) }

    Row {
        id: row
        anchors.verticalCenter: parent.verticalCenter
        spacing: 10
        Item {
            width: 22; height: 22
            anchors.verticalCenter: parent.verticalCenter
            Chamfer {
                anchors.fill: parent
                cut: 5
                rainbowEdge: false
                edge: cb.checked || ma.containsMouse || cb.activeFocus ? Theme.accent : Theme.muted
                edgeOpacity: cb.checked ? 1 : 0.7
                edgeWidth: 1.3
                doubleEdge: cb.activeFocus
                inset: 3
                fill: cb.checked ? Theme.alpha(Theme.accent, 0.32) : Theme.alpha(Theme.bg, 0.5)
                layer.enabled: cb.checked
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.5; shadowOpacity: 0.8
                                            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 14; autoPaddingEnabled: true }
            }
            Text {
                anchors.centerIn: parent
                visible: cb.checked
                text: G.g("check")
                font.family: Theme.fontGlyph; font.pixelSize: 16
                color: Theme.hot
            }
        }
        Text {
            text: cb.text
            anchors.verticalCenter: parent.verticalCenter
            font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts; font.weight: Font.Medium
            color: cb.checked ? Theme.fg : Theme.alpha(Theme.fg, 0.8)
        }
        Text {
            visible: cb.note !== ""
            text: cb.note
            anchors.verticalCenter: parent.verticalCenter
            font.family: Theme.fontUi; font.pixelSize: 12 * Theme.ts
            color: Theme.muted
        }
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: { cb.forceActiveFocus(); cb.checked = !cb.checked; cb.toggled(cb.checked) }
    }
    Keys.onSpacePressed: { checked = !checked; toggled(checked) }
    Keys.onReturnPressed: { checked = !checked; toggled(checked) }
}
