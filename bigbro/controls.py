"""Join shipped Studio choices to Lingo's index. Never dispatch a user-supplied command."""
from dataclasses import dataclass
from functools import cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import tomllib

from lingo import env, setting_catalog as index, setting_pages, settings
from notices import model as notice_model, settings as notices
import bro_privacy
import copy_checks
import voice_setting
from welcome.customize import Places, field, read_pages, resolve_image
import words as w

ROOT = Path(__file__).resolve().parents[1]
INHERIT = object()
# Enable one verified owner at a time. Unknown owners and non-scalar controls stay in Studio.
OWNERS = {"bar": "topshelf", "notices": "notices", "cursor": "fit", "style": "appearance",
          "windows": "windows", "deck": "longboard", "mouse": "mouse",
          "bigbro": "bigbro", "copies": "bigbro", "privacy": "privacy"}
STORES = {"notices": notices, "copies": copy_checks, "privacy": bro_privacy}
COMPONENT = {"appearance": "fit", "windows": "longboard", "mouse": "fluid", "privacy": "core"}
EXCLUSIONS = {
    "bar.viz": "capture", "bar.weather": "network", "bar.peace": "session",
    "bar.island-events": "linked", "bar.notify-style": "linked",
    "privacy.pictures": "privacy", "privacy.weather": "privacy", "privacy.currency": "privacy",
    "cursor.buttons": "buttons", "cursor.displaylink-cap": "cap", "style.nightlight": "warmth",
}
# If these are unset, Noctalia's own preferences override the Studio default.
PLUGIN = {"bar_height", "pause_fullscreen", "island_width", "chill_factor"}
# Studio's shelf-preview.py puts the actual indicator in the same close-up
# rectangle on each of these 768 x 432 cards. Show it at a legible size.
CLOSEUPS = {"workspaces", "meter_style", "meter_colors", "battery_skin", "battery_colors",
            "values", "spark_style", "net_spark", "sparklines", "island", "power_button"}


# Settings that guard something: the choice that tightens it, and what every other choice loosens. A new setting
# of these owners that isn't here waits, whichever way it goes.
GUARDS = {
    "bigbro.hey-bro": (False, "microphone"), "bigbro.t3-aloud": (False, "aloud"), "bigbro.do-it": (False, "say-so"),
    "bigbro.wake-phrase": (None, "say-so"), "privacy.forget": (True, "privacy"), "copies.check-every-file": (True, "checks"),
}
GUARDED = {"bigbro", "copies", "privacy"}
FREE = {"bigbro.voice"}


class Unavailable(ValueError):
    """Missing or inconsistent observations cannot authorize a write."""


class Inactive(Unavailable):
    """This value cannot take effect on the active shell or hardware."""


