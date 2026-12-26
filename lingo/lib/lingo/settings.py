"""Resolve friendly setting words before invoking exactly one existing component."""
import json
import math
import os
import re
import shlex
import sys

from . import env, setting_catalog as sc

VERBS = {"set", "get", "reset", "try", "list"}
WRITES_VALUE = {"set", "try"}


def norm(word):
    return re.sub(r"[._\s-]+", " ", word.casefold()).strip()


def available(row, verb):
    return (verb == "list" or verb in row["actions"]
            or verb == "get" and row.get("current"))


def keys(area, verb):
    return [r for r in area["keys"].values() if available(r, verb)]


def key_matches(rows, words):
    """Prefer exact public keys, then aliases, then unambiguous last path segments."""
    for length in range(len(words), 0, -1):
        text = norm(" ".join(words[:length]))
        if not text:
            continue
        for names in (lambda r: [r["key"]], lambda r: r["aliases"],
                      lambda r: [r["key"].rsplit(".", 1)[-1]]):
            hits = [row for row in rows if text in map(norm, names(row))]
            if hits:
                return hits, length
    return [], 0


def value_for(row, value, verb="set"):
    if not value:
        return None
    if row.get("full_key") == "welcome.guide":
        value = env.products.guide_value(value)
    if row["type"] in ("enum", "boolean"):
        if row.get("value_labels"):
            value = norm(value)
        alias = row["value_aliases"].get(value, value)
        return next((v for v in sc.choices(row, verb) if norm(v) == norm(alias)), None)
    if row["type"] in ("integer", "number"):
        value = row["value_aliases"].get(value, value)
        try:
            number = int(value, 10) if row["type"] == "integer" else float(value)
            if math.isfinite(number) and row.get("minimum", -math.inf) <= number <= row.get("maximum", math.inf):
                return value
        except (ValueError, OverflowError):
            pass
        return None
    return value


def label(row):
    return row.get("summary") or "change the " + row["key"].replace("-", " ").replace(".", " ") + " setting"


def short(verb, name, row, value):
    if sc.abbreviated(sc.load(), name, value, verb) is row:
        return [verb, name, value]
    return [verb, name, row["key"], value]


def description(row, verb, name):
    name = env.products.DESKTOP_PET + "'s" if name == env.products.PET_COMMAND else "the " + name
    return ("preview" if verb == "try" else verb) + " " + name + " " + row["key"].replace(".", " ").replace("-", " ")


def value_text(value):
    if isinstance(value, (list, dict, bool)):
        return json.dumps(value, ensure_ascii=False)
    from .rescue import visible
    return visible(str(value)) if value is not None else "unavailable"


def menu(verb, name=None, row=None):
    title, options = _menu(verb, name, row)
    pet = env.products.DESKTOP_PET.lower()
    guide = env.products.TUTORIAL_GUIDE.lower()

    def display(text):
        if name == "welcome" and (row is None or row["key"] == "guide"):
            return text.replace("lilbro", guide)
        if name == env.products.PET_COMMAND:
            return text.replace(env.products.PET_COMMAND, pet).replace("screen-awareness", "screen awareness")
        if text == env.products.PET_COMMAND:
            return pet
        if name == "sound" and (text.startswith("pet ") or row and row["key"].startswith("pet ")):
            return re.sub(r"\bpet\b", pet, text)
        return text

    return display(title), [(key, display(label)) for key, label in options]


