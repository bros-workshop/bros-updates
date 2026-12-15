"""Deck schema: defaults from deck.schema.json and a small validator for the JSON-Schema subset it uses
(type, enum, pattern, minimum/maximum, min/maxLength, min/maxItems, items, properties,
additionalProperties, anyOf, allOf, $ref to #/$defs). No third-party jsonschema needed."""
import copy
import json
import re
from functools import lru_cache

from . import env

# sections owned by longboard: unknown keys there are probably typos -> warning
OWNED = {"palette", "window", "animations", "noctalia"}
TOP_KNOWN_EXTRA = set()  # top-level keys other components may add later are fine


@lru_cache(maxsize=1)
def schema() -> dict:
    with open(env.schema_file()) as f:
        return json.load(f)


def _resolve(node: dict) -> dict:
    """Follow $ref; keys next to the $ref (default, description, extra constraints) are kept on top."""
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            raise ValueError(f"unsupported $ref {ref}")
        cur = schema()
        for part in ref[2:].split("/"):
            cur = cur[part]
        merged = dict(cur)
        merged.update({k: v for k, v in node.items() if k != "$ref"})
        node = merged
    return node


def scope(key: str) -> str:
    """"person" when a saved key belongs to the person on every deck, else "deck".
    The nearest x-scope on the path from the root wins; a leaf may say "deck" to opt out."""
    node = _resolve(schema())
    found = node.get("x-scope", "deck")
    for part in key.split("."):
        node = (node.get("properties") or {}).get(part)
        if not isinstance(node, dict):
            break  # a key the schema does not list (cursor.displaylink_cap) keeps its parent's scope
        node = _resolve(node)
        found = node.get("x-scope", found)
    return "person" if found == "person" else "deck"


def _defaults(node: dict):
    node = _resolve(node)
    if "default" in node:
        return copy.deepcopy(node["default"])
    if node.get("type") == "object" and "properties" in node:
        out = {}
        for k, sub in node["properties"].items():
            v = _defaults(sub)
            if v is not _NO:
                out[k] = v
        return out
    return _NO


class _No:
    def __repr__(self): return "<no default>"


_NO = _No()


@lru_cache(maxsize=1)
def _default_deck() -> str:
    return json.dumps(_defaults(schema()))


def defaults() -> dict:
    return json.loads(_default_deck())


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def validate(value, node=None, path="") -> list[str]:
    """Return a list of 'path: message' errors (empty = valid)."""
    node = _resolve(schema() if node is None else node)
    errs: list[str] = []
    p = path or "(deck)"

    if "anyOf" in node:
        branches = [validate(value, sub, path) for sub in node["anyOf"]]
        if all(branches):
            best = min(branches, key=len)
            errs.extend(best if len(best) == 1 else [f"{p}: matches none of the allowed forms ({'; '.join(best[:2])})"])
        return errs
    for sub in node.get("allOf", []):
        errs.extend(validate(value, sub, path))

    t = node.get("type")
    if t:
        types = t if isinstance(t, list) else [t]
        if not any(_TYPES[x](value) for x in types):
            return errs + [f"{p}: expected {' or '.join(types)}, got {type(value).__name__} {json.dumps(value)[:40]}"]
    if "enum" in node and value not in node["enum"]:
        errs.append(f"{p}: {json.dumps(value)} is not one of {', '.join(map(str, node['enum']))}")
    if isinstance(value, str):
        if "pattern" in node and not re.search(node["pattern"], value):
            errs.append(f"{p}: {value!r} does not match {node['pattern']}")
        if "maxLength" in node and len(value) > node["maxLength"]:
            errs.append(f"{p}: longer than {node['maxLength']} characters")
        if "minLength" in node and len(value) < node["minLength"]:
            errs.append(f"{p}: shorter than {node['minLength']} characters")
    if _TYPES["number"](value):
        if "minimum" in node and value < node["minimum"]:
            errs.append(f"{p}: {value} < minimum {node['minimum']}")
        if "maximum" in node and value > node["maximum"]:
            errs.append(f"{p}: {value} > maximum {node['maximum']}")
    if isinstance(value, list):
        if "minItems" in node and len(value) < node["minItems"]:
            errs.append(f"{p}: needs at least {node['minItems']} items")
        if "maxItems" in node and len(value) > node["maxItems"]:
            errs.append(f"{p}: at most {node['maxItems']} items")
        if "items" in node:
            for i, item in enumerate(value):
                errs.extend(validate(item, node["items"], f"{path}[{i}]"))
    if isinstance(value, dict):
        props = node.get("properties", {})
        addl = node.get("additionalProperties", True)
        for k, v in value.items():
            sub = f"{path}.{k}" if path else k
            if k in props:
                errs.extend(validate(v, props[k], sub))
            elif isinstance(addl, dict):
                errs.extend(validate(v, addl, sub))
            elif addl is False:
                errs.append(f"{sub}: unknown key")
        for k in node.get("required", []):
            if k not in value:
                errs.append(f"{p}: missing required key {k!r}")
    return errs


