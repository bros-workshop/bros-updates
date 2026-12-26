"""`bro show off`: bring up the stage, play the reel, and always tear it down again.

The show ends when the reel is over, on any input on the stage (key, click, scroll, a real pointer move), when the
stage window loses focus on your desktop, on `bro show off stop` / Ctrl+C / SIGTERM, on `bro bail` (Show Off's bail
hook runs `stop`), or after a hard time limit. Whatever ends it, the stage compositor and everything in it exit,
the run file goes, and your desktop is exactly as it was: the show never writes your settings, and the only things
it asks your compositor to do are to put the stage window on the focused monitor fullscreen and focus it.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from . import env, reel, stage as stagemod

END_RE = re.compile(r"SHOWOFF-END (\S+)")


class Refused(Exception):
    """The show can't start right now (bailed, a game is running, another show is on). Exit 3."""


# ---------------------------------------------------------------------------------------------- host compositor
def host_sig() -> str:
    return os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")


def host_ctl(*argv: str) -> str:
    sig = host_sig()
    if not sig:
        raise OSError("not in a Hyprland session")
    return stagemod._sock_ctl(env.runtime_dir(), sig, argv)


def host_json(what: str):
    try:
        return json.loads(host_ctl("-j", what))
    except (OSError, ValueError):
        return None


def focused_monitor() -> dict | None:
    mons = host_json("monitors") or []
    for m in mons:
        if m.get("focused"):
            return m
    return mons[0] if mons else None


def stage_size(m: dict | None) -> tuple[tuple[int, int], float]:
    """The stage's output: the focused monitor's logical size at scale 1 (sharp enough for a show; the host scales
    the window up by the monitor's own scale)."""
    if not m:
        return (1920, 1080), 1.0
    scale = float(m.get("scale") or 1.0) or 1.0
    w, h = int(m.get("width", 1920)), int(m.get("height", 1080))
    if int(m.get("transform", 0)) % 2 == 1:
        w, h = h, w
    return (max(640, round(w / scale)), max(360, round(h / scale))), 1.0


