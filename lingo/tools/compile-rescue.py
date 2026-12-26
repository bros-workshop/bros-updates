#!/usr/bin/env python3
"""Build the read-only usage gate and typo candidates from the checkout."""
import argparse
import ast
import importlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import sys

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "lingo/catalog"
os.environ["HYPRBRO_ROOT"] = str(ROOT)
os.environ.pop("LINGO_CATALOG", None)
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import catalog, complete, values


def literals(path, name):
    for node in ast.parse((ROOT / path).read_text()).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"{path} has no literal assignment for {name}")


def alternatives(words):
    return "|".join(shlex.quote(word) for word in sorted(set(words)))


def static_options(value):
    if value == "@decks":
        return [(p.name if p.is_dir() else p.stem, "built-in deck")
                for p in sorted((ROOT / "longboard/decks").iterdir())
                if (p / "deck.json" if p.is_dir() else p).is_file()
                and (p.is_dir() or p.suffix == ".json")]
    if isinstance(value, list) or value in {
        "@deck-keys", "@drip-open", "@drip-close", "@drip-effects", "@drip-fire",
        "@send-levels", "@dropin-acts", "@dropin-entrance", "@lift-scenarios", "@lift-specs", "@shells",
    } or isinstance(value, str) and value.startswith("@schema:"):
        return values.provide(value)
    return []


def dump(data):
    return "[\n" + ",\n".join(json.dumps(item, ensure_ascii=False) for item in data) + "\n]\n"


def argparse_rules(commands):
    """Compile only parser structures we can check from argv without type coercion."""
    children = {}
    rules = []
    for path, command in commands.items():
        config = command.get("validate", {})
        if len(path) != 1 or config.get("kind") != "argparse" or command.get("planned"):
            continue
        sys.path.insert(0, str(ROOT / config.get("lib", "")))
        try:
            module = importlib.import_module(config["module"])
            parser = getattr(module, config.get("parser", "build_parser"))()
        finally:
            sys.path.pop(0)
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            children[path[0]] = list(action.choices)
            for name, child in action.choices.items():
                rule = argparse_rule((*path, name), child)
                if rule:
                    rules.append((" ".join((*path, name)), rule))
    return children, sorted(rules)


def literal_choices(argument):
    choices = argument.choices
    if (argument.type in (None, str) and isinstance(choices, (tuple, list, set)) and choices
            and all(isinstance(value, str) and "\n" not in value for value in choices)):
        return "\n" + "\n".join(sorted(choices)) + "\n"
    return ""


def argparse_rule(path, parser):
    if parser.prefix_chars != "-" or parser.fromfile_prefix_chars:
        return ""
    lower = upper = 0
    fixed = True
    choices = []
    flag_choices = {}
    options = {0: [], 1: [], "other": []}
    positionals = [arg for arg in parser._actions if not arg.option_strings]
    for arg in parser._actions:
        literals = literal_choices(arg)
        if isinstance(arg, argparse._SubParsersAction):
            return ""
        if arg.option_strings:
            arity = arg.nargs if arg.nargs is not None else 1
            long = [word for word in arg.option_strings if word.startswith("--")]
            options[arity if arity in (0, 1) else "other"].extend(long)
            if arity == 1 and literals:
                flag_choices.update(dict.fromkeys(long, literals))
            if arg.required:
                return ""
            continue
        if arg.nargs is None or isinstance(arg.nargs, int):
            count = arg.nargs or 1
            if fixed and literals:
                choices.extend((index, literals) for index in range(lower, lower + count))
            lower += count
            if upper >= 0:
                upper += count
        elif arg.nargs in ("?", "+", "*"):
            if fixed and literals and arg is positionals[-1] and arg.nargs == "?":
                choices.append((lower, literals))
            fixed = False
            lower += arg.nargs == "+"
            upper = upper + 1 if arg.nargs == "?" and upper >= 0 else -1
        else:
            return ""
    if path == ("deck", "set"):
        # Before LongBoard joins a multiword --deck name, extra words may look positional.
        upper = -1
    body = f"        {shlex.quote(' '.join(path))}) min={lower}; max={upper}; abbrev={int(parser.allow_abbrev)}"
    for name, arity in (("zero", 0), ("one", 1), ("complex", "other")):
        if options[arity]:
            body += f"; {name}={shlex.quote(' '.join(sorted(options[arity])))}"
    for index, allowed in choices:
        body += f"\n            enums[{index}]={shlex.quote(allowed)}"
    for name, allowed in sorted(flag_choices.items()):
        body += f"\n            flag_enums[{shlex.quote(name)}]={shlex.quote(allowed)}"
    return body + " ;;"


