"""One optional, on-demand reader. Only the brief ID crosses into the card builder."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent / "lingo/lib")]
import briefs


def local_model():
    """The installed pair, or None. No downloads or unpacking in the request path."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "bros-models"
    weights = data / "reasoning/qwen3.5-4b/Qwen3.5-4B-Q4_K_M.gguf"
    server = data / "runtime/llama-b13364/llama-server"
    if not weights.is_file() or not shutil.which("bwrap"):
        return None
    if not server.is_file():
        server = Path(shutil.which("llama-server") or data / "runtime/llama-b13364-vulkan-x64.tar.gz")
    if server.is_file() and (server.suffix == ".gz" or os.access(server, os.X_OK)):
        return weights, server.resolve()


def enough_memory():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) >= 3584 * 1024
    except (OSError, ValueError, IndexError):
        pass
    return False


# The offline kit can also contain just the verified upstream archive. Use
# its runtime inside the private tmpfs for this invocation only.
BUNDLE = """
import hashlib, io, os, sys, tarfile
data = open('/bundle', 'rb').read()
if hashlib.sha256(data).hexdigest() != 'fe9e31b25e0c7d9a92e55a80666577c2f2aff68c4a5c1eeb5e1dd0402ecff254':
    sys.exit(1)
with tarfile.open(fileobj=io.BytesIO(data)) as archive:
    archive.extractall('/tmp', filter='data')
os.execv('/tmp/llama-b13364/llama-server', ['llama-server', *sys.argv[1:]])
"""


def launch(weights, server, cache, ipc):
    # The server sees no home, session sockets or network. Killing the worker also
    # tears down the new PID namespace, even in the middle of a long first read.
    args = ["nice", "-n", "15", "bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
            "--ro-bind", "/etc", "/etc", "--ro-bind", "/sys", "/sys", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/run", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp", "--dev-bind-try", "/dev/dri", "/dev/dri",
            "--ro-bind", weights, "/local.gguf", "--bind", cache, "/slots", "--bind", ipc, "/ipc", "--chdir", "/tmp"]
    if server.suffix == ".gz":
        args += ["--ro-bind", server, "/bundle", "/usr/bin/python3", "-ISB", "-c", BUNDLE]
    else:
        args += ["--ro-bind", server.parent, "/engine", "/engine/llama-server"]
    args += ["--offline", "-m", "/local.gguf", "--jinja", "-ngl", "99", "-t", "4",
            "-c", "12288", "-np", "1", "--host", "/ipc/local.sock", "--slot-save-path", "/slots"]
    return subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def shutdown(process):
    process.kill()
    process.wait()
    # bwrap can exit before its PID namespace has finished tearing down.
    # Only probe our private group. Signal zero never signals a process.
    for _ in range(100):
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(.01)
    return False


def cache_dir():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/bigbro/briefs"


def idle_on_power():
    """Use Zone's actual compositor idle notification, never just the lock screen."""
    from lingo import stats
    runtime = os.environ.get("HYPRBRO_RUNTIME") or os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "hyprbro")
    try:
        if not os.path.isabs(runtime) or stats.on_ac() is not True:
            return False
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(.3)
            sock.connect(os.path.join(runtime, "zone.sock"))
            sock.sendall(b"status\n")
            with sock.makefile("rb") as reply:
                zone = json.loads(reply.readline(8192))
        return (zone["idle"] is True and zone["profile"] == "ac" and not zone["blocked"]
                and not zone["bailed"] and zone["level"] != "locked-in")
    except (OSError, ValueError, KeyError, TypeError):
        return False


def fingerprint(pair, finder):
    """A changed prompt, model or runtime needs a new idle read. Never hash gigabytes on a request."""
    prompt = briefs.Chooser(finder.briefs, Path("local.sock"), finder.words).talk
    files = [(s.st_ino, s.st_size, s.st_mtime_ns) for s in (p.stat() for p in pair)]
    return hashlib.sha256(json.dumps([files, prompt]).encode()).hexdigest()


def stamp(key):
    slot = (cache_dir() / "briefs.slot").stat()
    if not slot.st_size:
        raise OSError("empty saved list")
    return f"{key} {slot.st_ino} {slot.st_size} {slot.st_mtime_ns}"


def prepared(key):
    try:
        return (cache_dir() / "ready").read_text() == stamp(key)
    except (OSError, ValueError):
        return False


