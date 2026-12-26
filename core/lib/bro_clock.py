# bro clock: the logic. core/libexec/bro-clock runs this with python3 -I.
"""Read or set the date, the time, the time zone, and whether a time server on the internet sets the clock.

The system's own service (timedatectl, org.freedesktop.timedate1) holds all of it. BrOS keeps no copy, so what this
says is what the PC does. A change asks for the password the ordinary way: sudo in a terminal, the desktop's password
window everywhere else.

A PC that also has Windows keeps local time in its hardware clock (LocalRTC). The system writes that clock itself when
the time or the zone is set by hand. A time server only moves the running clock there, so turning it on also writes
the hardware clock once, and Windows starts with the right time.

HYPRBRO_NO_LIVE=1 prints the planned change instead of making it.
"""
import json
import locale
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, available_timezones

sys.path.insert(0, str(Path(__file__).resolve().parent))
SUBS = ["status", "set", "get", "zones"]   # read by `bro lingo check`
SERVER = "time.cloudflare.com"             # core/privacy/20-bros-clock.conf
SYNCED = Path("/run/systemd/timesync/synchronized")   # there once the running time service has an answer
ZONEINFO = Path("/usr/share/zoneinfo")
BUS, OBJECT = "org.freedesktop.timedate1", "/org/freedesktop/timedate1"
# What people call their zone when they do not name a city.
SPOKEN = {"America/New_York": "Eastern", "America/Chicago": "Central", "America/Denver": "Mountain",
          "America/Phoenix": "Arizona", "America/Los_Angeles": "Pacific", "America/Anchorage": "Alaska",
          "Pacific/Honolulu": "Hawaii"}
SAME_CITY = {"America/Sao_Paulo": "São Paulo", "Asia/Ho_Chi_Minh": "Ho Chi Minh City"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")


class Refused(Exception):
    pass


def die(message, code=2):
    print(message, file=sys.stderr)
    sys.exit(code)


def no_live():
    return os.environ.get("HYPRBRO_NO_LIVE") == "1"


def facts(*what):
    """What the system says about itself, by property name."""
    done = subprocess.run(["timedatectl", *(what or ["show"])], capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise Refused("The system’s clock service isn’t answering.")
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)


def server():
    """Who the running time service asks. A server somebody configured themselves shows here too."""
    try:
        asked = facts("show-timesync", "-p", "SystemNTPServers", "-p", "ServerName")
    except (Refused, OSError, subprocess.SubprocessError):
        return SERVER
    return asked.get("ServerName") or (asked.get("SystemNTPServers") or SERVER).split()[0]


# --------------------------------------------------------------------------------------------------- words in and out
try:
    locale.setlocale(locale.LC_TIME, "")
except locale.Error:
    pass


def twelve_hour():
    return bool(re.search(r"%[rIl]", locale.nl_langinfo(locale.T_FMT)))


def say_time(moment):
    return moment.strftime("%-I:%M %p" if twelve_hour() else "%H:%M")


def say(moment):
    return f"{say_time(moment)} on {moment:%A, %B} {moment.day}, {moment.year}"


def city(zone):
    return SAME_CITY.get(zone) or zone.rpartition("/")[2].replace("_", " ")


def hour_minute(words, now):
    """(hour, minute) for "3:15 pm", "15:15", "3 o'clock" or "noon". Without AM or PM it is the one nearer to now."""
    text = words.replace(".", "").replace("o'clock", "").replace("o’clock", "").strip()
    if text in ("noon", "midday", "12 noon"):
        return 12, 0
    if text in ("midnight", "12 midnight"):
        return 0, 0
    match = re.fullmatch(r"(\d{1,2})(?:[:h ]?(\d{2}))?(?::\d{2})?\s*(am|pm|a m|p m)?", text)
    if not match:
        return None
    hour, minute, half = int(match[1]), int(match[2] or 0), (match[3] or "")[:1]
    if minute > 59 or hour > 23 or (half and not 1 <= hour <= 12):
        return None
    if half:
        return hour % 12 + (12 if half == "p" else 0), minute
    if match[1].startswith("0") or not 1 <= hour <= 12:
        return hour, minute
    minutes = now.hour * 60 + now.minute
    return min(((hour % 12 + add) for add in (0, 12)),
               key=lambda h: min((h * 60 + minute - minutes) % 1440, (minutes - h * 60 - minute) % 1440)), minute


def day_of(words, now):
    """The date for "december 24", "24 dec 2026", "12/24", "2026-12-24", "tomorrow". Without a year, the nearest one."""
    text = re.sub(r"\b(the|of|" + "|".join(WEEKDAYS) + r")\b", " ", words.replace(",", " "))
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", " ".join(text.split()))
    near = {"today": 0, "tomorrow": 1, "yesterday": -1}
    if text in near:
        return now.date() + timedelta(near[text])
    year = month = day = None
    if match := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        year, month, day = map(int, match.groups())
    elif match := re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}|\d{2}))?", text):
        month, day = int(match[1]), int(match[2])
        if not locale.nl_langinfo(locale.D_FMT).startswith(("%m", "%-m", "%D")):
            month, day = day, month
        year = int(match[3]) + (2000 if len(match[3]) == 2 else 0) if match[3] else None
    else:
        match = re.fullmatch(r"([a-z]{3,9}) (\d{1,2})(?: (\d{4}))?", text)
        name, number, given = match.groups() if match else (None, None, None)
        if not match and (match := re.fullmatch(r"(\d{1,2}) ([a-z]{3,9})(?: (\d{4}))?", text)):
            number, name, given = match.groups()
        found = [i for i, m in enumerate(MONTHS, 1) if name and m.startswith("sep" if name == "sept" else name)]
        if len(found) != 1:
            return None
        month, day, year = found[0], int(number), int(given) if given else None
    try:
        if year:
            return date(year, month, day)
        return min((date(y, month, day) for y in (now.year - 1, now.year, now.year + 1)),
                   key=lambda d: abs(d - now.date()))
    except ValueError:
        return None


