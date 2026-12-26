"""Speak Easy's ears: the microphone gate and the speech model behind one held key.

The sign (src/main.c) starts this and talks to it over a socket. It holds the model for a short while after the last
use, because a second thought usually follows the first and loading takes longer than anybody waits. Then it exits.
The rules for the microphone are Big Bro's: his gate, his recorder, his lock. It opens only while the key is down and
the sign is on the screen."""
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "bigbro"), str(HERE.parent / "boombox"), str(HERE.parent / "lingo/lib")]
import talk  # noqa: E402
from talk import GLib, kill  # noqa: E402
import handsfree  # noqa: E402
import take  # noqa: E402
import kit  # noqa: E402
import spoken  # noqa: E402
import words  # noqa: E402  Big Bro's file holds the labels

RUNTIME = talk.KEY.parent
KEY, SOCKET = RUNTIME / "bro-speakeasy-key", RUNTIME / "bro-speakeasy.sock"
WARM = 90               # seconds the model stays after the last use
LONGEST = 60            # seconds one hold can be, in case a key-up is ever lost
ROOM = 1_500_000        # kB that must stay free for the model to stay
OFF, BUSY, NONE = words.TALK_TYPE_MIC_OFF, words.TALK_TYPE_MIC_BUSY, words.TALK_TYPE_NO_MIC
LISTENING, NOTHING = words.TALK_TYPE_LISTENING, words.TALK_TYPE_NOTHING
BIG_BRO = "Big Bro has the microphone."
BROKE = "Listening stopped. Try again."


def held():
    try:
        return KEY.read_text() == "down"
    except OSError:
        return False


def roomy():
    try:
        rows = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        return int(rows["MemAvailable"].split()[0]) >= ROOM
    except (OSError, ValueError, KeyError):
        return False


