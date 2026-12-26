"""A person's own decks: delete one (and bring it back), rename one. Ours stay as they are.

A deleted deck waits in $HYPRBRO_STATE/longboard/deleted/<name>/ until it is brought back, or until another deck of that
name is deleted: "deck" (its folder) or "deck.json", and about.json = {"title", "at", "settings"}, the last one being
what the person had changed on it (decks.<name> in deck-overrides.json)."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import deck as deckmod, env, optin, schema


def deleted_dir() -> Path:
    return env.state_dir() / "longboard" / "deleted"


def _own(ref: str) -> tuple[str, Path, dict]:
    """-> (name, its folder or its one file, what its file says) for a deck of the person's own."""
    name = deckmod.canonical(ref)
    try:
        path, folder, origin = deckmod.find(name)
    except deckmod.DeckError:
        raise deckmod.DeckError(f"You have no Deck called {ref}.") from None
    raw = deckmod.load_json(path)
    if origin != "user":
        raise deckmod.DeckError(f"{raw.get('title') or name} is a BrOS Deck, so it stays as it is.")
    return name, folder if path.name == "deck.json" else path, raw


def _children(name: str) -> list[tuple[Path, dict]]:
    """The person's decks that extend this one."""
    out = []
    for e in deckmod.all_decks():
        if e["origin"] == "user" and e["name"] != name:
            try:
                raw = deckmod.load_json(e["path"])
            except deckmod.DeckError:
                continue
            if deckmod.canonical(raw.get("extends")) == name:
                out.append((e["path"], raw))
    return out


def new_id(text: str) -> str:
    """The id for a name a person typed. Refuses one that can't be a deck's, and ours."""
    name = "-".join(text.lower().split())
    if schema.validate({"name": name}):
        raise deckmod.DeckError(f"{text} can't be a Deck's name. Use letters, digits and spaces.")
    if ours := deckmod.ours(name):
        raise deckmod.DeckError(f"{ours} is a BrOS Deck. Give yours another name.")
    return name


def title_of(text: str) -> str:
    return text.replace("-", " ").title()


def free_name(name: str, title: str) -> tuple[str, str]:
    """The name, or the first "name-2", "name-3" … that no deck has."""
    first, number, shown = name, 1, title
    while deckmod._locate(name, True):
        number += 1
        name, shown = f"{first[:36]}-{number}", f"{title[:56]} {number}"
    return name, shown


def _sure(question: str, detail: str) -> bool:
    if os.environ.get("BRO_YES") == "1":
        return True
    if sys.stdin.isatty():
        try:
            return input(f"{question} {detail} [y/N] ").strip().lower() in ("y", "yes", "yeah", "yep", "sure")
        except EOFError:
            return False
    if optin.gui_possible():
        return subprocess.run([env.ROOT / "core/update/askpass", "--confirm", question, detail]).returncode == 0
    raise deckmod.DeckError("Deleting a Deck needs your yes. Say it in a terminal.")


def _after(raw: dict, name: str) -> str:
    """What to ride once this deck is gone: the one it was made from, or the default."""
    from .cli import default_deck
    base = deckmod.canonical(raw.get("extends") or "")
    try:
        path, _d, origin = deckmod.find(base, include_user=base != name)
        if not optin.classes_of(deckmod.load_json(path)):
            return base
    except deckmod.DeckError:
        pass
    return default_deck()


def _move(src: Path, dst: Path) -> None:
    env._test_fence(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, dst)


