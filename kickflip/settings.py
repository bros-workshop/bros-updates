"""Kickflip's user-facing deck settings and fragment diagnostics."""
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "longboard/lib"))
from longboard import deck, env

COMMANDS = ("get", "set", "unset")

CHOICES = {
    "backdrop": ("starfield", "aurora", "grid", "embers", "rain", "plain", "wallpaper", "solid"),
    "bar": ("fixed", "ride"), "flick": ("one", "momentum", "calmer", "current", "calmest"), "settle": ("tight", "soft", "pop"),
}
BOOLEANS = {"enabled": True, "wrap": False, "prism": False, "walls": True, "edge_flip": True}
NUMBERS = {
    "zoom": (1.0, 0, 3), "edge_glow": (1.0, 0, 4), "spin_speed": (1.0, 0.2, 3),
    "holo": (0.7, 0, 2), "rays": (0.7, 0, 2), "reflection": (1.0, 0, 2),
    "rays_ambient": (1.0, 0, 2), "rays_mix": (0.6, 0, 1), "fov": (40, 10, 100),
    "edge_flip_delay": (450, 150, 1500),
    "shine": (1.0, 0, 4), "hold_fingers": (4, 0, 5), "swipe_distance": (0, 0, 5000),
}
DEFAULTS = {k: v[0] for k, v in CHOICES.items()} | BOOLEANS | {k: v[0] for k, v in NUMBERS.items()}


def chosen(data):
    settings = DEFAULTS | {k: v for k, v in data.get("kickflip", {}).items() if k in DEFAULTS}
    settings["flick_mode"] = "momentum" if settings["flick"] in CHOICES["flick"][1:] else "one"
    return settings


def plugin_values(settings, level="full-send", tier="solid"):
    """What hooks/install writes for these settings. A test holds the two together."""
    values = {key: settings[key] for key in (*BOOLEANS, "bar", "settle", "flick_mode", "hold_fingers", "edge_flip_delay")}
    values |= {key: float(settings[key]) for key in NUMBERS if key not in values}
    values["backdrop"] = "solid" if settings["backdrop"] == "plain" else settings["backdrop"]
    values["flick_preset"] = settings["flick"] if settings["flick"] in ("current", "calmest") else "calmer"
    if level == "locked-in":
        values["enabled"] = False
    if level == "chill" or tier == "potato":
        values |= {"reflection": 0.0, "holo": round(values["holo"] / 2, 2), "rays": 0.0}
    return {"plugin.kickflip." + key: value for key, value in values.items()}


def read():
    settings = chosen(deck.load_json(env.deck_file()) if env.deck_file().is_file() else {})
    fragment = env.fragments_dir() / "50-kickflip.lua"
    applied = fragment.read_text() if fragment.is_file() else ""
    backdrop = re.search(r"^\s*backdrop = \[==\[([^\n]*)\]==\],$", applied, re.M)
    effective = backdrop[1] if backdrop else None
    cached = "solid" if settings["backdrop"] == "plain" else settings["backdrop"]
    hold = env.state_dir() / "hold/kickflip"
    try:
        held = "by=registry" not in hold.read_text().splitlines()
    except FileNotFoundError:
        held = False
    reasons = (
        (env.state_dir().joinpath("bailed").is_file(), "HyprBro is bailed."),
        (held, "Kickflip is on hold."),
        (not effective, "Kickflip has no generated fragment."),
        ("enabled = false," in applied, "The cube is off in the active configuration."),
    )
    reason = next((message for applies, message in reasons if applies), "")
    settings["backdrop_status"] = {
        "available": not reason,
        "reason": reason,
        "generated": effective,
        "pending": effective != cached,
    }
    return settings


def set_value(key, value):
    if key not in DEFAULTS:
        raise ValueError(f"unknown Kickflip setting {key!r}")
    value = deck.parse_value(value)
    if key in CHOICES and value not in CHOICES[key]:
        raise ValueError(f"{key} expects {', '.join(CHOICES[key])}")
    if key in BOOLEANS and type(value) is not bool:
        raise ValueError(f"{key} expects true or false")
    if key in NUMBERS:
        _, low, high = NUMBERS[key]
        types = (int,) if key in {"hold_fingers", "edge_flip_delay"} else (int, float)
        if type(value) not in types or not low <= value <= high:
            raise ValueError(f"{key} expects a number from {low} to {high}")
    return value


def main(cmd, args):
    if cmd not in COMMANDS:
        raise ValueError(f"unknown Kickflip move {cmd!r}")
    if cmd == "get" and len(args) <= 1:
        settings = read()
        print(json.dumps(settings[args[0]] if args else settings, indent=2))
        return 0
    if (cmd, len(args)) not in {("set", 2), ("unset", 1)}:
        raise ValueError("usage: bro kickflip get [KEY] | set KEY VALUE | unset KEY")
    key = args[0]
    bro = [str(env.ROOT / "bin/bro"), "deck"]
    if cmd == "unset":
        if key not in DEFAULTS:
            raise ValueError(f"unknown Kickflip setting {key!r}")
        params = [f"kickflip.{key}"]
    else:
        params = [f"kickflip.{key}", json.dumps(set_value(key, args[1]))]
    result = subprocess.run([*bro, cmd, "--no-apply", *params])
    if result.returncode:
        return result.returncode
    # Cube settings only change Kickflip's fragment. Commit its reload without reriding the wallpaper
    # service or depending on the rest of the deck's hooks to finish.
    result = subprocess.run([*bro, "ride", "current", "--only", "kickflip"])
    if result.returncode:
        return result.returncode
    if key == "backdrop":
        status = read()["backdrop_status"]
        if not status["available"]:
            print(f"Backdrop saved. {status['reason']}")
        elif status["pending"]:
            raise ValueError("backdrop saved, but the Kickflip fragment still has a different value")
        else:
            print("The backdrop shows around the cube while it turns.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], sys.argv[2:]))
    except (ValueError, OSError, KeyError, deck.DeckError) as e:
        sys.exit(f"bro kickflip: {e}")
