"""bro wallpaper — pick your wallpaper: the deck's own art, the BrOS collection, or your own pictures.

    bro wallpaper                      what's showing, and where it came from
    bro wallpaper pick                 the picker (HyprBro Customize page, else the window); --window forces it
    bro wallpaper list [--json] [--group deck|collection|yours]
    bro wallpaper set REF [REF…]       a picture or a set (id, title, or a path); several pictures = your own set
    bro wallpaper try REF / keep / undo   preview with the colors held, then keep it or go back
    bro wallpaper next | prev          the next picture in picker order
    bro wallpaper mode one|infinite|variants
    bro wallpaper add DIR | remove DIR | folders
    bro wallpaper colors picture|deck  bar colors from the picture you see, or the deck's palette
    bro wallpaper follow-deck on|off   on: each deck brings its own art (your pick stays with its deck)
                                       off: your pick goes with you to every deck
    bro wallpaper crossfade full|quick   how long one picture takes to become the next, on every deck
    bro wallpaper refresh | tidy       thumbnails + set cards now / drop store copies nothing uses
See library.py for the precedence rules."""
import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

from . import deck as deckmod, env, library, noctalia, store, wall_history, walls

sys.path.append(str(env.ROOT / "core/lib"))
from quick_args import Parser  # noqa: E402

STAR = "★"
MODES = {"one": "single", "single": "single", "one-picture": "single", "picture": "single",
         "infinite": "continuation", "continuation": "continuation", "scene": "continuation", "one-scene": "continuation",
         "variants": "variants", "variations": "variants", "vary": "variants"}


def say(m=""):
    print(m, flush=True)


def warn(m):
    print(f"bro wallpaper: {m}", file=sys.stderr, flush=True)


def undo_file() -> Path:
    return env.state_dir() / "longboard" / "wallpaper-undo.json"


def _history() -> dict:
    try:
        result = json.loads(undo_file().read_text())
        if isinstance(result, dict) and isinstance(result.get("records", {}), dict):
            return result
    except (FileNotFoundError, ValueError):
        pass
    return {}


def _save_history(history: dict):
    env.atomic_write(undo_file(), json.dumps(history, allow_nan=False) + "\n", mode=0o600)


def _save_preferences(kind, before, current):
    old = wall_history.snapshot(kind, None, {}, before)
    new = wall_history.snapshot(kind, None, {}, current)
    history = wall_history.remember(_history(), old, new, kind)
    _save_history(history)
    library.save_cfg(current)


def _cur() -> str:
    cur = library.current_deck()
    if not cur:
        raise SystemExit("bro wallpaper: no deck riding yet (bro deck ride golden-era)")
    return cur


# --------------------------------------------------------------------------------------------- applying
def save_and_apply(ov: dict, before: dict, why: str, fast: bool = True, *,
                   kind="picture", continuing=False, preferences=None) -> int:
    """Write the overrides (lint every deck they touch first), remember the undo point, re-apply the current deck.
    Fast path: a single picture replacing a single picture only needs LongBoard's own hook (Noctalia + the
    resolved deck every component reads); anything that changes the set re-rides the deck (Kickflip re-reads it)."""
    from . import cli
    cur = _cur()
    shared = ov.get("all") != before.get("all")
    for n in ([e["name"] for e in deckmod.all_decks()] if shared else [cur]):
        try:
            errors, _w = deckmod.lint_resolved(deckmod.resolve(n, overrides=ov))
        except deckmod.DeckError as e:
            errors = [str(e)]
        if errors:
            for e in errors:
                warn(f"error ({n}): {e}")
            warn("nothing changed")
            return 2
    cfg = library.load_cfg()
    if why and why != "undo":
        old = wall_history.snapshot(kind, cur, before, cfg)
        new = wall_history.snapshot(kind, cur, ov, cfg if preferences is None else preferences)
        history = wall_history.remember(_history(), old, new, why, continuing=continuing)
        _save_history(history)
    if ov != before:
        deckmod.write_overrides(ov)
    if preferences is not None and preferences != cfg:
        try:
            library.save_cfg(preferences)
        except OSError:
            if ov != before:
                deckmod.write_overrides(before)
            raise
    old_mode = library.showing().get("mode", "single")
    d = deckmod.resolve(cur)
    new_mode = (d.get("wallpapers") or {}).get("mode", "single")
    if fast and old_mode == "single" and new_mode == "single":
        p = cli.write_current(d)
        rc = cli.run_hooks(p, only=["longboard"])
    else:
        rc = cli.do_ride(cur, quiet=True)
    return 1 if rc else 0