def cmd_delete(a) -> int:
    from . import cli
    riding = cli.current_name()
    name, place, raw = _own(riding if a.deck in ("current", ".") and riding else a.deck)
    title = raw.get("title") or name
    if built := [r.get("title") or p.parent.name for p, r in _children(name)]:
        cli.warn(f"{' and '.join(built)} {'is' if len(built) == 1 else 'are'} made from {title}, so {title} has to stay "
                 f"while you have {'it' if len(built) == 1 else 'them'}.")
        return 1
    then = _after(raw, name) if riding == name else None
    words = cli._deck_words(name, {name: title})
    detail = (f"You're riding it, so {cli._title_of(then) if then != name else 'ours'} takes over. " if then else "") + \
        "You can bring it back later."
    if not a.yes and not _sure(f"Delete {title}?", detail):
        cli.say(f"{title} stays.")
        return 1
    keep = deleted_dir() / name
    env._test_fence(keep)
    if keep.exists():
        shutil.rmtree(keep)
    overrides = deckmod.read_overrides()
    settings = overrides["decks"].pop(name, None)
    env.atomic_write(keep / "about.json", json.dumps(
        {"title": title, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "settings": settings}, indent=2) + "\n", 0o600)
    _move(place, keep / ("deck" if place.is_dir() else "deck.json"))
    if settings is not None:
        deckmod.write_overrides(overrides)
    cli.say(f"Deleted {title}. To have it back: bro bring back my deck {words}")
    return cli.do_ride(then, explicit=True) if then else 0


def _deleted() -> list[tuple[float, str, dict]]:
    """[(when, name, about)] of the decks that can come back, newest first."""
    out = []
    for f in deleted_dir().glob("*/about.json"):
        try:
            about = json.loads(f.read_text())
            out.append((f.stat().st_mtime, f.parent.name, about if isinstance(about, dict) else {}))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda row: -row[0])


def cmd_restore(a) -> int:
    from . import cli
    have = _deleted()
    if a.deck:
        word = deckmod.deck_word(" ".join(a.deck))
        have = [row for row in have if word in (deckmod.deck_word(row[1]), deckmod.deck_word(row[2].get("title") or ""))]
    if not have:
        raise deckmod.DeckError(f"You haven't deleted a Deck called {' '.join(a.deck)}." if a.deck else "You haven't deleted a Deck.")
    _at, old, about = have[0]
    kept = deleted_dir() / old
    name, title = free_name(old, about.get("title") or old)
    if (kept / "deck").is_dir():
        path = env.user_decks_dir() / name / "deck.json"
        _move(kept / "deck", path.parent)
    else:
        path = env.user_decks_dir() / f"{name}.json"
        _move(kept / "deck.json", path)
    if name != old:
        env.atomic_write(path, json.dumps({**deckmod.load_json(path), "name": name, "title": title}, indent=2) + "\n")
    if about.get("settings"):
        overrides = deckmod.read_overrides()
        overrides["decks"].setdefault(name, about["settings"])
        deckmod.write_overrides(overrides)
    shutil.rmtree(kept)
    cli.say(f"{title} is back. Ride it: bro ride {cli._deck_words(name, {name: title})}")
    return 0


def cmd_rename(a) -> int:
    from . import cli
    riding = cli.current_name()
    old, place, raw = _own(riding if a.deck in ("current", ".") and riding else a.deck)
    text = " ".join(a.name)
    new, was, title = new_id(text), raw.get("title") or old, title_of(text)
    if new != old and deckmod._locate(new, True):
        raise deckmod.DeckError(f"You already have a Deck called {title}.")
    body = json.dumps({**raw, "name": new, "title": title}, indent=2) + "\n"
    if new == old:
        env.atomic_write(place / "deck.json" if place.is_dir() else place, body)
    else:
        # The old one goes last, so a power cut leaves both and loses neither.
        if place.is_dir():
            stage = place.with_name(f".rename-{new}")
            env._test_fence(stage)
            shutil.rmtree(stage, ignore_errors=True)
            shutil.copytree(place, stage)
            env.atomic_write(stage / "deck.json", body)
            stage.rename(place.with_name(new))
        else:
            env.atomic_write(place.with_name(f"{new}.json"), body)
        overrides = deckmod.read_overrides()
        if (mine := overrides["decks"].pop(old, None)) is not None:
            overrides["decks"][new] = mine
            deckmod.write_overrides(overrides)
        for path, child in _children(old):
            env.atomic_write(path, json.dumps({**child, "extends": new}, indent=2) + "\n")
        said = optin.load()
        if old in said["acknowledged"]:
            said["acknowledged"][new] = said["acknowledged"].pop(old)
            optin.save(said)
        shutil.rmtree(place) if place.is_dir() else place.unlink()
    cli.say(f"{was} is now {title}.")
    return cli.do_ride(new, quiet=True, explicit=True) if riding == old else 0
