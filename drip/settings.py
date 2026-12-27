"""Resolve Drip's LongBoard settings and expose them to the command and Customize."""
import fcntl
import json
import math
import os
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "longboard/lib"))
from longboard import env, deck, optin

STOCK_SHUFFLE = {
    "open": ("stardust", "liquid", "portal"),
    "close": ("burn", "scatter"),
}
GLITCH = {"open": "glitch", "close": "glitch-out"}
# The Lingo usage compiler reads this table as a Python literal.
EFFECTS = {
    "open": ("stardust", "liquid", "portal", "glitch", "spiral", "smoke", "daybreak", "silk", "pour", "weave"),
    "close": ("burn", "scatter", "glitch-out", "shatter", "slime", "unravel", "eclipse", "sleeve", "nightcap"),
}
OPEN_ALIASES = {"pebbles": "spiral", "ink": "smoke"}
CLOSE_ALIASES = {"glitchout": "glitch-out", "glitch_out": "glitch-out", "silk": "sleeve"}
FIRE_STYLES = ("inferno", "spirit", "hellfire", "palette", "rainbow")
DEFAULT_FIRE_COLORS = ("#2affaa", "#a039ff")
UNRAVEL_STYLES = ("freestyle", "plain")
ECLIPSE_STYLES = ("changing", "steady")
SILK_STYLES = ("showtime", "sleight")
POUR_STYLES = ("freestyle", "neat")
SHATTER_FORCE = {"calm": 0.0, "punchy": 0.5, "violent": 1.0}
DEFAULTS = {
    "open": "stardust", "close": "burn", "fire": "inferno", "per_app": {}, "combo": 1, "shatter_force": 0.5, "unravel": "freestyle", "eclipse": "changing", "silk": "showtime", "pour": "freestyle",
    "random_open": "stardust:3 liquid:2 portal:2 glitch:1",
    "random_close": "burn:3 scatter:2 glitch-out:1",
    "neighbor_delay": 1.2, "max_fps": 0, "blur_xray": 1,
    "sound_volume": 0.7, "sound_file": "", "open_duration": 0.0, "close_duration": 0.0,
    "exclude_class": r"^(steam_app_.*|steam_proton|gamescope|.*\.exe|hypr-search)$", "exclude_title": "",
    "min_size": 100, "max_concurrent": 4, "blur": True, "refraction": True,
    "keep_popin": False, "open_fullscreen": False,
    "glitch_opt_in": False, "scanlines": True, "sound": False, "quality": 1.0, "enabled": True,
}
# Emit these only when the deck actually supplied a valid value. Older setups
# may already configure them in Lua. sound_file has its own legacy fallback.
OPTIONAL_PLUGIN_KEYS = {"sound_volume", "open_duration", "close_duration", "exclude_class",
                        "exclude_title", "min_size", "max_concurrent", "blur", "refraction",
                        "keep_popin", "open_fullscreen"}
BOOLEANS = {"glitch_opt_in", "scanlines", "sound", "enabled", "blur", "refraction", "keep_popin", "open_fullscreen"}
RANGES = {"combo": (1, 3, int), "shatter_force": (0, 1, float), "max_fps": (0, 500, int), "blur_xray": (0, 2, int),
          "quality": (0.25, 1, float), "neighbor_delay": (0, 3, float),
          "sound_volume": (0, 2, float), "open_duration": (0, 10, float), "close_duration": (0, 10, float),
          "min_size": (0, 100000, int), "max_concurrent": (1, 32, int)}


def selection(direction, value):
    if isinstance(value, str) and value in ("random", "shuffle", "none", "off"):
        return "none" if value == "off" else value
    members = value.split("|") if isinstance(value, str) else value
    if not isinstance(members, list):
        raise ValueError(f"{direction} expects an effect or a list of effects")
    if direction == "open":
        members = [OPEN_ALIASES.get(x, x) if isinstance(x, str) else x for x in members]
    else:
        members = [CLOSE_ALIASES.get(x, x) if isinstance(x, str) else x for x in members]
    if any(x not in EFFECTS[direction] for x in members):
        raise ValueError(f"{direction} expects {', '.join(EFFECTS[direction])}, shuffle or none")
    return "|".join(dict.fromkeys(members)) or "none"