def describe(it: dict) -> str:
    star = f"{STAR} " if it.get("pick") else ""
    extra = f" — {it['credit']}" if it.get("credit") else ""
    return f"{star}{it['title']}{extra}"


# --------------------------------------------------------------------------------------------- commands
def cmd_status(a) -> int:
    now = library.showing()
    if not now:
        say("no deck riding yet (bro deck ride golden-era)")
        return 1
    pool = library.items()
    cur = next((it for it in pool if it.get("current")), None)
    mode = now.get("mode", "single")
    word = {"single": "one picture", "continuation": "infinite (one scene across your desktops)",
            "variants": "variations (one picture per desktop)"}[mode]
    say(f"🖼  {describe(cur) if cur else 'a picture outside the library'}   [{word}]")
    if cur:
        src = cur.get("file") or ", ".join(Path(p).name for p in cur.get("files", []))
        say(f"   {library.GROUP_TITLES[cur['group']]}: {cur.get('blurb') or ''}  ({library.tilde(src)})")
    ov = deckmod.read_overrides()
    d = now.get("deck")
    mine = {} if "wallpaper" in deckmod.passed_over(ov) else (ov.get("decks") or {}).get(d, {})
    who = ("your pick for this deck" if ("wallpaper" in mine or "wallpapers" in mine) else
           "your pick for every deck" if ("wallpaper" in ov.get("all", {}) or "wallpapers" in ov.get("all", {})) else
           f"{d}'s own art")
    colors = (json.loads(env.deck_file().read_text()).get("noctalia") or {}).get("palette", "wallpaper")
    say(f"   from: {who} · colors: {'from the picture' if colors == 'wallpaper' else 'the deck’s palette' if colors == 'deck' else colors}"
        f" · follow-deck: {'on' if library.follow_deck() else 'off'}")
    if noctalia.held():
        say("   previewing: `bro wallpaper keep` keeps it, `bro wallpaper undo` goes back")
    return 0


def cmd_list(a) -> int:
    pool = library.items(group=a.group, thumbs=a.thumbs)
    if a.json:
        say(json.dumps(pool, indent=1))
        return 0
    last = None
    for it in pool:
        if it["group"] != last:
            last = it["group"]
            say(f"\n{library.GROUP_TITLES[last]}")
        mark = "▶" if it.get("current") else " "
        kind = "  [set]" if it["kind"] == "set" else ""
        say(f" {mark} {describe(it)}{kind}   {it['id']}")
    return 0


def _pick(refs: list[str], name: str | None, scope: str | None, why: str) -> int:
    pool = library.items()
    if len(refs) > 1:
        files = []
        for r in refs:
            it = library.find(r, pool)
            if not it or it["kind"] != "picture":
                warn(f"{r!r}: not a picture (bro wallpaper list)")
                return 2
            files.append(str(store.put(it["file"])))
        c = library.load_cfg()
        name = name or "my set"
        c.setdefault("sets", {})[name] = files
        library.save_cfg(c)
        it = {"id": f"set:{name}", "kind": "set", "mode": "variants", "title": name, "files": files}
        say(f"made your set {name!r} ({len(files)} pictures, one per desktop)")
    else:
        it = library.find(refs[0], pool)
        if not it:
            warn(f"no wallpaper {refs[0]!r} (bro wallpaper list)")
            return 2
    cur = _cur()
    follow = library.follow_deck() if scope is None else scope == "deck"
    before = deckmod.read_overrides()
    if follow and "wallpaper" in deckmod.passed_over(before):
        raise deckmod.DeckError(deckmod.ONE_FOR_EVERY)
    ov = library.pick_overrides(copy.deepcopy(before), it, cur, follow)
    rc = save_and_apply(ov, before, why)
    if rc == 0:
        say(f"🖼  {describe(it)}" + ("" if follow else "  (on every deck)"))
    return rc


