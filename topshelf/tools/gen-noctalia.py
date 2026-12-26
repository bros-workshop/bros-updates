#!/usr/bin/env python3
"""Top Shelf: generate the Noctalia config layer (`~/.config/noctalia/topshelf.toml`).

Noctalia merges every ~/.config/noctalia/*.toml alphabetically, then the GUI overrides in
~/.local/state/noctalia/settings.toml. This file only sets what Top Shelf owns: the bar lanes, the Top Shelf
widget instances, the plugin's deck colors, and where OSD/toasts appear. The user's own config.toml keeps
the bar styling unless there is none (fresh machine), in which case a HyprBro bar style is emitted too.

    gen-noctalia.py [--profile cockpit|hud|island|arcade|neon] [--deck deck.json] [--send LEVEL] [--rig rig.json]
                    [--base ~/.config/noctalia] [--bailed]          > topshelf.toml

Stdlib only. Deterministic output (same inputs -> same bytes), so callers can skip rewrites that change nothing.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover - python < 3.11
    tomllib = None

PLUGIN = "hyprbro/topshelf"
PLUGIN_PREF_DEFAULTS = {"chill_factor": 2, "island_width": 440, "bar_height": 0, "pause_fullscreen": True}

PRISM_CONTROLS = json.loads(Path(__file__).with_name("prism-controls.json").read_text())
PRISM_DEFAULTS = {f"prism_{key}": default for key, _, _, default, *_ in PRISM_CONTROLS}


DEFAULT_PALETTE = {
    "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"],
    "accent": "#38d9de", "accent2": "#b669ff",
    "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
}

# deck.topshelf.* keys (documented in topshelf/README.md and proposed to longboard/SCHEMA.md via REQUESTS.md)
SHAPE_DEFAULTS = {"placement": "attached", "side_margin": 0, "top_margin": 8,
                  "corners": "round", "opacity": 72, "trim": "none"}

# clock_form is the clock as somebody typed it (core/lib/clock_form.py). clock_date and clock_format are what a Deck or
# an older pick may still say, for as long as nobody typed one.
CLOCK_DEFAULTS = {"clock_position": "layout", "clock_size": "normal", "clock_date": "show", "clock_format": "24h",
                  "clock_style": "one-line", "clock_form": None}


DEFAULT_TS = {
    **CLOCK_DEFAULTS,
    "clock_pm": "letters",         # letters | dot: a dot after noon, on a 12-hour clock of two lines
    "pill_finish": "clear",
    **SHAPE_DEFAULTS,
    "profile": "cockpit",          # cockpit | hud | island | arcade | neon
    "meter_layout": "labels-right",
    "history_style": "columns",
    "meter_style": "led",          # led | bar | ring | slashes
    "meter_colors": "deck",        # deck | heat | accent
    "segments": 8,
    "sparklines": True,
    "accent_style": "rainbow",     # rainbow (deck rainbow edges + glow on active/selected) | accent (one color)
    "app_icon_style": "deck",      # deck accent mask | original colors
    "spark_style": "rainbow",      # rainbow (deck rainbow by value) | time (rainbow along time) | accent
    "net_spark": "split",          # split (download cool / upload warm) | mirror (upload above a baseline) | accent
    "values": True,
    "period_ms": 2000,
    "island_hold_ms": None,        # None = Noctalia plugin default or its GUI override
    **dict.fromkeys(PLUGIN_PREF_DEFAULTS),
    "island": True,
    "island_events": None,         # None = the profile's default list
    "viz": False,                  # LED spectrum next to media (full-send only; keeps a PipeWire capture open)
    "toasts": "top_center",        # top_center | keep
    "weather": None,               # None = keep the user's weather widget if they had one
    "idle_seconds": 90,
    "extra_start": [],             # extra widget names appended to a lane, e.g. ["local/wifi-rate:rate"]
    "extra_center": [],
    "extra_end": [],
    "show_usage": False,           # weekly Claude and Codex allowance, only for people who turn it on
    "show_battery": True,          # only the battery widget, independent of power readings
    "battery_skin": "boost",
    "battery_hearts": "five",
    "battery_pixel": False,
    "battery_colors": None,        # None = meter_colors
    "meter_color_overrides": {},   # per meter: {"temp": "heat", "cpu": "accent"}
    "charger_sound": "auto",       # auto | boombox | noctalia
    "power_button": True,          # Send-colored power button (opens `bro peace` / Noctalia's session panel)
    "panels": "house",             # house | keep: restyle Noctalia's own panels (sharp glass, neon edge)
    "replace_panels": True,        # volume -> Top Shelf audio panel, network -> Wi-Fi picker (SUPER+X: see REPORT)
    "peace": True,                 # route Noctalia's session actions through Peace Out (`bro peace ...`) when it is live
    "rack_split": False,           # True: meters on both flanks (two rack widgets = two bar commits per tick)
    "meters": None,                # cockpit rack: which meters, in order (None = cpu gpu ram temp net watts)
    "looks": {},                   # a look somebody picked for one piece: {"internet": "wakes-up"} (lib/shelfbar.py)
    "bar": None,                   # a bar of their own, made of pieces. None = the one the settings here make
    "bars": {},                    # the bars they saved by name
    "workspaces": "gems",          # gems | cube | classic | dots | numbers
    # who shows notifications (one owner): prism | prism_deck (the BrOS Noctalia toast, angelic or deck rainbow),
    # island (the Top Shelf island mirror), classic (Noctalia's stock toast). None = derived: a saved island_events
    # that lists "notifications" keeps the island (migration), otherwise prism.
    "notify_style": None,
    **PRISM_DEFAULTS,
}

KNOWN_METERS = ["cpu", "gpu", "ram", "swap", "temp", "gputemp", "disk", "net", "watts"]

ISLAND_EVENTS = {
    "cockpit": ["volume", "brightness", "media", "charging", "recording", "send", "deck", "timer", "notifications"],
    "island": ["volume", "brightness", "media", "charging", "recording", "send", "deck", "timer", "notifications"],
    "hud": [],
    "arcade": [],
    "neon": [],
}

TS_ENUMS = {
    "clock_position": ("layout", "left", "center"),
    "clock_date": ("show", "hide"),
    "clock_size": ("small", "normal", "large"),
    "clock_format": ("12h", "24h"),
    "clock_style": ("one-line", "two-lines"),
    "clock_pm": ("letters", "dot"),
    "placement": ("attached", "floating"),
    "corners": ("round", "cut", "square"),
    "trim": ("none", "line", "neon"),
    "pill_finish": ("clear", "prism", "crystal", "matte"),
    "profile": tuple(ISLAND_EVENTS),
    "meter_layout": ("labels-right", "four-questions", "horizon", "wings", "twin-dials", "spine", "headline"),
    "history_style": ("columns", "range", "signs", "dials", "classic"),
    "meter_style": ("led", "bar", "ring", "slashes"),
    "meter_colors": ("deck", "heat", "accent"),
    "accent_style": ("rainbow", "accent"),
    "app_icon_style": ("deck", "original"),
    "spark_style": ("rainbow", "time", "accent"),
    "net_spark": ("split", "mirror", "accent"),
    "toasts": ("top_center", "keep"),
    "battery_skin": ("boost", "hearts", "coins", "ammo", "reactor", "segments", "potion", "slashes"),
    "battery_hearts": ("three", "five"),
    "battery_colors": (None, "deck", "heat", "accent"),
    "charger_sound": ("auto", "boombox", "noctalia"),
    "panels": ("house", "keep"),
    "workspaces": ("gems", "cube", "classic", "dots", "numbers"),
    "notify_style": (None, "prism", "prism_deck", "island", "classic"),   # null = derived (migration or prism)
    **{f"prism_{key}": tuple(limits[0]) for key, _, _, default, *limits in PRISM_CONTROLS if isinstance(default, str) and limits},
}

NOTIFY_STYLES = TS_ENUMS["notify_style"][1:]
NOTIFY_DEFAULT = "prism"
NEEDS_NATIVE_NOTICE = "Needs a BrOS update. Until then notifications use the classic toast."

# The BrOS Noctalia package lists what it adds in a static marker (readable while the shell is down); stock
# Noctalia warns about unknown [notification] keys, so the bros_* keys are written only when the marker (or the
# running shell's `noctalia msg status` flag, passed in by the hook as --prism-status) says Prism is there.
CAPS_PATH = "/usr/share/noctalia/bros-capabilities"


def prism_capable(status=None, caps_path=None, feature="prism_toast") -> bool:
    """Marker first, then the running shell's status flag (True/False/None), else absent."""
    path = Path(caps_path or os.environ.get("TS_NOCTALIA_CAPS") or CAPS_PATH)
    try:
        for line in path.read_text().splitlines():
            words = line.split("#", 1)[0].split()
            if len(words) >= 2 and words[0] == feature and words[1] == "1":
                return True
    except (OSError, UnicodeDecodeError):
        pass
    return bool(status)


def island_owns_now(base: str | None) -> bool:
    """Does the layer this machine runs today send notifications to the island? (an install from before
    notify_style existed: its island keeps them until the user picks)"""
    if not base or os.environ.get("TS_NOTIFY_RESET") == "1":
        return False
    try:
        text = (Path(base).expanduser() / "topshelf.toml").read_text()
    except (OSError, UnicodeDecodeError):
        return False
    return "[notification.filter.topshelf_island]" in text


