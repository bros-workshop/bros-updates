"""The film rig's stages: Show Off's stage compositor, with no way to reach a real session.

`Rig` owns a runtime dir private to this process (reached through an fd so socket paths stay short) and starts
stages in it:
  - a ROOT stage has no parent display: Aquamarine's headless backend is forced by a preloaded shim
    (headless.cpp, built by run.sh), and the picture is a headless output named SHOWOFF;
  - a CHILD stage is a nested Hyprland whose window maps on a root stage (the live show's deck stages).
Run only through film/run.sh, which supplies the empty environment this relies on.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
from showoff import env, stage as stagemod  # noqa: E402

OUTPUT = stagemod.OUTPUT
MARKER = ".bro-showoff-stage"


class FilmStage(stagemod.Stage):
    """A stage with its own home, extra environment, and a parent that is either nothing or another stage."""

    def __init__(self, *, name: str, parent: "FilmStage | None" = None, extra: dict | None = None, host: str = "",
                 session: bool = False, shim: str = "", **kw):
        super().__init__(headless=parent is None and not host, **kw)
        self.parent = parent
        self.session = session                   # the live show's parentless outer stage: a session exists around it
        self.shim = shim                         # the headless preload to use (default: FILM_HEADLESS_SO, from run.sh)
        self.host = host                         # the live show's outer stage: the absolute path of your session's socket
        self.extra = dict(extra or {})
        self._launch = threading.Lock()
        self._closing = False
        self.home = env.cache_dir() / f"stage-{name}"

    @property
    def live(self) -> bool:
        """Is this stage (or the one it sits on) part of the live show, on a session's own compositor?"""
        return bool(self.host) or self.session or bool(self.parent and self.parent.live)

    def base_env(self) -> dict:
        e = super().base_env()
        # Share the login shader warmer's cache even in disposable homes.
        # The measurement wrapper supplies a private XDG cache instead.
        cache = str(env.xdg("XDG_CACHE_HOME", ".cache"))
        for key in ("MESA_SHADER_CACHE_DIR", "__GL_SHADER_DISK_CACHE_PATH"):
            path = os.environ.get(key, "")
            e[key] = path if os.path.isabs(path) else cache
        for key in ("MESA_SHADER_CACHE_DISABLE", "MESA_GLSL_CACHE_DISABLE", "__GL_SHADER_DISK_CACHE"):
            if key in os.environ:
                e[key] = os.environ[key]
        e.update(DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent",
                 DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent", PULSE_SERVER="unix:/nonexistent",
                 SDL_AUDIODRIVER="dummy")
        # The film opens many short-lived preview and shader workers.
        # Limit their separate heaps. In Quickshell return unused image
        # buffers in the background even when a window stops drawing.
        e.update(MALLOC_ARENA_MAX="2", MALLOC_MMAP_THRESHOLD_="131072", MALLOC_TRIM_THRESHOLD_="131072",
                 MALLOC_CONF="background_thread:true,narenas:2,dirty_decay_ms:250,muzzy_decay_ms:0")
        e.update(self.extra)
        return e

    def spawn(self, *args, **kwargs):
        # An interrupt can catch B preparing a private home. No helper
        # may slip in after stop has collected the stage's children.
        with self._launch:
            if self._closing:
                raise stagemod.StageError("stage closing")
            return super().spawn(*args, **kwargs)

    def stop(self):
        with self._launch:
            self._closing = True
        super().stop()

    def start(self, timeout: float = 30.0) -> None:
        for bad in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"):
            if os.environ.get(bad) and not self.live:
                raise stagemod.StageError(f"{bad} is set: run the rig through showoff/film/run.sh")
        for d in ("config", "cache", "share", "state/hyprbro", "state/kickflip"):
            (self.home / d).mkdir(parents=True, exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        cfg = self.run_dir / "stage.lua"
        cfg.write_text(stagemod.config(size=self.size, scale=self.scale, headless=self.headless, background=self.background))
        e = self.base_env()
        if self.host:
            if not self.host.startswith("/"):
                raise stagemod.StageError("the outer stage needs the absolute path of the session's Wayland socket")
            e["WAYLAND_DISPLAY"] = self.host
        elif self.parent is None:
            so = self.shim or os.environ.get("FILM_HEADLESS_SO", "")
            if not Path(so).is_file():
                raise stagemod.StageError("the headless preload is missing (the film rig: run through showoff/film/run.sh; "
                                          "the live show: make -C showoff install-tools)")
            e["LD_PRELOAD"] = so
            e["HYPRLAND_NO_CRASHREPORTER"] = "1"
        else:
            e["WAYLAND_DISPLAY"] = self.parent.wl
        logf = open(self.run_dir / "stage.log", "w")
        with self._launch:
            if self._closing:
                raise stagemod.StageError("stage closing")
            self.proc = subprocess.Popen(["Hyprland", "-c", str(cfg)], env=e, stdin=subprocess.DEVNULL,
                                         stdout=logf, stderr=logf, start_new_session=True)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.sig:
            if self.proc.poll() is not None:
                raise stagemod.StageError(f"the stage compositor exited at startup (log: {self.run_dir / 'stage.log'})")
            for lock in self.runtime.glob("hypr/*/hyprland.lock"):
                try:
                    lines = lock.read_text().splitlines()
                except OSError:
                    continue
                if lines and lines[0].strip() == str(self.proc.pid) and len(lines) >= 2 \
                        and (lock.parent / ".socket.sock").is_socket():
                    self.sig, self.wl = lock.parent.name, lines[1].strip()
            time.sleep(0.05)
        if not self.sig:
            self.stop()
            raise stagemod.StageError("the stage compositor did not come up in time")
        if self.headless:
            self.ctl("output", "create", "headless", OUTPUT)
            for _ in range(60):
                if OUTPUT in self.ctl("monitors"):
                    break
                time.sleep(0.05)
        self.log(f"stage up: pid {self.proc.pid} sig {self.sig} wl {self.wl}")


class Rig:
    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        rt = run_dir / "rt"
        shutil.rmtree(rt, ignore_errors=True)
        rt.mkdir(parents=True, mode=0o700)
        (rt / MARKER).write_text("")              # showoff/tools/stagehand refuses any socket whose directory lacks this
        self._rt = rt
        self._fd = os.open(rt, os.O_RDONLY)
        os.environ["XDG_RUNTIME_DIR"] = f"/proc/{os.getpid()}/fd/{self._fd}"
        self.stages: list[FilmStage] = []

    def stage(self, name: str, **kw) -> FilmStage:
        st = FilmStage(name=name, run_dir=self.run_dir / name, **kw)
        self.stages.append(st)
        return st

    def close(self) -> None:
        for st in reversed(self.stages):
            st.stop()
        shutil.rmtree(self._rt, ignore_errors=True)
        os.close(self._fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def install_cursor(st: FilmStage, icons: Path | None, theme: str) -> None:
    if icons and (icons / theme).is_dir():
        for dest in (st.home / "share" / "icons", st.home / ".local" / "share" / "icons"):
            if not (dest / theme).exists():
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copytree(icons / theme, dest / theme, symlinks=True)