class Ears(talk.Talk):
    def __init__(self, finish):
        super().__init__(lambda **event: None)
        self.finish = finish
        self.client = self.reader = self.listener = self.leaving = None
        self.pending = b""
        self.place = None       # where the words go, once the key is up
        self.wants = False
        self.opened = 0          # 1 the recorder runs, 2 its first sound arrived
        self.lock = self.flow = None

    # -- the sign

    def serve(self):
        SOCKET.unlink(missing_ok=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.server.bind(str(SOCKET))
        os.chmod(SOCKET, 0o600)
        self.server.listen(2)
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.server.fileno(), GLib.IO_IN, self.greet)
        self.stay()

    def greet(self, fd, flags):
        client, _ = self.server.accept()
        self.hang_up()
        self.client, self.pending = client, b""
        self.reader = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, client.fileno(), GLib.IO_IN | GLib.IO_HUP, self.read_sign)
        return True

    def say(self, line):
        if self.client:
            try:
                self.client.sendall((line + "\n").encode())
            except OSError:
                self.hang_up()

    def hang_up(self):
        self.drop()
        if self.client:
            GLib.source_remove(self.reader)
            self.client.close()
        self.client = self.reader = None

    def read_sign(self, fd, flags):
        try:
            data = self.client.recv(4096)
        except OSError:
            data = b""
        if not data:
            # The sign is gone, and with it the microphone.
            self.reader = GLib.timeout_add(0, lambda: False)
            self.hang_up()
            self.stay()
            return False
        *messages, self.pending = (self.pending + data).split(b"\n")
        for message in messages:
            self.told(message.decode(errors="replace"))
        return True

    def told(self, message):
        verb, _, rest = message.partition(" ")
        if verb == "warm":
            self.stop_leaving()
            if kit.missing():
                self.offer()
            elif not self.listener:
                self.load()
        elif verb == "kit":
            kit.get()
            self.follow()
        elif verb == "hold":
            self.listen_now()
        elif verb == "release":
            kind, _, before = rest.partition(" ")
            self.wants = False
            if self.opened:
                self.place = kind, before
                self.shut()
                self.pass_on(b"E")
            else:
                self.say("none " + NOTHING)
        elif verb == "drop":
            self.drop()

    # -- the speech kit

    def offer(self):
        """The size comes first, and nothing moves without a yes."""
        now = kit.status()
        if now["state"] in ("getting", "waiting", "checking"):
            self.follow()
        else:
            self.say("kit " + (f"Typing by voice needs the speech kit: a {kit.size(now['total'])} download, once."
                               if now["state"] == "none" else kit.sentence(now)))

    def follow(self):
        def look():
            now = kit.status()
            self.say("getting " + kit.sentence(now))
            return bool(self.client) and now["state"] in ("getting", "waiting", "checking")
        if look():
            GLib.timeout_add(400, look)

    # -- the model

    def load(self):
        child = self.listener = talk.launch([str(talk.PYTHON), "-IB", str(HERE / "listener.py")])
        # Half a minute of sound fits, so nothing is lost while the model loads.
        try:
            fcntl.fcntl(child.stdin, fcntl.F_SETPIPE_SZ, 1 << 20)
        except OSError:
            pass
        talk.lines(child.stdout, lambda raw: self.decoded(child, json.loads(raw)), lambda: self.lost(child))

    def lost(self, child):
        child.stdout.close()
        child.poll()
        if child is self.listener:
            self.listener = None
            self.drop()
            self.say("sorry " + BROKE)

    def pass_on(self, message):
        if not self.listener:
            return
        try:
            self.listener.stdin.write(message)
            self.listener.stdin.flush()
        except OSError:
            kill(self.listener)

    def decoded(self, child, result):
        if child is not self.listener or "text" not in result:
            return
        if result["final"]:
            if self.place is None:
                return
            (kind, before), self.place = self.place, None
            text = spoken.shape(result["text"], kind, before)
            self.opened = 0
            self.say("final " + text.replace("\\", "\\\\").replace("\n", "\\n") if text else "none " + NOTHING)
        elif self.record:
            self.say("words " + spoken.shape(result["text"], "keys"))

    # -- the microphone

    def listen_now(self):
        self.drop()
        if not self.listener:
            return
        if handsfree.microphone_off():
            self.say("sorry " + OFF)
            return
        # One voice at a time. The same lock and mark also make Hey Bro let go of the microphone.
        self.lock = talk.WINDOW.open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            self.lock = None
            self.say("sorry " + BIG_BRO)
            return
        talk.BUSY.touch()
        self.wants = True
        self.gate = handsfree.Gate(self, self.open_up, require_wake=False, in_games=True)
        try:
            self.gate.start()
        except OSError:
            self.refuse()
            return
        GLib.timeout_add(1800, self.waited, self.gate)

    def waited(self, gate):
        if gate is self.gate and not self.record and self.wants:
            self.refuse()
        return False

    def refuse(self):
        others = self.gate and any(str((((item.get("info") or {}).get("props")) or {}).get("media.class", "")).startswith("Stream/Input/")
                                   for item in self.gate.objects.values())
        self.drop()
        self.say("sorry " + (OFF if handsfree.microphone_off() else BUSY if others else NONE))

    def open_up(self, source):
        """The gate changed its mind. A call that starts, a lock or an unplugged microphone ends the hold."""
        if self.record:
            if not source or not self.gate.allowed():
                self.refuse()
            return
        if not source or not self.wants or not held() or not self.gate.allowed():
            return
        try:
            self.record = talk.recorder(talk.subprocess.PIPE, source, "SpeakEasyEars")
        except OSError:
            self.refuse()
            return
        self.gate.pid = self.record.pid
        self.opened = 1
        self.pass_on(b"S")
        child, self.rest = self.record, b""
        self.flow = GLib.unix_fd_add_full(GLib.PRIORITY_HIGH, child.stdout.fileno(), GLib.IO_IN | GLib.IO_HUP, lambda *_: self.sound(child))
        GLib.timeout_add_seconds(LONGEST, self.full, child)

    def sound(self, child):
        if child is not self.record:
            return False
        data = os.read(child.stdout.fileno(), 65536)
        if not data:
            self.refuse()
            return False
        if self.opened == 1:
            self.opened = 2
            self.say("open " + LISTENING)   # only now is there sound to hear
        self.pass_on(b"A" + len(data).to_bytes(4, "little") + data)
        data = self.rest + data
        whole = len(data) // take.FRAME * take.FRAME
        if whole:
            peak = max(take.level(data[at:at + take.FRAME]) for at in range(0, whole, take.FRAME))
            self.say(f"level {min(100, round(100 * (peak / 5000) ** .5))}")
        self.rest = data[whole:]
        return True

    def full(self, child):
        if child is self.record:
            self.shut()
            self.say("full")
        return False

    def shut(self):
        """The microphone closes. What it heard stays, for the words."""
        child, self.record = self.record, None
        if child:
            GLib.source_remove(self.flow)
            kill(child)
            data = child.stdout.read() or b""   # the last few hundredths, already recorded
            child.stdout.close()
            child.wait()
            if data:
                self.pass_on(b"A" + len(data).to_bytes(4, "little") + data)
        self.clear_gate()
        if self.lock:
            talk.BUSY.unlink(missing_ok=True)
            self.lock.close()
            self.lock = None

    def drop(self):
        self.wants, self.place, self.opened = False, None, 0
        self.shut()
        self.pass_on(b"X")

    # -- how long it stays

    def stop_leaving(self):
        if self.leaving:
            GLib.source_remove(self.leaving)
            self.leaving = None

    def stay(self):
        self.stop_leaving()
        if self.listener and not roomy():
            self.finish()
        else:
            self.leaving = GLib.timeout_add_seconds(WARM, self.finish)

    def pressed_for_memory(self, fd, flags):
        """The kernel says programs are waiting for memory. An idle model is the first thing to go."""
        if not self.client:
            self.finish()
        return True

    def cancel(self):
        """Lock, sleep or the end of the session."""
        self.finish()

    def close(self):
        self.hang_up()
        kill(self.listener)
        SOCKET.unlink(missing_ok=True)


def main():
    if os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1":
        return
    alone = (RUNTIME / "bro-speakeasy-ears.lock").open("a")
    try:
        fcntl.flock(alone, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    loop = GLib.MainLoop()
    ears = Ears(loop.quit)
    for number in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, number, loop.quit)
    try:
        ears.session_guard()
        ears.serve()
        try:
            pressure = os.open("/proc/pressure/memory", os.O_RDWR | os.O_NONBLOCK)
            os.write(pressure, b"some 200000 2000000\0")
            GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, pressure, GLib.IO_PRI, ears.pressed_for_memory)
        except OSError:
            pass
        loop.run()
    finally:
        ears.close()


if __name__ == "__main__":
    main()
