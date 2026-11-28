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

    function call(op, args, cb) {
        seq += 1;
        var req = Object.assign({ id: seq, op: op }, args || {});
        if (cb)
            callbacks[seq] = cb;
        proc.write(JSON.stringify(req) + "\n");
        return seq;
    }

    function onLine(line) {
        var msg;
        try { msg = JSON.parse(line); } catch (e) { console.warn("welcome engine: " + line); return; }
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
        onExited: (code, status) => { eng.ready = false; console.warn("welcome engine exited " + code) }
    }
}