def cmd_set(a) -> int:
    if noctalia.held():
        noctalia.release_colors()
    refs = a.ref
    if len(refs) > 1 and not a.name:
        name = " ".join(refs)
        key = deckmod.canonical(name)
        try:
            deckmod.find(key)
        except deckmod.DeckError:
            pass    # Existing multi-file sets keep each operand.
        else:
            refs = ["deck:" + key]
    return _pick(refs, a.name, "all" if a.every_deck else ("deck" if a.this_deck else None), "set")


def cmd_try(a) -> int:
    """Preview: apply with the colors held; the undo point is the state before the FIRST try of a session."""
    ref = " ".join(a.ref).strip()
    if ref in ("keep", "undo"):                 # HyprBro Customize puts ▶ on every choice: ▶ "Go back" = go back
        return cmd_keep(a) if ref == "keep" else cmd_undo(a)
    mode = MODES.get(ref.lower())
    cur = _cur()
    before = deckmod.read_overrides()
    follow = library.follow_deck()
    if mode:
        ov = library.mode_overrides(copy.deepcopy(before), mode, cur, follow)
        label = ref
    else:
        it = library.find(ref, library.items())
        if not it:
            warn(f"no wallpaper {ref!r} (bro wallpaper list)")
            return 2
        ov = library.pick_overrides(copy.deepcopy(before), it, cur, follow)
        label = describe(it)
    session = preview_active()
    if not session:
        say(f"   {noctalia.hold_colors()}")
    rc = save_and_apply(ov, before, "try", fast=not mode, continuing=session)
    if rc == 0:
        say(f"trying {label} — bro wallpaper keep / undo")
    elif not preview_active():
        noctalia.release_colors()
        from . import cli
        cli.run_hooks(env.deck_file(), only=["longboard"])
    return rc


def preview_active() -> bool:
    if not noctalia.held():
        return False
    try:
        return json.loads(undo_file().read_text())["why"] == "try"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def cmd_preview_active(_a) -> int:
    say(json.dumps(preview_active()))
    return 0


def cmd_keep(a) -> int:
    if not noctalia.held():
        say("nothing to keep: no preview running")
        return 0
    noctalia.release_colors()
    history = _history()
    history["why"] = "kept"
    _save_history(history)
    from . import cli
    rc = cli.run_hooks(env.deck_file(), only=["longboard"])     # the colors follow the picture again
    say("kept")
    return 1 if rc else 0


def cmd_undo(a) -> int:
    history = _history()
    wanted = getattr(a, "previous", None)
    before = deckmod.read_overrides()
    cfg = library.load_cfg()
    name = library.current_deck()
    try:
        if not wanted and "overrides" in history:
            # A preview started before upgrade has a whole-file backup.
            # Extract only its wallpaper fields, never unrelated settings.
            why = history.get("why")
            kind = {"mode": "mode", "reset wallpapers.mode": "mode",
                    "colors": "colors", "reset noctalia.palette": "colors"}.get(why, "picture")
            old = wall_history.snapshot(kind, name, history["overrides"], cfg)
            history = wall_history.remember({}, old, wall_history.snapshot(kind, name, before, cfg), why)
        key, ov, preferences = wall_history.restore(history, wanted, name, before, cfg)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise deckmod.DeckError("Could not read the saved wallpaper change.") from exc
    if history["records"][key]["before"]["kind"] == "folders" or not name:
        library.save_cfg(preferences)
        rc = 0
    else:
        noctalia.release_colors()
        rc = save_and_apply(ov, before, "undo", preferences=preferences)
    if rc == 0:
        del history["records"][key]
        if history.get("last") == key:
            history.pop("last", None)
            history.pop("why", None)
        _save_history(history)
        say("back to what you had")
    return rc


