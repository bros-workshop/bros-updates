"""Trying the bar on, for Studio's Top Shelf page (the line protocol is in studio/README.md, "Trying on").

What is tried is the bar's own settings file, made from your choices with the changes on top, the way a save makes it.
The shell reads it in place of topshelf.toml while this process lives: a link in the shell's folder leads through
/proc/PID to a file in the runtime folder. When this process is gone, however it went, the link leads nowhere and the
shell passes over it. A second process holds a pipe from this one and then removes the link, so the shell looks again.
Nothing is saved before `keep`.

A few words more than the other pages have: `peek` shows a choice while the pointer is on it, without putting it on,
`unset` goes back to the Deck's own, `play` makes the thing a setting is about happen once, and `copies` says that Studio
is copying the bar off the screen. Every answer says about where on the bar each part is now (`spots`), so the page can
show it large.
"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import re
import runpy
import select
import shutil
import socket
import subprocess
import threading
import tomllib

TOP = Path(__file__).resolve().parents[1]
LAYER = runpy.run_path(str(TOP / "tools/gen-noctalia.py"))
NOT_LIVE = "Changes here are saved without trying them on."
CHANGED = "Something else changed the bar meanwhile."
# About how wide each part of the bar is. What has nothing to show takes no room.
WIDTHS = {"launcher": 28, "ts_chip": 78, "clock": 200, "ts_clock": 140, "ts_gap": 2, "ts_spaces": 60, "ts_sys": 170, "ts_io": 330,
          "ts_cell": 105, "network": 150, "ts_network": 24, "bluetooth": 24, "ts_bluetooth": 24, "ts_heybro": 24,
          "notifications": 24, "ts_volcap": 125, "ts_power": 40, "session": 40, "active_window": 200, "ts_viz": 90, "ts_usage": 30,
          "workspaces": 110, "weather": 30}
# What the island shows for each of its events, to see it for a moment. A width shows on the card that uses it all.
CARDS = {"brightness": "brightness", "media": "media", "charging": "plugged", "recording": "rec", "send": "send", "deck": "deck",
         "timer": "timer", "notifications": "notify", "island_width": "media", "app_icon_style": "app"}
TOASTS = "notify", "prism"     # the settings that show on a notification
MAIL = "Standup in 5 minutes", "Room: Garage. Bring the Lift numbers and the USB stick."
NEWS = "Standup moved to 10:15", "Room: Garage. Coffee is on the way."
LOOK = .5     # how often the saved settings are checked while something is on


class Problem(ValueError):
    pass


def machine():
    """What the hooks tell the generator about this machine (ts_generator_args), and where things are."""
    said = subprocess.run(["bash", "-c", '. "$1/core/lib/hooks.sh"; export HYPRBRO_COMPONENT=topshelf; . "$1/topshelf/lib/common.sh"\n'
                           'ts_guard; live=no; ts_live && ! bro_bailed && live=yes; ts_generator_args\n'
                           'printf "%s\\0" "$live" "$TS_LOCAL" "$HYPRBRO_DECK" "$HYPRBRO_STATE" "$TS_NOCT_CONFIG" "$TS_NOCT_STATE" "${ts_args[@]}"',
                           "tryon", str(TOP.parent)], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    if said.returncode:
        raise Problem(said.stderr.strip() or "Could not read the bar's settings.")
    live, *rest, _ = said.stdout.split("\0")
    return live == "yes", *map(Path, rest[:5]), rest[5:]


def read(path):
    try:
        found = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Problem(f"Could not read {path.name}.") from error
    return found if isinstance(found, dict) else {}


def drawn(layer):
    """-> where things are, and whether there is an island."""
    try:
        made = tomllib.loads(layer)
    except ValueError:
        made = {}
    return spots(made), made.get("plugin_settings", {}).get(LAYER["PLUGIN"], {}).get("island") is True


def hushed(layer):
    """The shell gives every notification of an app its sound. Ours come with each choice the pointer crosses."""
    line = "enable_notification_sounds = false\n"
    return layer.replace("[audio]\n", "[audio]\n" + line, 1) if "[audio]\n" in layer else f"{layer}\n[audio]\n{line}"


def spots(made):
    """-> {monitor: {part: [the end it is counted from, its middle, its width]}}, in logical pixels. "" is any other monitor."""
    bar = made.get("bar", {}).get("default", {})
    out, edge = {}, bar.get("margin_ends", 0) + 8

    def called(name):       # a part made shorter for one screen has that screen in its name
        return next((k for k in ("ts_clock", "ts_spaces") if name.startswith(k + "_")), name.removesuffix("_c"))

    def broad(name):
        return 80 if made.get("widget", {}).get(name, {}).get("style") == "two-lines" else WIDTHS.get(called(name), 0)
    for lanes in ({"match": ""}, *bar.get("monitor", {}).values()):
        here = out[lanes["match"]] = {}
        for lane in ("start", "center", "end"):
            names = lanes.get(lane, bar.get(lane, []))
            x = -sum(map(broad, names)) / 2 if lane == "center" else edge
            for name in reversed(names) if lane == "end" else names:
                wide = broad(name)
                here[called(name)] = [lane, round(x + wide / 2), wide]
                x += wide
    return out


class Fitting:
    def __init__(self):
        page = json.loads((TOP / "plugin/assets/customize/topshelf.json").read_text())
        options = [o for s in page["sections"] for o in s["options"] if o["type"] != "action"]
        self.options = {o["key"]: o.get("default") for o in options}
        # Settings where "nothing" is one of the choices ("Like the meters"). There null picks it.
        self.blank = {o["key"] for o in options if any(c["value"] is None for c in o.get("choices", []))}
        self.runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent")
        self.room = self.runtime / f"bros-bar-try-{os.getpid()}"
        self.on, self.tell = False, lambda on: None
        self.timers, self.toasted = [], 0
        self.fresh()

    # ---- the saved settings, and the outfit on top of them
    def others(self):
        return sorted(p for p in self.config.glob("*.toml") if p != self.link)

    def stamps(self):
        """The files that decide the saved bar. A save, a ride and a power level all write one of them."""
        found = [p.name for p in self.others()]
        for path in (self.local, self.deck, self.state / "send", self.config / "topshelf.toml"):
            try:
                found.append(path.stat().st_mtime_ns)
            except OSError:
                found.append(None)
        return found

    def fresh(self):
        self.live, self.local, self.deck, self.state, self.config, shell_state, self.args = machine()
        self.link = self.config / "topshelf.try.toml"
        self.seen = self.stamps()
        self.saved, self.riding = read(self.local), read(self.deck).get("topshelf") or {}
        try:
            settings = tomllib.loads((shell_state / "settings.toml").read_text())
        except (OSError, ValueError):
            settings = {}
        self.shell = settings.get("plugin_settings", {}).get(LAYER["PLUGIN"], {})
        self.outfit, self.picked = copy.deepcopy(self.saved), []
        self.before = self.view(self.saved)
        self.shown = self.saved
        self.settle()

    def settle(self):
        try:
            self.spots, self.island = drawn((self.config / "topshelf.toml").read_text())
        except OSError:
            self.spots, self.island = {}, False

    def view(self, own):
        """Every setting as Studio shows it."""
        ts = self.riding | {k: v for k, v in own.items() if k[0] != "_"}
        profile = ts.get("profile", "cockpit")
        inherited = LAYER["LAYOUT_DEFAULTS"].get(profile, {})
        out = {k: ts.get(k, inherited.get(k, default)) for k, default in self.options.items()}
        out |= LAYER["prism_preferences"](ts)
        out |= {k: self.shell.get(k, default) for k, default in LAYER["PLUGIN_PREF_DEFAULTS"].items() if ts.get(k) is None}
        plan = LAYER["notify_plan"](ts, LAYER["prism_capable"]("--prism-status" in self.args), LAYER["island_owns_now"](self.config))
        out["notify_style"] = plan["notify_style"]
        if ts.get("island_events") is None:
            every = LAYER["ISLAND_EVENTS"]
            out["island_events"] = LAYER["island_events_for"](every.get(profile, every["cockpit"]), plan["effective"], profile)
        return {k: v for k, v in out.items() if k in self.options}

    def change(self, own, key, value, clear=False):
        if key not in self.options:
            raise Problem(f"no setting {key!r} here")
        clear = clear or value is None and key not in self.blank
        if not clear and value == self.before[key]:     # its saved value again: exactly as it was stored
            clear, value = key not in self.saved, self.saved.get(key)
        LAYER["change_local"](own, "unset" if clear else "set", key, value)

    def moved(self, own):
        """-> what differs from your saved choices. An empty list means it is no longer one of them."""
        return {k: [own[k]] if k in own else [] for k in own.keys() | self.saved.keys()
                if (k in own, own.get(k)) != (k in self.saved, self.saved.get(k))}

    @contextlib.contextmanager
    def resetting(self, moved):
        """A reset of who shows notifications goes to the default, not back to an island from an old install."""
        if [] in (moved.get("notify_style"), moved.get("island_events")):
            os.environ["TS_NOTIFY_RESET"] = "1"
        try:
            yield
        finally:
            os.environ.pop("TS_NOTIFY_RESET", None)

    # ---- the real bar
    def put_on(self, own, hush=False):
        self.shown = own
        layer = self.room / "layer"
        layer.mkdir(mode=0o700, parents=True, exist_ok=True)
        choices, made = self.room / "choices.json", io.StringIO()
        choices.write_text(json.dumps(own))
        moved = self.moved(own)
        with self.resetting(moved), contextlib.redirect_stdout(made):
            LAYER["main"]([*self.args, "--local", str(choices)])
        text = made.getvalue()
        self.spots, self.island = drawn(text)
        if hush or any(k.startswith(TOASTS) for k in moved):
            text = hushed(text)
        if self.on and (layer / "topshelf.toml").read_text() == text:
            return
        fresh = layer / "topshelf.new"
        fresh.write_text(text)
        fresh.replace(layer / "topshelf.toml")
        if not self.on:
            files = [str(layer if p.name == "topshelf.toml" else p) for p in self.others()]
            (self.room / "host.toml").write_text(f"[include]\nautoload = false\nfiles = {json.dumps(files)}\n")
            os.chdir(self.room)
            self.tell(True)
            self.link.unlink(missing_ok=True)
            self.link.symlink_to(f"/proc/{os.getpid()}/cwd/host.toml")
            self.on = True
        self.reload()

    def ask(self, words):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(4)
            sock.connect(str(self.runtime / f"noctalia-{os.environ.get('WAYLAND_DISPLAY')}.sock"))
            sock.sendall(words.encode())
            sock.shutdown(socket.SHUT_WR)
            with sock.makefile("rb") as reply:
                return reply.read().decode(errors="replace").strip()

    def copies(self):
        """Studio copies the bar off the screen after a change. That is no recording (plugin/lib/sharing.luau)."""
        self.ask("plugin hyprbro/topshelf:pulse all studio-copies")

    def reload(self):
        """The shell takes what it finds now, in one step, and answers when it has."""
        answer = self.ask("look-set")
        if answer != "ok":
            raise OSError(answer)
        self.copies()

    def home(self):
        """The saved bar, and nothing of ours left behind."""
        self.settle()
        self.shown = self.saved
        if not self.on:
            return
        self.on = False
        self.link.unlink(missing_ok=True)
        os.chdir("/")
        shutil.rmtree(self.room, ignore_errors=True)
        with contextlib.suppress(OSError):
            self.reload()
        self.tell(False)

    # ---- what Studio says
    def do_hello(self, _):
        self.fresh()
        return {"live": True} if self.live else {"live": False, "why": NOT_LIVE}

    def show(self):
        moved = self.moved(self.outfit)
        now = self.view(self.outfit)
        self.picked = [k for k in self.picked if k in moved]
        try:
            self.put_on(self.outfit) if moved else self.home()
        except OSError:
            self.do_off(None)
            return {"live": False, "why": NOT_LIVE}
        worn = {k: {"saved": self.before[k], "now": now[k]} for k in now if now[k] != self.before[k] or k in moved}
        return {"live": True, "worn": worn, "picked": self.picked}

    def dress(self, values, clear=False):
        if not self.picked:
            self.fresh()
        wrong = []
        for key, value in values.items():
            try:
                self.change(self.outfit, key, value, clear)
                self.picked = [k for k in self.picked if k != key] + [key]
            except ValueError as error:
                wrong.append(str(error))
        return self.show() | ({"ok": False, "error": wrong[0]} if wrong else {})

    def do_wear(self, values):
        return self.dress(values)

    def do_unset(self, key):
        return self.dress({key: None}, clear=True)

    def do_peek(self, values):
        self.still()
        if not self.picked and not self.on:
            self.fresh()
        own = copy.deepcopy(self.outfit)
        for key, value in (values or {}).items():
            self.change(own, key, value)
        self.put_on(own) if self.moved(own) else self.home()
        return {}

    def do_copies(self, _):
        self.copies()
        return {}

    # ---- settings that show only when something happens
    def do_play(self, values):
        """What the setting is about happens once, for real."""
        (key, value), = values.items()
        self.still()
        if key.startswith(TOASTS):
            if self.ask("notification-dnd-status") == "on":
                raise Problem("Do Not Disturb is on.")
            self.put_on(self.shown, hush=True)
            self.toast(*MAIL)
            # One setting shows when an app changes its notification, and one when it goes.
            if key in ("prism_replacement", "prism_restrike"):
                self.later(1.6, self.toast, *NEWS)
            elif key == "prism_exit_glint":
                self.later(1.6, self.untoast)
        elif self.island:
            self.ask("plugin hyprbro/topshelf:pulse all demo " + CARDS.get(str(value) if key == "island_events" else key, "volume"))
        else:
            raise Problem("The island is off.")
        return {}

    def later(self, seconds, do, *args):
        timer = threading.Timer(seconds, do, args)
        timer.daemon = True
        self.timers.append(timer)
        timer.start()

    def still(self):
        """Nothing more happens by itself, and our notification goes."""
        while self.timers:
            self.timers.pop().cancel()
        self.untoast()

    def bus(self, call, *args):
        name = "org.freedesktop.Notifications"
        return subprocess.run(["gdbus", "call", "--session", "--timeout", "2", "--dest", name, "--object-path", "/" + name.replace(".", "/"),
                               "--method", f"{name}.{call}", "--", *args],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False).stdout

    def toast(self, title, words):
        """A real notification that leaves no history."""
        said = self.bus("Notify", "BrOS Studio", str(self.toasted), "", title, words, "[]", "{'transient': <true>, 'suppress-sound': <true>}", "4000")
        self.toasted = int((re.search(r"uint32 (\d+)", said) or [0, 0])[1])

    def untoast(self):
        if self.toasted:
            self.bus("CloseNotification", str(self.toasted))
            self.toasted = 0

    def do_off(self, _):
        self.still()
        self.home()
        self.fresh()
        return {"worn": {}, "picked": []}

    def ended(self):
        """Something else went first. What is saved now is what is on."""
        self.do_off(None)
        return {"ok": True, "worn": {}, "picked": [], "ended": True}

    def save(self, moved, expected):
        """One write for everything. The try stays on until the saved bar takes over."""
        def change(saved):
            if any(([saved[k]] if k in saved else []) != v for k, v in expected.items()):
                raise Problem(CHANGED)
            for key, value in moved.items():
                if value:
                    saved[key] = value[0]
                else:
                    saved.pop(key, None)

        LAYER["edit_local"](self.local, change)
        with self.resetting(moved):
            subprocess.run([str(TOP / "hooks/deck"), str(self.deck)], stdin=subprocess.DEVNULL, check=False,
                           env=os.environ | {"TS_SAVED": "1"})
        return self.do_off(None)

    def do_keep(self, _):
        if self.stamps() != self.seen:
            self.do_off(None)
            raise Problem(CHANGED)
        after = self.moved(self.outfit)
        before = {k: [self.saved[k]] if k in self.saved else [] for k in after}
        return self.save(after, before) | {"receipt": {"before": before, "after": after}}

    def do_undo(self, receipt):
        return self.save(receipt["before"], receipt["after"])


def guard(fit):
    """Start the second process. -> a function that tells it whether something is on."""
    hear, say = os.pipe()
    if os.fork():
        os.close(hear)
        return lambda on: os.write(say, b"1" if on else b"0")
    os.setsid()
    os.close(say)
    for fd in (0, 1):
        os.close(fd)
    last = b"0"
    while heard := os.read(hear, 64):
        last = heard[-1:]
    if last == b"1":
        fit.on = True
        fit.tell = lambda on: None
        fit.home()
    os._exit(0)


def main():
    out = os.dup(1)
    os.dup2(2, 1)      # saving prints; the answers keep a line of their own
    os.set_inheritable(out, False)

    def say(reply):
        os.write(out, (json.dumps(reply) + "\n").encode())

    fit = Fitting()
    fit.tell = guard(fit)

    def answer(line):
        try:
            (word, what), = json.loads(line).items()
            if word not in ("hello", "wear", "peek", "unset", "play", "copies", "off", "keep", "undo"):
                raise Problem("Unknown word " + word)
            return {"ok": True} | getattr(fit, "do_" + word)(what) | {"spots": fit.spots}
        except (ValueError, KeyError, OSError) as error:
            return {"ok": False, "error": str(error)}

    heard = b""
    while True:
        if not select.select([0], [], [], LOOK if fit.on else None)[0]:
            if fit.stamps() != fit.seen:
                say(fit.ended())
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            fit.home()
            return
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))


if __name__ == "__main__":
    main()