def without_theme_glitch(direction, value, personal, fallback, theme_glitch):
    try:
        value = selection(direction, value)
        if theme_glitch or (personal is not None and selection(direction, personal) == value):
            return value
    except ValueError:
        return fallback
    members = value.split("|")
    if GLITCH[direction] in members:
        members.remove(GLITCH[direction])
    return "|".join(members) or fallback


def normalize(key, value):
    if key in EFFECTS:
        return selection(key, value)
    if key in BOOLEANS:
        if type(value) is bool:
            return value
        raise ValueError(f"{key} expects true or false")
    if key == "unravel":
        if value in UNRAVEL_STYLES:
            return value
        raise ValueError("unravel expects freestyle or plain")
    if key == "eclipse":
        if value in ECLIPSE_STYLES:
            return value
        raise ValueError("eclipse expects changing or steady")
    if key == "silk":
        if value in SILK_STYLES:
            return value
        raise ValueError("silk expects showtime or sleight")
    if key == "pour":
        if value in POUR_STYLES:
            return value
        raise ValueError("pour expects freestyle or neat")
    if key == "shatter_force" and isinstance(value, str) and value in SHATTER_FORCE:
        return SHATTER_FORCE[value]
    if key in RANGES:
        low, high, kind = RANGES[key]
        if type(value) not in (int, float) or not low <= value <= high or (kind is int and value != int(value)):
            if key == "shatter_force":
                raise ValueError("shatter_force expects calm, punchy, violent or a number from 0 to 1")
            raise ValueError(f"{key} expects a {'whole ' if kind is int else ''}number from {low} to {high}")
        return kind(value)
    if key in {"exclude_class", "exclude_title", "sound_file"}:
        if not isinstance(value, str) or any(c in value for c in ("\0", "\n", "\r")):
            raise ValueError(f"{key} expects single-line text")
        if value and key == "sound_file" and not (value.startswith("~/") or Path(value).is_absolute()):
            raise ValueError("sound_file expects an absolute path, ~/path or an empty string")
        if value and key in {"exclude_class", "exclude_title"}:
            native_check(value, "--regex")
        return value
    if key == "fire":
        if value == "custom":
            return list(DEFAULT_FIRE_COLORS)
        if value in FIRE_STYLES:
            return value
        return fire_colors(value)
    if key.startswith("random_") and isinstance(value, str):
        return value
    if key == "per_app" and isinstance(value, dict):
        return value
    raise ValueError(f"invalid {key} value")


def fire_colors(value):
    if (isinstance(value, list) and 2 <= len(value) <= 4
            and all(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in value)):
        return [color.lower() for color in value]
    raise ValueError("Choose a fire style or enter two to four #RRGGBB colors from core to edge.")


def check_sound_file(value):
    # pw-play uses libsndfile. Open the header with that decoder, without starting audio.
    import ctypes

    path = Path(value).expanduser()
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ValueError(f"sound_file is not a readable file: {path}")

    class SoundInfo(ctypes.Structure):
        _fields_ = [("frames", ctypes.c_int64), ("samplerate", ctypes.c_int), ("channels", ctypes.c_int),
                    ("format", ctypes.c_int), ("sections", ctypes.c_int), ("seekable", ctypes.c_int)]

    library = ctypes.CDLL("libsndfile.so.1")
    library.sf_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(SoundInfo)]
    library.sf_open.restype = ctypes.c_void_p
    library.sf_close.argtypes = [ctypes.c_void_p]
    info = SoundInfo()
    handle = library.sf_open(os.fsencode(path), 0x10, ctypes.byref(info))  # SFM_READ
    if not handle:
        raise ValueError(f"sound_file is not a supported audio file: {path}")
    library.sf_close(handle)
    if info.frames <= 0:
        raise ValueError(f"sound_file has no audio frames: {path}")


def editable_rule(rule):
    if isinstance(rule, dict):
        fields = rule.copy()
        # Existing decks can use durations the native parser clamps at playback.
        for key in ("duration", "open_duration", "close_duration"):
            seconds = fields.get(key)
            if type(seconds) in (int, float) and seconds > 0:
                fields[key] = min(10, max(0.15, seconds))
        return fields
    if rule in ("none", "off"):
        return {"open": "none", "close": "none"}
    if isinstance(rule, str):
        rule = OPEN_ALIASES.get(rule, rule)
    return {direction: rule for direction, effects in EFFECTS.items() if rule in effects}


