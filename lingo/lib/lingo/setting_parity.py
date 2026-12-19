"""Compare each Studio setter and reset with its spoken row, preserving legacy exceptions."""
from collections import defaultdict
import json
import re
import tomllib

from . import env, setting_pages, values


def comparable(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if type(value) is float and value.is_integer():
        value = int(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def differences(index, pages):
    rows = {}
    by_argv = defaultdict(set)
    for area, group in index["areas"].items():
        for row in group["keys"].values():
            key = row["full_key"]
            if area != "deck" or key not in rows:
                rows[key] = row
            if argv := row["actions"].get("set"):
                by_argv[tuple(argv)].add(key)
    drift, migrated, matched = {}, set(), set()
    for path, page in pages:
        for opt in setting_pages.controls(page):
            argv = setting_pages.native(setting_pages.templates(page, opt))
            key = setting_pages.full_key(page, opt)
            if page.get("contract") == 2:
                migrated.add(key)
            else:
                setter = argv.get("set", [])
                candidates = by_argv[tuple(setter)]
                if setter[:2] == ["deck", "set"] and len(setter) > 2:
                    key = next(word for word in setter[2:] if word != "--all")
                elif key not in rows and len(candidates) == 1:
                    key = next(iter(candidates))
            if key not in rows:
                if page.get("contract") == 2:
                    drift[f"{key}/row"] = ["declared", "missing"]
                continue
            row = rows[key]
            matched.add(key)

            def compare(name, left, right):
                if comparable(left) != comparable(right):
                    drift[f"{key}/{name}"] = [comparable(left), comparable(right)]

            for verb in ("set", "reset", "try"):
                actual = row["actions"].get(verb)
                if verb != "try" or (actual and argv.get(verb)):
                    compare(verb, argv.get(verb), actual)
            schema = values.schema_node(key)
            for field, bound in (("min", "minimum"), ("max", "maximum"), ("default", "default")):
                if field in opt:
                    compare(bound, opt[field], row.get(bound))
                if bound in schema:
                    compare("schema-" + bound, schema[bound], row.get(bound))
    return drift, migrated, matched


def audit(probs, cat, index, pages, known):
    drift, migrated, _ = differences(index, pages)
    keys = {row["full_key"] for group in index["areas"].values() for row in group["keys"].values()}
    for item in cat.of_kind("command") + cat.of_kind("key"):
        if action := item.get("action"):
            if not re.fullmatch(r"[a-z0-9_]+(?:\.[a-z0-9_]+)+", action):
                probs.add(item["src"], f"invalid action id {action}")
            if action in keys or values.schema_node(action):
                probs.add(item["src"], f"action id {action} is also a setting key")
    for name in sorted(known.keys() | drift.keys()):
        if name not in drift:
            probs.add("known-drift.toml", f"remove resolved difference {name}")
        elif name.split("/", 1)[0] in migrated or known.get(name) != drift[name]:
            probs.add("setting-index", f"{name} differs: {drift[name]}")


def check(probs, cat, index):
    path = env.LINGO / "catalog/known-drift.toml"
    known = tomllib.loads(path.read_text()).get("drift", {})
    audit(probs, cat, index, setting_pages.pages(), known)