class Reader:
    IDLE = 300

    def __init__(self):
        self.finder = briefs.Finder(briefs.load())
        self.process = self.ipc = self.timer = None
        self.lock = threading.Lock()
        self.lease = None
        self.building = False

    def spawn(self, pair):
        cache = cache_dir()
        self.ipc = tempfile.TemporaryDirectory(prefix="bb-", dir=os.getenv("XDG_RUNTIME_DIR"))
        ipc = Path(self.ipc.name)
        self.process = launch(*pair, cache, ipc)
        model = briefs.Chooser(self.finder.briefs, ipc / "local.sock", self.finder.words)
        model.restore_only = not self.building
        return self.process, model

    def start(self, pair, *, building=False):
        cache = cache_dir()
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lease = (cache / "worker.lock").open("a")
        fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.building = building
        thread = threading.Thread(target=self.prepare, args=(pair, *self.spawn(pair)), daemon=True)
        thread.start()
        return thread

    def prepare(self, pair, process, model):
        # A damaged slot poisons this server. The chooser has replaced the
        # file, so give it one fresh process. Words answer throughout.
        for attempt in range(2):
            for _ in range(240):
                if process.poll() is not None:
                    return
                if model.place.exists() and (status := model.warm()):
                    break
                time.sleep(.25)
            else:
                return
            with self.lock:
                if process is not self.process:
                    return
                if status in ("saved", "read"):
                    self.finder.model = model
                    return
                if not self.building:
                    (cache_dir() / "ready").unlink(missing_ok=True)
                if status != "damaged" or attempt or not self.building or not self.stop_worker():
                    self.stop()
                    return
                try:
                    process, model = self.spawn(pair)
                except OSError:
                    self.stop()
                    return

    def find(self, text):
        with self.lock:
            if self.process and self.process.poll() is not None:
                self.stop()
            if not self.process and (pair := local_model()) and enough_memory():
                try:
                    if prepared(fingerprint(pair, self.finder)):
                        self.start(pair)
                except OSError:
                    self.stop()
            if self.process:
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(self.IDLE, self.expire)
                self.timer.daemon = True
                self.timer.start()
            found = self.finder.find(text)
            if self.finder.model and not self.finder.model.ready:
                self.stop()
            return found

    def stop(self):
        if self.timer:
            self.timer.cancel()
        self.timer = None
        self.stop_worker()
        if self.lease:
            self.lease.close()
            self.lease = None

    def stop_worker(self):
        stopped = not self.process or shutdown(self.process)
        if self.ipc:
            self.ipc.cleanup()
        self.finder.model = self.process = self.ipc = None
        return stopped

    def expire(self):
        with self.lock:
            if self.timer is threading.current_thread():
                self.stop()

    def close(self):
        with self.lock:
            self.stop()


def prepare_cache():
    """A short-lived timer job. Leave the next attempt to the timer if interrupted."""
    pair = local_model()
    if not pair or not idle_on_power() or not enough_memory():
        return True
    reader = Reader()
    try:
        key = fingerprint(pair, reader.finder)
        if prepared(key):
            return True
        thread = reader.start(pair, building=True)
        deadline = time.monotonic() + 2 * (briefs.Chooser.READING + 60)
        paused = None
        while thread.is_alive():
            thread.join(.75)
            if not thread.is_alive():
                break
            if time.monotonic() >= deadline:
                return False
            active = idle_on_power()
            with reader.lock:
                process = reader.process
                if not process or process.poll() is not None:
                    return False
                if not active and not paused:
                    os.killpg(process.pid, signal.SIGSTOP)
                    paused = time.monotonic()
                elif active and paused:
                    os.killpg(process.pid, signal.SIGCONT)
                    paused = None
                if paused and (not enough_memory() or time.monotonic() - paused > 360):
                    return True
        if not reader.finder.model or fingerprint(pair, reader.finder) != key:
            return False
        (cache_dir() / "ready").write_text(stamp(key))
        return True
    except BlockingIOError:
        return True  # A reader is already using this slot.
    except OSError:
        return False
    finally:
        reader.close()


if __name__ == "__main__":
    if sys.argv[1:] != ["--prepare"]:
        raise SystemExit("Usage: python3 -IB bigbro/thinking.py --prepare")
    if not prepare_cache():
        raise SystemExit("The local reader could not save its list. Big Bro can still match words.")