def rules_text(rules):
    entries = []
    for matcher, rule in rules.items():
        if isinstance(rule, dict):
            # The native parser applies tokens in order. A directional duration wins
            # over the shared duration regardless of JSON key order.
            fields = sorted(rule, key=lambda k: k in ("open_duration", "close_duration"))
            rule = " ".join(f"{k}={rule[k]}" for k in fields)
        entries.append(f"{matcher} => {rule}")
    return " ; ".join(entries)


def native_check(source, *args):
    installed = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "hyprbro/drip/check-rules"
    checker = installed if installed.is_file() else Path(__file__).resolve().parent / "build/check-rules"
    import subprocess
    result = subprocess.run([checker, *args], input=source, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "invalid app matcher")


def checked_rules(value):
    if not isinstance(value, dict):
        raise ValueError("per_app expects a JSON object keyed by class or title matcher")
    rules = {}
    for matcher, rule in value.items():
        if (not matcher.strip() or matcher != matcher.strip() or matcher.startswith("#")
                or any(mark in matcher for mark in (";", "=>", "\n", "\r", "\0"))):
            raise ValueError(f"invalid app matcher {matcher!r}")
        if isinstance(rule, str):
            rule = editable_rule(rule)
        if not isinstance(rule, dict) or not rule:
            raise ValueError(f"{matcher} needs an opening, closing or duration field")
        fields = {}
        for key, setting in rule.items():
            if key in EFFECTS:
                fields[key] = selection(key, setting)
            elif key in ("duration", "open_duration", "close_duration"):
                if type(setting) not in (int, float) or not (setting == 0 or 0.15 <= setting <= 10):
                    raise ValueError(f"{matcher} {key} expects 0 (default) or 0.15–10 seconds")
                fields[key] = setting
            else:
                raise ValueError(f"unknown field {key!r} for {matcher}")
        rules[matcher] = fields
    if rules:
        native_check(rules_text(rules))
    return rules


def app_overrides(value):
    """Keep the deck's untouched rules inherited. Null removes an inherited field or rule."""
    # Undo supplies just the old overrides. Re-diffing the visible map would
    # drop explicit choices equal to the Deck and expand short rules. A bool
    # cannot be a valid rule, so an app called _restore still works normally.
    if isinstance(value, dict) and value.get("_restore") is True:
        saved = value.get("overrides")
        if set(value) != {"_restore", "overrides"} or not isinstance(saved, dict):
            raise ValueError("Invalid saved app rules.")
        # Validate every matcher and field, including deletion markers. Use
        # neutral test values for deletions only during the normal owner check.
        check = {}
        for matcher, rule in saved.items():
            if isinstance(rule, dict):
                check[matcher] = {key: v if v is not None else "none" if key in EFFECTS else 0
                                  for key, v in rule.items()}
            else:
                check[matcher] = "none" if rule is None else rule
        checked_rules(check)
        return saved
    rules = checked_rules(value)
    name = deck.load_json(env.deck_file())["name"]
    layers = deck.read_overrides()
    active = layers["decks"].get(name, {}).get("drip", {})
    prior = active.pop("per_app", {}) or {}
    base = deck.resolve(name, overrides=layers).get("drip", {}).get("per_app", {})
    current = resolved()["per_app"]
    result = {key: None for key in base if key not in rules and key in current}
    # Unrelated edits to the visible rules retain any overrides hidden by this renderer.
    result.update({key: rule for key, rule in prior.items() if key not in current and key not in rules})
    for key, fields in rules.items():
        visible = editable_rule(current.get(key))
        if fields == visible:
            # Keep untouched overrides verbatim, including shorthand and pool arrays.
            if key in prior:
                result[key] = prior[key]
            continue
        inherited = editable_rule(base.get(key))
        if isinstance(base.get(key), str) and fields != inherited:
            result[key] = fields  # An object replaces a legacy bare effect.
        else:
            change = {k: None for k in inherited if k not in fields}
            previous = editable_rule(prior.get(key))
            for field, setting in fields.items():
                inherited_value = inherited.get(field)
                if field in EFFECTS and isinstance(inherited_value, list):
                    inherited_value = selection(field, inherited_value)
                if field in previous and setting == visible.get(field):
                    change[field] = previous[field]
                elif setting != inherited_value or field in previous:
                    change[field] = setting
            if change:
                result[key] = change
    return result


