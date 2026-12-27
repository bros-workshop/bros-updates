"""Static setting index and lossless translation to or from existing Bro argv."""

from collections import defaultdict
from functools import lru_cache
import json
import marshal
from math import isfinite
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys

from . import env

INDEX = "setting-index.json"
PLACEHOLDER = "{value}"
ALIAS_VERBS = {"set": "set", "get": "get", "unset": "reset"}
BOOLEANS = {"true", "false", "on", "off", "yes", "no"}


def words(value):
    return value.lower().replace("_", "-")


def _literals(path):
    import ast
    result = {}
    for ast_node in ast.parse((env.ROOT / path).read_text()).body:
        if isinstance(ast_node, ast.Assign) and isinstance(ast_node.targets[0], ast.Name):
            name = ast_node.targets[0].id
            try:
                result[name] = ast.literal_eval(ast_node.value)
            except (ValueError, TypeError):
                if isinstance(ast_node.value, ast.Call) and isinstance(ast_node.value.func, ast.Name):
                    if ast_node.value.func.id == "dict" and not ast_node.value.args:
                        try:
                            result[name] = {part.arg: ast.literal_eval(part.value) for part in ast_node.value.keywords}
                        except (ValueError, TypeError):
                            pass
                if name == "RANGES" and isinstance(ast_node.value, ast.Dict):
                    result[name] = {ast.literal_eval(k): (ast.literal_eval(v.elts[0]), ast.literal_eval(v.elts[1]), v.elts[2].id)
                                    for k, v in zip(ast_node.value.keys, ast_node.value.values)
                                    if isinstance(v, ast.Tuple) and len(v.elts) == 3 and isinstance(v.elts[2], ast.Name)}
    return result



def _lock_defaults(source):
    """Extract repository-owned defaults from Bouncer's annotated config template."""
    import ast
    import tomllib
    template = source.split("const char *config_template(void)", 1)[1].split("\n}", 1)[0]
    text = "".join(ast.literal_eval(line) for line in re.findall(r'"(?:[^"\\]|\\.)*"', template))
    defaults = {}
    section = ""
    for line in text.splitlines():
        if match := re.match(r"^\[([^]]+)\]", line):
            section = match[1]
        elif match := re.match(r"^#\s*([a-z_]+)\s*=\s*(.*)", line):
            try:
                value = tomllib.loads(f"value = {match[2]}")["value"]
            except (ValueError, KeyError):
                continue
            defaults[f"{section}.{match[1]}" if section else match[1]] = value
    return defaults

def _source(value):
    root = str(env.ROOT)
    value = env.expand(value)
    return value[len(root) + 1:] if value.startswith(root + "/") else value


def _static(spec):
    from . import values
    if isinstance(spec, str) and spec.startswith("@") and spec.split(":", 1)[0] not in {
        "@schema", "@drip-open", "@drip-close", "@drip-fire", "@dropin-acts", "@dropin-entrance", "@send-levels",
    }:
        return []
    return [word for word, _ in values.provide(spec)]


def _key_values(commands, command):
    args = commands.get(" ".join(command), {}).get("args", [])
    return _static(args[0].get("values")) if args else []


def _action(backend, verb, key):
    return [backend, verb, key] + ([PLACEHOLDER] if verb == "set" else [])


@lru_cache(maxsize=1)
def _schema_root():
    try:
        return json.loads((env.ROOT / "longboard" / "schema" / "deck.schema.json").read_text())
    except (OSError, ValueError):
        return {}


def _scope(key):
    """"person" or "deck": the nearest x-scope on the way down the deck schema (LongBoard's schema.scope)."""
    node = _schema_root()
    found = node.get("x-scope", "deck")
    for part in key.split("."):
        node = (node.get("properties") or {}).get(part)
        if not isinstance(node, dict):
            break  # a key the schema does not list (cursor.displaylink_cap) keeps its parent's scope
        found = node.get("x-scope", found)
    return "person" if found == "person" else "deck"


def _deck_actions(key, per_deck=False):
    """LongBoard's own actions for a key. A person's key (cursor, fit) is saved for every deck, as Studio does."""
    flag = ["--all"] if not per_deck and _scope(key) == "person" else []
    actions = {verb: ["deck", action, *(flag if verb != "get" else []), key] + ([PLACEHOLDER] if verb == "set" else [])
               for action, verb in ALIAS_VERBS.items()}
    if key == "opt_in":  # LongBoard requires this opt-in in a deck file.
        return {"get": actions["get"]}
    return actions


def _readers(key, actions):
    if actions.get("get", [])[:2] == ["deck", "get"]:
        return {"kind": "json", "path": "$HYPRBRO_DECK", "key": key}
    if "get" in actions:
        return {"kind": "argv", "argv": actions["get"]}
    return None


