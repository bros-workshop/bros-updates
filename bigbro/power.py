"""Explain Send's last applied rule. A change goes back through its watcher."""
from dataclasses import dataclass, replace
import re
import time

from actions import Cards
from notices import quiet
from playback import duration, ends
from preferences import PAGES
from send import choice, config, levels, state
import words as w

_LEVEL = r"(?:full[ -]send|chill|locked[ -]in)"
_ARG = re.compile(rf"(?:(?:use|choose|pin|go|switch to|change to|start|send|set (?:my |the )?power (?:mode|level) to) "
                  rf"({_LEVEL})|turn on (battery saving|power saving|game) mode)"
                  r"(?: for (?:the next )?(.+))?")


def intent(text):
    plain = text.removeprefix("bro ")
    if plain in {"power level", "power mode", "power levels", "power status", "send", "send status", "send why",
                 "why this level", "what level am i on", "how is power set", "what is the power level",
                 "why did the effects change when i unplugged", "why did it go to chill on battery"} or re.fullmatch(
            rf"(?:(?:which|what) (?:power |battery )?(?:mode|level|profile) (?:am i (?:in|on|using)|"
            rf"is (?:on|active)|is (?:my |the )?(?:computer|laptop|desktop|it) (?:using|in))(?: and why)?|"
            rf"(?:check|show(?: me)?|what is) (?:my |the )?(?:current )?power (?:mode|level|profile)|"
            rf"(?:why (?:am i|is it|are we)(?: in| on| using)?|why|is) {_LEVEL}(?: mode)?(?: on| active)?)", plain):
        return "power.level", {}
    if re.fullmatch(rf"(?:(?:what are|list|explain|show me) (?:the |my )?power (?:modes|levels|profiles)|"
                    rf"what (?:does {_LEVEL} (?:mean|do)|is {_LEVEL})|which power (?:mode|level) should i use|"
                    rf"what is the difference between {_LEVEL} and {_LEVEL})", plain):
        return "power.options", {}
    if plain in {"end the power timer", "resume my usual power mode", "send resume", "put my power level back"}:
        return "power.restore", {}
    if plain in {"let it decide", "let bros decide", "send auto", "switch to automatic power", "automatic power",
                 "use automatic power", "unpin the level", "unpin the power level", "let bros choose the power level"}:
        return "power.set", dict(level="auto", minutes=0)
    if text in {"bro chill", "bro full send", "bro lock in"}:
        return "power.set", dict(level={"bro lock in": "locked-in"}.get(text, plain.replace(" ", "-")), minutes=0)
    if m := re.fullmatch(rf"send hold ({_LEVEL}) ([0-9]{{1,4}})", plain):
        minutes = int(m[2])
        if minutes:
            return "power.set", dict(level=m[1].replace(" ", "-"), minutes=minutes)
    if m := _ARG.fullmatch(plain):
        level = m[1].replace(" ", "-") if m[1] else "locked-in" if m[2] == "game" else "chill"
        minutes = quiet.minutes(m[3].split()) if m[3] else 0
        if m[3] and not minutes:
            return "power.options", {}
        return "power.set", dict(level=level, minutes=minutes)


def deadline(until):
    return ends(until).replace(" AM", "\u00a0AM").replace(" PM", "\u00a0PM")


@dataclass(frozen=True)
class Reading:
    choice: choice.Choice
    level: str
    automatic: str
    reason: str
    ready: bool


def read():
    data = state.read_json()
    level = data.get("level")
    if level not in w.POWER_LEVELS:
        return None
    current = choice.current()
    cfg, problems = config.load()
    inputs = data.get("inputs") or {}
    predicted = levels.decide(cfg, inputs)
    if inputs.get("games"):
        reason = w.POWER_GAME
    elif any("heat rule" in item for item in predicted["reasons"]):
        reason = w.POWER_HOT
    elif inputs.get("on_ac") is False:
        reason = w.POWER_BATTERY
    elif any("profile is power-saver" in item for item in predicted["reasons"]):
        reason = w.POWER_SAVER
    elif inputs.get("on_ac") is True:
        reason = w.POWER_CHARGER
    else:
        reason = w.POWER_SOURCE_UNKNOWN
    expected = current.held or current.pin or predicted["level"]
    ready = (not problems and expected == level and data.get("mode") == ("pinned" if current.held or current.pin else "auto")
             and choice.ready(current))
    return Reading(current, level, predicted["level"], reason, ready)


