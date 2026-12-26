"""Measure event-to-signal latency and verify quiet policies in a private graph."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import contextlib
import json
import os
import pwd
import selectors
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from settings import (CONFIG_FILE, RELEASE_LINK, RUNTIME, SHELL_SOCKET, SOCKET, STATE,
                      UI_FILE, WELCOME_MARKER, WELCOME_TICKET, cue, load, long_version, named_chime,
                      preview_choice, set_value)
import own_sound
from boombox_cli import post
from first_boot import sink_ready

# The launcher strips the environment and creates a short, private runtime path.
assert Path(os.environ["HYPRBRO_TEST_SANDBOX"]).resolve() in Path.home().resolve().parents and Path.home().name.startswith("bbx.")
assert Path(pwd.getpwuid(os.getuid()).pw_dir) != Path.home()
assert RUNTIME == Path(os.environ["PIPEWIRE_RUNTIME_DIR"]) and RUNTIME.is_dir()
assert Path(os.environ["HYPRBRO_TEST_RUNTIME"]).resolve() in RUNTIME.resolve().parents  # short dir from the guard, never /run/user/<uid>
assert RUNTIME.resolve() != Path(f"/run/user/{os.getuid()}").resolve()
assert "WAYLAND_DISPLAY" not in os.environ
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]

from desktop import Gio, GLib, LOGIN, MANAGER, PROPERTIES, SESSION, UP

REPO = Path(__file__).resolve().parents[1]
SESSION_PATH = "/org/freedesktop/login1/session/test"


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise RuntimeError("fixture failed to become ready")
        time.sleep(.01)


def start(stack, argv, log):
    output = stack.enter_context((Path.home() / log).open("wb"))
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
    stack.callback(stop, proc)
    return proc


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    if proc.stdout:
        proc.stdout.close()


class Desktop:
    locked = False
    dnd = False
    drip = False
    native_power = True
    native_screenshot = False
    cue_hooks = False
    charger_sound = None
    low_hp = False
    on_battery = False
    visible = ["hyprbro-entrance", "bro-welcome"]

    def __init__(self, stack):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.loop = GLib.MainLoop()
        stack.callback(self.loop.quit)
        for name in (LOGIN, UP):
            status = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                        "RequestName", GLib.Variant("(su)", (name, 0)), None,
                                        Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
            assert status == 1
        manager = Gio.DBusNodeInfo.new_for_xml(f'''<node><interface name="{MANAGER}">
            <method name="GetSessionByPID"><arg type="u" direction="in"/>
            <arg type="o" direction="out"/></method></interface></node>''')
        self.bus.register_object("/org/freedesktop/login1", manager.interfaces[0],
                                 lambda *args: args[-1].return_value(GLib.Variant("(o)", (SESSION_PATH,))), None, None)
        session = Gio.DBusNodeInfo.new_for_xml(f'''<node><interface name="{SESSION}">
            <property name="LockedHint" type="b" access="read"/></interface></node>''')
        self.bus.register_object(SESSION_PATH, session.interfaces[0], None,
                                 lambda *_: GLib.Variant("b", self.locked), None)
        power = Gio.DBusNodeInfo.new_for_xml(f'''<node><interface name="{UP}">
            <property name="OnBattery" type="b" access="read"/></interface></node>''')
        self.bus.register_object("/org/freedesktop/UPower", power.interfaces[0], None,
                                 lambda *_: GLib.Variant("b", self.on_battery), None)
        threading.Thread(target=self.loop.run, daemon=True).start()

        directory = RUNTIME / "hypr/fixture"
        directory.mkdir(parents=True)
        (directory / "hyprland.lock").write_text(f"{os.getpid()}\nwayland-fixture\n")
        self.hypr = self.listener(stack, directory / ".socket2.sock")
        self.serve(stack, directory / ".socket.sock", self.hypr_request)
        (Path.home() / "Pictures").mkdir()
        self.serve(stack, RUNTIME / "noctalia-wayland-fixture.sock", self.dnd_request)

    def listener(self, stack, path):
        sock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        sock.bind(str(path))
        sock.listen()
        return sock

    def serve(self, stack, path, reply):
        listener = self.listener(stack, path)

        def serve_requests():
            while True:
                try:
                    conn, _ = listener.accept()
                    with conn:
                        conn.sendall(reply(conn.recv(256)))
                except OSError:
                    return

        threading.Thread(target=serve_requests, daemon=True).start()

    def dnd_request(self, request):
        if request == b"config-get audio.enable_sounds":
            return b"true\n"
        if request == b'config-get plugin_settings."hyprbro/topshelf".charger_sound':
            if self.charger_sound is None:
                return b"error: fixture has no shell integration setting\n"
            return b"'" + self.charger_sound + b"'\n"
        if request == b"config-get audio.enable_power_sounds":
            return b"true\n" if self.native_power else b"false\n"
        if request == b"low-battery-settings":
            return json.dumps({"on": True, "light": self.low_hp}).encode() + b"\n"
        if request == b"status":
            return b'{"bros_cue_hooks": 1}' if self.cue_hooks else b'{}'
        if request == b"config-get audio.enable_volume_sounds":
            return b"false\n"
        if request == b"config-get audio.enable_screenshot_sounds":
            return b"true\n" if self.native_screenshot else b"false\n"
        if request in (b"config-get shell.screenshot.directory", b"config-get shell.screenshot.filename_pattern"):
            return b'""\n'
        if request == b"config-get shell.screenshot.format":
            return b'"png"\n'
        assert request == b"notification-dnd-status"
        return b"on\n" if self.dnd else b"off\n"

    def hypr_request(self, request):
        if request == b"j/layers":
            return json.dumps([{"namespace": namespace} for namespace in self.visible]).encode()
        assert request == b"j/getoption plugin:drip:sound"
        return b'{"bool": true}' if self.drip else b'{"bool": false}'

    def power(self, value):
        self.on_battery = value
        self.bus.emit_signal(None, "/org/freedesktop/UPower", PROPERTIES, "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (UP, {"OnBattery": GLib.Variant("b", value)}, [])))

    def lock(self, value):
        self.locked = value
        self.bus.emit_signal(None, SESSION_PATH, PROPERTIES, "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (SESSION, {"LockedHint": GLib.Variant("b", value)}, [])))

    def logind_signal(self, member, args):
        self.bus.emit_signal(None, "/org/freedesktop/login1", MANAGER, member, args)


@contextlib.contextmanager
def shell_offer(cue):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(1)
        client.connect(str(SHELL_SOCKET))
        client.sendall(cue)
        yield client


def monitor(stack):
    err = stack.enter_context((Path.home() / "capture.log").open("wb"))
    proc = subprocess.Popen(["stdbuf", "-o0", "pw-record", "--target=boombox-null",
                             "--properties={ stream.capture.sink = true }", "--raw",
                             "--channels=1", "--rate=48000", "--format=s16", "--latency=128", "-"],
                            stdout=subprocess.PIPE, stderr=err, bufsize=0, stdin=subprocess.DEVNULL)
    stack.callback(stop, proc)
    selector = stack.enter_context(selectors.DefaultSelector())
    selector.register(proc.stdout, selectors.EVENT_READ)

    def onset(seconds, *, drain=False, recording=None):
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            if not selector.select(remaining):
                break
            data = os.read(proc.stdout.fileno(), 16384)
            if not data:
                raise RuntimeError("PipeWire capture stopped")
            if recording is not None:
                recording.extend(data)
            elif not drain and any(abs(value) > 36 for value in array("h", data)):
                return time.monotonic()
        return None
    return onset


def assert_pcm(capture, path, *, gain=.20, slack=.75):
    """Match the original PCM, including each audible tail block, at the null sink."""
    with wave.open(str(path), "rb") as clip:
        rate = clip.getframerate()
        assert rate in (24000, 48000) and (clip.getnchannels(), clip.getsampwidth()) == (1, 2)
        source = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(float)
    recording = bytearray()
    capture(len(source) / rate + slack, recording=recording)
    signal = np.frombuffer(recording, dtype="<i2").astype(float)
    # The 48 kHz monitor can place the original 24 kHz frames on either phase.
    # Find the best alignment across both phases by FFT correlation.
    step, part = 48000 // rate, rate // 10
    assert len(signal) // step >= len(source), f"incomplete capture for {path.name}"
    length = 1 << (len(signal) // step + len(source)).bit_length()
    reference = np.fft.rfft(source, length).conj()
    best = -np.inf
    for phase in range(step):
        samples = signal[phase::step]
        scores = np.fft.irfft(np.fft.rfft(samples, length) * reference)
        start = int(np.argmax(scores[:len(samples) - len(source) + 1]))
        if scores[start] > best:
            best = scores[start]
            aligned = samples[start:start + len(source)]
    measured_gain = float(np.dot(source, aligned) / np.dot(source, source))
    assert abs(measured_gain - gain) < gain * .04, (path.name, gain, measured_gain)
    similarities = []
    tail_end = 0
    for offset in range(0, len(source), part):
        ref = source[offset:offset + part]
        block = aligned[offset:offset + len(ref)]
        level = np.linalg.norm(ref)
        if level / np.sqrt(len(ref)) < 12:
            continue  # Below a few PCM counts at normal playback gain.
        observed = np.linalg.norm(block)
        assert abs(observed / level - measured_gain) < measured_gain * .12, (path.name, offset)
        similarities.append(float(np.dot(ref, block) / (level * observed)))
        tail_end = offset + len(ref)
    assert similarities and min(similarities) > .94, (path.name, similarities)
    if path.name in {"jazz-entrance-welcome.wav", "jazz-curtain-up-welcome.wav"}:
        assert tail_end == len(source), (path.name, tail_end, len(source))
    print(f"Null sink matched {path.name}: {len(source) / rate:.3f} s, "
          f"gain {measured_gain:.3f}, minimum block correlation {min(similarities):.3f}", flush=True)


def assert_let_go(capture, fixture):
    """The charger comes out while its long cue rings: that fades without a click and charger-out is heard."""
    def pcm(path):
        with wave.open(str(path), "rb") as clip:
            return np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(float)

    fixture.power(False)
    assert capture(.65) is not None
    recording = bytearray()
    capture(.7, recording=recording)
    out = len(recording) // 2
    fixture.power(True)
    capture(1.3, recording=recording)
    signal = np.frombuffer(recording, dtype="<i2").astype(float)
    source = pcm(cue("glass", "charger-out"))
    whole = np.interp(np.arange(2 * len(source)) / 2, np.arange(len(source)), source)
    scores = np.correlate(signal[out:], whole, "valid")
    at = out + int(np.argmax(scores))
    gain = scores.max() / np.dot(whole, whole)
    assert .15 < gain < .25, gain
    assert at - out < 48000 * .35, at - out
    # What is left without charger-out: the tail, then its fade, then nothing.
    before = signal[out - 9600:out]
    between = signal[out:at]
    assert np.abs(before).max() > 40, np.abs(before).max()
    if len(between) > 1:
        assert np.abs(np.diff(between)).max() <= 1.5 * np.abs(np.diff(before)).max() + 2
    end = signal[at + len(whole) + 2400:at + len(whole) + 12000]
    assert np.abs(end).max() <= 2, np.abs(end).max()
    print(f"Charger out again: charger-out after {(at - out) / 48:.0f} ms at gain {gain:.3f}, "
          f"silence after it, largest step {np.abs(np.diff(signal[out:out + 9600])).max():.0f}", flush=True)


def assert_rings_on(capture, command, fixture):
    """The charger cue is short, and rings on only while the Low HP edges are on screen."""
    def unplug():
        fixture.power(True)
        assert capture(.65) is not None
        capture(.45, drain=True)

    fixture.power(False)
    assert_pcm(capture, cue("glass", "charger-in"))
    assert capture(.40) is None
    unplug()
    fixture.low_hp = True
    fixture.power(False)
    assert_pcm(capture, long_version(cue("glass", "charger-in")))
    assert capture(.40) is None
    unplug()
    assert_let_go(capture, fixture)
    # Another cue is heard over it, and a locked screen ends it.
    fixture.power(False)
    assert capture(.65) is not None
    capture(.9, drain=True)
    loud = bytearray()
    command("@emit", "notification")
    capture(.6, recording=loud)
    assert np.abs(np.frombuffer(loud, dtype="<i2").astype(int)).max() > 400
    fixture.lock(True)
    capture(.75, drain=True)
    assert capture(.40) is None
    fixture.lock(False)
    assert capture(.65) is not None
    capture(.57, drain=True)
    unplug()
    fixture.low_hp = False
    print("Charger cue: short without Low HP, rings on with it, under other cues, and ends with the lock.", flush=True)


def measure_idle(process):
    before = cpu(process.pid)
    time.sleep(2)
    after = cpu(process.pid)
    stats = dict(line.split(":", 1) for line in Path(f"/proc/{process.pid}/smaps_rollup").read_text().splitlines()[1:])
    print(f"Idle over 2 s: {after - before} process CPU ticks; "
          f"RSS {stats['Rss'].strip()}, PSS {stats['Pss'].strip()}", flush=True)


def cpu(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def test(welcome_chime="pack", *, jazz_pack_default=False, charger=False):
    with contextlib.ExitStack() as stack:
        start(stack, ["pipewire"], "pipewire.log")
        wait_for(lambda: (RUNTIME / "pipewire-0").is_socket())
        start(stack, ["wireplumber", "--profile=policy"], "wireplumber.log")
        wait_for(lambda: subprocess.run(["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"], capture_output=True,
                                         timeout=2).stdout.find(b"boombox-null") >= 0)

        start(stack, ["pipewire-pulse"], "pulse.log")
        wait_for(lambda: subprocess.run(["pactl", "get-default-sink"], capture_output=True,
                                         timeout=2).stdout.strip() == b"boombox-null")
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"], check=True, timeout=2)
        assert sink_ready() is False
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], check=True, timeout=2)
        assert sink_ready() is True
        fixture = Desktop(stack)
        SOCKET.parent.mkdir()
        (STATE / "installed").mkdir(parents=True)
        (STATE / "installed/boombox").write_text("adopt=0\n")
        (STATE / "installed/welcome").touch()
        WELCOME_TICKET.parent.mkdir(parents=True)
        WELCOME_TICKET.touch()
        set_value("pack", "off")
        off = subprocess.run([sys.executable, "-B", str(REPO / "daemon.py")], timeout=2, check=True)
        assert off.returncode == 0 and not SOCKET.exists()
        RELEASE_LINK.parent.mkdir()
        RELEASE_LINK.symlink_to("old-release")
        set_value("pack", "jazz" if jazz_pack_default else "glass")
        set_value("welcome_chime", welcome_chime)
        set_value("window-open", "on")
        set_value("window-close", "on")
        process = start(stack, [sys.executable, "-B", str(REPO / "daemon.py")], "boombox.log")
        wait_for(SHELL_SOCKET.is_socket)
        ipc, _ = fixture.hypr.accept()
        stack.enter_context(ipc)
        event = b"openwindow>>0,1,fixture,Title\n"
        capture = monitor(stack)
        bro = [str(REPO.parent / "bin/bro"), "boombox"]
        bro_env = dict(os.environ, HYPRBRO_HYPR_SIG="fixture")

        def command(*args, check=True):
            return subprocess.run([*bro, *args], env=bro_env, capture_output=True, text=True, check=check, timeout=12)

        def audition(path, *args, gain=.20, slack=.75):
            # A preview lasts as long as its clip: drain the monitor while it plays.
            with subprocess.Popen([*bro, "preview", *args], env=bro_env, stdin=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True) as player:
                assert_pcm(capture, path, gain=gain, slack=slack)
                assert player.wait(timeout=8) == 0, player.stderr.read()

        def refused(reason, *args):
            result = command("preview", *args, check=False)
            assert result.returncode == 1 and reason in result.stderr, (args, result.returncode, result.stderr)
            assert len(result.stderr.strip().splitlines()) == 1, result.stderr
            assert capture(.35) is None

        if charger:
            fixture.native_power, fixture.charger_sound = False, b"boombox"
            fixture.power(True)
            assert capture(.65) is not None
            capture(.45, drain=True)
            assert_rings_on(capture, command, fixture)
            return
        if jazz_pack_default:
            preferences = load()
            assert (preferences["pack"], preferences["welcome_chime"], preferences["volume"]) == ("jazz", "pack", 20)
            saved_welcome = CONFIG_FILE.read_bytes(), UI_FILE.read_bytes()
            print("Jazz Pack default first boot with saved pack=jazz, welcome_chime=pack, volume=20", flush=True)

        assert capture(.30) is None
        assert post("session")
        assert capture(.80) is None and not WELCOME_MARKER.exists()
        if welcome_chime == "jazz-curtain-up":
            fixture.visible = []
            command("@welcome-presented")
        else:
            fixture.visible = ["bro-welcome"]
        welcome_path = cue("glass", "welcome") if welcome_chime == "pack" else named_chime(welcome_chime, "welcome")
        if jazz_pack_default:
            welcome_path = named_chime("jazz-curtain-up", "welcome")
        assert_pcm(capture, welcome_path)
        assert WELCOME_MARKER.is_file()
        assert post("session")
        assert capture(.40) is None
        if jazz_pack_default:
            for candidate, expected in (("pack", welcome_path),
                                        ("jazz-entrance", named_chime("jazz-entrance", "welcome")),
                                        ("jazz-curtain-up", welcome_path)):
                print(f"Jazz Pack welcome audition choice {candidate}", flush=True)
                audition(expected, "welcome_chime", candidate)
            assert (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes()) == saved_welcome
            print("Jazz Pack default first boot and all three previews passed. Saved settings are byte-identical.")
            return
        if welcome_chime != "pack":
            audition(welcome_path, "welcome_chime", welcome_chime)
            assert load()["welcome_chime"] == welcome_chime
        else:
            source = Path.home() / "import-source"
            source.mkdir()
            (source / "pack.toml").write_text('name = "lock-only"\n')
            lock = cue("arcade", "lock")
            shutil.copyfile(lock, source / "lock.wav")
            assert preview_choice(load(), "import-directory", str(source)) == source / "lock.wav"
            assert command("add", str(source)).stdout.strip() == "Added lock-only"
            audition(lock, "pack", "lock-only")
            assert load()["pack"] == "glass"
            set_value("pack", "lock-only")
            capture(.30, drain=True)
            audition(lock, "sound-lock", "pack")
            for key in ("welcome_chime", "sound-login"):
                result = command("preview", key, "pack", check=False)
                assert result.returncode == 1 and "has no cue" in result.stderr
                assert capture(.30) is None
            set_value("pack", "glass")
            capture(.30, drain=True)

            draft = Path.home() / "rentrée lock .wav"
            shutil.copyfile(lock, draft)
            # What is heard is the copy Boombox makes of a person's own file: at the house level, with a soft end.
            played = Path.home() / "lock-as-played.wav"
            own_sound.convert(str(draft), "lock", played)

            def audition_own(name=draft):
                audition(played, "custom-lock", "--", str(name), slack=1.75)  # the copy is made first
            saved = (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes())
            audition(cue("glass", "volume-tick"), "volume", "65", gain=.65)
            refused("Boombox volume is zero", "volume", "0")
            audition_own(f"~/{draft.name}")
            assert command("preview", "volume", "101", check=False).returncode == 1
            assert command("preview", "custom-lock", "--", "~/missing.wav", check=False).returncode == 1
            (Path.home() / "words.mp3").write_text("not a sound")
            assert command("preview", "custom-lock", "--", "~/words.mp3", check=False).returncode == 1
            start_of_it = Path.home() / "start-as-played.wav"  # too long for a window, so its first part plays
            own_sound.convert(str(draft), "window-open", start_of_it)
            audition(start_of_it, "custom-window-open", "--", str(draft), slack=1.75)
            assert (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes()) == saved

            # A press on play is not an automatic cue. Nothing that quiets those quiets it:
            # a session still marked locked (the owner's bug), Do Not Disturb, Locked In, Hold, Bail.
            fixture.lock(True)
            assert capture(.65) is not None
            capture(.57, drain=True)
            command("@emit", "notification")
            assert capture(.40) is None
            audition_own()
            fixture.lock(False)
            assert capture(.65) is not None
            capture(.57, drain=True)
            fixture.dnd = True
            audition_own()
            fixture.dnd = False
            (STATE / "send").write_text("locked-in\n")
            audition_own()
            (STATE / "send").unlink()
            (STATE / "hold").mkdir()
            (STATE / "hold/boombox").touch()
            (STATE / "bailed").touch()
            audition_own()
            (STATE / "hold/boombox").unlink()
            (STATE / "bailed").unlink()
            audition(cue("glass", "window-open"), "sound-window-open", "pack")

            # WirePlumber remembers a mute for everything in the Notification role, which the
            # desktop shell's cues share. A preview neither inherits it nor rewrites it.
            def streams():
                nodes = json.loads(subprocess.check_output(["pw-dump"], timeout=3))
                return [node["id"] for node in nodes if node.get("type") == "PipeWire:Interface:Node"
                        and node.get("info", {}).get("props", {}).get("application.name") == "RoleMute"]

            def remember(muted):
                with subprocess.Popen(["pw-play", "--media-role=Notification",
                                       "--properties={ application.name = RoleMute }", "--raw",
                                       "--rate=48000", "--channels=1", "--format=s16", "/dev/zero"],
                                      stdin=subprocess.DEVNULL) as holder:
                    wait_for(streams)
                    time.sleep(.2)
                    subprocess.run(["wpctl", "set-mute", str(streams()[0]), muted], check=True, timeout=2)
                    time.sleep(.5)
                    holder.terminate()
                wait_for(lambda: not streams())
                capture(.2, drain=True)

            remember("1")
            command("@emit", "notification")
            assert capture(.45) is None, "the fixture did not remember the role mute"
            audition_own()
            command("@emit", "notification")
            assert capture(.45) is None, "a preview rewrote the remembered role mute"
            remember("0")

            # When the output itself cannot be heard, the press says so in one line.
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"], check=True, timeout=2)
            capture(.30, drain=True)
            refused("sound output is muted", "custom-lock", "--", str(draft))
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], check=True, timeout=2)
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0"], check=True, timeout=2)
            capture(.30, drain=True)
            refused("system volume is at zero", "custom-lock", "--", str(draft))
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1.0"], check=True, timeout=2)
            capture(1.0, drain=True)
            assert (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes()) == saved
        measurements = []
        for _ in range(15):
            start_time = time.monotonic()
            ipc.sendall(event)
            first = capture(.65)
            if first is None:
                raise RuntimeError("No test cue reached the null sink")
            measurements.append((first - start_time) * 1000)
            capture(.37, drain=True)
        print("Fixture openwindow to first PCM > 36/32768 at null sink monitor (ms): "
              f"min {min(measurements):.1f}, median {statistics.median(measurements):.1f}, "
              f"max {max(measurements):.1f}; n={len(measurements)}", flush=True)
        # A ten-event burst plays one cue. A second cue extends beyond one clip's duration.
        ipc.sendall(event * 10)
        assert capture(.65) is not None
        capture(.14, drain=True)
        assert capture(.24) is None
        fixture.dnd = True
        ipc.sendall(event)
        assert capture(.40) is None
        fixture.dnd = False
        fixture.drip = True
        ipc.sendall(b"closewindow>>0\n")
        assert capture(.40) is None
        fixture.drip = False
        ipc.sendall(b"closewindow>>0\n")
        assert capture(.65) is not None
        capture(.38, drain=True)
        fixture.lock(True)
        assert capture(.65) is not None
        capture(.37, drain=True)
        ipc.sendall(event)
        assert capture(.40) is None
        command("@emit", "notification")
        assert capture(.40) is None
        command("@emit", "denied")
        assert_pcm(capture, cue("glass", "denied"))
        fixture.lock(False)
        assert capture(.65) is not None
        capture(.57, drain=True)
        command("@emit", "notification")
        assert_pcm(capture, cue("glass", "notification"))
        fixture.dnd = True
        command("@emit", "notification")
        assert capture(.40) is None
        if welcome_chime == "pack":
            with shell_offer(b"unknown") as client:
                assert client.recv(32) == b""
            with shell_offer(b"notification") as client:
                assert client.recv(32) == b"ready"
            assert capture(.40) is None
            with shell_offer(b"notification") as client:
                assert client.recv(32) == b"ready"
                client.sendall(b"play")
            # A per-notification bypass admitted by the shell survives global DND.
            assert_pcm(capture, cue("glass", "notification"))
            set_value("notification", "off")
            capture(.30, drain=True)
            with shell_offer(b"notification") as client:
                assert client.recv(32) == b"ready"
                client.sendall(b"play")
            assert capture(.40) is None
            set_value("notification", "on")
        fixture.dnd = False
        (STATE / "send").write_text("locked-in\n")
        ipc.sendall(event)
        assert capture(.40) is None
        (STATE / "send").unlink()
        fixture.logind_signal("PrepareForSleep", GLib.Variant("(b)", (False,)))
        assert capture(.40) is None
        fixture.logind_signal("PrepareForSleep", GLib.Variant("(b)", (True,)))
        assert_pcm(capture, cue("glass", "sleep"))
        ipc.sendall(b"openlayer>>hyprbro-peace\n")
        assert capture(.65) is not None
        capture(.45, drain=True)
        set_value("kickflip", "on")  # off by default since 01cd9630; the test exercises the cue
        capture(.30, drain=True)
        ipc.sendall(b"kickflip>>end,monitor,3,aborted\n")
        assert capture(.40) is None
        ipc.sendall(b"kickflip>>end,monitor,3,settled\n")
        assert capture(.65) is not None
        capture(.45, drain=True)
        ipc.sendall(b"workspacev2>>2,2\n")
        assert capture(.40) is None
        set_value("workspace", "on")
        capture(.25, drain=True)
        ipc.sendall(b"workspacev2>>3,3\n")
        assert capture(.65) is not None
        capture(.40, drain=True)
        ipc.sendall(b"kickflip>>begin,monitor,3,4,1,0,dispatch\nworkspacev2>>4,4\nkickflip>>end,monitor,4,aborted\n")
        assert capture(.40) is None
        updates = STATE / "updates"
        updates.mkdir()
        candidate = {"available": True, "tag": "v9.9", "error": None}
        (updates / "status.json").write_text(json.dumps(candidate))
        assert capture(.80) is not None
        capture(.75, drain=True)
        (updates / "status.json").write_text(json.dumps(candidate))
        assert capture(.40) is None
        fixture.power(True)
        assert capture(.40) is None
        fixture.native_power = False
        fixture.charger_sound = b"noctalia"
        fixture.power(False)
        assert capture(.40) is None
        fixture.charger_sound = b"boombox"
        fixture.power(True)
        assert capture(.65) is not None
        capture(.45, drain=True)
        if welcome_chime == "pack":
            assert_rings_on(capture, command, fixture)
        subprocess.run(["pactl", "set-sink-volume", "boombox-null", "65%"], check=True, timeout=2)
        assert capture(.85) is not None
        capture(.4, drain=True)
        subprocess.run(["pactl", "set-sink-volume", "boombox-null", "65%"], check=True, timeout=2)
        assert capture(.4) is None
        stamp = time.strftime("%Y%m%d_%H%M%S")
        picture = Path.home() / "Pictures" / f"screenshot_{stamp}-desktop.png"
        picture.write_bytes(b"\x89PNG\r\n\x1a\n" + b"fixture")
        assert capture(.90) is not None
        capture(.4, drain=True)
        if welcome_chime == "pack":
            fixture.cue_hooks = True
            # The fallback yields to the advertised hook, even with native audio off.
            (picture.parent / f"screenshot_{stamp}-region.png").write_bytes(picture.read_bytes())
            assert capture(.45) is None
            # A file event and delivery signal for the same capture still play once.
            (picture.parent / f"screenshot_{stamp}-window.png").write_bytes(picture.read_bytes())
            with shell_offer(b"screenshot") as client:
                assert client.recv(32) == b"ready"
                client.sendall(b"play")
            assert_pcm(capture, cue("glass", "screenshot"))
            assert capture(.40) is None
            fixture.native_screenshot = True
            with shell_offer(b"screenshot") as client:
                assert client.recv(32) == b"ready"
                client.sendall(b"play")
            assert_pcm(capture, cue("glass", "screenshot"))
            fixture.dnd = True
            with shell_offer(b"screenshot") as client:
                assert client.recv(32) == b"ready"
                client.sendall(b"play")
            assert capture(.45) is None
            fixture.dnd = False
        original = CONFIG_FILE.read_text()
        CONFIG_FILE.write_text('future_flag = true\n' + original)
        assert capture(.40) is None
        ipc.sendall(event)
        assert capture(.65) is not None
        capture(.40, drain=True)
        CONFIG_FILE.write_text("pack = [")
        assert capture(.40) is None
        ipc.sendall(event)
        assert capture(.65) is not None
        capture(.40, drain=True)
        measure_idle(process)
        # Atomically flip the release like core. No event is synthesized on exit or restart.
        next_link = RELEASE_LINK.with_name("next")
        next_link.symlink_to("new-release")
        next_link.replace(RELEASE_LINK)
        assert process.wait(timeout=3) == 75 and not SOCKET.exists()
        assert capture(.40) is None
        ipc.close()
        process = start(stack, [sys.executable, "-B", str(REPO / "daemon.py")], "restart.log")
        wait_for(SOCKET.is_socket)
        ipc, _ = fixture.hypr.accept()
        stack.enter_context(ipc)
        assert capture(.40) is None
        ipc.sendall(event)
        assert capture(.65) is not None  # last good settings survive a restart with a malformed TOML
        capture(.40, drain=True)
        command("@emit", "logout")
        assert_pcm(capture, cue("glass", "logout"))
        command("@emit", "logout")
        assert capture(.40) is None
        for action, event in (("reboot", "reboot"), ("power-off", "shutdown")):
            fixture.logind_signal("PrepareForShutdownWithMetadata", GLib.Variant(
                "(ba{sv})", (True, {"type": GLib.Variant("s", action)})))
            assert_pcm(capture, cue("glass", event))
        CONFIG_FILE.write_text(original)
        set_value("pack", "off")
        assert process.wait(timeout=2) == 0 and not SOCKET.exists() and not SHELL_SOCKET.exists()
        command("@emit", "notification")
        assert capture(.40) is None
        if welcome_chime == "pack":
            for saved_gain, args, path, gain in (
                ("0", ("volume", "65"), cue("glass", "volume-tick"), .65),
                ("20", ("custom-lock", "--", str(draft)), played, .20),
            ):
                set_value("volume", saved_gain)
                off = (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes())
                # The Off path plays synchronously. Keep draining the monitor during it.
                with subprocess.Popen([*bro, "preview", *args], env=bro_env) as audition:
                    assert_pcm(capture, path, gain=gain, slack=1.75)
                    assert audition.wait(timeout=5) == 0
                assert not SOCKET.exists()
                assert (CONFIG_FILE.read_bytes(), UI_FILE.read_bytes()) == off
        print("Private null sink verified: Off, DND, Drip and Noctalia ownership, lock/unlock, locked-in, burst, first welcome, volume tick, saved screenshot and teardown.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--jazz-pack-default"]:
            test(jazz_pack_default=True)
        elif sys.argv[1:] == ["--charger"]:
            test(charger=True)
        else:
            test(*sys.argv[1:])
    except Exception:
        for name in ("pipewire", "wireplumber", "pulse", "capture", "boombox", "restart"):
            path = Path.home() / f"{name}.log"
            if path.is_file():
                print(f"{name}:\n{path.read_text()}", file=sys.stderr)
        raise