def compile_index(cat):
    """Join catalog settings, schema leaves and documented backend capabilities."""
    import runpy
    import tomllib
    from . import values

    manifest = tomllib.loads((env.LINGO / "catalog" / "_setting-areas.toml").read_text())["areas"]
    areas = {name: {"aliases": config.get("aliases", []), "keys": {}} for name, config in manifest.items()}
    prefixes = {prefix: name for name, config in manifest.items() for prefix in config["prefixes"]}
    declared = {setting["key"]: setting for setting in cat.of_kind("setting")}
    deck_keys = dict(values.deck_keys())
    schemas = {key: values.schema_node(key) for key in deck_keys}
    sources = {key: ("longboard/schema/deck.schema.json", summary) for key, summary in deck_keys.items()}
    commands = cat.commands
    fx_info = _literals("drip/settings.py")
    cube_info = _literals("kickflip/settings.py")
    shelf_info = runpy.run_path(str(env.ROOT / "topshelf/tools/gen-noctalia.py"))
    term_spec = _literals("lingo/lib/lingo/prefs.py").get("SPEC", {})
    lock_source = (env.ROOT / "bouncer/src/config.c").read_text()
    lock_defaults = _lock_defaults(lock_source)
    sound_events = _literals("boombox/events.py").get("EVENTS", {})
    sound_volume = _literals("boombox/settings.py").get("VOLUME", 20)
    pet_defaults = _literals("bruddy/src/bruddy_settings.py").get("DEFAULTS", {})
    send_defaults = _literals("send/lib/send/config.py").get("DEFAULTS", {})
    scene_text = lock_source.split("DECK_MAP[] = {", 1)[1].split("};", 1)[0]
    lock_map = dict(re.findall(r'\{"([\w-]+)", "([\w.]+)"\}', scene_text))
    lock_keys = set(lock_map) | {"preset"}
    lock_text = {"text." + key for key in re.findall(
        r'"([a-z_]+)"', lock_source.split("TEXT_KEYS[TX_COUNT] = {", 1)[1].split("};", 1)[0]
    )}
    zone_defaults = tomllib.loads((env.ROOT / "zone/config/zone.example.toml").read_text())
    zone_limits = _literals("zone/lib/timings.py")["LIMITS"]
    roam_defaults = _literals("roam/preferences.py")["DEFAULT"]
    window_presets = _literals("longboard/lib/longboard/looks.py")["PRESETS"]
    plasma_page = json.loads((env.ROOT / "fluid/customize/fluid.json").read_text())
    plasma = {opt["key"]: opt for section in plasma_page["sections"] for opt in section["options"]}
    # Studio owns the display labels. Keep existing preset IDs for saved settings and scripts.
    mouse_page = json.loads((env.ROOT / "fluid/customize/mouse.json").read_text())
    mouse_presets = {
        "mouse." + opt["key"]: {c["value"]: c.get("label", c["value"]) for c in opt["choices"]}
        for section in mouse_page["sections"] for opt in section["options"]
        if opt.get("key", "").endswith(".preset")
    }
    preference_pages = [json.loads((env.ROOT / path).read_text())
                        for path in ("core/customize/updates.json", "report/customize/report.json",
                                     "peaceout/customize/power.json")]
    preferences = {opt["key"]: opt for page in preference_pages for section in page["sections"]
                   for opt in section["options"] if "set" in opt}
    privacy_page = json.loads((env.ROOT / "core/customize/privacy.json").read_text())
    privacy = {opt["key"]: opt for section in privacy_page["sections"] for opt in section["options"]}
    dropin_info = _literals("dropin/lib/dropin_common.py")
    boot_page = json.loads((env.ROOT / "dropin/customize/boot.json").read_text())
    boot_defaults = {opt["key"]: opt["default"] for section in boot_page["sections"]
                     for opt in section["options"] if "default" in opt}
    runs = [[word for word in shlex.split(phrase["run"]) if word != "--all"] for phrase in cat.of_kind("phrase")]
    deck_targets = {target[2] for target in runs if len(target) >= 3
                    and target[:2] in (["deck", "set"], ["deck", "unset"]) and "{" not in target[2]}
    # a provider of synonyms ("@person-setting-words") reads this index, so it cannot feed it
    slots = {slot["name"]: ({} if isinstance(slot.get("synonyms"), str) else dict(slot.get("synonyms") or {}))
             for slot in cat.of_kind("slot")}
    targets = defaultdict(dict)
    for phrase in cat.of_kind("phrase"):
        pattern = [word for word in phrase["run"].split() if word != "--all"]
        if pattern:
            targets[tuple(pattern[:-1])].update(slots.get(pattern[-1].strip("{}"), {}))
    seen_aliases = defaultdict(dict)

    def put(area_name, full_key, short_key, aliases, opts, schema, source, summary, actions,
            provider=None, value_aliases=None, current=None, try_values=None, legacy=None):
        key = words(short_key)
        available_type = schema.get("type")
        if available_type == "boolean" or opts and set(opts) <= BOOLEANS:
            mode = "boolean"
            opts = opts or ["true", "false"]
            for synonyms in (("true", "on", "yes"), ("false", "off", "no")):
                canonical = next((choice for choice in opts if choice in synonyms), None)
                if canonical:
                    value_aliases = {**(value_aliases or {}),
                                     **{alias: canonical for alias in synonyms if alias not in opts}}
        elif available_type in ("integer", "number"):
            mode = available_type
        elif opts or provider:
            mode = "enum"
        elif available_type == "string":
            mode = "string"
        else:
            mode = "json"
        other = sorted({words(a) for a in aliases if words(a) != key and a})
        row = {"key": key, "full_key": full_key, "aliases": other, "values": list(dict.fromkeys(opts)),
               "value_aliases": {**{words(value): value for value in opts if words(value) != value},
                                 **(value_aliases or {})},
               "type": mode, "source": source, "summary": summary,
               "actions": actions}
        if provider:
            row["provider"] = provider
        if legacy:
            row["legacy"] = legacy
        if full_key == "wallpaper.crossfade":
            # "set wallpaper full" says nothing about a fade.
            row["explicit_key"] = True
        if full_key.startswith("_resolved.looks."):
            # A preset name such as "off" is also a value of individual switches.
            row["explicit_key"] = True
        if area_name == "sound" and (full_key.startswith("boombox.sound-") or full_key.endswith("_chime")):
            # A reusable pack name is a choice for every event source. Choosing
            # an event's source explicitly keeps bare pack selection meaningful.
            row["explicit_key"] = True
        bounds = {n: schema[n] for n in ("minimum", "maximum") if n in schema}
        if bounds:
            row.update(bounds)
        if "default" in schema:
            row["default"] = schema["default"]
        if "pool" in schema:
            row["pool"] = schema["pool"]
        if try_values is not None:
            row["try_values"] = try_values
        current = current or _readers(full_key, actions)
        if current:
            row["current"] = current
        areas[area_name]["keys"][key] = row
        for alias in other:
            seen_aliases[area_name].setdefault(alias, set()).add(key)

    extra = {f"topshelf.{key}": "topshelf/tools/gen-noctalia.py" for key in shelf_info.get("DEFAULT_TS", {})}
    extra.update({f"drip.{key}": "drip/settings.py" for key in fx_info.get("DEFAULTS", {})})
    extra.update({f"bouncer.{key}": "bouncer/src/config.c" for key in lock_text})
    all_keys = deck_keys.keys() | declared.keys() | extra.keys()
    for full_key in sorted(all_keys):
        item = declared.get(full_key, {})
        first, separator, tail = full_key.partition(".")
        if full_key == "wallpaper":
            name, tail = "wallpaper", "image"
        elif separator:
            name = prefixes.get(first, "deck")
            if name == "deck":
                tail = full_key
        else:
            name, tail = "deck", full_key
        if full_key == "live.wallpaper":
            tail = "moving"
        if full_key == "zone.saver":
            tail = "kind"
        if full_key.startswith("_resolved.looks."):
            name, tail = "windows", full_key.rsplit(".", 1)[1] + "-preset"
        page = item.get("page_setting")
        if page:
            name = page["say"].get("area", name)
        config = manifest[name]
        configured = config.get("keys", {}).get(tail, [])
        short = configured[0] if configured else tail
        aliases = [tail, full_key, *configured[1:]]
        schema = {**item.get("schema", {}), **schemas.get(full_key, {})}
        source, summary = sources.get(full_key, (extra.get(full_key, "lingo/catalog/_setting-areas.toml"), ""))
        source = _source(item.get("src", source))
        summary = item.get("summary") or summary
        opts = _static(item.get("values")) or _static(schema.get("enum"))
        actions = {}
        provider = None
        value_aliases = {}
        current = None
        try_values = None
        legacy = {}
        profile = config.get("profile")
        backend = config.get("backend")
        cmd = shlex.split(item.get("command", ""))
        deck_setting = ((full_key in deck_keys or full_key in deck_targets
                         or name == "boot" and tail in ("min_layers", "ready_timeout")
                         or name == "lock" and tail in lock_keys) and not item.get("waiting"))
        if page:
            short = page["say"].get("name", short)
            aliases.extend(page["aliases"])
            actions = page["actions"]
            # Numeric deck keys may offer a row of presets while accepting the full range.
            if schema.get("type") in ("number", "integer"):
                opts = []
            current = {"kind": "layers", "sources": page["layers"]}
            put(name, full_key, short, aliases, opts, schema, source, summary, actions,
                value_aliases=page.get("value_aliases"), current=current)
            row = areas[name]["keys"][words(short)]
            row["control_type"] = page["type"]
            if page["json"]:
                row["encode"] = "json"
                row["json_verbs"] = page["json"]
            if name != "deck" and deck_setting:
                put("deck", full_key, full_key, [], opts, schema, source, summary,
                    _deck_actions(full_key, per_deck=True))
            continue
        if deck_setting:
            actions = _deck_actions(full_key)
        if profile in ("get-set", "get-set-unset") and tail in _key_values(commands, (backend, "set")):
            actions = {"set": _action(backend, "set", tail), "get": _action(backend, "get", tail)}
            if profile == "get-set-unset":
                actions["reset"] = _action(backend, "unset", tail)
        if cmd and len(cmd) >= 3 and cmd[1] == "set":
            actions["set"] = [*cmd, PLACEHOLDER]
            if len(cmd) == 3:
                for action in ("get", "unset"):
                    if " ".join([cmd[0], action]) in commands:
                        actions[ALIAS_VERBS[action]] = _action(cmd[0], action, cmd[2])
                if cmd[0] == "mouse" and "mouse reset" in commands:
                    actions["reset"] = _action("mouse", "reset", cmd[2])
            elif name == "privacy" and " ".join(cmd[2:]) in _key_values(commands, (cmd[0], "get")):
                # The owner accepts the same multiword key for get and set.
                actions["get"] = [cmd[0], "get", *cmd[2:]]
        if full_key in preferences:
            opt = preferences[full_key]
            schema = {**schema, "default": opt["default"]}
            if opt["type"] == "text":
                schema["type"] = "string"
            actions = {"set": opt["set"][1:]}
            if full_key.startswith("peaceout."):
                actions["get"] = ["peace", "get", tail]
            if "unset" in opt:
                actions["reset"] = opt["unset"][1:]
        if name == "privacy":
            # Studio and bro privacy use this single declaration, including the
            # switch name as a single argument. Also recognize the spoken words.
            opt = privacy[full_key]
            schema = {**schema, "default": opt["default"]}
            actions["reset"] = opt["unset"][1:]
            setter = opt["set"][1:]
            if setter != actions["set"]:
                legacy["set"] = [actions["set"]]
                actions["set"] = setter
        if name == "lock" and tail in ("text", "colors"):
            actions = {}  # The parser accepts individual keys, not either whole object.
            current = {"kind": "layers", "native_key": tail, "sources": [
                ["toml", "$HYPRBRO_CONFIG/bouncer.toml", tail],
            ]}
        if profile == "lock" and (tail in lock_keys or tail in lock_text or tail.startswith(("crt_", "text_"))):
            actions = {verb: _action("lock", action, tail) for action, verb in ALIAS_VERBS.items()}
            actions["try"] = ["lock", "preview", "--" + tail, PLACEHOLDER]
            lock_key = lock_map.get(tail, tail.replace("_", ".", 1))
            if tail in lock_text:
                schema = {"type": "string"}
                summary = "Set the lock screen's " + tail.split(".")[1] + " text"
            if lock_key in lock_defaults:
                schema = {**schema, "default": lock_defaults[lock_key]}
            current = {"kind": "layers", "native_key": lock_key, "sources": [
                ["toml", "$HYPRBRO_CONFIG/bouncer.toml", lock_key],
                ["json", "$HYPRBRO_DECK", full_key],
            ]}
        if profile == "bar" and tail in shelf_info.get("DEFAULT_TS", {}):
            actions = {"set": _action("bar", "set", tail), "reset": _action("bar", "unset", tail)}
            if len(cmd) == 2 and tail in ("profile", "battery_skin", "meter_colors"):
                legacy["set"] = [[*cmd, PLACEHOLDER]]
            if not opts and tail in shelf_info.get("TS_ENUMS", {}):
                opts = ["null" if v is None else v for v in shelf_info["TS_ENUMS"][tail]]
            current = {"kind": "layers", "sources": [
                ["json", "$HYPRBRO_CONFIG/topshelf.json", tail],
                ["json", "$HYPRBRO_DECK", full_key],
            ]}
        if profile == "terminal":
            actions = {"set": _action("term", "set", tail), "reset": _action("term", "unset", tail)}
            if len(cmd) == 2:
                actions["get"] = cmd
                legacy["set"] = [[*cmd, PLACEHOLDER]]
            spec = term_spec.get(tail, {})
            if "default" in spec:
                schema = {**schema, "default": spec["default"]}
            if "min" in spec:
                schema = {**schema, "type": "number", "minimum": spec["min"], "maximum": spec["max"]}
            current = {"kind": "layers", "sources": [
                ["json", "$HYPRBRO_CONFIG/lingo/settings.json", tail],
                ["json", "$HYPRBRO_DECK", full_key],
            ]}
        if name == "fx" and tail in fx_info.get("EFFECTS", {}):
            opts = list(fx_info["EFFECTS"][tail]) + ["shuffle", "random", "none", "off"]
            actions = {verb: _action("fx", action, tail) for action, verb in ALIAS_VERBS.items()}
            actions["try"] = ["fx", "preview", PLACEHOLDER]
            try_values = list(fx_info["EFFECTS"][tail])
            if tail == "open":
                value_aliases = fx_info.get("OPEN_ALIASES", {})
            else:
                value_aliases = {"glitch": "glitch-out", **fx_info.get("CLOSE_ALIASES", {})}
            legacy = {"set": [["fx", "set", tail + "_pool", PLACEHOLDER], ["fx", "set", tail, "only", PLACEHOLDER]],
                      "reset": [["fx", "unset", tail + "_pool"]]}
        if name == env.products.PET_COMMAND and tail in pet_defaults:
            # The owner returns the awareness switch as a JSON boolean and other choices as text.
            raw = pet_defaults[tail]
            schema = {**schema, "default": (raw == "on" if tail == "screen_awareness" else raw)}
            current = {"kind": "json", "path": "$HYPRBRO_CONFIG/bruddy.json",
                       "key": tail}
        if name == "fx" and tail in fx_info.get("DEFAULTS", {}):
            default = fx_info["DEFAULTS"][tail]
            if type(default) in (bool, float, int, str):
                schema = {**schema, "type": {bool: "boolean", float: "number", int: "integer", str: "string"}[type(default)],
                          "default": default}
            if tail == "fire":
                opts = [value for value, _ in values.drip_fire()]
            if tail == "shatter_force":
                presets = fx_info.get("SHATTER_FORCE", {})
                opts = list(presets)
                value_aliases = {name: str(force) for name, force in presets.items()}
            if tail in fx_info.get("RANGES", {}):
                low, high, precision = fx_info["RANGES"][tail]
                schema.update(type="integer" if precision == "int" else "number", minimum=low, maximum=high)
            current = {"kind": "layers", "sources": [
                ["json", "$HYPRBRO_STATE/drip/settings.json", tail], ["json", "$HYPRBRO_DECK", full_key],
            ]}
            if tail not in ("random_open", "random_close"):
                actions = actions or {verb: _action("fx", action, tail) for action, verb in ALIAS_VERBS.items()}
        if name == "cube":
            if tail in cube_info.get("CHOICES", {}):
                opts = list(cube_info["CHOICES"][tail])
            if tail in cube_info.get("BOOLEANS", {}):
                schema = {**schema, "type": "boolean", "default": cube_info["BOOLEANS"][tail]}
            if tail in cube_info.get("NUMBERS", {}):
                default, low, high = cube_info["NUMBERS"][tail]
                schema = {**schema, "type": "integer" if tail == "hold_fingers" else "number",
                          "minimum": low, "maximum": high, "default": default}
            if tail in cube_info.get("CHOICES", {}) | cube_info.get("BOOLEANS", {}) | cube_info.get("NUMBERS", {}):
                actions = {verb: _action("kickflip", action, tail) for action, verb in ALIAS_VERBS.items()}
                current = {"kind": "json", "path": "$HYPRBRO_DECK", "key": full_key}
        if full_key == "clock.bar":
            actions["reset"] = ["clock", "set", "bar", "deck"]
        if full_key == "welcome.guide":
            value_aliases.update(dict.fromkeys((*env.products.spellings(env.products.TUTORIAL_GUIDE), "on", "yes"), "lilbro"))
            value_aliases.update(dict.fromkeys(("off", "no"), "plain"))
        if name == "sound" and full_key.startswith("boombox.bruddy-"):
            # The stored ID keeps the pet's first name. Nobody has to say it, and it is the guide's name now.
            aliases = [alias for alias in aliases if alias != tail]
            aliases.extend(form + short[3:] for form in env.products.spellings(env.products.DESKTOP_PET))
        if name == "sound" and "set" in actions:
            actions["reset"] = ["sound", "set", tail, "default"]
            config_file = "$HYPRBRO_CONFIG/boombox.toml"
            ui_file = "$HYPRBRO_LIB/boombox/customize-values.json"
            sound_sources = [["toml", config_file, tail]]
            current = {"kind": "layers", "sources": sound_sources}
            if tail in ("pack", "enabled"):
                schema = {**schema, "default": False if tail == "enabled" else "off"}
                sound_sources.extend([["toml", config_file, "pack"], ["text", "$HYPRBRO_LIB/boombox/default-pack", ""]])
                if tail == "enabled":
                    current["transform"] = "sound-enabled"
            if tail in sound_events:
                sound_sources.append(["toml", config_file, "events." + tail])
                schema = {**schema, "default": "on" if sound_events[tail] else "off"}
            if tail == "bruddy-level":
                actions["try"] = ["boombox", "preview", tail, PLACEHOLDER]
                try_values = [value for value in opts if value != "off"]
            if tail.startswith("sound-") or tail.endswith("_chime"):
                actions["try"] = ["sound", "preview", tail, PLACEHOLDER]
                schema = {**schema, "default": "pack"}
                if tail.startswith("sound-"):
                    sound_sources.append(["toml", config_file, "sounds." + tail[6:]])
            if tail.startswith("custom-"):
                sound_sources.append(["toml", config_file, "custom." + tail[7:]])
                schema = {**schema, "default": "", "type": "string"}
            sound_sources.append(["json", ui_file, tail])
        if name == "sound" and tail == "pack":
            provider = "sound-packs"
            opts = sorted(path.parent.name for path in (env.ROOT / "boombox" / "packs").glob("*/pack.toml")) + ["off"]
            actions["try"] = ["sound", "try", "pack", PLACEHOLDER]
        if name == "sound" and tail == "volume":
            schema = {"type": "integer", "minimum": 0, "maximum": 100, "default": sound_volume}
        if full_key.startswith("_resolved.looks."):
            group = full_key.rsplit(".", 1)[1]
            opts = list(window_presets[group])
            actions = {"get": ["deck", "get", full_key], "set": [*cmd, PLACEHOLDER],
                       "reset": [*cmd, "default"]}
            if group == "wobble":
                actions["try"] = ["window", "spin", full_key, PLACEHOLDER]
                try_values = opts
        if name == "saver" and tail == "lock":
            actions = {"get": ["zone", "locker", "get"], "set": [*cmd, PLACEHOLDER],
                       "reset": ["zone", "locker", "reset"]}
            schema = {"type": "string", "default": zone_defaults["zone"]["lock"]}
        if name == "saver" and tail == "kind":
            actions["try"] = ["zone", "preview", PLACEHOLDER]
            try_values = _key_values(commands, ("zone", "preview"))
        if name == "saver" and tail.startswith(("ac.", "battery.")):
            profile_name, timing = tail.split(".")
            schema = {"type": "number", "minimum": 0, "maximum": zone_limits[timing],
                      "default": zone_defaults[profile_name][timing]}
            current = {"kind": "layers", "sources": [["toml", "$HYPRBRO_CONFIG/zone.toml", tail]]}
            actions["reset"] = ["zone", "set", tail, str(schema["default"])]
        if name == "saver" and tail in ("chill", "power_key", "tap_to_sleep", "caffeine_at_sign_in"):
            current = {"kind": "layers", "sources": [["toml", "$HYPRBRO_CONFIG/zone.toml", "zone." + tail]]}
            schema = {**schema, "default": zone_defaults["zone"][tail]}
            actions.update(get=cmd, set=[*cmd, PLACEHOLDER], reset=[*cmd, {True: "on", False: "off"}.get(schema["default"], schema["default"])])
        if name == "wallpaper" and tail == "image":
            actions = {"set": ["wallpaper", "set", PLACEHOLDER], "get": ["wallpaper", "status"],
                       "try": ["wallpaper", "try", PLACEHOLDER]}
            actions.pop("reset", None)
        if name == "wallpaper" and tail == "moving":
            actions = {"get": ["rain", "status"], "set": ["rain", PLACEHOLDER], "reset": ["rain", "auto"]}
            opts = ["auto", "still", "blossoms"]
            schema = {**schema, "default": "auto"}
        if full_key in ("wallpapers.mode", "noctalia.palette"):
            # The wallpaper owner follows the user's choice of scope.
            command = "mode" if full_key == "wallpapers.mode" else "colors"
            actions.update(set=["wallpaper", command, PLACEHOLDER], reset=["wallpaper", command, "default"])
        if name == "wallpaper" and tail == "follow_deck":
            actions["set"] = [*cmd, PLACEHOLDER]
            actions["reset"] = ["wallpaper", "follow-deck", "default"]
            opts = ["on", "off"]
            schema = {**schema, "default": True}
            current = {"kind": "layers", "sources": [["json", "$HYPRBRO_CONFIG/wallpapers.json", tail]]}
        if name == "wallpaper" and tail == "crossfade":
            actions.update(get=cmd, set=[*cmd, PLACEHOLDER], reset=[*cmd, "default"])
            opts = ["full", "quick"]
            schema = {**schema, "default": "full"}
            current = {"kind": "layers", "sources": [["json", "$HYPRBRO_CONFIG/wallpapers.json", tail]]}
        if name == "wallpaper" and tail == "folders":
            actions.update(set=["wallpaper", "add", PLACEHOLDER], get=["wallpaper", "folders"])
        if name == "wallpaper" and tail == "add_folder":
            actions["set"] = ["wallpaper", "add", PLACEHOLDER]
        if name == "wallpaper" and tail in ("deck", "collection", "yours"):
            actions.update(set=["wallpaper", "set", PLACEHOLDER], get=["wallpaper", "status"],
                           **{"try": ["wallpaper", "try", PLACEHOLDER]})
        if name == "boot":
            current = {"kind": "layers", "sources": [
                ["json", "$HYPRBRO_CONFIG/dropin.json", tail], ["json", "$HYPRBRO_DECK", full_key],
            ]}
            if tail in ("min_layers", "ready_timeout"):
                number_type, default = ("integer", 2) if tail == "min_layers" else ("number", 4.0)
                schema = {**schema, "type": number_type, "minimum": 0, "default": default}
            if tail == "entrance":
                actions["try"] = ["boot", "entrance", PLACEHOLDER]
                try_values = _key_values(commands, ("boot", "entrance"))
            if tail == "rotation":
                actions["set"] = ["boot", "shuffle", PLACEHOLDER]
                actions["reset"] = ["boot", "unset", "rotation"]
                actions["get"] = ["boot", "get", "rotation"]
                actions["try"] = ["boot", "preview", PLACEHOLDER]
                try_values = dropin_info["ALL_ACTS"]
        if full_key == "keyboard.layout":
            actions.update(set=[*cmd, PLACEHOLDER], get=["keyboard", "status"])
        if name == "roam" and len(cmd) == 2:
            actions["set"] = [*cmd, tail, PLACEHOLDER]
            actions["reset"] = [*cmd, tail, str(roam_defaults[tail])]
            schema = {**schema, "default": roam_defaults[tail]}
            if tail in ("margin", "cooldown"):
                low, high = (8, 60) if tail == "margin" else (30, 3600)
                schema.update(type="integer", minimum=low, maximum=high)
            current = {"kind": "layers", "sources": [["toml", "$HYPRBRO_CONFIG/roam.toml", tail]]}
        if name == "power" and tail in ("thermal", "keep") and cmd:
            actions["set"] = [*cmd, PLACEHOLDER]
            key_path = "thermal.enabled" if tail == "thermal" else "chill.keep"
            section, field = key_path.split(".")
            actions["get"] = ["send", "get", key_path]
            actions["reset"] = ["send", "unset", key_path]
            current = {"kind": "layers", "sources": [["toml", "$HYPRBRO_CONFIG/send.toml", key_path]]}
            if field in send_defaults.get(section, {}):
                schema = {**schema, "default": send_defaults[section][field]}
        if name == "power" and tail.startswith(("auto.", "keep.")) and cmd[:2] == ["send", "set"]:
            section, field = cmd[2].split(".")
            schema = {**schema, "default": send_defaults[section][field]}
        if name == "fx" and tail in ("open", "close"):
            schema = {**schema, "pool": list(fx_info["EFFECTS"][tail])}
        if name == "bar" and tail in shelf_info.get("DEFAULT_TS", {}):
            default = shelf_info["DEFAULT_TS"][tail]
            schema = {**schema, "default": default}
            if type(default) in (bool, int):
                schema["type"] = {bool: "boolean", int: "integer"}[type(default)]
            if type(default) is bool:
                opts = ["true", "false"]
        if name == "power" and tail == "hover":
            current = {"kind": "layers", "sources": [["toml", "$HYPRBRO_CONFIG/peaceout.toml", tail]]}
            schema = {**schema, "default": "dial"}
            actions["reset"] = [*cmd, schema["default"]]
        if name == "plasma" and tail != "enabled":
            current = {"kind": "json", "path": "$HYPRBRO_STATE/fluid/plasma.json", "key": tail}
            control = plasma[tail]
            schema = {**schema, "default": control["default"]}
            if control["type"] == "slider":
                schema.update(type="number", minimum=control["min"], maximum=control["max"])
        if first == "pacer":
            default = "auto" if tail == "frame_cap" else "false"
            actions["reset"] = ["border", "set", tail, default]
            schema = {**schema, "default": default}
            current = {"kind": "layers", "sources": [
                ["json", "$HYPRBRO_DECK", full_key], ["assignments", "$HYPRBRO_CONFIG/pacer.conf", tail],
            ]}
        # Slots are optional catalog spelling hints only when attached to this exact setting.
        target = [word for word in actions.get("set", [])[:-1] if word != "--all"]
        for alias, value in targets.get(tuple(target), {}).items():
            if value in opts:
                value_aliases.setdefault(alias, value)
        labels = {key: label for key, label in mouse_presets.get(full_key, {}).items() if key in opts}
        for key, label in labels.items():
            spoken = re.sub(r"[._\s-]+", " ", label.casefold()).strip()
            for alias in (spoken, spoken.replace(" ", "")):
                if alias not in opts:
                    value_aliases.setdefault(alias, key)
        if full_key == "zone.saver":   # the same everyday words the sentences take ("night market", "stars")
            from . import grammar
            value_aliases.update({alias: value for alias, value in grammar.SAVER_SYN.items() if value in opts})
        put(name, full_key, short, aliases, opts, schema, source, summary, actions,
            provider, value_aliases, current, try_values, legacy)
        if name == env.products.PET_COMMAND and tail == "screen_awareness":
            labels = {"true": "on", "false": "off"}
        if full_key == "noctalia.builtin":
            labels = {"Noctalia": "Original"}   # the name Studio shows for it
        if labels:
            areas[name]["keys"][words(short)]["value_labels"] = labels
        # Display the owner's fallback in the picker without changing an explicit deck row.
        if name == "boot" and full_key in boot_defaults:
            areas[name]["keys"][words(short)]["default"] = boot_defaults[full_key]
        # The explicit deck area retains deck-override scope when an area uses
        # a component's local settings command for the same conceptual key.
        if name != "deck" and deck_setting and actions != (per_deck := _deck_actions(full_key, per_deck=True)):
            put("deck", full_key, full_key, [], opts, schema, source, summary, per_deck)
        if full_key == "zone.saver" and "deck" in areas:
            # "set deck nightmarket" meant the lock screen's scene before it was also a screensaver, and stays so
            areas["deck"]["keys"][full_key]["keyed_values"] = ["nightmarket"]
        if full_key == "drip.fire":
            # Keep "set deck rainbow" mapped to the existing cursor setting.
            areas["deck"]["keys"][full_key]["keyed_values"] = ["rainbow"]

    built_in_decks = sorted(path.name if path.is_dir() else path.stem for path in (env.ROOT / "longboard/decks").iterdir()
                            if (path / "deck.json" if path.is_dir() else path).is_file())
    put("deck", "deck.name", "name", ["ride", "theme"], built_in_decks, {"type": "string"},
        _source(commands["deck ride"]["src"]), "Ride a desktop deck",
        {"set": ["deck", "ride", PLACEHOLDER], "get": ["deck", "current"], "try": ["deck", "preview", PLACEHOLDER]},
        "decks")
    for name, area_data in areas.items():
        public_aliases = {words(alias): words(tokens[0]) for tokens in manifest[name].get("keys", {}).values()
                          for alias in tokens[1:]}
        for row in area_data["keys"].values():
            row["aliases"] = [alias for alias in row["aliases"] if alias not in area_data["keys"]
                              and (public_aliases.get(alias, row["key"]) == row["key"])
                              and (alias in public_aliases or len(seen_aliases[name][alias]) == 1)]
        _populate_canonical(name, area_data["keys"])
    return {"version": 1, "areas": {name: data for name, data in areas.items() if data["keys"]}}