def shelf_read(key):
    result = subprocess.run([str(ROOT / "bin/bro"), "shelf", "get", key], timeout=6,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise Unavailable
    return json.loads(result.stdout)


def document(path, *, fingerprint=False):
    try:
        if path.is_symlink() or path.stat().st_size > 1024 * 1024:
            raise Unavailable
        raw = path.read_bytes()
        data = json.loads(raw)
    except FileNotFoundError:
        if fingerprint:
            raise Unavailable
        return {}
    if not isinstance(data, dict):
        raise Unavailable
    return (data, hashlib.sha256(raw).hexdigest()) if fingerprint else data


@cache
def descriptions(page_id):
    # Use the shipped page, not templates from a user's installed customization.
    folders = [ROOT / COMPONENT.get(page_id, page_id) / "customize", ROOT / "topshelf/plugin/assets/customize"]
    found = read_pages(folders).get(page_id)
    if not found:
        return {}
    page, path = found
    return {setting_pages.full_key(page, opt): (opt, path) for opt in setting_pages.controls(page)}


@cache
def places():
    return Places(read_pages([*sorted(ROOT.glob("*/customize")), ROOT / "topshelf/plugin/assets/customize"]))


@dataclass(frozen=True)
class Observed:
    value: object
    stored: object
    inherited: object
    context: str = ""
    deck: str = ""


@dataclass(frozen=True)
class Control:
    area: str
    key: str
    row: dict
    option: dict
    path: Path | None

    @property
    def id(self):
        return f"{self.area}.{self.key}"

    @property
    def title(self):
        if self.id == "bigbro.hey-bro":
            return w.WAKE_TITLE.format(phrase=voice_setting.phrase())
        return w.SETTING_NAMES.get(self.id) or self.option.get("label") or self.key.replace("-", " ").capitalize()

    @property
    def owner_key(self):
        return self.row["actions"]["set"][2]

    @property
    def kind(self):
        widget = self.option.get("type")
        if widget == "toggle":
            return "boolean"
        if widget in ("slider", "number"):
            return "integer" if all(type(self.option.get(k)) is int for k in ("min", "max", "step")) else "number"
        return self.row["type"]

    def bounds(self):
        return (self.row.get("minimum", self.option.get("min")),
                self.row.get("maximum", self.option.get("max")))

    def choices(self):
        if self.kind == "boolean":
            return [True, False]
        if self.kind == "enum":
            return [key for key in self.row["values"] if key != "null"]
        return []

    def coerce(self, value):
        # The return value always comes from a bounded number or a declared choice.
        if self.kind in ("integer", "number"):
            lo, hi = self.bounds()
            text = str(value).removesuffix("%")
            if lo is None or hi is None or not re.fullmatch(r"-?[0-9]{1,7}(?:\.[0-9]{1,5})?", text):
                raise Unavailable
            v = float(text)
            if not math.isfinite(v) or not lo <= v <= hi or self.kind == "integer" and not v.is_integer():
                raise Unavailable
            return int(v) if self.kind == "integer" else v
        norm = settings.norm(str(value))
        if self.kind == "boolean":
            if norm in {"true", "on", "yes", "enable", "enabled", "show"}:
                return True
            if norm in {"false", "off", "no", "disable", "disabled", "hide"}:
                return False
        for v in self.choices():
            if norm in (settings.norm(str(v)), settings.norm(self.label(v))):
                return v
        raise Unavailable

    def say(self, moment, **facts):
        """A setting's own words for one moment, laid over the general ones: read, same, refused, review, back,
        done or undone. Each is a dict of card fields."""
        return {}

    def validate(self, value):
        if type(value) is not bool and self.kind == "boolean":
            raise Unavailable
        if self.kind == "integer" and type(value) is not int:
            raise Unavailable
        if self.coerce(value) != value:
            raise Unavailable
        return value

    def details(self, value):
        return next((item for item in self.option.get("choices", []) if item["value"] == value), {})

    def description(self, value):
        return self.details(value).get("help", "")

    def label(self, value):
        if value is INHERIT:
            return w.FOLLOW_DEFAULT
        if self.id in {"bar.show-battery", "bar.show-usage"}:
            return w.VISIBLE if value else w.HIDDEN
        if self.id == "notices.duration":
            return w.NOTICE_TIME.format(scale=value, info=notice_model.BASE_SECONDS["good"] * value / 100)
        if label := self.details(value).get("label"):
            return label
        if type(value) is bool:
            return w.ON if value else w.OFF
        return str(value).replace("_", " ").replace("-", " ") if isinstance(value, str) else str(value)

    def preview(self, value):
        if self.id == "notices.duration":
            return dict(fraction=value / notices.DURATION_MAX, duration=value)
        preview = self.details(value).get("preview") or {}
        if not preview and value == self.option.get("default"):
            preview = self.option.get("preview", {})
        if self.path and isinstance(preview, dict) and preview.get("image"):
            path = resolve_image(preview["image"], self.path.parent, OWNERS[self.area])
            if path and Path(path).is_relative_to(ROOT):
                return dict(image=Path(path).as_uri(), closeup=self.area == "bar" and self.owner_key in CLOSEUPS)
        return {}

    def guard(self, value):
        """What this choice loosens, or nothing."""
        if self.area not in GUARDED or self.id in FREE:
            return ""
        tight, loosens = GUARDS.get(self.id, (None, "unstated"))
        return "" if tight is not None and value == tight else loosens

    def token(self, value):
        self.validate(value)
        if self.kind == "boolean":
            return settings.value_for(self.row, "true" if value else "false") or str(value).lower()
        return str(value)

    def command(self, verb="get", value=None):
        if self.id == "copies.check-every-file":
            return w.COPY_COMMAND[value if verb == "set" else verb]
        template = self.row.get("canonical", {}).get(verb, {}).get("argv")
        if not template:
            return ""
        parts = []
        for part in template:
            word = self.token(value) if part == "{value}" else part
            # Lingo accepts spoken key and value names. Preserve numeric precision.
            parts.extend([word] if part == "{value}" and self.kind in ("integer", "number")
                         else settings.norm(word).split())
        return shlex.join(["bro", *parts])

    def read(self):
        key = self.owner_key
        if self.area == "bigbro":
            data, default = voice_setting.read(), voice_setting.DEFAULTS.get(key, False)
            return Observed(data.get(key, default), data.get(key, INHERIT), default)
        if store := STORES.get(self.area):
            stored = store.explicit(key)
            default = store.DEFAULTS[key]
            return Observed(default if stored is None else self.validate(stored),
                            INHERIT if stored is None else stored, self.validate(default))
        local = document(env.config_dir() / "topshelf.json")
        deck, context = document(env.deck_file(), fingerprint=True)
        if not isinstance(deck.get("topshelf", {}), dict) or (env.state_dir() / "bailed").exists():
            raise Unavailable
        shelf = deck.get("topshelf", {}) | local
        if key in {"show_battery", "battery_skin", "battery_colors"}:
            has_battery, _ = field(document(env.rig_file()), "power.battery")
            if has_battery is False:
                raise Inactive("battery")
            if key != "show_battery" and shelf.get("show_battery") is False:
                raise Inactive("hidden")
        if key == "show_usage" and not any((Path.home() / ".t3/caches" / name).exists()
                                           for name in ("claudeAgent.json", "codex.json")):
            raise Inactive("usage")
        if key == "island" and (shelf.get("profile") == "hud" or shelf.get("island_events") == []):
            raise Inactive("island")
        if key.startswith("prism_"):
            status = shelf_read("--studio-json")
            if not isinstance(status, dict) or status.get("prism_controls_notice") or status.get(
                    "notify_effective") not in {"prism", "prism_deck"}:
                raise Inactive("prism")
        stored = local.get(key, INHERIT)
        fallback = self.row.get("default")
        if fallback is None:
            fallback = self.option.get("default")
        inherited, present = field(deck, self.row["full_key"])
        if key == "battery_colors" and inherited is None:
            fallback = lookup("bar", "meter-colors").read().value
        inherited = self.validate(inherited if present and inherited is not None else fallback)
        if stored is not INHERIT:
            self.validate(stored)
        current = inherited if stored is INHERIT else stored
        if key in PLUGIN and self.validate(shelf_read(key)) != current:
            raise Unavailable
        return Observed(current, stored, inherited, context)

    def write(self, before, value):
        if self.read() != before:
            raise Unavailable
        if value is not INHERIT:
            self.validate(value)
        if self.area == "bigbro":
            setters = {"voice": voice_setting.save, "do_it": voice_setting.set_do_it, "hey_bro": voice_setting.set_wake,
                       "t3_aloud": voice_setting.set_aloud, "wake_phrase": voice_setting.set_phrase}
            if self.owner_key not in setters:
                raise Unavailable
            try:
                setters[self.owner_key](None if value is INHERIT else value,
                                        expected=None if before.stored is INHERIT else before.stored)
            except SystemExit as error:
                # The same owner reports missing kits and service failures to the CLI.
                raise OSError(str(error)) from error
            return True
        if store := STORES.get(self.area):
            expected = None if before.stored is INHERIT else before.stored
            if value is INHERIT:
                store.reset(self.owner_key, expected=expected)
            else:
                store.save(self.owner_key, value, expected=expected)
            return True
        verb = "reset" if value is INHERIT else "set"
        args = index.argv_for(self.row, verb, None if value is INHERIT else self.token(value))
        prior = [] if before.stored is INHERIT else [before.stored]
        expected = json.dumps([self.owner_key, prior, before.context])
        return run_owner(args, HYPRBRO_SHELF_EXPECTED=expected)

    def confirmed(self, observed):
        if self.area != "bar":
            return True
        layer = document(env.state_dir() / "topshelf/deck-effective.json")
        value, present = field(layer, self.row["full_key"])
        if not isinstance(layer.get("topshelf"), dict) or (present and value is not None and value != observed.value):
            return False
        if not present and observed.stored is not INHERIT:
            return False
        base = Path(os.environ.get("NOCTALIA_CONFIG_HOME") or env.config_home())
        text = (base / "noctalia/topshelf.toml").read_text()
        if self.key == "show-battery":
            return ("ts_cell" in text) == observed.value
        if self.key == "show-usage":
            return ("ts_usage" in text) == observed.value
        if self.key == "island":
            settings = tomllib.loads(text).get("plugin_settings", {}).get("hyprbro/topshelf", {})
            return (settings.get("island") is observed.value and
                    (observed.value or "[notification.filter.topshelf_island]" not in text))
        if self.key.startswith("prism-"):
            name = self.owner_key.replace("prism_", "bros_", 1)
            return tomllib.loads(text).get("notification", {}).get(name) == observed.value
        return True


def run_owner(args, **environment):
    result = subprocess.run([str(ROOT / "bin/bro"), *args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12,
                            env={**os.environ, **environment})
    if result.returncode == 75:
        raise Unavailable
    return result.returncode == 0


@cache
def lookup(area, key):
    if area not in OWNERS or f"{area}.{key}" in EXCLUSIONS:
        return None
    row = index.load()["areas"][area]["keys"].get(key)
    if not row:
        return None
    full_key = "name" if area == "deck" and key == "name" else row["full_key"]
    option, path = descriptions(OWNERS[area]).get(full_key, ({}, None))
    if area in ("deck", "cursor", "style", "windows"):
        from deck_choices import join
        return join(area, key, row, option, path)
    if area == "mouse":
        if (key == "effect" and option and row["actions"].get("set") == ["mouse", "set", "effect", "{value}"]
                and row["actions"].get("reset") == ["mouse", "reset", "effect"]):
            from mouse_choices import MouseEffect
            return MouseEffect(area, key, row, option, path)
        return None
    control = Control(area, key, row, option, path)
    owner_key = key.replace("-", "_")
    # Both templates must name the selected key on its real owner. Only the
    # value slot varies and it can only be filled by coerce() above.
    backend = "bigbro" if area == "copies" else area
    unset = [area, "set", owner_key, "default"] if area == "privacy" else [backend, "unset", owner_key]
    if (row["actions"].get("set") != [backend, "set", owner_key, "{value}"]
            or row["actions"].get("reset") != unset):
        return None
    if control.kind in ("integer", "number"):
        return control if None not in control.bounds() else None
    if control.id == "bigbro.wake-phrase":
        from wake_choice import WakePhrase
        return WakePhrase(area, key, row, option, path)
    if control.kind == "boolean" or control.kind == "enum" and control.choices():
        return control
    return None