def cmd_next(a, step=1) -> int:
    it = library.next_item(step)
    if not it:
        warn("no pictures in the library")
        return 1
    return _pick([it["id"]], None, None, "next")


def reset_preference(key: str) -> int:
    before = deckmod.read_overrides()
    overrides = copy.deepcopy(before)
    current = _cur()
    layer = overrides["decks"].get(current, {}) if library.follow_deck() else overrides["all"]
    if not deckmod.unset_path(layer, key):
        return 0
    if not overrides["decks"].get(current):
        overrides["decks"].pop(current, None)
    return save_and_apply(overrides, before, f"reset {key}", fast=False,
                          kind="mode" if key == "wallpapers.mode" else "colors")


def cmd_mode(a) -> int:
    if a.mode == "default":
        return reset_preference("wallpapers.mode")
    mode = MODES.get(a.mode.lower())
    if not mode:
        warn(f"say one, infinite, variants, or default (got {a.mode!r})")
        return 2
    cur = _cur()
    before = deckmod.read_overrides()
    ov = library.mode_overrides(copy.deepcopy(before), mode, cur, library.follow_deck())
    rc = save_and_apply(ov, before, "mode", fast=False, kind="mode")
    if rc == 0:
        say(f"wallpapers: {dict(single='one picture', continuation='infinite', variants='variations')[mode]}")
    return rc


def cmd_add(a) -> int:
    prior = library.load_cfg()
    c = copy.deepcopy(prior)
    fl = library.registered_folders(c)
    rc = 0
    for raw in a.path:
        p = library.expand(raw).expanduser()
        p = Path(os.path.abspath(p))
        if p.is_file() and store.is_image(p):
            files = c.setdefault("files", [])
            if library.tilde(p) not in files:
                files.append(library.tilde(p))
            store.thumb(p)
            say(f"added {p.name}")
        elif p.is_dir():
            if library.tilde(p) not in fl:
                fl.append(library.tilde(p))
            n = 0
            for f in sorted(p.iterdir()):
                if store.is_image(f) and store.thumb(f):
                    n += 1
            say(f"added {library.tilde(p)} ({n} picture{'s' if n != 1 else ''})")
        else:
            warn(f"{raw}: not a folder or a picture")
            rc = 2
    c["folders"] = fl
    if not rc:
        _save_preferences("folders", prior, c)
    store.flush()
    return rc


def cmd_remove(a) -> int:
    prior = library.load_cfg()
    c = copy.deepcopy(prior)
    fl = library.registered_folders(c)
    for raw in a.path:
        path = os.path.abspath(library.expand(raw))
        t = library.tilde(path)
        remaining = [entry for entry in fl if os.path.abspath(library.expand(str(entry))) != path]
        if len(remaining) != len(fl):
            fl = remaining
            say(f"removed {t} (your files are untouched)")
        elif t in (c.get("files") or []):
            c["files"].remove(t)
            say(f"removed {t} (the file is untouched)")
        else:
            warn(f"{t}: not in your folders (bro wallpaper folders)")
            return 2
    c["folders"] = fl
    _save_preferences("folders", prior, c)
    return 0


def folder_choices() -> list[dict]:
    paths = dict.fromkeys(os.path.abspath(library.expand(str(entry)))
                          for entry in library.registered_folders(library.load_cfg()))
    rows = []
    for path in paths:
        missing = not Path(path).is_dir()
        label = library.tilde(path)
        files = []
        if not missing:
            try:
                files = sorted((p for p in Path(path).iterdir() if store.is_image(p)), key=lambda p: p.name.lower())
            except OSError:
                pass
        rows.append({"value": path, "label": f"{label} (missing)" if missing else label, "missing": missing,
                     "files": [str(store.thumb(p) or p) for p in files[:12]], "count": len(files)})
    return rows


