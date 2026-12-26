"""The one list of reminders, timers and alarms: a readable file, private to the person, gone with the last of them.

    with book.change() as items:      # one at a time; set with systemd, saved and shown when the block ends
        items.append(book.Item(...))

Everything that writes goes through change(). Nothing is saved when systemd will not take a time, and NotSet says so:
nobody is told a reminder is set when it isn't.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import secrets
import time

import clockwork
import when


class NotSet(RuntimeError):
    """systemd did not take the time."""


class Full(NotSet):
    """There is no room for one more."""


def path():
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(home) / "hyprbro/reminders.json"


def runtime():
    folder = os.environ.get("XDG_RUNTIME_DIR")
    folder = Path(folder) / "hyprbro" if folder else path().parent
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


@dataclass
class Item:
    what: str = ""
    kind: str = "reminder"      # reminder, timer, alarm
    at: str = ""                # "2026-12-26 18:00" on the wall, or a moment with its zone
    every: str = ""
    on: str = ""                # back, power
    loud: bool = False          # comes through quiet time
    due: str = ""               # when it was due: it rang, and nobody has answered
    late: bool = False          # the PC was off or asleep when it was due
    held: int = 0               # quiet time has it: look again at this second
    away: bool = False          # seen locked, or on battery: the next return counts
    length: int = 0             # a timer's seconds, from start to end
    id: str = ""
    unit: str = ""              # the systemd unit that waits for it

    def __post_init__(self):
        self.id = self.id or secrets.token_hex(3)

    def next(self):
        return parse(self.at) if self.at and (self.every or not self.due) else None

    def rang(self):
        return parse(self.due) if self.due else None


def stamp(at):
    if at.tzinfo:
        return at.isoformat(timespec="seconds")
    return at.strftime("%Y-%m-%d %H:%M" + (":%S" if at.second else ""))


def parse(text):
    return datetime.fromisoformat(text)


def epoch(at):
    return at.timestamp()       # a time without a zone is on this PC's wall


def new(ask, now):
    """An Item from a settled Ask."""
    at = stamp(ask.at) if ask.at else ""
    length = round(epoch(ask.at) - epoch(now)) if ask.kind == "timer" and ask.at else 0
    return Item(what=ask.what, kind=ask.kind, at=at, every=ask.every, on=ask.on, loud=ask.loud, length=length,
                away=ask.on == "power" and clockwork.charging() is False)


def order(item):
    return epoch(item.next() or item.rang() or datetime.max.replace(year=9000))


def _load(name):
    rows = json.loads(name.read_text())["reminders"]
    known = {f.name for f in fields(Item)}
    items = [Item(**{k: v for k, v in row.items() if k in known}) for row in rows]
    for item in items:
        item.next(), item.rang()
        if not all(isinstance(getattr(item, key), str) for key in ("what", "kind", "at", "every", "on", "due", "id", "unit")):
            raise ValueError("not a reminder")
        if item.every and item.at:
            when.following(item.every, item.next())
    return items


def read():
    """What is in the file. A file that does not read is set aside under another name, never overwritten."""
    name = path()
    try:
        return _load(name)
    except FileNotFoundError:
        return []
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        aside = name.with_name(f"reminders-unread-{time.strftime('%Y-%m-%d-%H%M%S')}.json")
        name.rename(aside)
        read.aside = aside
        return []


read.aside = None


def _write(items):
    name = path()
    if not items:
        name.unlink(missing_ok=True)
        return
    plain = Item(id="-")
    rows = [{f.name: getattr(item, f.name) for f in fields(Item)
             if f.name in ("what", "id") or getattr(item, f.name) != getattr(plain, f.name)} for item in items]
    name.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    draft = name.with_name(f".reminders-{os.getpid()}.json")
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
        out.write(json.dumps({"reminders": rows}, indent=2, ensure_ascii=False) + "\n")
        out.flush()
        os.fsync(out.fileno())
    draft.replace(name)


@contextmanager
def change(*, rearm=False):
    """The list to change. `rearm` also looks whether each unit is still there, as after a restart."""
    with open(runtime() / "reminders.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = read()
        before = {item.id: replace(item) for item in items}
        yield items
        items.sort(key=order)
        started, stale = [], []
        try:
            for item in items:
                was, wanted = before.get(item.id), clockwork.plan(item)
                item.unit = was.unit if was else ""
                if was and item.unit and wanted == clockwork.plan(was) and not (rearm and not clockwork.running(item.unit)):
                    continue
                stale.append(item.unit)
                item.unit = wanted and clockwork.start(item, wanted) or ""
                started.append(item.unit)
        except clockwork.Refused as error:
            clockwork.stop([unit for unit in started if unit])
            raise NotSet(str(error)) from None
        stale += [item.unit for item in before.values() if item.id not in {i.id for i in items}]
        if items != list(before.values()):
            _write(items)
        clockwork.stop([unit for unit in stale if unit])
    clockwork.tell()


# The last change, for "undo" and "make it 7". It is in memory only, and leaves with the session.

def remember(kept, made):
    note = runtime() / "reminders.last"
    if kept is None:
        note.unlink(missing_ok=True)
        return
    with open(os.open(note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
        json.dump({"kept": [asdict(item) for item in kept], "made": [item.id for item in made], "mark": secrets.token_hex(4)}, out)


def recall():
    """(as they were before the last change, the ids it made); (None, []) when there was none."""
    try:
        data = json.loads((runtime() / "reminders.last").read_text())
        return [Item(**row) for row in data["kept"]], data["made"]
    except (OSError, ValueError, TypeError, KeyError):
        return None, []


def mark():
    """Which change that was; empty when there is none."""
    try:
        return json.loads((runtime() / "reminders.last").read_text()).get("mark") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def last():
    kept, made = recall()
    return made or [item.id for item in kept or []]