def _menu(verb, name=None, row=None):
    index = sc.load()
    if name is None:
        areas = [area for area, data in index["areas"].items() if keys(data, verb)]
        return f"bro {verb} — pick an area", [(a, a) for a in areas]
    data = index["areas"][name]
    if name == "boot" and verb == "reset":
        # Read effective values and the result of removing the local layer together.
        sys.path.insert(0, str(env.ROOT))
        try:
            from dropin.lib.settings import reset_info, settings
        finally:
            sys.path.pop(0)
        info = reset_info(settings())

        def reset_line(item):
            target = info[item["full_key"]]
            key = norm(item["key"])
            if key == "plymouth":
                key = "splash"
            current, value = map(value_text, (target["current"], target["target"]))
            source = value_text(target["origin"])
            if target["overridden"]:
                change = f"{current} (yours) → {value}"
            else:
                change = f"Using {value}"
            return f"bro reset boot {key}  ·  {change} ({source})"
        if row is not None:
            return reset_line(row), []
        return "bro reset boot — pick a setting", [(r, reset_line(r)) for r in keys(data, verb)]
    currents = sc.current_values(name, data)
    if row is None:
        options = []
        for r in keys(data, verb):
            vals = sc.choices(r, verb)
            current = currents.get(r["key"])
            value = vals[0] if vals else None
            if value is None and current is not None:
                value = value_for(r, value_text(current), verb)
            if value is None and r["type"] in ("integer", "number"):
                value = str(r.get("minimum", 1))
            if verb in WRITES_VALUE and value is not None:
                example = short(verb, name, r, value)
            else:
                example = [verb, name, r["key"]]
                if verb in WRITES_VALUE:
                    example.append("<value>")
            command = shlex.join(example).replace("'<value>'", "<value>")
            display = value_text(current)
            display = r.get("value_labels", {}).get(display, display)
            options.append((r, f"{r['key']}  ·  {display} now  ·  bro {command}"))
        if not options:
            return f"bro {verb} {name} — no settings here for this move", []
        return f"bro {verb} {name} — pick a setting", options
    title = f"bro {verb} {name} {row['key']}"
    vals = sc.choices(row, verb)
    if vals:
        current = value_text(currents.get(row["key"]))
        aliases = row["value_aliases"]
        current = aliases.get(current, current).casefold()
        labels = row.get("value_labels", {})
        return title, [(v, labels.get(v, v) + ("  ·  current" if aliases.get(v, v).casefold() == current else ""))
                       for v in vals]
    shape = {"integer": "a whole number", "number": "a number", "string": "text", "json": "a value"}.get(row["type"], "a choice")
    if "minimum" in row and "maximum" in row:
        shape += f" from {row['minimum']} to {row['maximum']}"
    current = value_text(currents.get(row["key"]))
    return title + " — " + shape + "  ·  " + row.get("value_labels", {}).get(current, current) + " now", []


def describe(verb, name=None, row=None):
    title, opts = menu(verb, name, row)
    return [title] + [f"  {i}. {label}" for i, (_, label) in enumerate(opts, 1)]


def teach(verb, name=None, row=None):
    from .picker import pick
    while True:
        title, opts = menu(verb, name, row)
        choice = pick(title, [label for _, label in opts])
        if choice is None:
            return 0
        item = opts[choice][0]
        if name is None:
            name = item
        elif row is None:
            row = item
            if verb in ("get", "reset"):
                return read_or_execute(name, row, verb)
        elif verb in WRITES_VALUE:
            return execute(row, verb, item)
        else:
            return 0


def read_or_execute(name, row, verb):
    if verb == "get" and "get" not in row["actions"]:
        if row.get("current", {}).get("sources") == [["deck", "$HYPRBRO_DECK", row["full_key"]]]:
            # LongBoard can hold saved overrides newer than the resolved deck file.
            sys.path.insert(0, str(env.ROOT / "longboard/lib"))
            from longboard import cli, deck
            active = cli.riding_now() or cli.default_deck()
            effective = deck.resolve(active)
            observed = sc._read_current_values({"keys": {row["key"]: row}}, deck=effective)
            print(value_text(observed.get(row["key"])))
            cli._say_source(active, row["full_key"])
            return 0
        print(value_text(sc.current_values(name, sc.load()["areas"][name]).get(row["key"])))
        return 0
    return execute(row, verb)


def repair(words, prefix, message, candidates):
    from .rescue import present
    options = {}
    for argv, desc in candidates:
        options.setdefault(tuple(argv), " ".join(desc.split()[:8]))
        if len(options) == 6:
            break
    present(words, prefix, message, options)
    return 64


def quoted(word):
    from .rescue import visible
    return "“" + visible(word) + "”"


def cli(verb, argv):
    try:
        return resolve(verb, argv)
    except BrokenPipeError:
        return 0
    except Exception as exc:
        from .misses import internal_error
        internal_error("setting lookup", exc)
        print(f"Couldn't read those settings, bro. See bro help {verb}.", file=sys.stderr)
        return 64


