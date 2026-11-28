"""On-demand, isolated Hyprland frames for the Windows page."""

import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import deck, env, hypr, looks, schema
from .window_demo import BACK, FRONT, demo_scene, finished

IDLE_SECONDS = 12
QUIET_SECONDS = .16
MOVE_KEYS = {"window.motion_blur", "window.motion_blur_samples", *(
    f"window.wobble{suffix}" for suffix in ("", "_intensity", "_stiffness", "_damping"))}


def appearance(base, key, value):
    if not key:
        return base
    prefix = "_resolved.looks."
    if key.startswith(prefix):
        name = key.removeprefix(prefix)
        preset = looks.PRESETS.get(name, {}).get(value) if isinstance(value, str) else None
        if preset is None:
            raise deck.DeckError("choose a window preset")
        base["window"].update(preset)
        return base
    if not key.startswith(("window.", "animations.")):
        raise deck.DeckError("only window appearance and animation values can be previewed")
    node = schema.schema()
    try:
        for name in key.split("."):
            node = node["properties"][name]
    except KeyError:
        raise deck.DeckError("unknown window option") from None
    if isinstance(value, str) and key in ("window.border_colors", "window.glow_colors"):
        value = [color.strip() for color in value.split(",")] if value.strip() else None
    if isinstance(value, str) and key == "window.blur_tuning":
        value = deck.parse_value(value) if value.strip() else {}
    errors = schema.validate(value, node, key)
    if errors:
        raise deck.DeckError(errors[0])
    deck.set_path(base, key, value)
    return base


def show_effect(look, key):
    """Keep the knob's prerequisite enabled in the sample so the draft is visible."""
    window = look["window"]
    if key == "window.blur" or key.startswith("window.blur_"):
        if key != "window.blur":
            window["blur"] = True
        for opacity in ("opacity_active", "opacity_inactive"):
            if window[opacity] == 1:
                window[opacity] = .65
    for effect in ("glow", "shadow", "wobble", "motion_blur"):
        if key.startswith(f"window.{effect}_"):
            window[effect] = True
    if key == "window.dim_strength":
        window["dim_inactive"] = True
    if key.startswith("window.border_") and window["border"] == 0:
        window["border"] = 2
    return look


