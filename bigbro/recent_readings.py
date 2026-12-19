"""Short, sampled history from the open instrument. There is no sampling loop here."""
from collections import deque
from datetime import date, timedelta
import os
from pathlib import Path
import re
import stat
import time
from typing import NamedTuple

from lingo.env import products
from welcome import env
from actions import Cards
import app_names
import private_json
from readings import clock
import words as w

INTERVAL = 15
LIFETIME = 15 * 60
LIMIT = 64


def percent(value):
    return type(value) is int and 0 <= value <= 100


def recognized(name):
    # Process display can fall back to a script basename or raw process name.
    # Only a launcher or a known desktop component may name a saved sample.
    return (isinstance(name, str) and 0 < len(name) <= 48 and name.isprintable()
            and not any(c in name for c in "/\\@") and name != w.UI["name"]
            and (name in app_names.KNOWN.values() or name in products.NAMES.values() or name in app_names.catalog().names
                 or name in app_names.desktop_names().values()))


class Point(NamedTuple):
    at: float
    wall: int
    ac: bool | None
    cpu: int | None
    memory: int | None
    app: str
    gap: bool

    @property
    def stamp(self):
        return time.strftime("%-I:%M:%S %p", time.localtime(self.wall))

    def valid(self, now):
        return (type(self.at) in (float, int) and 0 <= self.at <= now
                and type(self.wall) is int and 0 < self.wall < 2**34
                and (self.ac is None or type(self.ac) is bool)
                and all(v is None or percent(v) for v in (self.cpu, self.memory))
                and isinstance(self.app, str) and type(self.gap) is bool)


def point(frame, ac, gap=False):
    ram = frame.get("ram")
    memory = round(100 * ram["used"] / ram["total"]) if ram and ram["total"] else None
    cpu = round(frame["cpu"]) if frame.get("cpu") is not None else None
    leader = next((t["name"] for t in frame["tasks"]
                   if (t["cpu"] or 0) >= 1 and t["name"] != w.UI["name"]), "")
    return Point(frame["at"], int(time.time()), ac, cpu if percent(cpu) else None,
                 memory if percent(memory) else None, leader if recognized(leader) else "", gap)


def power_path():
    return env.hb_state() / "send-desktop.json"


class Samples:
    def __init__(self):
        self.points = deque(maxlen=LIMIT)
        self.path = self.opened = self.current = self.ac = None

    def power_changed(self):
        if self.opened is None:
            return
        # Send already debounces power changes. Its desktop record contains
        # only flags, so no window or game metadata enters the instrument.
        data = env.read_json(power_path())
        value = data.get("on_ac") if isinstance(data, dict) else None
        self.ac = value if type(value) is bool else None

    def open(self):
        self.clear()
        self.opened = now = clock()
        self.power_changed()
        runtime = os.getenv("XDG_RUNTIME_DIR")
        if not runtime or not os.path.isabs(runtime):
            return
        try:
            root = Path(runtime)
            meta = root.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_mode & 0o077:
                return
            path = root / "bros-bigbro-readings.json"
            try:
                rows = private_json.read(path, limit=65536)["samples"]
            except FileNotFoundError:
                rows = []
            if not isinstance(rows, list) or len(rows) > LIMIT:
                return
            for row in rows:
                entry = Point(*row)
                if not entry.valid(now) or self.points and entry.at <= self.points[-1].at:
                    raise ValueError("reading")
                if now - entry.at <= LIFETIME:
                    self.points.append(entry if recognized(entry.app) else entry._replace(app=""))
            self.path = path
            if len(rows) != len(self.points):
                self.save()
        except (OSError, TypeError, KeyError, ValueError, RecursionError):
            self.points.clear()

    def clear(self):
        self.points.clear()
        self.path = self.opened = self.current = self.ac = None

    def save(self):
        if self.path:
            try:
                private_json.write(self.path, {"samples": list(self.points)})
            except (OSError, ValueError):
                self.path = None  # The live graph still works in a read-only session.

    def observe(self, frame):
        if self.opened is None:
            return
        now = frame["at"]
        while self.points and now - self.points[0].at > LIFETIME:
            self.points.popleft()
        last = self.points[-1] if self.points else None
        ac = self.ac
        self.current = point(frame, ac)
        if last and (now <= last.at or ac == last.ac and now - last.at < INTERVAL):
            return
        # The first graph point has no CPU interval. Wait for a measured point,
        # except for a power change between openings or across sleep.
        if self.current.cpu is None and (not last or ac == last.ac):
            return
        gap = bool(last and (last.at < self.opened or now - last.at > INTERVAL + 3))
        self.points.append(self.current._replace(gap=gap))
        self.save()


