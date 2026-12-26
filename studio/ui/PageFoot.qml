import QtQuick
import "adaptive" as A

// The last change can be undone from the foot of the page. A page that couldn't be read says why.
Row {
    id:foot
    required property OwnPage panel
    visible:!!panel.page.fact_error||!!panel.undoes
    spacing:8
    A.Label {width:parent.width-back.width-8;height:34;font.pixelSize:13;color:"#ffd0a4";text:foot.panel.page.fact_error||""}
    A.Chip {
        id:back;visible:!!foot.panel.undoes;width:Math.max(154,implicitWidth);enabled:!foot.panel.busy
        text:"Undo "+foot.panel.undoes;onClicked:foot.panel.undo()
    }
}
