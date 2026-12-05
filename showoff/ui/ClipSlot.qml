import QtQuick
import QtMultimedia

// One of the clip player's decoders and the picture it feeds (showoff/ui/clips.qml keeps three). A slot is loaded
// with a playlist entry ahead of time and parks on the first wanted frame, decoded and ready; start() lets it run.
Item {
    id: slot

    property int entry: -1              // playlist index held, -1 while free
    property string state_: "free"      // free | loading | ready | playing | frozen | broken
    property real startMs: 0            // where in the file it waits, then starts from
    property int startFrame: 0          // the same as a frame, known once loaded
    property real fps: 60
    property int fileFrames: 0          // frames in the file, known once loaded
    property int pushes: 0              // frames handed to the picture since start()
    property int pauseAfter: 0          // freeze once this many have been (0: run to the end of the file)
    property bool shown: false
    property alias loops: player.loops
    property real rate: 1               // the player's phase lock nudges this

    signal ready()
    signal pushed()
    signal broke(string why)

    property bool wantFrame: false
    property bool parked: false

    function load(index, url, fromMs) {
        unload();
        entry = index;
        startMs = fromMs;
        startFrame = 0;
        state_ = "loading";
        player.source = url;
    }

    function unload() {
        state_ = "free";
        entry = -1;
        shown = false;
        wantFrame = false;
        parked = false;
        pushes = 0;
        pauseAfter = 0;
        fileFrames = 0;
        rate = 1;
        player.stop();
        player.source = "";
    }

    // The media position (whole ms) that parks on file frame n. Qt shows the frame *before* an exact frame boundary,
    // so aim a little inside frame n ...
    function positionOf(n) { return n > 0 ? Math.floor(n * 1000 / fps) + 3 : 0; }
    // ... and its clock then runs that much ahead of the frame times, so set running that much later.
    readonly property real startDelay: startFrame > 0 ? positionOf(startFrame) - startFrame * 1000 / fps : 0

    function park() {
        if (parked || state_ !== "loading") return;
        parked = true;
        var f = player.metaData.value(MediaMetaData.VideoFrameRate);
        if (f > 1) fps = f;
        fileFrames = Math.max(1, Math.round(player.duration * fps / 1000));
        startFrame = Math.max(0, Math.min(Math.round(startMs * fps / 1000), fileFrames - 1));
        wantFrame = true;
        if (startFrame > 0) player.position = positionOf(startFrame);
        player.pause();
    }

    function start() {
        pushes = 0;
        state_ = "playing";
        player.play();
    }

    // Only ever before the file's own end: asking an ended player to pause rewinds it to the first frame.
    function freeze() {
        if (state_ !== "playing" || player.mediaStatus === MediaPlayer.EndOfMedia) return;
        state_ = "frozen";
        player.pause();
    }

    VideoOutput {
        id: output
        anchors.fill: parent
        fillMode: VideoOutput.PreserveAspectFit
        endOfStreamPolicy: VideoOutput.KeepLastFrame
        opacity: slot.shown ? 1 : 0         // not `visible`: a hidden slot keeps its first frame uploaded and ready
    }

    MediaPlayer {
        id: player
        videoOutput: output                 // no audio output: the show's sound is the score, played elsewhere
        playbackRate: slot.rate
        onMediaStatusChanged: {
            if (mediaStatus === MediaPlayer.LoadedMedia || mediaStatus === MediaPlayer.BufferedMedia) slot.park();
            else if (mediaStatus === MediaPlayer.EndOfMedia && slot.state_ === "playing") slot.state_ = "frozen";
            else if (mediaStatus === MediaPlayer.InvalidMedia && slot.state_ === "loading") {
                slot.state_ = "broken";
                slot.broke("not a playable file");
            }
        }
        onErrorOccurred: (error, text) => {
            if (slot.state_ === "free") return;
            slot.state_ = "broken";
            slot.broke(text);
        }
    }

    Connections {
        target: output.videoSink
        function onVideoFrameChanged() {
            if (slot.state_ === "loading" && slot.wantFrame) {
                slot.wantFrame = false;
                slot.state_ = "ready";
                slot.ready();
            } else if (slot.state_ === "playing") {
                slot.pushes += 1;
                if (slot.pauseAfter > 0 && slot.pushes >= slot.pauseAfter) slot.freeze();
                slot.pushed();
            }
        }
    }
}
