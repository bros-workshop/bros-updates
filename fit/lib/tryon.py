"""Trying the pointer on, for Studio's Cursor page (the line protocol is in studio/README.md, "Trying on").

A try is the saved settings with the changes on top, turned into a pointer the way a save would. It is drawn aside,
under a name of its own, and only the compositor is told: no file, no GTK setting and no installed pointer changes
before `keep`. What was drawn goes into Fit's cache afterwards, so keeping it, or trying it again, takes no time.

A second process holds a pipe from this one. When this one is gone, however it went, that one puts the saved pointer back.
"""
from argparse import Namespace
import copy
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import subprocess
import sys
import time

FIT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(FIT / "cursors"), str(FIT / "lib"), str(FIT.parent / "longboard/lib")]
import fitdeck  # noqa: E402
import floppy  # noqa: E402
import looks  # noqa: E402
import make  # noqa: E402
import naming  # noqa: E402
import theme_cache  # noqa: E402
from longboard import cli, deck as deckmod, env, hypr, optin  # noqa: E402

NOT_LIVE = "Changes here are saved without trying them on."
CHANGED = "Something else changed the pointer meanwhile."
LATER = "The floppy pointer starts at your next sign-in."
CALM = "Less motion is on, so this pointer stays stiff."
STUCK = "This pointer theme shows no place to bend, so it stays stiff."
LINK = "HyprBro-Trying-"
STAMP = ".hyprbro-fit-stamp"
PAUSE = .1    # a slider on the move is not drawn at every step
LOOK = .5     # how often saved settings are checked while something is on


class Problem(ValueError):
    pass


def field(layer, key):
    return (layer.get("cursor") or {}).get(key)