def cmd_folders(a) -> int:
    for row in folder_choices():
        path = row["value"]
        folder = Path(path)
        try:
            n = sum(1 for p in folder.iterdir() if store.is_image(p))
        except (FileNotFoundError, NotADirectoryError):
            say(f"{library.tilde(path)}  (missing)")
        except OSError:
            say(f"{library.tilde(path)}  (unavailable)")
        else:
            say(f"{library.tilde(path)}  ({n} picture{'s' if n != 1 else ''})")
    return 0


def cmd_colors(a) -> int:
    if a.source == "default":
        return reset_preference("noctalia.palette")
    v = {"picture": "wallpaper", "wallpaper": "wallpaper", "photo": "wallpaper", "deck": "deck", "palette": "deck",
         "builtin": "builtin", "keep": "keep"}.get(a.source)
    if not v:
        warn("say picture, deck, builtin, keep, or default")
        return 2
    cur = _cur()
    before = deckmod.read_overrides()
    ov = copy.deepcopy(before)
    layer = ov["decks"].setdefault(cur, {}) if library.follow_deck() else ov["all"]
    layer.setdefault("noctalia", {})["palette"] = v
    rc = save_and_apply(ov, before, "colors", kind="colors")
    if rc == 0:
        say("bar colors: " + {"wallpaper": "from the picture", "deck": "the deck's own palette",
                              "builtin": "the built-in palette", "keep": "leave the current palette"}[v])
    return rc


def cmd_follow(a) -> int:
    on = a.state in ("on", "yes", "true")
    c = library.load_cfg()
    was = library.follow_deck(c)
    before = deckmod.read_overrides()
    ov = copy.deepcopy(before)
    if a.state == "default":
        on = True
        c.pop("follow_deck", None)
    else:
        c["follow_deck"] = on
    cur = library.current_deck()
    if cur and was != on:
        # move the current pick to where picks now live, so what you see doesn't change
        src, dst = (ov["all"], ov["decks"].setdefault(cur, {})) if on else (ov["decks"].get(cur, {}), ov["all"])
        for k in wall_history.PICTURE:
            try:
                value = deckmod.get_path(src, k)
            except KeyError:
                continue
            deckmod.set_path(dst, k, value)
            deckmod.unset_path(src, k)
        if cur and cur in ov["decks"] and not ov["decks"][cur]:
            ov["decks"].pop(cur)
    if cur:
        rc = save_and_apply(ov, before, "follow", kind="follow", preferences=c)
        if rc:
            return rc
    else:
        _save_preferences("follow", library.load_cfg(), c)
    say("follow-deck on: each deck brings its own art; your pick stays with the deck you made it on" if on else
        "follow-deck off: your pick goes with you to every deck")
    return 0


FADES = {word: speed for speed, words in {
    "full": "full normal on smooth smoother slow slower long longer",
    "quick": "quick quicker fast faster short shorter snappy"}.items() for word in words.split()}


def cmd_crossfade(a) -> int:
    c = library.load_cfg()
    if a.speed is None:
        now = library.crossfade(c) or "full"
        say(f"wallpaper crossfade: {now} ({library.CROSSFADES[now] / 1000:g} s)")
        return 0
    word = a.speed.lower()
    speed = "full" if word == "default" else FADES.get(word)
    if not speed:
        warn(f"say full, quick or default (got {a.speed!r})")
        return 2
    if word == "default":
        c.pop("crossfade", None)
    else:
        c["crossfade"] = speed
    library.save_cfg(c)
    try:
        deck = json.loads(env.deck_file().read_text())
    except (OSError, ValueError):
        deck = {}
    now = noctalia.apply_crossfade(deck, library.CROSSFADES[speed])
    say(f"wallpaper crossfade: {speed} ({library.CROSSFADES[speed] / 1000:g} s)" + ("" if now else ", from your next sign-in"))
    return 0