def resolve(verb, argv):
    from .rescue import similarity
    index = sc.load()
    spoken_argv = argv
    argv = env.products.setting_args(argv)
    words = [verb, *argv]
    if argv and argv[-1] in ("--help", "-h"):
        print("\n".join(help_lines([verb, *argv[:-1]])))
        return 0
    if not argv:
        return teach(verb)
    name = sc.area(index, argv[0])
    if name is None:
        from .say import try_sentence
        status = try_sentence(verb, spoken_argv, allow_bare_slot=verb == "get")
        if status is not None:
            return status
        found = []
        for area, data in index["areas"].items():
            if not keys(data, verb):
                continue
            dist = min(similarity(argv[0], alias) for alias in [area, *data["aliases"]])
            vals = argv[1:]
            if vals and verb in WRITES_VALUE:
                matches, used = key_matches(keys(data, verb), vals)
                if len(matches) == 1 and used == len(vals) - 1:
                    v = value_for(matches[0], vals[-1], verb)
                    if v is not None:
                        found.append((dist, short(verb, area, matches[0], v), label(matches[0])))
                if len(vals) == 1:
                    r = sc.abbreviated(index, area, vals[0], verb)
                    if r:
                        found.append((dist, short(verb, area, r, vals[0]), label(r)))
            if dist <= 1.12:
                found.append((dist + 2, [verb, area], "show settings for " + area))
        return repair(words, [verb], f"Lost me at {quoted(argv[0])}, bro.",
                      [(cmd, d) for _, cmd, d in sorted(found)])
    rows = keys(index["areas"][name], verb)
    rest = argv[1:]
    prefix = [verb, name]
    if not rest:
        return teach(verb, name)
    hits, used = key_matches(rows, rest)
    if len(rest) > 1 and argv != spoken_argv and (name, hits[:1]) == ("welcome", [index["areas"]["welcome"]["keys"].get("guide")]):
        # `bro set bruddy height 72`: the guide has no height, the desktop pet does.
        pet = env.products.PET_COMMAND
        theirs, depth = key_matches(keys(index["areas"].get(pet, {"keys": {}}), verb), rest[1:])
        if len(theirs) == 1:
            value = value_for(theirs[0], " ".join(rest[1 + depth:]), verb)
            form = short(verb, pet, theirs[0], value) if value is not None else [verb, pet, theirs[0]["key"]]
            return repair(words, prefix, f"{env.products.TUTORIAL_GUIDE} is your tutorial guide. That setting is {env.products.DESKTOP_PET}'s.",
                          [(form, label(theirs[0]))])
    if verb in WRITES_VALUE and len(rest) == 1:
        value = rest[0]
        simple = sc.abbreviated(index, name, value, verb)
        if simple:
            return execute(simple, verb, value_for(simple, value, verb))
        if name == env.products.PET_COMMAND and value in ("on", "off"):
            # Three of his settings are switches. On its own, the word means him.
            return execute(index["areas"][name]["keys"]["enabled"], verb, value)
        if not hits:
            tied = [(r, value_for(r, value, verb)) for r in rows if r["type"] in ("enum", "boolean", "integer", "number")]
            tied = [(r, v) for r, v in tied if v is not None]
            if tied:
                return repair(words, prefix, f"Close, bro. {quoted(value)} needs a key in front.",
                              [([verb, name, r["key"], v], description(r, verb, name)) for r, v in tied])
    if verb in WRITES_VALUE and not hits and len(rest) > 1:
        # A value that needs no key, said in several words: "set screensaver night market", "... to plasma".
        spoken = rest[1:] if rest[0] in ("to", "as", "=") else rest
        value = " ".join(spoken)
        simple = sc.abbreviated(index, name, value, verb)
        if simple:
            return execute(simple, verb, value_for(simple, value, verb))
    if len(hits) > 1:
        val = rest[used:]
        candidates = []
        for r in hits:
            if not val:
                candidates.append((prefix + [r["key"]], description(r, verb, name)))
            elif len(val) == 1 and verb in WRITES_VALUE and (v := value_for(r, val[0], verb)) is not None:
                candidates.append((prefix + [r["key"], v], description(r, verb, name)))
        return repair(words, prefix, f"Close, bro. Which {quoted(' '.join(rest[:used]))}?", candidates)
    if hits:
        row = hits[0]
        operands = rest[used:]
        if verb in WRITES_VALUE and len(operands) > 1:
            # Natural forms: "set mouse effect to deck default" = "set mouse effect deck-default". Skip a linking
            # word, then read the remaining words as one value (multi-word names and synonyms are value aliases).
            spoken = operands[1:] if operands[0] in ("to", "as", "at", "=") else operands
            for joined in (" ".join(spoken), "-".join(spoken), "".join(spoken)):
                if value_for(row, joined, verb) is not None:
                    operands = [joined]
                    break
            else:
                if len(spoken) < len(operands):
                    operands = spoken
        if not operands:
            if verb in ("list", "set", "try"):
                return teach(verb, name, row)
            return read_or_execute(name, row, verb)
        if len(operands) == 1 and verb in WRITES_VALUE:
            value = value_for(row, operands[0], verb)
            if value is not None:
                return execute(row, verb, value)
        if len(operands) > 1 and verb in WRITES_VALUE:
            accepted = value_for(row, operands[0], verb)
            if accepted is not None:
                cmd = short(verb, name, row, accepted)
                return repair(words, prefix + [row["key"]], f"Close, bro. {quoted(operands[1])} is one word too many.",
                              [(cmd, description(row, verb, name))])
        choices = sorted(sc.choices(row, verb), key=lambda v: similarity(operands[0], v))
        prefix += [row["key"]]
        candidates = [(short(verb, name, row, v), description(row, verb, name)) for v in choices] if verb in WRITES_VALUE else []
        return repair(words, prefix, f"So close. {quoted(operands[0])} doesn't fit {row['key']}.",
                      candidates or [(prefix, description(row, verb, name) if verb in ("get", "reset") else "show this setting")])
    # Recognize out-of-order values, misspelled keys and value-only typos.
    found = []
    for r in rows:
        cmd = prefix + [r["key"]]
        dist = min(similarity(rest[0], k) for k in [r["key"], *r["aliases"]])
        if dist <= 1.12:
            if len(rest) == 2 and verb in WRITES_VALUE and (v := value_for(r, rest[1], verb)) is not None:
                found.append((dist, short(verb, name, r, v), description(r, verb, name)))
            else:
                action = description(r, verb, name) if verb in ("get", "reset") else "show the " + r["key"] + " setting"
                found.append((dist + 1, cmd, action))
        if verb not in WRITES_VALUE:
            continue
        if len(rest) >= 2 and key_matches([r], rest[1:]) == ([r], len(rest)-1):
            v = value_for(r, rest[0], verb)
            if v is not None:
                found.append((0, short(verb, name, r, v), description(r, verb, name)))
        if len(rest) == 1 and r["type"] == "enum":
            for value in sc.choices(r, verb):
                dist = similarity(rest[0], value)
                if dist <= 1.12:
                    found.append((dist, short(verb, name, r, value), description(r, verb, name)))
    if not any(score < .56 for score, _, _ in found) and len(rest) == 1 and verb in WRITES_VALUE:
        for area in index["areas"]:
            row = sc.abbreviated(index, area, rest[0], verb)
            if row:
                found.append((0, short(verb, area, row, rest[0]), description(row, verb, area)))
    if not found or verb not in WRITES_VALUE:
        from .say import try_sentence
        status = try_sentence(verb, spoken_argv)
        if status is not None:
            return status
    message = f"Lost me at {quoted(rest[0])}, bro."
    if found:
        score, top, _ = min(found)
        if len(rest) > 1 and score == 0:
            message = f"Right words, bro. Put {quoted(rest[0])} after the key."
        elif top[1] != name:
            message = f"Close, bro. {quoted(rest[0])} belongs under {top[1]}."
        else:
            message = f"Close, bro. Try a different word for {quoted(rest[0])}."
    return repair(words, prefix, message, [(cmd, desc) for _, cmd, desc in sorted(found)])