def notify_plan(ts: dict, capable: bool, island_now: bool = False) -> dict:
    """Which notify_style is chosen, where that came from, and what actually runs on this machine."""
    chosen, source = ts.get("notify_style"), "saved"
    if chosen not in NOTIFY_STYLES:
        saved_events = ts.get("island_events")
        if isinstance(saved_events, list) and "notifications" in saved_events or island_now:
            chosen, source = "island", "migrated"      # keep the user's island until they pick
        else:
            chosen, source = NOTIFY_DEFAULT, "default"
    needs_native = chosen in ("prism", "prism_deck") and not capable
    return {"notify_style": chosen, "source": source, "effective": "classic" if needs_native else chosen,
            "needs_native": needs_native, "prism_capable": bool(capable),
            "notice": NEEDS_NATIVE_NOTICE if needs_native else ""}


def island_events_for(events: list, effective: str, profile: str) -> list:
    """The island's notification chip follows notify_style (one source of truth): only the island style mirrors
    notifications; every other style leaves them to the one toast owner."""
    events = [e for e in events if e != "notifications"] if effective != "island" else list(events)
    if effective == "island" and profile != "hud" and "notifications" not in events:
        events.append("notifications")
    return events


LOCAL_RANGES = {
    "side_margin": (0, 36), "top_margin": (1, 32), "opacity": (20, 100),
    "segments": (4, 16), "period_ms": (1000, 10000), "island_hold_ms": (500, 10000),
    "chill_factor": (1, 5), "island_width": (240, 900), "bar_height": (0, 120),
    **{f"prism_{key}": (limits[0], limits[1]) for key, _, _, default, *limits in PRISM_CONTROLS if type(default) is int},
}


# A bar of somebody's own comes along when they change Decks. False: it shows on the Deck it was made on.
OWN_BAR_COMES_ALONG = True


def shelf_bar():
    """lib/shelfbar.py, loaded only for a bar of somebody's own."""
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import shelfbar
    return shelfbar


def validate_local(key, value):
    if key not in DEFAULT_TS:
        raise ValueError(f"unknown Shelf setting {key!r}. Choose: " + ", ".join(sorted(DEFAULT_TS)))
    choices = TS_ENUMS.get(key)
    if choices is not None:
        if value not in choices:
            valid = ", ".join("null" if choice is None else choice for choice in choices)
            raise ValueError(f"{key} expects one of: {valid}")
    elif key == "clock_form":
        if value is not None:
            clock_forms().read(value)
    elif key in ("looks", "bar", "bars"):
        raise ValueError("the bar's pieces have words of their own: “bro put the clock on the left”, “bro use Wakes up for the internet”")
    elif type(DEFAULT_TS[key]) is bool or key in ("weather", "pause_fullscreen"):
        if type(value) is not bool and not (key == "weather" and value is None):
            raise ValueError(f"{key} expects true or false" + (" or null" if key == "weather" else ""))
    elif key in LOCAL_RANGES:
        low, high = LOCAL_RANGES[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} expects an integer from {low} to {high}")
    elif key == "prism_spectrum":
        if not isinstance(value, str) or (value and not re.fullmatch(
            r"\s*#[0-9a-fA-F]{6}(\s*,\s*#[0-9a-fA-F]{6}){0,7}\s*", value
        )):
            raise ValueError("prism_spectrum expects up to eight comma-separated #RRGGBB colors, or an empty string")
    elif key in ("extra_start", "extra_center", "extra_end"):
        if not isinstance(value, list) or any(not isinstance(v, str) or not re.fullmatch(r"[\w:./-]+", v) for v in value):
            raise ValueError(f"{key} expects a list of widget IDs")
    elif key in ("meters", "island_events") and value is not None:
        choices = KNOWN_METERS if key == "meters" else ISLAND_EVENTS["cockpit"]
        if not isinstance(value, list) or any(item not in choices for item in value):
            raise ValueError(f"{key} expects null or a list of: " + ", ".join(choices))
    elif key == "meter_color_overrides":
        colors = TS_ENUMS["meter_colors"]
        if not isinstance(value, dict) or any(k not in KNOWN_METERS or v not in colors for k, v in value.items()):
            raise ValueError(f"{key} expects meters ({', '.join(KNOWN_METERS)}) "
                             f"mapped to colors ({', '.join(colors)})")


def change_local(d: dict, op: str, key: str, value=None) -> None:
    """One change to your own choices (topshelf.json), with whatever goes along with it. `bro shelf` and Studio's
    try-on (lib/tryon.py) both come through here."""
    if op == "unset":
        gone = d.pop(key, None)
        if key == "island_events" and "notifications" in (gone or []) and d.get("notify_style") == "island":
            del d["notify_style"]   # ticking that chip picked the island, so its reset lets go of it too
    else:
        validate_local(key, value)
        if op == "merge":
            d.setdefault(key, {}).update(value)
        else:
            d[key] = value
            if op == "hearts":
                d["battery_skin"] = "hearts"
    # one source of truth for who shows notifications: the island's "notifications" chip is notify_style = island
    events = d.get("island_events")
    if key == "island_events" and op == "set" and isinstance(events, list):
        if "notifications" in events:
            d["notify_style"] = "island"
        elif d.get("notify_style") == "island" or "notify_style" not in d:
            d["notify_style"] = "prism"   # an explicit pick: an island-era layer must not migrate it back
    elif key == "notify_style" and isinstance(events, list):
        if d.get("notify_style") == "island" and "notifications" not in events:
            events.append("notifications")
        elif d.get("notify_style") != "island" and "notifications" in events:
            events.remove("notifications")
    if key.startswith("clock_f") or key == "clock_date":
        clock_choice(d, key)
    if op == "set" and d.keys() & {"bar", "looks"}:
        shelf_bar().follow(d, key, value)


def edit_local(path: Path, change) -> dict:
    """Your own choices, changed in one step: every writer takes the same lock, and `change` sees what is saved now."""
    import fcntl
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_symlink():
            raise ValueError("check the link at topshelf.json before editing.")
        try:
            d = json.loads(path.read_text())
            if not isinstance(d, dict):
                raise ValueError
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError):
            raise ValueError("could not read the saved choices. Check topshelf.json before editing.") from None
        change(d)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".topshelf-", delete=False) as out:
            temp = Path(out.name)
            try:
                out.write(json.dumps(d, indent=2) + "\n")
                out.close()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        return d
    finally:
        os.close(lock)


def prism_preferences(ts: dict) -> dict:
    prefs = dict(PRISM_DEFAULTS)
    for key in prefs.keys() & ts.keys():
        try:
            validate_local(key, ts[key])
        except ValueError:
            continue
        prefs[key] = ts[key]
    return prefs


HEX = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


def load_json(path: str | None) -> dict:
    if not path:
        return {}
    try:
        return json.loads(Path(path).expanduser().read_text())
    except (OSError, ValueError):
        return {}


def load_base(base: str | None) -> dict:
    """Merged view of the user's other noctalia/*.toml (not topshelf.toml), to keep their bar name/style."""
    out: dict = {}
    if not base or tomllib is None:
        return out
    d = Path(base).expanduser()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.toml")):
        if f.name in ("topshelf.toml", "topshelf.try.toml") or f.name.startswith("zz-testbed"):
            continue
        try:
            data = tomllib.loads(f.read_text())
        except (OSError, ValueError):
            continue
        deep_merge(out, data)
    return out


def deep_merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            deep_merge(a[k], v)
        else:
            a[k] = v
    return a


def plugin_preferences() -> dict:
    import subprocess
    result = subprocess.run(["noctalia", "config", "export", "full", "--credentials", "omit"],
                            capture_output=True, text=True, check=True, timeout=3)
    config = tomllib.loads(result.stdout)
    prefs = config.get("plugin_settings", {}).get(PLUGIN, {})
    return {key: prefs.get(key, default) for key, default in PLUGIN_PREF_DEFAULTS.items()}


def color(v, d):
    return v if isinstance(v, str) and HEX.match(v) else d


def toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON string escapes are valid TOML basic strings


def toml_val(v) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{json.dumps(str(k))} = {toml_val(x)}" for k, x in v.items()) + " }"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return toml_str(v)
    if isinstance(v, list):
        return "[ " + ", ".join(toml_val(x) for x in v) + " ]"
    raise TypeError(v)


def table(name: str, kv: dict) -> str:
    lines = [f"[{name}]"]
    for k, v in kv.items():
        if v is None:
            continue
        lines.append(f"{k} = {toml_val(v)}")
    return "\n".join(lines) + "\n"


def narrowest_logical_width(rig: dict) -> int:
    widths = []
    for m in rig.get("monitors") or []:
        mode = m.get("preferred_mode") or ""
        mm = re.match(r"(\d+)x(\d+)", mode)
        if not mm:
            continue
        scale = m.get("scale") or m.get("suggested_scale") or 1
        try:
            widths.append(int(int(mm.group(1)) / float(scale)))
        except (ValueError, ZeroDivisionError):
            pass
    return min(widths) if widths else 1280


LAYOUT_DEFAULTS = {
    "neon": {"placement": "floating", "top_margin": 12, "side_margin": 18,
             "corners": "round", "trim": "neon", "opacity": 76, "workspaces": "dots", "clock_date": "hide"},
    "arcade": {"placement": "floating", "top_margin": 6, "side_margin": 10,
               "corners": "cut", "trim": "neon", "opacity": 94, "meter_style": "bar", "workspaces": "dots",
               "clock_date": "hide", "clock_size": "large"},
}