def canonical_weights(direction, value):
    if direction != "open" or not isinstance(value, str):
        return value
    return re.sub(r"(^|[ ,;\t])([^ ,;\t:]+)(?=[: ,;\t]|$)",
                  lambda match: match[1] + OPEN_ALIASES.get(match[2].lower(), match[2]), value)


def checked_weights(direction, value):
    if not isinstance(value, str):
        raise ValueError(f"{direction} weights expect effect:weight pairs")
    value = canonical_weights(direction, value)
    tokens = re.split(r"[ ,;\t]+", value.strip())
    positive = False
    for token in tokens:
        name, sep, weight = token.lower().partition(":")
        if direction == "close" and name in ("glitchout", "glitch_out"):
            name = "glitch-out"
        if name not in EFFECTS[direction] or (sep and not re.fullmatch(
                r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?", weight)):
            raise ValueError(f"invalid {direction} weight {token!r}")
        amount = float(weight) if sep else 1
        if not math.isfinite(amount) or amount > 3.4028234663852886e38:
            raise ValueError(f"weight out of range in {token!r}")
        positive |= struct.unpack("f", struct.pack("f", amount))[0] > 0
    if not positive:
        raise ValueError("give at least one effect a positive weight")
    return value


def deck_glitch_opt_in(data):
    return data.get("opt_in") == "glitch" or data.get("glitch_opt_in") is True


def resolved(warn=False, configured=None, *, data=None, overrides=None):
    """Drip's settings on the riding Deck, or on `data` with `overrides` when somebody is trying a change on."""
    path = env.deck_file()
    if data is None:
        data = deck.load_json(path) if path.is_file() else {}
    dr = data.get("drip", {})
    # Riding a deck that explicitly declares this flag (e.g. Zalgo) is itself the opt-in.
    # An ordinary deck that only extends it does not inherit that opt-in.
    source = data.get("_resolved", {}).get("source")
    theme_glitch = deck_glitch_opt_in(data)
    if theme_glitch and source:
        try:
            theme_glitch = deck_glitch_opt_in(deck.load_json(Path(source)))
        except (OSError, deck.DeckError):
            theme_glitch = False
    if overrides is None:
        overrides = deck.read_overrides()
    personal = deck.merge(overrides["all"], overrides["decks"].get(data.get("name"), {})).get("drip", {})
    out = DEFAULTS.copy()
    for key in dr.keys() & out.keys():
        try:
            out[key] = normalize(key, dr[key])
            if configured is not None and key in OPTIONAL_PLUGIN_KEYS:
                configured[key] = out[key]
        except ValueError:
            if warn:
                print(f"heads up: drip.{key} = {dr[key]!r}, using {out[key]}", file=sys.stderr)
    for direction in EFFECTS:
        out[direction] = without_theme_glitch(direction, out[direction], personal.get(direction), DEFAULTS[direction], theme_glitch)
    out["glitch_opt_in"] = dr.get("glitch_opt_in") is True and (theme_glitch or personal.get("glitch_opt_in") is True)
    # With legacy random, a deck may tune weights for safe effects. Glitch must come from
    # the user's old opt-in and user weights (or the built-in weights), never theme weights.
    if out["glitch_opt_in"] and not theme_glitch:
        for direction in EFFECTS:
            key = "random_" + direction
            out[key] = personal.get(key, DEFAULTS[key])
    out["random_open"] = canonical_weights("open", out["random_open"])
    rules = {}
    own_rules = personal.get("per_app", {})
    for matcher, rule in out["per_app"].items():
        if any(separator in matcher for separator in (";", "\n", "=>")):
            continue  # The plugin's rule format uses these as separators.
        own = own_rules.get(matcher, {})
        if isinstance(rule, str):
            rule = OPEN_ALIASES.get(rule, rule)
            if rule in ("none", "off"):
                rules[matcher] = rule
            else:
                for direction in EFFECTS:
                    if rule in EFFECTS[direction] and (rule != GLITCH[direction] or own == rule or theme_glitch):
                        rules[matcher] = rule
        elif isinstance(rule, dict):
            safe = {}
            for key, value in rule.items():
                if key in EFFECTS:
                    chosen = without_theme_glitch(key, value, own.get(key) if isinstance(own, dict) else None, "", theme_glitch)
                    if chosen:
                        safe[key] = chosen
                elif key in ("duration", "open_duration", "close_duration") and type(value) in (int, float) and math.isfinite(value):
                    safe[key] = value
            if safe:
                rules[matcher] = safe
    out["per_app"] = rules
    out["less_motion"] = optin.less_motion()
    return out


def members(direction, settings):
    value = settings[direction]
    if value == "none":
        return []
    if value == "shuffle":
        return list(STOCK_SHUFFLE[direction])
    if value != "random":
        return value.split("|")
    allowed = [effect for effect in EFFECTS[direction]
               if settings["glitch_opt_in"] or effect != GLITCH[direction]]
    found = []
    for entry in settings["random_" + direction].replace(",", " ").replace(";", " ").split():
        name, sep, weight = entry.lower().partition(":")
        if direction == "close" and name in ("glitch_out", "glitchout"):
            name = "glitch-out"
        try:
            if name in allowed and name not in found and (not sep or float(weight) > 0):
                found.append(name)
        except ValueError:
            continue
    return found or list(STOCK_SHUFFLE[direction])


def view(settings):
    fire = settings["fire"]
    colors = fire if isinstance(fire, list) else list(DEFAULT_FIRE_COLORS)
    return settings | {"fire_style": "custom" if isinstance(fire, list) else fire, "fire_colors": colors} | {d + "_pool": members(d, settings) for d in EFFECTS} | {
        **{"weighted_" + d: settings[d] == "random" for d in EFFECTS},
        "app_rules": {matcher: editable_rule(rule) for matcher, rule in settings["per_app"].items()}
    }


def studio_facts():
    settings = view(resolved())
    facts = {key: settings[key] for key in ("fire_style", "fire_colors")}
    signature = os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if signature and env.live_allowed():
        import subprocess
        try:
            result = subprocess.run(["hyprctl", "-i", signature, "-j", "dripfire"], check=True,
                                    capture_output=True, text=True, timeout=.3)
            status = json.loads(result.stdout).get("status")
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            status = None
        if status == "preparing":
            facts["fire_preparing"] = True
            facts["fire_notice"] = "Preparing flame colors…"
        elif status == "failed":
            facts["fire_notice"] = "Could not prepare these flame colors. Closing windows use Inferno."
    print(json.dumps(facts))


def fragment():
    configured = {}
    settings = resolved(warn=True, configured=configured)
    view_path = env.state_dir() / "drip" / "settings.json"
    content = json.dumps(view(settings)) + "\n"
    if not view_path.exists() or view_path.read_text() != content:
        env.atomic_write(view_path, content)
    settings["per_app"] = rules_text(settings["per_app"])
    settings["optional"] = configured
    print(json.dumps(settings))


def stored(name, value, settings):
    """What a page or command setting is saved as: (drip key, value). None = nothing to save."""
    weighted_toggle = name in ("weighted_open", "weighted_close")
    key = stored_key(name)
    if name in ("open_pool", "close_pool") and value == {}:
        value = []  # Noctalia may encode the empty chip selection as an object.
    if key == "close" and value == "glitch":
        value = "glitch-out"
    # Existing "fx set open random" means stock shuffle. The pool action
    # explicitly requests the legacy weighted selector without changing its weights.
    weighted = name in ("open_pool", "close_pool") and value == "weighted"
    if weighted_toggle:
        if type(value) is not bool:
            raise ValueError(f"{name} expects true or false")
        if value == (settings[key] == "random"):
            return None
        weighted = value
        value = "random" if weighted else "shuffle"
    if name == "fire_colors":
        if isinstance(value, str):
            sys.path.insert(0, str(env.ROOT / "lingo/lib"))
            from lingo.grammar import normalize as spoken_words, slot_fire_colors

            match = slot_fire_colors(spoken_words(value))
            if match:
                value = json.loads(match[0])
        value = fire_colors(value)
    elif key == "fire" and value == "custom":
        value = view(settings)["fire_colors"]
    value = normalize(key, "random" if weighted else value)
    if key == "sound_file" and value:
        check_sound_file(value)
    if key == "per_app":
        value = app_overrides(value)
    if key.startswith("random_"):
        value = checked_weights(key.removeprefix("random_"), value)
    if key in EFFECTS and value == "random" and not weighted:
        value = "shuffle"
    return key, value


def stored_key(name):
    key = name.removeprefix("weighted_").removesuffix("_pool")
    key = "fire" if key == "fire_colors" else key
    if key not in DEFAULTS:
        raise ValueError(f"unknown Drip setting {key!r}")
    return key


def plugin_values(settings, level="full-send", tier="solid"):
    """What hooks/install writes for these settings. A test holds the two together."""
    calm, quality, fps = settings["less_motion"], settings["quality"], settings["max_fps"]
    on = settings["enabled"] and not calm and level != "locked-in"
    if level in ("chill", "locked-in"):
        quality = min(quality, 0.5)
    if level == "chill" and (fps == 0 or fps > 30):
        fps = 30
    if tier == "potato":
        quality = min(quality, 0.4)
    fire = settings["fire"]
    values = {key: settings[key] for key in ("open", "close", "random_open", "random_close", "glitch_opt_in",
                                             "neighbor_delay", "scanlines", "sound", "blur_xray", "combo", "unravel", "eclipse",
                                             "silk", "pour")}
    values |= {"enabled": on, "fire": " ".join(fire) if isinstance(fire, list) else fire, "quality": float(quality),
               "per_app": rules_text(settings["per_app"]), "max_fps": fps, "shatter_force": float(settings["shatter_force"])}
    values |= {key: settings[key] for key in OPTIONAL_PLUGIN_KEYS}
    return {"plugin.drip." + key: value for key, value in values.items()}


def command(cmd, args):
    if cmd == "get":
        if len(args) > 1:
            raise ValueError("usage: bro drip get [KEY]")
        settings = view(resolved())
        print(json.dumps(settings[args[0]] if args else settings, indent=2))
        return 0
    if cmd in {"add", "remove"} and (len(args) != 2 or args[0] not in EFFECTS):
        raise ValueError(f"usage: bro drip {cmd} open|close EFFECT")
    if cmd == "set" and len(args) == 3 and args[1] == "only" and args[0] in EFFECTS:
        args = [args[0], (OPEN_ALIASES if args[0] == "open" else CLOSE_ALIASES).get(args[2], args[2])]
        if args[1] not in EFFECTS[args[0]] and (args[0], args[1]) != ("close", "glitch"):
            raise ValueError("only expects one effect")
    if not args or (cmd == "unset" and len(args) != 1) or (cmd == "set" and len(args) != 2):
        raise ValueError(f"usage: bro drip {cmd} KEY" + (" VALUE" if cmd == "set" else ""))
    key = stored_key(args[0])
    lock_path = env.state_dir() / "drip" / "settings.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if cmd == "unset":
            data = deck.read_overrides()
            current = deck.load_json(env.deck_file()).get("name") if env.deck_file().is_file() else None
            if key not in data["decks"].get(current, {}).get("drip", {}):
                return 0
            params = ["unset", "--no-apply", f"drip.{key}"]
        else:
            value = deck.parse_value(args[1])
            if cmd in {"add", "remove"}:
                if key == "open" and isinstance(value, str):
                    value = OPEN_ALIASES.get(value, value)
                if key == "close" and value == "glitch":
                    value = "glitch-out"
                if value not in EFFECTS[key]:
                    raise ValueError(f"{key} expects {', '.join(EFFECTS[key])}")
                pool = members(key, resolved())
                if cmd == "add" and value not in pool:
                    pool.append(value)
                elif cmd == "remove" and value in pool:
                    pool.remove(value)
                else:
                    return 0
                value = pool
            saving = stored(args[0], value, resolved())
            if saving is None:
                return 0
            value = saving[1]
            params = ["set", "--no-apply", f"drip.{key}", json.dumps(value)]
        import subprocess
        bro = [str(env.ROOT / "bin/bro"), "deck"]
        result = subprocess.run([*bro, *params])
        if result.returncode:
            return result.returncode
        return subprocess.run([*bro, "ride", "current", "--only", "drip"]).returncode


if __name__ == "__main__":
    try:
        if sys.argv[1] == "fragment":
            fragment()
        elif sys.argv[1] == "studio-facts":
            studio_facts()
        else:
            sys.exit(command(sys.argv[1], sys.argv[2:]))
    except (ValueError, OSError, KeyError, deck.DeckError) as e:
        sys.exit(f"bro drip: {e}")
