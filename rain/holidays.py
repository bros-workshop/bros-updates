"""Which days BrOS notices, and whether this is a good moment.

Christmas: snow behind the windows, from six in the evening on December 24 until December 25 is over. It settles on them.

New Year's Eve: from six in the evening a few far-off fireworks go off behind the windows, more of them as midnight comes
closer. The last two minutes are quiet. Then one show at local midnight, once for each new year. If the moment is wrong,
the show waits up to an hour and is then left out.

rain/watch.py asks. Nothing here starts, waits or draws. `rain/due` answers the first question for systemd, in shell.
"""
import json
import os
from pathlib import Path
import random
import subprocess
import time

EVENING = 18            # The hour it starts on December 24 and 31.
LATE = 3600             # How long after midnight a show may still start, in seconds.
STRAGGLERS = 40 * 60    # The last far-off ones, after midnight.
HUSH = 120              # Quiet before midnight.
CLIMB = 11              # The show starts this early: one spark climbs for the last ten seconds.
SHOW = 64               # Longer than any show.
SETTLED = 15            # A late show waits this long after sign-in.
AGAIN = 3               # How often a running show asks whether it still may.
LOW = 15                # Battery percent at which nothing extra is drawn.
LISTEN = 60             # How often falling snow asks whether a call has begun, in seconds. A window that opens asks sooner.
HOT = {"hellfire"}      # On these Decks snow melts on the way down, and none of it settles.
PICTURE = 16 / 9        # Every picture in skies.json.
SETTING, RECORD = "holidays.json", "holidays-shown.json"


def read(path):
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled(state):
    return read(Path(state) / SETTING).get("enabled") is not False


def new_year(now):
    """-> (midnight, the year it starts) from the evening before until the last late show, in this PC's time zone."""
    time.tzset()  # Somebody may have changed the time zone since.
    at = time.localtime(now)
    year = at.tm_year + (at.tm_mon == 12)
    midnight = time.mktime((year, 1, 1, 0, 0, 0, 0, 0, -1))
    evening = time.mktime((year - 1, 12, 31, EVENING, 0, 0, 0, 0, -1))
    return (midnight, year) if evening <= now < midnight + LATE else None


def christmas(now):
    """-> when it is over, from the evening of December 24 on."""
    time.tzset()
    at = time.localtime(now)
    if at.tm_mon == 12 and (at.tm_mday == 25 or at.tm_mday == 24 and at.tm_hour >= EVENING):
        return time.mktime((at.tm_year, 12, 26, 0, 0, 0, 0, 0, -1))


def april(now):
    """-> the year, on the first of April."""
    time.tzset()
    at = time.localtime(now)
    return at.tm_year if (at.tm_mon, at.tm_mday) == (4, 1) else None


def next_evening(now):
    """When the next of them begins."""
    time.tzset()
    year = time.localtime(now).tm_year
    return min(at for one in (year, year + 1) for month, day, hour in ((4, 1, 0), (12, 24, EVENING), (12, 31, EVENING))
               if (at := time.mktime((one, month, day, hour, 0, 0, 0, 0, -1))) > now)


def remember(record, what, year):
    """Written before it plays, so that nothing can play it twice."""
    record.parent.mkdir(parents=True, exist_ok=True)
    told = read(record) | {what: year}
    new = record.with_name(f".{record.name}.{os.getpid()}")
    new.write_text(json.dumps(told) + "\n")
    os.replace(new, record)


