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
    bro wallpaper refresh | tidy       thumbnails + set cards now / drop store copies nothing uses
See library.py for the precedence rules."""
import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

from . import deck as deckmod, env, library, noctalia, store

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


def _cur() -> str:
    cur = library.current_deck()
    if not cur:
        raise SystemExit("bro wallpaper: no deck riding yet (bro deck ride golden-era)")
    return cur


# --------------------------------------------------------------------------------------------- applying
def save_and_apply(ov: dict, before: dict, why: str, fast: bool = True, undo: bool = True) -> int:
    """Write the overrides (lint every deck they touch first), remember the undo point, re-apply the current deck.
    Fast path: a single picture replacing a single picture only needs LongBoard's own hook (Noctalia + the
    resolved deck every component reads); anything that changes the set re-rides the deck (Kickflip re-reads it)."""
    from . import cli
    cur = _cur()
    deckmod.write_overrides(ov)
    for n in ([cur] if not ov.get("all") else [e["name"] for e in deckmod.all_decks()]):
        try:
            errors, _w = deckmod.lint_resolved(deckmod.resolve(n))
        except deckmod.DeckError as e:
            errors = [str(e)]
        if errors:
            deckmod.write_overrides(before)
            for e in errors:
                warn(f"error ({n}): {e}")
            warn("nothing changed")
            return 2
    if undo:
        env.atomic_write(undo_file(), json.dumps({"overrides": before, "why": why, "at": time.time()}) + "\n")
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
    mine = (ov.get("decks") or {}).get(d, {})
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
    rc = save_and_apply(ov, before, "try", fast=not mode, undo=not session)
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
    undo_file().unlink(missing_ok=True)
    from . import cli
    rc = cli.run_hooks(env.deck_file(), only=["longboard"])     # the colors follow the picture again
    say("kept")
    return 1 if rc else 0


def cmd_undo(a) -> int:
    try:
        u = json.loads(undo_file().read_text())
    except (OSError, ValueError):
        warn("nothing to undo")
        return 1
    noctalia.release_colors()
    undo_file().unlink(missing_ok=True)
    rc = save_and_apply(u["overrides"], deckmod.read_overrides(), "undo", undo=False)
    if rc == 0:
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
    return save_and_apply(overrides, before, f"reset {key}", fast=False)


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
    rc = save_and_apply(ov, before, "mode", fast=False)
    if rc == 0:
        say(f"wallpapers: {dict(single='one picture', continuation='infinite', variants='variations')[mode]}")
    return rc


def cmd_add(a) -> int:
    c = library.load_cfg()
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
    library.save_cfg(c)
    store.flush()
    return rc


def cmd_remove(a) -> int:
    c = library.load_cfg()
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
    c["folders"] = fl
    library.save_cfg(c)
    return 0


def folder_choices() -> list[dict]:
    paths = dict.fromkeys(os.path.abspath(library.expand(str(entry)))
                          for entry in library.registered_folders(library.load_cfg()))
    rows = []
    for path in paths:
        missing = not Path(path).is_dir()
        label = library.tilde(path)
        rows.append({"value": path, "label": f"{label} (missing)" if missing else label, "missing": missing})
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
    rc = save_and_apply(ov, before, "colors")
    if rc == 0:
        say("bar colors: " + {"wallpaper": "from the picture", "deck": "the deck's own palette",
                              "builtin": "Noctalia's built-in palette", "keep": "leave the current palette"}[v])
    return rc


def cmd_follow(a) -> int:
    on = a.state in ("on", "yes", "true")
    c = library.load_cfg()
    was = library.follow_deck(c)
    c["follow_deck"] = on
    library.save_cfg(c)
    if was != on:
        # move the current pick to where picks now live, so what you see doesn't change
        cur = library.current_deck()
        ov = deckmod.read_overrides()
        before = copy.deepcopy(ov)
        src, dst = (ov["all"], ov["decks"].setdefault(cur, {})) if on else (ov["decks"].get(cur, {}), ov["all"])
        for k in ("wallpaper", "wallpapers"):
            if k in src:
                dst[k] = src.pop(k)
        if cur and cur in ov["decks"] and not ov["decks"][cur]:
            ov["decks"].pop(cur)
        if ov != before:
            deckmod.write_overrides(ov)
    say("follow-deck on: each deck brings its own art; your pick stays with the deck you made it on" if on else
        "follow-deck off: your pick goes with you to every deck")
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


def cmd_choices(a) -> int:
    """Choices with the current one marked, as JSON (HyprBro Customize's `choices_from` for the switches)."""
    if a.key == "folders":
        say(json.dumps(folder_choices()))
        return 0
    try:
        d = json.loads(env.deck_file().read_text())
    except (OSError, ValueError):
        d = {}
    if a.key in {"continuation", "variants"}:
        say(json.dumps(panel_choices(d, a.key)))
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
                ("builtin", "Noctalia built-in", "the built-in palette named in Shell appearance", "palette"),
                ("keep", "Keep current colors", "leave Noctalia's palette selection alone", "pin")]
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
    p = argparse.ArgumentParser(prog="bro wallpaper", description="Pick your wallpaper: the deck's own art, the BrOS collection, or yours.")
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
    s.add_argument("state", choices=("on", "off"))
    s.set_defaults(fn=cmd_follow)
    s = sp.add_parser("choices", help=argparse.SUPPRESS)
    s.add_argument("key", choices=("mode", "colors", "follow-deck", "preview", "continuation", "variants", "folders"))
    s.set_defaults(fn=cmd_choices)
    s = sp.add_parser("refresh", help="make thumbnails and set cards now (install/add do it for you)")
    s.set_defaults(fn=cmd_refresh)
    s = sp.add_parser("tidy", help="drop store copies nothing uses")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_tidy)
    return p


WRITERS = {"set", "try", "keep", "undo", "next", "prev", "mode", "add", "remove", "colors", "follow-deck", "refresh", "tidy"}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        a = p.parse_args(["status"])
    if a.cmd in WRITERS:
        env.require_sane_env("bro wallpaper")
    try:
        return a.fn(a)
    except deckmod.DeckError as e:
        warn(str(e))
        return 2
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 130
