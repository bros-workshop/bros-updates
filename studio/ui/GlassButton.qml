import QtQuick
import "adaptive" as A

// A button cut from the same glass as the panes, in its page's color.
A.Chip {
    id:cut
    required property OwnPage page
    property bool lead:false
    accent:page.tint
    implicitHeight:46;size:15;padding:0
    opacity:enabled?1:.42
    background:Item {
        A.Prism {
            anchors.fill:parent;edge:cut.accent;side:cut.page.side;beam:cut.lead||cut.hovered;rays:cut.lead?1:.35;calm:cut.page.app.calm
            body:Qt.tint("#0a1a2a",Qt.alpha(cut.accent,cut.down?.40:cut.hovered?.30:cut.lead?.22:.10))
        }
        Rectangle {anchors.fill:parent;anchors.margins:-4;color:"transparent";radius:8;border.color:"white";border.width:cut.ringed?2:0}
    }
    contentItem:A.Label {
        text:cut.text;font.pixelSize:cut.size;font.weight:Font.Bold;horizontalAlignment:Text.AlignHCenter
        color:Qt.tint("#ffffff",Qt.alpha(cut.accent,cut.hovered?.15:.45))
    }
    onActiveFocusChanged:if(activeFocus)page.reveal(this)
}
