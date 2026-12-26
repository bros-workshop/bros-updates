"""Trying a wallpaper on, for Studio's Background page (the line protocol is in studio/README.md, "Trying on").

A try is the saved settings with the changes on top, resolved the way a save would. The picture goes to the shell, which
fades it in as it always does. A set goes to the compositor, held there by core/lib/trial.lua, so every desktop has its
own picture and all of it goes back when this process does. No setting is written before `keep`.

The shell remembers the picture it was told, so a second process holds a pipe from this one: when this one is gone,
however it went, that one puts back what was showing. After a power cut the next sign-in does (noctalia.pending).
"""
import copy
import json
import os
import select
import sys

from . import cli, deck as deckmod, env, library, noctalia, store, wall_history, wallcli, walls
from .tryon import Desktop, NO_HALFPIPE as NOT_LIVE, Problem

CHANGED = "Something else changed the wallpaper meanwhile."
FILL = "noctalia.wallpaper_fill"
KEYS = (*wall_history.PICTURE, FILL)
PICTURE, MODE = "wallpaper.deck", "wallpapers.mode"
ORDERS = {"wallpapers.continuation": "continuation", "wallpapers.variants": "variants"}
SET, SET_FIT = "plugin.kickflip.wallpapers", "plugin.kickflip.wallpaper_fit"
LOOK = .5     # how often the saved settings are checked while something is on


def stored(layer):
    found = {}
    for key in KEYS:
        try:
            found[key] = deckmod.get_path(layer, key)
        except KeyError:
            pass
    return found


def show(pictures):
    """{connector: file} to the shell. "" is the picture for every screen."""
    every = pictures.get("")
    if every and all(file == every for file in pictures.values()):
        return walls.set_wallpaper(None, every)      # one change, so every screen fades together
    return all([walls.set_wallpaper(name or None, file) for name, file in sorted(pictures.items()) if file])


def put_back(before):
    """What was showing, from the record made before the first try. Both processes can do this."""
    show(before["pictures"])
    if before["fill"]:
        noctalia.msg("config-set", "wallpaper.fill_mode", before["fill"])
        if not before["borrowed"]:
            noctalia.borrow("fill_mode", None)
    if not before["held"]:
        colors = noctalia.release_colors()
        if colors.get("source") == "wallpaper":
            noctalia.msg("color-scheme-set", "wallpaper", colors.get("name") or "m3-tonal-spot")
    noctalia._remember_pending(before["pending"])
    walls.nudge_follower()


