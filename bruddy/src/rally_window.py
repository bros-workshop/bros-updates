"""A normal, explicitly opened window. No input from the desktop pet."""
import os
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bruddy_settings import DESKTOP_PET, paths, read
from desktop import motion_settings, send_policy
from figure import Renderer, costume, stance
from figure.heads import resolve
from rally import HEIGHT, WIDTH, Rally
from rally_art import BUTTON, CLOSE, INK, Court, label

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk


def lock_path():
    return Path(os.environ["XDG_RUNTIME_DIR"])/"hyprbro/bouncer.sock"


def blocked(state):
    # Even "stay during games" only permits quiet desktop company.
    return lock_path().exists() or send_policy(state) == "locked-in"


def appearance(config, state):
    deck = read(Path(os.getenv("HYPRBRO_DECK", state/"deck.json")))
    cfg = motion_settings(config)
    calm = (cfg["motion"] == "reduced" or (deck.get("_resolved") or {}).get("less_motion")
            or (deck.get("animations") or {}).get("preset") == "calm" or send_policy(state) == "chill")
    look = (cfg["body"], resolve(cfg["head"], deck), cfg["more_skater"] == "on", cfg["build"],
            bool(calm), costume.resolve(cfg["costume"], deck), costume.hat(cfg["hat"], deck), stance.goofy(deck))
    return deck, look


def inside(box, x, y):
    a, b, width, height = box
    return a <= x < a+width and b <= y < b+height


class Window:
    def __init__(self):
        self.config, self.state = paths()
        self.deck, self.look = appearance(self.config, self.state)
        self.hover = self.clock = self.court = None
        self.error = ""
        self.game = Rally(self.look[4])
        self.renderer = Renderer()
        self.window = Gtk.Window(title=f"Hacky sack with {DESKTOP_PET}")
        self.window.set_default_size(WIDTH, HEIGHT)
        self.window.set_decorated(False)
        self.window.connect("destroy", self.close)
        self.window.connect("notify::is-active", self.focus)
        self.window.connect("key-press-event", self.key)
        area = self.area = Gtk.DrawingArea()
        area.set_size_request(432, 245)
        area.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK |
                        Gdk.EventMask.BUTTON_PRESS_MASK)
        area.connect("draw", self.draw)
        area.connect("motion-notify-event", self.motion)
        area.connect("leave-notify-event", self.leave)
        area.connect("button-press-event", self.click)
        area.get_accessible().set_name("Enter to serve. Left and right arrows to return three kicks. Escape to close.")
        self.window.add(area)
        self.monitors = []
        for file in (lock_path(), self.state/"send-desktop.json", self.state/"send", self.state/"bailed",
                     self.state/"deck.json", self.state/"welcome/preferences.json", self.config/"bruddy.json"):
            monitor = Gio.File.new_for_path(str(file)).monitor_file(Gio.FileMonitorFlags.NONE, None)
            monitor.connect("changed", self.changed)
            self.monitors.append(monitor)

    def show(self):
        if blocked(self.state):
            return False
        self.window.show_all()
        # First shader compile after a driver update can take seconds. GTK
        # stays responsive to Escape, lock and focus changes in the meantime.
        threading.Thread(target=self.warm, daemon=True).start()
        return True

    def warm(self):
        self.renderer.hat = self.look[6]
        try:
            self.renderer.open()  # figure_open releases the context before returning
        except (RuntimeError, OSError):
            self.renderer.failed = True
        GLib.idle_add(self.prepare)

    def prepare(self):
        try:
            if self.renderer.failed:
                raise RuntimeError
            self.court = Court(self.renderer, self.deck, self.look)
        except RuntimeError:
            self.error = "Hacky sack needs 3D graphics. Press Esc to close."
        self.area.queue_draw()
        return False

    def changed(self, *_):
        if blocked(self.state):
            self.window.destroy()
        elif not self.game.calm and appearance(self.config, self.state)[1][4]:
            self.cancel(calm=True)

    def close(self, *_):
        for monitor in self.monitors:
            monitor.cancel()
        if self.court:
            self.renderer.close()
        Gtk.main_quit()

    def focus(self, *_):
        if not self.window.is_active() and self.game.live:
            self.cancel(self.game.calm)

    def cancel(self, calm):
        self.game = Rally(calm)
        self.hover = None
        if self.clock is not None:
            self.area.remove_tick_callback(self.clock)
            self.clock = None
        self.area.queue_draw()

    def transform(self):
        width, height = self.area.get_allocated_width(), self.area.get_allocated_height()
        scale = min(width/WIDTH, height/HEIGHT)
        return (width-WIDTH*scale)/2, (height-HEIGHT*scale)/2, scale

    def point(self, event):
        left, top, scale = self.transform()
        return (event.x-left)/scale, (event.y-top)/scale

    def draw(self, area, c):
        c.set_source_rgb(*INK)
        c.paint()
        x, y, scale = self.transform()
        c.translate(x, y)
        c.scale(scale, scale)
        if self.court:
            try:
                self.court.paint(c, self.game, self.hover, extra=x/scale)
                return
            except RuntimeError:
                self.court = None
                self.error = "Graphics stopped. Close with Esc and reopen Hacky sack."
                self.cancel(self.game.calm)
        if not self.court:
            label(c, WIDTH/2, HEIGHT/2, 16, self.error or "Getting the sack ready…", center=True)

    def start(self):
        if self.game.live or not self.court or not self.window.is_active():
            return
        if blocked(self.state):
            self.window.destroy()
            return
        self.hover = None
        self.game.start()
        if self.game.running:
            self.last = self.painted = time.monotonic()
            self.clock = self.area.add_tick_callback(self.frame)
        self.area.queue_draw()

    def advance(self):
        if self.game.running:
            now = time.monotonic()
            if now-self.last > .5:  # occlusion, suspend or a stalled compositor
                self.cancel(self.game.calm)
                return
            self.game.tick(now-self.last)
            self.last = now

    def frame(self, area, clock):
        self.advance()
        if not self.game.running or self.last-self.painted >= 1/60-.001:
            self.painted = self.last
            area.queue_draw()
        if not self.game.running:
            self.clock = None
            return False
        return True

    def key(self, window, event):
        if event.keyval == Gdk.KEY_Escape:
            window.destroy()
        elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_space):
            self.start()
        elif self.game.live and event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.advance()
            self.game.step(1 if event.keyval == Gdk.KEY_Right else -1)
            self.area.queue_draw()

    def click(self, area, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return
        x, y = self.point(event)
        if inside(CLOSE, x, y):
            self.window.destroy()
        elif inside(BUTTON, x, y):
            self.start()

    def leave(self, *_):
        self.advance()
        self.hover = None
        self.game.move(None)
        self.area.queue_draw()

    def motion(self, area, event):
        x, y = self.point(event)
        hover = "close" if inside(CLOSE, x, y) else "start" if inside(BUTTON, x, y) else None
        if self.game.live:
            self.advance()
            self.game.move(x if 0 <= x < WIDTH and 0 <= y < HEIGHT else None)
        elif self.hover == hover:
            return
        self.hover = hover
        area.queue_draw()


if __name__ == "__main__":
    GLib.set_prgname("bro-rally")
    if not Gtk.init_check()[0]:
        sys.exit("Hacky sack needs a desktop.")
    app = Window()
    if not app.show():
        sys.exit("Hacky sack is resting. Try again after unlocking or leaving your game.")
    print("ready", flush=True)
    sys.stdout.close()
    Gtk.main()
