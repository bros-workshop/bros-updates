"""Run two real Wayland clients on a compositor dedicated to the demo."""

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import deck, env, hypr, looks

BACK = "bro.longboard.sample.back"
FRONT = "bro.longboard.sample.front"


POPUP = """
import sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

app = Gtk.Application(application_id=sys.argv[1], flags=Gio.ApplicationFlags.NON_UNIQUE)

def show(application):
    window = Gtk.ApplicationWindow(application=application, title="Window preview")
    style = Gtk.CssProvider()
    style.load_from_string(
        "window { background: #161a22; }"
        "popover > contents { background: rgba(30, 36, 48, 0.68); }"
        "label { color: #e8ecf4; padding: 16px; }"
    )
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), style, 800)
    button = Gtk.MenuButton(label="Window actions", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    menu = Gtk.Popover(autohide=False)
    menu.set_child(Gtk.Label(label="Move window\\nResize window\\nClose window"))
    button.set_popover(menu)
    window.set_child(button)
    window.present()
    GLib.timeout_add(150, lambda: (button.popup(), False)[1])

app.connect("activate", show)
app.run([])
"""



def finished(process):
    if process.poll() is None:
        process.send_signal(signal.SIGCONT)
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Scene:
    def __init__(self, stack, session, scratch):
        self.stack = stack
        self.env = session
        self.scratch = scratch
        self.addresses = {}
        self.monitor = next(m for m in json.loads(self.ctl("-j", "monitors")) if m["focused"])
        self.x, self.y = self.monitor["x"], self.monitor["y"]
        self.width = self.monitor["width"] / self.monitor["scale"]
        self.height = self.monitor["height"] / self.monitor["scale"]

    def ctl(self, *argv):
        signature = self.env["HYPRLAND_INSTANCE_SIGNATURE"]
        sock_path = Path(self.env["XDG_RUNTIME_DIR"]) / "hypr" / signature / ".socket.sock"
        flags = "j" if argv[0] == "-j" else ""
        words = argv[1:] if flags else argv
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(3)
            sock.connect(str(sock_path))
            sock.sendall((flags + "/" + " ".join(words)).encode())
            with sock.makefile("rb") as reply:
                output = reply.read().decode().strip()
        if output.startswith(("error:", "invalid dispatcher")):
            raise deck.DeckError(output)
        return output


    def start(self, *argv, stderr=subprocess.DEVNULL, **extra_env):
        process = subprocess.Popen(argv, env=dict(self.env, **extra_env), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=stderr)
        self.stack.callback(finished, process)
        return process

    def apply(self, appearance):
        fragment = self.scratch / "sample.lua"
        fragment.write_text(hypr.fragment(appearance))
        self.ctl("eval", f"dofile({hypr.lua_str(str(fragment))})")

    def populate(self, appearance, pause=0):
        self.apply(appearance)
        self.wallpaper(appearance)
        self.rule(BACK, .14, .16)
        self.rule(FRONT, .37, .31)
        clients = {}
        for app in (BACK, FRONT):
            clients[app] = self.open(app, appearance["palette"])
            if pause:
                self.wait_for(app, clients[app])
                time.sleep(pause)
        if not pause:
            for app, process in clients.items():
                self.wait_for(app, process)
            self.ctl("dispatch", f'hl.dsp.focus({{window = "{self.selector(FRONT)}"}})')
        return clients

    def wallpaper(self, appearance, layer="Background"):
        qml = self.scratch / "wallpaper.qml"
        source = (env.LONGBOARD_DIR / "customize/demo-wallpaper.qml").read_text()
        qml.write_text(source.replace("WlrLayer.Background", f"WlrLayer.{layer}"))
        wallpaper = appearance.get("wallpaper")
        url = Path(wallpaper).as_uri() if wallpaper and Path(wallpaper).is_file() else ""
        self.start("qs", "-p", str(qml), LONGBOARD_DEMO_WALLPAPER=url,
                   LONGBOARD_DEMO_BG=appearance["palette"]["bg"][:7])

    def rule(self, app, x, y):
        rules = {"name": app.replace(".", "-"), "match": {"class": "^" + app.replace(".", "[.]") + "$"},
                 "float": True, "size": f"{int(self.width * .48)} {int(self.height * .54)}",
                 "move": f"{int(self.width * x)} {int(self.height * y)}"}
        self.ctl("eval", f"hl.window_rule({hypr.lua(rules)})")

    def open(self, app, palette):
        # Native Kitty surfaces and ANSI text show the real palette behind the compositor effects.
        foreground = app == FRONT
        rows = [("accent" if foreground else "accent2", "BrOS   /   Window preview"),
                ("fg", "Ready to ride" if foreground else "The deck in motion"),
                ("muted", "LongBoard     /     Sample window"),
                ("good", "READY"), ("warn", "WATCH"), ("bad", "ERROR")]
        lines = []
        for color, label in rows:
            rgb = [int(palette[color][i:i + 2], 16) for i in (1, 3, 5)]
            lines.append(f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m{label}\033[0m")
        text = "\n\n".join(lines)
        return self.start("kitty", "--config", "NONE", "--class", app,
                          "--title", "Window preview" if foreground else "LongBoard",
                          "-o", "linux_display_server=wayland", "-o", "confirm_os_window_close=0",
                          "-o", "background_opacity=1", "-o", "window_padding_width=20",
                          "-o", f"font_size={max(10, int(self.width / 90))}",
                          "-o", f"background={palette['surface' if foreground else 'bg'][:7]}",
                          "sh", "-c", 'printf "\\033[?25l%s\\n" "$1"; exec sleep infinity', "demo", text)

    def open_popup(self, app):
        popup = self.scratch / "popup.py"
        popup.write_text(POPUP)
        with (self.scratch / "popup.log").open("w") as log:
            return self.start("python3", "-IB", str(popup), app, GDK_BACKEND="wayland", GTK_A11Y="none", stderr=log)

    def wait_for(self, app, process):
        for _ in range(60):
            for client in json.loads(self.ctl("-j", "clients")):
                if client["pid"] == process.pid and client["mapped"]:
                    self.addresses[app] = client["address"]
                    return
            if process.poll() is not None:
                break
            time.sleep(.025)
        popup_log = self.scratch / "popup.log"
        detail = popup_log.read_text().strip().splitlines()[-1:] if popup_log.is_file() else []
        raise deck.DeckError(("the window preview could not map its sample window" +
                              (f" ({detail[0]})" if detail else "")))

    def selector(self, app):
        return "address:" + self.addresses[app]

    def move(self, app, x, y):
        self.ctl("dispatch", f'hl.dsp.window.move({{window = "{self.selector(app)}", '
                 f'x = {round(self.x + x * self.width)}, y = {round(self.y + y * self.height)}}})')

    def close(self, app):
        self.ctl("dispatch", f'hl.dsp.window.close({{window = "{self.selector(app)}"}})')


def spin(key, value):
    current = env.deck_file()
    if not current.is_file():
        raise deck.DeckError("ride a deck first")
    appearance = deck.load_json(current)
    if not isinstance(value, str):
        raise deck.DeckError("choose a window motion preset")
    if key == "animations.preset" and value in hypr.PRESETS:
        appearance["animations"]["preset"] = value
    elif key == "_resolved.looks.wobble" and value in looks.PRESETS["wobble"]:
        appearance["window"].update(looks.PRESETS["wobble"][value])
    else:
        raise deck.DeckError("unknown window motion preset")

    with demo_scene(headless=os.environ.get("HYPRBRO_NO_LIVE") == "1") as scene:
        scene.populate(appearance, pause=.55)
        for app, x, y in ((FRONT, .48, .27), (BACK, .10, .22), (FRONT, .33, .35)):
            scene.move(app, x, y)
            time.sleep(.65)
        time.sleep(1.5)
        for app in (FRONT, BACK):
            scene.close(app)
            time.sleep(.55)
    return 0



@contextmanager
def demo_scene(*, headless, startup=""):
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display or not os.environ.get("XDG_RUNTIME_DIR"):
        raise deck.DeckError("the window demo needs a Wayland display")
    parent = Path(display) if Path(display).is_absolute() else Path(os.environ["XDG_RUNTIME_DIR"]) / display
    if not parent.is_socket():
        raise deck.DeckError("the Wayland display is unavailable")
    for command in ("Hyprland", "hyprctl", "kitty", "qs"):
        if not shutil.which(command):
            raise deck.DeckError(f"{command} is required for the window demo")

    def interrupt(_signal, _frame):
        raise KeyboardInterrupt

    # Keep the IPC socket path within the Unix socket limit even with a long parent runtime path.
    original_sigterm = signal.signal(signal.SIGTERM, interrupt)
    with tempfile.TemporaryDirectory(prefix="bro-spin-", dir="/tmp") as directory, ExitStack() as stack:
        stack.callback(signal.signal, signal.SIGTERM, original_sigterm)
        scratch = Path(directory)
        session = {
            "HOME": str(scratch), "PATH": os.environ["PATH"],
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "XDG_RUNTIME_DIR": directory, "WAYLAND_DISPLAY": str(parent),
            "HYPRLAND_NO_SD_VARS": "1", "HYPRLAND_NO_SD_TARGET": "1",
        }
        config = scratch / "hyprland.lua"
        monitor = ('hl.monitor({ output = "WAYLAND-1", disabled = true })\n'
                   'hl.monitor({ output = "BRO-SPIN", mode = "640x360", position = "0x0", scale = 1 })'
                   if headless else
                   'hl.monitor({ output = "WAYLAND-1", mode = "960x540", position = "0x0", scale = 1 })')
        config.write_text(monitor + """
hl.config({
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true, disable_watchdog_warning = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    cursor = { sync_gsettings_theme = false },
    xwayland = { enabled = false },
})
hl.bind("ESCAPE", hl.dsp.exit())
""" + startup)
        log = stack.enter_context((scratch / "session.log").open("w"))
        compositor = subprocess.Popen(["Hyprland", "-c", str(config)], env=session,
                                      stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        stack.callback(finished, compositor)
        for _ in range(80):
            path = next(scratch.glob("hypr/*/hyprland.lock"), None)
            lock = path.read_text().splitlines() if path else []
            if len(lock) >= 2 and (scratch / lock[1]).is_socket() and (path.parent / ".socket.sock").is_socket():
                session.update(HYPRLAND_INSTANCE_SIGNATURE=path.parent.name, WAYLAND_DISPLAY=lock[1])
                break
            if compositor.poll() is not None:
                break
            time.sleep(.05)
        else:
            raise deck.DeckError("the window demo compositor did not start")
        if "HYPRLAND_INSTANCE_SIGNATURE" not in session:
            raise deck.DeckError("the window demo compositor could not start")
        if headless:
            subprocess.run(["hyprctl", "output", "create", "headless", "BRO-SPIN"],
                           env=session, check=True, capture_output=True, timeout=3)
        scene = Scene(stack, session, scratch)
        scene.compositor = compositor
        yield scene
