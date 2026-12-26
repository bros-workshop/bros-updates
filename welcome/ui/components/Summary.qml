import QtQuick
import qs
import "../Glyphs.js" as G

// The closing card's "your setup": one row per big choice, the BrOS star where it matches the recommendation.
Column {
    id: sm
    property var items: []
    spacing: 7
    Text { Accessible.role: Accessible.Heading; Accessible.name: "Your setup"; objectName: "lbl:summary-heading"; text: "YOUR SETUP"; font.family: Theme.fontHud; font.pixelSize: 12 * Theme.ts; font.letterSpacing: 2.4; color: Theme.muted; visible: sm.items.length > 0 }
    Grid {
        columns: 2
        columnSpacing: 26
        rowSpacing: 7
        width: sm.width
        Repeater {
            model: sm.items
            Row {
                width: (sm.width - 26) / 2
                spacing: 9
                Text { text: G.g(modelData.glyph || "sparkle"); font.family: Theme.fontGlyph; font.pixelSize: 15; color: Theme.rb(index); anchors.verticalCenter: parent.verticalCenter }
                Text { Accessible.role: Accessible.StaticText; Accessible.name: text; objectName: "lbl:summary-label"; text: modelData.label; color: Theme.muted; font.family: Theme.fontUi; font.pixelSize: 13 * Theme.ts; width: 96; anchors.verticalCenter: parent.verticalCenter }
                Text { Accessible.role: Accessible.StaticText; Accessible.name: text; objectName: "lbl:summary-value"; text: modelData.value; color: Theme.hot; font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts; font.weight: Font.Bold
                       elide: Text.ElideRight; width: Math.min(implicitWidth, parent.width - 140); anchors.verticalCenter: parent.verticalCenter }
                Star { visible: !!modelData.pick; size: 12; anchors.verticalCenter: parent.verticalCenter }
            }
        }
    }
}
