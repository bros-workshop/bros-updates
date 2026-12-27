"""One display operation for Hardware, spoken previews and exact desk reconnects."""
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "send/lib")]
from hardware.lib.display_layout import Layout, Refused, CHANGED, PORT
from hardware.lib.tv_profiles import TVProfiles, check_fit, observe, project

ERRORS = (OSError, ValueError, IndexError, TypeError, KeyError, OverflowError, RecursionError)
OFFLINE = "Displays couldn’t reach the desktop. Refresh after signing in."
ACTIONS = ("mirror", "extend", "laptop-off", "laptop-on", "restore", "reset", "identify")
SECONDS = 15


def rules(screens):
    # This is an IPC expression. Only validated port names and numbers cross it,
    # never a label, a serial, a sentence or text from a saved file.
    result = []
    for s in screens:
        name, mirror = s["port"], s["mirror"]
        if not PORT.fullmatch(name) or mirror and not PORT.fullmatch(mirror):
            raise Refused(CHANGED)
        result.append('{output="%s",mode="%dx%d@%.2f",position="%dx%d",scale="%.6g",mirror="%s",disabled=%s}'
                      % (name, s["width"], s["height"], s["rate"], s["x"], s["y"], s["scale"], mirror,
                         "true" if s["off"] else "false"))
    return "{" + ",".join(result) + "}"


class Profiles:
    def __init__(self, folder):
        self.folder = folder / "displays"

    @staticmethod
    def local_version():
        # A later edit to the person's own file takes precedence on reload.
        home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        root = Path(os.environ.get("HYPRBRO_HYPR") or home / "hypr")
        try:
            info = (root / "local/monitors.lua").stat()
            return [info.st_mtime_ns, info.st_size]
        except FileNotFoundError:
            return None

    def load(self, view):
        if not view.key:
            return None
        try:
            path = self.folder / (view.key + ".json")
            if not path.is_file() or path.stat().st_size > 65536:
                return None
            saved = json.loads(path.read_bytes())
            if saved["local"] == self.local_version():
                return view.restore(saved["screens"])
        except ERRORS:
            return None  # Stale modes and ambiguous, partial or malformed sets do not apply.

    def store(self, view, reset):
        if not view.key:
            return
        path = self.folder / (view.key + ".json")
        if reset:
            path.unlink(missing_ok=True)
            return
        self.folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False, mode="w") as f:
            try:
                json.dump(dict(local=self.local_version(), screens=view.record(view.screens)), f)
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, path)
            finally:
                Path(f.name).unlink(missing_ok=True)


