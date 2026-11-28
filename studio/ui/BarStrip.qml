import QtQuick

Item {
    id: bar
    required property string source
    readonly property bool ready: artwork.status === Image.Ready
    property bool tile: false
    property var focusRegion: [480, 320]

    readonly property real nominalWidth: 1280
    readonly property real nominalHeight: 40
    readonly property real regionWidth: Math.min(nominalWidth, Math.max(1, Number(focusRegion[1]) || 320))
    readonly property real regionStart: Math.min(nominalWidth - regionWidth, Math.max(0, Number(focusRegion[0]) || 0))
    readonly property real scaleToFit: tile ? Math.min(width / regionWidth, height / nominalHeight) : width / nominalWidth

    Item {
        width: bar.tile ? Math.min(bar.width, bar.regionWidth * bar.scaleToFit) : bar.width
        height: bar.nominalHeight * bar.scaleToFit
        anchors.horizontalCenter: parent.horizontalCenter
        y: bar.tile ? (parent.height - height) / 2 : 0
        clip: true

        Image {
            id: artwork
            source: bar.source
            asynchronous: true
            x: bar.tile ? -bar.regionStart * bar.scaleToFit : 0
            width: bar.nominalWidth * bar.scaleToFit
            height: parent.height
        }
    }
}