class Fitting:
    def __init__(self):
        self.desktop = Desktop()
        self.tell = lambda before: None
        self.before = None         # what was showing, while something is on
        self.pool = None
        self.fresh()

    # ---- the saved settings, and the outfit on top of them
    def stamps(self):
        """A ride and a save both write one of these."""
        found = []
        for path in (env.overrides_file(), env.deck_file()):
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
        self.follow = library.follow_deck()
        self.changes, self.picked = {}, []
        self.deck = deckmod.resolve(self.name, overrides=self.overrides)

    def items(self, ref=None):
        if self.pool is None or ref and not any(it["id"] == ref for it in self.pool):
            self.pool = library.items()
        return self.pool

    def layers(self):
        out = copy.deepcopy(self.overrides)
        out.setdefault("all", {})
        out.setdefault("decks", {})
        if (ref := self.changes.get(PICTURE)) is not None:
            item = library.find(ref, self.items(ref))
            if not item:
                raise Problem("That picture is gone.")
            out = library.pick_overrides(out, item, self.name, self.follow)
        layer = out["decks"].setdefault(self.name, {}) if self.follow else out["all"]
        for key, value in self.changes.items():
            where = out["decks"].setdefault(self.name, {}) if key == FILL else layer
            if key == PICTURE:
                if value is None:                    # the Deck's own art again
                    for path in wall_history.PICTURE:
                        deckmod.unset_path(layer, path)
            elif value is None:
                deckmod.unset_path(where, key)
            else:
                deckmod.set_path(where, key, copy.deepcopy(value))
        if not out["decks"].get(self.name):
            out["decks"].pop(self.name, None)
        return out

    def view(self, deck):
        sets = deck.get("wallpapers") or {}
        return {PICTURE: self.showing(deck), MODE: sets.get("mode", "single"),
                FILL: (deck.get("noctalia") or {}).get("wallpaper_fill", "keep"),
                **{key: sets.get(mode) or [] for key, mode in ORDERS.items()}}

    def showing(self, deck):
        """The library's own name for the picture or the set this Deck shows."""
        files = deckmod.wallpaper_set(deck)
        try:
            want = [store.digest(file) for file in files]
        except OSError:
            return None
        for it in self.items():
            if [store.digest(p) for p in it.get("files") or [it["file"]]] == want:
                return it["id"]
        return None

    def change(self, key, value):
        if key not in (PICTURE, FILL, MODE, *ORDERS):
            raise Problem(f"no setting {key!r} here")
        if key == PICTURE:       # a picture or a set brings its own mode
            for other in (MODE, *ORDERS):
                self.changes.pop(other, None)
        self.changes[key] = value
        self.picked = [k for k in self.picked if k != key and k in self.changes] + [key]

    # ---- the real thing
    def look(self, deck):
        """What the shell and the compositor are told for this Deck."""
        # A pick made by hand shows, even on a Deck that leaves the wallpaper alone.
        deck = store.stabilize_deck(copy.deepcopy(deck))      # the files a save would name, so keeping it changes nothing
        state = walls.build(deck) | {"set_wallpaper": True}
        fill = (deck.get("noctalia") or {}).get("wallpaper_fill", "keep")
        several = state["mode"] != "single" and len(state["cycle"]) > 1
        cycle = state["cycle"]
        if several and state["rule"] == "first":
            cycle = [f"{i + 1}={p}" for i, p in enumerate(cycle)] + [cycle[0]]
        pictures = walls.desired(state, walls.hypr_monitors()) if several else {}
        return {"pictures": pictures or {"": state["cycle"][0] if several else state["fallback"]},
                "fill": "" if fill == "keep" else fill,
                "compositor": {SET: ";".join(cycle) if several else "",
                               SET_FIT: {"fit": "contain", "stretch": "stretch"}.get(fill, "cover")}}

    def record(self):
        """What is showing now, before the first try."""
        pictures = {}
        for name in ["", *(screen["name"] for screen in walls.hypr_monitors())]:
            ok, file = noctalia.msg("wallpaper-get", *([name] if name else []))
            if ok and file:
                pictures[name] = file
        ok, fill = noctalia.msg("config-get", "wallpaper.fill_mode")
        return {"pictures": pictures, "fill": fill if ok else "", "borrowed": "fill_mode" in noctalia.borrowed(),
                "held": noctalia.held(), "pending": noctalia.unheard()}

    def put_on(self, deck):
        if not self.before:
            self.before = self.record()
            self.tell(self.before)
            noctalia._remember_pending("missed")
            noctalia.hold_colors(keeper=os.getpid())
        want = self.look(deck)
        plain = self.look(self.deck)
        if want["fill"] and self.before["fill"]:
            noctalia.borrow("fill_mode", self.before["fill"])
        fill = noctalia._toml_val(want["fill"]) if want["fill"] else self.before["fill"]
        if fill:
            noctalia.msg("config-set", "wallpaper.fill_mode", fill)
        if not show(want["pictures"]):
            raise OSError("the shell did not take the picture")
        if self.desktop.usable():
            values = {k: v for k, v in want["compositor"].items() if v != plain["compositor"][k]}
            text = ", ".join(f"[{json.dumps(k)}] = {json.dumps(v)}" for k, v in values.items())
            if (values or self.desktop.held) and not self.desktop.tell(f"t.wear({self.desktop.round}, {{ {text} }}, false)"):
                raise Problem(CHANGED)

    def home(self):
        """Nothing is worn: what was showing, and nothing of ours left behind."""
        self.rest()
        if self.before:
            before, self.before = self.before, None
            put_back(before)
            self.tell(None)

    def rest(self):
        if self.desktop.held:
            self.desktop.rest()

    # ---- what Studio says
    def do_hello(self, _):
        self.fresh()
        return {"live": True} if env.live_allowed() and noctalia.running() else {"live": False, "why": NOT_LIVE}

    def do_wear(self, values):
        if not self.picked:
            self.fresh()
        wrong = []
        saved = self.view(self.deck)
        for key, value in values.items():
            before = dict(self.changes), list(self.picked)
            try:
                self.change(key, value)
                self.layers()
            except (Problem, OSError) as error:
                self.changes, self.picked = before
                wrong.append(str(error))
        deck = deckmod.resolve(self.name, overrides=self.layers())
        now = self.view(deck)
        # Its saved value again is no change: it stays stored exactly as it was.
        if all(now[k] == saved[k] for k in now):
            self.changes, self.picked = {}, []
        self.picked = [k for k in self.picked if now[k] != saved[k]]
        try:
            self.put_on(deck) if self.changes else self.home()
        except OSError:
            self.do_off(None)
            return {"live": False, "why": NOT_LIVE}
        except Problem:
            self.do_off(None)
            raise
        worn = {k: {"saved": saved[k], "now": now[k]} for k in now if now[k] != saved[k]}
        return {"live": True, "worn": worn, "picked": self.picked} | ({"ok": False, "error": wrong[0]} if wrong else {})

    def do_off(self, _):
        self.home()
        self.fresh()
        return {"worn": {}, "picked": []}

    def ended(self):
        """Something else went first: a Deck, or a save. It could not color the shell while the colors were held."""
        self.rest()
        before, self.before = self.before, None
        self.fresh()
        noctalia.release_colors()
        pictures, colors = noctalia._messages(store.stabilize_deck(copy.deepcopy(self.deck)), [])
        if not pictures and before:
            show(before["pictures"])
        sent = all([noctalia._send(call, []) for call in pictures + colors])
        sent &= noctalia._apply_preferences(noctalia.wanted(self.deck).get("wallpaper", {}), [])
        if sent and noctalia.missed():
            noctalia._remember_pending("later" if before and before["pending"] else "")
        walls.nudge_follower()
        self.tell(None)
        return {"ok": True, "worn": {}, "picked": [], "ended": True}

    def save(self, overrides):
        """One write for everything. What is on stays on until the saved picture takes over, which is the same one."""
        before, self.before = self.before, None
        noctalia.release_colors()
        noctalia._remember_pending("missed")       # the shell is told all of it, whatever it has heard before
        was = deckmod.read_overrides()
        config = library.load_cfg()
        old, new = (wall_history.snapshot("picture", self.name, layers, config) for layers in (was, overrides))
        self.desktop.over()
        failed = wallcli.save_and_apply(overrides, was, "set" if old != new else "")
        self.rest()
        if failed:
            if before:
                put_back(before)
            self.tell(None)
            self.fresh()
            raise Problem("Could not save the wallpaper.")
        self.fresh()
        self.tell(None)
        return before

    def do_keep(self, _):
        if self.stamps() != self.seen:
            self.do_off(None)
            raise Problem(CHANGED)
        after = self.layers()
        name, was = self.name, self.overrides
        before = self.save(after)
        parts = lambda layers: {"all": stored(layers.get("all") or {}), "deck": stored(layers["decks"].get(name) or {})}
        return {"worn": {}, "picked": [], "receipt": {"deck": name, "before": parts(was), "after": parts(after),
                                                      "showed": before["pictures"] if before else {}}}

    def do_undo(self, receipt):
        self.home()
        name, layers = receipt["deck"], deckmod.read_overrides()
        now = {"all": stored(layers.get("all") or {}), "deck": stored(layers["decks"].get(name) or {})}
        if cli.riding_now() != name or now != receipt["after"]:
            raise Problem("The wallpaper changed since, so there is nothing to undo.")
        for part, layer in (("all", layers.setdefault("all", {})), ("deck", layers["decks"].setdefault(name, {}))):
            for key in KEYS:
                deckmod.unset_path(layer, key)
            for key, value in receipt["before"][part].items():
                deckmod.set_path(layer, key, value)
        if not layers["decks"][name]:
            layers["decks"].pop(name)
        self.save(layers)
        if not (self.deck.get("noctalia") or {}).get("set_wallpaper", True):
            show(receipt["showed"])
        return {"worn": {}, "picked": []}