def _static_choices(row, verb):
    return row.get("try_values", row["values"]) if verb == "try" else row["values"]


def _abbreviatable_word(value):
    return value not in BOOLEANS and bool(value) and value[0] not in "+-.0123456789"


def _abbreviatable_row(row, verb):
    return verb in row["actions"] and row["type"] == "enum" and not row.get("explicit_key")


def _populate_canonical(area_name, keys):
    candidates = defaultdict(set)
    for row in keys.values():
        for verb in ("set", "try"):
            if _abbreviatable_row(row, verb):
                options = set(_static_choices(row, verb))
                options.update(alias for alias, value in row["value_aliases"].items() if value in options)
                options -= {value for value in options
                            if row["value_aliases"].get(value, value) in row.get("keyed_values", ())}
                for value in options:
                    if _abbreviatable_word(value) and words(value) not in keys:
                        candidates[verb, value].add(row["key"])
    for row in keys.values():
        canonical = {}
        verbs = set(row["actions"]) | {"list"}
        if row.get("current"):
            verbs.add("get")
        for verb in sorted(verbs):
            argv = [verb, area_name, row["key"]]
            if PLACEHOLDER in row["actions"].get(verb, []):
                argv.append(PLACEHOLDER)
            command = {"argv": argv}
            if _abbreviatable_row(row, verb):
                short = {value: [verb, area_name, value] for value in _static_choices(row, verb)
                         if candidates[verb, value] == {row["key"]}}
                if short:
                    command["values"] = short
            canonical[verb] = command
        row["canonical"] = canonical