class Fitting:
    def __init__(self):
        self.icons = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "icons"
        cache = Path(os.environ.setdefault("HYPRBRO_FIT_THEME_CACHE", str(
            Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/tmp/fit/themes")))
        self.room = cache.parent / "trying" / str(os.getpid())
        page = json.loads((FIT / "customize/fit.json").read_text())
        self.defaults = {o["key"]: o.get("default") for s in page["sections"] for o in s["options"] if o.get("try_on") is not False}
        self.tell = lambda worn: None
        self.on = self.want = self.job = self.due = None
        self.hangs = None    # what the desktop was last told of the floppy pointer
        self.fresh()

    # ---- the saved settings, and the outfit on top of them
    def stamps(self):
        """The files that decide the saved pointer. A ride, a save and a power level all write one of them."""
        found = []
        for path in (env.overrides_file(), env.state_dir() / "deck.json", env.state_dir() / "send"):
            try:
                found.append(path.stat().st_mtime_ns)
            except OSError:
                found.append(None)
        return found

    def fresh(self):
        self.seen = self.stamps()
        self.name = cli.riding_now()
        if not self.name:
            raise Problem("Ride a Deck first.")
        self.overrides = deckmod.read_overrides()
        self.changes, self.picked = {}, []
        self.before = self.view(self.deck())

    def layers(self):
        out = copy.deepcopy(self.overrides)
        for key, value in self.changes.items():
            if value is None:
                deckmod.unset_path(out["all"], "cursor." + key)
            else:
                deckmod.set_path(out["all"], "cursor." + key, value)
        return out

    def deck(self):
        return deckmod.resolve(self.name, overrides=self.layers())

    def deck_saved(self):
        return deckmod.resolve(self.name, overrides=self.overrides)

    def view(self, deck):
        return {key: default if field(deck, key) is None else field(deck, key) for key, default in self.defaults.items()}

    def change(self, key, value):
        if key not in self.defaults:
            raise Problem(f"no setting {key!r} here")
        if key == "look" and value == "deck-default":
            value = None
        # Its saved value again is no change: it stays stored exactly as it was.
        if value == field(self.overrides["all"], key) or value == self.before[key] and field(self.overrides["all"], key) is None:
            self.changes.pop(key, None)
        else:
            self.changes[key] = value
        self.picked = [k for k in self.picked if k != key] + [key]

    # ---- the pointer
    def pointer(self, deck):
        """-> what Fit would show for this Deck: its theme, size, stamp and record."""
        try:
            level = (env.state_dir() / "send").read_text().strip() or "full-send"
        except OSError:
            level = "full-send"
        anim = make.anim_for(deck, level)
        target = looks.target(deck, anim)
        size = naming.cursor_size_policy(deck)[0]
        if target["foreign"]:
            return {"theme": target["theme"], "size": size, "level": level, "stamp": "", "art": ""}
        record = make.record_of(deck, target, anim)
        return {"theme": target["theme"], "size": size, "level": level, "stamp": naming.stamp(record),
                "art": [record["art"], record["variant"], record["hand"]]}

    def installed(self, want):
        try:
            folder = self.icons / want["theme"]
            return not want["stamp"] or (folder / STAMP).read_text().strip() == want["stamp"] and naming.usable(folder)
        except OSError:
            return False

    def ask(self, words):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(3)
            sock.connect(str(Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "hypr" / hypr.target_sig() / ".socket.sock"))
            sock.sendall(words.encode())
            with sock.makefile("rb") as reply:
                return reply.read().decode(errors="replace").strip()

    def show(self, theme, size):
        (env.state_dir() / "fit/ride-pointer").unlink(missing_ok=True)
        answer = self.ask(f"/setcursor {theme} {size}")
        if answer != "ok":
            raise OSError(answer)

    def hang(self, deck):
        """The motion is a number the compositor holds. -> why a floppy pointer stays stiff, if it does."""
        code = floppy.code(deck, optin.less_motion())
        if code != (self.hangs or ""):
            if self.ask("/eval " + floppy.lua(code, 'error("not here")')) != "ok":
                return LATER
            self.hangs = code
        if not floppy.on(deck):
            return ""
        return CALM if not code else "" if self.ask("/eval " + floppy.STUCK) == "ok" else STUCK

    def put_on(self, deck):
        self.tell(True)
        want = self.pointer(deck)
        if want == self.want:    # it is on, or on its way
            return
        self.stop()
        self.want = want
        link = self.icons / (LINK + want["stamp"])
        if self.installed(want):
            self.wear_theme(want["theme"], want)
        elif link.is_symlink() and link.exists():
            self.wear_theme(link.name, want)
        else:
            # Another size of what is on needs no waiting: the compositor scales it, moving as it was, until the sharp
            # one is drawn.
            scaled = self.on["art"] == want["art"]
            if scaled:
                self.show(self.on["shown"], want["size"])
            self.mode = "target" if scaled else "quick"
            self.due = time.monotonic() + PAUSE
            self.drawing = deck

    def wear_theme(self, theme, want):
        self.show(theme, want["size"])
        self.on = want | {"shown": theme}
        for link in self.links():
            if link.name != theme:
                link.unlink(missing_ok=True)

    def links(self):
        return [p for p in self.icons.glob(LINK + "*") if p.is_symlink()]

    def draw(self):
        """Draw what is wanted in a room of our own: the still pointer first, then the moving one (make.py). `drawn`
        hears when it is there."""
        self.due = None
        self.said = b""
        self.room.mkdir(parents=True, exist_ok=True)
        deck = self.room / "deck.json"
        deck.write_text(json.dumps(self.drawing))
        self.job = subprocess.Popen([sys.executable, "-B", str(FIT / "cursors/make.py"), "ensure", "--mode", self.mode, "--deck", str(deck),
                                     "--level", self.want["level"], "--icons", str(self.room)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, start_new_session=True,
                                    env=os.environ | {"OPENBLAS_NUM_THREADS": "1", "TMPDIR": str(self.room)})

    def drawn(self):
        job, self.job = self.job, None
        said = dict(line.split(b" ") for line in self.said.splitlines() if b" " in line)
        job.stdout.close()
        name = (said.get(b"target") or said.get(b"standin") or b"").decode()
        if job.wait() or not name:
            return
        link = self.icons / (LINK + self.want["stamp"] + ("" if name == self.want["theme"] else "-first"))
        self.icons.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(self.room / name)
        self.wear_theme(link.name, self.want)
        if b"target" not in said:
            self.mode = "target"
            self.draw()

    def stop(self):
        """A newer wish: what is being drawn is not needed."""
        self.due = None
        if self.job:
            os.killpg(self.job.pid, signal.SIGKILL)
            self.job.wait()
            self.job.stdout.close()
            self.job = None

    def home(self):
        """Nothing is worn: the saved pointer, and nothing of ours left behind."""
        self.stop()
        if self.hangs is not None:
            self.hang(self.deck())
            self.hangs = None
        if self.on or self.room.exists():
            saved = self.pointer(self.deck())
            still = saved["theme"] if make.complete(self.icons, saved["theme"]) or not saved["stamp"] else looks.target(self.deck(), "still")["theme"]
            self.show(still, saved["size"])
        self.on = self.want = None
        for link in self.links():
            link.unlink(missing_ok=True)
        if self.room.exists():
            for drawn in [p for p in self.room.iterdir() if (p / STAMP).is_file()]:
                theme_cache._park(theme_cache._cache("cursors"), drawn, "cursors", settled=False)
            shutil.rmtree(self.room, ignore_errors=True)
        self.tell(False)

    # ---- what Studio says
    def do_hello(self, _):
        self.fresh()
        live = env.live_allowed() and hypr.target_sig() and not env.bailed()
        return {"live": True} if live else {"live": False, "why": NOT_LIVE}

    def do_wear(self, values):
        if not self.picked:
            self.fresh()
        wrong = []
        for key, value in values.items():
            try:
                self.change(key, value)
            except Problem as error:
                wrong.append(str(error))
        deck = self.deck()
        now = self.view(deck)
        self.picked = [k for k in self.picked if k in self.changes]
        if self.changes and not self.on:      # what is on until the first change is drawn
            saved = self.pointer(self.deck_saved())
            self.on, self.want = saved | {"shown": saved["theme"]}, saved
            self.hangs = floppy.code(self.deck_saved(), optin.less_motion())
        try:
            self.put_on(deck) if self.changes else self.home()
            stiff = self.hang(deck) if self.changes else ""
        except OSError:
            self.do_off(None)
            return {"live": False, "why": NOT_LIVE}
        worn = {k: {"saved": self.before[k], "now": now[k]} for k in now if now[k] != self.before[k] or k in self.changes}
        wrong += [stiff] if stiff and self.changes.keys() & {"floppy", "floppiness"} else []
        return {"live": True, "worn": worn, "picked": self.picked} | ({"ok": False, "error": wrong[0]} if wrong else {})

    def do_off(self, _):
        self.fresh()
        self.home()
        return {"worn": {}, "picked": []}

    def ended(self):
        """Something else went first. What is saved now is what is on."""
        self.do_off(None)
        return {"ok": True, "worn": {}, "picked": [], "ended": True}

    def save(self, values, clear):
        """One write for everything. The try stays on until the saved pointer takes over."""
        if cli.save_values(Namespace(all=True, deck=None, no_apply=True), values, clear=clear):
            raise Problem("Could not save these settings.")
        self.fresh()
        self.home()
        subprocess.run([str(FIT / "lib/cursorcli"), "apply"], stdin=subprocess.DEVNULL, check=False)
        self.fresh()

    def do_keep(self, _):
        if self.stamps() != self.seen:
            self.do_off(None)
            raise Problem(CHANGED)
        before = {k: field(self.overrides["all"], k) for k in self.changes}
        receipt = {"before": before, "after": dict(self.changes)}
        self.put(self.changes)
        return {"worn": {}, "picked": [], "receipt": receipt}

    def do_undo(self, receipt):
        layer = deckmod.read_overrides()["all"]
        if any(field(layer, k) != v for k, v in receipt["after"].items()):
            raise Problem("The pointer changed since, so there is nothing to undo.")
        self.put(receipt["before"])
        return {"worn": {}, "picked": []}

    def put(self, values):
        self.save({"cursor." + k: v for k, v in values.items() if v is not None}, ["cursor." + k for k, v in values.items() if v is None])


def guard(fit):
    """Start the second process. -> a function that tells it whether something is on."""
    hear, say = os.pipe()
    if os.fork():
        os.close(hear)
        return lambda worn: os.write(say, b"1" if worn else b"0")
    os.setsid()
    os.close(say)
    for fd in (0, 1):
        os.close(fd)
    last = b"0"
    while heard := os.read(hear, 64):
        last = heard[-1:]
    if last == b"1":
        fit.on, fit.hangs = True, "anything"
        try:
            fit.do_off(None)
        except (OSError, ValueError):
            pass
    os._exit(0)


def main():
    out = os.dup(1)
    os.dup2(2, 1)      # saving prints; the answers keep a line of their own
    os.set_inheritable(out, False)
    env.require_sane_env("bro cursor")

    def say(reply):
        os.write(out, (json.dumps(reply) + "\n").encode())

    fit = Fitting()
    fit.tell = guard(fit)

    def answer(line):
        try:
            (word, what), = json.loads(line).items()
            if word not in ("hello", "wear", "off", "keep", "undo"):
                raise Problem("Unknown word " + word)
            return {"ok": True} | getattr(fit, "do_" + word)(what)
        except (ValueError, KeyError, OSError, deckmod.DeckError) as error:
            return {"ok": False, "error": str(error)}

    heard = b""
    while True:
        wait = max(0, fit.due - time.monotonic()) if fit.due else LOOK if fit.changes else None
        ready = select.select([0] + ([fit.job.stdout] if fit.job else []), [], [], wait)[0]
        if fit.job and fit.job.stdout in ready:
            more = os.read(fit.job.stdout.fileno(), 4096)
            fit.said += more
            if not more:
                fit.drawn()
        if fit.due and time.monotonic() >= fit.due:
            fit.draw()
        if fit.changes and fit.stamps() != fit.seen:
            say(fit.ended())
        if 0 not in ready:
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            if fit.changes:
                fit.do_off(None)
            return 0
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))


if __name__ == "__main__":
    sys.exit(main())
