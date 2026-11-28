import QtQuick

// The provider owns the disposable surface. Only the ordinary Keep setter
// persists a draft. One update is in flight and one latest draft is queued.
Item {
    id: session
    required property var studio
    required property bool focused
    property string sessionId: ""
    property string pageId: ""
    property string subject: ""
    property var candidate
    property string image: ""
    property string error: ""
    property var pending: null
    property bool busy: false
    property int revision: 0
    property var frames: []
    property int frameIndex: 0
    visible: false

    function clearSubject() {
        throttle.stop();
        playback.stop();
        revision++;
        subject = image = error = "";
        candidate = undefined;
        frames = [];
        pending = null;
    }
    function close() {
        if (sessionId)
            studio.run(["live-close", pageId, sessionId], () => {});
        clearSubject();
        sessionId = pageId = "";
        busy = false;
    }
    function update(key, value, replay) {
        if (!studio.page.live_preview || studio.showroom || value === undefined)
            return;
        if (sessionId && pageId !== studio.page.id)
            close();
        if (!sessionId) {
            pageId = studio.page.id;
            sessionId = "studio-" + Date.now() + "-" + Math.floor(Math.random()*1000000);
        }
        // A pending slider can use its last good frame. Choices have separate subjects.
        const next = JSON.stringify([key, studio.numericOption ? null : value]);
        if (subject !== next) {
            clearSubject();
            subject = next;
        }
        error = "";
        candidate = value;
        playback.stop();
        pending = [key, JSON.stringify(value), replay && !studio.calm];
        if (!throttle.running) throttle.start();
    }
    function send() {
        if (busy || throttle.running || !pending || !sessionId)
            return;
        const next = pending, id = sessionId, rev = revision;
        const args = ["live", pageId, id, next[0], next[1]];
        if (next[2])
            args.push("--replay");
        pending = null;
        busy = true;
        studio.run(args, result => {
            if (id !== sessionId) return;
            busy = false;
            if (rev === revision && result.ok) {
                frames = !pending && focused && !studio.calm ? result.frames || [] : [];
                frameIndex = 0;
                image = studio.localUrl(frames[0] || result.image);
                if (frames.length > 1) playback.restart();
            } else if (rev === revision && !pending) {
                error = result.error || "Preview unavailable";
            }
            send();
        });
    }
    Timer { id: throttle; interval: 60; onTriggered: session.send() }
    Timer {
        id: playback
        interval: 45
        repeat: true
        onTriggered: {
            if (!session.focused || session.studio.calm || ++session.frameIndex >= session.frames.length)
                stop();
            else
                session.image = session.studio.localUrl(session.frames[session.frameIndex]);
        }
    }
}