def sanitize(layer: dict, who: str = "") -> tuple[dict, list[str]]:
    """A copy of a saved override layer with every leaf this release cannot accept clamped or set aside, plus one
    plain note per change. Nothing is written anywhere: the saved file keeps what the person (or a newer release)
    stored. `who` (" for every deck") says which layer a note is about."""
    notes: list[str] = []
    _keep, clean = _sanitize(layer, schema(), "", who, notes)
    return clean, notes


def _sanitize(value, node, path, who, notes):
    node = _resolve(node)
    if value is None:  # a null in a layer means "delete this key" when merged
        return True, None
    shown = f"your saved {path}"
    if isinstance(value, dict) and "anyOf" not in node and node.get("type", "object") == "object":
        props = node.get("properties", {})
        addl = node.get("additionalProperties", True)
        if props or addl is False or isinstance(addl, dict):
            out = {}
            for k, v in value.items():
                sub = f"{path}.{k}" if path else k
                if k in props:
                    child = props[k]
                elif isinstance(addl, dict):
                    child = addl
                elif addl is False:
                    notes.append(f"your saved {sub}{who} is a setting this release does not know; "
                                 f"set aside for now (nothing was deleted)")
                    continue
                else:
                    out[k] = v
                    continue
                keep, new = _sanitize(v, child, sub, who, notes)
                if keep:
                    out[k] = new
            return True, out
    if not validate(value, node, path):
        return True, value
    if _TYPES["number"](value):
        for bound, word, bad in (("minimum", "below", value < node.get("minimum", value)),
                                 ("maximum", "above", value > node.get("maximum", value))):
            if bad:
                edge = node[bound]
                if not validate(edge, node, path):
                    notes.append(f"{shown} {json.dumps(value)}{who} is {word} what this release accepts ({edge}); "
                                 f"using {edge} for now (nothing was deleted)")
                    return True, edge
    notes.append(f"{shown} {json.dumps(value)[:40]}{who} is not something this release knows; "
                 f"using the deck's own value for now (nothing was deleted)")
    return False, None


def unknown_owned_keys(deck: dict) -> list[str]:
    """Warnings for keys in longboard-owned sections the schema does not know (likely typos)."""
    out = []
    props = schema()["properties"]
    for sec in OWNED:
        known = set(_resolve(props[sec]).get("properties", {}))
        for k in (deck.get(sec) or {}):
            if k not in known:
                out.append(f"{sec}.{k}: unknown key (typo?) — kept, but nothing reads it")
    return out


def examples_warnings(deck: dict) -> list[str]:
    """Values outside a property's 'examples' list (other components' enums we only document)."""
    out = []
    props = schema()["properties"]
    for sec, sub in props.items():
        sub = _resolve(sub)
        if not isinstance(deck.get(sec), dict):
            continue
        for k, node in sub.get("properties", {}).items():
            node = _resolve(node)
            v = deck[sec].get(k)
            if "examples" in node and isinstance(v, str):
                # a selection may be a pool "a|b|c" (drip/README.md "Pick the effects"): every member must be known
                members = v.split("|") if node.get("x-pool") else [v]
                if any(m not in node["examples"] for m in members):
                    out.append(f"{sec}.{k}: {v!r} is not a known value ({', '.join(node['examples'])}"
                               f"{'; or a pool of them, a|b' if node.get('x-pool') else ''}); "
                               f"the owning component may fall back to its default")
    return out
