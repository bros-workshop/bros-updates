"""Precompute the verb-first settings grammar for both interactive shells."""
from collections import defaultdict
from functools import lru_cache
import math
import re

from . import setting_catalog as sc, settings
from .env import products


@lru_cache(maxsize=1)
def rules():
    index = sc.load()
    area_aliases = {}
    keys = {}
    short_candidates = defaultdict(set)
    domains = {}
    for area, data in index["areas"].items():
        area_aliases.update((alias, area) for alias in (area, *data["aliases"]))
        for verb in sorted(settings.VERBS):
            canonical, alternate, suffix = (defaultdict(set) for _ in range(3))
            for row in settings.keys(data, verb):
                name = row["key"]
                key = f"{verb} {area} {name}"
                canonical[settings.norm(name)].add(key)
                suffix[settings.norm(name.rsplit(".", 1)[-1])].add(key)
                for alias in row["aliases"]:
                    alternate[settings.norm(alias)].add(key)
                if verb not in settings.WRITES_VALUE:
                    continue
                options = sc.choices(row, verb)
                aliases = {alias for alias, target in row["value_aliases"].items() if target in options}
                domains[key] = (row["type"], row.get("minimum"), row.get("maximum"),
                                tuple(sorted(set(map(settings.norm, options)))), tuple(sorted(aliases)))
                if sc._abbreviatable_row(row, verb):
                    for value in (*options, *aliases):
                        if sc._abbreviatable_word(value) and sc.words(value) not in data["keys"]:
                            short_candidates[verb, area, value].add(key)
            for name in canonical.keys() | alternate.keys() | suffix.keys():
                possible = canonical.get(name) or alternate.get(name) or suffix[name]
                if len(possible) == 1:
                    keys[f"{verb} {area} {name}"] = next(iter(possible))
    shorts = {tokens for tokens, candidates in short_candidates.items() if len(candidates) == 1}
    shorts |= {("set", products.PET_COMMAND, value) for value in ("on", "off")}
    return area_aliases, keys, shorts, domains


def recognized(words):
    """True/False for setting invocations. None lets unknown areas reach sentence grammar."""
    verb, *argv = words
    argv = products.setting_args(argv)
    if not argv or argv in (["-h"], ["--help"]):
        return True
    area_aliases, keys, shorts, domains = rules()
    area = area_aliases.get(sc.words(argv[0]))
    if not area:
        return None
    rest = argv[1:]
    if not rest:
        return True
    if f"{verb} {area} {settings.norm(' '.join(rest))}" in keys:
        return True
    if verb not in settings.WRITES_VALUE:
        return False
    if len(rest) == 1:
        return (verb, area, rest[0]) in shorts
    key = keys.get(f"{verb} {area} {settings.norm(' '.join(rest[:-1]))}")
    if not key or not rest[-1]:
        return False
    kind, low, high, options, aliases = domains[key]
    value = rest[-1]
    if kind in ("enum", "boolean"):
        return settings.norm(value) in options or value in aliases
    if kind in ("integer", "number"):
        try:
            number = int(value, 10) if kind == "integer" else float(value)
        except (ValueError, OverflowError):
            return False
        return math.isfinite(number) and (low is None or low <= number) and (high is None or number <= high)
    return True


def zsh_rules():
    """Associative tables computed once at shell startup, never during a redraw."""
    from shlex import quote
    areas, keys, shorts, domains = rules()
    names = {name: " ".join(products.setting_args(name.split()))
             for name in (*products.PET_SPELLINGS, *products.spellings(products.TUTORIAL_GUIDE))}
    tables = {"name": names, "area": areas, "key": keys, "short": {" ".join(x): "1" for x in shorts},
              "kind": {}, "bounds": {}, "enum": {}, "alias": {}}
    for key, (kind, low, high, options, aliases) in domains.items():
        tables["kind"][key] = kind
        if kind in ("enum", "boolean"):
            if options:
                tables["enum"][key] = "^(" + "|".join(re.escape(opt) for opt in options) + ")$"
            if aliases:
                tables["alias"][key] = "^(" + "|".join(re.escape(alias) for alias in aliases) + ")$"
        if kind in ("integer", "number"):
            tables["bounds"][key] = f"{low or 0} {int(low is not None)} {high or 0} {int(high is not None)}"
    lines = []
    for name, table in tables.items():
        lines.append(f"typeset -gA __bro_setting_{name}=(")
        lines.extend(f"  {quote(key)} {quote(value)}" for key, value in sorted(table.items()))
        lines.append(")")
    return lines
