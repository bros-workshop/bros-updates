"""Trying a power level on, for Studio (`bro send wear`; the line protocol is in studio/README.md, "Trying on").

The level is an ordinary hold that belongs to this process, so sendd goes back to the saved rule when this process ends:
the page is left, Studio closes, or either one crashes. Only the rule in force now can be tried on. The others have
nothing to show.
"""
import json
import select
import sys
import time

from . import choice, config as configmod, configedit, daemon, env, state

RULES = {"send.auto.on_ac": "auto.on_ac", "send.auto.on_battery": "auto.on_battery", "send.auto.gaming": "auto.gaming"}
LONGEST = 3600   # s: a page left open for an hour stops trying


class Fitting:
    def __init__(self):
        self.base = self.held = None
        self.worn = {}

    def rule(self):
        """The rule that decides now, or None while something else does."""
        inputs = state.read_json().get("inputs") or {}
        if inputs.get("games"):
            return "send.auto.gaming"
        if inputs.get("on_ac") is False:
            return "send.auto.on_battery"
        cfg = configmod.load()[0]
        if inputs.get("hot") or inputs.get("ppd") == "power-saver" and cfg["power"].get("follow_ppd", True) and cfg["auto"].get("power_saver"):
            return None
        return "send.auto.on_ac"

    def free(self, patience=0):
        """Nothing else holds the level. sendd may still be finishing the last change, which takes a moment."""
        end = time.monotonic() + patience
        while True:
            now = choice.current()
            if not env.live_allowed() or env.bailed() or now.pin or now.held or not self.rule():
                return False
            if choice.ready(now) or time.monotonic() >= end:
                return choice.ready(now)
            time.sleep(.05)

    def hello(self, _):
        live = self.free(2)
        return {"live": live, "why": "" if live else "Changes here are saved without trying them on."}

    def wear(self, values):
        key, value = next(iter(values.items()))
        if len(values) != 1 or key not in RULES or value is not None and value not in env.LEVELS:
            return {"ok": False, "error": "That can’t be tried on."}
        name = RULES[key].partition(".")[2]
        saved = configmod.load()[0]["auto"][name]
        value = value or configmod.DEFAULTS["auto"][name]
        if value == saved:
            return self.off(None)
        if key != self.rule() or not self.held and not self.free(8):
            return {"live": self.free(), "worn": self.worn, "picked": list(self.worn), "ok": False,
                    "error": "Something else sets the level now."}
        if not self.held:
            self.base = choice.current()
        try:
            self.held = choice.change(self.held or self.base, self.base.pin, held=value, until=int(time.time()) + LONGEST,
                                      by=choice.myself())
        except (choice.Changed, choice.Unconfirmed, OSError, ValueError):
            self.off(None)
            return {"worn": {}, "picked": [], "ok": False, "error": "The desktop didn’t change. Try again."}
        self.worn = {key: {"saved": saved, "now": value}}
        return {"live": True, "worn": self.worn, "picked": [key]}

    def off(self, _):
        if self.held and choice.current() == self.held:
            try:
                choice.change(self.held, self.base.pin)
            except (choice.Changed, choice.Unconfirmed, OSError, ValueError):
                pass   # A newer choice stands, or sendd is gone and its next start reads the saved rule.
        self.held, self.worn = None, {}
        return {"worn": {}, "picked": []}

    def write(self, edits):
        problems, _ = configedit.apply(edits)
        return problems[0] if problems else ""

    def keep(self, _):
        if not self.worn:
            return {"worn": {}, "picked": []}
        (key, what), = self.worn.items()
        user = configmod.load_with_overrides()[2]
        name = RULES[key].partition(".")[2]
        prior = (user.get("auto") or {}).get(name)
        if problem := self.write([(RULES[key], what["now"])]):
            return {"worn": self.worn, "picked": [key], "ok": False, "error": problem}
        self.off(None)   # sendd reads the file again as it lets go, and lands on the same level.
        return {"worn": {}, "picked": [], "receipt": {key: prior}}

    def undo(self, receipt):
        edits = [(RULES[key], value) for key, value in receipt.items() if key in RULES and (value is None or value in env.LEVELS)]
        if not edits:
            return {"ok": False, "error": "There is nothing to undo."}
        problem = self.write(edits)
        from .cli import nudge_daemon
        nudge_daemon()
        return {"worn": {}, "picked": []} | ({"ok": False, "error": problem} if problem else {})

    def over(self):
        """Something else took the level, or another rule decides now."""
        if not self.held or choice.current() == self.held and self.rule() in self.worn:
            return False
        self.off(None)
        return True


def main():
    fitting = Fitting()

    def answer(reply):
        print(json.dumps(reply), flush=True)

    rest = b""
    while True:
        if not select.select([sys.stdin], [], [], 2 if fitting.held else None)[0]:
            if fitting.over():
                answer({"ended": True})
            continue
        chunk = sys.stdin.buffer.raw.read(65536)
        if not chunk:
            break
        *lines, rest = (rest + chunk).split(b"\n")
        for line in lines:
            try:
                said, value = next(iter(json.loads(line).items()))
                reply = getattr(fitting, said)(value) if said in ("hello", "wear", "off", "keep", "undo") else {"ok": False}
            except (ValueError, AttributeError, StopIteration, OSError, TypeError) as error:
                reply = {"ok": False, "error": str(error)}
            answer({"ok": True} | reply)
    fitting.off(None)
    return 0
