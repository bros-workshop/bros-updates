"""The new show, live on your desktop: `bro show off` when its files are installed and motion is full.

The two private Decks share the audio clock and the outer stage's Prism mixer. What this
module adds is everything that makes it safe on a session: the stage is one window on your compositor, fullscreen
and focused; every compositor under it lives in a runtime directory of the show's own (so nothing in the show can
find your session's sockets, and tools that drive the stages can check they are the show's); any key, click, scroll
or pointer move ends it, as does the window losing focus, `bro show off stop`, a signal, Bail, or a time limit; and
whatever ends it, the run directory and persistent shader cache stay under the show cache.

Sound is the one thing that leaves the stage: the score plays through your own audio, started on the film clock.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from . import director, env, stage as stagemod

FILM = env.COMP_DIR / "film"

def assets_root() -> Path:
    v = os.environ.get("HYPRBRO_SHOWOFF_ASSETS", "")
    return Path(v) if v.startswith("/") else env.COMP_DIR / "media"


def _manifest_path() -> Path | None:
    """The tracked file list, or (tests only: synthetic clips) the one HYPRBRO_SHOWOFF_MANIFEST names."""
    v = os.environ.get("HYPRBRO_SHOWOFF_MANIFEST", "")
    return Path(v) if v.startswith("/") else None


def problems() -> list[str]:
    """Why the new show cannot play here, as plain lines; empty when it can."""
    root = assets_root()
    if not root.is_dir():
        return [f"{root} is not there"]
    try:
        from . import assets
        mp = _manifest_path()
        if not assets.manifest(mp):
            return ["the show's file list (showoff/assets.manifest) is empty"]
        bad = assets.check(base=root, manifest_path=mp)
    except Exception as e:  # noqa: BLE001
        return [f"the show's file list is broken ({e})"]
    if not bad and director.host_sig():                  # the mixer, for the Hyprland the stage will run
        commit = (director.host_json("version") or {}).get("commit", "")
        so, why = mixer_plugin(commit)
        if so is None:
            bad = [f"its mixer is not built for this Hyprland ({why})"]
    return bad


def voice_takes() -> dict[str, Path]:
    """Your own "bro", if you have recorded one: ~/.local/share/hyprbro/voice/bro.wav, and optionally bro-dry.wav
    (the word plain, for the hole at a phrase end) and bro-big.wav (the word treated, for the hush before a drop)
    beside it. Each take the show would play, by name. A missing, short, silent or unreadable file is the normal
    case: the take is simply not there. The show only plays these files; it never records and never copies them."""
    import wave
    d = env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro" / "voice"
    out: dict[str, Path] = {}
    for take, names in (("dry", ("bro-dry.wav", "bro.wav")), ("big", ("bro-big.wav", "bro.wav"))):
        for n in names:
            f = d / n
            try:
                with wave.open(str(f), "rb") as w:
                    secs = w.getnframes() / float(w.getframerate() or 1)
                    if not (0.05 <= secs <= 4.0) or w.getsampwidth() != 2:
                        continue
                    raw = w.readframes(min(w.getnframes(), w.getframerate() * 4))
                peak = max(abs(int.from_bytes(raw[i:i + 2], "little", signed=True)) for i in range(0, len(raw) - 1, 2 * 16))
                if peak < 600:                               # silence
                    continue
            except Exception:  # noqa: BLE001
                continue
            out[take] = f
            break
    return out


def stand_in_line(bad: list[str]) -> str:
    """The one line said when the classic reel plays in the new show's place."""
    if not installed():
        return "the new show's files aren't here yet, so here's the classic reel."
    if "mixer" in bad[0]:
        return f"the new show can't play yet ({bad[0]}), so here's the classic reel."
    return f"the new show's files don't match ({bad[0]}), so here's the classic reel."


def installed() -> bool:
    return assets_root().is_dir()


def mixer_plugin(commit: str) -> tuple[Path | None, str]:
    v = os.environ.get("HYPRBRO_SHOWOFF_MIXER", "")
    if v.startswith("/") and Path(v).is_file():
        return Path(v), ""
    return stagemod.plugin_build("showoff", commit)