def load():
    return _tables()[0]


@lru_cache(maxsize=1)
def _tables():
    """(the index, its settings by the shape of their command), kept compiled: most sentences read both."""
    index = env.LINGO / "catalog" / INDEX
    kept = env.lingo_cache() / "settings.marshal"
    stamp = []
    for path in (index, Path(__file__)):
        info = path.stat()
        stamp += [str(path), info.st_mtime_ns, info.st_size, info.st_ino]
    use_cache = os.environ.get("LINGO_NO_CACHE") != "1"
    if use_cache:
        try:
            found, tables = marshal.loads(kept.read_bytes())
            if found == stamp:
                return tables
        except (OSError, ValueError, EOFError, TypeError):
            pass
    data = json.loads(index.read_text(), object_pairs_hook=_shared)
    tables = data, _by_shape(data)
    if use_cache and env.env_sane()[0]:
        try:
            kept.parent.mkdir(parents=True, exist_ok=True)
            new = kept.with_name(f"{kept.name}.{os.getpid()}")
            new.write_bytes(marshal.dumps((stamp, tables)))
            os.replace(new, kept)
        except (OSError, ValueError):
            pass
    return tables


def _shared(pairs):
    """Equal words become one string, which the compiled copy then holds once."""
    def one(value):
        if isinstance(value, list):
            return [one(v) for v in value]
        return sys.intern(value) if isinstance(value, str) else value
    return {sys.intern(k): one(v) for k, v in pairs}


