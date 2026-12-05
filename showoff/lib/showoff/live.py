"""The new show, live on your desktop: `bro show off` when its files are installed and motion is full.

The picture is the film's own director (showoff/film/show.py) in its live mode: clips played on the film clock, deck
stages started ahead of their cues and retired after them, the Prism wipes drawn by the mixer plugin. What this
module adds is everything that makes it safe on a session: the stage is one window on your compositor, fullscreen
and focused; every compositor under it lives in a runtime directory of the show's own (so nothing in the show can
find your session's sockets, and tools that drive the stages can check they are the show's); any key, click, scroll
or pointer move ends it, as does the window losing focus, `bro show off stop`, a signal, Bail, or a time limit; and
whatever ends it, everything exits and the run directory is all that was written.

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
# Seconds from starting a player to its first sound reaching the sink. Measured on a private PipeWire with a null
# sink (quantum 1024 at 48 kHz): 39 to 71 ms over five starts, 40 ms in a whole show. A real output adds its own
# device latency on top, which the sandbox cannot know.
AUDIO_LEAD = 0.05
PRESENTER_DELAY = 0.02                 # the presenter puts a frame on the desktop about 20 ms after the stage drew it


def assets_root() -> Path:
    v = os.environ.get("HYPRBRO_SHOWOFF_ASSETS", "")
    return Path(v) if v.startswith("/") else env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro" / "showoff"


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
        bad = assets.check(manifest_path=mp)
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
    """The presenter could not put the stage on the desktop; the show falls back to the stage's own window."""


