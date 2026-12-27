#!/usr/bin/env python3
"""Machine-readable Customize model and owner command dispatcher for Studio."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import sys
import tempfile
import wave
from functools import cache
from pathlib import Path

ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT / "welcome" / "lib"))
sys.path.insert(0, str(ROOT / "lingo" / "lib"))
sys.path.insert(0, str(ROOT / "longboard" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import product_names as products  # noqa: E402
from low_hp import has_battery  # noqa: E402
from quick_args import Parser  # noqa: E402
from welcome import env, picks  # noqa: E402
from welcome.customize import Places, borrowed, expand_path, field, options, read_pages, resolve_image, substitute  # noqa: E402
from welcome.runner import Result, run_process  # noqa: E402

PICK_CHAPTERS = {
    "boombox": "sound", "bouncer": "lock", "drip": "effects", "kickflip": "cube",
    "longboard": "deck", "wallpapers": "wallpaper", "topshelf": "bar", "fluid": "plasma",
    "fit": "icons", "send": "power", "zone": "saver",
}
PICK_KEYS = {
    ("longboard", "name"): "deck.deck",
    ("longboard", "wallpapers.mode"): "wallpaper.mode",
    ("drip", "open_pool"): "effects.open",
    ("drip", "close_pool"): "effects.close",
    ("wallpapers", "wallpapers.mode"): "wallpaper.mode",
    **{("boombox", key): f"sound.cue_{key.replace('-', '_')}"
       for key in ("lock", "unlock", "deck", "window-close")},
}
TYPES = {"choice", "toggle", "multi", "order", "pool", "number", "slider", "text", "map", "action", "readonly"}
SETTING_TYPES = TYPES - {"action", "readonly"}
# Pages whose per-Deck edits name the Deck they were read on (Studio sends --expected-deck). The Wallpapers
# page lists that Deck's own pictures, so a page left open across a ride must never save them onto the next
# Deck: Golden Era once showed Zalgo's panels that way.
DECK_BOUND_PAGES = ("windows", "longboard", "wallpapers")
# These saves wait for a person to type the administrator password, and the startup screens then take a minute
# to build. Read Aloud downloads its voice first. Stopping one halfway leaves the startup files changed and the choice unsaved.
PASSWORD_PAGES = ("boot", "password", "reader")
PASSWORD_WAIT = 1800
RENDER_FLAGS = {"shot", "size", "verbose", "tour", "single", "out", "only", "name", "scale", "capture",
                "preview-state", "times"}


def valid_argv(argv) -> bool:
    return isinstance(argv, list) and bool(argv) and all(isinstance(a, str) for a in argv)


def run(argv: list[str], timeout: int, *, cancel_with_parent: bool = False) -> Result:
    if not valid_argv(argv):
        raise ValueError("The owner command is missing or invalid")
    argv = products.page_argv(argv)
    if argv[0] == "bro":
        argv = [os.environ.get("STUDIO_BRO") or env.bro(), *argv[1:]]
    return run_process(argv, timeout, cancel_with_parent=cancel_with_parent)


def query(argv, timeout: int = 5):
    result = run(argv, timeout, cancel_with_parent=True)
    if not result.ok:
        raise ValueError(result.line())
    try:
        return json.loads(result.out)
    except ValueError as exc:
        raise ValueError("The owner command returned invalid JSON") from exc


@cache
def wake_phrase_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bigbro_wake_phrase", ROOT / "bigbro" / "wake_phrase.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def name_wake_phrase(page, local):
    """Show the person's own wake phrase wherever the page says "your wake phrase"."""
    phrase = "“" + wake_phrase_module().current(local) + "”"
    for opt in options(page):
        if opt["key"] == "bigbro.hey_bro":
            for name in ("label", "card_help", "help"):
                if isinstance(opt.get(name), str):
                    opt[name] = opt[name].replace("your wake phrase", phrase)


def without(page, key):
    """Leave one setting out of the page this PC shows."""
    for section in page["sections"]:
        section["options"] = [opt for opt in section["options"] if opt["key"] != key]
    page["sections"] = [section for section in page["sections"] if section["options"]]
    if "main_controls" in page:
        page["main_controls"] = [ref for ref in page["main_controls"] if ref != key]
    layout = page.get("one_page")
    if layout:
        groups = [dict(group, controls=[ref for ref in group["controls"] if ref != key])
                  for group in layout["groups"]]
        page["one_page"] = dict(layout, groups=[g for g in groups if g["controls"]])


def scope_battery(page):
    """A PC without a battery has nothing to set about one, or about a charger."""
    if page["id"] in ("boombox", "saving", "topshelf", "zone") and env.rig_get("caps.battery", True) is False:
        for key in [opt["key"] for opt in options(page) if re.search("battery|charger|^send_panel$", opt["key"])]:
            without(page, key)


def scope_bruddy(page):
    """A costume and the hat need the 3D figure. bruddy_settings.note_drawing keeps this mark while the PC can't draw it."""
    if (env.hb_state() / "bruddy-flat").exists():
        for key in ("costume", "hat"):
            without(page, key)


def scope_bigbro(page, local):
    """Keep the registered commands intact. Only filter Studio's visible model."""
    # The reader invokes the t3 CLI. Never open a thread or inspect its database
    # to build this page. Keep an explicit preference reachable for reset/Undo.
    if shutil.which("t3") or isinstance(local, dict) and type(local.get("t3_aloud")) is bool:
        name_wake_phrase(page, local)
        return
    without(page, "bigbro.t3_aloud")
    for opt in options(page):
        if opt["key"] == "bigbro.hey_bro":
            opt["card_help"] = "Say your wake phrase to ask without pressing a key."
            opt["help"] = ("Say your wake phrase to ask without pressing a key. Hiding Top Shelf pauses listening. "
                           "Audio stays on this computer and isn’t saved.")
    name_wake_phrase(page, local)


def store_path(value: str) -> Path:
    """Translate the contract's conventional HOME paths to this installation's XDG paths."""
    for prefix, base in (("~/.config/hyprbro/", env.hb_config()),
                         ("~/.local/state/hyprbro/", env.hb_state())):
        if value.startswith(prefix):
            return base / value.removeprefix(prefix)
    return expand_path(value)


def unset_template(page: dict, opt: dict):
    # A specialized setter may represent a different setting from the page's generic storage.
    return opt.get("unset", page["store"].get("unset") if not opt.get("set") else None)


def try_template(page: dict, opt: dict):
    return opt.get("try", page.get("try"))


def is_deck_cmd(template, command: str) -> bool:
    return valid_argv(template) and len(template) > 3 and template[:3] == ["bro", "deck", command]


def all_decks(template) -> bool:
    return valid_argv(template) and ("--all" in template or (template[:2] == ["bro", "lock"] and "--current" not in template))


def arcade_sound_group(page, opt):
    return (page["id"] == "arcade" and opt["key"] == "arcade.sound" and opt.get("type") == "toggle"
            and opt.get("set") == ["bro", "arcade", "set", "sound", "{value}"]
            and opt.get("unset") == ["bro", "arcade", "unset", "sound"])


def arcade_sound_state():
    """Read all three assignments from one file image. Missing differs from an explicit default."""
    from lingo import setting_catalog
    keys = ("sound", "survivors.sound", "cartridges.sound")
    rows = {key: {"current": {"kind": "layers", "sources": [
        ["assignments", "$HYPRBRO_CONFIG/arcade.conf", key]
    ]}} for key in keys}
    saved = setting_catalog._read_current_values({"keys": rows})
    return "".join({None: "-", "on": "1", "off": "0"}.get(saved.get(key), "?") for key in keys)


# Two editors can be projections of the same setting. Only the owner knows how
# to turn a selector back into a pool, a weighted toggle or a set of colors.
DRIP_SELECTORS = {
    "open_pool": "open", "weighted_open": "open",
    "close_pool": "close", "weighted_close": "close",
    "fire": "fire", "fire_colors": "fire",
}


def wallpaper_edit(page, opt):
    """The three galleries are views of one choice. The two mode rows are aliases too."""
    if page["id"] not in ("longboard", "wallpapers"):
        return None
    cmd, kind = {
        "wallpapers.mode": ("mode", "mode"),
        "noctalia.palette": ("colors", "colors"),
        "wallpaper.follow_deck": ("follow-deck", "follow"),
        "wallpaper.deck": ("set", "picture"),
        "wallpaper.collection": ("set", "picture"),
        "wallpaper.yours": ("set", "picture"),
        "wallpaper.add_folder": ("add", "folders"),
        "wallpaper.folders": ("remove", "folders"),
    }.get(opt["key"], (None, None))
    if opt.get("set") == ["bro", "wallpaper", cmd, "{value}"]:
        return kind
    return None


def window_group(page: dict, opt: dict) -> str | None:
    prefix = "_resolved.looks."
    if page["id"] != "windows" or not opt["key"].startswith(prefix):
        return None
    group = opt["key"][len(prefix):]
    command = ["bro", "window", "look", group]
    if opt.get("set") != [*command, "{value}"] or opt.get("unset") != [*command, "default"]:
        return None
    from longboard import looks
    return group if group in looks.PRESETS else None


def deck_target(page: dict, opt: dict) -> str | None:
    """Key actually edited by a matching pair of v1 save and reset commands."""
    if page.get("contract") != 1 or opt.get("type") not in SETTING_TYPES:
        return None
    save = opt.get("set", page["store"].get("set"))
    reset = unset_template(page, opt)
    if not valid_argv(save) or not valid_argv(reset) or "{json}" not in save:
        return None
    key = opt["key"]
    target = substitute(reset, key, None)
    if (len(target) < 4 or target[0] != "bro" or target[2] != "unset"
            or substitute([arg for arg in save if arg != "{json}"], key, None)
            != [*target[:2], "set", *target[3:]]):
        return None
    owner = target[1]
    if owner == "deck":
        return target[3]
    if target[-1] != key:
        return None
    if owner == "lock" and page["id"] == "bouncer":
        # Per-display edits come from the output map, which also checks readiness.
        if key != "outputs":
            return "bouncer." + key.replace("text.", "text_")
    if owner == page["id"] and owner in {"kickflip", "drip"}:
        return owner + "." + (DRIP_SELECTORS.get(key, key) if owner == "drip" else key)
    return None


def deck_picker(page: dict, opt: dict) -> bool:
    return (page["id"] == "longboard" and opt["key"] == "name"
            and opt.get("set") == ["bro", "deck", "ride", "{value}"])


def deck_sample(name: str) -> dict:
    """A static sample with the same inheritance and override rules as a ride."""
    from longboard import colors, deck, optin
    try:
        resolved, errors, _, omitted = deck.resolve_for_ride(name)
        if errors:
            return {}
        pictures = deck.wallpaper_set(resolved)
        window, palette = resolved["window"], resolved["palette"]
        filmed = Path(resolved["_resolved"]["dir"]) / "desktop.jpg"
        return {
            "desktop": str(filmed) if filmed.is_file() else "",
            "film": str(filmed.with_suffix(".mp4")) if filmed.with_suffix(".mp4").is_file() else "",
            "picture": pictures[0] if pictures and Path(pictures[0]).is_file() else "",
            "colors": [colors.strip_alpha(c) for c in palette["rainbow"]],
            "surface": colors.strip_alpha(palette["surface"]),
            "accent": colors.strip_alpha(palette["accent"]),
            "border": colors.strip_alpha(deck.effective_colors(resolved)["border"][0]),
            "width": window["border"], "radius": window["rounding"],
            "opacity": window["opacity_active"], "blur": window["blur"],
            "personal": bool(resolved["_resolved"]["overrides"]),
            "omitted": bool(omitted or resolved["_resolved"]["set_aside"]),
            "warning": optin.mark(optin.deck_classes(resolved)),
        }
    except (deck.DeckError, OSError, KeyError, TypeError, ValueError):
        # One broken personal Deck must not hide the remaining choices.
        return {}


