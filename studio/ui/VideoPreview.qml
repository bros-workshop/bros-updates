import QtQuick
import QtMultimedia

Item {
    id: preview
    required property url movie
    required property bool running
    required property int fillMode
    readonly property bool ready: output.sourceRect.width > 0 && player.error === MediaPlayer.NoError

    function updatePlayback() {
        if (running)
            player.play();
        else if (player.playbackState === MediaPlayer.PlayingState)
            player.pause();
    }
    onRunningChanged: updatePlayback()
    Component.onCompleted: updatePlayback()

    VideoOutput {
        id: output
        anchors.fill: parent
        visible: preview.ready
        fillMode: preview.fillMode === Image.PreserveAspectCrop ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
        endOfStreamPolicy: VideoOutput.KeepLastFrame
    }
    MediaPlayer {
        id: player
        source: preview.movie
        loops: MediaPlayer.Infinite
        videoOutput: output
    }
}
