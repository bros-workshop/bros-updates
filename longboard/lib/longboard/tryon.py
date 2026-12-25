"""Trying window settings on, for Studio (the line protocol is in studio/README.md, "Trying on").

One helper serves three pages: the window style page, Drip and Kickflip. All three are settings of the riding Deck that
end up as values in the compositor, so a trial is the Deck with the changes on top, turned into those values the way a
save would, and only what differs is sent. The compositor holds it (core/lib/trial.lua) and drops it by itself when
this process is gone. Nothing is written before `keep`.
"""
import copy
import importlib.util
import json
import math
import os
import re
import select
import socket
import sys
from argparse import Namespace
from pathlib import Path

from . import cli, colors, deck as deckmod, env, hypr, looks

NO_HALFPIPE = "Changes here are saved without trying them on."
CHANGED = "Something else changed these settings meanwhile."
OVER = "trial: over"
SAMPLE = "Studio sample"
CLEAR = object()


class Problem(ValueError):
    pass


def component(name):
    """Drip's and Kickflip's own settings code. Each page's rules stay with their owner."""
    path = env.ROOT / name / "settings.py"
    spec = importlib.util.spec_from_file_location(f"bros_{name}_settings", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def power():
    """The power level each part follows, and how strong the machine is."""
    try:
        level = (env.state_dir() / "send").read_text().strip() or "full-send"
    except OSError:
        level = "full-send"
    try:
        tier = json.loads((env.state_dir() / "rig.json").read_text()).get("tier") or "solid"
    except (OSError, ValueError):
        tier = "solid"
    return level, tier


# ------------------------------------------------------------------------------------ the three pages
class Windows:
    file = "longboard/customize/windows.json"

    def __init__(self):
        sys.path.append(str(env.ROOT / "send/lib"))
        try:
            from send import config, hyprfx, state
            self.send = hyprfx, config.load()[0], state
        except ImportError:
            self.send = None

    def facts(self, deck, overrides):
        return lambda key: None if stored(deck, key) is CLEAR else stored(deck, key)

    def paths(self, key):
        group = key.removeprefix("_resolved.looks.")
        return [f"window.{field}" for field in sorted(looks.fields(group))] if group != key else [key]

    def saves(self, key, value, facts):
        group = key.removeprefix("_resolved.looks.")
        if group != key:
            if value not in looks.PRESETS[group]:
                raise Problem(f"choose one of {', '.join(looks.PRESETS[group])}")
            return {f"window.{field}": v for field, v in looks.PRESETS[group][value].items()} or None
        if isinstance(value, str) and key in ("window.border_colors", "window.glow_colors"):
            value = [color.strip() for color in value.split(",") if color.strip()] or None
        for color in value if isinstance(value, list) else [value] if isinstance(value, str) else []:
            if key.endswith(("colors", "color", "_inactive")) or ".groupbar." in key:
                colors.hypr(color)
        return {key: value}

    def level(self):
        return (self.send[2].read_json().get("components") or {}).get("send") or self.send[2].read_level()

    def native(self, deck, overrides):
        level = power()[0]
        window = deck["window"]
        values = dict(hypr.settings(deck))
        # Pacer turns the border. Its own hook writes these three (pacer/hooks/install).
        share = {"chill": 2, "locked-in": 4}.get(level, 1)
        period = float(window["border_period"])
        values |= {"plugin.pacer.enabled": period > 0, "plugin.pacer.border_fps": max(2, math.ceil(window["border_fps"] / share))}
        if self.send:
            hyprfx, config, _ = self.send
            knobs = hyprfx.values(deck, self.level(), config)[0]
            for knob, key in hyprfx.HYPR_KEYS.items():
                value = knobs[knob]
                values[key] = hyprfx.BLUR_VARIANTS.get(value, 0) if knob == "blur_variant" else value
            values["animations.enabled"] = knobs["animations"] != "off"
        for key, value in values.items():
            if isinstance(value, int) and not isinstance(value, bool) and key in FLOATS:
                values[key] = float(value)
        return values

    def stands(self, deck):
        """The colors a blank list stands for."""
        found = deckmod.effective_colors(deck)
        return {"window.border_colors": found["border"], "window.glow_colors": found["glow"]}

    def motion(self, deck):
        """How windows move is not a value but a list of calls: leaf -> arguments."""
        found = {arg["leaf"]: arg for arg in hypr.animations(deck)[1]}
        if self.send:
            hyprfx, config, _ = self.send
            lines = hyprfx.animation_lines(deck, hyprfx.values(deck, self.level(), config)[0]["animations"])
            return "\n".join(lines), found
        return "\n".join(hypr.animation_lines(deck)), found


FLOATS = {"decoration.active_opacity", "decoration.inactive_opacity", "plugin.pacer.border_period"}


class Part:
    """Drip or Kickflip: settings of the Deck under one name, and one module that reads them."""
    motion = stands = None

    def __init__(self, name):
        self.name, self.file, self.owner = name, f"{name}/customize/{name}.json", component(name)

    def native(self, deck, overrides):
        level, tier = power()
        return self.owner.plugin_values(self.settings(deck, overrides), level, tier)


class Drip(Part):
    def settings(self, deck, overrides):
        return self.owner.resolved(data=deck, overrides=overrides)

    def facts(self, deck, overrides):
        return self.owner.view(self.settings(deck, overrides)).get

    def paths(self, key):
        return ["drip." + self.owner.stored_key(key)]

    def saves(self, key, value, facts):
        saving = self.owner.stored(key, value, facts)
        return {"drip." + saving[0]: saving[1]} if saving else {}


class Kickflip(Part):
    def settings(self, deck, overrides):
        return self.owner.chosen(deck)

    def facts(self, deck, overrides):
        return self.settings(deck, overrides).get

    def paths(self, key):
        return ["kickflip." + key]

    def saves(self, key, value, facts):
        return {"kickflip." + key: self.owner.set_value(key, json.dumps(value))}


PAGES = {"windows": Windows, "drip": lambda: Drip("drip"), "kickflip": lambda: Kickflip("kickflip")}


# ------------------------------------------------------------------------------------ the compositor
class Desktop:
    """The running compositor, and the table there that holds the trial."""

    def __init__(self):
        self.sig = hypr.target_sig()
        self.dir = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "hypr" / (self.sig or "none")
        self.token = f"{os.getpid()}-{os.urandom(4).hex()}"
        self.events, self.heard, self.held, self.round = None, b"", False, 1

    def ask(self, code):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(3)
            sock.connect(str(self.dir / ".socket.sock"))
            sock.sendall(b"/eval " + code.encode())
            with sock.makefile("rb") as reply:
                return reply.read().decode(errors="replace").strip()

    def usable(self):
        """Halfpipe, with its loader in the ordinary state."""
        if not env.live_allowed() or not self.sig:
            return False
        try:
            return self.ask('if not hl.deck or not HyprBro or HyprBro.status.bailed then error("no", 0) end') == "ok"
        except OSError:
            return False

    def hold(self):
        if self.held:
            return
        self.leave()
        self.events = socket.socket(socket.AF_UNIX)
        self.events.settimeout(3)
        self.events.connect(str(self.dir / ".socket2.sock"))
        self.heard = b""
        stat = Path("/proc/self/stat").read_text()
        who = {"token": self.token, "pid": str(os.getpid()), "born": stat[stat.rindex(")") + 2:].split()[19]}
        text = (env.ROOT / "core/lib/trial.lua").read_text()
        answer = self.ask(f"local who = {hypr.lua(who)}\n{text}")
        if answer != "ok":
            raise OSError(answer)
        self.held = True

    def tell(self, call):
        """One call on the table. False = the trial it belongs to is over."""
        self.hold()
        answer = self.ask(f'local t = rawget(_G, "BrosTrial") if not t or t.token ~= "{self.token}" then '
                          f'error("{OVER}", 0) end {call}')
        if OVER in answer:
            self.over()
            return False
        if answer != "ok":
            raise Problem(answer.removeprefix("error: "))
        return True

    def over(self):
        self.round += 1

    def rest(self):
        """Nothing is worn. The next change starts a new trial."""
        if self.held and self.tell("t.off(true)"):
            self.round += 1
        return True

    def leave(self):
        if self.events:
            self.events.close()
        self.events, self.held = None, False

    def news(self):
        """Did something else end the trial? A reload took the whole table with it."""
        try:
            chunk = self.events.recv(65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.leave()
            self.over()
            return True
        *lines, self.heard = (self.heard + chunk).split(b"\n")
        ended = False
        for line in lines:
            if line == f"custom>>bros-trial-over {self.token} {self.round}".encode():
                self.over()
                ended = True
            elif line.startswith(b"configreloaded>>") and self.held:
                there = self.ask(f'if (rawget(_G, "BrosTrial") or {{}}).token ~= "{self.token}" then error("no", 0) end')
                if there != "ok":
                    self.held = False
                    self.over()
                    ended = True
        return ended


# ------------------------------------------------------------------------------------ the outfit
class Fitting:
    def __init__(self, page, say=print):
        self.say = say
        self.page = PAGES[page]()
        sections = json.loads((env.ROOT / self.page.file).read_text())["sections"]
        self.reads = {o["key"]: o.get("read_key") or o["key"] for s in sections for o in s["options"]}
        self.desktop = Desktop()
        self.stage, self.rule = None, ""
        self.moves, self.moved_leaves = {}, set()
        self.fresh()

    # ---- the saved settings, and the outfit on top of them
    def fresh(self):
        """Nothing is worn. Read what is saved."""
        self.name = cli.riding_now()
        if not self.name:
            raise Problem("Ride a Deck first.")
        self.overrides = deckmod.read_overrides()
        self.deck = deckmod.resolve(self.name, overrides=self.overrides)
        self.sets, self.clears, self.picked = {}, set(), []
        self.without = {}
        self.before = self.view(self.deck, self.overrides)
        self.plain = self.page.native(self.deck, self.overrides)

    def view(self, deck, overrides):
        facts = self.page.facts(deck, overrides)
        return {key: facts(read) for key, read in self.reads.items()}

    def layer(self):
        """What would be saved."""
        out = copy.deepcopy(self.overrides)
        mine = out["decks"].setdefault(self.name, {})
        for path in self.clears:
            deckmod.unset_path(mine, path)
        for path, value in self.sets.items():
            deckmod.set_path(mine, path, copy.deepcopy(value))
        return out

    def dressed(self):
        """The Deck as it would be. Reading a Deck takes milliseconds, so a drag only puts its value on top."""
        if not self.sets and not self.clears:
            return self.deck, self.overrides
        overrides = self.layer()
        gone = frozenset(self.clears)
        if gone not in self.without:
            bare = copy.deepcopy(self.overrides)
            for path in gone:
                deckmod.unset_path(bare["decks"].get(self.name) or {}, path)
            self.without = {gone: deckmod.resolve(self.name, overrides=bare) if gone else self.deck}
        deck = copy.deepcopy(self.without[gone])
        for path, value in self.sets.items():
            deckmod.set_path(deck, path, copy.deepcopy(value))
        deck["_resolved"]["looks"] = looks.selected(deck["window"], [overrides.get("all") or {}, overrides["decks"].get(self.name) or {}])
        return deck, overrides

    def change(self, key, value):
        if key not in self.reads:
            raise Problem(f"no setting {key!r} here")
        now = self.view(*self.dressed())
        saves = {} if value is None else self.page.saves(key, value, self.facts_now())
        mine = self.overrides["decks"].get(self.name) or {}
        for path in self.page.paths(key):
            self.sets.pop(path, None)
            self.clears.discard(path)
        if value is None or saves is None:           # as if it had never been set
            self.clears |= {path for path in self.page.paths(key) if stored(mine, path) is not CLEAR}
        elif value != self.before.get(key):          # its saved value again: exactly as it was stored
            self.sets |= {path: v for path, v in saves.items() if stored(mine, path) is CLEAR or stored(mine, path) != v}
        elif now.get(key) == value and not saves:
            return
        self.picked = [k for k in self.picked if k != key] + [key]

    def facts_now(self):
        deck, overrides = self.dressed()
        settings = getattr(self.page, "settings", None)
        return settings(deck, overrides) if settings else {}

    def worn(self):
        now = self.view(*self.dressed())
        self.picked = [k for k in self.picked if now[k] != self.before[k] or self.moved(k)]
        return {k: {"saved": self.before[k], "now": now[k]} for k in now if now[k] != self.before[k] or k in self.picked}

    def moved(self, key):
        return any(path in self.sets or path in self.clears for path in self.page.paths(key))

    # ---- the real thing
    def show(self):
        deck, overrides = self.dressed()
        native = self.page.native(deck, overrides)
        values = {key: value for key, value in native.items() if value != self.plain.get(key)}
        if self.rule:
            rules = native.get("plugin.drip.per_app", self.app_rules())
            values["plugin.drip.per_app"] = self.rule + (" ; " + rules if rules else "")
        motion = ", false)"
        if self.page.motion:
            lines, leaves = self.page.motion(deck)
            if lines != self.page.motion(self.deck)[0]:
                self.moved_leaves |= set(leaves)
                rest = self.still(self.moved_leaves - set(leaves))      # what another style moved, this one may not
                motion = f", function() {self.still(self.moved_leaves)} end) {rest} {lines}"
        text = ", ".join(f"[{hypr.lua_str(key)}] = {hypr.lua(value)}" for key, value in values.items())
        if not values and motion == ", false)":
            return self.desktop.rest()
        return self.desktop.tell(f"t.wear({self.desktop.round}, {{ {text} }}" + motion)

    def app_rules(self):
        """Drip's per-app rules, for a page that is not Drip's own."""
        if not hasattr(self, "drip"):
            self.drip = Drip("drip")
        return self.drip.native(self.deck, self.overrides)["plugin.drip.per_app"]

    def still(self, leaves):
        """The window animations as they are with nothing on."""
        if not self.moves:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(3)
                sock.connect(str(self.desktop.dir / ".socket.sock"))
                sock.sendall(b"j/animations")
                with sock.makefile("rb") as reply:
                    self.moves = {a["name"]: a for a in json.loads(reply.read())[0]}
        lines = []
        for leaf in sorted(leaves & self.moves.keys()):
            was = self.moves[leaf]
            if not was["overridden"]:
                was = self.moves["global"]          # it followed the general one
            kind, _, curve = was["bezier"].rpartition(":")
            arg = {"leaf": leaf, "enabled": was["enabled"], "speed": was["speed"] or 1, kind or "bezier": curve or "default"}
            lines.append(f"hl.animation({hypr.lua(arg | ({'style': was['style']} if was['style'] else {}))})")
        return " ".join(lines)

    # ---- what Studio says
    def live(self):
        return {"live": True} if self.desktop.usable() else {"live": False, "why": NO_HALFPIPE}

    def stands(self):
        return {"stands": self.page.stands(self.dressed()[0])} if self.page.stands else {}

    def do_hello(self, _):
        self.fresh()
        return self.live() | self.stands()

    def do_stage(self, stage):
        """Where the page's sample windows stand, or null when the page has none. `rule` is Drip's rule for them."""
        self.stage = stage
        if not self.picked:
            self.fresh()
        if stage and not self.live()["live"]:
            return self.live()
        if stage:
            x, y = stage["at"]
            place = {"pid": os.getppid(), "title": stage["title"], "samples": {
                name: [round(x + s["x"]), round(y + s["y"]), round(s["width"]), round(s["height"]),
                       f"{SAMPLE} {name}", bool(s.get("focused"))] for name, s in stage["samples"].items()}}
            self.rule = f"title:^{SAMPLE} => {stage['rule']}" if stage.get("rule") else ""
            self.desktop.tell(f"t.show({hypr.lua(place)})")
            self.show()
        else:
            self.rule = ""
            if self.desktop.held:
                self.show()
                self.desktop.tell("t.show(nil)")
        return {"staged": bool(stage)}

    def do_play(self, what):
        """Show a setting by a move: the front sample aside and back, or the desktop to its neighbor and back."""
        if what not in ("swoop", "turn"):
            raise Problem(f"no such move: {what}")
        self.desktop.tell(f"t.{what}()")
        return {}

    def do_wear(self, values, again=False):
        if not self.picked:
            self.fresh()
        wrong = []
        for key, value in values.items():
            try:
                self.change(key, value)
            except (ValueError, KeyError, TypeError, deckmod.DeckError) as error:
                wrong.append(str(error))
        worn = self.worn()
        if not self.show():
            # Something else ended the trial while this was on its way. It goes on top of what is saved now.
            self.say(self.ended())
            return {"live": False, "why": CHANGED} if again else self.do_wear(values, True)
        return {"live": True, "worn": worn, "picked": self.picked} | self.stands() | ({"ok": False, "error": wrong[0]} if wrong else {})

    def do_off(self, _):
        self.fresh()
        if self.desktop.held:
            self.show()
        return {"worn": {}, "picked": []} | self.stands()

    def ended(self):
        """Something else went first. What is saved now is what is on."""
        self.fresh()
        self.moves, self.moved_leaves = {}, set()
        if self.stage:
            self.do_stage(self.stage)
        return {"ok": True, "worn": {}, "picked": [], "ended": True} | self.stands()

    def save(self, name, values, clear):
        """One write for everything, and one ride. The ride ends the trial and brings the saved values in one picture."""
        self.desktop.over()
        code = cli.save_values(Namespace(all=False, deck=name, no_apply=False), values, clear=clear)
        self.desktop.rest()
        self.ended()
        if code:
            raise Problem("Could not save these settings.")

    def do_keep(self, _):
        if deckmod.read_overrides() != self.overrides or cli.riding_now() != self.name:
            self.do_off(None)
            raise Problem(CHANGED)
        name, sets, clear = self.name, dict(self.sets), sorted(self.clears)
        mine = self.overrides["decks"].get(name) or {}
        paths = [*sets, *clear]
        receipt = {"deck": name, "before": saved_at(mine, paths), "after": sets, "paths": paths}
        self.save(name, sets, clear)
        return {"worn": {}, "picked": [], "receipt": receipt}

    def do_undo(self, receipt):
        mine = deckmod.read_overrides()["decks"].get(receipt["deck"]) or {}
        if cli.riding_now() != receipt["deck"] or saved_at(mine, receipt["paths"]) != receipt["after"]:
            raise Problem("These settings changed since, so there is nothing to undo.")
        before = receipt["before"]
        self.save(receipt["deck"], before, [path for path in receipt["paths"] if path not in before])
        return {"worn": {}, "picked": []}


def stored(layer, path):
    for part in path.split("."):
        if not isinstance(layer, dict) or part not in layer:
            return CLEAR
        layer = layer[part]
    return layer


def saved_at(layer, paths):
    return {path: stored(layer, path) for path in paths if stored(layer, path) is not CLEAR}


def main(page) -> int:
    # Saving runs hooks that print. The answers keep a line of their own.
    out = os.dup(1)
    os.dup2(2, 1)
    env.require_sane_env("bro window")
    def say(reply):
        os.write(out, (json.dumps(reply) + "\n").encode())

    fit = Fitting(page, say)

    def answer(line):
        try:
            (word, what), = json.loads(line).items()
            act = getattr(fit, "do_" + re.sub(r"\W", "", word), None)
            if not act:
                raise ValueError("Unknown word " + word)
            return {"ok": True} | act(what)
        except (ValueError, KeyError, OSError, deckmod.DeckError) as error:
            return {"ok": False, "error": str(error)}

    heard = b""
    while True:
        events = fit.desktop.events
        ready = select.select([0] + ([events] if events else []), [], [])[0]
        if events in ready and fit.desktop.news():
            say(fit.ended())
        if 0 not in ready:
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            if fit.desktop.held:
                try:
                    fit.desktop.tell("t.close()")
                except (OSError, Problem):
                    pass
            return 0
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))
