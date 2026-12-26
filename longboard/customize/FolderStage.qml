import QtQuick

// The folders behind Yours, each shown by the pictures in it.
Item {
    id: stage
    required property var studio
    required property var option
    required property var candidate
    property bool resting: false
    readonly property var folder: (option.choices || []).find(c => c.value === candidate) || option.choices?.[0] || null
    readonly property var files: folder?.files || []

    component Sheet: Item {
        id: sheet
        property var files: []
        property int most: 12
        property int gap: 6
        // One picture on a tile takes all of it.
        readonly property bool fills: most === 1
        readonly property int count: Math.min(most, files.length)
        // The columns that show the pictures largest.
        readonly property int columns: {
            let best = 1, size = 0
            for (let n = 1; n <= count; n++) {
                const w = Math.min((width + gap) / n - gap, ((height + gap) / Math.ceil(count / n) - gap) * 16 / 9)
                if (w > size) { size = w; best = n }
            }
            return best
        }
        readonly property int rows: Math.ceil(count / columns)
        readonly property real wide: Math.min((width + gap) / columns - gap, ((height + gap) / Math.max(1, rows) - gap) * 16 / 9)
        Grid {
            anchors.centerIn: parent; columns: sheet.columns; spacing: sheet.gap
            Repeater {
                model: sheet.count
                Image {
                    required property int index
                    width: sheet.fills ? sheet.width : Math.floor(sheet.wide); height: sheet.fills ? sheet.height : Math.floor(width * 9 / 16)
                    source: stage.studio.localUrl(sheet.files[index]); sourceSize.width: 480
                    asynchronous: true; mipmap: true; fillMode: Image.PreserveAspectCrop; clip: true
                }
            }
        }
    }
    Rectangle { anchors.fill: parent; color: "#091422" }
    Sheet { anchors { fill: parent; margins: 18; bottomMargin: 52 } files: stage.files; gap: 10 }
    Text {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 17 }
        visible: !!stage.folder
        text: {
            const all = stage.folder?.count || 0, more = all - Math.min(12, stage.files.length)
            return !all ? "No pictures in here" : more > 0 ? "and " + more + " more" : all + (all === 1 ? " picture" : " pictures")
        }
        color: "#a7ccdb"; font.family: "Inter"; font.pixelSize: 15
    }
    readonly property Component face: Component {
        Item {
            id: small
            property string key
            property var value
            readonly property var files: (stage.option.choices || []).find(c => c.value === value)?.files || []
            Rectangle { anchors.fill: parent; color: "#091422" }
            Sheet { anchors { fill: parent; margins: 3 } files: small.files; most: small.files.length >= 4 ? 4 : 1; gap: 3 }
        }
    }
}