# ---- the evening
class Evening:
    """What to do right now, and when to ask again. It remembers nothing a crash could lose but the next far-off one."""

    def __init__(self, state, seed=None):
        self.record = Path(state) / RECORD
        self.chance = random.Random(seed)
        self.due = self.born = None

    def shown(self):
        return read(self.record).get("fireworks")

    def remember(self, year):
        remember(self.record, "fireworks", year)

    def gap(self, left):
        """Seconds until the next far-off one. `left` is how long until midnight."""
        if left < 0:
            return self.chance.uniform(70, 200)
        hours = left / 3600
        least, most = (170, 420) if hours > 4 else (120, 300) if hours > 2 else (70, 190) if hours > 1 else (35, 100)
        return self.chance.uniform(least, most)

    def look(self, now, clear, showing=False):
        """-> (what, details, when to ask again). `clear()` says whether anything may be drawn; it is asked last."""
        if self.born is None:
            self.born = now
        party = new_year(now)
        if not party:
            self.due = None
            return None, None, next_evening(now)
        midnight, year = party
        left = midnight - now
        done = self.shown() == year
        if left <= 0 and not done and showing:
            # It is up there already: the spark has just reached the top.
            self.remember(year)
            return None, None, now + AGAIN
        if showing:
            return ("stop", None, now + AGAIN) if not clear() else (None, None, min(now + AGAIN, midnight) if left > 0 else now + AGAIN)
        if not done and left <= CLIMB:
            if left <= 0 and 0 <= now - self.born < SETTLED:
                return None, None, self.born + SETTLED
            if not clear():
                return None, None, midnight if left > 0 else now + 30
            if left <= 0:
                self.remember(year)
                self.due = now + SHOW + 45
            return "show", {"year": year, "midnight": midnight if left > 2 else 0}, midnight if left > 2 else now + AGAIN
        if left < 0 and (now - midnight > STRAGGLERS):
            return None, None, midnight + LATE
        if self.due is None:
            # The first one comes soon, so that somebody who has just sat down sees that tonight is different.
            self.due = now + self.chance.uniform(12, 45)
        if 0 < left <= HUSH:
            self.due = max(self.due, midnight + SHOW + 45)
            return None, None, midnight - CLIMB if not done and left > CLIMB else midnight + 1
        if now < self.due:
            stop = midnight - HUSH if left > HUSH else midnight + LATE
            return None, None, min(self.due, stop)
        self.due = now + self.gap(left)
        count = self.chance.choice((1, 1, 2) if left > 7200 else (1, 2, 2, 3) if left > 1800 or left < 0 else (2, 3, 3, 4))
        return ("volley", {"count": count}, self.due) if clear() else (None, None, self.due)


class Prank:
    """The first of April. It comes once a year, in the middle of an ordinary day and never at its start: 20 to 90 minutes
    after somebody sat down, if they are still there and did something. Nobody says beforehand that it exists."""

    WAIT = 20 * 60, 90 * 60     # Seconds after the first sign of somebody.
    MORNING = 8                 # Whoever is still up from the night before gets theirs after breakfast.
    USED = 12                   # Windows that opened, closed or were turned to.
    HERE = 180                  # Somebody is still there if the last of those is not older than this many seconds.

    def __init__(self, state, seed=None):
        self.record = Path(state) / RECORD
        self.chance = random.Random(seed)
        self.forget()

    def forget(self):
        self.due, self.last, self.count = None, 0, 0

    def heard(self, now):
        """A window opened, closed or was turned to."""
        if not april(now) or time.localtime(now).tm_hour < self.MORNING:
            return
        self.count += 1
        self.last = now
        # A clock that was set back would keep it waiting for hours.
        if self.due is None or self.due - now > self.WAIT[1]:
            self.due = now + self.chance.uniform(*self.WAIT)

    def look(self, now, clear):
        """-> (the year to play or None, when to ask again or None). `clear()` is asked last."""
        year = april(now)
        if not year:
            self.forget()
            return None, None
        if read(self.record).get("april") == year or self.due is None:
            return None, None
        if now < self.due:
            return None, self.due
        if self.count < self.USED or not 0 <= now - self.last <= self.HERE or not clear():
            return None, now + self.chance.uniform(45, 100)
        remember(self.record, "april", year)
        return year, None