@dataclass(frozen=True)
class Change:
    before: Reading
    level: str
    minutes: int = 0
    undo: bool = False

    @property
    def target(self):
        if self.level == "resume":
            return self.before.choice.pin or self.before.automatic
        return self.before.automatic if self.level == "auto" else self.level

    @property
    def ability(self):
        return "power.restore" if self.undo or self.level == "resume" else "power.set"

    @property
    def guard(self):
        # Locked In may also hold off the automatic screen lock.
        return "lock" if self.target == "locked-in" else ""


def describe(now):
    selection = now.choice
    label = w.POWER_LEVELS[now.level]
    if not now.ready:
        return dict(title=w.POWER_LAST.format(level=label), body=w.POWER_BAIL if state.env.bailed() else w.POWER_OFFLINE)
    if selection.held:
        title = w.POWER_UNTIL.format(level=label, time=deadline(selection.until))
        body = returns_to(selection)
    elif selection.pin:
        title = w.POWER_PINNED.format(level=label)
        body = w.POWER_AUTO_WOULD.format(level=w.POWER_LEVELS[now.automatic], reason=now.reason)
    else:
        title = w.POWER_ON.format(level=label)
        body = now.reason
    effect = w.POWER_EFFECT[now.level]
    detail = effect + " " + body if selection.held else body + " " + effect
    return dict(title=title, body=detail, _why=body, spoken=title + " " + body)


def returns_to(selection):
    return w.POWER_RETURN_PIN.format(level=w.POWER_LEVELS[selection.pin]) if selection.pin else w.POWER_RETURN_AUTO


