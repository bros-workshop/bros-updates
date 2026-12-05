"""A Hyprland instance lift measures: a nested one (development, invisible to the parent session) or
the live session (only `bro lift` run deliberately by the user).

Every option lift changes goes through Target.set(): the original value is read first, recorded (for
the live target also on disk, before the change, so `bro lift restore` can undo a crash) and put back
by restore(). Windows lift spawns are tracked and closed by restore().
"""
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from . import env as E


def lua_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {lua_value(x)}" for k, x in v.items()) + " }"
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(lua_value(x) for x in v) + " }"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def lua_config(values: dict) -> str:
    """{"decoration.glow.enabled": False} -> hl.config({ ["decoration.glow.enabled"] = false })."""
    body = ", ".join(f'["{k}"] = {lua_value(v)}' for k, v in values.items())
    return f"hl.config({{ {body} }})"


def option_value(js: dict):
    """getoption -j -> a Python value that hl.config() accepts back."""
    if not isinstance(js, dict):
        return None
    for k in ("bool", "int", "float", "str", "string", "data"):
        if k in js:
            v = js[k]
            if k == "str" and isinstance(v, str) and v == "[[EMPTY]]":
                return ""
            return v
    if "custom" in js:
        return js["custom"]
    return None


class Target:
    kind = "?"

    def __init__(self, sig: str, wl: str = None, pid: int = None, monitor: str = None, hyprctl="hyprctl"):
        self.sig = sig
        self.wl = wl
        self.pid = pid
        self.monitor = monitor
        self.hyprctl_bin = hyprctl
        self.saved = {}          # option -> original value
        self.saved_cursor = None
        self.children = []       # Popen of lift-spawned clients
        self.restore_path = None
        self.pending_hooks = []  # component restores registered before changing state
        self.services = []       # user units lift stopped (started again by restore)
        self.baseline = {}       # run-wide overrides every scenario starts from (e.g. pacer's idle pause off)

    # -------------------------------------------------------------------------------------- hyprctl
    def hyprctl(self, *args, js=False, timeout=5.0):
        cmd = [self.hyprctl_bin, "--instance", self.sig] + (["-j"] if js else []) + list(args)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            return None if js else f"error: {e}"
        if js:
            try:
                return json.loads(r.stdout)
            except ValueError:
                return None
        return r.stdout.strip()

    def eval(self, lua: str) -> tuple[bool, str]:
        out = self.hyprctl("eval", lua) or ""
        low = out.lower()
        return (not out or out == "ok" or not ("error" in low or "fail" in low)), out

    def dispatch(self, lua: str) -> str:
        return self.hyprctl("dispatch", lua) or ""

    def getoption(self, key: str):
        js = self.hyprctl("getoption", key.replace(".", ":"), js=True)
        if js is None:
            return None, False
        if isinstance(js, dict) and js.get("set") is None and not any(k in js for k in ("bool", "int", "float", "str", "custom")):
            return None, False
        return option_value(js), True

    def has_option(self, key: str) -> bool:
        return self.getoption(key)[1]

    def set(self, values: dict) -> tuple[bool, str]:
        """Apply options, remembering each original value (once) for restore()."""
        for k in values:
            if k not in self.saved:
                v, ok = self.getoption(k)
                if ok and v is not None:
                    self.saved[k] = v
        self._persist()
        return self.eval(lua_config(values))

    def reset(self) -> tuple[bool, str]:
        """Start a scenario from the original look: every option lift touched goes back to its original
        value (still remembered for restore()), then the run-wide baseline is applied on top."""
        vals = dict(self.saved)
        vals.update(self.baseline)
        if not vals:
            return True, ""
        return self.eval(lua_config(vals))

    def restore(self) -> list[str]:
        problems = []
        for p in self.children:
            stop_proc(p)
        self.children = []
        if self.saved:
            ok, out = self.eval(lua_config(self.saved))
            if not ok:
                # one bad key must not keep the others from coming back
                for k, v in self.saved.items():
                    ok1, out1 = self.eval(lua_config({k: v}))
                    if not ok1:
                        problems.append(f"{k}: {out1}")
        if self.saved_cursor:
            self.hyprctl("setcursor", *self.saved_cursor)
        for unit in list(self.services):
            try:
                subprocess.run(["systemctl", "--user", "start", unit], timeout=10)
                self.services.remove(unit)
            except (OSError, subprocess.TimeoutExpired) as e:
                problems.append(f"{unit}: {e}")
        self.saved = {}
        self.baseline = {}
        self.saved_cursor = None
        if self.restore_path and not problems and not self.pending_hooks:
            try:
                Path(self.restore_path).unlink()
            except OSError:
                pass
        return problems

    def note_hook(self, component):
        if component not in self.pending_hooks:
            self.pending_hooks.append(component)
            self._persist()

    def forget_hook(self, component):
        if component in self.pending_hooks:
            self.pending_hooks.remove(component)
            self._persist()

    def note_service(self, unit):
        if unit not in self.services:
            self.services.append(unit)
        self._persist()

    def forget_service(self, unit):
        if unit in self.services:
            self.services.remove(unit)
        self._persist()

    def _persist(self):
        if self.restore_path:
            old = E.read_json(Path(self.restore_path), {}) or {}
            old.update({"sig": self.sig, "options": self.saved, "cursor": self.saved_cursor, "services": self.services,
                        "hooks": self.pending_hooks, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            E.write_json(Path(self.restore_path), old)

    # -------------------------------------------------------------------------------------- queries
    def monitors(self):
        return self.hyprctl("monitors", js=True) or []

    def clients(self):
        return self.hyprctl("clients", js=True) or []

    def pacer(self):
        js = self.hyprctl("pacer", js=True, timeout=2.0)
        return js if isinstance(js, dict) and "border" in js else None

    def plugins(self) -> list[str]:
        js = self.hyprctl("plugin", "list", js=True)
        if isinstance(js, list):
            return [p.get("name", "") for p in js]
        out = self.hyprctl("plugin", "list") or ""
        return [ln.split()[1] for ln in out.splitlines() if ln.startswith("Plugin ")]

    def pacer_paused(self):
        """True while pacer holds the border because nobody touched anything (idle pause), None unknown.
        Only the text status says it (`idle pause: ... (paused now|running ...)`)."""
        out = self.hyprctl("pacer", timeout=2.0) or ""
        for line in out.splitlines():
            if line.startswith("idle pause:"):
                return "paused now" in line
        return None

    def frames_total(self):
        """Monotonic frames committed on the target monitor (hypr-pacer >= d670248b2106), else None."""
        js = self.pacer()
        if not js:
            return None
        for m in (js.get("frame_cap") or {}).get("monitors", []):
            if self.monitor is None or m.get("name") == self.monitor:
                v = m.get("commits_total")
                return int(v) if v is not None else None
        return None

    def fps(self):
        """Frames/s committed on the target monitor (hypr-pacer's ~1 s window), None without pacer."""
        js = self.pacer()
        if not js:
            return None
        for m in (js.get("frame_cap") or {}).get("monitors", []):
            if self.monitor is None or m.get("name") == self.monitor:
                return float(m.get("commits_per_s") or 0.0)
        return None

    # -------------------------------------------------------------------------------------- clients
    def client_env(self, extra=None):
        e = {k: v for k, v in os.environ.items() if k in ("HOME", "USER", "LANG", "PATH", "XDG_RUNTIME_DIR",
                                                          "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                                                          "XDG_STATE_HOME", "XCURSOR_PATH", "XCURSOR_SIZE")}
        e["WAYLAND_DISPLAY"] = self.wl or os.environ.get("WAYLAND_DISPLAY", "")
        e["HYPRLAND_INSTANCE_SIGNATURE"] = self.sig
        e.update(extra or {})
        return e

    def spawn(self, argv, extra_env=None, stdout=subprocess.DEVNULL, text=False, stderr=subprocess.DEVNULL,
              tied=False):
        if tied:
            argv = tied_command(argv, death_signal="KILL")
        p = subprocess.Popen(argv, env=self.client_env(extra_env), stdin=subprocess.PIPE, stdout=stdout,
                             stderr=stderr, start_new_session=True, text=text)
        self.children.append(p)
        return p

    def wait_client(self, cls: str, timeout=5.0, gone=False):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            cs = [c for c in self.clients() if c.get("class") == cls]
            if bool(cs) != gone:
                return cs
            time.sleep(0.1)
        return [] if not gone else None

    def child_pids(self):
        pids = set()
        for p in self.children:
            if p.poll() is None:
                pids.add(p.pid)
        return pids


def tied_command(argv, death_signal="TERM"):
    # Set the kernel parent-death signal before exec. Check PPID after arming it to close the fork race.
    return ["setpriv", "--pdeathsig", death_signal, "bash", "-c",
            '[[ $PPID == "$1" ]] || exit 125; shift; exec "$@"', "lift", str(os.getpid()), *argv]


def stop_proc(p, timeout=2.0):
    if p.poll() is not None:
        return
    try:
        if p.stdin:
            p.stdin.close()
    except OSError:
        pass
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        p.terminate()
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
        p.wait(timeout=2)


class Live(Target):
    kind = "live"


class Nested(Target):
    kind = "nested"


def live_signature() -> str | None:
    """The running Hyprland of this user: $HYPRLAND_INSTANCE_SIGNATURE if alive, else the instance serving
    $WAYLAND_DISPLAY (nested instances never do), else the newest live lock (TTY/SSH; core's rule)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig and (E.runtime_dir() / "hypr" / sig).is_dir():
        return sig
    wl = os.environ.get("WAYLAND_DISPLAY")
    if wl:
        hc = shutil.which("hyprctl") or "hyprctl"
        try:
            js = json.loads(subprocess.run([hc, "instances", "-j"], capture_output=True, text=True, timeout=5).stdout)
            for i in js:
                if i.get("wl_socket") == wl:
                    return i.get("instance")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    best, bt = None, 0
    for d in (E.runtime_dir() / "hypr").glob("*/hyprland.lock"):
        try:
            pid = int(d.read_text().split()[0])
            if Path(f"/proc/{pid}/comm").read_text().strip() != "Hyprland":
                continue
            t = d.stat().st_mtime
        except (OSError, ValueError, IndexError):
            continue
        if t >= bt:
            best, bt = d.parent.name, t
    return best


def instance_info(sig: str) -> dict:
    hc = shutil.which("hyprctl") or "hyprctl"
    try:
        js = json.loads(subprocess.run([hc, "instances", "-j"], capture_output=True, text=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    for i in js:
        if i.get("instance") == sig:
            return i
    return {}