def clock_forms():
    """core/lib/clock_form.py, loaded only for a clock somebody typed or put on two lines."""
    shared = str(Path(__file__).resolve().parents[2] / "core/lib")
    if shared not in sys.path:
        sys.path.insert(0, shared)
    import clock_form
    return clock_form


def clock_choice(mine: dict, key: str) -> None:
    """Keep one clock in the person's choices after `key` changed: the one they typed, or an older pick."""
    form = mine.get("clock_form")
    if key == "clock_form":                     # typed now, or back to the Deck's own
        mine.pop("clock_format", None), mine.pop("clock_date", None)
        if form is not None:
            mine[key] = clock_forms().read(form)
    elif form and key in mine and key in ("clock_format", "clock_date"):
        forms, value = clock_forms(), mine.pop(key)
        some = forms.parts(form)
        mine["clock_form"] = forms.written(forms.with_hours(some, value == "12h") if key == "clock_format" else
                                           forms.with_date(some, value == "show"))


def over_deck(theirs, mine):
    """What the Deck says about the bar, and a person's own choices over it."""
    theirs = dict(theirs or {})
    if mine.keys() & {"clock_format", "clock_date"}:    # an older pick still wins over the Deck's clock
        theirs.pop("clock_form", None)
    if mine.keys() & {"profile", "meter_layout"}:       # an order of their own, over a bar the Deck brings
        theirs.pop("bar", None)
    both = {**theirs, **mine}
    if all(isinstance(some.get("looks"), dict) for some in (theirs, mine)):
        both["looks"] = {**theirs["looks"], **mine["looks"]}
    return both


def clock_dot(form, selected):
    """Does a dot stand for PM? Only on a clock of two lines that counts 12 hours: with 24 there is no PM."""
    if selected.get("clock_pm") != "dot" or selected.get("clock_style") != "two-lines":
        return False
    return clock_forms().twelve(clock_forms().parts(form)) is True


def clock_dot_note(form, style="two-lines"):
    """Why this clock can't show a dot for PM, or nothing."""
    if clock_forms().twelve(clock_forms().parts(form)) is False:
        return "The clock counts 24 hours, so there is no PM to show. Toggles, Clock has a 12-hour button."
    return "" if style == "two-lines" else "The dot is for the clock on two lines. “bro two line clock” gives you that one."


def clock_changed(selected):
    """The clock choices that make it another clock. One line, the normal size and the layout's place are the bar's own."""
    return {key for key in CLOCK_DEFAULTS.keys() & selected.keys() if selected[key] is not None and
            (key in ("clock_date", "clock_format") or selected[key] != CLOCK_DEFAULTS[key])}


def clock_shown(profile, selected, base, chosen):
    """What the clock says, as a form. `chosen` is what the Deck and the person picked, without the layout's own."""
    forms = clock_forms()
    try:
        return forms.read(selected["clock_form"])
    except (KeyError, TypeError, ValueError):
        pass
    twelve = selected.get("clock_format") == "12h"
    if selected.get("clock_style") == "two-lines":      # the date is what the second line is for
        return ("%-I:%M %p" if twelve else "%H:%M") + ("" if chosen.get("clock_date") == "hide" else " %^a %-d %^b")
    if profile in LAYOUT_DEFAULTS or clock_changed(selected) - {"clock_style"}:
        date = {**CLOCK_DEFAULTS, **selected}["clock_date"] == "show"
        return ("%a %d %b  " if date else "") + ("%I:%M %p" if twelve else "%H:%M")
    try:
        return forms.read((base.get("widget") or {}).get("clock", {}).get("format") or "%H:%M")
    except (AttributeError, ValueError):
        return "%H:%M"


CLOCK_SHARE = .17       # of the bar's width. A clock that needs more is written shorter (clock_form.fit)
CLOCK_CROWDED = {"hud": (.134, .11), "island": (.134, .134), "neon": (.17, .096)}      # beside meters: roomy, narrow bar


def clock_room(profile, selected, arcade, tall, wide):
    """What a typed clock may take in a bar `wide` units long and `tall` high: the height of its two lines, its letters
    on one, and how many of its letters fit side by side at full size, with the smallest size they may shrink to."""
    size = selected.get("clock_size", "normal")
    mark = tall * (.72 if arcade else 1) * {"large": .78, "small": .58}.get(size, .7)      # Arcade has dots under it
    share = CLOCK_CROWDED.get(profile, (CLOCK_SHARE,) * 2)[wide < 1250]
    if selected.get("clock_position") == "center" and (profile != "hud" or wide < 1250):
        share = CLOCK_SHARE
    if selected.get("clock_position") == "left" and profile == "arcade" and wide < 1250:
        share = .105
    pixels = {"large": 21, "small": 13}.get(size, 17) if arcade else 14 * {"large": 1.22, "small": .84}.get(size, 1.)
    if selected.get("clock_style") == "two-lines":
        return mark, pixels, wide * share / (mark * .27 / .727), 1., profile == "arcade"
    return mark, pixels, wide * share / pixels, min(1., (13 if arcade else 11.8) / pixels), profile == "arcade"


def clock_long(form, selected, room, base):
    """Does a typed clock take more of the bar than the bar's own does, or a place of its own?"""
    if {selected.get("clock_position", "layout"), selected.get("clock_size")} & {"left", "center", "large"}:
        return True
    forms = clock_forms()
    mark, letters = room[:2]
    some = forms.parts(form)
    if selected.get("clock_style") == "two-lines":
        some, letters = forms.split(some)[2], mark * .27 / .727
    return forms.width(some) * letters > forms.width(forms.parts(clock_shown("", {}, base, {}))) * 14


def typed_clock(form, selected, room):
    """The settings of a clock that says `form`, for the clock widget."""
    forms = clock_forms()
    some = forms.parts(form)
    stack = selected.get("clock_style") == "two-lines"
    mark, pixels, *rest = room
    top, half, under = forms.split(some) if stack else ([], [], some)
    under, less = forms.fit(under, *rest)
    if not stack:
        top, under = under, []
    return {"style": "two-lines" if stack else "one-line", "top": forms.tokens(top), "half": forms.tokens(half),
            "under": forms.tokens(under), "full": forms.tokens(some), "mark": round(mark, 1), "pixels": round(pixels * less, 1),
            **({"dot": True} if clock_dot(form, selected) else {})}


def clock_widget(profile, selected, widgets, form="", rooms=None):
    """Reuse the native minute clock unless Arcade mounts its clock over workspace dots, or somebody typed their own.
    `rooms` has the clock_room of every screen; one where the clock has to be shorter gets a widget of its own."""
    if form:
        name, prefix = "ts_clock", ""
        if profile == "arcade" and widgets.get("ts_spaces", {}).get("style") == "arcade":
            if selected.get("clock_position") != "left":
                name, prefix = "ts_spaces", "clock_"
            else:
                widgets["ts_spaces"]["style"] = "dots"
        like = widgets.get(name) or {"type": f"{PLUGIN}:clock"}
        if profile == "arcade" and not prefix:
            like["font_family"] = "monospace"
        for screen, room in rooms.items():
            clock = {**like, **{prefix + key: value for key, value in typed_clock(form, selected, room).items()}}
            clock.pop("clock_full", None)
            if prefix:
                clock["clock_pixels"] = int(clock["clock_pixels"])
            elif "font_family" in like and clock["style"] == "two-lines":
                clock["family"] = like["font_family"]       # a thin space is as wide as a letter in this one
            if screen and clock == widgets[name]:
                continue
            widgets[name + ("_" + screen_key(screen) if screen else "")] = clock
        return
    if profile not in ("arcade", "neon") and not clock_changed(selected):
        return
    settings = {**CLOCK_DEFAULTS, **selected}
    large = settings["clock_size"] == "large"
    short = settings["clock_size"] == "small"
    twelve = settings["clock_format"] == "12h"
    date = settings["clock_date"] == "show"
    if profile == "arcade" and widgets.get("ts_spaces", {}).get("style") == "arcade":
        if settings["clock_position"] != "left":
            widgets["ts_spaces"].update(clock_date=date, clock_twelve=twelve,
                                        clock_pixels=21 if large else 17 if not short else 13)
            return
        widgets["ts_spaces"]["style"] = "dots"
    time = "%I:%M %p" if twelve else "%H:%M"
    fmt = ("%a %d %b  " if date else "") + time
    widgets["ts_clock"] = {"type": "clock", "format": "{:" + fmt + "}",
                           "font_scale": 1.22 if large else .84 if short else 1.0}
    if profile == "arcade":
        widgets["ts_clock"]["font_family"] = "monospace"


def screen_key(connector):
    return re.sub(r"[^A-Za-z0-9]", "_", connector).lower()


