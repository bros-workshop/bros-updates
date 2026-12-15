"""Scenarios: what is measured. Each one has a baseline (A) and an effect (B) state of the same scene,
so the A/B difference is the cost of the effect alone.

Kinds:
  null        A/A (both baseline): calibrates the session's noise floor
  absolute    one state, measured as is (idle desktop)
  continuous  the effect runs all the time while on (rotating border, plasma)
  event       the effect happens on events; lift (or the hook) drives the events in BOTH phases with the
              same period, the effect is toggled. Reported as W while looping and J per event.

Sources: built-ins (Hyprland options + lift-helper windows + tools that exist today) and components'
`hooks/lift` (contract in lift/README.md). A hook scenario with the same id replaces the built-in.
"""
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import env as E
from .target import stop_proc, tied_command

# Deck keys (LongBoard window.*) -> Hyprland options. The same mapping Send uses.
DECK_KEYS = {
    "blur": "decoration.blur.enabled", "blur_passes": "decoration.blur.passes", "blur_size": "decoration.blur.size",
    "glow": "decoration.glow.enabled", "glow_range": "decoration.glow.range",
    "shadow": "decoration.shadow.enabled", "shadow_range": "decoration.shadow.range",
    "motion_blur": "decoration.motion_blur.enabled", "wobble": "decoration.wobble.enabled",
    "opacity_active": "decoration.active_opacity", "opacity_inactive": "decoration.inactive_opacity",
    "border_period": "plugin.pacer.border_period", "border_fps": "plugin.pacer.border_fps",
}
# Send's chill policy (send/README.md): a level only ever lowers cost.
CHILL = {"decoration.blur.passes": ("min", 2), "decoration.blur.size": ("min", 4),
         "decoration.glow.range": ("min", 8), "decoration.shadow.range": ("min", 4),
         "decoration.motion_blur.enabled": ("set", False), "plugin.pacer.border_fps": ("half", 2)}
PLAIN = {"decoration.glow.enabled": False, "decoration.blur.enabled": False, "decoration.shadow.enabled": False,
         "decoration.active_opacity": 1.0, "decoration.inactive_opacity": 1.0, "plugin.pacer.border_period": 0.0}


