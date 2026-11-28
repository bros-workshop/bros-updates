import QtQuick

Item {
    id: motion
    property string movie: ""
    property bool requested: false
    property bool suspended: false
    property int fillMode: Image.PreserveAspectFit

    readonly property bool running: visible && requested && Window.active && !suspended
    readonly property bool video: /\.(webm|mp4)$/i.test(movie)
    readonly property bool ready: video ? !!decoder.item?.ready : animated.status === Image.Ready

    anchors.fill: parent
    clip: true

    AnimatedImage {
        id: animated
        anchors.fill: parent
        source: motion.requested && !motion.video ? motion.movie : ""
        asynchronous: true
        cache: false
        visible: status === Image.Ready
        playing: motion.running && visible
        fillMode: motion.fillMode
    }
    Loader {
        id: decoder
        anchors.fill: parent
        asynchronous: true
        readonly property string asset: motion.requested && motion.video ? motion.movie : ""

        onAssetChanged: {
            // Recreate the output so a previous clip's frame cannot outlive its selection.
            source = "";
            if (asset)
                setSource("VideoPreview.qml", {
                    movie: asset,
                    fillMode: Qt.binding(() => motion.fillMode),
                    running: Qt.binding(() => motion.running)
                });
        }
    }
}
