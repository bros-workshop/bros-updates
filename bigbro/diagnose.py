"""Evidence for the five investigations. No history is collected by Big Bro."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import subprocess

from lingo import state, stats, env
from send import choice
from readings import read, number
import controls
import investigate
import playback
import words as w

UNRECOGNIZED = "BrOS didn’t recognize a game."
LEVELS = w.POWER_LEVELS


def timestamp(raw):
    try:
        return datetime.fromisoformat(raw).astimezone().replace(tzinfo=None)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def deck_changes():
    rows = [(timestamp(row["time"]), row["deck"]) for row in state.deck_history()]
    if (any(not t or not re.fullmatch("[a-z0-9-]{1,48}", name) for t, name in rows)
            or any(a[0] > b[0] for a, b in zip(rows, rows[1:]))):
        return []
    return rows if rows and rows[-1][0] <= datetime.now() and rows[-1][1] == state.deck()["name"] else []


def earlier(text):
    """Pick the Deck in use at the start of the day, or a recorded morning choice.
    Never use the latest system-wide undo as a substitute for a look."""
    rows = deck_changes()
    if len(rows) < 2:
        return []
    if "morning" not in text and "yesterday" not in text:
        return rows[-2:-1]
    date = datetime.now().date() - timedelta(days=int("yesterday" in text))
    choices = {}
    for (at, name), (end, _) in zip(rows, rows[1:]):
        if at.date() <= date <= end.date() and (at.date() < date or at.hour < 12):
            choices[name] = max(at, datetime.combine(date, datetime.min.time()))
    return sorted((at, name) for name, at in choices.items() if name != rows[-1][1])


def command(*args):
    return subprocess.check_output([str(controls.ROOT / "bin/bro"), *args], stdin=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=3, text=True)


def prediction():
    try:
        result = json.loads(command("send", "predict"))
        if any(reason.startswith("game running: ") for reason in result["reasons"]):
            return result["level"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return None


def pin_time():
    try:
        return datetime.fromtimestamp((env.state_dir() / "send.pin").stat().st_mtime)
    except (OSError, ValueError, OverflowError):
        return None


def power():
    info = state.send()
    level = info["level"]
    selected = choice.current()
    hold = selected.held
    pin = None if hold else info["pin"]
    games = info["inputs"].get("games") if isinstance(info["inputs"], dict) else None
    ac = stats.on_ac()
    facts = []
    if ac is not None:
        facts.append("The charger is supplying power." if ac else "I see battery power.")
    if level in LEVELS:
        when = pin_time() if pin == level else timestamp(info["since"])
        since = f" since {when:%a %-I:%M %p}" if when and when <= datetime.now() else ""
        verb = "has been" if since else "is"
        facts.append(f"{LEVELS[level]} {verb} {'pinned' if pin == level else 'active'}{since}.")
    if games and isinstance(games, list) and isinstance(games[0], dict):
        name = games[0].get("class")
        if isinstance(name, str) and re.fullmatch(r"[\w .+-]{1,60}", name):
            facts.append(f"Send recognized {name} as a game.")
    if state.bail()["bailed"]:
        return "Bail is holding the effects off.", facts, None
    if hold and hold == level:
        return w.POWER_UNTIL.format(level=LEVELS[hold], time=playback.ends(selected.until)), facts, None
    if pin == level and pin in LEVELS and info["mode"] == "pinned":
        predicted = prediction()
        if predicted == "locked-in" and pin != predicted and not info["hook_failures"]:
            return "A pin is overriding game mode.", facts, pin
        facts.append("Plugging in can’t override a pin.")
    elif level == "locked-in" and games:
        return "The game already has priority.", facts, None
    elif games == []:
        return UNRECOGNIZED, facts, None
    return None, facts, None


def compositor(*args, instance=None):
    sig = instance or state.hypr_sig()
    if not sig:
        return None
    try:
        return subprocess.check_output(["hyprctl", "--instance", sig, *args], timeout=1, text=True,
                                       stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def window(app):
    """A window to show, never a process selected by its display name alone."""
    try:
        clients = json.loads(compositor("-j", "clients") or "[]")
        matches = [c["address"] for c in clients if c.get("mapped") and not c.get("hidden")
                   and c.get("pid") == app["pid"] and re.fullmatch(r"0x[0-9a-f]+", c.get("address", ""))]
        if len(matches) == 1:
            birth = int(read(Path(f"/proc/{app['pid']}/stat")).rsplit(")", 1)[1].split()[19])
            if birth == app["birth"]:
                return matches[0], birth
    except (ValueError, AttributeError, KeyError, IndexError, TypeError):
        pass


def missing_output():
    if playback.available():
        try:
            snapshot = playback.mixer.read_state()
            for app in snapshot["apps"]:
                if (app["kind"] == playback.mixer.PLAYBACK and app["streams"] and
                        app["chosen_missing"] and playback.readable(app["app"])):
                    return app["app"]
        except (OSError, KeyError, TypeError, playback.mixer.MixerError):
            pass


def changes(frame, size, text):
    """Prioritize current failures over a coincidental recent change."""
    now = datetime.now()
    today = datetime.combine(now.date(), datetime.min.time())
    since = today if "today" in text else today - timedelta(days=1)
    until = today if "since yesterday" in text else now
    disk = frame.get("disk")
    facts = []
    if disk:
        facts.append(f"{size(disk['free'])} free on the Home drive.")
    leads = []
    # Lingo owns the three-day event list. Show only bounded package names,
    # never terminal markup, log messages or guessed times for live devices.
    try:
        events = json.loads(command("changes", "--json"))
        for event in reversed(events):
            when = datetime.fromtimestamp(event["time"])
            item = re.match(r"package (installed|upgraded|removed): ([a-zA-Z0-9@._+-]{1,48}) ", event["what"])
            if item and since <= when < until:
                leads.append((when, f"{item[2]} was {item[1]}", "updates"))
                break
    except (ValueError, OSError, KeyError, TypeError, OverflowError, subprocess.SubprocessError):
        pass
    rows = deck_changes()
    if len(rows) >= 2 and since <= rows[-1][0] < until and rows[-2][1] != rows[-1][1]:
        when, name = rows[-1]
        old = rows[-2][1].replace("-", " ").title()
        new = name.replace("-", " ").title()
        leads.append((when, f"The Deck changed from {old} to {new}", "look"))
    link = env.lib_dir() / "release/current"
    try:
        current = controls.document(env.state_dir() / "updates/releases.json")
        if link.is_symlink() and current.get("previous") and not current.get("pending") and (
                link.resolve(strict=True).name == current["current"]["commit"]):
            when = datetime.fromtimestamp(link.lstat().st_mtime)
            tag = current["current"].get("tag", "")
            if since <= when < until:
                version = f" to {tag}" if re.fullmatch(r"v?\d{4}\.\d{1,2}\.\d{1,4}", tag) else ""
                leads.append((when, "BrOS switched releases" + version, "updates"))
    except (OSError, KeyError, ValueError, TypeError, OverflowError):
        pass
    info = state.send()
    if info["pin"] in LEVELS and info["pin"] == info["level"]:
        when = pin_time()
        if when and since <= when < until:
            leads.append((when, f"{LEVELS[info['pin']]} was pinned", "power"))
    if disk and disk["free"] < min(2**30, .02 * disk["total"]):
        return "There’s very little space to save files.", facts, "space"
    if app := missing_output():
        return f"{app} can’t find its saved output.", facts, "sound"
    if leads:
        when, event, route = max(leads)
        reason = {"look": "That can change colors, wallpaper and motion together.",
                  "power": "That overrides automatic switching when you plug in or start a game.",
                  "updates": "Check the release notes for changes to the part that feels different."}
        facts.insert(0, f"{when:%A at %-I:%M %p}. {reason[route]}")
        if len(leads) > 1:
            earlier, other, _ = sorted(leads)[-2]
            facts.insert(1, f"{earlier:%a %-I:%M %p} · {other}.")
        return event + ".", facts, route
    facts.append("I don’t have a complete history of settings or connected devices.")
    return "What feels different?", facts, None
