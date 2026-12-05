"""Start/stop a nested Hyprland for development runs.

Safety (CHARTER): the instance gets a clean environment (env -i) with a throwaway HOME and all four
XDG_* dirs inside it; its own output on the parent session is disabled, so it opens no window there;
it renders on a headless output LIFT-1. The only thing it touches on the live session is reading
`hyprctl instances` / `clients` (refuses to start while a Steam game runs). Only the PID it started is
ever killed.
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import env as E
from .target import Nested, live_signature, tied_command

SCENE = "scene.lua"


def _instances():
    try:
        return json.loads(subprocess.run(["hyprctl", "instances", "-j"], capture_output=True, text=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def game_running() -> bool:
    sig = live_signature()
    if not sig:
        return False
    try:
        out = subprocess.run(["hyprctl", "--instance", sig, "clients", "-j"], capture_output=True, text=True, timeout=5).stdout
        return any(str(c.get("class", "")).startswith("steam_app_") for c in json.loads(out))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def deck_lua(deck: str, out: Path) -> str | None:
    """LongBoard's Hyprland fragment for a deck (read-only use of longboard's library)."""
    lb = E.repo_root() / "longboard/lib"
    if not lb.is_dir():
        return None
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from longboard import deck as D, hypr; "
            "print(hypr.fragment(D.resolve(sys.argv[2], use_overrides=False)))")
    envv = {"HOME": str(out.parent), "PATH": os.environ.get("PATH", "/usr/bin"), "HYPRBRO_ROOT": str(E.repo_root()),
            "XDG_CONFIG_HOME": str(out.parent / ".config"), "XDG_STATE_HOME": str(out.parent / ".local/state"),
            "XDG_DATA_HOME": str(out.parent / ".local/share"), "XDG_CACHE_HOME": str(out.parent / ".cache")}
    try:
        r = subprocess.run(["python3", "-I", "-c", code, str(lb), deck], capture_output=True, text=True, timeout=20, env=envv)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or "hl.config" not in r.stdout:
        return None
    out.write_text(r.stdout)
    return str(out)


def find_so(comp: str, name: str) -> str | None:
    env_key = f"LIFT_{comp.upper()}_SO"
    if os.environ.get(env_key):
        return os.environ[env_key]
    for p in (E.repo_root() / comp / "build" / name, E.repo_root() / comp / "build/dev" / name):
        if p.is_file():
            return str(p)
    if comp == "outline":
        lib = E.lib_dir() / comp
        try:
            current = Path((lib / "current").read_text().strip()).name
        except OSError:
            return None
        if current and (lib / current).is_file():
            return str(lib / current)
    return None


class NestedRun:
    def __init__(self, deck="golden-era", mode="1920x1080@60", scale=1.5, plugins=("pacer",), workdir=None,
                 border_fps=15, log=print):
        self.deck = deck
        self.mode = mode
        self.scale = scale
        self.plugins = plugins
        self.border_fps = border_fps
        base = Path(workdir) if workdir else E.cache_dir() / "nested"
        base.mkdir(parents=True, exist_ok=True)
        self.dir = Path(tempfile.mkdtemp(prefix="run-", dir=str(base)))
        self.home = self.dir / "home"
        self.proc = None
        self.target = None
        self.log = log

    def env(self) -> dict:
        h = self.home
        e = {"HOME": str(h), "USER": os.environ.get("USER", "lift"), "LANG": "C.UTF-8",
             "PATH": "/usr/local/bin:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(E.runtime_dir()),
             "XDG_CONFIG_HOME": str(h / ".config"), "XDG_DATA_HOME": str(h / ".local/share"),
             "XDG_STATE_HOME": str(h / ".local/state"), "XDG_CACHE_HOME": str(h / ".cache"),
             "HYPRLAND_NO_SD_VARS": "1", "HYPRLAND_NO_SD_TARGET": "1", "HYPRLAND_NO_CRASHREPORTER": "1",
             "HYPRBRO_NO_LIVE": "1", "HYPR_BURN_SENTINEL": "off", "HYPRBRO_SENTINEL": "off",
             "LIFT_MODE": self.mode, "LIFT_SCALE": str(self.scale), "LIFT_BORDER_FPS": str(self.border_fps)}
        # cursor themes are read (never written) from the real data dirs
        real = E.real_home()
        e["XCURSOR_PATH"] = ":".join([str(real / ".local/share/icons"), "/usr/share/icons"])
        # a still cursor: an animated theme renders a frame every 67-100 ms and drowns small effects
        # (the `cursor` scenario measures the animated one on purpose)
        e["XCURSOR_THEME"] = os.environ.get("LIFT_CURSOR_THEME", "Adwaita")
        e["XCURSOR_SIZE"] = "24"
        return e

    def start(self, timeout=15.0) -> Nested:
        if not os.environ.get("WAYLAND_DISPLAY"):
            raise RuntimeError("no WAYLAND_DISPLAY: a nested Hyprland needs a parent Wayland session")
        if game_running():
            raise RuntimeError("a Steam game is running in your session: not starting a nested Hyprland")
        if not shutil.which("Hyprland"):
            raise RuntimeError("Hyprland not found")
        for d in (".config", ".local/share", ".local/state", ".cache"):
            (self.home / d).mkdir(parents=True, exist_ok=True)
        e = self.env()
        lua = deck_lua(self.deck, self.dir / "deck.lua") if self.deck else None
        if self.deck and not lua:
            self.log(f"lift: couldn't generate the {self.deck} look via LongBoard; plain scene")
        if lua:
            e["LIFT_DECK_LUA"] = lua
        names = {"pacer": "hypr-pacer.so", "drip": "hypr-drip.so", "kickflip": "hypr-kickflip.so"}
        for comp in self.plugins:
            so = find_so(comp, names.get(comp, f"hypr-{comp}.so"))
            if so:
                # a private copy: a rebuilt .so at the same path is never picked up by a running dlopen
                dst = self.dir / f"{comp}-{int(time.time())}.so"
                shutil.copy2(so, dst)
                e[f"LIFT_{comp.upper()}_SO"] = str(dst)
            else:
                self.log(f"lift: no {comp} build found (make -C {comp} build); scene runs without it")
        if "kickflip" in self.plugins:
            e["KICKFLIP_TEST"] = "1"
        scene = E.lift_dir() / "nested" / SCENE
        before = {i.get("instance") for i in _instances()}
        e["WAYLAND_DISPLAY"] = os.environ["WAYLAND_DISPLAY"]
        with (self.dir / "hyprland.out").open("w") as logf:
            command = tied_command(["nice", "-n", "10", "Hyprland", "-c", str(scene)])
            self.proc = subprocess.Popen(command, env=e, stdin=subprocess.DEVNULL, stdout=logf,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        sig = wl = None
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"nested Hyprland exited at start-up (see {self.dir}/hyprland.out)")
            for i in _instances():
                if i.get("instance") not in before and int(i.get("pid", -1)) in (self.proc.pid, self._hypr_pid()):
                    sig, wl = i["instance"], i.get("wl_socket")
            if sig and wl:
                break
            time.sleep(0.1)
        if not sig:
            self.stop()
            raise RuntimeError("nested Hyprland never registered an instance")
        pid = self._hypr_pid() or self.proc.pid
        self.target = Nested(sig, wl, pid, "LIFT-1")
        self.target.hyprctl("output", "create", "headless", "LIFT-1")
        for _ in range(50):
            if any(m.get("name") == "LIFT-1" for m in self.target.monitors()):
                break
            time.sleep(0.1)
        time.sleep(1.0)  # plugin loads trigger a second parse
        if e.get("LIFT_OUTLINE_SO"):
            # Outline needs PointerManager and the renderer, both ready after startup.
            out = self.target.hyprctl("plugin", "load", e["LIFT_OUTLINE_SO"])
            if out != "ok":
                self.log(f"lift: could not load Outline: {out}")
        return self.target

    def _hypr_pid(self):
        """`nice` execs Hyprland, so the pid is the same; kept for clarity if a wrapper is ever added."""
        return self.proc.pid if self.proc else None

    def stop(self):
        if self.target:
            for p in self.target.children:
                try:
                    p.kill()
                except OSError:
                    pass
        if self.proc and self.proc.poll() is None:
            if self.target:
                self.target.dispatch("hl.dsp.exit()")
            try:
                self.proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=3)
        self.proc = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.stop()