def area(index, word):
    word = words(word)
    areas = index["areas"]
    if word in areas:
        return word
    return next((name for name, item in areas.items() if word in item["aliases"]), None)


def key(index, area_name, word):
    word = words(word)
    keys = index["areas"][area_name]["keys"]
    return keys.get(word) or next((row for row in keys.values() if word in row["aliases"]), None)


def choices(row, verb=None):
    """Return static choices followed by available user decks or sound packs."""
    if verb == "try" and "try_values" in row:
        return list(row["try_values"])
    from . import values
    out = list(row["values"])
    if row.get("provider") == "decks":
        out += [value for value, _ in values.decks()]
    if row.get("provider") == "sound-packs":
        out += values.local_values("sound packs", lambda: [
            path.parent.name for path in (env.config_dir() / "boombox-packs").glob("*/pack.toml")
        ])
    return list(dict.fromkeys(out))


def argv_for(row, verb, value=None):
    template = row["actions"].get(verb)
    if template is None or (value is None) != (PLACEHOLDER not in template):
        return None
    if verb == "try" and "try_values" in row and value not in row["try_values"]:
        return None
    if row.get("encode") == "json" and verb in row["json_verbs"]:
        if row["type"] == "boolean":
            value = value in ("true", "yes", "on")
        elif row["type"] == "integer":
            value = int(value)
        elif row["type"] == "number":
            value = int(value) if re.fullmatch(r"-?[0-9]+", value) else float(value)
        elif row["type"] == "json":
            value = json.loads(value)
        value = json.dumps(value, allow_nan=False)
    return [value if word == PLACEHOLDER else word for word in template]


