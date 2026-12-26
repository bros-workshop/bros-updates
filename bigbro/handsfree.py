"""Event-driven privacy gate shared by the wake detector and the first request."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import talk
import voice_setting
import wake
from talk import desktop, Gio, GLib, HERE, PYTHON, launch, kill, lines

STATE = Path(os.getenv("HYPRBRO_STATE") or
             Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")


def microphone_off():
    return (STATE / "mixer/microphone-off").exists()


class Gate:
    def __init__(self, owner, changed, *, require_wake=True, follow_phrase=False, in_games=False):
        self.in_games = in_games  # Only a key held down may: a game's own chat is a place to type.
        self.require_wake = require_wake
        self.follow_phrase = follow_phrase
        self.owner = owner
        self.changed = changed
        self.watchers = []
        self.objects = {}
        self.buffer = bytearray()
        self.source = self.pid = None
        self.graph = self.watch = None
        self.phrase = voice_setting.phrase()

    def start(self):
        for path in (STATE / "send-desktop.json", STATE / "mixer/microphone-off", voice_setting.path()):
            watcher = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
            watcher.set_rate_limit(0)
            watcher.connect("changed", lambda *_: self.refresh())
            self.watchers.append(watcher)
        self.graph = launch(["pw-dump", "-m", "-N"], subprocess.DEVNULL)
        self.watch = GLib.unix_fd_add_full(GLib.PRIORITY_HIGH, self.graph.stdout.fileno(),
                                          GLib.IO_IN | GLib.IO_HUP, self.read)

    def close(self):
        for watcher in self.watchers:
            watcher.cancel()
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = None
        if self.graph:
            kill(self.graph)
            self.graph.stdout.close()
            self.graph = None
        self.source = None

    def read(self, fd, flags):
        if not self.graph:
            return False
        try:
            data = os.read(fd, 65536)
            if not data or len(self.buffer) > 8 * 1024**2:
                raise ValueError
            self.buffer.extend(data)
            # pw-dump -m sends one top-level array per graph change.
            while b"\n]\n" in self.buffer:
                block, _, self.buffer = self.buffer.partition(b"\n]\n")
                self.update(json.loads(block + b"]"))
            return True
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.close()
            self.owner.cancel()
            return False

    def update(self, changes):
        for obj in changes:
            key = obj["id"]
            if "info" in obj and obj["info"] is None:
                self.objects.pop(key, None)
            elif obj.get("type", "").endswith((":Node", ":Metadata", ":Client")):
                self.objects[key] = obj
        self.refresh()

    def permitted(self):
        try:
            power = json.loads((STATE / "send-desktop.json").read_text())
            playing = power.get("game") is not False or power.get("level") == "locked-in"
            if (microphone_off() or playing and not self.in_games
                    or self.require_wake and voice_setting.read().get("hey_bro") is not True):
                return None
            if self.owner.record:
                self.pid = self.owner.record.pid
            objects = self.objects.values()
            if self.in_games:
                objects = [item for item in objects if str(((item.get("info") or {}).get("props") or {}).get("media.role", "")).lower() != "game"]
            return wake.safe_source(objects, self.pid, released=bool(self.owner.asr and not self.owner.record))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    def refresh(self):
        candidate = self.permitted()
        # A new wake phrase restarts the detector, which reads it at startup.
        phrase = voice_setting.phrase() if self.follow_phrase else self.phrase
        if candidate != self.source or phrase != self.phrase:
            self.source, self.phrase = candidate, phrase
            self.changed(candidate)

    def allowed(self):
        if not self.source or self.source != self.permitted() or not self.owner.allowed():
            return False
        props = desktop.properties(self.owner.bus, desktop.LOGIN, "/org/freedesktop/login1", desktop.MANAGER)
        return props.get("PreparingForSleep") is False


REQUEST = talk.KEY.with_name("bro-hey-bro-request")
FRAME = talk.KEY.with_name("bro-hey-bro-frame")


def bar_visible(output):
    """A hidden widget still ticks. Check shell visibility and the focused bar reservation."""
    directory = desktop.compositor()
    if not directory:
        return False
    try:
        status = json.loads(desktop.noctalia_query(directory, b"status", 8192) or b"")
        if status["barVisible"] is not True or status["locked"] is not False:
            return False
        # One connection answers both, ten times a second for as long as the dot is lit.
        reply = desktop.hypr_query(directory, b"[[BATCH]]j/activeworkspace;j/monitors", 196608).decode().strip()
        workspace, end = json.JSONDecoder().raw_decode(reply)
        if workspace["hasfullscreen"] is not False:
            return False
        monitors = json.loads(reply[end:])
        return any(m["name"] == output and m["focused"] is True and m["dpmsStatus"] is True
                   and m["reserved"][1] >= 16 for m in monitors)
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return False


def notify_bar():
    try:
        Gio.Subprocess.new(["noctalia", "msg", "plugin", "hyprbro/topshelf:heybro", "all", "refresh"],
                           Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
    except GLib.Error:
        pass  # No shell means no frame and no capture.


asked = None, 0
framed = None, "0", ""


def pulse(token):
    global asked, framed
    now = time.time_ns() // 1_000_000
    # Top Shelf honors a request for 800 ms. Renew it well inside that.
    if asked[0] != token or not 0 <= now - asked[1] < 290:
        tmp = REQUEST.with_suffix("." + token)
        tmp.write_text(f"{token} {now}")
        tmp.replace(REQUEST)
        asked = token, now
    try:
        # The shell rewrites this file in place, so a read can catch it empty.
        # Judge the previous frame by its own time then. Its 800 ms still run out.
        if len(parts := FRAME.read_text().split()) == 3:
            framed = tuple(parts)
        echoed, stamp, output = framed
        # Read the clock last. A frame confirmed since `now` is the freshest kind, not a bad one.
        return (echoed == token and 0 <= time.time_ns() // 1_000_000 - int(stamp) < 800
                and bar_visible(output))
    except (OSError, ValueError):
        return False


def clear_dot(token):
    # The detector and dashboard hand the same icon back and forth.
    try:
        if REQUEST.read_text().startswith(token + " "):
            REQUEST.unlink(missing_ok=True)
            notify_bar()
    except OSError:
        pass


class Listener(talk.Talk):
    def __init__(self, quit_loop):
        super().__init__(lambda **event: None)
        self.token = None
        self.quit = quit_loop
        self.gate = Gate(self, self.change, follow_phrase=True)
        self.dashboard = None
        self.detector = None
        self.generation = 0
        self.sleeping = self.locked = False

    def changed(self, bus, sender, path, interface, member, args):
        if member == "Lock":
            self.locked = True
        elif member == "PrepareForSleep":
            self.sleeping = args.unpack()[0]
        elif member == "PropertiesChanged":
            _, props, invalid = args.unpack()
            if not {"Active", "Remote", "LockedHint"}.intersection(set(props) | set(invalid)):
                return
            if "LockedHint" in props:
                self.locked = props["LockedHint"] is not False
        self.change(self.gate.source)

    def allowed(self):
        return not self.sleeping and not self.locked and super().allowed()

    def cancel(self):
        self.pause()
        self.quit()

    def pause(self):
        self.generation += 1
        kill(self.record)
        kill(self.detector)
        self.record = self.detector = None
        self.gate.pid = None
        if self.token:
            clear_dot(self.token)
            self.token = None

    def busy(self):
        return talk.BUSY.exists() and talk.window_open()

    def change(self, source):
        self.pause()
        if source and not self.busy():
            GLib.timeout_add(350, self.arm, self.generation)

    def arm(self, generation):
        if generation == self.generation and not self.busy() and self.gate.allowed():
            child = self.detector = launch([str(PYTHON), "-IB", str(HERE / "wake.py")])
            # Even a stalled decoder can queue at most 256 ms of 16 kHz PCM.
            try:
                fcntl.fcntl(child.stdin, fcntl.F_SETPIPE_SZ, 8192)
            except OSError:
                self.cancel()
                return False
            lines(child.stdout, lambda raw: self.message(child, raw), lambda: self.ended(child))
        return False

    def ended(self, child):
        child.stdout.close()
        child.poll()
        if child is self.detector:
            self.cancel()

    def message(self, child, raw):
        if child is not self.detector or not self.gate.allowed():
            return
        if raw == b"ready":
            self.token = secrets.token_hex(16)
            self.retry_at = 0
            self.first_retry = True
            self.check_frame(self.token)
            GLib.timeout_add(100, self.check_frame, self.token)
        elif raw == b"hit" and self.record:
            self.pause()
            if talk.window_open():
                talk.WAKE.write_text(str(time.monotonic() + 4))
                GLib.timeout_add(4500, self.arm, self.generation)
                return
            env = dict(os.environ, HYPRBRO_WAKE_UNTIL=str(time.monotonic() + 4))
            self.dashboard = subprocess.Popen([str(HERE.parent / "bin/bro"), "bigbro"], env=env,
                                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, self.dashboard.pid, self.closed)

    def closed(self, pid, status):
        self.dashboard.returncode = os.waitstatus_to_exitcode(status)
        self.dashboard = None
        self.change(self.gate.source)

    def check_frame(self, token):
        if not token or token != self.token:
            return False
        if self.busy():
            self.pause()
            return False
        try:
            fresh = pulse(token)
        except OSError:
            self.cancel()
            return False
        if self.record:
            if not fresh or self.record.poll() is not None:
                self.change(self.gate.source)
                return False
        elif not fresh and time.monotonic() >= self.retry_at:
            self.retry_at = time.monotonic() + (.35 if self.first_retry else 5)
            self.first_retry = False
            notify_bar()
        elif fresh and self.detector and self.gate.allowed():
            try:
                self.record = talk.recorder(self.detector.stdin, self.gate.source)
                self.detector.stdin.close()
            except OSError:
                self.cancel()
                return False
        return True


def main():
    if os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1":
        return
    loop = GLib.MainLoop()
    listener = Listener(loop.quit)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, loop.quit)
    try:
        listener.session_guard()
        monitor = Gio.File.new_for_path(str(talk.BUSY)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        monitor.set_rate_limit(0)
        monitor.connect("changed", lambda *_: listener.change(listener.gate.source))
        listener.gate.start()
        loop.run()
    finally:
        listener.gate.close()
        listener.pause()


if __name__ == "__main__":
    main()
