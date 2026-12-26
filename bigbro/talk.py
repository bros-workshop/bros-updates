"""Short-lived dashboard audio supervisor. The main loop never waits on either model."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "boombox")]
import desktop  # Boombox's, which loads GLib the light way.
from desktop import Gio, GLib
import palm
import speech
import voice_setting

KEY = Path(os.environ["XDG_RUNTIME_DIR"]) / "bro-bigbro-key"
BUSY = KEY.with_name("bro-bigbro-audio")
WINDOW = KEY.with_name("bro-bigbro-window")
WAKE = KEY.with_name("bro-bigbro-wake")
PYTHON = Path.home() / ".local/share/parakeet/venv/bin/python"


def window_open():
    # A crash releases the lease even when cleanup never gets to unlink BUSY.
    try:
        with WINDOW.open("r") as window:
            fcntl.flock(window, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def lines(pipe, consume, eof):
    pending = b""

    def read(fd, flags):
        nonlocal pending
        block = os.read(fd, 8192)
        if not block:
            eof()
            return False
        *messages, pending = (pending + block).split(b"\n")
        for message in messages:
            consume(message)
        return True

    return GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, pipe.fileno(), GLib.IO_IN | GLib.IO_HUP, read)


def kill(child):
    if child and child.poll() is None:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def launch(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE):
    return subprocess.Popen(args, stdin=stdin, stdout=stdout, stderr=subprocess.DEVNULL, start_new_session=True)


def recorder(output, source=None, name="BigBroEars"):
    # core/lib/sound_names.py turns the name into the one people see beside the microphone.
    target = ([f"--target={source}"] if source else []) + [f"--properties={{ application.name = {name}{' node.dont-reconnect = true' if source else ''} }}"]
    return launch(["pw-record", *target, "--raw", "--rate=16000", "--channels=1", "--format=s16",
                   "--latency=40ms", "-"], subprocess.DEVNULL, output)


# Speak Easy builds on this class (speakeasy/ears.py): after a change here, run speakeasy/test/t_words.py and t_sign.py.
class Talk:
    def __init__(self, emit):
        self.emit = emit
        self.record = self.asr = self.jean = None
        self.speaking = False
        self.answer = ""
        self.palm = palm.Palm(self.palm_shown)
        self.expiry = None
        self.ready = False
        self.cue = None
        self.pending = None
        self.turn = 0
        self.key = None
        self.held = False
        self.gate = None
        self.automatic = False
        self.require_wake = False
        self.last_wake = 0
        self.heard = {}  # what the words alone can't say: clipped, or added to an open conversation
        self.last = False
        self.dot = None

    def session_guard(self):
        bus = desktop.connect_system()
        directory = desktop.compositor()
        if not directory:
            raise OSError("Missing compositor session")
        path = desktop.session_path(bus, directory)
        self.bus = bus
        self.path = path
        for interface, member, location in ((desktop.PROPERTIES, "PropertiesChanged", path),
                                            (desktop.SESSION, "Lock", path),
                                            (desktop.MANAGER, "PrepareForSleep", "/org/freedesktop/login1")):
            bus.signal_subscribe(desktop.LOGIN, interface, member, location, None,
                                 Gio.DBusSignalFlags.NONE, self.changed)
        bus.connect("closed", lambda *_: self.cancel())

    def guard(self):
        self.session_guard()
        self.monitor = Gio.File.new_for_path(str(KEY)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.set_rate_limit(0)
        self.monitor.connect("changed", self.key_changed)
        self.watcher = Gio.File.new_for_path(str(WAKE)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.watcher.connect("changed", self.hit)
        self.window = WINDOW.open("a")
        fcntl.flock(self.window, fcntl.LOCK_EX | fcntl.LOCK_NB)
        BUSY.unlink(missing_ok=True)
        self.key_changed()
        until = float(os.environ.pop("HYPRBRO_WAKE_UNTIL", "0"))
        if not self.held and 0 < until - time.monotonic() <= 4:
            self.listen(True)

    def hit(self, *_):
        try:
            until = float(WAKE.read_text())
        except (OSError, ValueError):
            return
        if until > self.last_wake and 0 < until - time.monotonic() <= 4:
            self.last_wake = until
            if not (self.gate or self.speaking or self.held or self.asr or BUSY.exists()):
                self.listen(True)

    def listen(self, require_wake):
        if self.deaf():
            return
        self.automatic = True
        self.heard = {}
        self.require_wake = require_wake
        self.prepare(self.wake)

    def prepare(self, callback):
        from handsfree import Gate, microphone_off
        if microphone_off():
            self.error()
            return
        try:
            BUSY.touch()  # Pause the separate keyword stream before checking the graph.
            self.gate = Gate(self, callback, require_wake=self.require_wake)
            self.gate.start()
            GLib.timeout_add(1800, self.no_source, self.gate)
        except OSError:
            self.error()

    def no_source(self, gate):
        if self.gate is gate and not gate.source:
            self.error()
        return False

    def wake(self, source):
        if not self.gate:
            return
        if self.held or self.record or self.asr or not source or not self.gate.allowed():
            self.error()
            return
        self.turn += 1
        self.held = True
        self.emit(arm=self.turn, handsfree=True, wake=self.require_wake)

    def clear_gate(self):
        if self.gate:
            self.gate.close()
            self.gate = None

    def allowed(self):
        props = desktop.properties(self.bus, desktop.LOGIN, self.path, desktop.SESSION)
        return (props.get("Active") is True and props.get("LockedHint") is False
                and props.get("Remote") is False and not self.bus.is_closed())

    def changed(self, bus, sender, path, interface, member, args):
        if member == "PropertiesChanged":
            _, values, invalid = args.unpack()
            if not (values.get("LockedHint") or values.get("Remote") or values.get("Active") is False
                    or {"Active", "LockedHint", "Remote"}.intersection(invalid)):
                return
        self.cancel()

    def cancel(self):
        self.stop()
        kill(self.jean)
        self.jean = None
        self.emit(close=True)

    def stop(self):
        kill(self.record)
        self.clear_gate()
        self.clear_dot()
        self.automatic = self.require_wake = self.last = False
        self.heard = {}
        BUSY.unlink(missing_ok=True)
        self.turn += 1
        self.held = False
        kill(self.asr)
        self.record = self.asr = None
        self.silence()

    def palm_shown(self):
        self.event(b'{"stopSpeech": true}')

    def silence(self):
        self.palm.rest()
        kill(self.cue)
        self.cue = self.pending = None
        if self.speaking and self.jean:
            try:
                self.send(None)
            except OSError:
                kill(self.jean)
                self.jean = None
        self.speaking = False
        self.expire_after(60)

    def expire_after(self, seconds):
        if self.expiry:
            GLib.source_remove(self.expiry)
            self.expiry = None
        if self.jean:
            self.expiry = GLib.timeout_add_seconds(seconds, self.expire)

    def expire(self):
        if self.held or self.record or self.asr or self.pending or self.speaking:
            return True
        kill(self.jean)
        self.jean = self.expiry = None
        return False

    def send(self, request):
        self.jean.stdin.write((json.dumps(request) + "\n").encode())
        self.jean.stdin.flush()

    def key_changed(self, *_):
        try:
            state = KEY.read_text()
            stamp = KEY.stat().st_mtime_ns
        except OSError:
            state, stamp = "up", 0
        if self.key == (state, stamp):
            return
        self.key = state, stamp
        if state == "cancel" and (self.held or self.record or self.speaking or self.asr or self.cue):
            self.cancel()
            return
        if state == "tap":
            if 0 <= time.time_ns() - stamp < 3_000_000_000 and voice_setting.kit() and self.allowed():
                # A quick tap may finish before this process even starts.
                # Do not replay that tap when reopened from the launcher.
                seen = KEY.with_name("bro-bigbro-last-tap")
                if seen.exists() and seen.read_text() == str(stamp):
                    return
                seen.write_text(str(stamp))
                self.stop()
                self.emit(interrupt=True)
                self.listen(False)
            return
        if state not in ("hold", "up", "down"):
            if self.held or self.record:
                self.stop()
                self.emit(idle=True)
            return
        if state == "up" and self.automatic:
            return
        if state != "hold":
            if state == "up" and self.gate and not self.record and not self.asr:
                self.stop()
                self.emit(idle=True)
                return
            if self.record and state == "up":
                self.release()
            self.held = False
            if state == "down":
                self.stop()
                self.emit(interrupt=True)
                if 0 <= time.time_ns() - stamp < 300_000_000 and self.allowed():
                    cold = not self.jean
                    self.prefetch()
                    if cold:
                        self.expire_after(2)
            return
        if not 0 <= time.time_ns() - stamp < 3_000_000_000:
            return
        self.hold()

    def deaf(self):
        """Without the full speech kit there is nothing to listen with. The window offers it."""
        if voice_setting.kit():
            return False
        self.stop()
        self.emit(kit=True)
        return True

    def hold(self):
        from handsfree import microphone_off
        if self.deaf():
            return
        if microphone_off():
            self.error()
            return
        self.stop()
        self.held = True
        self.emit(arm=self.turn)

    def release(self):
        self.held = False
        if self.gate:
            self.gate.pid = self.record.pid
        kill(self.record)
        self.record = None
        self.clear_dot()
        self.emit(processing=True)
        if self.jean and not self.ready and self.allowed():
            try:
                self.cue = launch(["pw-play", "--properties={ application.id = bros.bigbro application.name = BigBroVoice }",
                                   str(HERE / "voice/heard-neutral-04.opus")], subprocess.DEVNULL)
                GLib.timeout_add(40, self.cue_done, self.cue)
            except OSError:
                pass

    def cue_done(self, child):
        if child is not self.cue:
            return False
        if child.poll() is None:
            return True
        self.cue = None
        if self.pending:
            raw, self.pending = self.pending, None
            self.event(raw)
        return False

    def clear_dot(self):
        if self.dot:
            from handsfree import clear_dot
            clear_dot(self.dot)
            self.dot = None

    def refresh_dot(self, token):
        from handsfree import pulse, notify_bar
        if token != self.dot:
            return False
        try:
            fresh = pulse(token)
        except OSError:
            self.error()
            return False
        if not fresh and self.require_wake and (self.record or time.monotonic() >= self.dot_deadline):
            self.error()
            return False
        if not fresh and time.monotonic() >= self.retry_dot:
            notify_bar()
            self.retry_dot = time.monotonic() + 1
        # Explicit holds and taps already have the dashboard frame. A wake
        # conversation additionally needs Top Shelf's current frame throughout.
        if not self.record and (fresh or not self.require_wake):
            self.capture(self.turn)
        return self.dot == token

    def start(self, turn):
        if turn != self.turn or self.record:
            return
        if not self.held:
            self.emit(idle=True)
            return
        if not self.allowed():
            self.cancel()
            return
        self.key_changed()
        if not self.held or turn != self.turn:
            self.emit(idle=True)
            return
        if not self.gate:
            self.prepare(lambda source: self.start(turn) if source and not self.record and not self.asr else self.error())
            return
        if self.dot:
            return
        self.dot = secrets.token_hex(16)
        self.dot_deadline = time.monotonic() + 2
        self.retry_dot = 0
        if self.refresh_dot(self.dot):
            GLib.timeout_add(100, self.refresh_dot, self.dot)

    def capture(self, turn):
        try:
            mode = ["--endpoint"] if self.automatic else []
            self.asr = launch([str(PYTHON), "-IB", str(HERE / "parakeet.py"), *mode])
            child = self.asr
            lines(child.stdout, lambda raw: self.transcript(child, json.loads(raw)),
                  lambda: self.ended(child))
            self.key_changed()
            if not self.held or turn != self.turn:
                kill(child)
                self.asr = None
                self.emit(idle=True)
                return
            if self.gate and not self.gate.allowed():
                self.error()
                return
            self.record = recorder(child.stdin, self.gate.source)
            child.stdin.close()
            self.emit(listening=turn)
            GLib.timeout_add_seconds(30 if self.automatic else 55, self.timeout, turn)
            self.prefetch()
            self.expire_after(60)
        except OSError:
            self.error()

    def timeout(self, turn):
        if turn == self.turn and self.record:
            self.stop()
            self.emit(idle=True)
        return False

    def ended(self, child):
        child.stdout.close()
        child.poll()
        if self.asr is child:
            self.error()
        elif self.jean is child:
            self.jean = None
            if self.speaking:
                self.speaking = False
                self.stop()
                self.emit(error="Big Bro can’t speak right now. Read the answer below.")

    def error(self):
        from handsfree import microphone_off
        self.stop()
        self.emit(error="Microphone is off. Click the microphone on Top Shelf to turn it on." if microphone_off()
                  else "Check your microphone and voice kit. Calls and games pause listening.")

    def transcript(self, child, result):
        if child is not self.asr:
            return
        if result.get("quiet") or (result.get("final") and not result.get("text")):
            self.stop()
            self.emit(idle=True)
            return
        if self.gate and result.get("endpoint"):
            if result.get("clipped"):
                self.heard["clipped"] = True
            if self.record and self.gate.allowed():
                self.release()
            else:
                self.error()
            return
        if not result["final"]:
            if self.record:
                self.emit(partial=result["text"])
            return
        if self.record:
            self.error()
            return
        if self.gate and not self.gate.allowed():
            self.error()
            return
        self.clear_gate()
        self.asr = None
        if not self.allowed():
            self.cancel()
        elif self.automatic and speech.only_wake(result["text"]):
            self.silence()
            self.emit(idle=True)
            self.follow(self.turn)
        else:
            self.emit(final=result["text"], turn=self.turn, **self.heard)

    def prefetch(self):
        try:
            self.warm()
        except OSError:
            pass  # Still transcribe if the optional voice kit is missing.

    def warm(self, *options):
        if not self.jean:
            child = self.jean = launch([sys.executable, "-IB", str(HERE / "jean.py"), *options])
            self.ready = False
            lines(child.stdout, lambda raw: self.finished(child, raw), lambda: self.ended(child))

    def finished(self, child, raw):
        if self.jean is not child:
            return
        if raw == b"ready":
            self.ready = True
            if self.speaking:
                self.palm.watch(self.answer)
        elif raw == str(self.turn).encode() and self.speaking:
            self.palm.rest()
            self.speaking = False
            self.expire_after(60)
            self.emit(idle=True)
            if self.automatic and not self.last:
                # The voice acknowledges only after pw-play drains and exits.
                GLib.timeout_add(250, self.follow, self.turn, True)
            else:
                BUSY.unlink(missing_ok=True)

    def follow(self, turn, answered=False):
        if turn == self.turn and self.automatic and not self.speaking and not self.gate and self.allowed():
            self.turn += 1  # Retire the answer before waiting for a new source.
            self.listen(self.require_wake)
            if answered:
                self.heard["follow"] = True
        return False

    def event(self, raw):
        event = json.loads(raw)
        if "receipt" in event:
            # Approval stopped any follow-up recording before the save.
            if self.gate or self.held or self.asr or self.speaking:
                return
            event = dict(turn=self.turn, answer=event["receipt"])
        if event.get("hold"):
            self.hold()
        elif event.get("release") and self.held and not self.automatic:
            if self.record:
                self.release()
            else:
                self.stop()
                self.emit(idle=True)
        elif event.get("listen"):
            self.stop()
            self.listen(False)
        elif "start" in event:
            self.start(event["start"])
        elif ("answer" in event and event["turn"] == self.turn and not self.gate
              and not self.held and not self.record and not self.asr and self.allowed()):
            try:
                if self.cue:
                    self.pending = raw
                    return
                BUSY.touch()
                self.warm()
                self.expire_after(60)
                self.speaking = True
                self.last = bool(event["answer"].get("last"))
                self.answer = speech.answer(event["answer"], held=not self.automatic)
                self.send([self.turn, self.answer])
                if self.ready:  # Otherwise his voice is still loading. The camera waits for it.
                    self.palm.watch(self.answer)
                self.emit(speaking=True)
            except OSError:
                self.stop()
                self.emit(error="Big Bro can’t speak right now. Read the answer below.")
        elif event.get("stopSpeech") and (self.speaking or self.cue):
            self.silence()
            BUSY.unlink(missing_ok=True)
            self.emit(idle=True)
        elif event.get("stop"):
            self.stop()


def main():
    if os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1":
        return
    loop = GLib.MainLoop()
    talk = Talk(lambda **event: print(json.dumps(event), flush=True))
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, loop.quit)
    lines(sys.stdin, talk.event, loop.quit)
    try:
        try:
            talk.guard()
        except (OSError, GLib.Error):
            talk.emit(error="Voice is unavailable. Type below or reopen Big Bro.")
            return
        loop.run()
    finally:
        talk.stop()
        if hasattr(talk, "window"):
            talk.window.close()
        kill(talk.jean)


if __name__ == "__main__":
    main()