class Power(Cards):
    label = w.POWER
    intent = staticmethod(intent)
    shortcuts = {"power-status": ("power.level", {}), "power-options": ("power.options", {})}

    def __init__(self, command, preferences):
        super().__init__(command)
        self.preferences = preferences

    def active(self):
        if self.undo and self.undo.before.choice.until and self.undo.before.choice.until <= time.time():
            self.undo = None
        return self.undo

    def page(self):
        return self.preferences.item(w.POWER_PAGE, ("studio", PAGES["power"]), "apps")

    def problem(self, title, body=w.POWER_CHECK):
        return dict(title=title, body=body, eyebrow=w.POWER, phase="failed",
                    choices=[dict(id="power-status", text=w.RETRY, icon="restore"), self.page()])

    def status(self, now, *, overview=False):
        view = describe(now)
        buttons = []
        if now.ready and now.choice.held:
            view.update(deadline=now.choice.until, deadlineAction="power-status")
            buttons.append(self.button(w.POWER_END, Change(now, "resume"), "undo"))
        elif now.ready:
            if now.choice.pin:
                buttons.append(self.button(w.POWER_AUTO, Change(now, "auto"), "restore"))
            if overview:
                view.update(body=w.POWER_SUMMARY)
                buttons.extend(self.button(label, (now, level), "bolt")
                               for level, label in w.POWER_LEVELS.items() if level != now.choice.pin)
            else:
                buttons.append(dict(id="power-options", text=w.POWER_PICK, icon="bolt"))
        if not overview or not now.ready:
            buttons.append(self.page())
        return dict(view, eyebrow=w.POWER, choices=buttons, command=self.command("send why"))

    def plan(self, name, *, level="", minutes=0):
        try:
            now = read()
        except (ValueError, OSError, KeyError, AttributeError, TypeError):
            now = None
        if not now:
            return self.problem(w.POWER_UNKNOWN)
        if not now.ready or name in {"power.level", "power.options"}:
            return self.status(now, overview=name == "power.options")
        if name == "power.restore":
            if now.choice.held:
                return self.preview(Change(now, "resume"))
            return self.preview(self.undo) if self.active() else dict(title=w.POWER_NO_TIMER, choices=[self.page()])
        if level not in (*w.POWER_LEVELS, "auto") or not 0 <= minutes <= choice.MAX_MINUTES or level == "auto" and minutes:
            return self.problem(w.POWER_RANGE)
        if now.choice.held or not minutes and (now.choice.pin or "auto") == level:
            return self.status(now)
        return self.preview(Change(now, level, minutes))

    def sample(self, change):
        if change.minutes:
            command = self.command("send hold", change.level, str(change.minutes))
            body = returns_to(change.before.choice)
            target = w.POWER_LENGTH.format(level=w.POWER_LEVELS[change.level], length=duration(change.minutes * 60))
        else:
            command = self.command("send " + change.level)
            target = w.POWER_LEVELS[change.target]
            body = w.POWER_FOLLOW if change.level == "auto" or change.level == "resume" and not change.before.choice.pin else w.POWER_KEEP
        if change.target == "locked-in":
            body = w.POWER_EFFECT["locked-in"] + " " + body
        source = w.POWER_LEVELS[change.before.level]
        if source == target:
            if change.level in {"auto", "resume"}:
                target = w.POWER_LEVELS.get(change.before.choice.pin if change.level == "resume" else None, w.POWER_AUTOMATIC)
                if change.before.choice.held:
                    source = w.POWER_SHORT_UNTIL.format(time=deadline(change.before.choice.until))
            else:
                source = w.POWER_AUTOMATIC
        return dict(title=w.POWER_ASK, body=body, source=source, target=target, command=command)

    def preview(self, action):
        if isinstance(action, tuple):
            now, level = action
            return dict(title=w.POWER_HOW_LONG.format(level=w.POWER_LEVELS[level]), body=w.POWER_EFFECT[level],
                        choices=[self.button(duration(n * 60), Change(now, level, n)) for n in (30, 60)]
                                + [self.button(w.POWER_MANUAL, Change(now, level), "bolt")])
        if action.undo or action.level == "resume":
            # A charger or game can change while a timer runs. Re-evaluate
            # Automatic for the return, never substitute a new manual choice.
            try:
                current = read()
            except (ValueError, OSError, KeyError, AttributeError, TypeError):
                current = None
            if not current or not current.ready or current.choice != action.before.choice:
                return self.problem(w.POWER_CHANGED)
            action = replace(action, before=current)
        return self.offer(action, **self.sample(action), confirm=w.PUT_BACK if action.undo else w.POWER_CONFIRM)

    def commit(self, change):
        try:
            now = read()
            if now != change.before or not now.ready:
                raise choice.Changed
            previous = now.choice
            if change.minutes:
                written = choice.change(previous, previous.pin, held=change.level,
                                        until=int(time.time()) + change.minutes * 60)
            else:
                pin = previous.pin if change.level == "resume" else None if change.level == "auto" else change.level
                written = choice.change(previous, pin)
        except choice.Changed:
            return self.problem(w.POWER_CHANGED)
        except choice.Unconfirmed as error:
            return self.problem(w.SETTING_FAILED, w.POWER_RESTORED if error.restored else w.POWER_CHECK)
        except (ValueError, OSError, KeyError, AttributeError, TypeError):
            return self.problem(w.SETTING_FAILED)
        try:
            after = read()
        except (ValueError, OSError, KeyError, AttributeError, TypeError):
            after = None
        if not after or not after.ready or after.choice != written:
            try:
                choice.change(written, previous.pin, held=previous.held, until=previous.until)
            except (choice.Changed, choice.Unconfirmed, ValueError, OSError):
                return self.problem(w.SETTING_FAILED)
            return self.problem(w.SETTING_FAILED, w.POWER_RESTORED)
        self.undo = None
        if not change.undo and change.level != "resume":
            self.undo = Change(after, "resume" if change.minutes else previous.pin or "auto", undo=True)
        view = describe(after)
        if after.choice.until:
            view.update(deadline=after.choice.until, deadlineAction="power-status")
        return dict(view, kind="result", eyebrow=w.VERIFIED, command=self.sample(change)["command"],
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else [])