def clock_lanes(lanes, profile, selected, widgets):
    if "ts_clock" not in widgets or (profile == "hud" and not clock_changed(selected)):
        return lanes
    start, center, end = lanes
    position = selected.get("clock_position", "layout")
    if position == "layout":
        if profile == "arcade":
            position = "center"
        else:
            return tuple([("ts_clock" if w == "clock" else w) for w in lane] for lane in lanes)
    start, center, end = ([w for w in lane if w not in ("clock", "ts_clock")] for lane in lanes)
    if position == "left":
        start.insert(2 if "ts_chip" in start else 1, "ts_clock")
    else:
        # Give the clock the real center. Move the displaced title, workspace
        # indicator or meter group to the left where the old clock lived.
        if profile == "neon":
            end.insert(0, "tray")
            start.remove("tray")
        if profile == "cockpit":
            compact_names = {"media": "ts_media", "network": "ts_network", "bluetooth": "ts_bluetooth"}
            move = ["media", "ts_media", "ts_viz", "tray", "notifications"]
            if not selected.get("rack_split"):
                move.extend(["network", "ts_network", "bluetooth", "ts_bluetooth", "ts_cell"])
            for item in move:
                if item in end:
                    end.remove(item)
                    start.append(compact_names.get(item, item))
        start.extend(center)
        center = ["ts_clock"]
    return start, center, end


def apply_pill_finish(bar, profile, finish, accent):
    # The compositor retains its existing blur policy. No additional blur surface.
    if finish == "matte":
        return
    bar["tray_finish"] = finish
    bar["tray_tint"] = accent
    if profile in LAYOUT_DEFAULTS:
        bar["glass_body"] = True
        bar.setdefault("border", accent)


def layout_bar(profile, settings, accent, base):
    if profile not in LAYOUT_DEFAULTS:
        return bar_shape(settings, accent, base)
    return {"thickness": 54 if profile == "arcade" else 48, "widget_spacing": 8, **bar_shape(settings, accent, base)}


def layout_lanes(profile, io):
    if profile == "arcade":
        return (["launcher", "ts_cell", "ts_media", "tray"], ["workspaces"],
                [io, "notifications", "ts_network", "ts_volume", "ts_chip", "session"])
    if profile == "neon":
        return (["launcher", "workspaces", "ts_media", "tray"], [io],
                ["ts_network", "ts_volume", "ts_chip", "ts_clock", "session"])
    raise ValueError(profile)


def bar_shape(settings, accent, base):
    """Only override the parts of an existing bar the person has touched."""
    shape = {}
    for key in SHAPE_DEFAULTS.keys() & settings.keys():
        try:
            validate_local(key, settings[key])
        except ValueError:
            continue
        shape[key] = settings[key]
    result = {}
    floating = shape.get("placement") == "floating" if "placement" in shape else bool(base.get("margin_edge"))
    if "placement" in shape or ("top_margin" in shape and floating):
        result["margin_edge"] = shape.get("top_margin", 8) if floating else 0
    if "side_margin" in shape:
        result["margin_ends"] = shape["side_margin"]
    if "corners" in shape or "placement" in shape:
        corners = shape.get("corners", "round")
        radius = {"square": 0, "cut": 10, "round": 14}[corners]
        result.update(radius_top_left=radius if floating else 0, radius_top_right=radius if floating else 0,
                      radius_bottom_left=radius, radius_bottom_right=radius,
                      concave_edge_corners=False, cut_corners=corners == "cut")
    if "opacity" in shape:
        result["background_opacity"] = shape["opacity"] / 100
    if "trim" in shape:
        trim = shape["trim"]
        result.update(border_width={"none": 0, "line": 1, "neon": 1.5}[trim], border_glow=trim == "neon")
        if trim != "none":
            result["border"] = accent if trim == "neon" else "outline_variant"
        if trim == "neon":
            result["shadow"] = True
    return result


def find_program(name: str) -> str | None:
    """shutil.which without everything shutil brings along: a ride waits for this file."""
    return next((p for d in os.get_exec_path() if os.path.isfile(p := os.path.join(d, name)) and os.access(p, os.X_OK)), None)


def options(argv: list[str]):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--local", default=None, help="your own Top Shelf options (JSON), over the deck's")
    ap.add_argument("--effective", default=None, help="write the deck with those options merged in here")
    ap.add_argument("--send", default=os.environ.get("HYPRBRO_SEND", "full-send"))
    ap.add_argument("--rig", default=os.environ.get("HYPRBRO_RIG"))
    ap.add_argument("--base", default=None, help="the user's noctalia config dir (to keep bar name/style)")
    ap.add_argument("--state-dir", default=os.environ.get("HYPRBRO_STATE"))
    ap.add_argument("--boombox-installed", action="store_true", help="Boombox is installed and can own charger cues")
    ap.add_argument("--prism-status", default=None, choices=("0", "1"),
                    help="the running shell's bros_prism_toast status flag (the marker file wins when present)")
    ap.add_argument("--prism-controls", action="store_true", help="the running shell supports Prism controls")
    ap.add_argument("--notify-plan", action="store_true", help="print the notification owner plan as JSON and exit")
    ap.add_argument("--clock", action="store_true", help="print what the clock says as JSON and exit")
    ap.add_argument("--pieces", action="store_true", help="print the bar as its pieces (lib/shelfbar.py) as JSON and exit")
    return ap.parse_args(argv)


def hook_options(argv: list[str]):
    """The hooks' own spelling (ts_generate in lib/common.sh), read without argparse, which takes longer to load than
    this file takes to run. None: ask options()."""
    from types import SimpleNamespace
    env = os.environ.get
    args = {"profile": None, "deck": env("HYPRBRO_DECK"), "local": None, "effective": None,
            "send": env("HYPRBRO_SEND", "full-send"), "rig": env("HYPRBRO_RIG"), "base": None,
            "state_dir": env("HYPRBRO_STATE"), "prism_status": None,
            "boombox_installed": False, "prism_controls": False, "notify_plan": False, "clock": False, "pieces": False}
    rest = iter(argv)
    for word in rest:
        key = word[2:].replace("-", "_")
        if word[:2] != "--" or key not in args:
            return None
        if args[key] is False:
            args[key] = True
        else:
            args[key] = next(rest, "-")
            if args[key].startswith("-") or key == "prism_status" and args[key] not in ("0", "1"):
                return None
    return SimpleNamespace(**args)