def cmd_refresh(a) -> int:
    t = time.time()
    pool = library.items(thumbs=True)
    cur = library.current_deck()
    if cur:
        from . import cli
        try:
            d = json.loads(env.deck_file().read_text())
            cli.write_current(store.stabilize_deck(d))
        except (OSError, ValueError):
            pass
    n = sum(1 for it in pool if it.get("thumb"))
    say(f"{n}/{len(pool)} thumbnails and set cards ready in {time.time() - t:.1f} s ({library.tilde(store.root())})")
    return 0


def cmd_tidy(a) -> int:
    keep = set()
    for it in library.items():
        for f in ([it["file"]] if it["kind"] == "picture" else it["files"]):
            try:
                keep.add(store.digest(f))
            except OSError:
                pass
    # An edited set can reference a stored picture after its original or library entry moves.
    for entry in deckmod.all_decks():
        look = deckmod.resolve(entry["name"])
        sets = look.get("wallpapers") or {}
        for path in [look.get("wallpaper"), *(sets.get("continuation") or []), *(sets.get("variants") or [])]:
            if path and Path(path).is_file():
                keep.add(store.digest(path))
    gone = store.tidy(keep, dry_run=a.dry_run)
    say(f"{'would remove' if a.dry_run else 'removed'} {len(gone)} store file(s) nothing uses")
    return 0


def panel_choices(deck: dict, mode: str) -> list[dict]:
    """Current paths match the installed order control; pack panels remain available to put back."""
    originals = (deck.get("_resolved") or {}).get("wallpaper_sources", {})
    active = (deck.get("wallpapers") or {}).get(mode) or []
    if not deck.get("name"):
        return []
    original = deckmod.resolve(deck["name"], use_overrides=False)
    shipped = (original.get("wallpapers") or {}).get(mode) or []
    shipped_by_hash = {store.digest(path): path for path in shipped if Path(path).is_file()}
    represented = {store.digest(path) for path in active if Path(path).is_file()}
    paths = dict.fromkeys([*active, *(path for digest, path in shipped_by_hash.items() if digest not in represented)])
    rows = []
    for path in paths:
        image = Path(path)
        if not image.is_file():
            continue
        source = Path(originals.get(path) or shipped_by_hash.get(store.digest(path)) or path)
        label = source.stem.replace("-", " ").replace("_", " ")
        rows.append({"value": path, "label": label, "help": source.name,
                     "thumb": str(store.thumb(path, make=False) or image)})
    return rows


def stage(deck: dict) -> dict:
    """What Studio's wallpaper stages draw with: the picture in use and one that looks different, the first two panels of
    the set in use, both of this Deck's sets, how long a change takes, how a picture fits, the screens with the desktop
    each one is on, and how many desktops there are."""
    now = deck.get("wallpaper") or ""
    pool = [it for it in library.step_pool() if not it.get("current") and it["file"] != now]
    after = next((it["file"] for it in pool if it.get("deck") != deck.get("name")), now)
    panels = deckmod.wallpaper_set(deck)

    screens = []
    for m in walls.hypr_monitors():
        turned = (m.get("transform") or 0) % 2 == 1
        width, height = (m["height"], m["width"]) if turned else (m["width"], m["height"])
        screens.append({"name": m["name"], "x": m["x"], "y": m["y"], "width": width, "height": height, "scale": m.get("scale") or 1,
                        "desktop": (m.get("activeWorkspace") or {}).get("id") or 1})

    def sized(files):
        return [{"file": str(p), "width": size[0], "height": size[1]} for p in files if p and (size := store.image_size(p))]

    fill = (deck.get("noctalia") or {}).get("wallpaper_fill", "keep")
    if fill == "keep":
        ok, said = noctalia.msg("config-get", "wallpaper.fill_mode")
        fill = said.strip().strip('"') if ok else ""
    sets = deck.get("wallpapers") or {}
    try:
        desktops = int((env.config_dir() / "workspaces.count").read_text())
    except (OSError, ValueError):
        desktops = 3        # core/libexec/bro-workspaces keeps no file for its default
    # A living picture (rain/LIVING.md) comes with a short film of itself, for the tile that lets it move.
    scene = str((deck.get("live") or {}).get("wallpaper") or "")
    films = env.ROOT / "rain/scenes" / scene / "moving.mp4", env.ROOT / "longboard/decks" / str(deck.get("name")) / "moving.mp4"
    film = next((one for one in films if one.is_file()), films[0])
    own = (deck.get("_resolved") or {}).get("wallpaper_sources", {}).get(now, now)
    living = str(film) if scene.isidentifier() and film.is_file() and Path(own).parent.name == deck.get("name") else ""
    return {"living": living, "pictures": sized([now, after]), "panels": sized((panels if len(panels) > 1 else [now, after])[:2]),
            "sets": {mode: sized(sets.get(mode) or []) for mode in ("continuation", "variants")},
            "rule": sets.get("rule", "cycle"), "desktops": desktops,
            "ms": library.CROSSFADES[library.crossfade() or "full"], "fill": fill or "crop", "screens": screens}