def moment_of(words, now):
    """A date, a time or both, in either order, as the local time to set. The part nobody gave stays as it is."""
    text = re.sub(r"^(to|at)\s+", "", " ".join(words).strip().lower())
    parts = re.sub(r"\s+(at|and)\s+", " ", text).split()
    for cut in range(len(parts) + 1):
        first, second = " ".join(parts[:cut]), " ".join(parts[cut:])
        for day_words, clock_words in ((first, second), (second, first)):
            day = day_of(day_words, now) if day_words else now.date()
            clock = hour_minute(clock_words, now) if clock_words else (now.hour, now.minute, now.second)
            if day and clock and (day_words or clock_words):
                return datetime(day.year, day.month, day.day, *clock)
    return None


def countries():
    names = dict(line.split("\t")[:2] for line in (ZONEINFO / "iso3166.tab").read_text().splitlines()
                 if line and not line.startswith("#"))
    rows = [line.split("\t") for line in (ZONEINFO / "zone.tab").read_text().splitlines()
            if line and not line.startswith("#")]
    known = available_timezones()
    return {row[2]: names.get(row[0], "") for row in rows if row[2] in known} | {"UTC": ""}


def zone_named(words):
    """The zone for a city, a country with one zone, or what people call it ("central time")."""
    def plain(text):
        return re.sub(r"[^a-z0-9]+", " ", text.lower().replace("ã", "a")).strip()
    exact = " ".join(words).strip()
    if exact in available_timezones():
        return exact
    text = re.sub(r"^(to|the) ", "", plain(exact))
    text = re.sub(r"( (standard|daylight))?( time( zone)?)$", "", text)
    places = countries()
    spoken = {plain(name): zone for zone, name in SPOKEN.items()} | {"gmt": "UTC", "london": "Europe/London"}
    if text in spoken:
        return spoken[text]
    for test in (lambda zone: plain(city(zone)) == text, lambda zone: plain(zone) == text,
                 lambda zone: plain(places[zone]) == text,
                 lambda zone: len(text) > 3 and plain(city(zone)).startswith(text)):
        found = [zone for zone in places if test(zone)]
        if len(found) == 1:
            return found[0]
        if found:
            raise Refused("Which one: " + ", ".join(sorted(map(city, found))[:6]) + "?")
    return None