class Frames:
    def __init__(self, scene, folder, clients, initial, *, pacer):
        self.scene = scene
        self.folder = folder
        self.index = 0
        self.layout = ""
        self.moved = False
        self.clients = clients
        self.pacer = pacer
        self.border_motion = False
        self.last_look = initial
        self.settings = dict(hypr.settings(initial))

    def dispatch(self, command):
        self.scene.ctl("dispatch", command)

    def stage(self, key, replay, palette):
        scene = self.scene
        if key.startswith("window.groupbar."):
            layout = ("tabs-front" if key.endswith("locked_active")
                      else "tabs-back" if key.endswith("locked_inactive") else "tabs-unlocked")
        elif key == "window.blur_popups":
            layout = "popup"
        elif key in ("window.blur_special", "window.dim_special"):
            layout = "scratchpad"
        elif key == "window.opacity_fullscreen":
            layout = "fullscreen"
        elif key in ("window.gaps_in", "window.gaps_out"):
            layout = "tiled"
        else:
            layout = ""
        if layout != self.layout and "popup" in (layout, self.layout):
            finished(self.clients[FRONT])
            self.clients[FRONT] = scene.open_popup(FRONT) if layout == "popup" else scene.open(FRONT, palette)
            scene.wait_for(FRONT, self.clients[FRONT])
            selector = scene.selector(FRONT)
            self.dispatch(f'hl.dsp.window.float({{window = "{selector}", action = "enable"}})')
            self.dispatch(f'hl.dsp.window.resize({{window = "{selector}", x = {round(scene.width * .48)}, '
                          f'y = {round(scene.height * .54)}}})')
            scene.move(FRONT, .37, .31)
            time.sleep(.2)
        front, back = (f'window = "{scene.selector(app)}"' for app in (FRONT, BACK))
        if layout != self.layout:
            if self.layout.startswith("tabs-"):
                for win in (front, back):
                    self.dispatch(f"hl.dsp.group.toggle({{{win}}})")
            elif self.layout == "scratchpad":
                for win in (front, back):
                    self.dispatch(f'hl.dsp.window.move({{{win}, workspace = "1", follow = false}})')
            elif self.layout == "fullscreen":
                self.dispatch(f'hl.dsp.window.fullscreen({{{front}, mode = "fullscreen", action = "unset"}})')
            elif self.layout == "tiled":
                for win in (front, back):
                    self.dispatch(f'hl.dsp.window.float({{{win}, action = "enable"}})')
                scene.move(BACK, .14, .16)
                scene.move(FRONT, .37, .31)

            if layout.startswith("tabs-"):
                scene.ctl("eval", "hl.config({ group = { groupbar = { gradients = true } } })")
                for win in (front, back):
                    self.dispatch(f"hl.dsp.group.toggle({{{win}}})")
                locked = front if layout == "tabs-front" else back
                if key.endswith(("locked_active", "locked_inactive")):
                    self.dispatch(f'hl.dsp.group.lock({{{locked}, action = "enable"}})')
            elif layout == "scratchpad":
                self.dispatch(f'hl.dsp.window.move({{{front}, workspace = "special:sample", follow = false}})')
                self.dispatch('hl.dsp.workspace.toggle_special("sample")')
            elif layout == "fullscreen":
                self.dispatch(f'hl.dsp.window.fullscreen({{{front}, mode = "fullscreen", action = "set"}})')
            elif layout == "tiled":
                for win in (back, front):
                    self.dispatch(f'hl.dsp.window.float({{{win}, action = "disable"}})')
            self.layout = layout

        motion = key.startswith("animations.") or key == "_resolved.looks.wobble" or key in MOVE_KEYS
        if motion:
            self.moved = not self.moved
            scene.move(FRONT, .46 if self.moved else .32, .26 if self.moved else .33)
        return replay and (motion or (self.pacer and key in {"window.border_period", "window.border_fps"}))

    def capture(self):
        self.index += 1
        path = self.folder / f"{self.index}.png"
        run = subprocess.run(["grim", "-o", self.scene.monitor["name"], "-t", "png", "-l", "1", str(path)],
                             env=self.scene.env, capture_output=True, text=True, timeout=3)
        if run.returncode:
            raise deck.DeckError(run.stderr.strip() or "could not capture the window preview")
        (self.folder / f"{self.index - 10}.png").unlink(missing_ok=True)
        return str(path)

    def apply(self, look):
        settings = dict(hypr.settings(look))
        changed = {key: value for key, value in settings.items() if self.settings.get(key) != value}
        removed = sorted(self.settings.keys() - settings.keys())
        if changed or removed:
            # Variant-specific overrides can disappear on the next draft. Restore the
            # compositor's own value whenever the draft stops mentioning such a key.
            self.scene.ctl("eval", "hb_demo_original = hb_demo_original or {}; " +
                           "local cfg = {}; for key, value in pairs(" + hypr.lua(changed) + ") do "
                           "local previous = hl.get_config(key); if previous ~= nil then "
                           "if hb_demo_original[key] == nil then hb_demo_original[key] = previous end; "
                           "cfg[key] = value end end; for _, key in ipairs(" + hypr.lua(removed) +
                           ") do cfg[key] = hb_demo_original[key] end; hl.config(cfg)")
        if look["animations"] != self.last_look["animations"]:
            self.scene.ctl("eval", "\n".join(hypr.animation_lines(look)))
        self.settings = settings
        self.last_look = look

    def render(self, key, value, replay):
        look = show_effect(appearance(deck.load_json(env.deck_file()), key, value), key)
        if look != self.last_look:
            self.apply(look)
        if self.pacer:
            period = look["window"]["border_period"]
            border_motion = bool(period) and key in {"window.border_period", "window.border_fps"}
            if border_motion or self.border_motion:
                self.scene.ctl("eval", "hl.config(" + hypr.lua({
                    "plugin.pacer.enabled": border_motion,
                    "plugin.pacer.border_period": float(period or 8),
                    "plugin.pacer.border_fps": look["window"]["border_fps"],
                }) + ")")
            self.border_motion = border_motion
        moving = self.stage(key, replay, look["palette"])
        if moving:
            paths = []
            for _ in range(6):
                time.sleep(.035)
                paths.append(self.capture())
            return {"image": paths[-1], "frames": paths}
        time.sleep(.017)  # let the compositor present the changed output before capture
        return {"image": self.capture()}


def directory(session):
    if not re.fullmatch(r"[a-z0-9-]{1,28}", session):
        raise deck.DeckError("invalid window preview session")
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise deck.DeckError("no Wayland runtime folder")
    base = Path(runtime) / "hb-win"
    base.mkdir(mode=0o700, exist_ok=True)
    return base / session