class Editor:
    def __init__(self, request, folder, panel_pid=0):
        self.request = request
        self.panel_pid = panel_pid
        self.profiles = Profiles(folder)
        self.tv = TVProfiles(folder)
        self.ticket = ""
        self.deadline = 0
        self.preview = None
        self.reset = False

    def read(self):
        return self.snapshot()[0]

    def call(self, op, extra=""):
        return self.request(f'/repl HyprBroDisplays("{op}","{self.ticket}"{extra})').strip()

    def undo(self):
        if self.ticket:
            try:
                self.call("undo")
            except OSError:
                pass  # The compositor still has its own one-shot timer.
            self.ticket = ""
            self.preview = None
            self.deadline = 0

    def begin(self, before, op, proposal=None):
        if self.ticket:
            raise Refused("Keep or undo the current preview first.")
        self.reset = op == "reset"
        if self.reset:
            wanted = []
        elif op == "restore":
            wanted = self.profiles.load(before)
            if not wanted:
                raise Refused("No compatible layout is saved for these screens.")
        else:
            wanted = before.plan(op, proposal)
        ids = "{" + ",".join('["%s"]=%d' % pair for pair in before.ids.items()) + "}"
        extra = "," + ",".join((rules(before.screens), rules(wanted), ids, str(self.panel_pid)))
        self.ticket = secrets.token_hex(16)
        self.deadline = time.monotonic() + SECONDS
        try:
            answer = self.call("reset" if self.reset else "try", extra)
            if answer != "ok":
                raise Refused({"busy": "Another display preview is open. Keep or undo it there first.",
                               "closed": "Open the laptop lid before changing the layout.",
                               "changed": CHANGED,
                               "dark": "This would leave no active screen. Extend the desktop first."}.get(
                                   answer, "The desktop can’t start a safe preview. Sign out and back in, then try again."))
            # The rule is applied at a frame boundary. Check the actual modes before offering Keep.
            until = time.monotonic() + 1.8
            while True:
                time.sleep(.12 if self.reset else .06)
                now = self.read()
                if (now.ids, now.keys) != (before.ids, before.keys):
                    raise Refused(CHANGED)
                if (now.matches(wanted) if wanted else any(
                        s["port"] in now.on and not s["mirror"] for s in now.screens)):
                    self.preview = now
                    return
                if time.monotonic() >= until:
                    raise Refused("The screens didn’t accept that layout. I asked for the previous settings back.")
        except BaseException:
            self.undo()
            raise

    def keep(self, persist=True):
        view = self.read()
        if (not self.preview or view.token != self.preview.token or time.monotonic() >= self.deadline
                or self.call("keep") != "ok"):
            self.undo()
            raise Refused("The preview ended or a display changed. Check the layout and try again.")
        self.ticket = ""
        self.deadline = 0
        self.preview = None
        if persist and view.key:
            try:
                self.profiles.store(view, self.reset)
            except OSError:
                return "The layout is live, but the saved setup couldn’t be updated. Check your free space."
            return "Back to your monitor settings." if self.reset else "Saved for this set of screens."
        return "Kept for now. I can’t reliably recognize this set of screens next time."

    def monitor_rows(self):
        return json.loads(self.request("j/monitors all"))

    def snapshot(self):
        rows = self.monitor_rows()
        return Layout(rows), rows

    def fits(self, view, rows):
        result = {}
        for row in rows:
            port = row.get("name")
            if "tvFit" not in row or port not in view.on:
                continue
            target = observe(rows, port)
            if target:
                offer = self.tv.offer(target)
                result[port] = dict(active=target.active, offer=offer.rect if offer else None,
                                    weak=view.keys[port].startswith("v1:port:"))
        return result

    def state(self, notice=""):
        view, rows = self.snapshot()
        if self.ticket and (view.token != self.preview.token or time.monotonic() >= self.deadline):
            self.undo()
            time.sleep(.12)
            view, rows = self.snapshot()
            notice = "Preview ended. Check the current layout."
        return dict(screens=view.screens, tvFits=self.fits(view, rows),
                    saved=bool(self.profiles.load(view)), savable=bool(view.key),
                    token=self.ticket or view.token, notice=notice, reset=bool(self.ticket and self.reset),
                    seconds=max(0, math.ceil(self.deadline - time.monotonic())))

    def handle(self, msg):
        op = msg.get("op")
        if op == "read":
            return ""
        if self.ticket:
            if msg.get("token") != self.ticket:
                raise Refused(CHANGED)
            if op == "keep":
                return self.keep()
            if op != "undo":
                raise Refused("Keep or undo the current preview first.")
            self.undo()
            time.sleep(.12)
            return "Preview canceled."
        before = self.read()
        if msg.get("token") != before.token:
            raise Refused(CHANGED)
        if op == "identify":
            return identify(before)
        self.begin(before, op, msg.get("screens"))
        return ""


def fit_report(editor):
    """One snapshot, numbered like Identify. Never print device-provided text."""
    rows = editor.monitor_rows()
    # A VM can have a fully awake desktop with no physical connector.
    # Never make its outputs eligible for layout changes or saved calibration.
    if isinstance(rows, list) and rows and all(
        isinstance(row, dict) and re.fullmatch(r"(?i)(?:virtual|headless|wayland|x11)-[0-9]+", row.get("name", ""))
        for row in rows
    ):
        return "No external screen connected. This desktop has only virtual screens."
    view = Layout(rows)
    lines = []
    for screen in view.screens:
        if screen["internal"]:
            continue
        port = screen["port"]
        title = f'Screen {screen["number"]} ({screen["width"]}×{screen["height"]} at {screen["rate"]:g} Hz)'
        current = observe(rows, port)
        if port not in view.on:
            note = "Screen off. Wake or enable it to check the fit."
        elif screen["mirror"] or any(s["mirror"] == port for s in view.screens):
            note = "Mirrored. Give this screen its own desktop to check the fit."
        elif not current:
            if view.keys.get(port, "").startswith("v1:port:") and any(
                    s != screen and not s["internal"] and s["label"].casefold() == screen["label"].casefold()
                    for s in view.screens):
                note = "I can’t tell these screens apart. Connect just the TV and check again."
            else:
                note = "I can’t verify TV fit here. Check the screen in Displays."
        else:
            offer = editor.tv.offer(current)
            saved_modes, suggestion = editor.tv.saved_fits(current)
            box = current.active
            if box:
                desc = current.descriptor
                safe = project(box, desc["logical"], desc["physical"])
                picture = check_fit(box, desc)
                note = (f'TV fit is active. Safe area {safe["width"]}×{safe["height"]} pixels, '
                        f'{safe["x"]} from the left and {safe["y"]} from the top.')
                if picture != safe:
                    note += (f' The desktop uses {picture["width"]}×{picture["height"]} pixels'
                             ' to keep its shape.')
                if offer and offer.rect == box:
                    note += " It matches the saved fit."
                elif offer:
                    note += " The saved edges are different."
                else:
                    note += " No matching saved fit for this mode."
            elif offer:
                note = "TV fit is saved but inactive."
                if offer.requires_confirmation:
                    note += " I can’t uniquely identify this screen. Confirm the edges on the same port."
                note += " Try bro fit my TV."
            elif suggestion:
                note = ("TV fit is inactive. The saved fit is for another resolution or refresh rate. "
                        "Check the suggested edges with bro fit my TV.")
            else:
                note = ("TV fit is inactive. No matching fit for this mode. "
                        "If this is your TV, try bro fit my TV.")
                if current.descriptor["key"].startswith("v1:port:"):
                    note += " I can’t uniquely identify this screen. Use the same port as before."
                else:
                    note += " Changes to resolution, refresh rate or rotation need a new fit."
            rates = {}
            for width, height, rate in saved_modes:
                rates.setdefault((width, height), []).append(f"{rate:g}")
            if rates:
                modes = " · ".join(f"{w}×{h} at {', '.join(hz)} Hz" for (w, h), hz in rates.items())
                note += f"\n  Saved at this rotation — {modes}."
        lines.append(f"{title} — {note}")
    return "\n".join(lines) or "No external screen connected. Connect your TV and wake it to check the fit."