def brief(text, fallback="show the command"):
    """Keep command suggestions readable beside their one-line explanation."""
    part = re.split(r" \(|[;—]", text, maxsplit=1)[0].strip()
    if not 3 <= len(part.split()) <= 8:
        return fallback
    return part


def catalog_shapes(commands):
    """Fallback for wrappers. A catalog mismatch here still requires a real failure."""
    by_check = {}
    aliases = {path[0]: cmd.get("aliases", []) for path, cmd in commands.items() if len(path) == 1}
    children = []
    known_options = {}
    for path, cmd in commands.items():
        names = [" ".join([name, *path[1:]]) for name in [path[0], *aliases.get(path[0], [])]]
        if len(path) == 2:
            children.extend(names)
        flags = {flag["name"] for flag in cmd.get("flags", [])}
        if flags:
            known_options.setdefault(alternatives(flags), []).extend(names)
        args = cmd["args"]
        required = sum(not arg.get("optional") for arg in args)
        tests = []
        if required:
            tests.append(f"(( $# < {required} )) && return 0")
        if not any(arg.get("repeat") for arg in args):
            tests.append(f"(( $# > {len(args)} )) && return 0")
        for i, arg in enumerate(args, 1):
            if isinstance(arg.get("values"), list):
                words = [word for word, _ in static_options(arg["values"])]
                if words:
                    tests.append(f'if (( $# >= {i} )); then case "${{{i}}}" in {alternatives(words)}) ;; *) return 0 ;; esac; fi')
            if arg.get("optional") or arg.get("repeat"):
                break
        if tests:
            by_check.setdefault("\n            ".join(tests), []).extend(names)
    # Two for an option the catalog has, one for one it hasn't, nothing for a move that lists none.
    known_options = {f'case "$option" in {options}) return 2 ;; *) return 1 ;; esac': names
                     for options, names in known_options.items()}
    return children, by_check, known_options


TABLES = """# Generated by lingo/tools/compile-rescue.py: what bro knows about the moves that start with {letter}.
bro_rescue_letter={letter}
bro_rescue_known='
{known}'
bro_rescue_rule() {{
    case "$1" in
{rules}
        *) return 1 ;;
    esac
}}
bro_rescue_guard() {{
    case "$move $action${{key:+ $key}}" in
{guards}
    esac
    return 1
}}
bro_rescue_child() {{
    case "$route $1" in {children}) return 0 ;; esac
    return 1
}}
bro_rescue_flag() {{
    case "$route" in
{flags}
    esac
}}
bro_rescue_shape() {{
    case "$route" in
{shapes}
    esac
    return 1
}}
"""


def tables(known, rules, guards, children, flags, shapes):
    """One file for each first letter, so that a command reads what concerns its own move."""
    def arms(checks, letter):
        found = [(alternatives(name for name in names if name[0] == letter), check) for check, names in checks.items()]
        return "\n".join(f"        {names})\n            {check} ;;" for names, check in found if names)

    def own(rows, letter):
        return "\n".join(text for name, text in rows if name[0] == letter)
    letters = sorted({line[0] for line in known} | {name[0] for name, _ in [*rules, *guards]}
                     | {name[0] for checks in (flags, shapes) for names in checks.values() for name in names})
    return {f"rescue/{letter}.bash": TABLES.format(
        letter=letter, known="".join(line + "\n" for line in known if line[0] == letter), rules=own(rules, letter),
        guards=own(guards, letter), children=alternatives(name for name in children if name[0] == letter) or "''",
        flags=arms(flags, letter), shapes=arms(shapes, letter)) for letter in letters}