def presenter_tools() -> tuple[Path | None, Path | None]:
    """(presenter, headless preload) when both are installed (showoff/tools: make install-tools), else (None, None).
    With them the stage renders at the panel's own pixels with no window of its own, and the presenter (a small
    client of the show's) puts its frames on the desktop 1:1, sharp on a scaled monitor. Without them the stage
    is itself a window, which a scaled monitor shows scaled up."""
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
        self.mode = "window"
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
        self.mode = "presenter" if presenter_tools()[0] else "window"
        if self.mode == "presenter":
            try:
                return self._go()
            except PresenterFailed as e:                     # soft but working: the stage as a window, as before
                self.log(f"presenter: {e}. The show plays in a window of the stage itself, which a scaled monitor "
                         "shows scaled up (softer).")
                self.mode, self.reason, self.ended = "window", "", threading.Event()
        return self._go()

    def _go(self) -> int:
        mon = director.focused_monitor()
        if self.mode == "presenter":                         # the panel's own pixels; the presenter hands them over 1:1
            w, h = int((mon or {}).get("width", 1920)), int((mon or {}).get("height", 1080))
            size = (h, w) if int((mon or {}).get("transform", 0)) % 2 == 1 else (w, h)
        else:
            size, _scale = director.stage_size(mon)
        if self.run_dir.exists():
            shutil.rmtree(self.run_dir, ignore_errors=True)
        import rig as rigmod    # noqa: E402  (the film's stage class: a nested compositor on a parent we name)
        import show as film     # noqa: E402

        root = assets_root()
        fx = os.environ.get("HYPRBRO_SHOWOFF_FX", "")
        cursors = os.environ.get("HYPRBRO_SHOWOFF_CURSORS", "")
        args = SimpleNamespace(
            out=self.run_dir, plugin=None, score=root, clips=root / "clips", lazy=True, record=False,
            bars=self.bars or os.environ.get("HYPRBRO_SHOWOFF_BARS", ""),             # tests, and `check`: a short range
            icons=Path(os.environ["HYPRBRO_SHOWOFF_ICONS"]) if os.environ.get("HYPRBRO_SHOWOFF_ICONS", "").startswith("/") else None,
            cursors=Path(cursors) if cursors.startswith("/") else None,
            fx=Path(fx) if fx.startswith("/") else None, toast_speed=0.4, both_live=False, no_bar=False,
            shoot_clips=False, fixclock=None, no="")
        outer_self = self
        mode = self.mode
        shim = presenter_tools()[1]

        class Film(film.Show):
            def say(self, msg: str) -> None:
                outer_self.log(msg)

            def make_rig(self):
                return LiveRig(self.out, rigmod.FilmStage)

            def make_outer(self):
                if mode == "presenter":                      # no window of its own: headless, at the panel's pixels
                    st = self.rig.stage("outer", session=True, shim=str(shim), size=size, scale=1.0, log=self.say,
                                        extra={"HYPRBRO_SHOWOFF_STAGE": "1"})
                else:
                    st = self.rig.stage("outer", host=outer_self.host_socket, size=size, scale=1.0, log=self.say,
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

            def outer_output(self) -> str:
                return stagemod.OUTPUT if mode == "presenter" else "WAYLAND-1"

            def summary(self, d: dict) -> None:
                outer_self.log("summary: " + json.dumps(d))

            def on_stage(self) -> None:
                outer_self._on_stage(self)

            def on_clock(self) -> None:
                outer_self._on_clock(self)

            def on_finish(self) -> None:
                if not outer_self.reason:
                    outer_self._end("done")

        self.film = Film(args)
        self.film.deck_scale = round(size[0] / 1280 * 120) / 120    # decks are laid out 1280 wide, whatever the monitor
        self.film.deck_size = size
        # Two of the film's liberties stay in the live show, because clips of these same desks (the unlock, the
        # roulette, Business) are cut against the live ones and were shot with them: the 72 px cursor and the bar's
        # clock reading SAT 4:20 PM. Everything else on the live desks is the product's own.
        self.audio = None
        self.presenter = None
        old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        for s in old:
            signal.signal(s, self._on_signal)
        t_start = time.monotonic()
        threading.Thread(target=self._relay_end, args=(self.ended, self.film), daemon=True).start()
        try:
            self.film.run()
            self.result = {"reason": self.reason or "done", "elapsed": round(time.monotonic() - t_start, 2), "mode": mode,
                           "late": self.film.late, "peak_resident_mb": self.film.peak_mb, "motion": "full"}
        finally:
            self._stop_audio()
            self._stop_presenter()
            self._teardown()
            for s, h in old.items():
                signal.signal(s, h)
        r = self.result.get("reason", "")
        if self.bars and r == "done":
            self.say("That was the cold open" + (", shown at the panel's own pixels." if mode == "presenter"
                                                 else ", in a window of the stage (the presenter did not start: see the log)."))
        elif r == "done":
            self.say("That's BrOS. (bro show me around for the guided tour)")
        elif r.startswith("interrupt") or r in ("signal", "focus", "stop"):
            self.say("Show's over.")
        else:
            self.say(f"The show ended early ({r}). Log: {self.run_dir}/show.log")
        return 0 if (r == "done" or r.startswith("interrupt") or r in ("signal", "focus", "stop")) else 1

    # ------------------------------------------------------------------ hooks from the film's director
    def _on_stage(self, film) -> None:
        self.stage = film.outer
        env.run_file().write_text(json.dumps({"pid": os.getpid(), "stage_pid": self.stage.proc.pid, "show": "new",
                                              "started": time.time(), "total": film.shots["bars"] * 2.0}))
        if self.mode == "presenter":
            self._start_presenter(film)
        else:
            self._place_host_window(self.stage.proc.pid)
            self.catcher = self.stage.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "catcher.qml")], log_name="catch.log",
                                            extra_env={"QT_LOGGING_RULES": "qml.debug=true"})
        total = (film.shots["bars"] * 2.0) if not self.bars else 8.0
        self.say("bro show off: " + (f"{total // 60:.0f} min {total % 60:.0f} s" if not self.bars else "the cold open, 8 s")
                 + ". Any key ends it.")
        # What ends the show from here, tried on a test host (2026-12-03): a key (0.4 s, in the suite), a pointer move
        # (0.3 s), a click with the pointer resting on the window (0.2 s). In the window mode a scroll is the catcher's
        # onWheel and is not yet tried; with the presenter all four arrive at its own surface.
        threading.Thread(target=self._watch_host, daemon=True).start()
        threading.Thread(target=self._watch_catcher, daemon=True).start()
        over = os.environ.get("HYPRBRO_SHOWOFF_LIMIT", "")              # tests: a short time limit, seconds
        self._limit = time.monotonic() + (float(over) if over.replace(".", "", 1).isdigit() else film.shots["bars"] * 2.0 + 40.0)

    def _start_presenter(self, film) -> None:
        """The stage's picture on your desktop: one fullscreen surface, made by the show's presenter. It is given the
        stage's socket and your session's socket as explicit paths (it reads neither from the environment)."""
        exe = presenter_tools()[0]
        stage_socket = str(Path(self.stage.runtime) / self.stage.wl)
        out = open(self.stage.run_dir / "catch.log", "w")       # its "SHOWOFF-END interrupt:..." lines land here
        err = open(self.stage.run_dir / "presenter.err", "w")
        mon = (director.focused_monitor() or {}).get("name", "")
        plog = self.stage.run_dir / "presenter.log"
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
        # fail every copy): its log shows a frame within a few seconds, or the show falls back to the stage's own window
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                if any(ln.startswith("Y ") for ln in plog.read_text(errors="replace").splitlines()[:400]):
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
        self.log(f"presenter: pid {self.presenter.pid}, the stage at {self.film.deck_size[0]}x{self.film.deck_size[1]}")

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

    def _on_clock(self, film) -> None:
        import sheet as sheetmod                             # (film/ is on sys.path by now)
        score = assets_root() / (sheetmod.score_name(film.shots) + ".opus")   # one score per length of the show
        if os.environ.get("HYPRBRO_SHOWOFF_QUIET") == "1" or not score.is_file():
            self.log("sound: off" if score.is_file() else "sound: no score file")
            return
        player = next((p for p in ("pw-play", "paplay") if shutil.which(p)), None)
        if not player:
            self.log("sound: no player (pw-play, paplay)")
            return

        takes = voice_takes()
        cues = [c for c in film.shots.get("voice", []) if c.get("take", "dry") in takes] if takes else []
        self.voices: list = []
        self.log(f"voice: {len(cues)} cues, takes {sorted(takes)}" if takes else "voice: no take recorded (nothing plays in its place)")

        def speak() -> None:                                 # the word, as recorded, at the beat sheet's voice cues
            for c in sorted(cues, key=lambda c: (c["bar"], c.get("beat", 1))):
                at = film.t0 + (c["bar"] - 1) * 2.0 + (c.get("beat", 1) - 1) * 0.5
                if at < time.time():
                    continue
                if self.ended.wait(max(0.0, at - AUDIO_LEAD - time.time())):
                    return
                g = min(max(float(c.get("gain", 0.7)), 0.0), 1.0)
                vol = ["--volume", f"{g:.3f}"] if player == "pw-play" else [f"--volume={int(g * 65536)}"]
                try:
                    self.voices.append(subprocess.Popen([player, *vol, str(takes[c.get("take", "dry")])], stdin=subprocess.DEVNULL,
                                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True))
                except OSError:
                    return
        if cues:
            threading.Thread(target=speak, daemon=True).start()

        def go() -> None:
            lead = AUDIO_LEAD - (PRESENTER_DELAY if self.mode == "presenter" else 0.0)
            if self.ended.wait(max(0.0, film.t0 - lead - time.time())):
                return
            try:                                             # your session's own audio: the one thing off the stage
                self.audio = subprocess.Popen([player, str(score)], stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.log(f"sound: {player} started {time.time() - film.t0:+.3f} s from film time 0")
            except OSError as e:
                self.log(f"sound: {e}")
        threading.Thread(target=go, daemon=True).start()

    def _stop_audio(self) -> None:
        for v in getattr(self, "voices", []):
            if v.poll() is None:
                v.terminate()
        a = getattr(self, "audio", None)
        if a and a.poll() is None:
            a.terminate()
            try:
                a.wait(timeout=2)
            except subprocess.TimeoutExpired:
                a.kill()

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
        self._stop_audio()