def at_level(values: dict, level: str) -> dict:
    if level != "chill":
        return dict(values)
    out = dict(values)
    for k, (op, v) in CHILL.items():
        if k not in out:
            continue
        if op == "min":
            out[k] = min(out[k], v)
        elif op == "set":
            out[k] = v
        elif op == "half":
            out[k] = max(v, int(out[k]) // 2)
    return out


class Ctx:
    """What a scenario gets: the target, the helper binary, the deck values, a log, a scratch dir."""

    def __init__(self, target, helper=None, deck=None, log=print, state_dir=None, level="full-send", dev=False):
        self.t = target
        self.helper = helper
        self.deck = deck or {}
        self.log = log
        self.state_dir = Path(state_dir) if state_dir else E.cache_dir() / "scn"
        self.level = level
        self.dev = dev
        self.scene_windows = {}   # class -> Popen
        self._deck_values = None

    # values the effect side uses: the deck's look, read once from the target before anything changes
    def deck_values(self) -> dict:
        if self._deck_values is None:
            vals = {}
            w = (self.deck or {}).get("window") or {}
            for dk, hk in DECK_KEYS.items():
                cur, ok = self.t.getoption(hk)
                if not ok:
                    continue
                saved = getattr(self.t, "saved", {})
                if hk in saved:      # lift changed it already: the original is the look
                    cur = saved[hk]
                vals[hk] = w.get(dk, cur) if dk in w else cur
            if vals.get("plugin.pacer.border_period") in (None, 0, 0.0):
                vals["plugin.pacer.border_period"] = float(w.get("border_period") or 8.0)
            self._deck_values = vals
        return self._deck_values

    # -------------------------------------------------------------------------------------- scene windows
    def window(self, cls: str, fps: float = 0, wait=True):
        p = self.scene_windows.get(cls)
        if p and p.poll() is None:
            return p
        if not self.helper:
            raise Unavailable("lift-helper not built (make -C lift)")
        p = self.t.spawn([self.helper, "load", "--fps", str(fps), "--app-id", cls, "--title", cls])
        self.scene_windows[cls] = p
        if wait and not self.t.wait_client(cls, timeout=5):
            raise Unavailable(f"the {cls} window never appeared")
        return p

    def close_window(self, cls: str):
        p = self.scene_windows.pop(cls, None)
        if p is None:
            return
        self.t.dispatch(f'hl.dsp.window.close({{ window = "class:^({cls})$" }})')
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            stop_proc(p)
        self.t.wait_client(cls, timeout=3, gone=True)

    def pacer_wake(self) -> bool:
        """pacer's idle pause ends only on input. Nested: a virtual pointer poke inside the nested
        instance (never the real pointer). Live: lift never injects input -> False."""
        if self.t.pacer_paused() is not True:
            return True
        if self.t.kind != "nested" or not self.helper:
            return False
        subprocess.run([self.helper, "poke", "--count", "1"], env=self.t.client_env(), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
        time.sleep(0.3)
        return self.t.pacer_paused() is not True

    def scene(self, want: dict):
        """want: {class: fps}. Opens what's missing, closes the rest, focuses the first (its border is active)."""
        for cls in list(self.scene_windows):
            if cls not in want:
                self.close_window(cls)
        for cls, fps in want.items():
            self.window(cls, fps)
        if want:
            first = next(iter(want))
            self.t.dispatch(f'hl.dsp.focus({{ window = "class:^({first})$" }})')

    def clear(self):
        for cls in list(self.scene_windows):
            self.close_window(cls)


class Unavailable(Exception):
    pass


class Scenario:
    id = ""
    title = ""
    component = "hypr"
    kind = "continuous"
    period_s = None
    source = "builtin"
    nested_ok = True
    live_ok = True
    level_aware = False

    def describe(self) -> dict:
        return {"id": self.id, "title": self.title, "component": self.component, "kind": self.kind,
                "period_s": self.period_s, "source": self.source, "nested": self.nested_ok, "live": self.live_ok}

    def check(self, ctx: Ctx):
        """Raise Unavailable(why) when this scenario can't run on this target."""

    def prepare(self, ctx: Ctx):
        pass

    def apply(self, ctx: Ctx, phase: str):
        """phase 'A' (baseline) or 'B' (effect)."""

    def cleanup(self, ctx: Ctx):
        pass

    def events(self) -> int:
        """Events performed since the last call (event scenarios)."""
        return 0

    def readback(self, ctx, phase):
        return None

    def result_extra(self) -> dict:
        """Anything worth keeping with the result (e.g. the settings read back in each phase)."""
        return {}


# ------------------------------------------------------------------------------------------- built-ins
def freeze_border(ctx):
    if ctx.t.has_option("plugin.pacer.border_period"):
        ctx.t.set({"plugin.pacer.border_period": 0.0})


class Null(Scenario):
    """A/A with the border still: the same quiet baseline most scenarios' A side has, so the floor fits."""
    id, title, kind = "null", "noise floor (A/A)", "null"
    still = True

    def prepare(self, ctx):
        try:
            ctx.scene({"lift-static": 0})
        except Unavailable as e:  # the floor matters more than the scene: measure what's on screen
            ctx.log(f"lift: {self.id}: {e}; measuring the screen as it is")
        if self.still:
            freeze_border(ctx)


class Idle(Null):
    """The desktop as configured (border rotating unless the deck says otherwise), hands off."""
    id, title, kind = "idle", "idle desktop (absolute)", "absolute"
    still = False


class OptionToggle(Scenario):
    """B = the deck's values of `keys`, A = `off`. `scene` = windows to keep open in both phases."""
    keys = ()
    off = {}
    scene_spec = {"lift-static": 0}
    level_aware = True
    extra_b = {}
    still_border = True   # the rotating border is measured on its own; elsewhere it only adds noise

    def check(self, ctx):
        missing = [k for k in self.keys if not ctx.t.has_option(k)]
        if missing:
            raise Unavailable(f"option(s) {', '.join(missing)} not known to this Hyprland (plugin not loaded?)")

    def b_values(self, ctx):
        dv = at_level(ctx.deck_values(), ctx.level)
        vals = {k: dv[k] for k in self.keys if k in dv}
        vals.update({k: v for k, v in self.extra_b.items()})
        return vals

    def prepare(self, ctx):
        ctx.scene(self.scene_spec)
        if self.still_border:
            freeze_border(ctx)

    def apply(self, ctx, phase):
        vals = self.off if phase == "A" else self.b_values(ctx)
        ok, out = ctx.t.set(vals)
        if not ok:
            raise Unavailable(f"couldn't apply {vals}: {out}")
        self.verify(ctx, phase, vals)

    def verify(self, ctx, phase, vals):
        """Read every setting back: a mis-applied option must not pass for "no difference"."""
        got, bad = {}, []
        for k, want in vals.items():
            v, ok = ctx.t.getoption(k)
            got[k] = v
            if not ok or v is None:
                continue
            if isinstance(want, bool) or isinstance(v, bool):
                same = bool(v) == bool(want)
            elif isinstance(want, (int, float)) and isinstance(v, (int, float)):
                same = abs(float(v) - float(want)) < 1e-3
            else:
                same = str(v) == str(want)
            if not same:
                bad.append(f"{k}={v!r} (wanted {want!r})")
        if not hasattr(self, "applied"):
            self.applied = {}
        self.applied[phase] = got
        if bad:
            raise Unavailable("settings didn't take: " + ", ".join(bad))

    def result_extra(self):
        return {"applied": getattr(self, "applied", {})}


class Border(OptionToggle):
    id, title, component = "border", "rainbow border rotating (pacer)", "pacer"
    keys = ("plugin.pacer.border_period", "plugin.pacer.border_fps")
    off = {"plugin.pacer.border_period": 0.0}
    still_border = False

    def prepare(self, ctx):
        super().prepare(ctx)
        # pacer stops rotating after 60 s without input (a hands-off benchmark is exactly that) and only
        # input resumes it; run_setup() turned the pause off at the start of the run. If it paused anyway
        # (an unattended run starts idle), wake it in nested runs; live, lift never fakes input.
        if ctx.t.has_option("plugin.pacer.idle_pause_seconds"):
            ctx.t.set({"plugin.pacer.idle_pause_seconds": 0})
        if not ctx.pacer_wake():
            raise Unavailable("pacer has idle-paused the border and only input resumes it (lift doesn't fake input "
                              "on a live session; pacer request in lift/REQUESTS.md) — run `bro lift border` attended")


class Border30(Border):
    id, title = "border-30fps", "rainbow border at 30 fps (beast option)"
    level_aware = False

    def b_values(self, ctx):
        v = super().b_values(ctx)
        v["plugin.pacer.border_fps"] = 30
        return v


class Glow(OptionToggle):
    id, title = "glow", "glow while a window animates (30 fps)"
    keys = ("decoration.glow.enabled", "decoration.glow.range")
    off = {"decoration.glow.enabled": False}
    scene_spec = {"lift-load": 30}


class Shadow(OptionToggle):
    id, title = "shadow", "shadow while a window animates (30 fps)"
    keys = ("decoration.shadow.enabled", "decoration.shadow.range")
    off = {"decoration.shadow.enabled": False}
    scene_spec = {"lift-load": 30}


class Blur(OptionToggle):
    id, title = "blur", "glass blur over an animating window (30 fps)"
    keys = ("decoration.blur.enabled", "decoration.blur.passes", "decoration.blur.size")
    off = {"decoration.blur.enabled": False}
    scene_spec = {"lift-load": 30, "lift-glass": 0}


class Look(OptionToggle):
    id, title = "look", "the whole glass look (blur+glow+shadow+opacity) while a window animates"
    keys = ("decoration.blur.enabled", "decoration.blur.passes", "decoration.blur.size", "decoration.glow.enabled",
            "decoration.glow.range", "decoration.shadow.enabled", "decoration.shadow.range",
            "decoration.active_opacity", "decoration.inactive_opacity")
    off = {k: v for k, v in PLAIN.items() if not k.startswith("plugin.")}
    scene_spec = {"lift-load": 30, "lift-glass": 0}


class IdleCandy(OptionToggle):
    """Hands-off desktop: the deck's whole look (rotating border included, pacer's idle pause as
    configured) vs a plain look. The charter promises ~0 W here."""
    id, title = "idle-candy", "HyprBro look vs plain, nobody touching anything"
    keys = Look.keys + ("plugin.pacer.border_period",)
    off = dict(PLAIN)
    still_border = False

    def prepare(self, ctx):
        super().prepare(ctx)
        # the configured idle pause (run_setup turned it off): this scenario is "nobody's here"
        k = "plugin.pacer.idle_pause_seconds"
        if k in ctx.t.saved:
            ctx.t.set({k: ctx.t.saved[k]})

    def check(self, ctx):
        missing = [k for k in self.keys if not k.startswith("plugin.") and not ctx.t.has_option(k)]
        if missing:
            raise Unavailable(f"option(s) {', '.join(missing)} not known to this Hyprland")

    def b_values(self, ctx):
        v = super().b_values(ctx)
        if not ctx.t.has_option("plugin.pacer.border_period"):
            v.pop("plugin.pacer.border_period", None)
        return v

    def apply(self, ctx, phase):
        vals = self.off if phase == "A" else self.b_values(ctx)
        if not ctx.t.has_option("plugin.pacer.border_period"):
            vals = {k: v for k, v in vals.items() if not k.startswith("plugin.")}
        ok, out = ctx.t.set(vals)
        if not ok:
            raise Unavailable(f"couldn't apply {vals}: {out}")
        self.verify(ctx, phase, vals)


class Plasma(Scenario):
    """cursor-fluid's own synthetic cursor path (`--bench`): the real pointer never moves."""
    id, title, component = "plasma", "plasma following a synthetic cursor path (fluid)", "fluid"
    pattern = "sweep"

    def __init__(self):
        self.proc = None
        self.bin = None

    def check(self, ctx):
        cands = [os.environ.get("LIFT_CURSOR_FLUID"), str(E.lib_dir() / "fluid/cursor-fluid"),
                 str(E.repo_root() / "fluid/cursor-fluid"), shutil.which("cursor-fluid")]
        self.bin = next((c for c in cands if c and os.access(c, os.X_OK)), None)
        if not self.bin:
            raise Unavailable("no cursor-fluid binary (make -C fluid)")

    UNIT = "cursor-fluid.service"

    @classmethod
    def _service_active(cls):
        try:
            return subprocess.run(["systemctl", "--user", "is-active", "--quiet", cls.UNIT], timeout=3).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def prepare(self, ctx):
        # live: your plasma service would draw a second plasma (and follow your real pointer): it is paused
        # for this scenario (recorded for `bro lift restore`) and started again in cleanup
        self.paused = False
        if ctx.t.kind == "live" and getattr(ctx.t, "manage_services", True) and self._service_active():
            ctx.t.note_service(self.UNIT)
            subprocess.run(["systemctl", "--user", "stop", self.UNIT], timeout=10)
            self.paused = True
        ctx.scene({"lift-glass": 0})

    def apply(self, ctx, phase):
        self._stop(ctx)
        if phase == "B":
            mon = ctx.t.monitor or ""
            # long enough for any window; stopped explicitly at the phase change
            self.proc = ctx.t.spawn([self.bin, "--bench", "600", mon, self.pattern])

    def _stop(self, ctx):
        if self.proc is not None:
            stop_proc(self.proc)
            if self.proc in ctx.t.children:
                ctx.t.children.remove(self.proc)
            self.proc = None

    def cleanup(self, ctx):
        self._stop(ctx)
        if getattr(self, "paused", False):
            subprocess.run(["systemctl", "--user", "start", self.UNIT], timeout=10)
            ctx.t.forget_service(self.UNIT)
            self.paused = False


class EventLoop(Scenario):
    """Drives events every `period_s` in a thread, in both phases; subclasses toggle the effect."""
    kind = "event"
    period_s = 2.0

    def __init__(self):
        self._thr = None
        self._stop = threading.Event()
        self._count = 0
        self._lock = threading.Lock()

    def event(self, ctx):
        raise NotImplementedError

    def _run(self, ctx):
        nxt = time.monotonic()
        while not self._stop.is_set():
            try:
                self.event(ctx)
                with self._lock:
                    self._count += 1
            except Exception as e:  # keep the loop alive; the window is flagged by the runner
                ctx.log(f"lift: {self.id}: event failed: {e}")
            nxt += self.period_s
            self._stop.wait(max(0.0, nxt - time.monotonic()))

    def start_loop(self, ctx):
        if self._thr and self._thr.is_alive():
            return
        self._stop.clear()
        self._thr = threading.Thread(target=self._run, args=(ctx,), daemon=True)
        self._thr.start()

    def stop_loop(self):
        self._stop.set()
        if self._thr:
            self._thr.join(timeout=10)
        self._thr = None

    def events(self):
        with self._lock:
            n, self._count = self._count, 0
        return n

    def cleanup(self, ctx):
        self.stop_loop()


class WindowFx(EventLoop):
    """Open + close a window every period. A: no window events at all, B: the loop.
    Measures what Hyprland's open/close animations (+ Drip, when loaded) cost per window."""
    id, title = "window-fx", "window open/close loop (animations, Drip if loaded)"
    half = 0.9

    def prepare(self, ctx):
        self.enable_workload(ctx)
        ctx.scene({"lift-static": 0})

    def enable_workload(self, ctx):
        keys = ("animations.enabled", "plugin.drip.enabled")
        values = {k: ctx.t.saved[k] for k in keys if k in ctx.t.baseline and k in ctx.t.saved}
        if values:
            ok, detail = ctx.t.set(values)
            if not ok:
                raise Unavailable(detail)

    def event(self, ctx):
        ctx.window("lift-fx", 0, wait=True)
        time.sleep(self.half)
        ctx.close_window("lift-fx")

    def apply(self, ctx, phase):
        if phase == "A":
            self.stop_loop()
            ctx.close_window("lift-fx")
        else:
            self.start_loop(ctx)


class PluginEvents(WindowFx):
    """Same loop in both phases; the plugin's enabled switch is the A/B."""
    plugin_key = ""

    def check(self, ctx):
        if not ctx.t.has_option(self.plugin_key):
            raise Unavailable(f"{self.plugin_key.split('.')[1]} plugin not loaded on this target")

    def apply(self, ctx, phase):
        ok, out = ctx.t.set({self.plugin_key: phase == "B"})
        if not ok:
            raise Unavailable(out)
        self.start_loop(ctx)


class Drip(PluginEvents):
    id, title, component = "drip", "Drip open/close effects vs stock animations", "drip"
    plugin_key = "plugin.drip.enabled"
    period_s = 3.0    # the burn takes 1.8 s
    half = 1.0


class WorkspaceFx(EventLoop):
    """Switch between two workspaces with a window each, every period."""
    id, title = "workspace-fx", "workspace switch loop (stock slide, Kickflip if loaded)"
    _ws = 0

    def focus(self, ctx, index):
        spaces = ("name:lift", "name:lift-motion") if ctx.t.kind == "live" else ("1", "2")
        ctx.t.dispatch(f'hl.dsp.focus({{ workspace = "{spaces[index]}", on_current_monitor = true }})')

    def prepare(self, ctx):
        keys = ("animations.enabled", "plugin.kickflip.enabled")
        values = {k: ctx.t.saved[k] for k in keys if k in ctx.t.baseline and k in ctx.t.saved}
        if values:
            ok, detail = ctx.t.set(values)
            if not ok:
                raise Unavailable(detail)
        ctx.scene({"lift-static": 0})
        self.focus(ctx, 1)
        ctx.window("lift-static2", 0)
        self.focus(ctx, 0)
        self._ws = 0

    def event(self, ctx):
        self._ws = 1 - self._ws
        self.focus(ctx, self._ws)

    def apply(self, ctx, phase):
        if phase == "A":
            self.stop_loop()
        else:
            self.start_loop(ctx)

    def cleanup(self, ctx):
        super().cleanup(ctx)
        self.focus(ctx, 0)
        ctx.close_window("lift-static2")


class Kickflip(WorkspaceFx):
    id, title, component = "kickflip", "Kickflip cube vs stock workspace slide", "kickflip"
    plugin_key = "plugin.kickflip.enabled"
    period_s = 2.5

    def check(self, ctx):
        if not ctx.t.has_option(self.plugin_key):
            raise Unavailable("kickflip plugin not loaded on this target")

    def apply(self, ctx, phase):
        ok, out = ctx.t.set({self.plugin_key: phase == "B"})
        if not ok:
            raise Unavailable(out)
        self.start_loop(ctx)


class Cursor(Scenario):
    """Animated cursor vs its still variant (Fit's HyprBro-Rainbow / -Still). Nested only for now: the
    live cursor theme belongs to Fit (request in REQUESTS.md)."""
    id, title, component = "cursor", "animated rainbow cursor vs still (Fit)", "fit"
    live_ok = False
    themes = (("HyprBro-Rainbow", "HyprBro-Rainbow-Still"), ("Yolo-Rainbow", "Adwaita"))

    def __init__(self):
        self.pair = None

    def check(self, ctx):
        if ctx.t.kind == "live":
            raise Unavailable("live cursor switching belongs to Fit (requested hooks/lift)")
        paths = [Path(p) for p in (ctx.t.client_env().get("XCURSOR_PATH") or "").split(":") if p]
        paths += [E.real_home() / ".local/share/icons", E.home() / ".local/share/icons", Path("/usr/share/icons")]
        for anim, still in self.themes:
            if any((p / anim / "cursors").is_dir() for p in paths) and any((p / still / "cursors").is_dir() for p in paths):
                self.pair = (anim, still)
                return
        raise Unavailable("no animated cursor theme with a still twin installed")

    def prepare(self, ctx):
        ctx.scene({"lift-static": 0})
        freeze_border(ctx)

    def apply(self, ctx, phase):
        theme = self.pair[1] if phase == "A" else self.pair[0]
        ctx.t.hyprctl("setcursor", theme, "48")

    def cleanup(self, ctx):
        if self.pair:
            ctx.t.hyprctl("setcursor", os.environ.get("LIFT_CURSOR_THEME", "Adwaita"), "24")


BUILTINS = [Null, Idle, IdleCandy, Border, Border30, Glow, Shadow, Blur, Look, Plasma, WindowFx, Drip, WorkspaceFx, Kickflip, Cursor]
QUICK = ["null", "border", "look", "plasma", "window-fx"]   # idle comes from the A/A windows
# idle-candy last: it re-enables pacer's idle pause, which (once engaged) only input ends
FULL = ["null", "idle", "border", "border-30fps", "glow", "shadow", "blur", "look", "plasma", "window-fx", "drip",
        "workspace-fx", "kickflip", "cursor", "idle-candy"]


def run_setup(ctx, ids):
    """Before the first scenario: turn pacer's idle pause off for the whole run (restored at the end), so
    effects are measured as while you work (border rotating when asked, animated cursor animating) and
    the order of scenarios doesn't decide what's paused. idle-candy puts the configured pause back."""
    k = "plugin.pacer.idle_pause_seconds"
    if ctx.t.has_option(k):
        ctx.t.set({k: 0})
        ctx.t.baseline[k] = 0
        if any(s.startswith("border") for s in ids):
            ctx.pacer_wake()


def order(ids):
    """null first (the floor), idle-candy last (see FULL), the rest as given."""
    return sorted(ids, key=lambda s: 0 if s == "null" else (2 if s.startswith("idle-candy") else 1))


# ------------------------------------------------------------------------------------------- hooks
class HookScenario(Scenario):
    """A scenario a component publishes through `hooks/lift` (contract: lift/README.md)."""
    source = "hook"

    def __init__(self, comp_dir: Path, spec: dict):
        self.dir = Path(comp_dir)
        self.hook = self.dir / "hooks/lift"
        self.component = self.dir.name
        self.id = str(spec["id"])
        self.title = spec.get("title", self.id)
        self.kind = spec.get("kind", "continuous")
        self.period_s = spec.get("period_s")
        self.nested_ok = bool(spec.get("nested", True))
        self.live_ok = bool(spec.get("live", True))
        self.spec = spec
        self.managed = bool(spec.get("managed_driver"))
        self.proc = self.bar = None
        self.prepared = False
        self._seen = None
        self._ctx = None
        self.source = f"hook:{self.component}"

    def _env(self, ctx, phase=None):
        e = dict(os.environ)
        e.update(ctx.t.client_env())
        sd = ctx.state_dir / self.component
        sd.mkdir(parents=True, exist_ok=True)
        e.update({"LIFT_TARGET": ctx.t.kind, "LIFT_MONITOR": ctx.t.monitor or "", "LIFT_STATE_DIR": str(sd),
                  "LIFT_LEVEL": ctx.level, "LIFT_HELPER": ctx.helper or "", "HYPRBRO_COMPONENT": self.component,
                  "HYPRBRO_COMPONENT_DIR": str(self.dir)})
        e["LIFT_MANAGE_SERVICES"] = str(int(ctx.t.kind == "live" and getattr(ctx.t, "manage_services", True)))
        if phase:
            e["LIFT_PHASE"] = phase
        return e

    def _call(self, ctx, *args, phase=None, timeout=10):
        command = [str(self.hook), *args]
        if ctx.t.kind == "live":
            command = tied_command(command, death_signal="KILL")
        try:
            r = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                               env=self._env(ctx, phase))
        except subprocess.TimeoutExpired:
            raise Unavailable(f"hooks/lift {' '.join(args)} timed out")
        except OSError as e:
            raise Unavailable(f"hooks/lift: {e}")
        if r.returncode == 3:
            raise Unavailable((r.stdout.strip() or r.stderr.strip() or "not available here").splitlines()[-1])
        if r.returncode != 0:
            raise Unavailable(f"hooks/lift {' '.join(args)} failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:200]}")
        return r.stdout

    def check(self, ctx):
        if ctx.t.kind == "live" and not self.live_ok:
            raise Unavailable("nested-only scenario")
        if ctx.t.kind == "nested" and not self.nested_ok:
            raise Unavailable("live-only scenario")
        if "check" in self.spec.get("verbs", []):
            self._call(ctx, "check", self.id)

    def _events_file(self, ctx):
        return ctx.state_dir / self.component / f"{self.id}.events"

    def prepare(self, ctx):
        self._ctx = ctx
        self._seen = self._count_lines()
        self.estimated = False
        if not self.managed:
            return
        self.prepared = True
        ctx.t.note_hook(self.component)
        ctx.scene({})
        freeze_border(ctx)
        self._call(ctx, "prepare", self.id)
        if self.spec.get("scene") == "glass":
            self._glass(ctx)

    def _glass(self, ctx):
        options = {"decoration.blur.enabled": True, "decoration.blur.new_optimizations": True,
                   "decoration.blur.xray": False}
        ok, out = ctx.t.set(options)
        if not ok or any(ctx.t.getoption(k)[0] != v for k, v in options.items()):
            raise Unavailable(f"cached blur did not enable ({out})")
        monitor = next((m for m in ctx.t.monitors() if m["name"] == ctx.t.monitor), None)
        if monitor is None:
            raise Unavailable("target output went away")
        ctx.scene({"lift-mouse-tile": 0})
        tile = next((c for c in ctx.t.clients() if c["class"] == "lift-mouse-tile"), None)
        if not tile or tile["monitor"] != monitor["id"] or tile["floating"]:
            raise Unavailable("glass tile did not map tiled on the target output")
        props = {"opacity": 0.68, "opacity_override": True, "no_blur": False, "opaque": False}
        for prop, want in props.items():
            value = ctx.t.hyprctl("getprop", f'address:{tile["address"]}', prop, js=True)
            if not isinstance(value, dict) or value.get(prop) != want:
                raise Unavailable(f"glass tile did not apply {prop}")
        # The sweep dips to 80% of the output height. Put the test bar across that turn.
        height = monitor["width"] if monitor.get("transform", 0) % 2 else monitor["height"]
        margin = round(height / monitor["scale"] * 0.2) - 18
        self.bar = ctx.t.spawn([ctx.helper, "glass-bar", "--monitor", ctx.t.monitor, "--margin", str(max(0, margin))])

    def _count_lines(self):
        try:
            with open(self._events_file(self._ctx), "rb") as f:
                return sum(1 for _ in f)
        except (OSError, AttributeError):
            return None

    def apply(self, ctx, phase):
        phase = "baseline" if phase == "A" else "effect"
        if not self.managed:
            self._call(ctx, "stop", self.id)
            self._call(ctx, "start", self.id, phase, phase=phase)
            return
        self._stop_driver(ctx, "proc")
        spec = json.loads(self._call(ctx, "start", self.id, phase, phase=phase))
        self.driver_started = time.monotonic()
        with (ctx.state_dir / self.component / "driver.log").open("w") as logfile:
            self.proc = ctx.t.spawn(spec["argv"], spec["env"], stdout=logfile,
                                    stderr=subprocess.STDOUT, tied=True)

    def readback(self, ctx, phase):
        if not self.managed:
            return None
        self.check_driver()
        phase = "baseline" if phase == "A" else "effect"
        return json.loads(self._call(ctx, "verify", self.id, phase, phase=phase))

    def check_driver(self):
        if self.managed and (self.proc is None or self.proc.poll() is not None):
            path = self._ctx.state_dir / self.component / "driver.log"
            tail = path.read_text().strip().splitlines() if path.exists() else []
            raise Unavailable(f"mouse effect daemon exited: {tail[-1] if tail else 'no diagnostic'}")
        if self.bar is not None and self.bar.poll() is not None:
            raise Unavailable("glass bar exited during the benchmark")
        if self.managed and "max_window_s" in self.spec and time.monotonic() - self.driver_started >= 12:
            raise Unavailable("parked window ran into the next tap")

    def _stop_driver(self, ctx, attr):
        p = getattr(self, attr)
        if p is not None:
            stop_proc(p)
            ctx.t.children.remove(p)
            setattr(self, attr, None)

    def cleanup(self, ctx):
        if self.managed:
            if not self.prepared:
                return
            self._stop_driver(ctx, "proc")
            self._stop_driver(ctx, "bar")
            if self.spec.get("scene") == "glass":
                ctx.close_window("lift-mouse-tile")
            self._call(ctx, "stop", self.id)
            ctx.t.forget_hook(self.component)
            self.prepared = False
            return
        try:
            self._call(ctx, "stop", self.id)
        except Unavailable as e:
            ctx.log(f"lift: {self.component}: {e}")

    def events(self):
        """Lines the driver appended to $LIFT_STATE_DIR/<id>.events since the last call."""
        n = self._count_lines()
        if n is None:
            return 0
        d = n - (self._seen or 0)
        self._seen = n
        return max(0, d)


def hook_scenarios(log=print) -> tuple[list, list]:
    """(scenarios, problems) from every component's hooks/lift list."""
    res, problems = [], []
    root = E.repo_root()
    for d in sorted(root.iterdir()):
        hook = d / "hooks/lift"
        if not (d / "component.json").is_file() or not os.access(hook, os.X_OK):
            continue
        try:
            r = subprocess.run([str(hook), "list"], capture_output=True, text=True, timeout=5,
                               env={**os.environ, "HYPRBRO_COMPONENT": d.name, "HYPRBRO_COMPONENT_DIR": str(d)})
            js = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            problems.append(f"{d.name}: hooks/lift list: {e}")
            continue
        items = js.get("scenarios", []) if isinstance(js, dict) else js
        for spec in items if isinstance(items, list) else []:
            if isinstance(spec, dict) and spec.get("id") and spec.get("kind", "continuous") in ("continuous", "event", "absolute"):
                res.append(HookScenario(d, spec))
            else:
                problems.append(f"{d.name}: bad scenario entry {spec!r:.80}")
    return res, problems


def groups(reg):
    mouse = [sid for sid, fac in reg.items() if isinstance(s := fac(), HookScenario) and s.spec.get("group") == "mouse"]
    return {"quick": QUICK, "full": FULL + mouse, "mouse": mouse}


def timings(reg):
    return {sid: (float(s.spec.get("settle_s", 0)), float(s.spec.get("max_window_s", float("inf"))))
            for sid, fac in reg.items() if isinstance(s := fac(), HookScenario)}


def restore_hooks(ctx):
    problems = []
    for name in list(ctx.t.pending_hooks):
        hook = HookScenario(E.repo_root() / name, {"id": name})
        try:
            hook._call(ctx, "restore")
            ctx.t.forget_hook(name)
        except Unavailable as e:
            problems.append(f"{name}: {e}")
    return problems


def periods(reg: dict) -> dict:
    out = {}
    for sid, fac in reg.items():
        s = fac()
        if s.kind == "event" and s.period_s:
            out[sid] = float(s.period_s)
    return out


def registry(log=print) -> tuple[dict, list]:
    reg = {cls.id: cls for cls in BUILTINS}
    out = {k: (lambda c=c: c()) for k, c in reg.items()}
    hooks, problems = hook_scenarios(log)
    for h in hooks:
        out[h.id] = (lambda h=h: h)  # a component's own scenario replaces a built-in of the same id
    return out, problems