def guard():
    """Start the second process. -> a function that gives it what to put back, or None when nothing is on."""
    hear, say = os.pipe()
    if os.fork():
        os.close(hear)
        return lambda before: os.write(say, (json.dumps(before) + "\n").encode())
    os.setsid()
    os.close(say)
    quiet = os.open(os.devnull, os.O_RDWR)
    for fd in range(3):
        os.dup2(quiet, fd)
    said = b""
    while part := os.read(hear, 65536):
        said = (said + part).split(b"\n")
        said = b"\n".join(said[-2:])       # the last whole line, and what has come of the next
    try:
        before = json.loads(said.split(b"\n")[0] or b"null")
        if before:
            put_back(before)
    finally:
        os._exit(0)


def main():
    out = os.dup(1)
    os.dup2(2, 1)      # saving prints; the answers keep a line of their own
    os.set_inheritable(out, False)
    env.require_sane_env("bro wallpaper")
    noctalia.PATIENCE = 30.0      # both processes: giving up early would lose the colors, or what was showing

    def say(reply):
        os.write(out, (json.dumps(reply) + "\n").encode())

    tell = guard()
    fit = Fitting()
    fit.tell = tell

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
        events = fit.desktop.events
        ready = select.select([0] + ([events] if events else []), [], [], LOOK if fit.before else None)[0]
        if events in ready and fit.desktop.news() and fit.before:
            say(fit.ended())
        if fit.before and fit.stamps() != fit.seen:
            say(fit.ended())
        if 0 not in ready:
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            fit.home()
            return 0
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))