def generate():
    data = catalog.compile_sources(catalog.sources())
    cat = catalog.Catalog(data)
    commands = {tuple(it["path"].split()): it for it in data["items"] if it["kind"] == "command"}
    settings = {it["key"]: it for it in data["items"] if it["kind"] == "setting"}
    # These parsers have checked subcommand names. Other commands keep their own parser.
    strict = {
        "bar", "boombox", "boot", "border", "cursor", "deck", "fx", "kickflip",
        "lock", "plasma", "rain", "release", "style", "zone",
    }
    parser_children, parser_rules = argparse_rules(commands)
    strict.update(parser_children)
    strict.add("lingo")
    extra_actions = {"cursor": ["flags"], "zone": ["help"],
                     "pin": ["record", "allow"], "crew": ["table", "commit", "register", "unregister"],
                     "arcade": ["grind", "snake", "night", "maze", "night-session", "shatter", "bricks",
                                "brick-breaker", "skate", "versus", "duel", "survivors"]}
    strict.update(("pin", "crew", "arcade"))
    strict = sorted(strict)
    aliases = {p[0]: commands[p].get("aliases", []) for p in commands if len(p) == 1}
    ranges = {}
    candidates = {}
    guards = {}

    def add(argv, description, fallback=None):
        if not argv or any(re.fullmatch(r"<[^<>]+>", word) for word in argv):
            return
        fallback = fallback or f"use the {argv[0]} command"
        for name in [argv[0], *aliases.get(argv[0], [])]:
            candidates.setdefault((name, *argv[1:]), brief(description, fallback))
        builtin = commands.get(tuple(argv), {})
        if builtin.get("handler"):
            for alias in builtin.get("aliases", []):
                candidates.setdefault(tuple(alias.split()), brief(description, fallback))

    def cli_value(value):
        if isinstance(value, str):
            try:
                json.loads(value)
            except ValueError:
                return value
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    def number(prefix, low, high, sample, integer=False, grammar="json"):
        add((*prefix, str(sample)), f"{'whole number' if integer else 'number'} from {low} to {high}")
        for name in [prefix[0], *aliases.get(prefix[0], [])]:
            ranges[(name, *prefix[1:])] = (low, high, integer)
        guards[prefix] = [f'bro_rescue_number "${{2-}}" {low} {high} {int(integer)} {grammar} && return 0']

    def enum(prefix, choices, check=False, json_value=False):
        for value in choices:
            topic = {"lock": "lock", "boombox": "sound", "fx": "window", "kickflip": "cube", "bar": "bar"}[prefix[0]]
            key = prefix[-1].replace("_", " ")
            action = prefix[1]
            desc = f"{action} {value} for {key} effects" if action in ("add", "remove") else f"set the {topic} {key} to {value}"
            add((*prefix, value), desc)
        if check:
            check_value = "${2-}"
            # JSON string literals and surrounding JSON whitespace are interpreted by the component.
            if json_value:
                guards[prefix] = [r'case "${2-}" in *\"*|*[[:space:]]*) return 1 ;; esac']
            guards.setdefault(prefix, []).append(
                f'case "{check_value}" in {alternatives(choices)}) ;; *) return 0 ;; esac')

    for direction, description in (("up", "make the CRT effect stronger"), ("down", "make the CRT effect gentler")):
        add(("lock", "crt", direction), description)
    for size, description in (("32", "use a smaller 32 pixel cursor"),
                              ("48", "use the standard 48 pixel cursor"),
                              ("64", "use a larger 64 pixel cursor")):
        add(("cursor", "size", size), description)
    add(("cursor", "stance", "goofy"), "use a left-handed cursor")
    add(("cursor", "stance", "regular"), "use a right-handed cursor")

    for path, command in commands.items():
        if command.get("hidden") or command.get("planned"):
            continue
        desc = command.get("summary", "")
        args = command["args"]
        forms = [(path, desc)]
        if path == ("privacy", "set"):
            # Plugin modes and the other six switches have different value sets.
            for key, setting in settings.items():
                if not key.startswith("privacy."):
                    continue
                prefix = tuple(shlex.split(setting["command"]))
                if prefix[:2] != path:
                    raise ValueError(f"unexpected Privacy command for {key}")
                for value, _ in static_options(setting["values"]):
                    add((*prefix, value), f"set {' '.join(prefix[2:])} to {value}")
        elif path not in {("fx", "add"), ("fx", "remove"), ("boombox", "try")}:
            for arg in args:
                options = static_options(arg.get("values"))
                expanded = [(form + (word,), brief(info, detail))
                            for form, detail in forms for word, info in options]
                forms = expanded + forms if arg.get("optional") else expanded
            for form, detail in forms:
                add(form, detail)
                if len(path) == 2 and path[1] in parser_children.get(path[0], ()):
                    for flag in command["flags"]:
                        options = flag.get("values")
                        if isinstance(options, list):
                            for word, info in static_options(options):
                                add((*form, flag["name"], word), brief(info, flag.get("summary", detail)))
        for example, summary in command.get("examples", []):
            words = tuple(shlex.split(example))
            if words and words[0] == "bro":
                add(words[1:], summary)

    # Boot accepts free-form values for some settings. Its named splash and
    # entrance choices still need concrete targets for spoken repairs.
    boot_slots = {"bootact": "splash", "entrance": "entrance"}
    for slot in data["items"]:
        if slot["kind"] == "slot" and slot["name"] in boot_slots:
            key = boot_slots[slot["name"]]
            for word, _ in static_options(slot["values"]):
                add(("boot", "set", key, word), f"set the boot {key} to {word}")

    lock_src = (ROOT / "bouncer/src/config.c").read_text()
    lock_map = lock_src.split("DECK_MAP[] = {", 1)[1].split("};", 1)[0]
    lock_aliases = lock_src.split("config_canonical_key(const char *key)", 1)[1].split("};", 1)[0]
    lock_pairs = dict(re.findall(r'\{"([\w-]+)", "([\w.]+)"\}', lock_map + lock_aliases))
    # The shell wrapper also handles aggregate options outside the native config table.
    for key, _ in static_options(commands["lock", "set"]["args"][0].get("values")):
        lock_pairs.setdefault(key, key)
    for key in (key for key in lock_pairs if "-" not in key):
        add(("lock", "get", key), f"read the lock {key.replace('_', ' ')} setting")
    lock_settings = {key.split(".", 1)[1]: setting for key, setting in settings.items()
                     if key.startswith("bouncer.")}
    by_canonical = {canonical: lock_settings[key] for key, canonical in lock_pairs.items()
                    if key in lock_settings}
    for key, canonical in lock_pairs.items():
        options = static_options(lock_settings.get(key, by_canonical.get(canonical, {})).get("values"))
        if options:
            enum(("lock", "set", key), [word for word, _ in options])
    # The config library accepts arbitrary paths for specific options and alternate encodings.
    # Validate two common literal domains when a single plain word is supplied.
    lock_scenes = [word for word, _ in static_options(settings["bouncer.background"]["values"])]
    enum(("lock", "set", "background"), lock_scenes)
    background = alternatives([*lock_scenes, "none"])
    guards["lock", "set", "background"] = [
        """case "${2,,}" in """ + background + """|*/*|*.*|*\\\"*|*[[:space:]]*) ;; *) return 0 ;; esac"""
    ]
    enum(("lock", "set", "crt"), ["off", "subtle", "medium", "full"], check=False)
    guards["lock", "set", "crt"] = [
        """case "${2,,}" in off|subtle|medium|full|*\\\"*|*[[:space:]]*) ;; *) return 0 ;; esac"""
    ]

    fx_effects = literals("drip/settings.py", "EFFECTS")
    fx_open_aliases = literals("drip/settings.py", "OPEN_ALIASES")
    fx_close_aliases = literals("drip/settings.py", "CLOSE_ALIASES")
    fx_defaults = literals("drip/settings.py", "DEFAULTS")
    # RANGES contains int/float names. Read only its numeric fields.
    ranges_text = (ROOT / "drip/settings.py").read_text().split("RANGES = ", 1)[1].split("\n\n", 1)[0]
    for key, lo, hi, kind in re.findall(r'"(\w+)": \(([-.\d]+), ([-.\d]+), (int|float)\)', ranges_text):
        low, high = float(lo), float(hi)
        if kind == "int":
            low, high = int(low), int(high)
        number(("fx", "set", key), low, high, fx_defaults[key], kind == "int")
    force_prefix = ("fx", "set", "shatter_force")
    force_presets = list(literals("drip/settings.py", "SHATTER_FORCE"))
    enum(force_prefix, force_presets)
    force_json = [json.dumps(preset) for preset in force_presets]
    guards[force_prefix].insert(0, f'case "${{2-}}" in {alternatives(force_presets + force_json)}) return 1 ;; esac')
    for key in literals("drip/settings.py", "BOOLEANS"):
        enum(("fx", "set", key), ["true", "false"], check=True, json_value=True)
    enum(("fx", "set", "fire"), [word for word, _ in values.drip_fire()], check=True, json_value=True)
    for key, effects in fx_effects.items():
        choices = (*effects, "shuffle", "random", "none", "off")
        enum(("fx", "set", key), choices)
        effect_aliases = ["glitch", *fx_close_aliases] if key == "close" else list(fx_open_aliases)
        extra = "".join("|" + alias for alias in effect_aliases)
        guards["fx", "set", key] = [
            f'case "${{2-}}" in {alternatives(choices)}{extra}|*\\\"*|*\\[*|*\\|*|*[[:space:]]*) ;; *) return 0 ;; esac']
        for mode in ("add", "remove"):
            prefix = ("fx", mode, key)
            enum(prefix, effects, check=True, json_value=True)
            accepted_aliases = ["glitch"] if key == "close" else list(fx_open_aliases)
            guard_aliases = "".join(alias + "|" for alias in accepted_aliases)
            guards[prefix][-1] = guards[prefix][-1].replace(" in ", " in " + guard_aliases, 1)

    for key, choices in literals("kickflip/settings.py", "CHOICES").items():
        enum(("kickflip", "set", key), choices, check=True, json_value=True)
    for key in literals("kickflip/settings.py", "BOOLEANS"):
        enum(("kickflip", "set", key), ["true", "false"], check=True, json_value=True)
    for key, (sample, low, high) in literals("kickflip/settings.py", "NUMBERS").items():
        number(("kickflip", "set", key), low, high, sample, key == "hold_fingers")

    for key, high in literals("zone/lib/timings.py", "LIMITS").items():
        for profile in ("ac", "battery"):
            number(("zone", "set", f"{profile}.{key}"), 0, high, 300, grammar="decimal")

    number(("boombox", "set", "volume"), 0, 100, 20, True, "volume")
    for key, _ in static_options(commands["boombox", "set"]["args"][0].get("values")):
        if key not in ("volume", "pack", "login_chime", "welcome_chime") and not key.startswith(("sound-", "custom-")):
            enum(("boombox", "set", key), ["on", "off", "default"])
    guards["boombox", "set", "enabled"] = [
        'case "${2-}" in on|off|true|false|default) ;; *) return 0 ;; esac'
    ]

    packs = literals("boombox/events.py", "PACKS")
    for key in (*packs, "off", "default"):
        description = {"off": "turn off desktop sounds", "default": "restore the deck sound pack"}
        fallback = description.get(key, f"switch to the {key} sound pack")
        add(("boombox", "set", "pack", key), packs.get(key, fallback), fallback)
    add(("boombox", "set", "volume", "default"), "restore the default sound volume")
    add(("deck", "ride", "current"), "reapply the riding deck")
    for key, _ in values.deck_keys():
        entry = values.schema_node(key)
        if key in ("opt_in", "name", "extends") or key.startswith(("opt_in.", "_")):
            continue
        samples = entry.get("enum", [])
        if not samples and "default" in entry:
            samples = [entry["default"]]
        desc = f"set the {key.replace('_', ' ').replace('.', ' ')} option"
        for sample in samples:
            add(("deck", "set", key, cli_value(sample)), desc)
    for pack in packs:
        add(("boombox", "try", "pack", pack), f"audition the {pack} sound pack")
    for word, _ in static_options(commands["boombox", "try"]["args"][0].get("values")):
        if word not in ("pack", "login_chime", "welcome_chime") and not word.startswith("sound-"):
            add(("boombox", "try", word), f"audition the {word} sound cue")
    shelf_defaults = runpy.run_path(str(ROOT / "topshelf/tools/gen-noctalia.py"))["DEFAULT_TS"]
    for full_key, info in settings.items():
        key = full_key.removeprefix("topshelf.")
        if full_key == key or key not in shelf_defaults:
            continue
        choices = [word for word, _ in static_options(info.get("values"))]
        if isinstance(shelf_defaults[key], bool):
            choices = ["true", "false"]
        if choices:
            if shelf_defaults[key] is None and "null" not in choices:
                choices.append("null")
            prefix = ("bar", "set", key)
            enum(prefix, choices)
            guards[prefix] = [f'bro_bad_shelf_value "${{2-}}" {shlex.join(choices)} && return 0']
    look_aliases = literals("fit/cursors/looks.py", "ALIASES")
    looks = literals("fit/cursors/looks.py", "LOOKS")
    for key, canonical in look_aliases.items():
        add(("cursor", "set", key), looks[canonical]["blurb"], f"use the {canonical} cursor look")
    for key in ("soft", "sharp"):
        add(("cursor", "set", key), f"use the {key} cursor style")
    number(("cursor", "size"), 16, 128, 48, True, "digits")
    del guards["cursor", "size"]

    child_paths, shapes, flags = catalog_shapes(commands)
    replacements = {
        "NATIVE_BUILTINS": "\n".join(
            f'        {shlex.quote(path)}) [[ $# == 1 || ( $# == 2 && ( "$2" == -h || "$2" == --help ) ) ]] && return 1; return 0 ;;'
            for path in cat.builtin_paths if len(path.split()) == 2 and path.split()[0] in strict
        ),
        "STRICT_ALIASES": "\n".join(
            f"        {alternatives(aliases[name])}) move={name} ;;" for name in strict if aliases[name]
        ),
        "STRICT_MOVES": alternatives(strict),
        "KNOWN_ACTIONS": "\n".join(
            f"        {name}) case \"$action\" in "
            + alternatives(parser_children.get(name) or [
                *[p[1] for p in commands if len(p) == 2 and p[0] == name], *extra_actions.get(name, []),
            ])
            + ") ;; *) return 0 ;; esac ;;"
            for name in strict
        ),
        "SHELF_KEYS": alternatives(shelf_defaults),
        **{
            f"FX_{verb.upper()}_KEYS": alternatives(
                word for word, _ in static_options(commands["fx", verb]["args"][0]["values"])
            )
            for verb in ("get", "set", "unset")
        },
        "ONLY_OPEN": alternatives([*fx_effects["open"], *fx_open_aliases]),
        "ONLY_CLOSE": alternatives([*fx_effects["close"], "glitch", *fx_close_aliases]),
        "KICKFLIP_KEYS": alternatives(p[2] for p in guards if p[:2] == ("kickflip", "set")),
        "ZONE_KEYS": alternatives(p[2] for p in guards if p[:2] == ("zone", "set")),
        "SOUND_KEYS": alternatives(word for word, _ in static_options(commands["boombox", "set"]["args"][0].get("values"))),
        "SOUND_EVENTS": alternatives(word for word, _ in static_options(commands["boombox", "try"]["args"][0].get("values"))
                                     if word != "pack"),
        "BUILTIN_PACKS": alternatives(packs),
        "LOCK_KEYS": alternatives(key.replace("-", "_") for key in lock_pairs),
        "CURSOR_LOOKS": alternatives([*literals("fit/cursors/looks.py", "ORDER"),
                                     *look_aliases,
                                     "soft", "sharp", "deck-default", "deck default", "the deck",
                                     "default-deck", "pairing", "deck-pick"]),
    }
    guards = [(" ".join(prefix), f"        {shlex.quote(' '.join(prefix))})\n"
               + "\n".join("            " + line for line in body) + "\n            ;;")
              for prefix, body in sorted(guards.items())]
    # Membership is byte-exact. Restrict this shortcut to words with no separator
    # or shell syntax and keep other inputs on the full grammar path.
    known = [" ".join(argv) for argv in sorted(candidates) if all(re.fullmatch(r"[A-Za-z0-9_.+-]+", word) for word in argv)]
    template = (ROOT / "lingo/tools/rescue.bash.in").read_text()
    guard = re.sub(r"%([A-Z_]+)%", lambda match: replacements[match[1]], template)
    slot_aliases = {item["name"]: values.slot_synonyms(item.get("synonyms")) for item in data["items"] if item["kind"] == "slot"}
    synonyms = set()
    for phrase in data["items"]:
        if phrase["kind"] != "phrase":
            continue
        words = tuple(word for word in shlex.split(phrase["run"]) if word != "--all")  # scope is not part of the move
        if not words or not re.fullmatch(r"\{\w+\}", words[-1]):
            continue
        for spoken, value in slot_aliases.get(words[-1][1:-1], {}).items():
            for move in [words[0], *aliases.get(words[0], [])]:
                target = (move, *words[1:-1], value)
                if target in candidates:
                    synonyms.add((spoken, target))
    return {
        "rescue-builtins.bash": complete.builtin_dispatch(cat),
        **tables(known, parser_rules, guards, child_paths, flags, shapes),
        "rescue-synonyms.json": dump(sorted(synonyms)),
        "rescue.bash": "# Generated by lingo/tools/compile-rescue.py.\n" + guard,
        "rescue.json": dump((argv, desc) for argv, desc in sorted(candidates.items())),
        "rescue-numeric.json": dump((argv, *bounds) for argv, bounds in sorted(ranges.items())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check that generated files are up to date")
    args = parser.parse_args()
    stale = []
    for name, content in generate().items():
        path = CATALOG / name
        if args.check:
            if not path.exists() or path.read_text() != content:
                stale.append(name)
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(content)
    if stale:
        sys.exit(f"Regenerate with lingo/tools/compile-rescue.py: {', '.join(stale)}")


if __name__ == "__main__":
    main()