class LiveRig:
    """The show's compositors, in a runtime directory of their own under the run directory."""
    MARKER = ".bro-showoff-stage"

    def __init__(self, run_dir: Path, stage_cls):
        self.run_dir = run_dir
        rt = run_dir / "rt"
        shutil.rmtree(rt, ignore_errors=True)
        rt.mkdir(parents=True, mode=0o700)
        (rt / self.MARKER).write_text("")
        self._rt = rt
        self._fd = os.open(rt, os.O_RDONLY)
        self.short = Path(f"/proc/{os.getpid()}/fd/{self._fd}")     # socket paths stay short however deep the run dir
        self._cls = stage_cls
        self.stages: list = []

    def stage(self, name: str, **kw):
        st = self._cls(name=name, run_dir=self.run_dir / name, **kw)
        st.runtime = self.short
        self.stages.append(st)
        return st

    def close(self) -> None:
        for st in reversed(self.stages):
            try:
                st.stop()
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(self._rt, ignore_errors=True)
        os.close(self._fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PresenterFailed(Exception):
    """The presenter could not put the stage on the desktop; the classic reel takes over."""


def presenter_tools() -> tuple[Path | None, Path | None]:
    """(presenter, headless preload) when both are installed (showoff/tools: make install-tools), else (None, None).
    With them the stage renders at the panel's own pixels with no window of its own, and the presenter (a small
    client of the show's) puts its frames on the desktop 1:1, sharp on a scaled monitor. Without them, the classic reel plays."""
    if os.environ.get("HYPRBRO_SHOWOFF_NO_PRESENTER") == "1":
        return None, None
    out = []
    for var, name in (("HYPRBRO_SHOWOFF_PRESENTER", "presenter"), ("HYPRBRO_SHOWOFF_HEADLESS", "headless.so")):
        v = os.environ.get(var, "")
        f = Path(v) if v.startswith("/") else env.lib_dir() / "showoff" / name
        if not f.is_file():
            return None, None
        out.append(f)
    return out[0], out[1]


class LiveShow(director.Show):
    """`bro show off`, the new show. Refusals, the lock, the run file and the goodbye are the classic director's."""

    def __init__(self, *, bars: str = "", **kw):
        super().__init__(**kw)
        self.bars = bars                         # `bro show off check`: the cold open only
        self.mode = "presenter"
        self.presenter = None

    def _run(self) -> int:
        self.preflight()
        if not director.host_sig():
            raise director.Refused("the show runs on the desktop (no Hyprland session here).")
        for tool in ("Hyprland", "hyprctl", "qs"):
            if not shutil.which(tool):
                raise director.Refused(f"{tool} is missing, so there's no stage to show off on.")
        wl = os.environ.get("WAYLAND_DISPLAY", "")
        if not wl:
            raise director.Refused("the show needs a Wayland session (WAYLAND_DISPLAY is not set)")
        self.host_socket = wl if wl.startswith("/") else str(env.runtime_dir() / wl)
        for d in (FILM, FILM / "bar"):
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
        if not presenter_tools()[0]:
            raise PresenterFailed("the fullscreen presenter is missing")
        self.say("Setting the stage…")
        return self._go()

    def _go(self) -> int:
        mon = director.focused_monitor()
        w, h = int((mon or {}).get("width", 1920)), int((mon or {}).get("height", 1080))
        size = (h, w) if int((mon or {}).get("transform", 0)) % 2 == 1 else (w, h)
        if self.run_dir.exists():
            shutil.rmtree(self.run_dir, ignore_errors=True)
        import rig as rigmod    # noqa: E402  (the film's stage class: a nested compositor on a parent we name)
        import show as film     # noqa: E402

        root = assets_root()
        fx = os.environ.get("HYPRBRO_SHOWOFF_FX", "")
        args = SimpleNamespace(out=self.run_dir, plugin=None, score=root,
                               bars=self.bars or os.environ.get("HYPRBRO_SHOWOFF_BARS", ""),
                               fx=Path(fx) if fx.startswith("/") else None)
        outer_self = self
        shim = presenter_tools()[1]

        class Film(film.Show):
            def say(self, msg: str) -> None:
                outer_self.log(msg)

            def make_rig(self):
                return LiveRig(self.out, rigmod.FilmStage)

            def make_outer(self):
                st = self.rig.stage("outer", session=True, shim=str(shim), size=size, scale=1.0, log=self.say,
                                    extra={"HYPRBRO_SHOWOFF_STAGE": "1"})
                orig = st.start

                def start(timeout: float = 30.0) -> None:    # the mixer for this compositor's commit, once it is up
                    orig(timeout)
                    try:
                        commit = json.loads(st.ctl("-j", "version")).get("commit", "")
                    except (ValueError, OSError):
                        commit = ""
                    so, why = mixer_plugin(commit)
                    if so is None:
                        raise stagemod.StageError(f"the show's mixer is not built for this compositor ({why})")
                    args.plugin = so
                st.start = start
                return st

            def summary(self, d: dict) -> None:
                outer_self.log("summary: " + json.dumps(d))

            def on_stage(self) -> None:
                outer_self._on_stage(self)

            def on_finish(self) -> None:
                if not outer_self.reason:
                    outer_self._end("done")
                outer_self._stop_presenter()

        self.film = Film(args)
        self.film.deck_size = size
        self.film.sound = os.environ.get("HYPRBRO_SHOWOFF_QUIET") != "1"
        self.film.takes = voice_takes() if self.film.sound else {}
        self.presenter = None
        old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        for s in old:
            signal.signal(s, self._on_signal)
        t_start = time.monotonic()
        threading.Thread(target=self._relay_end, args=(self.ended, self.film), daemon=True).start()
        try:
            self.film.run()
            self.result = {"reason": self.reason or "done", "elapsed": round(time.monotonic() - t_start, 2), "mode": self.mode,
                           "late": self.film.late, "motion": "full"}
        finally:
            self._stop_presenter()
            self._teardown()
            for s, h in old.items():
                signal.signal(s, h)
        r = self.result.get("reason", "")
        if self.bars and r == "done":
            self.say("That was the cold open, shown at the panel's own pixels.")
        elif r == "done":
            self.say("That's BrOS.")
        elif r.startswith("interrupt") or r in ("signal", "focus", "stop"):
            self.say("Show's over.")
        else:
            self.say(f"The show ended early ({r}). Log: {self.run_dir}/show.log")
        return 0 if (r == "done" or r.startswith("interrupt") or r in ("signal", "focus", "stop")) else 1

    # ------------------------------------------------------------------ hooks from the film's director
    def _on_stage(self, film) -> None:
        self.stage = film.outer
        # The score plays in this process (film/soundtrack.py), so it is the music player too.
        env.run_file().write_text(json.dumps({"pid": os.getpid(), "stage_pid": self.stage.proc.pid,
                                              "player_pid": os.getpid() if film.score.enabled else None, "show": "new",
                                              "started": time.time(), "total": film.shots["bars"] * 2.0}))
        self._start_presenter(film)
        total = (film.shots["bars"] * 2.0) if not self.bars else 8.0
        self.say("bro show off: " + (f"{total // 60:.0f} min {total % 60:.0f} s" if not self.bars else "the cold open, 8 s")
                 + ". Any key ends it.")
        threading.Thread(target=self._watch_host, daemon=True).start()
        threading.Thread(target=self._watch_catcher, daemon=True).start()
        over = os.environ.get("HYPRBRO_SHOWOFF_LIMIT", "")              # tests: a short time limit, seconds
        self._limit = time.monotonic() + (float(over) if over.replace(".", "", 1).isdigit() else film.shots["bars"] * 2.0 + 75.0)

    def _start_presenter(self, film) -> None:
        """The stage's picture on your desktop: one fullscreen surface, made by the show's presenter. It is given the
        stage's socket and your session's socket as explicit paths (it reads neither from the environment)."""
        exe = presenter_tools()[0]
        stage_socket = str(Path(self.stage.runtime) / self.stage.wl)
        out = open(self.stage.run_dir / "catch.log", "w")       # its "SHOWOFF-END interrupt:..." lines land here
        err = open(self.stage.run_dir / "presenter.err", "w")
        mon = (director.focused_monitor() or {}).get("name", "")
        plog = self.stage.run_dir / "presenter.log"
        # Nobody touches a key for three minutes, so the screensaver and the lock wait until the show is over.
        director.host_ctl("eval", 'hl.window_rule({ name = "bro-showoff-awake", match = { class = "^bro-showoff$" }, '
                                  'idle_inhibit = "focus" })')
        self.presenter = subprocess.Popen([str(exe), stage_socket, stagemod.OUTPUT, self.host_socket, *(["--monitor", mon] if mon else []),
                                           "--log", str(plog)],
                                          env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, stdin=subprocess.DEVNULL,
                                          stdout=out, stderr=err, start_new_session=True)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if self.presenter.poll() is not None:
                why = (self.stage.run_dir / "presenter.err").read_text(errors="replace").strip().splitlines()[-1:] or ["it exited"]
                raise PresenterFailed(why[0][:200])
            if any(c.get("pid") == self.presenter.pid for c in director.host_json("clients") or []):
                break
            time.sleep(0.03)
        else:
            self._stop_presenter()
            raise PresenterFailed("its window did not appear on the desktop")
        # ...and the stage's picture must really be reaching it (another GPU or driver may accept the window and then
        # fail every copy): its log shows a frame within a few seconds, or the classic reel takes over
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                if any(ln.startswith("C ") for ln in plog.read_text(errors="replace").splitlines()[:400]):
                    break
            except OSError:
                pass
            if self.presenter.poll() is not None:
                break
            time.sleep(0.05)
        else:
            self._stop_presenter()
            raise PresenterFailed("no picture reached it from the stage")
        if self.presenter.poll() is not None:
            why = (self.stage.run_dir / "presenter.err").read_text(errors="replace").strip().splitlines()[-1:] or ["it exited"]
            raise PresenterFailed(why[0][:200])
        self._place_host_window(self.presenter.pid)
        self.log(f"presenter: pid {self.presenter.pid}, the stage at {self.stage.size[0]}x{self.stage.size[1]}")

    def _stop_presenter(self) -> None:
        p = getattr(self, "presenter", None)
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()

    def _place_host_window(self, pid: int) -> None:
        """Your compositor is asked for three things, as by the classic reel: the show's window on the active
        workspace, fullscreen, focused."""
        addr = ""
        for _ in range(100):
            addr = next((c.get("address", "") for c in director.host_json("clients") or [] if c.get("pid") == pid), "")
            if addr:
                break
            time.sleep(0.03)
        if not addr:
            self.log("host: the show's window never appeared")
            return
        self.host_addr = addr
        ws = (director.host_json("activeworkspace") or {}).get("id")
        sel = f"address:{addr}"
        if ws is not None:
            director.host_ctl("dispatch", f'hl.dsp.window.move({{ window = "{sel}", workspace = "{ws}", follow = true }})')
        director.host_ctl("dispatch", f'hl.dsp.window.fullscreen({{ window = "{sel}", mode = "fullscreen", action = "set" }})')
        director.host_ctl("dispatch", f'hl.dsp.focus({{ window = "{sel}" }})')
        self.log(f"host: window {addr} on workspace {ws}, fullscreen")

    def _watch_catcher(self) -> None:
        while not self.ended.is_set():
            r = self._ui_reason_of("catch.log")
            if r:
                self._end(r)
                return
            if getattr(self, "_limit", None) and time.monotonic() > self._limit:
                self._end("time-limit")
                return
            if self.stage and not self.stage.alive():
                self._end("stage-died")
                return
            p = getattr(self, "presenter", None)
            if self.mode == "presenter" and p is not None and p.poll() is not None:
                self._end("presenter-died")                  # nothing is on the desktop any more: the show is over
                return
            self.ended.wait(0.1)

    def _ui_reason_of(self, name: str) -> str:
        try:
            text = (self.stage.run_dir / name).read_text(errors="replace")
        except OSError:
            return ""
        m = director.END_RE.findall(text)
        return m[-1] if m else ""

    def _relay_end(self, ended, film) -> None:
        """Whatever ends the show (a key, focus, a signal) stops the film's clock and cues at once."""
        ended.wait()
        film.ended.set()
        self._stop_presenter()