def abbreviated(index, area_name, value, verb="set"):
    """A key may be omitted for one exact, nonnumeric, nonboolean choice."""
    keys = index["areas"][area_name]["keys"]
    if not _abbreviatable_word(value) or words(value) in keys:
        return None
    found = []
    for row in keys.values():
        if not _abbreviatable_row(row, verb):
            continue
        typed = row["value_aliases"].get(value, value)
        if typed in row.get("keyed_values", ()):
            continue   # this setting takes the value only with its key said
        static = _static_choices(row, verb)
        if typed in static or (row.get("provider") and typed in choices(row, verb)):
            found.append(row)
            if len(found) > 1:
                return None
    return found[0] if found else None



def current_values(area_name, area_data):
    """Batch local read-only setting observations with a bounded lookup."""
    from . import values
    keys = area_data["keys"]
    # Someone asked what is set, so wait for the real answer. It is shown as soon as it is there.
    # A cold start on a busy PC takes over two seconds.
    wait = 5

    def read():
        if area_name in ("keyboard", "clock"):
            # These owners expose one read-only JSON snapshot. Never run arbitrary catalog argv.
            result = subprocess.run([env.ROOT / "core/libexec" / ("bro-" + area_name), "get"],
                                    capture_output=True, check=True, timeout=wait - 0.5)
            snapshot = json.loads(result.stdout)
            return {key: value for key, row in keys.items()
                    if (value := _lookup(snapshot, row["full_key"])) is not _MISSING}
        return _read_current_values(area_data)

    if area_name in {"updates", "signal", "privacy"}:
        return {}
    if area_name == "mouse":
        # Fluid loads its renderer settings and matches every preset on first use.
        # On timeout never mark a default as the current pick.
        return dict(values.local_values("settings mouse", read, timeout=wait))
    observed = dict(values.local_values("settings " + area_name, read, timeout=wait))
    if area_name in ("keyboard", "clock", env.products.PET_COMMAND):
        # The file reader already supplies the owner's defaults. A timed-out
        # observation cannot tell us which choice is in use.
        return observed
    if area_name == "lock":
        # Keep the cheap file observations even if starting Bouncer or loading
        # fonts takes longer than the separate native lookup budget.
        native = dict(values.local_values("settings lock effective", _lock_current, timeout=wait))
        for key, row in keys.items():
            if native_key := row.get("current", {}).get("native_key"):
                effective = _lookup(native, native_key)
                if effective is not _MISSING:
                    observed[key] = effective
    return observed or {key: row["default"] for key, row in keys.items() if "default" in row}