def offset_words(moment):
    minutes = int(moment.utcoffset().total_seconds() // 60)
    if not minutes:
        return "UTC"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{'−' if minutes < 0 else '+'}{hours}" + (f":{rest:02}" if rest else "")


def zones():
    """Every place to choose, for Toggles: the city, its country and how far it is from UTC now."""
    places = countries()
    here = facts().get("Timezone", "")
    if here and here in available_timezones():
        places.setdefault(here, "")
    rows = []
    for zone, country in places.items():
        there = datetime.now(ZoneInfo(zone))
        words = [country, SPOKEN.get(zone, ""), offset_words(there)]
        rows.append({"value": zone, "label": city(zone), "help": " · ".join(word for word in words if word),
                     "minutes": int(there.utcoffset().total_seconds() // 60)})
    first = {zone: place for place, zone in enumerate(SPOKEN)}
    return sorted(rows, key=lambda row: (first.get(row["value"], 99), row["label"]))


# --------------------------------------------------------------------------------------------------------- the changes
class Desktop:
    """timedate1 over D-Bus, all from this one process, so a change of several steps asks for the password once."""
    WAIT = 30 * 60 * 1000   # the password window may wait for a person

    def __init__(self):
        import light_gi  # noqa: F401
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

    def call(self, name, path, interface, method, args):
        try:
            return self.bus.call_sync(name, path, interface, method, args, None, self.Gio.DBusCallFlags.NONE,
                                      self.WAIT, None)
        except self.GLib.Error as error:
            name = self.Gio.DBusError.get_remote_error(error) or ""
            self.Gio.DBusError.strip_remote_error(error)
            raise Refused(name, error.message) from error

    def approve(self):
        """The password for setting the time. The system counts it for the time server and the zone too."""
        subject = ("system-bus-name", {"name": self.GLib.Variant("s", self.bus.get_unique_name())})
        reply = self.call("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                          "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                          self.GLib.Variant("((sa{sv})sa{ss}us)", (subject, BUS + ".set-time", {}, 1, "")))
        if not reply.unpack()[0][0]:
            raise Refused("", "")

    def ntp(self, on):
        self.call(BUS, OBJECT, BUS, "SetNTP", self.GLib.Variant("(bb)", (on, True)))

    def zone(self, zone):
        self.call(BUS, OBJECT, BUS, "SetTimezone", self.GLib.Variant("(sb)", (zone, True)))

    def moment(self, moment):
        self.call(BUS, OBJECT, BUS, "SetTime",
                  self.GLib.Variant("(xbb)", (int(moment.timestamp() * 1000000), False, True)))

    def hardware_clock(self):
        # Setting the time, by one microsecond, is how the system writes the hardware clock in its own keeping.
        self.call(BUS, OBJECT, BUS, "SetTime", self.GLib.Variant("(xbb)", (1, True, True)))


class Terminal:
    """The same steps through sudo, which asks in the terminal and remembers."""
    def run(self, *args):
        done = subprocess.run(["sudo", "timedatectl", *args], stderr=subprocess.PIPE, text=True)
        if done.returncode:
            raise Refused("", done.stderr.strip())

    def approve(self):
        if subprocess.run(["sudo", "-v"]).returncode:
            raise Refused("", "")

    def ntp(self, on):
        self.run("set-ntp", "true" if on else "false")

    def zone(self, zone):
        self.run("set-timezone", zone)

    def moment(self, moment):
        self.run("set-time", moment.strftime("%Y-%m-%d %H:%M:%S"))

    def hardware_clock(self):
        self.moment(datetime.now())


class Plan:
    """HYPRBRO_NO_LIVE=1."""
    def approve(self):
        pass

    def ntp(self, on):
        print(f"(would run: timedatectl set-ntp {'true' if on else 'false'})")

    def zone(self, zone):
        print(f"(would run: timedatectl set-timezone {zone})")

    def moment(self, moment):
        print(f"(would run: timedatectl set-time {moment:%Y-%m-%d %H:%M:%S})")

    def hardware_clock(self):
        print("(would set the hardware clock)")


def system():
    if no_live():
        return Plan()
    return Terminal() if sys.stdin.isatty() else Desktop()


def once_quiet(step):
    """The time service takes a moment to stop, and the time can't be set until it has."""
    for _ in range(40):
        try:
            return step()
        except Refused as stop:
            if "utomatic" not in str(stop.args[-1]):
                raise
            time.sleep(.1)
    return step()


def online():
    """A default route on any interface. Nothing is asked of the network."""
    try:
        if any(row.split()[1] == "00000000" for row in Path("/proc/net/route").read_text().splitlines()[1:]):
            return True
        return any(row.split()[0] == "0" * 32 and row.split()[1] == "00" and row.split()[-1] != "lo"
                   for row in Path("/proc/net/ipv6_route").read_text().splitlines())
    except OSError:
        return False


def set_internet(on):
    before = facts()
    if (before.get("NTP") == "yes") == on:
        return ("The clock already sets itself from the internet. It asks " + server() + ".") if on else \
            "The clock doesn’t set itself from the internet."
    if on and before.get("CanNTP") == "no":
        raise Refused("This PC has no time service to turn on.")
    act = system()
    shared = on and before.get("LocalRTC") == "yes"
    if shared:
        act.approve()
    act.ntp(on)
    if shared and not no_live() and online():
        for _ in range(80):
            if SYNCED.exists():
                act.ntp(False)
                try:
                    once_quiet(act.hardware_clock)
                finally:
                    act.ntp(True)
                break
            time.sleep(.1)
    return f"The clock sets itself from the internet now. It asks {SERVER}." if on else \
        "The clock no longer sets itself from the internet."


def set_moment(words):
    now = datetime.now()
    moment = moment_of(words, now)
    if not moment:
        raise Refused("Say a time like 3:15 PM, or a date like December 24.")
    if not 2025 <= moment.year <= 2099:
        raise Refused("Say a year from 2025 to 2099.")
    before = facts()
    act = system()
    was_on = before.get("NTP") == "yes"
    if was_on:
        act.approve()
        act.ntp(False)
    once_quiet(lambda: act.moment(moment))
    return "It’s " + say(moment) + "." + (" The clock no longer sets itself from the internet." if was_on else "")


def set_zone(words):
    zone = zone_named(words)
    if not zone:
        raise Refused("Say a nearby city, like Chicago or Tokyo.")
    if facts().get("Timezone") != zone:
        system().zone(zone)
    return f"The time zone is {city(zone)}. It’s " + say_time(datetime.now(ZoneInfo(zone))) + " there."


def bar(*words):
    """The clock on the bar belongs to Top Shelf. It keeps what somebody typed as one line (clock_form.py)."""
    done = subprocess.run([Path(__file__).resolve().parents[2] / "topshelf/bin/bro-shelf", *words],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if done.returncode:
        raise Refused((done.stderr.strip().splitlines() or ["The bar isn’t answering."])[-1].removeprefix("bro shelf: "))
    return json.loads(done.stdout) if words == ("clock",) else None


def set_bar(words):
    """The clock on the bar, from an example like WED DEC 12 3:45 PM."""
    import clock_form
    text = " ".join(words)
    low = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    now = bar("clock")
    if low in ("deck", "the deck s", "the deck s own", "default"):
        act = ("unset", "clock_form")
    else:
        some = clock_form.parts(now["form"])
        if low in ("12 hour", "12 hours", "24 hour", "24 hours"):
            form = clock_form.written(clock_form.with_hours(some, low[:2] == "12"))
        elif low in ("with the date", "without the date"):
            form = clock_form.written(clock_form.with_date(some, low == "with the date"))
        elif low == "weekday first":
            form = clock_form.written(clock_form.weekday_first(some))
        else:
            try:
                form = clock_form.read(text, now["form"])
            except ValueError as problem:
                raise Refused(str(problem)) from problem
        act = ("set", "clock_form", form)
    if no_live():
        print("(would run: bro shelf " + " ".join(act) + ")")
        shown = act[2] if act[0] == "set" else now["form"]
    else:
        bar(*act)
        shown = bar("clock")["form"]
    said = "The clock on the bar says " + clock_form.show(clock_form.parts(shown))
    return said if said.endswith(".") else said + "."


def status():
    now, state = datetime.now(), facts()
    print("It’s " + say(now) + ".")
    print("Time zone: " + city(state.get("Timezone", "UTC")))
    if state.get("NTP") == "yes":
        print("The clock sets itself from the internet. It asks " + server() + ".")
    else:
        print("The time comes from this PC’s own clock. “bro set the clock from the internet” has " + SERVER + " set it.")
    return 0


def get(name=""):
    state = facts()
    on = state.get("NTP") == "yes"
    now = {"clock.internet": on, "clock.time": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "clock.zone": state.get("Timezone", "UTC"), "clock.server": server() if on else SERVER}
    if name in ("", "bar"):
        import clock_form
        try:
            now["clock.bar"] = clock_form.show(clock_form.parts(bar("clock")["form"]))
        except (Refused, OSError, ValueError):      # no bar on this PC
            now["clock.bar"] = ""
    if name:
        value = now["clock." + name]
        print({True: "on", False: "off"}.get(value, value))
    else:
        print(json.dumps(now))
    return 0


def main(argv):
    if not argv or argv == ["status"]:
        return status()
    if argv[0] in ("-h", "--help", "help"):
        print("bro clock\nbro clock set time 3:15 PM\nbro clock set date December 24\nbro clock set zone Chicago\n"
              "bro clock set internet on|off\nbro clock set bar WED DEC 12 3:45 PM")
        return 0
    if argv[0] == "get" and (len(argv) == 1 or argv[1:] in (["internet"], ["time"], ["zone"], ["server"], ["bar"])):
        return get(*argv[1:])
    if argv == ["zones"]:
        print(json.dumps(zones()))
        return 0
    if argv[0] != "set" or len(argv) < 3:
        die("bro clock: try “bro clock set time 3:15 PM” or “bro clock set internet on”.")
    what, words = argv[1], argv[2:]
    if what == "internet":
        choice = {"on": True, "true": True, "off": False, "false": False}.get(" ".join(words).lower())
        if choice is None:
            die("bro clock set internet: on or off.")
        said = set_internet(choice)
    elif what in ("time", "date"):
        said = set_moment(words)
    elif what == "zone":
        said = set_zone(words)
    elif what == "bar":
        said = set_bar(words)
    else:
        die("bro clock set: time, date, zone, internet or bar.")
    print(said)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Refused as stop:
        name, *why = stop.args
        # A closed password window comes back without words, or as one of polkit's own error names.
        closed = why and (not why[0] or re.search(r"NotAuthorized|AccessDenied|AuthorizationRequired", name))
        die("Setting the clock needs your password." if closed else why[0] if why else name, 1)
    except (OSError, subprocess.SubprocessError) as error:
        die(f"The system’s clock service isn’t answering: {error}", 1)