def pacer_startup():
    """Register a recorded build in the nested config before Hyprland parses it."""
    if env.bailed():
        return ""
    root = Path(os.environ.get("HYPRBRO_LIB") or env.home() / ".local/lib/hyprbro") / "pacer"
    try:
        current = (root / "current").read_text().splitlines()[0]
        if not re.fullmatch(r"hypr-pacer-[a-zA-Z0-9_.-]+\.so", current):
            return ""
        version = subprocess.check_output(["Hyprland", "--version-json"], timeout=3, text=True)
        commit = json.loads(version)["commit"]
        records = (root / "builds").read_text().splitlines()
        if not any(line.split("\t")[:2] == [current, commit] for line in records):
            return ""
        if not (root / current).is_file():
            return ""
        code = "local pacer = dofile(" + hypr.lua_str(str(root / "loader.lua")) + "); "
        code += "pacer.setup(" + hypr.lua({"prefix": str(root), "so": str(root / current),
                                          "enabled": False, "frame_cap": False, "idle_pause_seconds": 2}) + ")"
        return code
    except (OSError, KeyError, IndexError, ValueError, deck.DeckError, subprocess.SubprocessError):
        return ""


def serve(path, idle=IDLE_SECONDS):
    if not shutil.which("grim"):
        return
    path.mkdir(mode=0o700, exist_ok=True)
    try:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(path / "ipc"))
            listener.listen(2)
            listener.settimeout(idle)
            startup = pacer_startup()
            with demo_scene(headless=True, startup=startup) as scene:
                pacer = bool(startup) and scene.ctl("getoption", "plugin.pacer.border_fps").startswith("int:")
                initial = deck.load_json(env.deck_file())
                clients = scene.populate(initial)
                time.sleep(.11)
                frames = Frames(scene, path, clients, initial, pacer=pacer)
                listener.settimeout(QUIET_SECONDS)
                paused = False
                while True:
                    try:
                        conn, _ = listener.accept()
                    except TimeoutError:
                        if paused:
                            break
                        scene.compositor.send_signal(signal.SIGSTOP)
                        listener.settimeout(idle - QUIET_SECONDS)
                        paused = True
                        continue
                    if paused:
                        scene.compositor.send_signal(signal.SIGCONT)
                        listener.settimeout(QUIET_SECONDS)
                        paused = False
                    with conn, conn.makefile("rb") as stream:
                        conn.settimeout(3)
                        try:
                            request = json.loads(stream.readline(12000))
                            if request.get("close"):
                                try:
                                    conn.sendall(b'{"ok":true}\n')
                                except OSError:
                                    pass
                                break
                            reply = {"ok": True, **frames.render(request["key"], request["value"], request.get("replay"))}
                        except (ValueError, KeyError, OSError, deck.DeckError, subprocess.SubprocessError) as error:
                            reply = {"ok": False, "error": str(error)}
                        try:
                            conn.sendall((json.dumps(reply) + "\n").encode())
                        except OSError:
                            pass
    finally:
        (path / "ipc").unlink(missing_ok=True)
        for shot in path.glob("*.png"):
            shot.unlink(missing_ok=True)


def request(session, key, value, *, replay=False, close=False, idle=IDLE_SECONDS):
    path = directory(session)
    if not close and not shutil.which("grim"):
        raise deck.DeckError("grim is required for the window preview")
    path.mkdir(mode=0o700, exist_ok=True)
    with (path / "launch.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        closed_marker = path / "closed"
        if close:
            closed_marker.touch()
        elif closed_marker.exists():
            return {"ok": False, "error": "This window preview session has closed"}
        with socket.socket(socket.AF_UNIX) as sock:
            try:
                sock.connect(str(path / "ipc"))
            except OSError:
                if close:
                    return {"ok": True}
                (path / "ipc").unlink(missing_ok=True)
                code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                        "from longboard.window_preview import serve; serve(Path(sys.argv[2]), float(sys.argv[3]))")
                with (path / "worker.log").open("w") as log:
                    worker = subprocess.Popen([sys.executable, "-IB", "-c", code, str(env.LONGBOARD_DIR / "lib"), str(path), str(idle)],
                                              stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
                for _ in range(90):
                    try:
                        sock.connect(str(path / "ipc"))
                        break
                    except OSError:
                        if worker.poll() is not None:
                            raise deck.DeckError("the isolated window preview did not start") from None
                        time.sleep(.025)
                else:
                    worker.terminate()
                    raise deck.DeckError("the isolated window preview did not respond")
            fcntl.flock(lock, fcntl.LOCK_UN)
            sock.settimeout(9)
            sock.sendall((json.dumps({"key": key, "value": value, "replay": replay, "close": close},
                                     allow_nan=False) + "\n").encode())
            with sock.makefile("rb") as stream:
                return json.loads(stream.readline(16384))