def cmd_choices(a) -> int:
    """Choices with the current one marked, as JSON (HyprBro Customize's `choices_from` for the switches)."""
    if a.key == "folders":
        say(json.dumps(folder_choices()))
        return 0
    if a.key == "shades":
        from . import shades
        return shades.main()
    try:
        d = json.loads(env.deck_file().read_text())
    except (OSError, ValueError):
        d = {}
    if a.key in {"continuation", "variants"}:
        say(json.dumps(panel_choices(d, a.key)))
        return 0
    if a.key == "stage":
        say(json.dumps(stage(d)))
        return 0
    if a.key == "mode":
        cur = (d.get("wallpapers") or {}).get("mode", "single")
        rows = [("single", "One picture", "the same picture on every desktop", "photo"),
                ("continuation", "Infinite", "one scene that continues from desktop to desktop (a seamless loop)", "arrows-right"),
                ("variants", "Variations", "a different picture on each desktop (a set)", "layers-subtract")]
    elif a.key == "colors":
        cur = (d.get("noctalia") or {}).get("palette", "wallpaper")
        rows = [("wallpaper", "From the picture", "the bar and panels take their colors from the picture you see", "palette"),
                ("deck", "The deck's palette", "the deck's fixed colors, whatever the picture", "cards"),
                ("builtin", "Built-in", "the built-in palette named in Shell appearance", "palette"),
                ("keep", "Keep current colors", "leave the bar and panels as they are", "pin")]
    elif a.key == "follow-deck":
        cur = "on" if library.follow_deck() else "off"
        rows = [("on", "Each deck its own art", "riding another deck shows that deck's art; your pick waits on the deck you made it on", "cards"),
                ("off", "My pick everywhere", "your pick stays when you ride another deck", "pin")]
    else:
        rows, cur = [("keep", "Keep it", "keep the picture you are trying (its colors follow)", "check"),
                     ("undo", "Go back", "back to what you had before trying", "arrow-back-up")], None
    choices = [{"value": v, "label": l, "help": h, "glyph": g, "current": v == cur}
               for v, l, h, g in rows]
    if a.key == "follow-deck":
        art = env.LONGBOARD_DIR / "customize" / "previews" / "preferences"
        for choice in choices:
            choice["image"] = str(art / f"follow-deck-{choice['value']}.webp")
    say(json.dumps(choices))
    return 0


def cmd_pick(a) -> int:
    from . import wallpick
    return wallpick.main(a)