def execute(row, verb, value=None):
    argv = sc.argv_for(row, verb, value)
    bro = str(env.ROOT / "bin/bro")
    os.execv(bro, [bro, *argv])


def completions(words, cur):
    index = sc.load()
    words = [words[0], *env.products.setting_args(words[1:])]
    verb = words[0]
    name = sc.area(index, words[1]) if len(words) > 1 else None
    pet = env.products.DESKTOP_PET.lower().split()
    if len(words) == 1:
        options = [(pet[0], "settings for " + env.products.DESKTOP_PET) if n == env.products.PET_COMMAND else (n, "settings for " + n)
                   for n, a in index["areas"].items() if keys(a, verb)]
    elif not name and len(words) <= len(pet) and words[1:] == pet[:len(words)-1]:
        options = [(pet[len(words)-1], "settings for " + env.products.DESKTOP_PET)]
    elif not name:
        options = []
    else:
        rows = keys(index["areas"][name], verb)
        hits, depth = key_matches(rows, words[2:])
        if hits and len(words) == 2 + depth and verb in WRITES_VALUE:
            options = [(v, label(r)) for r in hits for v in sc.choices(r, verb)]
        elif len(words) == 2:
            options = [(r["key"], label(r)) for r in rows]
            if verb in WRITES_VALUE:
                options += [(v, label(r)) for r in rows for v in sc.choices(r, verb)
                            if sc.abbreviated(index, name, v, verb) is r]
        else:
            options = []
    if name == "welcome":
        options = [(env.products.TUTORIAL_GUIDE.lower() if w == "lilbro" else w, d) for w, d in options]
    elif name == env.products.PET_COMMAND:
        options = [(w.replace("-", " "), d) for w, d in options]
    elif name == "sound":
        options = [(w.replace("pet ", " ".join(pet) + " ", 1) if w.startswith("pet ") else w, d)
                   for w, d in options]
    return [(w, d, "value") for w, d in dict(options).items() if w.startswith(cur)]



def help_lines(words):
    index = sc.load()
    words = [words[0], *env.products.setting_args(words[1:])]
    verb = words[0]
    name = sc.area(index, words[1]) if len(words) > 1 else None
    rows = keys(index["areas"][name], verb) if name else []
    hits, _ = key_matches(rows, words[2:])
    row = hits[0] if len(hits) == 1 else None
    if not hits and name and verb in WRITES_VALUE and len(words) == 3:
        row = sc.abbreviated(index, name, words[2], verb)
    return describe(verb, name, row)

def packed(text):
    try:
        words = shlex.split(text)
    except ValueError:
        from .rescue import offer
        return offer([text], sentence=True)
    return cli(words[0], words[1:])
