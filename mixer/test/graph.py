# testguard: not-an-entry-point (helper imported by t_mixer.py and probes; they carry the guard)
"""Start, inspect and stop the private PipeWire graph that mixer/test/graph.sh prepared."""
import json
import os
import signal
import subprocess
import time
from pathlib import Path

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", "/nonexistent"))
HOME = Path(os.environ.get("HOME", "/nonexistent"))
REAL = ("alsa_", "bluez", "v4l2")
PRETEND = "00_00_5E"      # an address range no real Bluetooth device has: the pretend phone's


def sandboxed():
    """Refuse to start anything unless every path points into the sandbox runtime and home."""
    sb = Path(os.environ["HYPRBRO_TEST_SANDBOX"]).resolve()
    assert sb in HOME.resolve().parents and HOME.name.startswith("mxr."), "HOME is not the mixer sandbox"
    assert RUNTIME.resolve() != Path(f"/run/user/{os.getuid()}").resolve()
    assert Path(os.environ["HYPRBRO_TEST_RUNTIME"]).resolve() in RUNTIME.resolve().parents
    assert os.environ.get("PIPEWIRE_RUNTIME_DIR") == str(RUNTIME)
    assert "WAYLAND_DISPLAY" not in os.environ


def run(argv, **kw):
    kw.setdefault("timeout", 10)
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run(argv, **kw)


def dump():
    return json.loads(run(["pw-dump"]).stdout)


def node_names(objs=None):
    out = []
    for o in objs if objs is not None else dump():
        if o.get("type") == "PipeWire:Interface:Node":
            out.append(o["info"]["props"].get("node.name", ""))
    return out


def assert_no_real_devices():
    bad = [n for n in node_names() if n.startswith(REAL) and PRETEND not in n]
    if bad:
        raise SystemExit(f"FATAL: host devices appeared in the private graph: {bad}")


class Graph:
    def __init__(self):
        sandboxed()
        self.procs = {}

    def _spawn(self, name, argv):
        log = (HOME / f"{name}.log").open("ab")
        proc = self.procs[name] = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        with (HOME / "pids").open("a") as pids:  # graph.sh kills these if the test dies without close()
            pids.write(f"{proc.pid}\t{Path('/proc/%d/comm' % proc.pid).read_text().strip()}\n")

    def start(self):
        self._spawn("pipewire", ["pipewire"])
        self.wait(lambda: (RUNTIME / "pipewire-0").is_socket(), "pipewire socket")
        self._spawn("wireplumber", ["wireplumber", "--profile=policy"])
        self.wait(lambda: run(["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"]).stdout.find("mixer-") >= 0, "default sink")
        self._spawn("pulse", ["pipewire-pulse"])
        self.wait(lambda: run(["pactl", "get-default-sink"]).stdout.strip().startswith("mixer-"), "pulse")
        assert_no_real_devices()

    def wait(self, pred, what, timeout=15):
        end = time.monotonic() + timeout
        while True:
            try:
                if pred():
                    return
            except Exception:
                pass
            if time.monotonic() > end:
                raise SystemExit(f"FATAL: private graph never became ready: {what}")
            time.sleep(0.05)

    def stop(self, *names):
        for name in names or list(self.procs):
            p = self.procs.pop(name, None)
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()

    def restart(self):
        """Kill and start all three daemons again; state files in XDG_STATE_HOME survive."""
        assert_no_real_devices()
        self.stop("pulse", "wireplumber", "pipewire")
        time.sleep(0.3)
        self.start()

    def close(self):
        try:
            assert_no_real_devices()
        finally:
            self.stop()


class Player:
    """One playback or recording stream with chosen properties (pw-cat reading /dev/zero or writing to null)."""

    def __init__(self, app, media="tone", target=None, record=False, extra=""):
        props = f"application.name={app!r} media.name={media!r} {extra}".replace("'", '"')
        argv = ["pw-cat", "-r" if record else "-p", "--raw", "--rate", "48000", "--channels", "2", "--format", "s16",
                "-P", "{ " + props + " }", "--latency", "1024"]
        if target:
            argv += ["--target", target]
        argv.append("-")
        if record:
            self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.proc = subprocess.Popen(argv, stdin=open("/dev/zero", "rb"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