_NUMBERS = "a one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split()
_AGO = re.compile(r"\b(" + "|".join(_NUMBERS) + r"|\d{1,3}) (?:min|mins|minutes?) ago\b")
_TOPICS = {"peak", "before", "plug", "unplug", "ago", "yesterday", "yesterday-plug", "yesterday-unplug"}


def intent(text):
    if text in {"was it like this before i opened you", "what about before i opened you",
                "what was busy before i opened you", "what happened before i opened you", "before i opened you"}:
        return "readings.inspect", dict(topic="before", minutes=0)
    if (re.match(r"^(?:when |what (?:was busy|happened|was running) when )", text) and
            re.search(r"\b(?:unplug\w*|plug\w* (?:it |in |the charger |my laptop )?(?:in)?|charger|on battery)\b", text)):
        topic = "unplug" if re.search(r"\b(?:unplug\w*|disconnect\w*|on battery|out)\b", text) else "plug"
        return "readings.inspect", dict(topic=topic, minutes=0)
    if match := _AGO.search(text):
        if re.search(r"\b(?:what about|what happened|busy|cpu|memory|slow|loud|peak|spike|running|usage)\b", text):
            minutes = max(1, _NUMBERS.index(match[1])) if match[1] in _NUMBERS else int(match[1])
            return "readings.inspect", dict(topic="ago", minutes=minutes)
    if text in {"recent readings", "show recent readings", "show me recent readings", "show me the readings",
                "what was busy", "what was busy earlier", "what was running earlier", "what happened earlier",
                "why was it slow earlier", "why was it loud earlier", "what was using the cpu earlier",
                "when was the cpu busiest", "what was the biggest spike", "what was the peak",
                "what happened at the peak", "what was using my cpu earlier", "was it busy earlier"}:
        return "readings.history", {}
    return None


def line(item, show_power=False):
    stamp = item.stamp
    if show_power and item.ac is not None:
        stamp += " · " + (w.READINGS_AC if item.ac else w.READINGS_DC)
    parts = []
    if item.cpu is not None:
        parts.append(w.READINGS_CPU.format(n=item.cpu))
    if item.memory is not None:
        parts.append(w.READINGS_RAM.format(n=item.memory))
    return ("\n" if show_power else " · ").join(filter(None, (stamp, " · ".join(parts))))


def change(rows, connected):
    # Require two actual readings. A missing source is not a transition.
    for start, end in reversed(list(zip(rows, rows[1:]))):
        if start.ac is not None and start.ac != end.ac and end.ac is connected:
            return start, end
    return None


def observation(item):
    if item.cpu is None:
        return w.READINGS_NO_CPU
    if item.app:
        return w.READINGS_APP.format(app=item.app)
    return w.READINGS_NO_APP if item.cpu else w.QUIET


