import QtQuick
import "../../studio/ui/adaptive" as A

// The page of a set's order: its panels as large as they fit, to drag from desktop to desktop.
Item {
    id: row
    required property var stage
    property var host: null
    PanelOrder {
        id: panels
        width: parent.width; room: parent.height - 34
        stage: row.stage; mode: row.stage.option.key.slice(11); list: row.stage.shown.length > 1 ? row.stage.shown : []
        onPointedChanged: row.stage.pointed = pointed
        onMoved: list => row.stage.put(row.host, row.stage.option.key, list)
    }
    A.Label {
        y: panels.height + 10; height: 22; width: parent.width; visible: panels.shown.length > 1
        text: "Drag a panel to another desktop."; font.pixelSize: 14; color: "#b4cddd"
    }
}
