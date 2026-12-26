"""The built-in panel only. Top Shelf owns the write, the ticket and the one-shot return."""
from dataclasses import dataclass, replace
import json
import os
import re
import secrets
import time

from actions import Cards
from afterglow.lib import afterglow
from lingo import grammar
from notices import quiet
from playback import duration, ends
import words as w

PANEL = r"(?:just )?(?:my |the |this )?(?:(?:built[ -]in|laptop|internal) )?(?:screen|display)"
LIGHT = rf"(?:{PANEL}(?: brightness)?|(?:my |the )?(?:brightness|backlight))"
MAX_MINUTES = 24 * 60


def intent(text):
    plain = text.removeprefix("bro ")
    if plain in {"put the brightness back", "put my brightness back", "restore screen brightness",
                 "restore the brightness", "put the backlight back", "end the brightness timer",
                 "bigbro brightness restore"}:
        return "screen.backlight.restore", {}
    if plain in {"check screen brightness", "how bright is my screen", "how bright is the screen",
                 "what is my brightness", "what is the brightness", "bigbro brightness"}:
        return "screen.brightness", {}
    goal, mark, length = plain.partition(" for ")
    if m := re.fullmatch(r"bigbro brightness ([0-9]{1,3})(?: ([1-9][0-9]{0,3}m?))?", plain):
        return "screen.backlight", dict(level=int(m[1]), minutes=int(m[2].rstrip("m")) if m[2] else 0)
    if re.fullmatch(rf"dim {LIGHT}|(?:make|turn) {LIGHT} (?:a (?:little|bit) )?(?:dimmer|less bright|down)|"
                    rf"(?:turn down|lower|reduce) {LIGHT}", goal):
        level = "dimmer"
    elif re.fullmatch(rf"brighten {LIGHT}|(?:make|turn) {LIGHT} (?:a (?:little|bit) )?(?:brighter|up)|"
                      rf"(?:turn up|raise|increase) {LIGHT}", goal):
        level = "brighter"
    elif m := re.fullmatch(rf"(set|turn|change|make|put|dim|brighten) ({LIGHT}) (?:to |at )?"
                           r"([0-9]{1,3}|[a-z]+) ?(%|percent)?", goal):
        number = grammar.slot_number([m[3]])
        if not number:
            return None
        if not m[4] and (not m[2].endswith(("brightness", "backlight")) or not m[3].isdigit()):
            return "screen.brightness", {}
        level = int(number[0])
        if m[1] in {"dim", "brighten"}:
            if " to " not in goal:
                return "screen.brightness", {}
            level = f"{m[1]} {level}"
    else:
        return None
    if length in {"a while", "a bit"}:
        return "screen.backlight.choices", dict(level=level)
    length = length.removeprefix("the next ").removeprefix("next ")
    minutes = quiet.minutes(["one", length] if length in {"hour", "minute"} else length.split()) if mark else 0
    if mark and not minutes:
        return "screen.brightness", {}
    return "screen.backlight", dict(level=level, minutes=minutes)


