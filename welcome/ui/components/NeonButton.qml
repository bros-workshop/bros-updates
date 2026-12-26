import QtQuick
import QtQuick.Effects
import qs

// A footer / action button: chamfered; `primary` = filled with the accent and a halo (Next), otherwise a quiet
// outline (Back, Skip). Hold-to-confirm optional (charges like Peace Out's destructive pucks).
FocusScope {
    id: b
    property string text: ""
    property string glyph: ""
    property bool primary: false
    property bool quiet: false
    property bool enabled_: true
    signal clicked()
    implicitWidth: row.implicitWidth + 36
    implicitHeight: 42
    activeFocusOnTab: enabled_
    enabled: enabled_
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: if (enabled_) clicked()
    opacity: enabled_ ? 1 : 0.35
    readonly property bool hot: ma.containsMouse || activeFocus

    Chamfer {
        anchors.fill: parent
        cut: 10
        rainbowEdge: b.primary
        edge: b.hot ? Theme.hot : Theme.muted
        edgeOpacity: b.quiet ? (b.hot ? 0.7 : 0.0) : (b.hot ? 1 : 0.5)
        fill: b.primary ? Theme.alpha(Theme.accent, b.hot ? 0.36 : 0.24) : (b.hot ? Theme.alpha(Theme.fg, 0.07) : "transparent")
        doubleEdge: b.activeFocus
        inset: 4
        layer.enabled: b.primary
        layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 0.7; shadowOpacity: b.hot ? 0.9 : 0.55
                                    shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 24; autoPaddingEnabled: true }
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 7
        Text { visible: b.glyph !== ""; text: b.glyph; font.family: Theme.fontGlyph; font.pixelSize: 16 * Theme.ts
               color: b.primary || b.hot ? Theme.hot : Theme.muted; anchors.verticalCenter: parent.verticalCenter }
        Text { objectName: "lbl:button"; text: b.text; font.family: Theme.fontUi; font.pixelSize: 15 * Theme.ts; font.weight: b.primary ? Font.Bold : Font.Medium
               color: b.primary || b.hot ? Theme.hot : Theme.alpha(Theme.fg, 0.75); anchors.verticalCenter: parent.verticalCenter }
    }
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; enabled: b.enabled_; cursorShape: Qt.PointingHandCursor
                onClicked: { b.forceActiveFocus(); b.clicked() } }
    Keys.onReturnPressed: if (enabled_) clicked()
    Keys.onSpacePressed: if (enabled_) clicked()
}