def build_parser():
    p = Parser(prog="bro wallpaper", description="Pick your wallpaper: the deck's own art, the BrOS collection, or yours.")
    sp = p.add_subparsers(dest="cmd", metavar="COMMAND")
    s = sp.add_parser("status", help="what's showing and where it came from (default)")
    s.set_defaults(fn=cmd_status)
    s = sp.add_parser("pick", help="the picker: HyprBro Customize's Wallpapers page, or the window")
    s.add_argument("--window", action="store_true", help="the full-featured window (GTK4)")
    s.add_argument("--page", action="store_true", help="the HyprBro Customize page")
    s.add_argument("--screenshot", help=argparse.SUPPRESS)
    s.add_argument("--select", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_pick)
    s = sp.add_parser("list", help="every wallpaper, grouped: This deck, BrOS collection, Yours")
    s.add_argument("--json", action="store_true")
    s.add_argument("--group", choices=library.GROUPS)
    s.add_argument("--thumbs", action="store_true", help="make missing thumbnails first")
    s.set_defaults(fn=cmd_list)
    s = sp.add_parser("set", help="show a picture or a set (id, title or path; several pictures = your own set)")
    s.add_argument("ref", nargs="+")
    s.add_argument("--name", help="name for a set made from several pictures (default: my set)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--every-deck", action="store_true", help="for every deck (like follow-deck off)")
    g.add_argument("--this-deck", action="store_true", help="only for the riding deck")
    s.set_defaults(fn=cmd_set)
    s = sp.add_parser("try", help="preview a picture with the colors held (then keep or undo)")
    s.add_argument("ref", nargs="+")
    s.set_defaults(fn=cmd_try)
    s = sp.add_parser("preview-active", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_preview_active)
    s = sp.add_parser("keep", help="keep the previewed picture (the colors follow it)")
    s.set_defaults(fn=cmd_keep)
    s = sp.add_parser("undo", help="back to what you had before the last set/try")
    s.add_argument("--previous", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_undo)
    s = sp.add_parser("next", help="the next picture (This deck, BrOS collection, Yours)")
    s.set_defaults(fn=cmd_next)
    s = sp.add_parser("prev", help="the previous picture")
    s.set_defaults(fn=lambda a: cmd_next(a, -1))
    s = sp.add_parser("mode", help="one (picture) | infinite (one scene across desktops) | variants | default")
    s.add_argument("mode")
    s.set_defaults(fn=cmd_mode)
    s = sp.add_parser("add", help="add a folder (or a picture) of yours")
    s.add_argument("path", nargs="+")
    s.set_defaults(fn=cmd_add)
    s = sp.add_parser("remove", help="stop showing a folder (or picture) of yours (files untouched)")
    s.add_argument("path", nargs="+")
    s.set_defaults(fn=cmd_remove)
    s = sp.add_parser("folders", help="your wallpaper folders")
    s.set_defaults(fn=cmd_folders)
    s = sp.add_parser("colors", help="bar colors: picture | deck | builtin | keep | default")
    s.add_argument("source")
    s.set_defaults(fn=cmd_colors)
    s = sp.add_parser("follow-deck", help="on: each deck brings its own art · off: your pick goes with you")
    s.add_argument("state", choices=("on", "off", "default"))
    s.set_defaults(fn=cmd_follow)
    s = sp.add_parser("crossfade", help="how long one picture takes to become the next: full | quick | default")
    s.add_argument("speed", nargs="?")
    s.set_defaults(fn=cmd_crossfade)
    s = sp.add_parser("choices", help=argparse.SUPPRESS)
    s.add_argument("key", choices=("mode", "colors", "follow-deck", "preview", "continuation", "variants", "folders", "stage", "shades"))
    s.set_defaults(fn=cmd_choices)
    s = sp.add_parser("refresh", help="make thumbnails and set cards now (install/add do it for you)")
    s.set_defaults(fn=cmd_refresh)
    s = sp.add_parser("tidy", help="drop store copies nothing uses")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_tidy)
    return p


WRITERS = {"set", "try", "keep", "undo", "next", "prev", "mode", "add", "remove", "colors", "follow-deck", "crossfade", "refresh", "tidy"}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        a = p.parse_args(["status"])
    if a.cmd in WRITERS:
        env.require_sane_env("bro wallpaper")
    try:
        if a.cmd in WRITERS and a.cmd not in ("keep", "refresh"):
            library.load_cfg(strict=True)
        return a.fn(a)
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (deckmod.DeckError, OSError) as e:
        warn(str(e))
        return 2
    except KeyboardInterrupt:
        return 130
