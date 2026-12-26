"""Compile the owner's Customize declaration into a catalog setting and native argv."""

import json
from . import env

SETTING_TYPES = {"choice", "toggle", "multi", "order", "pool", "number", "slider", "text", "map"}


def pages():
    for path in sorted(env.ROOT.glob("*/customize/*.json")):
        page = json.loads(path.read_text())
        if isinstance(page, dict) and page.get("sections"):
            yield path, page


def controls(page):
    for section in page["sections"]:
        for opt in section.get("options", []):
            if opt.get("type") in SETTING_TYPES and opt.get("set", page["store"].get("set")):
                yield opt


def full_key(page, opt):
    prefix = page["store"].get("setting_prefix") or page["store"].get("deck_key")
    return f'{prefix}.{opt["key"]}' if prefix else opt["key"]


def templates(page, opt):
    """Mirror Studio's specialized setter, reset and preview inheritance."""
    store = page["store"]
    verbs = {"get": store.get("get_key"),
             "set": opt.get("set", store.get("set")),
             "reset": opt.get("unset", None if opt.get("set") else store.get("unset")),
             "try": opt.get("try", page.get("try"))}
    return {verb: [word.replace("{key}", opt["key"]) for word in env.products.page_argv(argv)[1:]]
            for verb, argv in verbs.items() if isinstance(argv, list) and argv and argv[0] == "bro"}


def native(actions):
    return {verb: [word.replace("{json}", "{value}") for word in argv]
            for verb, argv in actions.items()}


def sources(page, opt):
    store = page["store"]
    key = opt.get("read_key", opt["key"])
    name = key.removeprefix(page["id"] + ".")
    layers = opt.get("sources") or store.get("current")
    if layers is None:
        layers = []
        if store.get("local"):
            layers.append(["json", store["local"], key])
        if "deck_key" in store:
            layers.append(["deck", "", full_key(page, opt)])
    result = []
    for kind, path, field in layers:
        if kind not in ("json", "toml", "assignments", "deck", "text"):
            raise ValueError(f"Unknown current source {kind}")
        if kind == "deck":
            path = "$HYPRBRO_DECK"
        for prefix, var in (("~/.config/hyprbro/", "$HYPRBRO_CONFIG/"),
                            ("~/.local/state/hyprbro/", "$HYPRBRO_STATE/")):
            if path.startswith(prefix):
                path = var + path[len(prefix):]
        result.append([kind, *(s.replace("{key}", key).replace("{name}", name) for s in (path, field))])
    return result


def declaration(page, opt):
    key = full_key(page, opt)
    actions = templates(page, opt)
    if "set" not in actions or "reset" not in actions:
        raise ValueError(f"{key} needs a bro setter and unsetter")
    schema = {}
    if "default" in opt:
        schema["default"] = opt["default"]
    values = []
    kind = opt["type"]
    if kind == "choice":
        values = [json.dumps(c["value"]) if isinstance(c["value"], bool) else str(c["value"])
                  for c in opt.get("choices", [])]
        schema["type"] = "string"
    elif kind == "toggle":
        schema["type"] = "boolean"
    elif kind in ("slider", "number"):
        integral = all(type(opt.get(n)) is int for n in ("min", "max", "step"))
        schema.update(type="integer" if integral else "number", minimum=opt["min"], maximum=opt["max"])
    elif kind == "text":
        schema["type"] = "string"
    command = [word for word in actions["set"] if word not in ("{value}", "{json}", "--all")]
    return {"key": key, "schema": schema, "values": values, "command": " ".join(command),
            "summary": opt.get("help") or opt.get("label", ""), "first_run": opt.get("first_run", False),
            "page_setting": {"type": kind, "actions": native(actions), "layers": sources(page, opt),
                             "json": [verb for verb, words in actions.items() if "{json}" in words],
                             "aliases": opt.get("aliases", []), "say": opt.get("say", {}),
                             "value_aliases": opt.get("value_aliases", {}) if kind == "slider" else {
                                 alias: str(c["value"]) for c in opt.get("choices", [])
                                 for alias in c.get("aliases", [])}}}
