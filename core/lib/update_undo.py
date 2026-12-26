"""Keep one reversible desktop undo while the source generation is still active."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import built_programs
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


MODULES = {"pacer": "pacer", "kickflip": "kickflip", "drip": "drip", "outline": "outline",
           "notices": "notices", "showoff": "showoff-mixer", "bruddy": "bruddy"}


def stock_build(folder, stem, commit):
    """The saved module for exactly this compositor, or None.

    The name must be the file's own hash, the record must name this commit
    once, and the commit must be inside the file. A record alone can outlive
    its file or point to another binary.
    """
    try:
        name = (folder / "current").read_text().strip()
        if not commit or not re.fullmatch(rf"hypr-{stem}-[0-9a-f]{{12}}\.so", name):
            return None
        rows = [line.split("\t") for line in (folder / "builds").read_text().splitlines()]
        if [row[1] for row in rows if len(row) >= 2 and row[0] == name] != [commit]:
            return None
        path = folder / name
        if path.is_symlink() or not path.is_file():
            return None
        data = path.read_bytes()
        if name == f"hypr-{stem}-{hashlib.sha256(data).hexdigest()[:12]}.so" and commit.encode() in data:
            return path
    except (OSError, UnicodeError):
        pass
    return None


def checkpoint_compositor(env):
    """Commit of the compositor in the checkpoint, and whether it carries its own modules."""
    try:
        version = json.loads(subprocess.check_output(["/usr/bin/Hyprland", "--version-json"], env=env, timeout=30))
        commit = version["commit"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None, False
    if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit):
        return None, False
    return commit, (Path("/usr/lib/bros-halfpipe") / commit / "manifest").is_file()


def reusable_modules(tree, lib, components, commit, env, *, packaged_now):
    """Saved builds the previous installer may reuse, by component.

    A build is reused only when it fits the checkpoint's compositor exactly
    and came from the previous release's own sources. Anything else is
    built again by that release's hook, which now sees the right headers.
    """
    found = {}
    for component in sorted(set(components) & MODULES.keys()):
        folder = lib / component
        module = stock_build(folder, MODULES[component], commit)
        if component in {"pacer", "kickflip", "drip"}:
            # These hooks decide reuse themselves. The published Pacer hook
            # trusts the record even when its file is gone, so drop a record
            # that no longer describes a usable build.
            if not module:
                try:
                    (folder / "current").unlink()
                except OSError:
                    pass
            continue
        if not module:
            continue
        if component == "bruddy":
            # Its build keeps no source record. While the running system
            # ships packaged modules, the only release that can have made
            # this build is the one being restored.
            if not packaged_now:
                continue
        else:
            try:
                source = subprocess.run(["/usr/bin/make", "-s", "-C", tree / component, "source-hash"],
                                        env=env, text=True, capture_output=True, timeout=60)
                if source.returncode or not source.stdout.strip() or (
                        source.stdout.strip() != (folder / "source").read_text().strip()):
                    continue
            except (OSError, UnicodeError, subprocess.SubprocessError):
                continue
        found[component] = module
    return found


def reuse_builds(tree, components, env, *, packaged_now):
    """Let the installer of the release TREE copy what it built on this PC before, where that fits the system in view."""
    commit, packaged = checkpoint_compositor(env)
    build = Path(__file__).resolve().parent / "undo-build"
    modules = {}
    if not packaged:
        lib = Path(env.get("HYPRBRO_LIB") or Path(env["HOME"]) / ".local/lib/hyprbro")
        modules = reusable_modules(tree, lib, components, commit, env, packaged_now=packaged_now)
        for component, module in modules.items():
            env["BROS_UNDO_" + component] = str(module)
        if modules:
            env["PATH"] = f"{build}:{env['PATH']}"
    if saved := built_programs.usable(tree, components, packaged=packaged, modules=modules, env=env):
        env["BROS_UNDO_SAVED"] = " ".join(saved)
        env["BROS_UNDO_PROGRAMS"] = str(tree / built_programs.FOLDER)
        env["BASH_ENV"] = str(build / "saved-programs.sh")


def recovery_builds(tree, components):
    """The settings reuse_builds adds, for an installer that runs on the system it was restored with."""
    known = {"HOME": str(Path.home()), "PATH": "/usr/bin", **os.environ, "HYPRBRO_ROOT": str(tree)}
    known.pop("HYPRBRO_HYPRLAND_JSON", None)
    env = known.copy()
    try:
        reuse_builds(tree, components, env, packaged_now=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}  # The installer compiles what it needs.
    if env.get("BROS_POINTERS_LATER"):
        env["BASH_ENV"] = str(Path(__file__).resolve().parent / "undo-build/saved-programs.sh")
    return {name: value for name, value in env.items() if known.get(name) != value}


def seconds(tree, components):
    """About how long going back to TREE takes. Timed from 2026.12.4's desktop and 35,000 system files."""
    ready = built_programs.usable(tree, components, packaged=True, modules={}, env=os.environ)
    return 170 if set(ready) >= built_programs.PROGRAMS.keys() & set(components) else 260


def install_desktop(command, env):
    """Run the previous release's installer. Already unprivileged, in the verifier's private view of the checkpoint."""
    if not os.getuid() or not os.geteuid():
        raise ValueError("Run desktop hooks as the update user.")
    packaged_now = env.get("BROS_UNDO_PACKAGED_NOW") == "1"
    for name in list(env):
        if name.startswith("BROS_UNDO_"):
            del env[name]
    # The checkpoint's tools come first, and the installer never downloads.
    env["PATH"] = "/usr/bin:" + env.get("PATH", "")
    env["HYPRBRO_SHOWOFF_NO_FETCH"] = "1"
    env.pop("HYPRBRO_HYPRLAND_JSON", None)
    reuse_builds(Path(env["HYPRBRO_ROOT"]), command[-1].split(","), env, packaged_now=packaged_now)
    os.execve(command[0], command, env)


if __name__ == "__main__":
    if sys.argv[1] == "--install":
        install_desktop(*json.load(sys.stdin))
    else:
        sys.path.insert(0, str(Path(sys.argv[1]) / "longboard/lib"))
        print(json.dumps(older_plan(*json.load(sys.stdin))))
