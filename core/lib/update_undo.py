"""Keep one reversible desktop undo while the source generation is still active."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixed_desktop_outputs import contents, inspect, put


def leaves(layer, prefix=""):
    for key, value in layer.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and value:
            yield from leaves(value, name)
        else:
            yield name, value


def older_plan(source, current, overrides):
    """Run only in the target interpreter. The target's lint owns compatibility."""
    from longboard import deck

    from inspect import signature
    strict = {"strict_overrides": True} if "strict_overrides" in signature(deck.resolve).parameters else {}

    def valid(name, settings):
        try:
            resolved = deck.resolve(name, overrides=settings, **strict)
            return not deck.lint_resolved(resolved)[0]
        except (OSError, ValueError, KeyError, TypeError, deck.DeckError):
            return False

    # A release can have a new name for a built-in deck. Use the spelling that
    # was actually persisted, including the public release's saved_id aliases.
    default = next((item["name"] for item in deck.all_decks()
                    if item["origin"] == "builtin" and "default" in deck.load_json(item["path"]).get("tags", [])), "golden-era")
    active = current if current and valid(current, {}) else default
    if not valid(default, {}):
        raise ValueError("The older release cannot load its default deck.")
    rejected = []
    kept = {"all": {}, "decks": {}}

    def consider(layer, values, dest, names):
        def accepted():
            return all(valid(name, kept) for name in names)

        dest.update(copy.deepcopy(values))
        if accepted():
            return
        dest.clear()
        if not accepted():
            raise ValueError("The saved settings do not fit the older release.")
        for path, value in leaves(values):
            deck.set_path(dest, path, value)
            if not accepted():
                deck.unset_path(dest, path)
                rejected.append({"layer": layer, "path": path, "value": value})

    consider("all", overrides["all"], kept["all"], {default, active})
    for name, values in overrides["decks"].items():
        # A missing deck cannot consume its private layer. Keep it intact.
        saved = source.get(name, name)
        if not valid(saved, {}):
            continue
        canonical = deck.canonical(saved)
        dest = kept["decks"].setdefault(canonical, {})
        consider(f"decks.{name}", values, dest, [canonical])
    if not valid(active, kept):
        raise ValueError("The older release could not verify its deck.")
    return {"fallback": default if current and active != current else None, "leaves": rejected}


def plan(tree, newer):
    # Never import the older LongBoard in the running controller. Its module
    # cache, schema, aliases and default deck all belong to that release.
    sys.path.insert(0, str(newer / "longboard/lib"))
    try:
        from longboard import cli, deck
        active = cli.current_name()
        overrides = deck.read_overrides()
        saved = getattr(deck, "saved_id", lambda name: name)
        aliases = {name: saved(name) for name in overrides["decks"]}
        request = [aliases, saved(active) if active else None, overrides]
        result = subprocess.run([sys.executable, "-IB", __file__, str(tree)], cwd=tree,
                                env=os.environ | {"HYPRBRO_ROOT": str(tree), "HYPRBRO_NO_LIVE": "1"},
                                input=json.dumps(request), text=True, capture_output=True, timeout=60, check=True)
        return json.loads(result.stdout) | {"deck": active}
    finally:
        del sys.path[0]


def park(changes):
    from longboard import deck, env, parked

    if changes["fallback"]:
        parked.park_deck(changes["deck"], by="update", fallback=changes["fallback"])
        if parked.read().get("deck") != changes["deck"]:
            raise ValueError("A different deck is already parked.")
        env.atomic_write(env.state_dir() / "longboard/current", changes["fallback"] + "\n")
    if changes["leaves"]:
        settings = deck.read_overrides()
        for leaf in changes["leaves"]:
            name, path = leaf["layer"], leaf["path"]
            layer = settings["all"] if name == "all" else settings["decks"][name.removeprefix("decks.")]
            if deck.get_path(layer, path) != leaf["value"] or not deck.unset_path(layer, path):
                raise ValueError("The saved settings changed during undo.")
        parked.park_leaves(changes["leaves"], by="update")
        saved = parked.read()["overrides"]
        if any(leaf not in saved for leaf in changes["leaves"]):
            raise ValueError("A different setting is already parked.")
        deck.write_overrides(settings)


def files(state, config):
    return {"current": state / "longboard/current", "parked": state / "longboard/parked.json",
            "overrides": config / "deck-overrides.json",
            "effective": Path(os.environ.get("HYPRBRO_DECK") or state / "deck.json")}


def capture(home, paths):
    images = {key: inspect(home, path) for key, path in paths.items()}
    for key, image in images.items():
        if image is None:
            continue
        if "link" in image:
            raise ValueError(f"Cannot preserve a linked {key} file.")
        if key in ("parked", "overrides", "effective") and not isinstance(json.loads(contents(image)), dict):
            raise ValueError(f"Cannot preserve an invalid {key} file.")
    return images


def restore(home, paths, images):
    for key, path in paths.items():
        if inspect(home, path) != images[key]:
            put(home, path, images[key])


def choice(images):
    image = images["effective"]
    deck = json.loads(contents(image)) if image else {}
    return deck.get("name"), deck.get("cursor", {}).get("look")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]) / "longboard/lib"))
    print(json.dumps(older_plan(*json.load(sys.stdin))))
