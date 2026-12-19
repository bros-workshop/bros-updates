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

import argparse
import json
import os
import re
import shutil
import subprocess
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

CLOCK_DEFAULTS = {"clock_position": "layout", "clock_size": "normal", "clock_date": "show", "clock_format": "24h"}


DEFAULT_TS = {
    **CLOCK_DEFAULTS,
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
    "net_spark": "split",          # split (download cool / upload warm) | mirror (upload below a baseline) | accent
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
NEEDS_NATIVE_NOTICE = "Needs the BrOS Noctalia build. Until then notifications use the classic toast."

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
    if not base:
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


def validate_local(key, value):
    if key not in DEFAULT_TS:
        raise ValueError(f"unknown Shelf setting {key!r}. Choose: " + ", ".join(sorted(DEFAULT_TS)))
    choices = TS_ENUMS.get(key)
    if choices is not None:
        if value not in choices:
            valid = ", ".join("null" if choice is None else choice for choice in choices)
            raise ValueError(f"{key} expects one of: {valid}")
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
        if f.name in ("topshelf.toml",) or f.name.startswith("zz-testbed"):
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


def clock_widget(profile, selected, widgets):
    """Reuse the native minute clock unless Arcade mounts its clock over workspace dots."""
    changed = CLOCK_DEFAULTS.keys() & selected.keys()
    if profile not in ("arcade", "neon") and (not changed or
            (changed == {"clock_position"} and selected["clock_position"] == "layout")):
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


def clock_lanes(lanes, profile, selected, widgets):
    if "ts_clock" not in widgets or (profile == "hud" and not (CLOCK_DEFAULTS.keys() & selected.keys())):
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


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--send", default=os.environ.get("HYPRBRO_SEND", "full-send"))
    ap.add_argument("--rig", default=os.environ.get("HYPRBRO_RIG"))
    ap.add_argument("--base", default=None, help="the user's noctalia config dir (to keep bar name/style)")
    ap.add_argument("--state-dir", default=os.environ.get("HYPRBRO_STATE"))
    ap.add_argument("--boombox-installed", action="store_true", help="Boombox is installed and can own charger cues")
    ap.add_argument("--prism-status", default=None, choices=("0", "1"),
                    help="the running shell's bros_prism_toast status flag (the marker file wins when present)")
    ap.add_argument("--prism-controls", action="store_true", help="the running shell supports Prism controls")
    ap.add_argument("--notify-plan", action="store_true", help="print the notification owner plan as JSON and exit")
    args = ap.parse_args(argv)

    deck = load_json(args.deck)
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

    viz = bool(ts["viz"]) and send == "full-send"
    events = ts["island_events"] if isinstance(ts["island_events"], list) else ISLAND_EVENTS[profile]
    events = island_events_for(events, plan["effective"], profile)
    island_on = bool(ts["island"]) and profile != "hud" and bool(events)
    spark = bool(ts["sparklines"])
    layout = ts["meter_layout"]
    arranged = layout in TS_ENUMS["meter_layout"][1:]
    paired = has_battery and ts["show_battery"] and profile != "neon"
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
    if arranged:
        # A layout owns the whole cluster. Keep the user's split, order and
        # history choices intact for the return to Labels right.
        for name in ("ts_io", "ts_io_c"):
            rack(name, ["cpu", "gpu", "ram", "temp", "net", "watts"], [], compact=True)
            widgets[name].update(meter_layout=layout, paired_cell=paired, history_style="columns")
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
        # one rack per bar: every Noctalia widget commits the bar on its own, so one widget = one commit per tick
        allm = ["cpu", "gpu", "ram", "temp", "net"] + watt_m
        if isinstance(ts.get("meters"), list):
            picked = [m for m in ts["meters"] if m in KNOWN_METERS and (m != "watts" or has_watts)]
            allm = list(dict.fromkeys(picked)) or allm
        rack("ts_io", allm, ["cpu", "net"], compact=True)
        rack("ts_io_c", allm, ["cpu", "net"], compact=True)
    overrides_c = {k: v for k, v in (ts.get("meter_color_overrides") or {}).items()
                   if isinstance(k, str) and v in ("deck", "heat", "accent")}
    if overrides_c:
        for w in widgets.values():
            if w.get("type") == f"{PLUGIN}:rack":
                w["meter_colors"] = overrides_c
    spaces = ts["workspaces"] if ts["workspaces"] in TS_ENUMS["workspaces"] else "gems"
    if spaces != "classic":
        widgets["ts_spaces"] = {"type": f"{PLUGIN}:spaces", "style": spaces}
    if profile == "arcade" and spaces == "dots":
        widgets["ts_spaces"]["style"] = "arcade"
    clock_widget(profile, selected, widgets)
    widgets["ts_update"] = {"type": f"{PLUGIN}:update"}
    widgets["ts_heybro"] = {"type": f"{PLUGIN}:heybro"}
    # with house panels the chip is the SHELF handle beside the launcher (no swatch bars next to the volume)
    widgets["ts_chip"] = {"type": f"{PLUGIN}:chip", "show_level": profile == "hud", "show_swatch": not ts["replace_panels"],
                          "show_send": not ts["power_button"]}
    if has_battery and ts["show_battery"]:
        skin = ts["battery_skin"] if ts["battery_skin"] in TS_ENUMS["battery_skin"] else DEFAULT_TS["battery_skin"]
        bc = ts["battery_colors"] if ts["battery_colors"] in ("deck", "heat", "accent") else ts["meter_colors"]
        widgets["ts_cell"] = {"type": f"{PLUGIN}:cell", "skin": skin, "colors": bc, "show_time": True,
                              "hearts": ts["battery_hearts"], "pixel": ts["battery_pixel"],
                              "pixel_scales": []}
    if arranged and paired:
        widgets["ts_cell"]["meter_layout"] = layout
    if profile == "neon":
        widgets["ts_chip"]["deck_label"] = True
    if profile == "arcade":
        widgets["ts_chip"]["deck_label"] = True
        if "ts_cell" in widgets and not arranged:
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

    def lanes(compact: bool):
        show_weather = weather and (not compact or ts["weather"] is True)
        g = "ts_gap"
        sysw, iow = ("ts_sys_c", "ts_io_c") if compact else ("ts_sys", "ts_io")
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
        st, ce = st + extra("extra_start"), ce + extra("extra_center")
        en = en[:-1] + extra("extra_end") + en[-1:] if en and en[-1] in ("session", "ts_power") else en + extra("extra_end")
        return st, ce, en

    # With a rig: roomy lanes by default (monitors plugged in later are usually desktop screens at scale 1) and a
    # compact override per known narrow panel (laptop eDP at 1.5x). Without a rig: compact everywhere (always fits).
    narrow_mons = [c for c, u in mons if u < WIDE]
    if mons:
        start, center, end = lanes(False)
        overrides = {c: lanes(True) for c in narrow_mons}
    else:
        start, center, end = lanes(True)
        overrides = {}
    out = []
    out.append("# Top Shelf - generated by topshelf/tools/gen-noctalia.py. Do not edit: changes are overwritten when\n"
               "# the deck or Send level changes. Your own config.toml stays the base layer; delete this file (or run\n"
               "# `bro bail`) to get your plain bar back.\n"
               f"# profile={profile} send={send} deck={deck.get('name', 'default')}\n")
    bar_kv: dict = {"start": start, "center": center, "end": end}
    if not user_styled:
        # fresh machine: a HyprBro bar look (glass strip flush with the top edge, rounded bottom corners)
        bar_kv.update({"position": "top", "thickness": 36, "margin_edge": 0, "margin_ends": 0, "padding": 10,
                       "widget_spacing": 6, "radius_top_left": 0, "radius_top_right": 0, "radius_bottom_left": 14,
                       "radius_bottom_right": 14, "concave_edge_corners": True, "background_opacity": 0.72,
                       "compositor_blur": True, "color": "on_surface", "icon_color": "primary"})
    bar_kv.update(layout_bar(profile, selected, pal["accent"], bars.get(bar, {})))
    apply_pill_finish(bar_kv, profile, ts["pill_finish"], pal["accent"])
    if compact_look and profile in ("cockpit", "hud", "island"):
        bar_kv["widget_spacing"] = 3
    out.append(table(f"bar.{bar}", bar_kv))

    bar_scales = {}
    for c, (st, ce, en) in overrides.items():
        key = "ts_" + re.sub(r"[^A-Za-z0-9]", "_", c).lower()
        monitor = {"match": c, "start": st, "center": ce, "end": en}
        if compact_look:
            # Reserve room for a six-icon tray, music and the date. The HUD
            # has a second rack sharing the left lane with the workspaces.
            center_clock = "ts_clock" in ce
            if profile == "hud" and center_clock:
                monitor["scale"] = min(bar_scale, .86)
            elif profile in ("cockpit", "hud") or center_clock:
                monitor["scale"] = min(bar_scale, 1.0)
        if arranged and ce:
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
    for st, ce, en in overrides.values():
        used |= set(st + ce + en)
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
            out.append(table(f"widget.{toml_str(name)}", options))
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
        out.append(table("widget.media", {"hide_when_no_media": True, "title_scroll": "on_hover", "max_length": 220}))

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
        bro = shutil.which("bro") or (str(Path.home() / ".local/bin/bro") if (Path.home() / ".local/bin/bro").exists() else "bro")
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