def running() -> dict | None:
    """The show that is on right now (from the run file), if its process is alive."""
    try:
        d = json.loads(env.run_file().read_text())
        pid = int(d.get("pid", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        cmd = ""
    if "showoff" not in cmd and "bro-show" not in cmd:
        return None                                  # a recycled pid
    return d


def stop_running(timeout: float = 5.0) -> bool:
    d = running()
    if not d:
        return False
    pid = int(d["pid"])
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return True


# ---------------------------------------------------------------------------------------------- the show
class Show:
    def __init__(self, *, motion: str | None = None, length: str = "full", only: list[str] | None = None,
                 headless: tuple[int, int] | None = None, frames: Path | None = None, frame_every: float = 0.25,
                 record: Path | None = None, quiet: bool = False, log_dir: Path | None = None):
        less, why = env.less_motion()
        self.motion = motion or ("less" if less else "full")
        self.motion_why = "--motion" if motion else why
        self.length = length
        self.only = only
        self.headless = headless
        self.frames = frames
        self.frame_every = frame_every
        self.record = record
        self.quiet = quiet
        self.run_dir = log_dir or (env.cache_dir() / "run")
        self.custom_log_dir = log_dir is not None
        self.stage: stagemod.Stage | None = None
        self.ui: subprocess.Popen | None = None
        self.reason = ""
        self.ended = threading.Event()
        self.host_addr = ""
        self.result: dict = {}
        self._lines: list[str] = []

    def say(self, msg: str) -> None:
        if not self.quiet:
            print(msg, flush=True)

    def log(self, msg: str) -> None:
        self._lines.append(f"{time.strftime('%H:%M:%S')} {msg}")

    # -------------------------------------------------------------- preflight (also used by --plan)
    def preflight(self) -> dict:
        if env.bailed():
            raise Refused("you're bailed: every effect is off. `bro unbail` first, then show off.")
        level = env.send_level()
        if level == "locked-in":
            raise Refused("locked in: a game is running, so the effects are off. Show off after the game.")
        if running():
            raise Refused("a show is already on (bro show off stop ends it).")
        return {"level": level, "tier": env.tier()}

    def plan(self, has: dict[str, bool] | None = None, *, level: str = "full-send", tier: str = "solid",
             size: tuple[int, int] | None = None) -> dict:
        os.environ["HYPRBRO_MOTION"] = self.motion          # LongBoard's less_motion deck variants follow the show
        names = reel.deck_names(reel.riding_deck(), showcase=(not self.only or "zalgo" in self.only) and reel._lb()[2].acknowledged("zalgo", ["glitch"]))
        decks = [reel.deck_card(n) for n in names]
        lib = env.lib_dir()
        runtimes = {}
        for comp, rel in (("zone", "zone/hyprbro-zone"), ("bouncer", "bouncer/bouncer")):
            p = lib / rel
            if p.is_file() and os.access(p, os.X_OK):
                runtimes[comp] = str(p)
        if has is None:
            has = {c: stagemod.plugin_build(c, "")[0] is not None for c in ("drip", "kickflip")}
        if size is None:
            size = self.headless or stage_size(focused_monitor() if host_sig() else None)[0]
        return reel.build(motion=self.motion, length=self.length, level=level, tier=tier, decks=decks, has=has,
                          runtimes=runtimes, only=self.only, size=size)

    # -------------------------------------------------------------- run
    def run(self) -> int:
        runtime = env.runtime_dir()
        if runtime == Path("/tmp") or not runtime.is_dir() or runtime.stat().st_uid != os.getuid():
            raise Refused("there's no private runtime directory for the show")
        fd = os.open(runtime / "hyprbro-showoff.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused("a show is already starting or running") from None
            return self._run()

    def _run(self) -> int:
        facts = self.preflight()
        if not self.headless and not host_sig():
            raise Refused("the show runs on the desktop (no Hyprland session here).")
        for tool in ("Hyprland", "hyprctl", "qs"):
            if not shutil.which(tool):
                raise Refused(f"{tool} is missing, so there's no stage to show off on.")
        if self.custom_log_dir:
            occupied = self.run_dir.exists() and (not self.run_dir.is_dir() or any(self.run_dir.iterdir()))
            if self.run_dir.is_symlink() or occupied:
                raise Refused("the test log directory must be new or empty")
        elif self.run_dir.exists():
            shutil.rmtree(self.run_dir, ignore_errors=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        if self.headless:
            size, scale = self.headless, 1.0
        else:
            size, scale = stage_size(focused_monitor())
        self.stage = stagemod.Stage(size=size, scale=scale, headless=bool(self.headless), run_dir=self.run_dir,
                                    log=self.log)
        old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        for s in old:
            signal.signal(s, self._on_signal)
        t_start = time.monotonic()
        try:
            self.stage.start()
            self.stage.load_plugins()
            has = {c: self.stage.has(c) for c in ("drip", "kickflip")}
            plan = self.plan(has, level=facts["level"], tier=facts["tier"], size=size)
            reel.write_assets(plan, self.run_dir)
            self._prepare_stage(plan)
            env.run_file().write_text(json.dumps({"pid": os.getpid(), "stage_pid": self.stage.proc.pid, "show": "classic",
                                                  "started": time.time(), "total": plan["total"]}))
            if not self.headless:
                self._place_host_window()
            self.say(f"bro show off: {len(plan['acts']) - 2} acts, {plan['total']:.0f} s"
                     f"{' (less motion)' if self.motion == 'less' else ''}. Any key ends it.")
            self._start_ui(plan)
            if not self.headless:
                threading.Thread(target=self._watch_host, daemon=True).start()
            if self.frames:
                threading.Thread(target=self._grab_frames, daemon=True).start()
            if self.record:
                self._start_record()
            limit = plan["total"] + 20.0
            while not self.ended.is_set():
                if self.ui.poll() is not None:
                    self._end(self._ui_reason() or "ui-exit")
                    break
                if not self.stage.alive():
                    self._end("stage-died")
                    break
                if time.monotonic() - t_start > limit:
                    self._end("time-limit")
                    break
                self.ended.wait(0.2)
            # the UI plays its collapse after an interrupt; give it a moment to finish on its own
            if self.ui and self.ui.poll() is None:
                try:
                    self.ui.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    pass
            self.result = {"reason": self.reason or self._ui_reason() or "done", "plan_total": plan["total"],
                           "elapsed": round(time.monotonic() - t_start, 2), "plugins": dict(self.stage.plugins),
                           "motion": self.motion, "motion_why": self.motion_why}
        finally:
            self._teardown()
            for s, h in old.items():
                signal.signal(s, h)
        r = self.result.get("reason", "")
        if r == "done":
            self.say("That's BrOS. (bro show me around for the guided tour)")
        elif r.startswith("interrupt") or r in ("signal", "focus", "stop"):
            self.say("Show's over.")
        else:
            self.say(f"The show ended early ({r}). Log: {self.run_dir}/show.log")
        return 0 if (r == "done" or r.startswith("interrupt") or r in ("signal", "focus", "stop")) else 1

    def _on_signal(self, signum, _frame):
        self._end("signal" if signum != signal.SIGTERM else "stop")

    def _end(self, reason: str) -> None:
        if not self.reason:
            self.reason = reason
            self.log(f"end: {reason}")
        self.ended.set()

    def _ui_reason(self) -> str:
        try:
            text = (self.run_dir / "ui.log").read_text(errors="replace")
        except OSError:
            return ""
        m = END_RE.findall(text)
        return m[-1] if m else ""

    # -------------------------------------------------------------- stage setup
    def _prepare_stage(self, plan: dict) -> None:
        st = self.stage
        less = plan["motion"] == "less"
        if st.has("drip"):
            q = 0.5 if plan["chill"] else 1.0
            lua = ("hl.config({ plugin = { drip = { enabled = %s, open = \"none\", close = \"none\", per_app = [==[%s]==], "
                   "glitch_opt_in = false, quality = %s, max_concurrent = 4, neighbor_delay = 1.2 } } })"
                   % ("false" if less else "true", reel.per_app_rules(), q))
            st.eval(lua)
            if plan["chill"]:
                st.eval('if hl.get_config("plugin.drip.max_fps") ~= nil then hl.config({ plugin = { drip = { max_fps = 30 } } }) end')
            st.eval('if hl.get_config("plugin.drip.sound") ~= nil then hl.config({ plugin = { drip = { sound = false } } }) end')
        if st.has("kickflip"):
            st.eval('hl.config({ plugin = { kickflip = { enabled = %s, faces = "live", spin_speed = 0.65 } } })'
                    % ("false" if less else "true"))
            st.eval('if hl.get_config("plugin.kickflip.walls") ~= nil then hl.config({ plugin = { kickflip = { walls = true, wrap = true } } }) end')
        if less:
            st.eval("hl.config({ animations = { enabled = false } })")
        first = next(iter(plan["decks"].values()))
        if first.get("fragment"):
            st.eval(f'dofile({stagemod.lua_str(first["fragment"])})')

    def _start_ui(self, plan: dict) -> None:
        qml = env.COMP_DIR / "ui"
        extra = {"SHOWOFF_PLAN": str(self.run_dir / "plan.json"), "SHOWOFF_MOTION": plan["motion"],
                 "SHOWOFF_CHILL": "1" if plan["chill"] else "0", "HYPRBRO_ROOT": str(env.ROOT),
                 "HYPRBRO_MOTION": plan["motion"], "QT_LOGGING_RULES": "qml.debug=true"}
        self.ui = self.stage.spawn(["qs", "-p", str(qml)], extra_env=extra, log_name="ui.log")

    # -------------------------------------------------------------- your desktop: the stage window, fullscreen, focused
    def _place_host_window(self) -> None:
        pid = self.stage.proc.pid
        addr = ""
        for _ in range(100):
            for c in host_json("clients") or []:
                if c.get("pid") == pid:
                    addr = c.get("address", "")
                    break
            if addr:
                break
            time.sleep(0.03)
        if not addr:
            self.log("host: the stage window never appeared")
            return
        self.host_addr = addr
        ws = (host_json("activeworkspace") or {}).get("id")
        sel = f"address:{addr}"
        if ws is not None:
            host_ctl("dispatch", f'hl.dsp.window.move({{ window = "{sel}", workspace = "{ws}", follow = true }})')
        host_ctl("dispatch", f'hl.dsp.window.fullscreen({{ window = "{sel}", mode = "fullscreen", action = "set" }})')
        host_ctl("dispatch", f'hl.dsp.focus({{ window = "{sel}" }})')
        self.log(f"host: stage window {addr} on workspace {ws}, fullscreen")

    def _watch_host(self) -> None:
        """Your compositor's event socket (no polling): the stage losing focus or closing ends the show."""
        sig = host_sig()
        path = env.runtime_dir() / "hypr" / sig / ".socket2.sock"
        grace_until = time.monotonic() + 2.0
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(str(path))
                s.settimeout(0.5)
                buf = b""
                while not self.ended.is_set():
                    try:
                        chunk = s.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        return
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        ev, _, data = line.decode(errors="replace").partition(">>")
                        if not self.host_addr:
                            continue
                        mine = self.host_addr.removeprefix("0x")
                        if ev == "closewindow" and data == mine:
                            self._end("stage-closed")
                        elif ev == "activewindowv2" and time.monotonic() > grace_until and data and data != mine:
                            self._end("focus")
        except OSError as e:
            self.log(f"host events: {e}")

    # -------------------------------------------------------------- evidence (tests, docs)
    def _grab_frames(self) -> None:
        self.frames.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        i = 0
        while not self.ended.is_set() and self.stage and self.stage.alive():
            t = time.monotonic() - t0
            try:
                self.stage.capture(self.frames / f"f{i:04d}-{t:06.2f}.png")
            except (OSError, subprocess.SubprocessError):
                pass
            i += 1
            self.ended.wait(max(0.0, self.frame_every - (time.monotonic() - t0 - t)))

    def _start_record(self) -> None:
        if not shutil.which("wf-recorder"):
            return
        self.record.parent.mkdir(parents=True, exist_ok=True)
        self.stage.spawn(["wf-recorder", "-y", "-o", stagemod.OUTPUT if self.headless else "WAYLAND-1",
                          "-r", "30", "-f", str(self.record)], log_name="record.log")

    # -------------------------------------------------------------- teardown: always
    def _teardown(self) -> None:
        self.ended.set()
        if self.stage:
            self.stage.stop()           # the UI, the saver, the lock preview, the recorder, then the compositor
        try:
            env.run_file().unlink()
        except OSError:
            pass
        try:
            (self.run_dir / "show.log").write_text("\n".join(self._lines) + "\n")
        except OSError:
            pass