def tv_status():
    from send import detect, env
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if not (env.live_allowed() and not env.bailed() and re.fullmatch(r"[A-Za-z0-9_-]{1,160}", signature)):
        raise Refused(OFFLINE)
    try:
        return fit_report(Editor(lambda cmd: detect.request(signature, cmd), env.state_dir() / "controls"))
    except ERRORS + (AttributeError,):
        raise Refused("I couldn’t check TV fit. Refresh Displays and try again.") from None


def identify(view):
    labels = {s["port"]: [s["number"], s["label"]] for s in view.screens
              if s["port"] in view.on and not s["mirror"]}
    if not labels:
        raise Refused("No active screen to identify.")
    subprocess.Popen(["qs", "-p", str(ROOT / "hardware/ui/Identify.qml")],
                     env={**os.environ, "BROS_DISPLAY_LABELS": json.dumps(labels)},
                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return "Copies share their source’s number." if any(s["mirror"] for s in view.screens) else ""


def reconnect(request, folder, current):
    """Use only a previously kept, still supported, exact set. No guesses on partial docks."""
    editor = Editor(request, folder)
    try:
        view = editor.read()
        wanted = editor.profiles.load(view)
        if not wanted or view.matches(wanted) or not current():
            return
        editor.begin(view, "try", wanted)
        if current():
            editor.keep(persist=False)
    except ERRORS:
        pass  # Leave the user's monitor rules in charge.
    finally:
        editor.undo()


def send(state):
    print(json.dumps(state), flush=True)


def unavailable(message):
    return dict(screens=[], tvFits={}, token="", saved=False, savable=False, seconds=0, notice=message)


def serve(editor, events, launch):
    """The input pipe dies with the window. Socket events refresh only an open editor."""
    partial = b""
    message = {"op": "read"}
    if launch in ACTIONS:
        message = dict(op=launch, token=editor.read().token)
    try:
        while True:
            notice = ""
            try:
                notice = editor.handle(message)
            except Refused as exc:
                notice = str(exc)
            except ERRORS:
                notice = "Couldn’t verify that change. Refresh to check the screens."
            try:
                send(editor.state(notice))
            except Refused as exc:
                editor.undo()
                send(unavailable(str(exc)))
            except ERRORS:
                editor.undo()
                send(unavailable(OFFLINE))
            while True:
                timeout = max(0, editor.deadline - time.monotonic()) if editor.ticket else None
                ready = select.select([sys.stdin, events], [], [], timeout)[0]
                message = {"op": "read"}
                if not ready:
                    break
                if sys.stdin in ready:
                    line = sys.stdin.readline(65536)
                    if not line:
                        return
                    try:
                        data = json.loads(line)
                        if isinstance(data, dict):
                            message = data
                    except (ValueError, RecursionError):
                        pass
                    break
                data = events.recv(65536)
                if not data:
                    return
                *lines, partial = (partial + data).split(b"\n")
                if any(line.startswith((b"monitoraddedv2>>", b"monitorremovedv2>>", b"configreloaded>>"))
                       for line in lines):
                    if any(line.startswith(b"configreloaded>>") for line in lines):
                        editor.undo()
                    break
    finally:
        editor.undo()


def main(factory=Editor, launch=None):
    from send import detect, env
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if not (env.live_allowed() and not env.bailed() and re.fullmatch(r"[A-Za-z0-9_-]{1,160}", signature)):
        send(unavailable(OFFLINE))
        return
    def stop(*_):
        raise SystemExit()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        with socket.socket(socket.AF_UNIX) as events:
            events.connect(str(detect.hypr_dir() / signature / ".socket2.sock"))
            editor = factory(lambda cmd: detect.request(signature, cmd), env.state_dir() / "controls", os.getppid())
            serve(editor, events, launch)
    except BrokenPipeError:
        return
    except Refused as exc:
        send(unavailable(str(exc)))
    except ERRORS:
        send(unavailable(OFFLINE))


if __name__ == "__main__":
    main(launch=sys.argv[2] if len(sys.argv) == 3 else "")