def _lock_current():
    import tomllib
    binary = next((path for path in (env.lib_dir() / "bouncer/bouncer", env.ROOT / "bouncer/build/bouncer")
                   if os.access(path, os.X_OK)), None)
    if binary is None:
        return {}
    config_env = {**os.environ, "HYPRBRO_CONFIG": str(env.config_dir()), "HYPRBRO_DECK": str(env.deck_file()),
                  "HYPRBRO_STATE": str(env.state_dir())}
    try:
        dump = subprocess.run([binary, "config"], env=config_env, capture_output=True, text=True, timeout=2)
        return tomllib.loads(dump.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


_MISSING = object()


def _lookup(document, key):
    if isinstance(document, dict) and key in document:
        return document[key]
    for part in key.split(".") if key else ():
        document = document.get(part, _MISSING) if isinstance(document, dict) else _MISSING
    return document


@lru_cache(maxsize=1)
def _mouse_reader():
    # The effect owner matches presets against the entire group. It also resolves
    # inherited Deck choices and old effect names. Read the manifests once per process.
    import runpy
    owner = runpy.run_path(str(env.ROOT / "fluid/lib/mouse.py"))
    return owner["snapshot"], owner["catalog"](), owner["normalize_state"]


def _read_current_values(area_data, *, deck=None, documents=None):
    if documents is None:
        documents = {}

    def read(kind, raw_path, path_key):
        if kind == "deck" and deck is not None:
            return _lookup(deck, path_key)
        overrides = {"$HYPRBRO_CONFIG/bouncer.toml": "BOUNCER_CONFIG",
                     "$HYPRBRO_CONFIG/zone.toml": "ZONE_CONFIG",
                     "$HYPRBRO_CONFIG/arcade.conf": "ARCADE_CONFIG"}
        file_override = os.environ.get(overrides.get(raw_path, ""), "")
        path = Path(file_override or env.expand(raw_path))
        source = kind, path
        if source not in documents:
            documents[source] = _MISSING
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if stat.S_ISREG(info.st_mode) and info.st_size <= 2 * 1024 * 1024:
                        blob = stream.read(2 * 1024 * 1024 + 1)
                        if len(blob) <= 2 * 1024 * 1024:
                            if kind == "text":
                                documents[source] = blob.decode("utf-8").strip()
                            elif kind == "toml":
                                import tomllib
                                documents[source] = tomllib.loads(blob.decode("utf-8"))
                            elif kind == "assignments":
                                documents[source] = dict(re.findall(
                                    r"^[ \t]*([a-z_.]+)[ \t]*=[ \t]*([a-z0-9-]+)[ \t]*(?:#.*)?\r?$", blob.decode("utf-8"), re.M
                                ))
                            else:
                                documents[source] = json.loads(blob)
            except (OSError, ValueError):
                pass
        return _lookup(documents[source], path_key)

    found = {}
    mouse = None
    for key_name, row in area_data["keys"].items():
        if row.get("full_key", "").startswith("mouse."):
            if mouse is None:
                snapshot, catalog, normalize = _mouse_reader()
                st = read("json", "$HYPRBRO_STATE/fluid/mouse.json", "")
                d = read("deck", "$HYPRBRO_DECK", "")
                mouse = snapshot(catalog, normalize(st), d if isinstance(d, dict) else {})
            param = row["full_key"].removeprefix("mouse.")
            if param in mouse:
                found[key_name] = mouse[param]
            continue
        current = row.get("current", {})
        if current.get("kind") == "layers":
            sources = current["sources"]
        elif current.get("kind") == "json":
            sources = [["json", current["path"], current["key"]]]
        else:
            sources = []
        for kind, path, source_key in sources:
            value = read(kind, path, source_key)
            if value is not _MISSING:
                if path == "$HYPRBRO_CONFIG/bruddy.json" and "type" in row:
                    # Like bruddy_settings.settings(), ignore invalid stored choices. Studio's rows
                    # name only the source: its pages hold the choices.
                    if "minimum" in row:
                        value = int(value) if isinstance(value, str) and value.isdigit() else value
                        allowed = range(row["minimum"], row["maximum"] + 1)
                    else:
                        allowed = ("on", "off") if row["type"] == "boolean" else row["values"]
                    if value not in allowed:
                        continue
                # Drop In stores the boot loader's automatic timeout and resolution as null.
                if value is None and row.get("full_key") in ("dropin.limine.timeout", "dropin.limine.resolution"):
                    value = row["default"]
                if current.get("transform") == "sound-enabled" and isinstance(value, str):
                    value = value != "off"
                if isinstance(value, str):
                    kind = row.get("control_type")
                    if kind == "toggle" and value.lower() in BOOLEANS:
                        value = value.lower() in ("on", "yes", "true")
                    elif kind in ("number", "slider"):
                        try:
                            value = int(value) if re.fullmatch(r"-?[0-9]+", value) else float(value)
                        except ValueError:
                            continue
                        if not isfinite(value):
                            continue
                found[key_name] = value
                break
        else:
            if "default" in row:
                found[key_name] = row["default"]
    return found


BACKEND_ALIASES = {"longboard": "deck", "boombox": "sound", "shelf": "bar", "drip": "fx",
                   "dropin": "boot", "fluid": "plasma"}


def _by_shape(index):
    shapes = {}
    for name, area_data in index["areas"].items():
        for row in area_data["keys"].values():
            for verb, template in row["actions"].items():
                for form in [template, *row.get("legacy", {}).get(verb, [])]:
                    target = (BACKEND_ALIASES.get(form[0], form[0]), *form[1:])
                    if target[:2] in (("deck", "ride"), ("deck", "preview")):
                        continue  # Existing launch actions remain natural canonical commands.
                    shapes.setdefault((target[0], len(target)), []).append((target, verb, name, row))
    return shapes


def shortest(argv):
    """Translate real backend argv to the shortest unambiguous verb-first form."""
    if not argv:
        return None
    index, shapes = _tables()
    base = BACKEND_ALIASES.get(argv[0], argv[0])
    argv = (base, *argv[1:])
    if base == "deck" and "--all" in argv[2:]:
        # The scope flag may come before or after the key; the catalog's templates put it last.
        argv = (*(word for word in argv if word != "--all"), "--all")
    result = []
    for target, verb, name, row in shapes.get((base, len(argv)), ()):
        if len(argv) > 1 and target[1] != argv[1] and target[1] != PLACEHOLDER:
            continue  # most differ here
        if any(a != b and b != PLACEHOLDER for a, b in zip(argv, target)):
            continue
        value = argv[target.index(PLACEHOLDER)] if PLACEHOLDER in target else None
        if value is not None:
            value = row["value_aliases"].get(value, value)
            if row["type"] in ("enum", "boolean") and value not in choices(row, verb):
                continue
            if row["type"] in ("number", "integer"):
                try:
                    number = int(value, 10) if row["type"] == "integer" else float(value)
                except (ValueError, OverflowError):
                    continue
                if not isfinite(number) or not row.get("minimum", -float("inf")) <= number <= row.get("maximum", float("inf")):
                    continue
            if target[:2] == ("fx", "set") and "only" in target and value not in row.get("pool", ()):
                continue  # This legacy form only accepts a single concrete effect.
        if value is not None and abbreviated(index, name, value, verb) is row:
            result.append([verb, name, value])
        else:
            result.append([verb, name, row["key"], *([value] if value is not None else [])])
    if len(argv) > 1 and argv[1] == "set" and argv[-1] != "default":
        # A native setter may also implement reset by writing its default.
        # Preserve the caller's explicit choice when both spellings resolve.
        result = [form for form in result if form[0] == "set"] or result
    return min(result, key=lambda form: (len(form), sum(map(len, form)), form)) if result else None