def saved_deck() -> str | None:
    """A ride writes the resolved Deck and its current marker before running hooks."""
    from longboard import deck
    marker_file = env.hb_state() / "longboard" / "current"
    try:
        if not marker_file.exists() and not env.deck_file().exists():
            return ""  # A new profile has no previous Deck.
        name = field(json.loads(env.deck_file().read_text()), "name")[0]
        # LongBoard also supports older profiles with only the resolved file.
        marker = marker_file.read_text().strip() if marker_file.exists() else name
        if isinstance(name, str) and name and deck.canonical(marker) == deck.canonical(name):
            return deck.canonical(name)
    except (OSError, ValueError, deck.DeckError):
        pass
    return None


def ride_deck(template, value, expected) -> dict:
    from longboard import deck
    if not isinstance(value, str) or not any(d["name"] == value for d in deck.all_decks()):
        raise ValueError("Choose an available Deck.")
    before = saved_deck()
    if before is None or expected != before:
        return {"ok": False, "error": "The saved Deck changed or is unavailable. Check it before choosing again."}
    try:
        reply = apply(substitute(template, "name", value), "Deck")
    except (ValueError, OSError) as exc:
        after = saved_deck()
        if after == value:
            # Do not retry automatically. Some components may already have applied it.
            return {"ok": False, "saved": True, "partial": True,
                    "error": "Deck saved. Some changes may be missing. Retry to apply them."}
        if after == before:
            # "Not now" on a glitch Deck's question is an answer, not a mistake.
            declined = "ok, not riding " in getattr(exc, "said", "")
            return {"ok": False, "error": "" if declined else "Deck unchanged. " + str(exc)}
    else:
        if saved_deck() == value:
            return dict(reply, saved=True)
    return {"ok": False, "error": "Couldn’t verify the saved Deck. Reload settings before trying again."}


def window_null_history(page: dict, opt: dict, deck_name) -> dict | None:
    """Both nullable window color lists can explicitly follow the palette."""
    key = opt["key"]
    if (page["id"] == "windows" and opt["type"] == "text"
            and key in {"window.glow_colors", "window.border_colors"}
            and isinstance(deck_name, str) and deck_name and deck_target(page, opt) == key
            and substitute(opt.get("set", page["store"].get("set")), key, None)
            == ["bro", "deck", "set", key, "null"]):
        return {"deck": deck_name, "restore_null": key}
    return None


def drip_restore(key: str, payload: dict) -> list[str]:
    """Restore the stored selector through the same validated owner routes as a normal edit."""
    if set(payload) != {"selector"}:
        raise ValueError("Invalid saved effect.")
    selector = DRIP_SELECTORS[key]
    value = payload["selector"]
    if selector == "fire":
        editor = "fire_colors" if isinstance(value, list) else "fire"
    else:
        editor = selector + "_pool"
        # The legacy word random means stock shuffle on a normal set.
        if value == "random":
            value = "weighted"
    if not isinstance(value, (str, list)) or isinstance(value, list) and not all(isinstance(v, str) for v in value):
        raise ValueError("Invalid saved effect.")
    return ["bro", "drip", "set", editor, json.dumps(value, allow_nan=False)]


def can_render(page: dict, opt: dict) -> bool:
    key = opt["key"]
    return (page["id"] == "bouncer" and opt.get("type") in SETTING_TYPES and opt.get("try") is not False
            and key not in RENDER_FLAGS and re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", key) is not None)


def candidate_template(opt: dict):
    preview = opt.get("preview")
    argv = preview.get("argv") if isinstance(preview, dict) else None
    if (opt.get("type") in SETTING_TYPES and valid_argv(argv)
            and "{output}" in argv and any("{value}" in arg or "{json}" in arg for arg in argv)):
        return argv
    return None


def confirmation(opt: dict, command: str) -> str:
    if command not in {"set", "unset", "action"}:
        return ""
    explicit = opt.get("confirm")
    if isinstance(explicit, str) and explicit.strip():
        return explicit
    if opt.get("destructive") is True or opt.get("root") is True:
        return f"Confirm {opt.get('label') or opt['key']}?"
    return ""


def text_format(opt: dict) -> str:
    if opt.get("type") != "text":
        return ""
    if isinstance(opt.get("format"), str):
        return opt["format"]
    # Installed LongBoard contract-1 pages also carry these formats in their hints.
    placeholder = opt.get("placeholder", "")
    if placeholder == "#RRGGBBAA":
        return "color-alpha"
    if placeholder == "#RRGGBB":
        return "color"
    if placeholder == "#38d9de, #b669ff":
        return "color-list"
    if isinstance(opt.get("default"), dict):
        return "json-object"
    return ""


def validate_text(opt: dict, value):
    format_name = text_format(opt)
    if format_name == "json-object":
        if not isinstance(value, dict):
            raise ValueError("Enter a JSON object.")
        return
    if format_name == "color-list":
        limit = opt.get("max_items", 8 if opt["key"] == "palette.rainbow" else 10)
        minimum = opt.get("min_items", 1)
        alpha = opt.get("color_alpha", True)
        color_pattern = r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?" if alpha else r"#[0-9a-fA-F]{6}"
        if (not isinstance(value, list) or not minimum <= len(value) <= limit
                or not all(isinstance(color, str) and re.fullmatch(color_pattern, color) for color in value)):
            formats = "#RRGGBB or #RRGGBBAA" if alpha else "#RRGGBB"
            raise ValueError(f"Enter {minimum} to {limit} colors in {formats} format.")
        return
    if not isinstance(value, str):
        raise ValueError(f"{opt['key']} expects text")
    if isinstance(opt.get("max_bytes"), int) and len(value.encode()) > opt["max_bytes"]:
        raise ValueError(f"Enter up to {opt['max_bytes']} bytes.")
    if format_name in {"color", "color-alpha"} and not re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value):
        raise ValueError("Enter a color in #RRGGBB or #RRGGBBAA format.")
    pattern = opt.get("pattern")
    if pattern is None:
        pattern = {"dropin.limine.timeout": r"system|-1|[0-9]{1,3}",
                   "dropin.limine.resolution": r"auto|[1-9][0-9]{2,4}x[1-9][0-9]{2,4}",
                   "update.source": r"https://[^\s/]+[^\s]*"}.get(opt["key"])
    if isinstance(pattern, str) and not re.fullmatch(pattern, value):
        raise ValueError(opt.get("validation_message") or "Enter a value in the format shown.")


def plasma_presentation(opt: dict, snapshot) -> dict:
    """A matching number may be a deliberate override. Use the owner's sparse selection."""
    if not isinstance(snapshot, dict):
        return {}
    knobs, look, base = snapshot.get("_knobs"), snapshot.get("look"), snapshot.get("_base")
    if not isinstance(knobs, dict) or not isinstance(look, str) or not isinstance(base, dict):
        return {}
    key = opt["key"]
    own = look != "classic" if key == "look" else key in knobs
    result = {"source": "local" if own else "default", "changed_from_default": own, "inherited_default": not own}
    if key == "look":
        label = "Classic"
        result["undo_value"] = {"look": look, "knobs": knobs}
        if knobs:
            # Choosing a new look clears all four adjustments. Even Classic can have saved knobs.
            result["source"] = "local"
    elif type(base.get(key)) in (float, int):
        label = f"{base[key]:g}{opt.get('unit', '')} ({look.title()})"
    else:
        label = look.title()
    result["unset_label"] = ("Reset to " if own else "Using ") + label
    return result


def changed_value(opt: dict, value) -> bool:
    default = opt.get("default")
    return value is not None and default is not None and (type(value) is not type(default) or value != default)


def reset_from_facts(page: dict, opt: dict) -> bool:
    # Some pages contain both Deck edits and machine settings. Only the
    # latter have a dedicated setter and reset paired with the owner's read.
    return (page["store"].get("reset_from_facts") is True and "default" in opt
            and valid_argv(opt.get("set")) and valid_argv(opt.get("unset")))


