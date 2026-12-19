pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The bridge to `bro welcome serve` (Python): line-delimited JSON, replies matched by id.
Singleton {
    id: eng
    property bool ready: false
    property bool busy: false
    property int seq: 0
    property var callbacks: ({})
    property string lastError: ""
    signal event(var ev)

    // Watch the entire handshake, including the first chapter. A responsive
    // process can still reject a request, so "ready" alone isn't success.
    property bool starting: true
    property bool failed: false
    property bool retried: false
    property bool replacing: false
    property bool stopping: false
    property Timer silence: Timer {
        interval: 60000
        running: true
        onTriggered: eng.failure("no startup response")
    }

    function opened() {
        silence.stop();
        starting = failed = false;
    }

    function failure(reason) {
        if (!starting || stopping || replacing || failed) return;
        console.warn("Welcome startup: " + reason);
        silence.stop();
        if (retried) {
            // Keep a slow second process and its callbacks. A late chapter wins.
            failed = true;
            return;
        }
        retried = true;
        replace();
    }

    function retry() {
        retried = failed = false;
        replace();
    }

    function replace() {
        replacing = true;
        callbacks = {};
        ready = busy = false;
        if (proc.running) proc.signal(9);
        else Qt.callLater(startReplacement);
    }

    function startReplacement() {
        if (!replacing || stopping) return;
        replacing = false;
        silence.restart();
        proc.running = true;
    }

    function call(op, args, cb) {
        seq += 1;
        var req = Object.assign({ id: seq, op: op }, args || {});
        if (cb)
            callbacks[seq] = cb;
        proc.write(JSON.stringify(req) + "\n");
        return seq;
    }

    function onLine(line) {
        if (replacing) return;
        var msg;
        try { msg = JSON.parse(line); } catch (e) { console.warn("welcome engine: " + line); return; }
        if (starting && !failed && (msg.event === "ready" || callbacks[msg.id]))
            silence.restart();
        if (msg.event) {
            if (msg.event === "ready") ready = true;
            if (msg.event === "busy") busy = true;
            if (msg.event === "idle") busy = false;
            eng.event(msg);
            return;
        }
        if (msg.ok === false && msg.error)
            lastError = msg.error;
        var cb = callbacks[msg.id];
        if (cb) {
            delete callbacks[msg.id];
            cb(msg);
        }
    }

    property Process proc: Process {
        command: JSON.parse(Quickshell.env("WELCOME_ENGINE_ARGV") || '["false"]')
        stdinEnabled: true
        running: true
        stdout: SplitParser { onRead: data => eng.onLine(data) }
        stderr: SplitParser { onRead: data => console.warn("engine: " + data) }
        onExited: (code, status) => {
            eng.ready = false;
            if (eng.replacing) Qt.callLater(eng.startReplacement);
            else eng.failure("engine exited " + code);
        }
    }
}