@dataclass(frozen=True)
class Panel:
    raw: int
    maximum: int
    minimum: int
    revision: int
    ticket: int
    until: int
    previous: int

    def percent(self, step):
        return (step * 100 + self.maximum // 2) // self.maximum

    @property
    def level(self):
        return self.percent(self.raw)

    @property
    def floor(self):
        return max(20, self.percent(self.minimum))

    def target(self, level):
        if isinstance(level, str) and (m := re.fullmatch(r"(dim|brighten) ([0-9]{1,3})", level)):
            value = int(m[2])
            if (m[1] == "dim" and value > self.level) or (m[1] == "brighten" and value < self.level):
                return None
            level = value
        if level == "dimmer":
            level = max(self.floor, self.level - 10)
        elif level == "brighter":
            level = min(100, max(self.floor, self.level + 10))
        if type(level) is not int or not self.floor <= level <= 100:
            return None
        return max(self.minimum, (self.maximum * level + 50) // 100)


def message(*args):
    if os.getenv("HYPRBRO_TEST_SANDBOX") and not os.getenv("HYPRBRO_NOCTALIA"):
        return None
    ok, reply, _ = afterglow.msg("brightness-panel", *map(str, args), timeout=2)
    if not ok:
        return None
    try:
        data = json.loads(reply)
        panel = Panel(**{field: data[field] for field in Panel.__annotations__})
        if any(type(n) is not int or n < 0 or n >= 2**64 for n in vars(panel).values()):
            return None
        if (not 0 < panel.maximum <= 2**31 - 1 or panel.raw > panel.maximum or not panel.revision
                or not (panel.maximum + 4) // 5 <= panel.minimum <= panel.maximum
                or panel.previous > panel.maximum or not panel.ticket and (panel.until or panel.previous)
                or panel.until > int(time.time()) + MAX_MINUTES * 60):
            return None
        return panel
    except (KeyError, ValueError, TypeError):
        return None


@dataclass(frozen=True)
class Change:
    before: Panel
    step: int
    minutes: int = 0
    undo: bool = False

    @property
    def ability(self):
        return "screen.backlight.restore" if self.undo else "screen.backlight"

    def command(self):
        if self.undo:
            return w.LIGHT_UNDO
        result = w.LIGHT_COMMAND.format(value=self.before.percent(self.step))
        if self.minutes:
            result += w.LIGHT_LENGTH.format(length=duration(self.minutes * 60))
        return result


def restore(panel):
    message("restore", panel.ticket)
    after = message("status")
    if after and after.maximum == panel.maximum and not after.ticket and after.raw == panel.previous:
        return after


def apply(change, *, deadline=None):
    """The owner handles compare-and-set. Always check independently, even after a lost reply."""
    before = change.before
    now = message("status")
    if change.undo and now and before.ticket:
        # A restart gives the panel a new revision, but keeps a timed change's ticket.
        before = replace(before, revision=now.revision)
    if not now or before != now:
        return dict(title=w.LIGHT_GONE if now else w.SETTING_FAILED)
    if change.undo:
        if before.ticket and (back := restore(before)):
            return dict(title=w.LIGHT_BACK.format(value=back.level), kind="result")
        return dict(title=w.SETTING_FAILED)
    ticket = secrets.randbelow(2**63 - 1) + 1
    until = int(time.time()) + change.minutes * 60 if change.minutes else 0
    if deadline is not None and until:
        until = min(deadline, until)
        if until <= time.time():
            return dict(title=w.LIGHT_GONE)
    message("set", change.step, before.raw, until, before.revision, ticket)
    after = message("status")
    expected = replace(before, raw=change.step, ticket=ticket, until=until, previous=before.raw)
    if after and after.revision != before.revision and replace(after, revision=before.revision) == expected:
        return dict(title=w.LIGHT_DONE.format(before=before.level, after=after.level), kind="result",
                    body=return_line(after), receipt=Change(after, before.raw, undo=True))
    if after and after.ticket != ticket:
        return dict(title=w.SETTING_FAILED if before == after else w.LIGHT_GONE)
    # Only our ticket can restore. Even a manual change to the same step cancels it.
    back = restore(expected)
    return dict(title=w.SETTING_FAILED, body=w.LIGHT_BACK.format(value=back.level) if back else w.LIGHT_CHECK)


def return_line(panel):
    value = panel.percent(panel.previous)
    if panel.until:
        clock = ends(panel.until).replace(" AM", "\u00a0AM").replace(" PM", "\u00a0PM")
        return w.LIGHT_RETURN.format(value=value, end=clock)
    return w.LIGHT_HAND.format(value=value)


class Backlight(Cards):
    label = w.BRIGHTNESS
    shortcuts = {"brightness": ("screen.brightness", {})}
    intent = staticmethod(intent)

    def __init__(self, command, screen, devices):
        super().__init__(command)
        self.screen = screen
        self.devices = devices

    def active(self):
        if self.undo and self.undo.before.until and self.undo.before.until <= time.time():
            self.undo = None
        return self.undo

    def choice(self, panel, level):
        step = panel.target(level)
        if step is None or panel.percent(step) == panel.level:
            return None
        if (level == "dimmer" and step >= panel.raw) or (level == "brighter" and step <= panel.raw):
            return None
        return Change(panel, step)

    def status(self, panel, hint=""):
        view = self.screen.brightness()
        choices = view["choices"]
        if not panel:
            choices.extend([self.devices.again("screen.brightness"), self.devices.page("display")])
            return view
        if view["title"] in {w.BRIGHT_UNKNOWN, w.BRIGHT_MULTIPLE}:
            view["title"] = w.LIGHT_NOW.format(value=panel.level)
        view["body"] = view["body"].replace(w.BRIGHT_CONTROLS, w.LIGHT_PICK).replace(w.BRIGHT_KEYS, w.LIGHT_PICK)
        view["command"] = w.LIGHT_STATUS
        self.undo = None
        if panel.ticket:
            back = Change(panel, panel.previous, undo=True)
            self.undo = back
            choices.insert(0, self.button(w.PUT_BACK, back, "undo"))
            if panel.until:
                view.update(body=return_line(panel), deadline=panel.until, deadlineAction="brightness")
                return view
        for direction, label in (("dimmer", w.LIGHT_DIM), ("brighter", w.LIGHT_UP)):
            if item := self.choice(panel, direction):
                choices.append(self.button(label.format(value=panel.percent(item.step)), item, "monitor"))
        if panel.raw >= panel.minimum and (item := self.choice(panel, "dimmer") or self.choice(panel, "brighter")):
            choices.append(self.button(w.LIGHT_TRY.format(value=panel.percent(item.step)), (item,)))
        if hint:
            view["body"] = hint
        if not choices:
            choices.append(self.devices.page("display"))
        return view

    def plan(self, name, *, level="", minutes=0):
        panel = message("status")
        if not panel or name == "screen.brightness":
            return self.status(panel)
        if name == "screen.backlight.restore":
            if not panel.ticket:
                return self.status(panel, w.LIGHT_NO_UNDO)
            return self.preview(Change(panel, panel.previous, undo=True))
        if panel.until:
            return self.status(panel)
        if not 0 <= minutes <= MAX_MINUTES:
            return self.status(panel, w.LIGHT_HOURS)
        if (minutes or name.endswith(".choices")) and panel.raw < panel.minimum:
            return self.status(panel, w.LIGHT_NO_TIMER.format(minimum=panel.floor))
        item = self.choice(panel, level)
        if not item:
            if isinstance(level, str) and " " in level:
                return self.status(panel)
            if panel.target(level) is None:
                return self.status(panel, w.LIGHT_RANGE.format(minimum=panel.floor))
            return self.status(panel, w.LIGHT_LOW.format(minimum=panel.floor) if level == "dimmer" else w.LIGHT_STEP)
        return self.preview((item,) if name.endswith(".choices") else replace(item, minutes=minutes))

    def nudge(self, up):
        return dict(self.plan("screen.backlight", level="brighter" if up else "dimmer"), ability="screen.backlight")

    def sample(self, item):
        before = item.before
        target = before.percent(item.step)
        title = w.LIGHT_ASK if item.undo else w.LIGHT_TITLE
        body = w.LIGHT_AGAIN if item.undo else (w.LIGHT_BEFORE if item.minutes else w.LIGHT_HAND).format(value=before.level)
        return dict(title=title, source=f"{before.level}%", body=body, command=item.command(),
                    target=w.LIGHT_TIME.format(value=target, length=duration(item.minutes * 60)) if item.minutes else f"{target}%")

    def preview(self, item):
        if isinstance(item, tuple):
            change, = item
            return dict(title=w.LIGHT_FOR.format(value=change.before.percent(change.step)),
                        body=w.LIGHT_BEFORE.format(value=change.before.level),
                        choices=[self.button(duration(n * 60), replace(change, minutes=n)) for n in (15, 30, 60)])
        return self.offer(item, **self.sample(item), confirm=w.PUT_BACK if item.undo else w.LIGHT_APPLY)

    def commit(self, change):
        view = apply(change)
        if view.get("kind") != "result":
            view.setdefault("body", w.LIGHT_CHECK)
            return dict(view, phase="failed", choices=[dict(id="brightness", text=w.RETRY, icon="restore")])
        self.undo = view.pop("receipt", None)
        choices = [self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else []
        if self.undo and self.undo.before.until:
            view.update(deadline=self.undo.before.until, deadlineAction="brightness")
        return dict(view, eyebrow=w.VERIFIED, choices=choices, command=change.command())


def cli(args):
    # Only the numeric and restore forms reach this entry point. A bare request opens the instrument.
    route = intent("bigbro brightness " + " ".join(args))
    if not route or route[0] not in {"screen.backlight", "screen.backlight.restore"}:
        print(w.LIGHT_USAGE)
        return 2
    panel = message("status")
    if not panel:
        print(w.BRIGHT_CONTROLS)
        return 1
    if route[0] == "screen.backlight.restore":
        if not panel.ticket:
            print(w.LIGHT_NO_UNDO)
            return 1
        change = Change(panel, panel.previous, undo=True)
    else:
        raw = panel.target(route[1]["level"])
        minutes = route[1]["minutes"]
        if raw is None or not 0 <= minutes <= MAX_MINUTES or minutes and panel.raw < panel.minimum:
            print(w.LIGHT_USAGE)
            return 2
        if panel.until or panel.percent(raw) == panel.level:
            print(return_line(panel) if panel.until else w.LIGHT_NOW.format(value=panel.level))
            return int(bool(panel.until))
        change = Change(panel, raw, minutes)
    result = apply(change)
    print(result["title"], result.get("body", ""))
    return int(result.get("kind") != "result")