def amount(value, unit: str) -> str:
    """The same words as `amount` in ui/Nav.js: 300 s is 5 min."""
    if unit.strip() != "s" or value < 60:
        return f"{value:.9g}{unit}"
    parts = ((int(value // 3600), "h"), (int(value % 3600 // 60), "min"), (round(value % 60), "s"))
    return " ".join(f"{n} {name}" for n, name in parts if n)


def default_label(opt: dict) -> str:
    if opt["key"] == "update.source":
        return "the release setting"
    default = opt["default"]
    if isinstance(default, bool):
        return "On" if default else "Off"
    if default == []:
        return "No exceptions"
    if opt.get("choices_from"):
        return "default"
    if default == 0 and opt.get("zero"):
        return opt["zero"]
    if opt.get("unit"):
        return amount(default, opt["unit"])
    return next((c["label"] for c in opt.get("choices", []) if c["value"] == default), str(default))


@cache
def canonical_commands():
    index = env.read_json(ROOT / "lingo/catalog/setting-index.json", {}) or {}
    return {
        row["full_key"]: products.command(f"bro set {area} {name} <value>")
        for area, group in index.get("areas", {}).items()
        for name, row in group.get("keys", {}).items()
        if row.get("full_key") and "set" in row.get("actions", {})
    }


def home_highlights():
    """Only promote controls announced by this build. A workbench has pending
    notes, while a release carries the same copy in its numbered notes."""
    if not (ROOT / "core/whats-new").is_dir():
        return []
    from whats_new import read_entry, release_text
    directory = ROOT / "core/whats-new/pending"
    # Pending entries keep their filenames. Released notes keep their headings.
    features = [
        ("meter-layout", "Top Shelf on one page", "topshelf", "meter_layout"),
        ("bruddy", "Meet Little Bro", "bruddy", "body"),
        ("mouse-sunset", "ADHD", "mouse", "effect"),
    ]
    try:
        pending = any(directory.glob("*.toml"))
        if not pending:
            version = (ROOT / "VERSION").read_text().split()
            headings = set(release_text(ROOT, version[0]).splitlines()) if version else set()
        result = []
        for slug, heading, page, key in features:
            if pending:
                path = directory / (slug + ".toml")
                if not path.is_file() or not (heading := read_entry(path).get("heading")):
                    continue
            elif heading not in headings:
                continue
            result.append({"heading": heading, "page": page, "key": key})
        return result
    except (OSError, ValueError):
        return []


class Catalog(Places):
    # Pages this PC has no hardware for. They are out of the lists, and a search says why.
    absent = {}

    def __init__(self):
        installed = env.data_home() / "hyprbro" / "customize"
        fallback = ROOT / "topshelf" / "plugin" / "assets" / "customize"
        built_ins = read_pages([fallback])
        pages = built_ins | {key: item for key, item in read_pages([installed]).items()
                             if isinstance(item[0].get("store"), dict)}
        if "topshelf" in built_ins:
            pages["topshelf"] = built_ins["topshelf"]
            # Search the same names the owner draws, even before the try-on helper starts.
            pieces = env.read_json(ROOT / "topshelf/tools/pieces.json", {}).get("pieces", {})
            pages["topshelf"][0]["bar_pieces"] = {key: {"title": part["title"], "looks": part.get("looks", {})}
                                                  for key, part in pieces.items() if key != "space" and not part.get("setting")}
        # IDs and provider titles stay stable. The active release supplies display names
        # even when an installed provider was registered under an earlier name.
        roles = env.read_json(ROOT / "core/product-names.json", {})
        routes = env.read_json(ROOT / "studio/share/navigation.json", {})
        self.pages = {}
        for page_id, (page, path) in pages.items():
            if not isinstance(page.get("store"), dict):
                continue
            route = routes.get(page_id, {})
            brand = roles.get(route.get("role"))
            nav = dict(route, title=brand) if brand else {}
            self.pages[page_id] = (dict(page, id=page_id, navigation=nav), path)
        self.absent = {page_id: self.pages.pop(page_id) for page_id, (page, _) in list(self.pages.items())
                       if page.get("needs_pc") and not has_battery()}
        self.deck = env.read_json(env.deck_file(), {})
        self.overrides = env.read_json(env.overrides_file(), {})
        self.recommendations = picks.merged()["picks"]

    def wallpaper(self) -> str | None:
        """The riding Deck's own picture."""
        directory = field(self.deck, "_resolved.dir")[0]
        picture = Path(directory) / "wallpaper.jpg" if isinstance(directory, str) else None
        return str(picture) if picture and picture.is_file() else None

    def names(self, page_id: str, window: str) -> tuple[str, str, str]:
        """What a page is called in one window: its name, its subtitle and the words that find it."""
        page, _ = self.get(page_id)
        nav = page.get("navigation") or {}
        title = nav.get("title") or page.get("title") or page_id
        subtitle = window == "toggles" and nav.get("toggles") or nav.get("subtitle", "")
        return title, subtitle, " ".join([page_id, title, subtitle, *nav.get("aliases", [])])

    def missing(self) -> list[dict]:
        """The pages this PC has nothing for, as a search shows them."""
        found = []
        for page_id, (page, _) in self.absent.items():
            nav = page["navigation"]
            found.append({"id": page_id, "title": nav.get("title") or page["title"], "subtitle": nav.get("subtitle", ""),
                          "words": " ".join(nav.get("aliases", [])), "why": page["needs_pc"]["battery"]})
        return found

    def local(self, page: dict):
        path = page["store"].get("local")
        return env.read_json(store_path(path), {}) if isinstance(path, str) else {}

    def value(self, page: dict, opt: dict, local, facts=None) -> tuple[object, str]:
        if page.get("contract") == 2 and "current" in page["store"]:
            from lingo import setting_catalog, setting_pages
            for source in setting_pages.sources(page, opt):
                row = {"current": {"kind": "layers", "sources": [source]}, "control_type": opt["type"]}
                observed = setting_catalog._read_current_values({"keys": {"value": row}}, deck=self.deck)
                if "value" in observed:
                    return observed["value"], "deck" if source[0] == "deck" else "local"
        key = opt.get("read_key") or opt["key"]
        if isinstance(opt.get("local"), str):
            # A choice kept in a file of its own, beside the page's.
            local = env.read_json(store_path(opt["local"]), {})
        flag = opt.get("state_flag")
        if isinstance(flag, dict) and isinstance(flag.get("file"), str):
            if (env.hb_state() / flag["file"]).is_file():
                return flag.get("value"), "local"
        value, present = field(facts, key)
        if present:
            return value, "now"
        value, present = field(local, key)
        if present:
            return value, "local"
        deck_key = page["store"].get("deck_key")
        deck = field(self.deck, deck_key)[0] if isinstance(deck_key, str) and deck_key else self.deck
        value, present = field(deck, key)
        return (value, "deck") if present else (opt.get("default"), "default")

    def deck_layers(self) -> tuple[dict, dict]:
        name = field(self.deck, "name")[0]
        all_layer = field(self.overrides, "all")[0]
        decks = field(self.overrides, "decks")[0]
        active_layer = decks.get(name) if isinstance(decks, dict) and isinstance(name, str) else None
        return all_layer, active_layer

    def deck_override_key(self, page: dict, opt: dict, template, command: str) -> str | None:
        key = opt["key"]
        if is_deck_cmd(template, command):
            return substitute(template, key, None)[3]
        if page["store"].get("local") or (opt.get("set") and page["id"] != "bouncer"):
            return None
        prefix = page["store"].get("deck_key")
        if isinstance(prefix, str) and prefix:
            return f"{prefix}.{key}"
        return key if "deck_key" in page["store"] and not opt.get("choices_from") else None

    def changed(self, page: dict, opt: dict, current, source: str) -> bool:
        if opt.get("type") not in SETTING_TYPES:
            return False
        if source == "local":
            # Boombox's local file is a derived snapshot containing defaults as well as edits.
            return page["id"] != "boombox" or changed_value(opt, current)
        setter = opt.get("set", page["store"].get("set"))
        key = self.deck_override_key(page, opt, setter, "set")
        if key is not None and any(field(layer, key)[1] for layer in self.deck_layers()):
            return True
        return source == "now" and changed_value(opt, current)

    def choice(self, page: dict, path: Path, opt: dict, choice: dict) -> dict:
        choice = choice.copy()
        key = opt["key"]
        chapter = PICK_CHAPTERS.get(page["id"], page["id"])
        default_pick = PICK_KEYS.get((page["id"], key), key if key.startswith(chapter + ".") else f"{chapter}.{key}")
        pick_key = opt.get("welcome_pick", default_pick)
        pick = self.recommendations.get(pick_key) if isinstance(pick_key, str) else None
        if pick is not None:
            value = choice.get("value")
            candidates = pick if isinstance(pick, list) else [pick]
            if any(type(value) is type(candidate) and value == candidate for candidate in candidates):
                choice["pick"] = True
        preview = choice.get("preview")
        if isinstance(preview, dict):
            preview = preview.copy()
            for field_name in ("idle", "tile", "image", "busy", "loop", "anim", "animation", "strip", "detail", "reel"):
                asset = preview.get(field_name)
                if isinstance(asset, str):
                    preview[field_name] = resolve_image(asset, path.parent, page["id"])
            # `own: NAME`: the riding Deck's NAME.jpg and NAME.mp4 when it brings them, else what is written here.
            own, folder = preview.pop("own", None), field(self.deck, "_resolved.dir")[0]
            if own and isinstance(folder, str) and all((Path(folder) / (own + end)).is_file() for end in (".jpg", ".mp4")):
                preview["image"], preview["loop"] = (str(Path(folder) / (own + end)) for end in (".jpg", ".mp4"))
            image = preview.get("image")
            if (image and page["id"] == "topshelf" and not preview.get("strip")
                    and Path(image).parent.name == "previews"
                    and key in {"values", "rack_split", "sparklines", "power_button"}):
                # These older Top Shelf options publish their strip as the still.
                preview["strip"] = image
            if preview.get("strip") and "strip_focus" not in preview and page["id"] == "topshelf":
                regions = {
                    "profile": {"cockpit": [570, 390], "hud": [175, 330], "island": [704, 460]},
                    "workspaces": [0, 260], "meter_style": [625, 395], "meter_colors": [625, 395],
                    "spark_style": [650, 355], "net_spark": [870, 180],
                    "battery_skin": [1010, 155], "battery_colors": [1010, 155], "weather": [75, 265],
                }
                region = regions.get(key)
                if isinstance(region, dict):
                    region = region.get(choice.get("value"))
                if region:
                    preview["strip_focus"] = region
            if image and not (preview.get("loop") or preview.get("anim") or preview.get("animation")):
                siblings = (Path(image).with_suffix(ext) for ext in (".webp", ".gif", ".webm", ".mp4"))
                # Owner-captured Welcome loops share a basename with their still.
                if Path(image).parent.name == "anim" or page["id"] in {"drip", "fluid", "zone"}:
                    preview["loop"] = next((str(loop) for loop in siblings if loop != Path(image) and loop.is_file()), None)
            choice["preview"] = preview
            if page["id"] == "bouncer" and image and not preview.get("idle"):
                # Older owner pages use illustrative tiles with playing media.
                # Their poster is the only frame certified to depict this choice.
                choice["can_render"] = False
        return choice

    def presented_value(self, page, opt, local, facts=None):
        value, source = self.value(page, opt, local, facts)
        result = {"current": value, "source": source,
                  "changed_from_default": self.changed(page, opt, value, source)}
        if kind := wallpaper_edit(page, opt):
            from longboard import library, wall_history
            config = library.load_cfg()
            active = self.deck.get("name")
            state = wall_history.snapshot(kind, active, self.overrides, config)
            result["undo_value"] = {"wallpaper": wall_history.token(state)}
            if kind == "follow":
                own = "follow_deck" in config
                # The provider reports the effective switch even before its
                # first edit. Undo must also put back both wallpaper layers.
                result.update(scope="machine", current="on" if state["follow"] else "off",
                              source="local" if own else "now", changed_from_default=own,
                              unset_label="Reset to each Deck's art" if own else "Each Deck brings its art")
            elif kind == "folders":
                result["scope"] = "machine"
            else:
                own = bool(state.get("local" if state["follow"] else "shared"))
                result.update(scope="deck" if state["follow"] else "all-decks",
                              source="local" if own else "deck", changed_from_default=own)
                if kind in ("mode", "colors"):
                    result["unset_label"] = ("Reset for this Deck" if state["follow"]
                                             else "Reset for every Deck")
        if page["id"] == "wallpapers" and opt["key"] == "live.wallpaper":
            own = value != "auto"
            result.update(source="local" if own else "default", changed_from_default=own,
                          unset_label="Reset to Auto" if own else "Using Auto")
        sources = page["store"].get("current", [])
        if page["store"].get("local_overrides") is True and opt.get("type") in SETTING_TYPES:
            # The file only contains edits. The owner's get command also
            # includes effective defaults, even on a brand-new profile.
            key = opt.get("read_key", opt["key"])
            saved, own = field(local, key)
            prefix = page["store"].get("deck_key")
            from_deck = bool(prefix) and field(self.deck, f"{prefix}.{key}")[1]
            origin = "deck" if from_deck else "default"
            label = "Deck default" if from_deck else "default"
            result.update(source="local" if own else origin, changed_from_default=own,
                          inherited_default=not own, unset_label=("Use " if own else "Using ") + label)
            if own:
                result["undo_value"] = saved
        machine = reset_from_facts(page, opt)
        if machine and source != "now":
            # The startup mirror is not evidence of a personal setting.
            result.update(source="pending", changed_from_default=False, inherited_default=True)
        elif machine or opt.get("local") or (page.get("contract") == 2 and len(sources) == 1 and sources[0][0] != "deck"
                         and "default" in opt and not opt.get("unset_label") and not opt.get("sources")):
            label = default_label(opt)
            own = source == "local"
            if machine:
                # A direct reset to a fixed value and an actual unset differ
                # when a person saved the same value as the default.
                own = facts.get("_overrides", {}).get(opt["key"], changed_value(opt, value))
                if own:
                    result["undo_value"] = value
            inherited = not own
            verb = "Using" if inherited else "Reset to"
            result.update(source="default" if inherited else "local", changed_from_default=own,
                          inherited_default=inherited, unset_label=f"{verb} {label}",
                          unset_description=f"{opt['label']}. {verb} the default, {label}")
        if opt.get("sources"):
            # The page reads its own file, but this one follows the Deck until somebody chooses.
            own = source == "local"
            result.update(changed_from_default=own, inherited_default=not own,
                          unset_label="Follow my Deck" if own else "Following my Deck",
                          unset_description=opt["label"] + (". Follow my Deck" if own else ". Following my Deck"))
        if arcade_sound_group(page, opt):
            # Reset is meaningful even when only one of the games has an override.
            state = arcade_sound_state()
            result.update(arcade_sound_state=state, changed_from_default=state != "---",
                          inherited_default=state == "---", unset_label="Using Arcade defaults" if state == "---"
                          else "Reset game sounds to Off, Survivors and Cartridges to On")
        if page["id"] == "notices" and opt["key"] == "notices.duration":
            from notices.model import BASE_SECONDS
            result["base_seconds"] = BASE_SECONDS
        if page["id"] == "updates" and opt["key"] == "update.result" and source == "now":
            # The updater already matched the cached check to its source.
            # Edge's timestamp is for the Stable comparison, not the local checkout.
            import update_job
            result.update(update_job.view(facts))
            checked = facts.get("checked_at")
            waiting = facts.get("available") is True and not facts.get("error")
            packages = facts.get("packages")
            result.update(checked_at=checked if type(checked) is int and 0 < checked < 253402300800 else None,
                          failed=bool(facts.get("error")), available=waiting,
                          package_count=len(packages) if waiting and isinstance(packages, list) else 0,
                          graphics=facts.get("graphics") or "" if waiting else "")
        if page["id"] in ("privacy", "updates", "report") and opt.get("type") in SETTING_TYPES:
            # Structure is not evidence. The injected values are returned by the
            # registered owner, including when a setting is temporarily unavailable.
            available = source == "now" and value is not None
            if not available:
                result.update(source="pending", current=None, changed_from_default=False)
            if opt["key"] == "report.include_name":
                available = available and field(facts, "settings.enabled")[0] == "on"
            result["can_set"] = available and valid_argv(opt.get("set"))
            result["can_unset"] = result["can_set"] and valid_argv(unset_template(page, opt))
            if page["id"] == "privacy":
                # Older shells expose an effective value only. Reset must
                # remove a personal override, never write a guessed default.
                own = field(facts, "overrides")[0]
                own = own.get(opt.get("shell_key", opt["key"])) if isinstance(own, dict) else None
                result["can_unset"] = result["can_unset"] and type(own) is bool
                if available and type(own) is bool:
                    result.update(source="local" if own else "default", changed_from_default=own,
                                  inherited_default=not own,
                                  unset_label=("Use desktop settings" if own else "Using desktop settings")
                                  if "shell_key" in opt else "Reset to Off" if own else "Off by default")
                    if own:
                        result["undo_value"] = value
            if available and opt["key"] == "update.source" and "_source_record" in facts:
                result["undo_value"] = facts["_source_record"]
                if result["inherited_default"]:
                    result["source"] = "managed"
        if page.get("contract") == 2 and opt.get("scope") == "all-decks" and "deck_key" in page["store"]:
            from lingo.setting_pages import full_key
            key = full_key(page, opt)
            all_layer, active_layer = self.deck_layers()
            shared, saved = field(all_layer, key)
            _, own = field(active_layer, key)
            result.update(source="local" if saved else "default", inherited_default=not saved,
                          changed_from_default=saved)
            if saved:
                # Undo changes the shared layer, even when a cursor override wins on this deck.
                result["undo_value"] = shared
            elif key.startswith("fit.font_"):
                result["unset_label"] = f"Using {value:g} pt" if key.endswith("_size") and isinstance(value, (int, float)) else "Using system font"
            else:
                result["unset_label"] = "No shared choice"
            if key.startswith("cursor.") and own:
                deck_name = self.deck.get("title") or self.deck.get("name") or "This deck"
                labels = {c["value"]: c["label"] for c in opt.get("choices", [])}
                current_label = labels.get(value, value)
                shared_label = labels.get(shared, shared)
                summary = f"{shared_label} is your shared pick." if saved else "No shared choice."
                result["current_deck_pick"] = f"{deck_name} uses {current_label}."
                result["notice"] = f"{summary} {deck_name} uses {current_label}."
                if saved:
                    result["after_save"] = f"Saved {shared_label} as the shared choice. {deck_name} uses {current_label}."
                if saved and key == "cursor.look":
                    words = deck_name.lower().replace("-", " ").replace("_", " ")
                    if words and all(c.isalnum() or c == " " for c in words):
                        result["follow_hint"] = f"To use your shared pick, run bro let {words} follow my cursor look"
        if group := window_group(page, opt):
            from longboard import looks
            # The displayed preset is derived. It can be absent for custom
            # settings and cannot recover individual edits or inheritance.
            shared, local_layer = self.deck_layers()
            previous = looks.saved(group, local_layer)
            fallback = "shared settings" if looks.saved(group, shared) else "Deck settings"
            result.update(source="local" if previous else "deck", scope="deck",
                          changed_from_default=bool(previous), inherited_default=not previous,
                          unset_label=f"Reset {group}" if previous else f"Using {fallback}",
                          unset_description=f"Use {fallback} for window {group} and its individual settings.",
                          undo_value={"group": group, "deck": self.deck.get("name"), "overrides": previous})
        if target := deck_target(page, opt):
            # A cache or a fresh read gives the effective value. Only a saved
            # entry in the layer we edit should be put back by Undo.
            shared = all_decks(unset_template(page, opt))
            all_layer, active_layer = self.deck_layers()
            saved, own = field(all_layer if shared else active_layer, target)
            if shared:
                label = "Clear shared choice" if own else "Following each Deck"
            else:
                fallback = "shared choice" if field(all_layer, target)[1] else "Deck default"
                label = ("Use " if own else "Using ") + fallback
            result.update(source="local" if own else "default", changed_from_default=own,
                          inherited_default=not own, unset_label=label,
                          scope="all-decks" if shared else "deck")
            if own:
                if saved is None and (history := window_null_history(page, opt, self.deck.get("name"))):
                    # Null itself is ambiguous in a client that falls back to the active choice.
                    result["undo_value"] = history
                elif page["id"] == "drip" and opt["key"] in DRIP_SELECTORS:
                    result["undo_value"] = {"selector": saved}
                elif opt.get("json_input") and isinstance(saved, dict):
                    result["undo_value"] = json.dumps(saved, ensure_ascii=False)
                elif target == "drip.per_app":
                    # A visible app rule can hide deletions or an explicit
                    # choice that currently matches its Deck.
                    result["undo_value"] = {"_restore": True, "overrides": saved}
                else:
                    result["undo_value"] = saved
        if page["id"] == "fluid" and opt["key"] != "enabled":
            snapshot = facts if isinstance(facts, dict) and "_knobs" in facts else local
            result.update(plasma_presentation(opt, snapshot))
        if page.get("id") == "boot" and isinstance(facts, dict):
            reset = facts.get("_reset", {}).get(opt["key"])
            if reset:
                # The dot marks a machine override. A deck choice can differ from the house pick.
                overridden = reset["overridden"]
                inherited = "deck" if reset["source"] == "Deck" else "default"
                result.update(source="local" if overridden else inherited,
                              changed_from_default=overridden, inherited_default=not overridden,
                              default_source=reset["default_source"],
                              reset_target=reset["target"], reset_origin=reset["origin"],
                              unset_label=reset["button"], unset_description=reset["description"])
        if isinstance(opt.get("notice_from"), str):
            notice = field(facts, opt["notice_from"])[0]
            result["notice"] = notice if isinstance(notice, str) else ""
        if isinstance(opt.get("facts_waiting_from"), str):
            result["facts_waiting"] = field(facts, opt["facts_waiting_from"])[0] is True
        if opt.get("inherited_choices_key") or opt.get("inherited_choices"):
            # what is in use while nothing is chosen: from the owner's command, or a list on the page
            inherited = opt.get("inherited_choices") or field(facts, opt["inherited_choices_key"])[0]
            result["inherits_choices"] = value is None and isinstance(inherited, list)
            if result["inherits_choices"]:
                result["current"] = inherited
        return result

    def render_option(self, page: dict, path: Path, opt: dict, local, facts=None) -> dict:
        output = opt.copy()
        presented = self.presented_value(page, opt, local, facts)
        output.update(presented)
        if page["id"] == "windows":
            from longboard import looks
            # A preset edits the same fields as its individual controls.
            group = window_group(page, opt) or next((g for g in looks.PRESETS
                    if opt["key"].removeprefix("window.") in looks.fields(g)), None)
            if group:
                output["window_group"] = group
        output["confirmation"] = {command: message for command in ("set", "unset", "action")
                                  if (message := confirmation(opt, command))}
        if (format_name := text_format(opt)):
            output["format"] = format_name
        setter = opt.get("set", page["store"].get("set"))
        if opt.get("type") not in TYPES:
            key = opt["key"]
            prefix = page["store"].get("deck_key") or page["id"]
            native = [arg.replace("{key}", key).replace("{json}", "<value>").replace("{value}", "<value>")
                      for arg in setter] if valid_argv(setter) else ["bro", "help", page["id"]]
            output["manual_command"] = (canonical_commands().get(f"{prefix}.{key}")
                                        or canonical_commands().get(key)
                                        or products.command(shlex.join(products.page_argv(native))))
        output["can_set"] = presented.get("can_set", opt.get("type") in SETTING_TYPES and valid_argv(setter))
        output["can_unset"] = presented.get("can_unset", output["can_set"] and valid_argv(unset_template(page, opt)))
        output["can_try"] = opt.get("type") in SETTING_TYPES and valid_argv(try_template(page, opt))
        output["can_render"] = can_render(page, opt)
        output["can_render_candidate"] = candidate_template(opt) is not None
        if kind := boombox_control(page, opt["key"]):
            output["sound_control"] = kind
            output["draft_audition"] = kind in ("custom", "volume") and valid_argv(opt.get("try"))
        if boombox_audition(page, opt) or (page["id"] == "boombox" and opt["key"] == "pack"):
            output["can_audition"] = True
        output["scope"] = output.get("scope") or ("all-decks" if all_decks(setter)
                                              else "machine" if opt.get("local") or page["store"].get("local") or page["store"].get("get") or opt.get("state_flag")
                                              else "deck")
        output["deck_bound"] = page["id"] in DECK_BOUND_PAGES
        if isinstance(opt.get("preview"), dict):
            output["preview"] = self.choice(page, path, opt, {"preview": opt["preview"]})["preview"]
        if opt.get("choices"):
            output["choices"] = [self.choice(page, path, opt, c) for c in opt["choices"] if isinstance(c, dict)]
        return output

    def facts(self, page):
        if "get" not in page["store"]:
            return {}, ""
        try:
            facts = query([arg.replace("{root}", str(ROOT)) for arg in page["store"]["get"]])
            if not isinstance(facts, dict):
                raise ValueError("The owner command must return a JSON object.")
            for opt in options(page):
                if reset_from_facts(page, opt):
                    key = opt["key"]
                    if not field(facts, opt.get("read_key") or key)[1]:
                        raise ValueError(f"Could not read {opt['label']}.")
                    if opt["unset"][1:3] == ["send", "unset"] or page["id"] == "updates":
                        saved = facts.get("_overrides")
                        if not isinstance(saved, dict) or not isinstance(saved.get(key), bool):
                            raise ValueError(f"Could not read the saved choice for {opt['label']}.")
                if opt.get("map_target") == "output" and not isinstance(facts.get(opt.get("read_key", opt["key"])), dict):
                    raise ValueError("The lock screen did not return its per-display settings.")
            return facts, ""
        except (ValueError, OSError) as exc:
            return {}, str(exc)

    def state(self, page, facts):
        """What is true now on a page of actions, in its owner's words, or None when the owner can't say.

        The owner answers with `page`: `title`, `detail`, `warn`, the sign's `lamps`, actions to `hide` or to switch `off`
        with a reason, and `until`, the time when it will have a new answer."""
        plan = page.get("action_page") or page.get("own_page")
        if not isinstance(plan, dict):
            return None
        if valid_argv(plan.get("state")):
            try:
                facts = query([arg.replace("{root}", str(ROOT)) for arg in plan["state"]])
            except (ValueError, OSError):
                return None
        said = facts.get("page") if isinstance(facts, dict) else None
        if not isinstance(said, dict) or not isinstance(said.get("title"), str) or not said["title"].strip():
            return None
        if "own_page" in page:
            return said
        keys = {opt["key"] for opt in options(page)}
        lamps, off, until = said.get("lamps"), said.get("off"), said.get("until")
        return {"title": said["title"][:120], "detail": said["detail"][:240] if isinstance(said.get("detail"), str) else "",
                "warn": said.get("warn") is True,
                "lamps": [min(1, max(0, x)) for x in lamps[:4]] if isinstance(lamps, list) and all(type(x) in (int, float) for x in lamps) else [],
                "hide": [key for key in said.get("hide") or [] if key in keys],
                "off": {key: why for key, why in off.items() if key in keys and isinstance(why, str)} if isinstance(off, dict) else {},
                "until": until if type(until) is int and until > 0 else 0}

    def lend(self, page, sections, structure=False):
        """Put the borrowed settings among the page's own."""
        for section in page["borrow"]:
            if section["page"] not in self.pages:
                continue
            owner, path = self.pages[section["page"]]
            local, facts = self.local(owner), {} if structure else self.facts(owner)[0]
            options_ = [dict(self.render_option(owner, path, opt, local, facts), key=f"{owner['id']}.{opt['key']}", owner=owner["id"],
                             lender={"id": owner["id"], "title": owner.get("title"), "navigation": owner.get("navigation")})
                        for key in section["keys"] for opt in options(owner) if opt["key"] == key]
            # After the section with the pick they belong to, after the one it names, or at the end.
            pick, after = section.get("for", {}).get("key"), section.get("after")
            at = next((n for n, s in enumerate(sections) if s["title"] == after or any(o["key"] == pick for o in s["options"])),
                      len(sections) - 1)
            sections.insert(at + 1, {k: v for k, v in section.items() if k not in ("page", "keys", "after")} | {"options": options_})
        return sections

    def view(self, page: dict, window: str) -> dict | None:
        """A page as one window shows it: only the settings that live there. None when none of them do."""
        kept, home = set(), page.get("window", "studio")
        for opt in options(page):
            if opt.get("owner") and home == window or self.place(page["id"], opt["key"]) == (window, page["id"], opt["key"]):
                kept.add(opt["key"])
        if not kept:
            return None
        own = {opt["key"] for opt in options(page)}

        def here(ref):
            if isinstance(ref, list):
                return [one for one in ref if here(one)]
            owner, _, key = ref.partition(".")
            return ref in kept if ref in own else owner in self.pages and self.place(owner, key) == (window, owner, key)

        sections = [dict(section, options=[opt for opt in section["options"] if opt["key"] in kept]) for section in page["sections"]]
        shown = dict(page, window=window, sections=[section for section in sections if section["options"]])
        for name in ("main_controls", "pinned"):
            if name in page:
                shown[name] = [key for key in page[name] if key in kept]
        if plan := page.get("action_page"):
            shown["action_page"] = dict(plan, cards=[key for key in plan["cards"] if key in kept])
            if not shown["action_page"]["cards"]:
                del shown["action_page"]
        if layout := page.get("one_page"):
            groups = [dict(g, controls=[here(ref) if isinstance(ref, list) else ref for ref in g["controls"] if here(ref)])
                      for g in layout["groups"]]
            shown["one_page"] = dict(layout, groups=[g for g in groups if g["controls"]])
        nav = page.get("navigation") or {}
        if window == "toggles" and "toggles" in nav:
            shown["navigation"] = dict(nav, subtitle=nav["toggles"])
        return shown

    def less_motion(self) -> bool:
        motion = os.environ.get("HYPRBRO_MOTION")
        if motion not in ("full", "less"):
            motion = field(env.read_json(env.wstate() / "state.json"), "motion")[0]
        if motion not in ("full", "less"):
            motion = field(env.read_json(Path("/var/lib/bros-install/welcome-preferences.json")), "motion")[0]
        return motion == "less" or field(self.deck, "_resolved.less_motion")[0] is True

    def model(self, structure=False, window=None) -> dict:
        pages = []
        for page, path in self.pages.values():
            local = self.local(page)
            facts, fact_error = ({}, "") if structure else self.facts(page)
            sections = []
            for section in page["sections"]:
                if not isinstance(section, dict) or not isinstance(section.get("options"), list):
                    continue
                opts = [self.render_option(page, path, opt, local, facts)
                        for opt in section.get("options") or []
                        if isinstance(opt, dict) and isinstance(opt.get("key"), str)
                        and not (page.get("contract") == 2 and str(opt.get("control", "")).startswith("none: "))]
                if opts:
                    sections.append(dict(section, options=opts))
            if page.get("borrow"):
                sections = self.lend(page, sections, structure)
            if sections:
                rendered = dict(page, sections=sections, fact_error=fact_error, reads="get" in page["store"] or valid_argv((page.get("action_page") or page.get("own_page") or {}).get("state")) or any(
                    "get" in self.pages[owner][0]["store"] for _, owner, _ in borrowed(page) if owner in self.pages))
                if page["id"] == "bigbro":
                    scope_bigbro(rendered, local)
                if page["id"] == "bruddy":
                    scope_bruddy(rendered)
                scope_battery(rendered)
                if page["id"] == "report" and not shutil.which("gh"):
                    # The maintainer inbox reads through the GitHub CLI. A PC without it has no inbox to show.
                    for key in ("list", "show"):
                        without(rendered, key)
                if page["id"] == "privacy":
                    # Installed shells expose different sets of network choices.
                    rendered["main_controls"] = [o["key"] for o in options(rendered) if o["type"] == "choice"]
                pages.append(rendered)
        pages.sort(key=lambda p: (p.get("order") if isinstance(p.get("order"), (int, float)) else 50, p["id"]))
        font = field(self.deck, "fit.font_ui")[0]
        font = font if isinstance(font, str) and font else "Inter 11"
        family, separator, size = font.rpartition(" ")
        if separator and size.isdigit():
            font = family
        riding = {key: self.deck.get(key) for key in ("name", "title", "blurb")}
        riding["wallpaper"] = self.wallpaper()
        # The Deck poster is stock art. The map starts with the first panel
        # of the resolved set, which also accounts for a personal wallpaper.
        panels = field(self.deck, "wallpapers.active")[0]
        panel = panels[0] if isinstance(panels, list) and panels else self.deck.get("wallpaper")
        if isinstance(panel, str) and Path(panel).is_absolute() and Path(panel).is_file():
            riding["desktop"] = panel
        # Search in one window finds what the other one has, and opens it there.
        # A page with an editor of its own opens there from both.
        shown = {"pages": pages}
        if window:
            shown = {"pages": [], "elsewhere": []}
            for at in (window, "toggles" if window == "studio" else "studio"):
                for page in pages:
                    if seen := self.view(page, at):
                        shown["pages" if at == window and not page.get("own_editor") else "elsewhere"].append(seen)
        return {**shown, "absent": self.missing(), "palette": env.palette(), "font": font, "riding_deck": riding,
                "home_highlights": home_highlights(),
                "less_motion": self.less_motion()}

    def choices(self, page: dict, path: Path, opt: dict) -> dict:
        local = self.local(page)
        facts = None
        if reset_from_facts(page, opt) or page["id"] in ("privacy", "report"):
            facts, error = self.facts(page)
            if error:
                raise ValueError(error)
        provider = opt.get("choices_from")
        if not isinstance(provider, dict):
            state = self.presented_value(page, opt, local, facts)
            return {"choices": [self.choice(page, path, opt, c) for c in opt.get("choices", [])],
                    "current": state["current"], "source": state["source"],
                    "changed_from_default": state["changed_from_default"]}
        current, source = self.value(page, opt, local, facts)
        argv = provider.get("argv")
        wallpaper_gallery = page["id"] == "wallpapers" and valid_argv(argv) and argv[:3] == ["bro", "wallpaper", "list"]
        if wallpaper_gallery and "--thumbs" not in argv:
            argv = [*argv, "--thumbs"]
        items = query(argv, timeout=20)
        if isinstance(items, dict):
            items = items.get("items", items.get("decks"))
        if not isinstance(items, list):
            raise ValueError("The owner command did not return a list of choices")
        choices = []
        for item in items:
            if not isinstance(item, dict) or item.get("error"):
                continue
            value = item.get(provider.get("value", "value"))
            if value is None:
                continue
            label = item.get(provider.get("label", "label"))
            choice = {"value": value, "label": str(value if label is None else label)}
            help_text = item.get(provider.get("help", "help"))
            if help_text is not None:
                choice["help"] = str(help_text)
            directory = expand_path(item["path"]).parent if isinstance(item.get("path"), str) else path.parent
            image = item.get(provider.get("image_field"))
            if wallpaper_gallery:
                image = item.get("thumb") or item.get("path")
            if isinstance(image, str) and image:
                choice["preview"] = {"image": str(directory / expand_path(image))}
            elif isinstance(provider.get("image"), str):
                choice["preview"] = {"image": provider["image"].replace("{dir}", str(directory))}
            if deck_picker(page, opt):
                sample = deck_sample(value)
                choice["sample"] = sample
                choice["personal_deck"] = item.get("origin") == "user"
                # Use the same picture in search, the Showroom and the editor.
                choice["preview"] = {"image": sample.get("picture") or None, "loop": sample.get("film") or None}
            if wallpaper_gallery:
                choice |= {k: item[k] for k in ("group", "kind", "mode", "files", "thumbs", "sizes", "folder") if k in item}
                choice.setdefault("files", [item.get("file")])
                if item.get("group") == "yours" and item.get("kind") == "picture":
                    choice["folder"] = item.get("blurb")
            # A folder is shown by the pictures in it.
            if provider.get("pictures"):
                choice |= {"files": item.get(provider["pictures"]) or [], "count": item.get("count")}
            # A font is shown in itself.
            if isinstance(item.get("family"), str):
                choice["family"] = item["family"]
            if item.get(provider.get("badge")) is True:
                choice["pick"] = True
            if item.get(provider.get("opt_in")):
                choice["opt_in"] = True
            if source not in ("local", "now") and item.get(provider.get("current")) is True:
                current, source = value, "now"
            choices.append(self.choice(page, path, opt, choice))
        if deck_picker(page, opt):
            current = saved_deck()
            if current is None:
                raise ValueError("Couldn’t verify the saved Deck. Reload settings.")
            source = "now" if current else "default"
            for choice in choices:
                if choice.get("personal_deck") and choice["value"] == current:
                    from longboard import deck, owndecks
                    try:
                        name, _, raw = owndecks._own(current)
                        after = owndecks._after(raw, name)
                        if after != name:
                            choice["delete_fallback"] = next((c["label"] for c in choices if c["value"] == after), "")
                    except (deck.DeckError, OSError):
                        pass  # A Deck that just moved must not hide the others.
                    break
        if (facts is not None or deck_target(page, opt) or wallpaper_edit(page, opt)
                or (page.get("contract") == 2 and opt.get("scope") == "all-decks")):
            state = self.presented_value(page, opt, local, facts)
            return {"choices": choices, "current": current, "source": state["source"],
                    "changed_from_default": state["changed_from_default"]}
        return {"choices": choices, "current": current, "source": source,
                "changed_from_default": self.changed(page, opt, current, source)}

    def shown_defaults(self, page: dict, window: str) -> dict:
        """Put back what one window shows of a page: its own settings there, and the ones it borrows."""
        here = {opt["key"] for opt in options(page) if self.place(page["id"], opt["key"]) == (window, page["id"], opt["key"])}
        jobs = [(page, None if len(here) == sum(1 for _ in options(page)) else here)]
        if page.get("window") == window:
            for owner in dict.fromkeys(name for _, name, _ in borrowed(page) if name in self.pages):
                jobs.append((self.pages[owner][0], {key for _, name, key in borrowed(page) if name == owner}))
        results = [self.defaults(*job) for job in jobs]
        failures = [f for result in results for f in result.get("failures", [])]
        changed = [key for result in results for key in result.get("changed", [])]
        return {"changed": changed} | ({"ok": False, "error": failures[0]["error"], "failures": failures} if failures else {})

    def defaults(self, page: dict, only: set | None = None) -> dict:
        if valid_argv(page.get("reset")) and (only is None or page["id"] == "boot"):
            return apply(page["reset"], "machine defaults", save_wait(page))
        local = self.local(page)
        failures, changed, cleared = [], [], set()
        facts, error = self.facts(page)
        if error and (page["store"].get("reset_from_facts") or page["id"] == "privacy"):
            raise ValueError(error)
        # Where a wallpaper choice is stored depends on "follow the Deck", so that one goes back last.
        for opt in sorted(options(page), key=lambda o: o["key"] == "wallpaper.follow_deck"):
            template = unset_template(page, opt)
            if (opt.get("type") not in SETTING_TYPES or not valid_argv(template)
                    or confirmation(opt, "unset") or only is not None and opt["key"] not in only):
                continue
            key = opt["key"]
            exists = field(local, key)[1]
            if page["id"] == "privacy":
                exists = facts.get("overrides", {}).get(opt.get("shell_key", key)) is True
            if opt.get("local"):
                exists = self.value(page, opt, local)[1] == "local"
            if wallpaper_edit(page, opt) or (page["id"] == "wallpapers" and key == "live.wallpaper"):
                exists = self.presented_value(page, opt, local)["changed_from_default"]
            if reset_from_facts(page, opt):
                exists = self.presented_value(page, opt, local, facts)["changed_from_default"]
            if page.get("contract") == 2 and page["store"].get("current"):
                # Explicit file-backed settings may use a format other than JSON.
                exists = self.value(page, opt, local)[1] == "local"
            target = deck_target(page, opt)
            if target:
                layer = 0 if all_decks(template) else 1
                exists = (layer, target) not in cleared and field(self.deck_layers()[layer], target)[1]
            elif page.get("contract") == 2 and opt.get("scope") == "all-decks":
                from lingo.setting_pages import full_key
                exists = field(self.deck_layers()[0], full_key(page, opt))[1]
            elif is_deck_cmd(template, "unset") or (page["id"] == "bouncer" and template[:2] == ["bro", "lock"]):
                all_layer, active_layer = self.deck_layers()
                deck_key = self.deck_override_key(page, opt, template, "unset")
                exists = exists or (deck_key is not None and field(all_layer if all_decks(template) else active_layer,
                                                                 deck_key)[1])
            elif not exists and "get" in page["store"] and not page["store"].get("local_overrides"):
                # Only the owner's report says what was changed here, like the settings of each pointer effect.
                if error:
                    failures.append({"key": key, "error": error})
                    continue
                state = self.presented_value(page, opt, local, facts)
                exists = state["source"] == "now" and state["changed_from_default"]
            if exists:
                try:
                    if page["id"] in ("privacy", "updates"):
                        save_preference(self, page, opt, "unset", None)
                    else:
                        apply(substitute(template, key, None), key)
                    changed.append(key)
                    if target:
                        cleared.add((layer, target))
                except ValueError as exc:
                    failures.append({"key": key, "error": str(exc)})
        if failures:
            return {"ok": False, "error": failures[0]["error"], "failures": failures, "changed": changed}
        return {"changed": changed}


def cache_path(kind: str, extension: str, *fingerprint) -> Path:
    directory = env.cache_home() / "hyprbro" / "studio" / kind
    ok, why = env.sane()
    if not ok:
        raise ValueError(f"Cannot write preview cache: {why}")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    signature = hashlib.sha256(json.dumps(fingerprint).encode()).hexdigest()[:24]
    return directory / f"{signature}.{extension}"


def fingerprint(path: Path):
    try:
        stat = path.stat()
        return [str(path), stat.st_mtime_ns, stat.st_size]
    except OSError:
        return None


def save_preview(source: Path, destination: Path):
    source.replace(destination)
    # Keep only a small number of previously rendered settings combinations.
    entries = [(signature[1], entry) for entry in destination.parent.glob(f"*{destination.suffix}")
               if (signature := fingerprint(entry)) is not None]
    limit = 1024 if destination.parent.name == "sound" else 32
    for _, old in sorted(entries)[:-limit]:
        if old != destination:
            old.unlink(missing_ok=True)


def check_frame(path: Path):
    if not path.is_file() or path.is_symlink() or not 45 <= path.stat().st_size <= 4 * 1024 * 1024:
        raise ValueError("The renderer did not produce a complete preview PNG")
    with path.open("rb") as image:
        header = image.read(24)
        image.seek(-12, 2)
        end = image.read()
    if (header[:16] != bytes.fromhex("89504e470d0a1a0a0000000d49484452")
            or end != bytes.fromhex("0000000049454e44ae426082")
            or not all(0 < int.from_bytes(header[i:i + 4]) <= 1920 for i in (16, 20))):
        raise ValueError("The renderer returned an invalid or truncated preview PNG")


def render_candidate(page: dict, path: Path, opt: dict, value) -> dict:
    template = candidate_template(opt)
    if not template:
        raise ValueError("This option has no candidate renderer")
    kind = opt.get("type")
    if kind in {"number", "slider"}:
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not opt.get("min", 0) <= value <= opt.get("max", 100)):
            raise ValueError("Candidate value is outside the numeric range")
    elif kind in {"multi", "pool", "order"} and value is not None and not isinstance(value, list):
        raise ValueError("Candidate must be a list")
    elif kind == "map" and not isinstance(value, dict):
        raise ValueError("Candidate must be an object")
    elif kind == "toggle" and not isinstance(value, bool):
        raise ValueError("Candidate must be a boolean")

    argv = substitute([arg.replace("{root}", str(ROOT)) for arg in template], opt["key"], value)
    executable = (os.environ.get("STUDIO_BRO") or env.bro()) if argv[0] == "bro" else shutil.which(argv[0])
    inputs = []
    if page["id"] == "fluid":
        # Lookbook applies the candidate on top of the same four files as the daemon.
        folder = env.config_home() / "cursor-fluid"
        inputs = [fingerprint(folder / name) for name in ("config", "config.look", "config.effect", "config.level")]
        inputs.append(fingerprint(env.hb_lib() / "fluid" / "lookbook"))
    # The installed owner page and argv can stay identical across a release/current switch.
    snapshot = cache_path("candidate", "png", str(ROOT.resolve()), page["id"], opt["key"], argv, fingerprint(path),
                          fingerprint(Path(executable)) if executable else None, fingerprint(env.deck_file()), *inputs)
    if not snapshot.is_file():
        with tempfile.TemporaryDirectory(prefix="render-", dir=snapshot.parent) as temporary:
            shot = Path(temporary) / "candidate.png"
            timeout = opt["preview"].get("timeout", 1)
            if type(timeout) not in (float, int) or not 1 <= timeout <= 3:
                timeout = 1
            apply([str(shot) if arg == "{output}" else arg for arg in argv], "candidate preview",
                  timeout=timeout, cancel_with_parent=True)
            check_frame(shot)
            save_preview(shot, snapshot)
    return {"image": str(snapshot)}


LOCK_STATES = ("idle", "playing", "alerts", "password", "wrong")


def render_lock(page: dict, opt: dict, value, state="idle") -> dict:
    key = opt["key"]
    if not can_render(page, opt):
        raise ValueError(f"{key} is unavailable for offscreen rendering")
    if value is None:
        raise ValueError("Choose a lock setting to preview")

    binary = env.hb_lib() / "bouncer" / "bouncer"
    if not binary.is_file():
        binary = ROOT / "bouncer" / "build" / "bouncer"
    snapshot = cache_path("lock-state", "png", state, key, value, fingerprint(binary), fingerprint(env.deck_file()),
                          fingerprint(env.hb_config() / "bouncer.toml"))
    if not snapshot.is_file():
        with tempfile.TemporaryDirectory(prefix="render-", dir=snapshot.parent) as temporary:
            shot = Path(temporary) / "preview.png"
            argv = ["bro", "lock", "preview", "--shot", str(shot), "--size", "960x540"]
            argv.extend(["--preview-state", state])
            # Match the subject of the owner thumbnail even if a different scene is active.
            if key == "prism_shape":
                argv.extend(["--background", "prism"])
            elif key.startswith("nightmarket_"):
                argv.extend(["--background", "nightmarket"])
            elif key in {"background_blur", "background_dim"}:
                argv.extend(["--background", "wallpaper"])
            argv.extend(substitute(["--{key}", "{value}"], key, value))
            apply(argv, "lock preview", timeout=20, cancel_with_parent=True)
            check_frame(shot)
            save_preview(shot, snapshot)
    return {"image": str(snapshot)}


@cache
def boombox_settings():
    directory = str(ROOT / "boombox")
    if directory not in sys.path:
        sys.path.insert(0, directory)
    try:
        import settings
    except ImportError:
        return None
    return settings


def boombox_control(page: dict, key: str):
    if page["id"] != "boombox" or (owner := boombox_settings()) is None:
        return None
    if key in owner.EVENTS:
        return "event"
    if key in owner.CUSTOM_KEYS:
        return "custom"
    return key if key in ("volume", "enabled", "import-directory") else None


def pet_sound(owner, key: str) -> bool:
    # Stable releases can carry Studio before the optional companion sound bank.
    bank = getattr(owner, "bruddy_foley", None)
    return bank is not None and key in bank.DEFAULTS


def boombox_audition(page: dict, opt: dict, value=None):
    if page["id"] != "boombox":
        return None
    settings = boombox_settings()
    if settings is None:
        return None
    key = opt["key"]
    if pet_sound(settings, key):
        chosen = value if value is not None else settings.load()[key]
        return [key, chosen]
    if key == "pack":
        return ["pack", value] if isinstance(value, str) and settings.NAME.fullmatch(value) else None
    if key in ("enabled", "import-directory"):
        return [key]
    if key == "volume":
        return ["volume-tick"]
    if key in settings.CUSTOM_KEYS:
        return ["sound-" + key[7:], "custom"]
    if key in settings.EVENTS:
        return [key]
    if key in settings.CHIME_KEYS:
        return [settings.CHIME_KEYS[key]] if value is None else [key, value]
    if key in settings.SOUND_KEYS:
        return [key.removeprefix("sound-")] if value is None else [key, value]
    return None


def draw_waveform(bars, width, height, destination):
    center = height / 2
    path = " ".join(f"M{(i + .5) * width / len(bars):.2f},{center - peak:.2f}v{peak * 2:.2f}"
                    for i, peak in enumerate(bars))
    with tempfile.TemporaryDirectory(prefix="waveform-", dir=destination.parent) as temporary:
        image = Path(temporary) / "preview.svg"
        image.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                         f'viewBox="0 0 {width} {height}"><path stroke="#73d6db" d="{path}"/></svg>')
        save_preview(image, destination)


def own_sound(settings, value, event, playable) -> dict:
    """The outline of a person's own file, and the part of it that plays."""
    if not value:
        return {"silent_reason": "No sound of your own yet."}
    path, start = settings.own_sound.split(value)
    # One outline for a file, whichever part of it plays.
    drawn = cache_path("own-sound", "json", event, fingerprint(path) or fingerprint(settings.kept_sound(event, value)), str(path))
    try:
        sample = json.loads(drawn.read_text())
    except (OSError, ValueError):
        try:
            sample = settings.look_at_sound(value, event)
        except (OSError, ValueError) as error:
            return {"silent_reason": str(error)[:1].upper() + str(error)[1:] + "."}
        written = drawn.with_suffix(f".{os.getpid()}")
        written.write_text(json.dumps(sample))
        save_preview(written, drawn)
    image = drawn.with_suffix(".svg")
    if not image.is_file():
        width, height, outline = 288, 76, sample["outline"]
        steps = settings.own_sound.STEPS
        count = min(width, len(outline))
        bars = [max(.4, 34 * max(map(steps.index, outline[at * len(outline) // count:(at + 1) * len(outline) // count])) / 63)
                for at in range(count)]
        draw_waveform(bars, width, height, image)
    sample = settings.own_sound.picked(sample, start)
    return {**sample, "image": str(image), "duration_ms": round(sample["length"] * 1000), "playable": playable}


def waveform(page: dict, opt: dict, value=None) -> dict:
    args = boombox_audition(page, opt, value)
    if not args:
        raise ValueError("This option has no sound cue")
    settings = boombox_settings()
    data = settings.load()
    key = opt["key"]
    if key == "pack" and value == "off":
        return {"silent_reason": "Desktop sounds are off."}
    playable = data["volume"] > 0
    if not playable and key in ("pack", *settings.SOUND_KEYS, *settings.CHIME_KEYS):
        return {"silent_reason": "Boombox volume is zero."}
    if key == "volume" and valid_argv(opt.get("try")):
        playable = value != 0
    if key == "volume" and value == 0:
        return {"silent_reason": "Boombox volume is zero."}
    if pet_sound(settings, key) and args[1] in ("off", False):
        return {"silent_reason": f"This {settings.bruddy_foley.DESKTOP_PET} sound is off."}
    # Explicit auditions use Boombox's preview source even when automatic cues are off.
    if key in settings.EVENTS and not playable:
        return {"silent_reason": "Boombox volume is zero."}
    if key == "enabled":
        if value is False or data["pack"] == "off":
            return {"silent_reason": "Desktop sounds are off."}
        if not playable:
            return {"silent_reason": "Boombox volume is zero."}
        cue = settings.pack_medley(data["pack"])
    elif key == "import-directory":
        if not value:
            return {"silent_reason": "Choose a sound pack folder to preview a cue."}
        try:
            cue = settings.preview_choice(data, key, value)
            if cue is None:
                return {"silent_reason": "This folder has no event WAV to preview."}
        except (ValueError, OSError, wave.Error, EOFError):
            return {"silent_reason": "Choose a folder with a valid pack.toml and event WAV."}
        playable = False
    elif key in settings.CUSTOM_KEYS:
        return own_sound(settings, data["custom"].get(key[7:]) if value is None else value, key[7:], playable)
    else:
        cue = settings.preview_choice(data, *args)
    if cue is None:
        key = opt["key"]
        if value == "pack" and (key in settings.CHIME_KEYS or key in settings.SOUND_KEYS):
            event = settings.CHIME_KEYS.get(key, key.removeprefix("sound-"))
            return {"silent_reason": f"The current pack has no {event} sound."}
        if key in settings.EVENTS or key == "volume":
            event = args[0]
            if settings.source_name(data, event) == "custom":
                return {"silent_reason": f"Your own sound for {event} is missing."}
            return {"silent_reason": f"No cue is available for {event}."}
        raise ValueError("The current pack has no cue for this event")
    destination = cache_path("sound-volume" if key == "volume" else "sound", "svg", fingerprint(cue))
    width, height = 288, 76
    try:
        with wave.open(str(cue), "rb") as audio:
            count = audio.getnframes()
            duration = round(count * 1000 / audio.getframerate())
            channels = audio.getnchannels()
            size = audio.getsampwidth()
            if duration > 30_000 or count * channels * size > 16_000_000:
                raise ValueError("This cue is too large to plot")
            sample = {"image": str(destination), "duration_ms": duration, "playable": playable}
            if key == "import-directory":
                sample["cue_name"] = cue.name
            if destination.is_file():
                return sample
            scale = 1 << (size * 8 - 1)
            bars = []
            frames_per_bar = max(1, (count + width - 1) // width)
            for start in range(0, count, frames_per_bar):
                chunk = audio.readframes(min(count - start, frames_per_bar))
                if size == 1:
                    peak = max((abs(sample - 128) for sample in chunk), default=0)
                elif size in (2, 4) and sys.byteorder == "little":
                    samples = memoryview(chunk).cast("h" if size == 2 else "i")
                    peak = max(-min(samples), max(samples))
                else:
                    peak = max((abs(int.from_bytes(chunk[i:i + size], "little", signed=True))
                                for i in range(0, len(chunk), size)), default=0)
                bars.append((height / 2 - 4) * peak / scale)
            if key == "volume" and max(bars, default=0) > 0:
                reference = max(bars)
                bars = [34 * peak / reference for peak in bars]
            bars = [max(.4, peak) for peak in bars]
    except (wave.Error, EOFError) as exc:
        raise ValueError("The cue is not a supported PCM WAV") from exc
    draw_waveform(bars, width, height, destination)
    return sample


def preview_status(page: dict) -> bool:
    status = (page.get("after_try") or {}).get("status")
    return valid_argv(status) and query(status, timeout=3) is True


def save_wait(page: dict) -> int:
    return PASSWORD_WAIT if page["id"] in PASSWORD_PAGES else 120


def apply(argv, label: str, timeout: int = 120, *, cancel_with_parent: bool = False) -> dict:
    ok, why = env.sane()
    if not ok:
        raise ValueError(f"Cannot apply {label}: {why}")
    result = run(argv, timeout, cancel_with_parent=cancel_with_parent)
    if not result.ok:
        refused = ValueError(result.line())
        refused.said = result.out
        raise refused
    return {"output": result.line()} if result.out.strip() else {}


def value_from_json(raw: str):
    def bad_constant(value):
        raise ValueError(f"{value} is not a JSON value")
    return json.loads(raw, parse_constant=bad_constant)


def save_preference(catalog, page, opt, command, raw):
    """Use only the declared owner operation and verify the selected field."""
    key = opt["key"]
    value = value_from_json(raw) if command == "set" else None
    restore = page["id"] == "updates" and key == "update.source" and isinstance(value, dict)
    if command == "set":
        if opt["type"] == "choice" and not any(item.get("value") == value for item in opt["choices"]):
            # The Signal switch supplies a subcommand. Never pass arbitrary text here.
            raise ValueError("Choose a listed value.")
        if opt["type"] == "text" and not restore:
            if value == "":
                command = "unset"
            else:
                validate_text(opt, value)
    template = unset_template(page, opt) if command == "unset" else opt.get("set")
    if not valid_argv(template):
        raise ValueError(f"{page['id']}.{key} does not support {command}")
    if restore:
        if (set(value) - {"source", "source_override", "source_managed_by"}
                or not isinstance(value.get("source"), str) or value.get("source_override", False) is not False
                or template != ["bro", "update", "source", "--preference", "{value}"]):
            raise ValueError("Invalid prior update source.")
        argv = ["bro", "update", "source", "--restore", json.dumps(value, allow_nan=False)]
    else:
        argv = substitute(template, key, value)
    read_key = opt.get("read_key", key)
    if page["id"] == "privacy":
        before, error = catalog.facts(page)
        if error or field(before, read_key)[0] is None:
            raise ValueError(error or "Could not read the saved choice. Reopen Privacy before changing it.")
        can_reset = type(before.get("overrides", {}).get(opt.get("shell_key", key))) is bool
        if command == "unset" and not can_reset:
            raise ValueError("The current desktop cannot reset this choice. Review it in Settings.")
    result = apply(argv, key)
    after, error = catalog.facts(page)
    observed, present = field(after, read_key)
    if page["id"] == "privacy" and can_reset:
        own = after.get("overrides", {}).get(opt.get("shell_key", key))
        matched = own is False if command == "unset" else own is True and observed == value
    elif restore:
        matched = after.get("_source_record") == value
    elif command == "unset":
        matched = after.get("_overrides", {}).get(key) is False
    else:
        matched = observed == value and (page["id"] != "updates" or after.get("_overrides", {}).get(key) is True)
    if error or not present or observed is None or not matched:
        raise ValueError(f"Could not verify {opt['label']}. Reopen {page['title']} to check its value.")
    return result


def save_arcade_sound(args, opt, expected):
    """The owner checks the expected state under the same lock as the edit."""
    value = value_from_json(args.value) if args.command == "set" else None
    if isinstance(value, dict):
        if (expected is not None or set(value) != {"expected", "restore_sound"}
                or any(not isinstance(v, str) or not re.fullmatch(r"[01-]{3}", v) for v in value.values())):
            raise ValueError("Invalid Arcade sound history.")
        return apply(["bro", "arcade", "--restore-sound", value["expected"], value["restore_sound"]], opt["key"])
    if args.command == "set" and not isinstance(value, bool):
        raise ValueError("Choose On or Off for game sounds.")
    if expected is None:
        expected = arcade_sound_state()
    if not re.fullmatch(r"[01-]{3}", expected):
        raise ValueError("Studio couldn't read the saved game sounds.")
    argv = substitute(opt[args.command], opt["key"], value)
    result = apply([*argv, "--expect-sound", expected], opt["key"])
    after = "---" if args.command == "unset" else "111" if value else "000"
    result["sound_undo"] = {"expected": after, "restore_sound": expected}
    return result


def edit_deck(args):
    """Act on the exact personal Deck the editor displayed, never a fuzzy match."""
    from longboard import deck, owndecks
    if not any(row["name"] == args.deck and row["origin"] == "user" for row in deck.all_decks()):
        raise ValueError("Choose one of your own Decks.")
    if args.deck == "current" or saved_deck() != args.expected_deck:
        raise ValueError("The saved Deck changed. Reload your Decks.")
    if args.command == "deck-delete":
        if not args.confirmed:
            raise ValueError("Confirm before deleting a Deck.")
        argv = ["bro", "deck", "delete", args.deck, "--yes"]
    else:
        try:
            new = owndecks.new_id(args.name)
        except deck.DeckError as exc:
            raise ValueError(str(exc)) from None
        argv = ["bro", "deck", "rename", args.deck, new]
    result = apply(argv, "Deck")
    return dict(result, saved=True, riding=saved_deck())


def dispatch(args) -> dict:
    command = args.command
    if command in ("deck-delete", "deck-rename"):
        return edit_deck(args)
    if command == "release-history":
        from whats_new import history
        return {"releases": history(ROOT)}
    if command == "update-install":
        import update_job
        return update_job.start(args.offer, args.confirmed)
    catalog = Catalog()
    if command == "model":
        return catalog.model(args.structure, args.window)
    if command == "place":
        window, *at = catalog.place(args.page, args.key)
        return {"window": window, "page": at[0], "key": at[1]}
    if command == "apps":
        clients = query([os.environ.get("HYPRBRO_HYPRCTL", "hyprctl"), "-j", "clients"]) if env.live_allowed() else []
        apps = sorted({c.get("class") or c.get("initialClass") for c in clients if isinstance(c, dict)} - {None, ""})
        return {"apps": apps}
    page, path = catalog.get(args.page)
    if command == "facts":
        facts, error = catalog.facts(page)
        local = catalog.local(page)
        values = {}
        for opt in options(page):
            # Shelf reports only the settings with runtime data. Its layout
            # and custom meters can also change in the local file or Deck.
            if ((page["id"] == "topshelf" and opt.get("type") in SETTING_TYPES)
                    or field(facts, opt.get("read_key") or opt["key"])[1]
                    or opt.get("inherited_choices_key") in facts):
                values[opt["key"]] = catalog.presented_value(page, opt, local, facts)
        for owner in {name for _, name, _ in borrowed(page) if name in catalog.pages}:
            lender = catalog.get(owner)[0]
            lent, _ = catalog.facts(lender)
            for _, name, key in borrowed(page):
                if name == owner:
                    values[f"{owner}.{key}"] = catalog.presented_value(lender, catalog.get(owner, key)[2], catalog.local(lender), lent)
        # A page that names a key gets the one this desktop really has.
        named = facts.get("key") if page.get("key") else None
        return {"values": values, "fact_error": error, "state": catalog.state(page, facts),
                **({"key": named} if isinstance(named, str) else {})}
    if command in {"live", "live-close"}:
        template = page.get("live_preview")
        if not valid_argv(template) or not re.fullmatch(r"studio-[0-9-]{1,48}", args.session):
            raise ValueError("Invalid live preview session")
        argv = [arg.replace("{root}", str(ROOT)) for arg in template] + [args.session]
        if command == "live-close":
            argv.append("--close")
        else:
            if args.key:
                catalog.get(args.page, args.key)
            argv.extend([args.key, json.dumps(value_from_json(args.value), allow_nan=False)])
            if args.replay:
                argv.append("--replay")
        reply = run(argv, 12, cancel_with_parent=True)
        if not reply.ok:
            raise ValueError(reply.line())
        result = json.loads(reply.out)
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError(result.get("error", "Preview unavailable") if isinstance(result, dict) else "Invalid frame reply")
        if command == "live-close":
            return {}
        frames = result.get("frames", [])
        if not isinstance(frames, list) or len(frames) > 120:
            raise ValueError("Invalid replay")
        for file in [result.get("image"), *frames]:
            if not isinstance(file, str) or not Path(file).is_absolute() or not Path(file).is_file():
                raise ValueError("The preview provider returned a missing frame")
        return {"image": result["image"], "frames": frames}
    if command == "defaults":
        return catalog.shown_defaults(page, args.window) if args.window else catalog.defaults(page)
    if command == "preview-status":
        return {"preview_active": preview_status(page)}
    if command == "import":
        template = page.get("drop")
        if not valid_argv(template) or "{paths}" not in template:
            raise ValueError(f"{args.page} does not accept files")
        paths = [str(expand_path(path).absolute()) for path in args.paths]
        return apply(substitute(template, "", None, paths=paths), args.page)

    page, path, opt = catalog.get(args.page, args.key)
    args.key = opt["key"]  # a borrowed setting goes to its owner under its own name
    if opt.get("type") == "readonly":
        raise ValueError(f"{args.page}.{args.key} is read-only")
    if command == "choices":
        result = catalog.choices(page, path, opt)
        if args.waveforms and page["id"] == "boombox":
            for choice in result["choices"]:
                if choice["value"] != "off" and boombox_audition(page, opt, choice["value"]):
                    try:
                        sample = waveform(page, opt, choice["value"])
                        if "silent_reason" in sample:
                            choice.update(sample)
                        else:
                            choice["waveform"] = sample
                    except (ValueError, OSError, EOFError):
                        pass  # Keep the pack's owner artwork if its cue cannot be read.
        return result
    if command == "candidate":
        return render_candidate(page, path, opt, value_from_json(args.value))
    if command == "render":
        return render_lock(page, opt, value_from_json(args.value), args.state)
    if command in ("sound", "audition"):
        value = value_from_json(args.value)
        control = opt["key"]
        if value is not None:
            if control == "volume":
                if type(value) is not int or not 0 <= value <= 100:
                    raise ValueError("Volume must be a percentage from 0 to 100.")
            elif opt.get("type") == "toggle":
                if type(value) is not bool:
                    raise ValueError("An event switch takes true or false.")
            elif not isinstance(value, str):
                raise ValueError("An audition choice must be text")
        if command == "sound":
            return waveform(page, opt, value)

        def audition(argv):
            # A trial owns its player and any children, never the automatic cue service.
            return apply(argv, control, timeout=15, cancel_with_parent=True)

        kind = boombox_control(page, control)
        if kind:
            owner = boombox_settings()
            sample = waveform(page, opt, value)
            draft = kind in ("volume", "custom") and valid_argv(opt.get("try")) and value is not None
            if not sample.get("playable") or (kind == "volume" and not draft and value != owner.load()["volume"]):
                raise ValueError(sample.get("silent_reason") or "Keep this value to audition it.")
            if draft:
                return audition(substitute(opt["try"], control, value))
            if kind == "enabled":
                return audition(["bro", "boombox", "preview", "pack", owner.load()["pack"]])
            if kind == "custom":
                return audition(["bro", "boombox", "preview", "sound-" + control[7:], "custom"])
        if page["id"] == "boombox" and control == "pack" and value == "off":
            raise ValueError("Desktop sounds are off.")
        cue_args = boombox_audition(page, opt, value)
        if not cue_args:
            raise ValueError("This option has no sound cue")
        if page["id"] == "boombox" and pet_sound(boombox_settings(), control):
            choice = str(cue_args[1]).lower()
            return audition(["bro", "boombox", "preview", control, choice])
        template = try_template(page, opt)
        if value is not None and valid_argv(template) and opt.get("type") == "choice":
            return audition(substitute(template, opt["key"], value))
        return audition(["bro", "boombox", "try", *cue_args])
    if confirmation(opt, command) and not getattr(args, "confirmed", False):
        raise ValueError(confirmation(opt, command))
    sound_state = getattr(args, "expected_sound", None)
    if command in ("set", "unset") and arcade_sound_group(page, opt):
        return save_arcade_sound(args, opt, sound_state)
    if sound_state is not None:
        raise ValueError("Only Game sounds changes all three sound settings.")
    if (command in ("set", "unset") and page["id"] in ("privacy", "updates", "report")
            and opt.get("type") in SETTING_TYPES):
        return save_preference(catalog, page, opt, command, args.value if command == "set" else None)
    expected = getattr(args, "expected_deck", None)
    if expected is not None:
        if command == "set" and deck_picker(page, opt):
            return ride_deck(opt["set"], value_from_json(args.value), expected)
        if not expected or expected != saved_deck():
            raise ValueError("The Deck changed, so Studio read it again. Choose again.")
    if command == "action":
        template = opt.get("argv") if opt.get("type") == "action" else None
        value = None
        if template == ["bro", "update", "undo", "--confirm"]:
            import update_job
            return update_job.start_undo()
    elif command == "unset":
        template = unset_template(page, opt) if opt.get("type") in SETTING_TYPES else None
        value = None
    else:
        value = value_from_json(args.value)
        if command in ("keep", "revert"):
            template = (page.get("after_try") or {}).get(command)
        elif command == "try":
            template = try_template(page, opt)
            if any(c.get("value") == value and c.get("try") is False for c in opt.get("choices") or []):
                template = None
        elif opt.get("type") in SETTING_TYPES:
            template = opt.get("set", page["store"].get("set"))
            if wallpaper_edit(page, opt) and isinstance(value, dict):
                if (set(value) != {"wallpaper"} or not isinstance(value["wallpaper"], str)
                        or not re.fullmatch(r"[0-9a-f]{64}", value["wallpaper"])):
                    raise ValueError("Invalid saved wallpaper choice.")
                token = wallpaper_edit(page, opt) + "." + value["wallpaper"]
                return apply(["bro", "wallpaper", "undo", "--previous", token], opt["key"])
            if (page["id"] == "drip" and opt["key"] in DRIP_SELECTORS and isinstance(value, dict)
                    and deck_target(page, opt) == "drip." + DRIP_SELECTORS[opt["key"]]):
                return apply(drip_restore(opt["key"], value), opt["key"])
            if page["id"] == "fluid" and opt["key"] == "look" and isinstance(value, dict):
                if (set(value) != {"look", "knobs"} or not isinstance(value["knobs"], dict)
                        or not any(c["value"] == value["look"] for c in opt.get("choices", []))):
                    raise ValueError("Invalid saved plasma look.")
                return apply(["bro", "plasma", "set", "look", value["look"], "--knobs",
                              json.dumps(value["knobs"], allow_nan=False)], opt["key"])
            if opt["type"] == "text":
                if command == "set" and isinstance(value, dict) and page["id"] == "windows":
                    history = window_null_history(page, opt, catalog.deck.get("name"))
                    if history and value == history:
                        # The owner validates the null against the Deck schema. No text bypass.
                        return apply(["bro", "deck", "set", opt["key"], "null", "--deck", history["deck"]], opt["key"])
                if value == "" and opt.get("empty_is_value") is not True and not opt.get("min_items"):
                    template = unset_template(page, opt)
                else:
                    validate_text(opt, value)
        else:
            template = None
    if not valid_argv(template):
        raise ValueError(f"{args.page}.{args.key} does not support {command}")
    return apply(substitute(template, args.key, value), args.key, timeout=300 if command == "try" else save_wait(page),
                 cancel_with_parent=command == "try")


def main() -> int:
    parser = Parser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("deck-delete", "deck-rename"):
        edit = commands.add_parser(action)
        edit.add_argument("deck")
        edit.add_argument("--expected-deck", required=True)
        if action == "deck-delete":
            edit.add_argument("--confirmed", action="store_true")
        else:
            edit.add_argument("name")
    commands.add_parser("release-history")
    install = commands.add_parser("update-install")
    install.add_argument("offer")
    install.add_argument("--confirmed", action="store_true")
    for command in ("model", "facts", "apps", "choices", "set", "unset", "try", "keep", "revert", "action",
                    "defaults", "import", "preview-status", "place", "render", "candidate", "sound", "audition", "live", "live-close"):
        sub = commands.add_parser(command)
        if command == "model":
            sub.add_argument("--structure", action="store_true")
        if command in ("model", "defaults"):
            sub.add_argument("--window", choices=("studio", "toggles"))
        if command not in ("model", "apps"):
            sub.add_argument("page")
        if command == "place":
            sub.add_argument("key", nargs="?", default="")
        if command in ("live", "live-close"):
            sub.add_argument("session")
        if command == "live":
            sub.add_argument("key")
            sub.add_argument("value")
            sub.add_argument("--replay", action="store_true")
        if command in ("choices", "set", "unset", "try", "keep", "revert", "action", "render", "candidate", "sound", "audition"):
            sub.add_argument("key")
        if command in ("set", "try", "render", "candidate"):
            sub.add_argument("value")
        if command in ("keep", "revert", "sound", "audition"):
            sub.add_argument("value", nargs="?", default="null")
        if command in ("set", "unset", "action"):
            sub.add_argument("--confirmed", action="store_true")
        if command in ("set", "unset"):
            sub.add_argument("--expected-sound")
        if command in ("set", "unset", "try"):
            sub.add_argument("--expected-deck")
        if command == "render":
            sub.add_argument("state", choices=LOCK_STATES, default="idle", nargs="?")
        if command == "choices":
            sub.add_argument("--waveforms", action="store_true")
        if command == "import":
            sub.add_argument("paths", nargs="+")
    try:
        result = {"ok": True, **dispatch(parser.parse_args())}
    except (ValueError, OSError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, separators=(",", ":"), allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