def main(argv: list[str], *, choices=None, screen=None) -> int:
    args = hook_options(argv) or options(argv)

    deck = load_json(args.deck)
    if choices is not None or args.local:
        mine = {k: v for k, v in (choices if choices is not None else load_json(args.local)).items() if not k.startswith("_")}
        deck["topshelf"] = over_deck(deck.get("topshelf"), mine)
    if args.effective:
        Path(args.effective).write_text(json.dumps(deck))
    rig = load_json(args.rig)
    base = load_base(args.base)
    pal_in = deck.get("palette") or {}
    ts = dict(DEFAULT_TS)
    ts.update({k: v for k, v in (deck.get("topshelf") or {}).items() if k in DEFAULT_TS})
    profile = args.profile or ts["profile"]
    if profile not in ISLAND_EVENTS:
        profile = "cockpit"
    selected = {**LAYOUT_DEFAULTS.get(profile, {}), **(deck.get("topshelf") or {})}
    ts.update({k: v for k, v in selected.items() if k in DEFAULT_TS})
    parts = own = None      # a bar of their own: {lane: [(piece, look)]}
    if ts["bar"] or ts["looks"] or args.pieces:
        parts = shelf_bar()
        if ts["bar"] and (OWN_BAR_COMES_ALONG or ts["bar"].get("deck") == deck.get("name")):
            own = parts.known(ts["bar"])
    if own:
        placed = {piece: look for lane in parts.LANES for piece, look in own[lane]}
        under = placed.get("workspaces") == "arcade" and "clock" not in placed      # Arcade's clock stands over the workspaces
        if under and profile != "arcade":
            next(row.insert(i, ("clock", "")) for row in own.values() for i, (piece, _) in enumerate(row) if piece == "workspaces")
            under = False
        where = "center" if ("clock", "") in own["middle"] else "layout" if under else "left"
        if selected.get("clock_position", "layout") != "layout":     # that made it a clock of ours, and it stays one
            selected["clock_position"] = where
    send = args.send if args.send in ("full-send", "chill", "locked-in") else "full-send"
    plan = notify_plan(ts, prism_capable(args.prism_status == "1"), island_owns_now(args.base))
    if args.notify_plan:
        sys.stdout.write(json.dumps(plan, sort_keys=True) + "\n")
        return 0

    rainbow = [c for c in (pal_in.get("rainbow") or []) if isinstance(c, str) and HEX.match(c)][:8]
    if not rainbow:
        rainbow = DEFAULT_PALETTE["rainbow"]
    pal = {k: color(pal_in.get(k), DEFAULT_PALETTE[k]) for k in ("accent", "accent2", "good", "warn", "bad")}

    # --- what the machine can show
    power = rig.get("power") or {}
    has_battery = power.get("battery", True) if rig else True
    rapl_ok = (rig.get("rapl") or {}).get("readable", (rig.get("caps") or {}).get("rapl", True)) if rig else True
    has_watts = bool(rapl_ok or has_battery)
    gpu_ok = True  # Noctalia's GPU probe reports nothing on unsupported GPUs; the meter then shows a dash
    narrow = narrowest_logical_width(rig) if rig else 1280

    # --- bar name and whether the user already styles a bar
    bars = {k: v for k, v in (base.get("bar") or {}).items() if isinstance(v, dict)}
    order = (base.get("bar") or {}).get("order")
    bar = (order[0] if isinstance(order, list) and order else None) or (next(iter(bars)) if bars else "default")
    user_styled = bar in bars
    user_widgets = set((base.get("widget") or {}).keys())
    weather = ts["weather"] if ts["weather"] is not None else ("weather" in user_widgets or
                                                                "weather" in sum((bars.get(bar, {}).get(l, []) for l in ("start", "center", "end")), []))

    # --- how much room each monitor's bar has, in bar units (logical px / ui_scale / bar scale)
    ui_scale = float((base.get("accessibility") or {}).get("ui_scale", 1.0) or 1.0)
    bar_scale = float((bars.get(bar) or {}).get("scale", 1.0) or 1.0)
    mons = []
    output_scales = {}
    for m in rig.get("monitors") or []:
        mm = re.match(r"(\d+)x(\d+)", m.get("preferred_mode") or "")
        if not mm or not m.get("connector"):
            continue
        scale = float(m.get("scale") or m.get("suggested_scale") or 1) or 1
        output_scales[m["connector"]] = scale
        mons.append((m["connector"], int(mm.group(1)) / scale / ui_scale / bar_scale))
    WIDE = 1250

    viz = bool("spectrum" in placed if own else ts["viz"]) and send == "full-send"
    events = ts["island_events"] if isinstance(ts["island_events"], list) else ISLAND_EVENTS[profile]
    events = island_events_for(events, plan["effective"], profile)
    island_on = bool(ts["island"]) and profile != "hud" and bool(events)
    spark = bool(ts["sparklines"])
    layout = ts["meter_layout"]
    arranged = layout in TS_ENUMS["meter_layout"][1:] and not own
    show_battery = "battery" in placed if own else ts["show_battery"]
    paired = has_battery and show_battery and (own is not None or profile != "neon")
    bat_m = []   # the battery is its own widget now (ts_cell: glyph + skin + time)
    watt_m = ["watts"] if has_watts else []

    # --- widget instances: (name, type, settings); lanes refer to them
    widgets: dict = {}
    gpu_card = str(((rig.get("gpu") or {}).get("primary")) or "")
    def rack(name, meters, sparks, compact=False):
        if "cpu" in sparks and "gpu" not in sparks:
            sparks = [*sparks, "gpu"]
        widgets[name] = {"type": f"{PLUGIN}:rack", "meters": meters, "spark": [m for m in sparks if spark and m in meters],
                         "history_style": ts["history_style"],
                         "style": ts["meter_style"], "compact": compact, "colors": ts["meter_colors"], "segments": int(ts["segments"]),
                         "spark_style": ts["spark_style"] if ts["spark_style"] in ("rainbow", "time", "accent") else "rainbow",
                         "net_spark": ts["net_spark"] if ts["net_spark"] in ("split", "mirror", "accent") else "split",
                         "values": bool(ts["values"]), "labels": True, "peak_hold": True}
        if gpu_card and ("gpu" in meters or "gputemp" in meters):
            widgets[name]["gpu_card"] = gpu_card
    shaped = set()      # racks with a look the rack doesn't draw by itself
    meter_runs = {}     # a bar of their own: which rack stands where, and the one a small screen has instead
    if own:
        rows = {lane: parts.grouped_runs(ts["bar"], lane, [e for e in own[lane] if has_watts or e[0] != "power"])
                for lane in parts.LANES}
        can_leave = prism_capable(feature="bar_room")      # a shell that takes parts off a bar that is too full
        crowd = sum(look == "hud" for lane in parts.LANES for piece, look in own[lane] if piece in parts.READS) > 3
        for lane in parts.LANES:
            for at, (_, piece, entries) in enumerate(rows[lane]):
                if piece is not None:
                    continue
                name = f"ts_m{len(meter_runs) + 1}"
                small = [parts.join(p, "labels-right" if look == "hud" and crowd else look) for p, look in map(parts.split, entries)]
                meter_runs[lane, at] = name, name + "_c" if small != entries else name
                for one, some in {name: entries, meter_runs[lane, at][1]: small}.items():
                    row = {parts.split(e)[1] for e in some}
                    ids = list(dict.fromkeys(m for e in some for m in parts.reads(*parts.split(e))))
                    rack(one, ids, [] if profile in LAYOUT_DEFAULTS else ["cpu", "net", "watts"] if row == {"hud"} else
                         ["watts", "cpu"] if profile == "island" else ["net"] + ["watts"] * any(units >= WIDE for _, units in mons) if ts["rack_split"] and "cpu" not in ids else ["cpu", "net"],
                         compact=row != {"hud"} and row != {"arcade"})
                    if row == {"arcade"}:
                        widgets[one]["headline"] = True
                    if len(row) > 1 or not row <= set(parts.ROWS):
                        shaped.add(one)
                    if can_leave or one in shaped:
                        widgets[one].update(pieces=some, paired_cell=paired)
                    if can_leave:
                        widgets[one]["leaves"] = [str(parts.LEAVES[parts.split(e)[0]]) for e in some]
    elif arranged:
        # A layout owns the whole cluster. Keep the user's split, order and
        # history choices intact for the return to Labels right.
        for name in ("ts_io", "ts_io_c"):
            rack(name, ["cpu", "gpu", "ram", "temp", "net", "watts"], [], compact=True)
            widgets[name].update(meter_layout=layout, paired_cell=paired, history_style="columns")
            if ts["looks"]:
                theirs = parts.set_pieces(layout, paired)
                if parts.dressed(theirs, ts["looks"]) != theirs:
                    widgets[name]["pieces"] = parts.dressed(theirs, ts["looks"])
    elif profile == "arcade":
        rack("ts_io", ["cpu", "ram"], [])
        widgets["ts_io"]["headline"] = True
    elif profile == "neon":
        rack("ts_io", ["cpu", "ram", "temp"], [])
    elif profile == "hud":
        rack("ts_sys", ["cpu", "gpu", "ram", "temp", "disk"], ["cpu", "gpu"])
        rack("ts_io", ["net"] + watt_m + bat_m, ["net", "watts"])
        rack("ts_sys_c", ["cpu", "gpu", "ram", "temp", "disk", "swap"], ["cpu"], compact=True)
        rack("ts_io_c", ["net"] + watt_m + bat_m, ["net"], compact=True)
    elif profile == "island":
        rack("ts_io", watt_m or ["cpu"], ["watts", "cpu"], compact=True)
        rack("ts_io_c", watt_m or ["cpu"], ["watts", "cpu"], compact=True)
    elif ts["rack_split"]:
        rack("ts_sys", ["cpu", "gpu", "ram", "temp"], ["cpu"])
        rack("ts_io", ["net"] + watt_m + bat_m, ["net", "watts"], compact=True)
        rack("ts_sys_c", ["cpu", "gpu", "ram", "temp"], ["cpu"], compact=True)
        rack("ts_io_c", ["net"] + watt_m + bat_m, ["net"], compact=True)
    else:
        # One rack per bar. Two that share the reading still draw the bar once a tick; five came to one and a half times.
        allm = ["cpu", "gpu", "ram", "temp", "net"] + watt_m
        if isinstance(ts.get("meters"), list):
            picked = [m for m in ts["meters"] if m in KNOWN_METERS and (m != "watts" or has_watts)]
            allm = list(dict.fromkeys(picked)) or allm
        rack("ts_io", allm, ["cpu", "net"], compact=True)
        rack("ts_io_c", allm, ["cpu", "net"], compact=True)
    if ts["looks"] and not own and not arranged:
        for w in widgets.values():
            theirs = [parts.join(parts.METER[m], "arcade" if w.get("headline") else "labels-right" if w["compact"] else "hud") for m in w["meters"]]
            if parts.dressed(theirs, ts["looks"]) != theirs:
                w.update(pieces=parts.dressed(theirs, ts["looks"]), paired_cell=paired)
    overrides_c = {k: v for k, v in (ts.get("meter_color_overrides") or {}).items()
                   if isinstance(k, str) and v in ("deck", "heat", "accent")}
    if overrides_c:
        for w in widgets.values():
            if w.get("type") == f"{PLUGIN}:rack":
                w["meter_colors"] = overrides_c
    spaces = ts["workspaces"] if ts["workspaces"] in TS_ENUMS["workspaces"] else "gems"
    if spaces != "classic":
        widgets["ts_spaces"] = {"type": f"{PLUGIN}:spaces", "style": spaces}
    if profile == "arcade" and spaces == "dots" and (not own or under):
        widgets["ts_spaces"]["style"] = "arcade"
    thickness = {"arcade": 54, "neon": 48}.get(profile) or bars.get(bar, {}).get("thickness") or 36
    roomy = [units for _, units in mons if units >= WIDE]
    clock_rooms = {c: clock_room(profile, {**selected, "clock_position": where} if own else selected, "arcade" == widgets.get("ts_spaces", {}).get("style") and
                                 selected.get("clock_position") != "left", thickness / bar_scale, units)
                   for c, units in [("", min(roomy) if roomy else 1700 if mons else 1280 / bar_scale),
                                    *((c, units) for c, units in mons if units < WIDE)]}
    form = ""
    if selected.get("clock_form") or selected.get("clock_style") == "two-lines":
        form = clock_shown(profile, selected, base, deck.get("topshelf") or {})
    long_clock = bool(form) and clock_long(form, selected, clock_rooms[""], base)
    if args.clock:
        own = load_json(args.local).keys() & {"clock_form", "clock_format", "clock_date"}
        sys.stdout.write(json.dumps({"form": form or clock_shown(profile, selected, base, {}), "own": bool(own),
                                     "style": selected.get("clock_style", "one-line"),
                                     "dot": pal["accent"] if selected.get("clock_pm") == "dot" else "",
                                     "dot_note": clock_dot_note(form or clock_shown(profile, selected, base, {}),
                                                                selected.get("clock_style")),
                                     "rooms": [[c, *room[2:]] for c, room in clock_rooms.items()]}) + "\n")
        return 0
    clock_widget(profile, selected, widgets, form, clock_rooms)
    widgets["ts_update"] = {"type": f"{PLUGIN}:update"}
    widgets["ts_heybro"] = {"type": f"{PLUGIN}:heybro"}
    widgets["ts_hands"] = {"type": f"{PLUGIN}:hands"}  # there only while High Five has the camera on
    if "usage" in placed if own else ts["show_usage"]:
        widgets["ts_usage"] = {"type": f"{PLUGIN}:usage"}
    # with house panels the chip is the SHELF handle beside the launcher (no swatch bars next to the volume)
    widgets["ts_chip"] = {"type": f"{PLUGIN}:chip", "show_level": profile == "hud", "show_swatch": not ts["replace_panels"],
                          "show_send": not ts["power_button"]}
    if has_battery and show_battery:
        skin = ts["battery_skin"] if ts["battery_skin"] in TS_ENUMS["battery_skin"] else DEFAULT_TS["battery_skin"]
        bc = ts["battery_colors"] if ts["battery_colors"] in ("deck", "heat", "accent") else ts["meter_colors"]
        widgets["ts_cell"] = {"type": f"{PLUGIN}:cell", "skin": skin, "colors": bc, "show_time": True,
                              "hearts": ts["battery_hearts"], "pixel": ts["battery_pixel"],
                              "pixel_scales": []}
    if arranged and paired:
        widgets["ts_cell"]["meter_layout"] = layout
    elif own and placed.get("battery") in parts.SETS:
        widgets["ts_cell"]["meter_layout"] = placed["battery"]
    if profile == "neon":
        widgets["ts_chip"]["deck_label"] = True
    if profile == "arcade":
        widgets["ts_chip"]["deck_label"] = True
    if "ts_cell" in widgets and (placed.get("battery") == "arcade" if own else profile == "arcade" and not arranged):
        widgets["ts_cell"]["hp"] = True
    if ts["power_button"]:
        widgets["ts_power"] = {"type": f"{PLUGIN}:power"}
    widgets["ts_gap"] = {"type": "spacer", "length": 6}
    # compact variants of built-ins (own instance names, so the user's [widget.network] etc. stay as they are)
    widgets["ts_network"] = {"type": "network", "show_label": False}
    widgets["ts_bluetooth"] = {"type": "bluetooth", "show_label": False}
    widgets["ts_volume"] = {"type": "volume", "show_label": False}
    if ts["replace_panels"]:
        widgets["ts_volcap"] = {"type": f"{PLUGIN}:volcap"}
    widgets["ts_media"] = {"type": "media", "album_art_only": True, "hide_when_no_media": True}
    if viz:
        widgets["ts_viz"] = {"type": f"{PLUGIN}:viz", "audio_spectrum": True, "audio_spectrum_bands": 10, "fps": 15}

    compact_look = (ts["battery_skin"] == "slashes" or ts["meter_style"] == "slashes"
                    or spaces in ("dots", "numbers") or "ts_clock" in widgets)
    if compact_look and profile == "hud" and "ts_clock" not in widgets:
        widgets["ts_clock"] = {"type": "clock", "format": "{:%H:%M}"}

    pills = {}

    def own_lanes(compact):
        """Their pieces as the shell's widgets, shorter on a small screen."""
        names = {"search": "launcher", "shelf": "ts_chip", "camera": "ts_hands", "microphone": "ts_heybro", "title": "active_window",
                 "notices": "notifications", "battery": "ts_cell", "update": "ts_update", "usage": "ts_usage", "space": "ts_gap",
                 "spectrum": "ts_viz", "workspaces": "ts_spaces" if "ts_spaces" in widgets else "workspaces",
                 "power-button": "ts_power" if "ts_power" in widgets else "session",
                 "clock": "ts_clock" if "ts_clock" in widgets and (compact or profile != "hud" or clock_changed(selected)) else "clock"}
        gone = {"ts_cell", "ts_viz"} - widgets.keys()
        out = []
        for lane in parts.LANES:
            out.append([])
            for at, (group, piece, look) in enumerate(rows[lane]):
                if piece is None:
                    name = meter_runs[lane, at][compact]
                elif piece in ("network", "bluetooth"):
                    name = f"ts_{piece}" if compact or look == "icon" else piece
                elif piece == "song":
                    name = "ts_media" if compact or look == "cover" else "media"
                elif piece == "sound":
                    name = "ts_volume" if look == "icon" else "ts_volcap" if ts["replace_panels"] else "ts_volume" if compact else "volume"
                elif piece == "weather" and compact and ts["weather"] is not True:
                    continue
                else:
                    name = names.get(piece, piece)
                if name not in gone:
                    if group is not None:
                        key = f"ts_{lane}_{group}" + ("_c" if compact else "")
                        if key not in pills:
                            out[-1].append("group:" + key)
                            pills[key] = dict(id=key, members=[], enabled=True, padding=5, fill="primary", opacity=0.17)
                        pills[key]["members"].append(name)
                    else:
                        out[-1].append(name)
        return tuple(out)

    def lanes(compact: bool):
        if own:
            return own_lanes(compact)
        show_weather = weather and (not compact or ts["weather"] is True)
        g = "ts_gap"
        # a long clock on a laptop's HUD: the meters go on two rows, as they do on a smaller bar
        rows = compact or profile == "hud" and long_clock and roomy and min(roomy) < 1700
        sysw, iow = ("ts_sys_c", "ts_io_c") if rows else ("ts_sys", "ts_io")
        net, vol = ("ts_network", "ts_volume") if compact else ("network", "volume")
        media = "ts_media" if compact else "media"
        if profile in LAYOUT_DEFAULTS:
            st, ce, en = layout_lanes(profile, "ts_io")
            if "ts_cell" not in widgets:
                st = [w for w in st if w != "ts_cell"]
        elif profile == "hud":
            st = ["launcher", "clock", g, sysw]
            ce = ["workspaces"]
            en = [media, "tray", "notifications", "ts_network", g, iow, g, "ts_volume", "ts_chip", "session"]
        elif profile == "island":
            st = ["launcher", "workspaces"]
            ce = ["active_window"]
            en = ["ts_media", "tray", "ts_network", "ts_volume", iow, "ts_chip", "clock", "session"]
        elif ts["rack_split"]:
            st = ["launcher", "clock"] + (["weather"] if show_weather else []) + [g, sysw]
            ce = ["workspaces"]
            en = [media, "tray", "notifications", net, g, iow, g, vol, "ts_chip", "session"]
        else:
            # navigation left, the center clear as the island's stage, one instrument cluster on the right next to the
            # battery (the long media title + one rack do not fit beside centered workspaces even at 1920 px)
            st = ["launcher", "clock"] + (["weather"] if show_weather else []) + ["ts_gap", "workspaces"]
            ce = []
            en = [media, "tray", "notifications", net, g, iow, g, vol, "ts_chip", "session"]
        # Bluetooth sits right after the network widget (hud / island always use the compact ts_network)
        netw = "ts_network" if profile in ("hud", "island") or profile in LAYOUT_DEFAULTS else net
        en.insert(en.index(netw) + 1, "ts_bluetooth" if netw == "ts_network" else "bluetooth")
        if show_weather and profile != "cockpit":
            st.insert(st.index("launcher") + 1, "weather")
        en.insert(en.index("ts_chip"), "ts_update")
        if viz:
            media_lane = st if "ts_media" in st else en
            mi = next(i for i, w in enumerate(media_lane) if w in ("media", "ts_media"))
            media_lane.insert(mi + 1, "ts_viz")
        if not widgets.get(iow, {}).get("meters"):
            en = [w for w in en if w != iow]
        if "ts_cell" in widgets and "ts_cell" not in st:
            at = en.index(iow) + 1 if iow in en else max(0, len(en) - 3)
            en.insert(at, "ts_cell")
        if "ts_power" in widgets:
            en = ["ts_power" if w == "session" else w for w in en]
        if "ts_spaces" in widgets:
            st, ce, en = ([("ts_spaces" if w == "workspaces" else w) for w in lane] for lane in (st, ce, en))
        if ts["replace_panels"]:
            # the volume capsule (speaker | level | chevron) opens the Mixer; the shelf's handle moves beside the launcher,
            # so nothing bar-like sits to the right of the speaker (owner, 2026-12-13: bars belong to the icon on their left)
            en = ["ts_volcap" if w in ("volume", "ts_volume") else w for w in en]
            if "ts_chip" in en and "launcher" in st:
                en.remove("ts_chip")
                st.insert(st.index("launcher") + 1, "ts_chip")
        if compact_look and compact and profile in ("hud", "island"):
            # Keep a full tray and playing media clear of the center lane.
            move = ("ts_media", "ts_viz") if profile == "hud" else ("ts_media", "ts_viz", "tray")
            for item in move:
                if item in en:
                    en.remove(item)
                    st.append(item)
            if profile == "hud":
                st = ["ts_clock" if w == "clock" else w for w in st]
        st, ce, en = clock_lanes((st, ce, en), profile, selected, widgets)
        for lane in (st, ce, en):
            for radio in ("bluetooth", "ts_bluetooth"):
                if radio in lane:
                    lane.insert(lane.index(radio) + 1, "ts_heybro")
        if arranged:
            # Keep the cell beside its rack even with a centered clock.
            # At laptop scale the clock and the rack need opposite lanes.
            for lane in (st, ce, en):
                lane[:] = [w for w in lane if w not in (sysw, iow, "ts_io", "ts_cell", g)]
            group = ["ts_io" if profile in LAYOUT_DEFAULTS else iow] + (["ts_cell"] if paired else [])
            if layout == "four-questions":
                for lane in (st, ce, en):
                    for name in ("network", "ts_network"):
                        if name in lane:
                            lane.remove(name)
                group.insert(0, "ts_network")
            if profile == "hud" and not compact:
                for item in ("ts_media", "ts_viz"):
                    if item in st:
                        st.remove(item)
                        en.insert(0, item)
                st.extend(group)
            else:
                if compact and (ce or profile in LAYOUT_DEFAULTS):
                    for item in ("clock", "ts_clock", "ts_media", "ts_viz", "tray", "notifications",
                                 "ts_network", "ts_bluetooth", "ts_heybro"):
                        if item in en:
                            en.remove(item)
                            st.append(item)
                at = next((i for i, w in enumerate(en) if w in ("ts_volcap", "ts_volume", "volume", "ts_update")), len(en))
                en[at:at] = group
        def extra(k):
            return [w for w in (ts.get(k) or []) if isinstance(w, str) and w]
        if "ts_usage" in widgets:
            en.insert(len(en) - 1 if en and en[-1] in ("session", "ts_power") else len(en), "ts_usage")
        # The camera's sign stands by the lane's fixed end: a full lane is cut at the other, and no sign means no camera.
        st.insert(next((st.index(w) + 1 for w in ("ts_chip", "launcher") if w in st), 0), "ts_hands")
        st, ce = st + extra("extra_start"), ce + extra("extra_center")
        en = en[:-1] + extra("extra_end") + en[-1:] if en and en[-1] in ("session", "ts_power") else en + extra("extra_end")
        return st, ce, en

    # With a rig: roomy lanes by default (monitors plugged in later are usually desktop screens at scale 1) and a
    # compact override per known narrow panel (laptop eDP at 1.5x). Without a rig: compact everywhere (always fits).
    narrow_mons = [c for c, u in mons if u < WIDE]
    if mons:
        start, center, end = lanes(False)
        overrides = {c: lanes(True) for c in narrow_mons}
        for c, some in overrides.items():       # a clock written shorter for this screen
            for lane in some:
                lane[:] = [f"{w}_{screen_key(c)}" if w in ("ts_clock", "ts_spaces") and
                           f"{w}_{screen_key(c)}" in widgets else w for w in lane]
    else:
        start, center, end = lanes(True)
        overrides = {}
    # The shell's own clock says the date too. Beside it a small screen's HUD has room for two columns of meters, not three.
    if profile == "hud" and any("clock" in st for st, *_ in (overrides.values() if mons else [(start,)])) and "ts_sys_c" in widgets:
        widgets["ts_sys_c"]["meters"] = [m for m in widgets["ts_sys_c"]["meters"] if m not in ("disk", "swap")]
    if args.pieces:
        roomy_one = bool(mons) and len(narrow_mons) < len(mons)
        shown = (start, center, end) if roomy_one or not mons else overrides[narrow_mons[0]]
        if screen in overrides:
            roomy_one, shown = False, overrides[screen]
        shape = (layout if arranged and layout in ("four-questions", "spine", "headline") else "arcade" if profile == "arcade" and not arranged else "")
        shown = [[re.sub(r"^(ts_clock|ts_spaces)_.*", r"\1", w) for w in lane] for lane in shown]
        made = {lane: ts["bar"][lane] if isinstance(ts["bar"].get(lane), list) else [] for lane in parts.LANES} if own else (
            parts.write_down(shown, widgets, not roomy_one, shape))
        sys.stdout.write(json.dumps({"own": own is not None, "from": ts["bar"].get("from", "") if own else layout if arranged else profile,
                                     "deck": deck.get("name", ""), "battery": bool(has_battery), "watts": has_watts, **made}) + "\n")
        return 0
    out = []
    out.append("# Top Shelf - generated by topshelf/tools/gen-noctalia.py. Do not edit: changes are overwritten when\n"
               "# the deck or Send level changes. Your own config.toml stays the base layer; delete this file (or run\n"
               "# `bro bail`) to get your plain bar back.\n"
               f"# profile={profile} send={send} deck={deck.get('name', 'default')}\n")
    bar_kv: dict = {"start": start, "center": center, "end": end}
    if pills:
        bar_kv["capsule_group"] = list(pills.values())
    if not user_styled:
        # fresh machine: a HyprBro bar look (glass strip flush with the top edge, rounded bottom corners)
        bar_kv.update({"position": "top", "thickness": 36, "margin_edge": 0, "margin_ends": 0, "padding": 10,
                       "widget_spacing": 6, "radius_top_left": 0, "radius_top_right": 0, "radius_bottom_left": 14,
                       "radius_bottom_right": 14, "concave_edge_corners": True, "background_opacity": 0.72,
                       "compositor_blur": True, "color": "on_surface", "icon_color": "primary"})
    bar_kv.update(layout_bar(profile, selected, pal["accent"], bars.get(bar, {})))
    apply_pill_finish(bar_kv, profile, ts["pill_finish"], pal["accent"])
    # a typed clock no wider than the bar's own leaves the rest of the bar as it was
    same_room = form and not long_clock and spaces not in ("dots", "numbers") and "slashes" not in (
        ts["battery_skin"], ts["meter_style"])
    snug = compact_look and profile in ("cockpit", "hud", "island")
    if snug and not same_room:
        bar_kv["widget_spacing"] = 3
    out.append(table(f"bar.{bar}", bar_kv))

    bar_scales = {}
    for c, (st, ce, en) in overrides.items():
        key = "ts_" + screen_key(c)
        monitor = {"match": c, "start": st, "center": ce, "end": en}
        if snug and same_room:
            monitor["widget_spacing"] = 3
        if compact_look:
            # Reserve room for a six-icon tray, music and the date. The HUD
            # has a second rack sharing the left lane with the workspaces.
            center_clock = any(w.startswith("ts_clock") for w in ce)
            if profile == "hud" and center_clock:
                monitor["scale"] = min(bar_scale, .86)
            elif profile in ("cockpit", "hud") or center_clock:
                monitor["scale"] = min(bar_scale, 1.0)
        if (arranged or own and any(w in shaped for pair in meter_runs.values() for w in pair)) and ce:
            # The centered title or workspaces take space from both sides.
            monitor["scale"] = min(monitor.get("scale", bar_scale), .96)
        bar_scales[c] = monitor.get("scale", bar_scale)
        out.append(table(f"bar.{bar}.monitor.{key}", monitor))
    # The script API exposes only the integer Wayland scale. Keep fractional
    # monitor scales and narrow bar overrides for the pixel grid.
    if "ts_cell" in widgets and ts["battery_pixel"]:
        widgets["ts_cell"]["pixel_scales"] = [
            f"{c}={scale:.8g}:{ui_scale * bar_scales.get(c, bar_scale):.8g}" for c, scale in output_scales.items()
        ]
    used = set(start + center + end)
    middle = set(center)
    for st, ce, en in overrides.values():
        used |= set(st + ce + en)
        middle.update(ce)
    for pill in pills.values():
        used.update(pill["members"])
        if "group:" + pill["id"] in middle:
            middle.update(pill["members"])
    room = {}      # the shell's own widgets that leave a full bar of their own, and the shorter ones that stand in
    if own and can_leave:
        for name in middle:
            if widgets.get(name, {}).get("type") == f"{PLUGIN}:clock":
                widgets[name]["center_ink"] = True
        for name in sorted(used):
            piece = parts.OF.get(name)
            if piece in parts.LEAVES and name not in parts.SHORTER.values() and "leaves" not in widgets.get(name, {}):
                short = parts.SHORTER.get(name)
                if not short and piece in parts.SHORTENS:
                    continue
                room[name] = {"gives_way": parts.LEAVES[piece], **({"gives_way_to": short} if short else {})}
                used |= {short} - {None}
        if "ts_tray" in used:
            widgets["ts_tray"] = {**(base.get("widget") or {}).get("tray", {}), "type": "tray", "drawer": True,
                                  "colorize_icons": ts["app_icon_style"] == "deck"}
            widgets["ts_tray"].pop("actions", None)
        for name in room.keys() & widgets.keys():
            widgets[name].update(room.pop(name))
    for name, kv in widgets.items():
        if name in used:
            out.append(table(f"widget.{name}", kv))
    tint_app_icons = ts["app_icon_style"] == "deck"
    for name in sorted(used):
        widget = (base.get("widget") or {}).get(name, {})
        if widget.get("type", name) in ("active_window", "tray"):
            options = {"colorize_icons": tint_app_icons}
            if name == "active_window" and name not in user_widgets:
                options.update(max_length=260, title_scroll="none")
            out.append(table(f"widget.{toml_str(name)}", {**options, **room.pop(name, {})}))
    # house panels: the bar's volume / network widgets open Top Shelf's panels (right/middle/scroll keep Noctalia's)
    if ts["replace_panels"]:
        for w in ("volume", "ts_volume"):
            if w in used:
                out.append(table(f"widget.{w}.actions", {"left": f"panel-toggle {PLUGIN}:audio", "middle": f"panel-toggle {PLUGIN}:customize"}))
        for w in ("network", "ts_network"):
            if w in used:
                out.append(table(f"widget.{w}.actions", {"left": f"panel-toggle {PLUGIN}:wifi", "middle": f"panel-toggle {PLUGIN}:customize"}))
        # every other click target that opened a stock Noctalia panel (round 3 click map, REPORT.md): house panels;
        # a middle click on any widget opens HyprBro Customize instead of Noctalia's widget settings
        house_left = {"clock": "calendar", "ts_clock": "calendar", "weather": "calendar", "media": "media", "ts_media": "media",
                      "notifications": "notifications"}
        for w in ("bluetooth", "ts_bluetooth"):
            if w in used:
                out.append(table(f"widget.{w}.actions", {"left": f"panel-toggle {PLUGIN}:bluetooth", "middle": f"panel-toggle {PLUGIN}:customize"}))
        done = {"volume", "ts_volume", "network", "ts_network", "bluetooth", "ts_bluetooth"}
        for w in sorted(used):
            if w in done:
                continue
            acts = {"middle": f"panel-toggle {PLUGIN}:customize"}
            if w in house_left:
                acts["left"] = f"panel-toggle {PLUGIN}:{house_left[w]}"
            if w.startswith("ts_") and widgets.get(w, {}).get("type", "").startswith(PLUGIN):
                continue     # Top Shelf's own widgets handle their clicks in Luau (chip -> shelf, power -> Peace Out)
            out.append(table(f"widget.{toml_str(w)}.actions", acts))
        out.append(table(f"bar.{bar}.dead_zone.actions", {"right": f"panel-toggle {PLUGIN}:shelf",
                                                          "middle": f"panel-toggle {PLUGIN}:customize"}))

    if "media" in used and "media" not in user_widgets:
        out.append(table("widget.media", {"hide_when_no_media": True, "title_scroll": "on_hover", "max_length": 220, **room.pop("media", {})}))
    for name, options in room.items():
        out.append(table(f"widget.{toml_str(name)}", options))

    charger_sound = ts["charger_sound"]
    if charger_sound == "boombox" and not args.boombox_installed:
        charger_sound = "auto"
    if charger_sound in ("boombox", "noctalia"):
        out.append(table("audio", {"enable_power_sounds": charger_sound == "noctalia"}))
    out.append(table(f'plugin_settings."{PLUGIN}"', {
        "charger_sound": charger_sound if charger_sound in ("boombox", "noctalia") else "auto",
        "rainbow": rainbow, **pal,
        "accent_style": ts["accent_style"] if ts["accent_style"] in ("rainbow", "accent") else "rainbow",
        "tint_app_icons": tint_app_icons,
        "glass_pills": ts["pill_finish"] != "matte",
        "deck_name": str(deck.get("title") or deck.get("name") or "Golden Era"),
        "state_dir": args.state_dir or "~/.local/state/hyprbro",
        "period_ms": int(ts["period_ms"]),
        "idle_seconds": int(ts["idle_seconds"]),
        **{key: ts[key] for key in ("island_hold_ms", *PLUGIN_PREF_DEFAULTS) if ts[key] is not None},
        "island": island_on,
        "island_events": events if island_on else [],
    }))

    # Noctalia's own panels (control center / SUPER+X, audio, Wi-Fi, notifications, session, launcher): the house
    # look reachable by config - sharp corners, smoked glass (compositor blur behind), one neon accent edge, bordered
    # cards and popups. Colors stay LongBoard's palette. Limits (no glow, no gradient, cards >= 62 % opaque, edge
    # alpha <= 55 % in glass, pill sliders) are documented in RESEARCH.md section 9.
    shell = {"app_icon_color": pal["accent"]} if tint_app_icons else {}
    if ts["panels"] == "house":
        shell.update(corner_radius_scale=0.3, card_borders=True, popup_borders=True,
                     button_borders=True, input_borders=True)
    if shell:
        out.append(table("shell", shell))
    if ts["panels"] == "house":
        # floating: attached panels are always borderless and take the bar's opacity, so the glass + neon edge only
        # show on floating ones (RESEARCH.md section 9)
        out.append(table("shell.panel", {"transparency_mode": "glass", "borders": True, "border_color": pal["accent"],
                                         "border_width": 1, "list_item_background": True,
                                         "control_center_placement": "floating", "control_center_position": "top_center",
                                         "session_placement": "floating"}))

    # GPU poll: not set here. The GPU meter reads a cheap counter (rack.luau) and never asks Noctalia's probe where one
    # exists; the user's own [system.monitor] gpu_poll_seconds governs anything else that uses the probe.

    # OSD + toasts: drop out of the shelf (top center, under the bar)
    osd_kinds = {}
    if island_on and "volume" in events:
        osd_kinds["volume"] = False
    if island_on and "brightness" in events:
        osd_kinds["brightness"] = False
    if island_on and "media" in events:
        osd_kinds["media"] = False      # Noctalia's own track-change popup sits in the same top-center slot
    out.append(table("osd", {"position": "top_center", "offset_y": 6, "border_color": pal["accent"]}))
    if osd_kinds:
        out.append(table("osd.kinds", osd_kinds))
    # Noctalia's session panel (and `noctalia msg session ...`) through Peace Out's send-off (peaceout/REQUESTS.md).
    # Arrays replace on merge, so the user's actions are copied with only `command` (and the countdown: Peace Out
    # confirms itself) changed. Lock goes to Bouncer only once Bouncer is live (not on hold).
    repo = Path(__file__).resolve().parent.parent.parent
    hold = Path(args.state_dir or "").expanduser() / "hold" if args.state_dir else None
    def live(comp, binary):
        return (repo / comp / "bin" / binary).exists() and not (hold and (hold / comp).exists())
    if ts.get("peace", True) and live("peaceout", "bro-peace"):
        bro = find_program("bro") or (str(Path.home() / ".local/bin/bro") if (Path.home() / ".local/bin/bro").exists() else "bro")
        cmds = {"logout": f"{bro} peace logout", "lock_and_suspend": f"{bro} peace sleep", "suspend": f"{bro} peace sleep",
                "reboot": f"{bro} peace reboot", "shutdown": f"{bro} peace shutdown"}
        if live("bouncer", "bro-lock"):
            cmds["lock"] = f"{bro} lock"
        base_actions = (((base.get("shell") or {}).get("session") or {}).get("actions")) or [
            {"action": a, "enabled": True} for a in ("lock", "logout", "lock_and_suspend", "reboot", "shutdown")]
        for a in base_actions:
            if not isinstance(a, dict):
                continue
            a = dict(a)
            if a.get("action") in cmds:
                a["command"] = cmds[a["action"]]
                if "countdown_seconds" in a:
                    a["countdown_seconds"] = 0.0
            lines = ["[[shell.session.actions]]"] + [f"{k} = {toml_val(v)}" for k, v in a.items() if v is not None]
            out.append("\n".join(lines) + "\n")

    notif_kv = {}
    if ts["toasts"] == "top_center":
        notif_kv.update({"position": "top_center", "offset_y": 6})
    if island_on and "notifications" in events:
        notif_kv["filter_order"] = ["topshelf_shell", "topshelf_island"]
    if plan["prism_capable"]:
        # the BrOS Noctalia toast: one owner. island/classic keep the stock toast byte for byte (bros_style=stock)
        prism = plan["effective"] in ("prism", "prism_deck")
        notif_kv["bros_style"] = "prism" if prism else "stock"
        if prism:
            notif_kv["bros_tint"] = "deck" if plan["effective"] == "prism_deck" else "angelic"
            notif_kv["bros_spectrum"] = rainbow
            notif_kv["bros_motion"] = "full"
            if prism_capable(args.prism_controls, feature="prism_controls"):
                prefs = prism_preferences(ts)
                notif_kv["bros_motion"] = prefs.pop("prism_motion")
                spectrum = prefs.pop("prism_spectrum")
                if spectrum:
                    notif_kv["bros_spectrum"] = [color.strip() for color in spectrum.split(",")]
                notif_kv.update({f"bros_{key}": value for key, value in prefs.items()})
    if notif_kv:
        out.append(table("notification", notif_kv))
    if island_on and "notifications" in events:
        # the island shows them; keep history and sounds, skip the toast
        # The island shows app notifications; Noctalia keeps them in history (and plays the sound) but skips its toast.
        # `match` is an app-name token, `match_content` a regex: ".*" content = every notification. The shell's own
        # internal toasts (config errors, plugin notices) never reach the island (no D-Bus), so they keep their toast
        # through a first filter on the "noctalia" app token.
        out.append(table("notification.filter.topshelf_shell", {"enabled": True, "match": "noctalia", "show_toast": True,
                                                                  "save_history": True, "play_sound": True}))
        out.append(table("notification.filter.topshelf_island", {"enabled": True, "match_content": ".*", "show_toast": False,
                                                                   "save_history": True, "play_sound": True}))
    sys.stdout.write("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