# ---- is this a good moment?
def away(monitors, runtime=None):
    """The lock screen is up, or every screen is dark."""
    if any("LOCK" in (m.get("solitaryBlockedBy") or []) for m in monitors):
        return True
    runtime = Path(runtime or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    return (runtime / "bouncer.sock").exists() or not any(m.get("dpmsStatus", True) for m in monitors)


def full_screen(monitors, clients):
    """A game, a film or a talk fills a screen somebody can see."""
    seen = {m["activeWorkspace"].get("id") for m in monitors} | {(m.get("specialWorkspace") or {}).get("id") for m in monitors}
    return any(w.get("mapped") and not w.get("hidden") and w.get("fullscreen", 0) & 2
               and (w.get("workspace", {}).get("id") in seen or w.get("pinned")) for w in clients)


def watched(monitors):
    """A screen is recorded, copied or shared. The compositor knows, whoever does it and since when."""
    return any("RECORD" in (m.get("directScanoutBlockedBy") or []) for m in monitors)


def curtain(layers):
    """The screensaver or the power menu is up."""
    return any(one.get("namespace", "").startswith(("hyprbro-zone", "hyprbro-saver", "hyprbro-peace"))
               for output in layers.values() for level in (output.get("levels") or {}).values() for one in level)


def ours(pid):
    """BrOS's own ear for "Hey Bro", which is no call."""
    try:
        parent = Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()[1]
        return any(name in Path(f"/proc/{who}/cmdline").read_text() for who in (int(pid), parent) for name in ("/bigbro/", "/speakeasy/"))
    except (OSError, ValueError, IndexError, TypeError):
        return False


def on_air(objects, mine=ours):
    """A microphone, a camera or the screen is going somewhere: a call, a stream or a recording."""
    nodes = [o for o in objects if str(o.get("type", "")).endswith(":Node")]
    clients = {o.get("id"): ((o.get("info") or {}).get("props") or {}).get("application.process.id") for o in objects
               if str(o.get("type", "")).endswith(":Client")}
    for node in nodes:
        props = (node.get("info") or {}).get("props") or {}
        kind = props.get("media.class", "")
        if kind == "Stream/Input/Video" or str(props.get("media.role", "")).lower() in ("communication", "phone"):
            return True
        if (kind == "Stream/Input/Audio" and str(props.get("stream.capture.sink", "")).lower() != "true"
                and str(props.get("stream.monitor", "")).lower() != "true"
                and not mine(clients.get(props.get("client.id")) or props.get("application.process.id"))):
            return True
    return False


def audio_graph():
    try:
        out = subprocess.run(["pw-dump", "--no-colors"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=2, check=True).stdout
        found = json.loads(out)
        return found if isinstance(found, list) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def updating(home, locks="/proc/locks"):
    """An update, an undo or an install holds the lock on the home folder (core/lib/update.py)."""
    try:
        node = str(os.stat(home).st_ino)
        return any(words[1:2] == ["FLOCK"] and words[5].rpartition(":")[2] == node
                   for words in map(str.split, Path(locks).read_text().splitlines()) if len(words) > 5)
    except OSError:
        return False


def low_battery(supplies=None):
    """This PC runs on its own battery, and there is not much left. A mouse has a battery too, and says so."""
    def say(path):
        try:
            return path.read_text().strip()
        except OSError:
            return ""
    try:
        found = sorted(Path(supplies or os.environ.get("HYPRBRO_SEND_SYSFS", "/sys/class/power_supply")).iterdir())
    except OSError:
        return False
    for one in found:
        if say(one / "type") == "Battery" and say(one / "scope") != "Device" and say(one / "status") == "Discharging":
            left = say(one / "capacity")
            if left.isdigit() and int(left) <= LOW:
                return True
    return False


# ---- what the snow has to know
def snow_line(monitor, clients, mood, winks="="):
    """The windows of this screen, for rain/snow.hpp. The ones on its other workspaces keep the snow they have.
    One that floats gets none: nobody tells us when a hand drags it away from under its snow.

    mood: "falls"; "rests", when nobody can see the wallpaper; "hides", when it has to go. winks: from winks().
    """
    wide = across(monitor)[0]
    seen = {monitor["activeWorkspace"].get("id"), (monitor.get("specialWorkspace") or {}).get("id")} - {None, 0}
    out = [f"{wide / monitor['scale']:.2f}", mood, winks]
    for w in clients:
        if w.get("mapped") and not w.get("floating") and w["monitor"] == monitor["id"]:
            here = not w.get("hidden") and (w["workspace"]["id"] in seen or w.get("pinned"))
            (x, y), (wide, tall) = w["at"], w["size"]
            out.append(f"{w['address']},{int(bool(here))},{x - monitor['x']},{y - monitor['y']},{wide},{tall}")
    return ";".join(out)


# ---- colors and places
def colors(palette):
    """The Deck's own, each once."""
    found = [*(palette.get("rainbow") or []), palette.get("accent"), palette.get("accent2")]
    out = []
    for one in found:
        if isinstance(one, str) and len(one) == 7 and one[0] == "#" and one[1:].lower() not in out:
            try:
                int(one[1:], 16)
            except ValueError:
                continue
            out.append(one[1:].lower())
    return ",".join(out or ["ffcf70", "ff7d6b", "7dc8ff"])


def across(monitor):
    """Its size in pixels, the way it is turned."""
    size = monitor["width"], monitor["height"]
    return size[::-1] if monitor.get("transform", 0) % 2 else size


def crop(width, height):
    """-> two functions, from a place in a picture to the same place on this screen, which shows it cropped to fit."""
    shape = width / height
    wide, tall = max(1, PICTURE / shape), max(1, shape / PICTURE)
    return lambda v: round((v - .5) * wide + .5, 4), lambda v: round((v - .5) * tall + .5, 4)


def panel(walls, workspace):
    cycle = walls.get("cycle") or []
    if not cycle:
        return ""
    if workspace < 1:
        workspace = 1
    return walls.get("by_workspace", {}).get(str(workspace)) or cycle[
        0 if walls.get("rule") == "first" and workspace > len(cycle) else (workspace-1) % len(cycle)]


def art_paths(root, store, paths):
    """Every path under which one of our pictures can be on the screen."""
    import hashlib
    out = set()
    for path in paths:
        art = root / "longboard/decks" / path
        try:
            digest = hashlib.sha256(art.read_bytes()).hexdigest()[:16]
        except OSError:
            continue
        out.update((str(art), str(store / (digest + ".jpg")), str(art.resolve())))
    return out


def skies(root, store):
    """-> what skies.json knows, by the path of the picture."""
    known = read(root / "rain/skies.json")
    return {path: known[name] for name in known if name for path in art_paths(root, store, [name])} or {"": None}


def winks(known, width, height):
    """What a picture does with snow, on this screen. -> what Snow::behold in snow.hpp takes. "=" is nothing.

    In skies.json: ["ring", color, [left, right], [top, bottom], how strong the reflections are], ["glow", color far away,
    color close by, [left, right], [top, bottom], reflections], ["light", color or "rainbow", how wide, line], ["slip", how wide, line],
    ["lamp", color, [x, y], reach], ["ledge", how deep in pixels of the desktop, line], ["eclipse", color far away, color close by, [x, y], radius],
    ["crescent", color, color, [left, right], [top, bottom]].
    """
    if not known or not known.get("snow") or not width or not height:
        return "="
    x, y = crop(width, height)
    tall = y(1) - y(0)
    out = []
    for kind, *rest in known["snow"]:
        dyes = [rest.pop(0).lstrip("#").replace("rainbow", "0") for _ in range(2) if isinstance(rest[0], str)] or ["0"]
        line = ""
        if kind in ("ring", "glow", "crescent"):
            (left, right), (top, bottom), *mirror = rest
            numbers = [max(0, x(left)), min(1, x(right)), y(top), y(bottom), *(mirror or [0])]
        elif kind in ("lamp", "eclipse"):
            numbers = [x(rest[0][0]), y(rest[0][1]), round(rest[1] * tall, 4)]
        else:
            numbers = [rest[0] if kind == "ledge" else round(rest[0] * tall, 4)]
            line = ",".join(f"{x(a)}:{y(b)}" for a, b in rest[1])
        numbers += [0] * (5 - len(numbers))
        out.append(f"={kind},{dyes[0]},{dyes[-1]}," + ",".join(map(str, numbers)) + "/" + line)
    return ";".join(out)


def sky(known, width, height, hills=True):
    """A picture's sky on this screen. -> what Sky::read in fireworks.hpp takes."""
    if not known or not width or not height:
        return "//"
    x, y = crop(width, height)
    water = "{},{}".format(y(known["water"][0]), known["water"][1]) if known.get("water") else ""
    if not hills:  # The show at midnight: no hills, and the place where the picture has room for the year.
        year = known.get("year")
        return f"/{water}/" + ("/" + ",".join(map(str, (x(year[0]), y(year[1]), *year[2:]))) if year else "")
    zones = []
    for left, right, top, bottom in known.get("zones", []):
        spot = max(.02, x(left)), min(.98, x(right)), max(.03, y(top)), min(.97, y(bottom))
        if spot[1] - spot[0] > .05 and spot[3] - spot[2] > .05:
            zones.append(",".join(map(str, spot)))
    return ":".join(zones) + f"/{water}/" + ":".join(f"{x(a)},{y(b)}" for a, b in known.get("ridge", []))
