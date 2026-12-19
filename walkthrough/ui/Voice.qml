import QtQuick
import QtMultimedia

// Bruddy's recorded lines in Show Me Around, one at a time. The director says which and when; this only plays them.
// A line that gets cut fades for a twentieth of a second first, so it stops without a click.
Item {
    id: voice
    property bool paused: false
    property var line: null             // {file, id}: the one playing
    property var next: null             // the one waiting for the fade
    readonly property bool busy: player.playbackState === MediaPlayer.PlayingState
    signal quiet()                      // a cut finished
    signal said(int id, bool ok)

    // The director can cut a word immediately and still leave a little space before the reply.
    Timer { id: breath; onTriggered: if (voice.line && !voice.paused) player.play() }
    function say(m) { next = m; cut(); }
    function hush() { next = null; cut(); }
    function cut() { if (!busy) swap(); else if (!fade.running) fade.start(); }
    function swap() {
        fade.stop();
        breath.stop();
        line = null;                    // stopping isn't the end of a line, so nothing is reported for it
        player.stop();
        out.volume = 1;
        if (next) {
            line = next; next = null;
            player.source = "file://" + line.file;
            if (line.delay > 0) {
                breath.interval = line.delay;
                breath.start();
            } else if (!paused) player.play();
        } else quiet();
    }
    function over(ok) {
        if (!line) return;
        const id = line.id;
        line = null;
        said(id, ok);
    }
    onPausedChanged: if (line) { if (paused) player.pause(); else if (!breath.running) player.play(); }

    NumberAnimation { id: fade; target: out; property: "volume"; to: 0; duration: 50; onFinished: voice.swap() }
    MediaPlayer {
        id: player
        audioOutput: AudioOutput { id: out }
        onMediaStatusChanged: if (mediaStatus === MediaPlayer.EndOfMedia) voice.over(true)
                              else if (mediaStatus === MediaPlayer.InvalidMedia) voice.over(false)
        onErrorOccurred: (error, text) => { console.warn("walk: voice: " + text); voice.over(false); }
    }
}
