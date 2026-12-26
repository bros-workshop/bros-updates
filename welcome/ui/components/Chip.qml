import QtQuick
import QtQuick.Effects
import qs

// A choice chip in Peace Out's geometry: small chamfers, a hairline edge; selected = white-hot label, a double
// neon edge and a halo; hover = the edge brightens and a foil sweep crosses it. The BrOS pick star sits after
// the label.
FocusScope {
    id: chip
    property string text: ""
    property string glyph: ""
    property bool selected: false
    property bool pick: false
    property bool enabled_: true
    property bool small: false
    property color tint: Theme.accent
    signal clicked()
    // the width a selected (bold) label needs, so selecting a chip never reflows its row (the pager wraps on it)
    implicitWidth: row.implicitWidth - label.implicitWidth + Math.max(label.implicitWidth, Math.ceil(boldW.advanceWidth)) + (small ? 26 : 34)
    implicitHeight: small ? 32 : 40
    TextMetrics { id: boldW; font.family: Theme.fontUi; font.pixelSize: (chip.small ? 13 : 15) * Theme.ts; font.weight: Font.Bold; text: chip.text }
    activeFocusOnTab: enabled_
    Accessible.role: Accessible.Button
    Accessible.name: text + (pick ? ", BrOS pick" : "")
    Accessible.checkable: selected
    Accessible.checked: selected
    Accessible.onPressAction: if (enabled_) clicked()
    opacity: enabled_ ? 1 : 0.38

    readonly property bool hot: selected || ma.containsMouse || activeFocus

    Chamfer {
        id: bg
        anchors.fill: parent
        cut: Theme.chamferSmall
        rainbowEdge: chip.selected
        edge: chip.hot ? chip.tint : Theme.muted
        edgeOpacity: chip.selected ? 1.0 : (chip.hot ? 0.9 : 0.35)
        edgeWidth: chip.selected ? 1.4 : 1
        doubleEdge: chip.selected || chip.activeFocus
        inset: 3.5
        fill: chip.selected ? Theme.alpha(chip.tint, 0.16) : (ma.containsMouse ? Theme.alpha(Theme.fg, 0.06) : Theme.alpha(Theme.bg, 0.35))
        layer.enabled: chip.selected
        layer.effect: MultiEffect {
            shadowEnabled: true; shadowColor: chip.tint; shadowBlur: 0.6; shadowOpacity: 0.65
            shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 20; autoPaddingEnabled: true
        }
        Behavior on edgeOpacity { NumberAnimation { duration: 140 } }
    }
    // foil sweep on hover
    Rectangle {
        id: foil
        width: parent.height * 1.4; height: parent.height
        rotation: 20
        x: -width
        opacity: 0.0
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.5; color: Theme.alpha(Theme.hot, 0.16) }
            GradientStop { position: 1.0; color: "transparent" }
        }
        clip: true
    }
    SequentialAnimation {
        id: sweep
        PropertyAction { target: foil; property: "opacity"; value: 1 }
        NumberAnimation { target: foil; property: "x"; from: -foil.width; to: chip.width; duration: 420; easing.type: Easing.OutCubic }
        PropertyAction { target: foil; property: "opacity"; value: 0 }
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 8
        Text {
            visible: chip.glyph !== ""
            text: chip.glyph
            font.family: Theme.fontGlyph
            font.pixelSize: (chip.small ? 15 : 18) * Theme.ts
            color: chip.selected ? Theme.hot : (chip.hot ? chip.tint : Theme.muted)
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            id: label
            objectName: "lbl:chip"
            text: chip.text
            font.family: Theme.fontUi
            font.pixelSize: (chip.small ? 13 : 15) * Theme.ts
            font.weight: chip.selected ? Font.Bold : Font.Medium
            color: chip.selected ? Theme.hot : (chip.hot ? Theme.fg : Theme.alpha(Theme.fg, 0.78))
            anchors.verticalCenter: parent.verticalCenter
        }
        Star { visible: chip.pick; size: 13; anchors.verticalCenter: parent.verticalCenter }
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        enabled: chip.enabled_
        cursorShape: Qt.PointingHandCursor
        onEntered: if (!Theme.calm) sweep.restart()
        onClicked: { chip.forceActiveFocus(); chip.clicked() }
    }
    Keys.onReturnPressed: chip.clicked()
    Keys.onSpacePressed: chip.clicked()
}