class History(Cards):
    intent = staticmethod(intent)
    label = w.READINGS
    shortcuts = {"readings": ("readings.history", {})}

    def __init__(self, command):
        super().__init__(command)
        self.samples = Samples()

    def active(self):
        return None

    def clear(self):
        self.samples.clear()
        super().clear()

    def buttons(self, item=None, connect=False):
        choices = []
        if item:
            choices.append(self.button(w.READINGS_COMPARE, item, "gauge"))
        if connect:
            choices.append(self.button(w.READINGS_WHEN, "plug", "bolt"))
        if not item:
            choices.append(self.button(w.READINGS_BUSY, "peak", "clock"))
        choices.append(dict(id="load", text=w.READINGS_AGAIN, icon="gauge"))
        return choices

    def preview(self, choice):
        if isinstance(choice, Point):
            current = self.samples.current
            if choice not in self.samples.points:
                return self.empty()
            if not current or current.at <= choice.at or current.cpu is None:
                return dict(title=w.READINGS_WAIT, choices=self.buttons(choice), ability="readings.inspect",
                            _why=w.READINGS_INTERVAL)
            gap = any(p.gap for p in self.samples.points if p.at > choice.at) or choice.at < self.samples.opened
            changed = choice.ac != current.ac
            return dict(eyebrow=w.READINGS, title=w.READINGS_CURRENT.format(cpu=current.cpu),
                        body=w.READINGS_GAP if gap else observation(current),
                        detail="\n".join([line(choice, changed), line(current, changed)]),
                        choices=self.buttons(), ability="readings.inspect", _why=w.READINGS_INTERVAL)
        return self.plan("readings.history" if choice == "peak" else "readings.inspect", topic=choice)

    def empty(self, title=w.HISTORY, body=w.NO_EARLIER):
        return dict(title=title, body=body, eyebrow=w.READINGS, choices=self.buttons(),
                    _why=w.READINGS_WINDOW, ability="readings.history")

    def plan(self, name, topic="peak", minutes=0):
        if topic not in _TOPICS or not 0 <= minutes < 1000:
            raise ValueError("readings")
        samples = self.samples
        rows = list(samples.points)
        if topic.startswith("yesterday"):
            yesterday = date.fromtimestamp(time.time()) - timedelta(days=1)
            rows = [p for p in rows if date.fromtimestamp(p.wall) == yesterday]
            if not rows:
                return self.empty(w.READINGS_YESTERDAY, w.READINGS_WINDOW)
            topic = topic.partition("-")[2] or "peak"
        if not rows:
            return self.empty()
        first = w.READINGS_SINCE.format(stamp=rows[0].stamp)
        reason = w.READINGS_INTERVAL
        gap = any(p.gap for p in rows[1:])
        detail = []
        if topic in {"plug", "unplug"}:
            connected = topic == "plug"
            interval = change(rows, connected)
            if not interval:
                title = w.READINGS_NO_PLUG if connected else w.READINGS_NO_UNPLUG
                body = first if any(p.ac is not None for p in rows) else w.READINGS_UNKNOWN
                return dict(self.empty(title, body + (" " + w.READINGS_GAP if gap else "")), _topic=topic)
            start, item = interval
            gap = item.gap
            title = (w.READINGS_POWER if connected else w.READINGS_UNPLUG).format(start=start.stamp, end=item.stamp)
            reason = (w.READINGS_CHANGE if connected else w.READINGS_REMOVED).format(
                start=start.stamp, end=item.stamp)
        elif topic == "ago":
            target = (samples.current.at if samples.current else clock()) - minutes * 60
            if any(a.at < target < b.at and b.gap for a, b in zip(rows, rows[1:])):
                return self.empty(w.HISTORY, w.READINGS_GAP_HERE)
            item = min(rows, key=lambda p: abs(p.at - target))
            if abs(item.at - target) > INTERVAL / 2 + 1 or item.cpu is None:
                return self.empty(w.HISTORY, first)
            title = w.READINGS_NEAREST.format(cpu=item.cpu, stamp=item.stamp)
            gap = False
        elif topic == "before":
            prior = [p for p in rows if p.at < samples.opened]
            if not prior:
                return dict(title=first, body=w.NO_EARLIER, eyebrow=w.READINGS, choices=self.buttons(rows[0]),
                            _why=w.READINGS_WINDOW, ability=name)
            item = prior[-1]
            title = w.READINGS_BEFORE.format(stamp=item.stamp)
            detail.append(first)
            gap = True
        else:
            measured = [p for p in rows if p.cpu is not None]
            if not measured:
                return self.empty(w.HISTORY, w.READINGS_NO_CPU)
            item = max(measured, key=lambda p: p.cpu)
            title = w.READINGS_PEAK.format(cpu=item.cpu)
            reason = (w.READINGS_REASON_ONE if len(measured) == 1 else w.READINGS_REASON).format(
                n=len(measured), stamp=item.stamp)
        detail.append(line(item))
        if gap:
            detail.append(w.READINGS_GAP)
        return dict(eyebrow=w.READINGS, title=title, body=observation(item), detail="\n".join(detail), _topic=topic,
                    choices=self.buttons(item, topic != "plug" and bool(change(rows, True))), _why=reason, ability=name)
