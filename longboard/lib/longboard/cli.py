"""bro longboard (alias: bro deck) — pick and ride theme presets."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import colors, deck as deckmod, env, parked, schema

sys.path.append(str(env.ROOT / "core/lib"))
from quick_args import Parser  # noqa: E402

USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def say(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"bro deck: {msg}", file=sys.stderr, flush=True)


_SAID: set[str] = set()


def warn_once(msg: str) -> None:
    """One line per command run, however many rides it takes."""
    if msg not in _SAID:
        _SAID.add(msg)
        warn(msg)


def swatch(c: str, width: int = 2) -> str:
    if not USE_COLOR:
        return c
    r, g, b, _ = colors.parse(c)
    return f"\x1b[48;2;{round(r*255)};{round(g*255)};{round(b*255)}m{' ' * width}\x1b[0m"


def gradient_bar(cols: list[str], width: int = 42) -> str:
    if not USE_COLOR:
        return " ".join(cols)
    out = []
    for i in range(width):
        t = i / max(1, width - 1) * (len(cols) - 1)
        j = min(int(t), len(cols) - 2) if len(cols) > 1 else 0
        c = colors.mix(cols[j], cols[min(j + 1, len(cols) - 1)], t - j) if len(cols) > 1 else cols[0]
        out.append(swatch(c, 1))
    return "".join(out)


def current_name() -> str | None:
    f = env.state_dir() / "longboard" / "current"
    try:
        name = f.read_text().strip()
        return deckmod.canonical(name) if name else None
    except OSError:
        pass
    try:
        return deckmod.canonical(json.loads(env.deck_file().read_text())["name"])
    except (OSError, ValueError, KeyError):
        return None


def default_deck() -> str:
    """The deck a missing current deck falls back to: the built-in one tagged "default" (golden-era)."""
    for e in deckmod.all_decks(include_user=False):
        try:
            if "default" in (deckmod.load_json(e["path"]).get("tags") or []):
                return e["name"]
        except deckmod.DeckError:
            pass
    return "golden-era"


def _title_of(name: str) -> str:
    try:
        return deckmod.resolve(name, use_overrides=False)["title"]
    except deckmod.DeckError:
        return name


def riding_now(park: bool = False) -> str | None:
    """The current deck, or the default deck (said once) when this release does not have the one that was riding.
    `park`: this is a ride, so the missing deck is also remembered (parked.json) for a release that has it."""
    name = current_name()
    if not name:
        return None
    try:
        deckmod.find(name)
        return name
    except deckmod.DeckError:
        pass
    fallback = default_deck()
    title = _title_of(fallback)
    if park:
        parked.park_deck(name, fallback=fallback)
    warn_once(f"the deck you were riding ({name}) is not in this release; riding {title} instead "
              f"(your settings for it are kept)")
    return fallback


def riding_current() -> str | None:
    """The deck "ride current" rides: first whatever was parked for a release that has it again, else riding_now."""
    back = parked.restore(say, current_name())
    if back:
        say(f"{_title_of(back)} is back in this release; riding it again")
        return back
    return riding_now(park=True)


# ------------------------------------------------------------------------------------- hooks
def run_hooks(deck_path: Path, only: list[str] | None = None, *, edit=False) -> int:
    """Run the full ride in phases, or just the requested hooks in order."""
    root = str(env.ROOT)
    e = dict(os.environ, HYPRBRO_ROOT=root, HYPRBRO_DECK=str(deck_path),
             HYPRBRO_CONFIG=str(env.config_dir()), HYPRBRO_STATE=str(env.state_dir()))
    e["HYPRBRO_DECK_EDIT"] = "1" if edit else "0"
    helper = env.ROOT / "core" / "lib" / "hooks.sh"
    if only:
        # explicit list (longboard's own install hook: not registered yet, so no registry filter here), but
        # still one batch: one reload or one round of live evals at the end (core's bro_reload_commit)
        outer_batch = bool(os.environ.get("HYPRBRO_BATCH"))
        fails = 0
        for comp in only:
            if comp != "longboard" and not env.installed(comp):
                warn(f"{comp} is not installed: its deck hook does not run")
                continue
            h = env.ROOT / comp / "hooks" / "deck"
            if os.access(h, os.X_OK):
                fails += subprocess.run([str(h), str(deck_path)], env=dict(e, HYPRBRO_BATCH="1")).returncode != 0
        if helper.is_file() and not outer_batch:
            subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_reload_commit'], env=e)
        return fails
    if helper.is_file():
        ride = ["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_run_ride "$1"', "bro", str(deck_path)]
        if edit or os.environ.get("HYPRBRO_BATCH"):   # a changed setting leaves alone what it did not change
            return subprocess.run(ride, env=e).returncode
        from . import moment
        return moment.run(ride, e, json.loads(deck_path.read_text()))
    warn("core/lib/hooks.sh missing; running only longboard's own hook")
    h = env.LONGBOARD_DIR / "hooks" / "deck"
    return subprocess.run([str(h), str(deck_path)], env=e).returncode


@deckmod.publishing("RIDE")
def write_current(d: dict) -> Path:
    # every wallpaper path the deck hands out points into the content-addressed store (store.py): releases get
    # pruned, user pictures get moved; the store copy stays
    from . import store
    d = store.stabilize_deck(d)
    p = env.deck_file()
    try:
        previous = json.loads(p.read_text())
        timestamp = previous["_resolved"]["at"]
        candidate = dict(d["_resolved"], at=timestamp)
        same = isinstance(timestamp, str) and dict(d, _resolved=candidate) == previous
    except (OSError, ValueError, KeyError, TypeError):
        same = False
    if not same:
        env.atomic_write(p, json.dumps(d, indent=2, sort_keys=False) + "\n")
    env.write_if_changed(env.state_dir() / "longboard" / "current", deckmod.saved_id(d["name"]) + "\n")
    return p


def _runnable_components() -> list[str]:
    """Components a ride reaches right now: registered (core's registry), not on hold, with a deck hook."""
    st = env.state_dir()
    reg = st / "installed"
    out = []
    for h in sorted(env.ROOT.glob("*/hooks/deck")):
        comp = h.parent.parent.name
        if reg.is_dir() and not (reg / comp).exists() and comp != "longboard":
            continue
        hold = st / "hold" / comp
        try:
            if hold.exists() and "by=registry" not in hold.read_text():
                continue
        except OSError:
            continue
        out.append(comp)
    return out


def _classes_of_name(name: str | None) -> list[str]:
    from . import optin
    if not name:
        return []
    try:
        p, _d, _o = deckmod.find(name)
        return optin.classes_of(deckmod.load_json(p))
    except deckmod.DeckError:
        return []


def _cannot_ride(name: str, d: dict) -> str:
    """Whose deck file is wrong and what to ride meanwhile, in the words a person says."""
    from . import optin
    titles = _deck_titles()
    other = next((n for n in [default_deck()] + optin.rotation(deckmod.all_decks(include_user=False), deckmod.resolve)
                  if n != name), "golden-era")
    title = d.get("title") or titles.get(name, name)
    ride = f"bro ride {_deck_words(other, titles)}"
    try:
        path, _dir, origin = deckmod.find(name)
    except deckmod.DeckError:
        path, origin = None, "builtin"
    if origin == "user":
        shown = str(path).replace(str(env.home()), "~", 1)
        return f"your deck file {shown} has a problem (above), so {title} can't ride; fix that line, or ride another deck: {ride}"
    return f"this release's {title} deck has a problem (above), which is our bug; ride another deck: {ride}"


def do_ride(name: str, hooks: bool = True, only: list[str] | None = None, quiet: bool = False, yes: bool = False,
            explicit: bool = False, edit: bool = False) -> int:
    from . import optin
    name = deckmod.canonical(name)
    prev = current_name()
    d, errors, warnings, left_out = deckmod.resolve_for_ride(name)
    for w in d["_resolved"]["set_aside"]:
        warn_once(f"warning: {w}")
    for w in warnings:
        warn(f"warning: {w}")
    if left_out:
        warn_once(f"warning: your saved settings for {' and '.join(left_out)} do not work with {d['title']} "
                  f"({name}), so it rides without them for now (nothing was deleted; see them with: bro deck overrides)")
    if errors:
        for e in errors:
            warn(f"error: {e}")
        warn(_cannot_ride(name, d))
        return 2
    classes = optin.deck_classes(d)
    sess = optin.session()
    came_from = (sess or {}).get("came_from") if _classes_of_name(prev) else prev
    if classes and not optin.acknowledged(name, classes):
        # house rule 9: riding an opt-in deck IS the opt-in, so the first ride says what's coming and asks once
        try:
            ok, via = optin.ask(d, came_from, yes)
        except optin.NeedsConsent as e:
            for line in str(e).splitlines():
                warn(line)
            warn(f"riding {name} needs one yes from you (asked once, remembered): bro deck ride {name} --yes")
            return 3
        if not ok:
            say(f"ok, not riding {d['title']}. Nothing changed.")
            return 1
        optin.acknowledge(name, classes, via)
    ending = optin.leaving(classes)
    restored: list[str] = []
    if ending:
        ov, restored = optin.restore(ending, deckmod.read_overrides(), classes)
        if restored:
            deckmod.write_overrides(ov)
            d = deckmod.resolve_for_ride(name)[0]
    if classes:
        glitchy = sorted({p[0] for p in optin.hits(d, classes)})
        optin.begin(name, classes, came_from, deckmod.read_overrides(),
                    [c for c in _runnable_components() if c in glitchy])
    if hooks and not only and not os.environ.get("HYPRBRO_BATCH"):
        # from here on the look is owed: bro_run_ride (core/lib/hooks.sh) takes the note over, sign-in reads it
        (env.state_dir() / "ride.unfinished").write_text("paint\n")
    p = write_current(d)
    if explicit:
        from . import noctalia
        parked.clear_deck()
        noctalia.release_colors()   # a wallpaper only tried on held the colors of the Deck before
    if not quiet:
        say(f"🛹 riding {d['title']} ({name})  — {d['blurb']}")
        if classes:
            say(f"   {optin.mark(classes)} · panic key SUPER+CTRL+ALT+B · back: bro deck ride {came_from or 'golden-era'}")
    rc = 0
    if not hooks:
        say(f"wrote {p} (hooks skipped)")
    else:
        fails = run_hooks(p, only, edit=edit and prev == name)
        if fails:
            warn(f"{fails} hook(s) failed; the deck is set, the rest applied")
            rc = 1
    if ending:
        optin.end()
        what = ", ".join(ending.get("classes") or [])
        if not quiet:
            say(f"   {what} is off again: {ending['deck']} switched it on, {d['title']} doesn't.")
        for r in restored:
            say(f"   took out {r}: it came on while {ending['deck']} rode (keep it: set it again now)")
        missed = [c for c in ending.get("components") or [] if c not in _runnable_components()]
        if hooks and missed:
            warn(f"{', '.join(missed)} didn't get this ride (on hold or not installed): their {what} effects stay "
                 f"until they do (bro hooks release …, then bro deck ride current)")
    return rc


# ------------------------------------------------------------------------------------- commands
def cmd_list(a) -> int:
    cur = current_name()
    rows = []
    for e in deckmod.all_decks():
        try:
            raw = deckmod.load_json(e["path"])
            d = deckmod.resolve(e["name"])
            rows.append((e, raw, d, None))
        except deckmod.DeckError as ex:
            rows.append((e, {}, None, str(ex)))
    from . import optin
    if a.json:
        out = []
        for e, raw, d, err in rows:
            cls = optin.deck_classes(d) if d else []
            m = optin.mark(cls)
            title = d["title"] if d else None
            picture, film = deckmod.picture(e["path"], e["name"]), deckmod.film(e["path"])
            out.append({"name": e["name"], "origin": e["origin"], "path": str(e["path"]), "dir": str(e["path"].parent),
                        "title": title, "blurb": d["blurb"] if d else None,
                        # pickers: the label is the plain title (a longer one truncates on a tile); the opt-in mark is
                        # in "mark" and opens the blurb, and Studio adds its Opt-in chip. auto_pick false = never in a rotation
                        "label": title,
                        "help": (d["blurb"] if d else None),
                        "picture": picture and str(picture), "film": film and str(film),
                        "opt_in": cls, "mark": m or None, "auto_pick": bool(d) and not cls,
                        "current": e["name"] == cur, "error": err})
        say(json.dumps(out, indent=2))
        return 0
    for e, raw, d, err in rows:
        mark = "▶" if e["name"] == cur else " "
        if err:
            say(f" {mark} {e['name']:<16} (broken: {err})")
            continue
        tag = " [yours]" if e["origin"] == "user" else ""
        m = optin.mark(optin.deck_classes(d))
        if m:
            tag += f" \x1b[1;38;2;255;214;64m[{m}]\x1b[0m" if USE_COLOR else f" [{m}]"
        bar = gradient_bar(deckmod.effective_colors(d)["border"], 12)
        say(f" {mark} {e['name']:<16} {bar}  {d['title']}{tag} — {d['blurb']}")
    return 0


def cmd_surprise(a) -> int:
    """Ride a random deck (never the riding one, never an opt-in deck)."""
    import random
    from . import optin
    cur = current_name()
    pool = [n for n in optin.rotation(deckmod.all_decks(), deckmod.resolve) if n != cur]
    if not pool:
        warn("no other deck to surprise you with")
        return 1
    rng = random.Random(a.seed) if a.seed is not None else random.SystemRandom()
    pick_ = rng.choice(sorted(pool))
    if a.dry_run:
        say(pick_)
        return 0
    return do_ride(pick_, explicit=True)


def cmd_ride(a) -> int:
    name = a.deck
    current = name in ("current", ".")
    if current:
        name = riding_current()
        if not name:
            warn("no current deck yet")
            return 1
    return do_ride(name, hooks=not a.no_hooks, only=a.only, yes=a.yes, explicit=not current)


def cmd_current(a) -> int:
    p = env.deck_file()
    if not p.exists():
        say("no deck riding yet (bro deck ride golden-era)")
        return 1
    if a.path:
        say(str(p))
        return 0
    d = json.loads(p.read_text())
    if a.json:
        say(json.dumps(d, indent=2))
        return 0
    r = d.get("_resolved", {})
    say(f"{d['name']}: {d['title']} — {d['blurb']}")
    say(f"  chain: {' → '.join(r.get('chain', []))}   overrides: {', '.join(r.get('overrides') or []) or 'none'}")
    say(f"  file:  {p}   (resolved {r.get('at', '?')})")
    try:
        deckmod.find(d["name"])
    except deckmod.DeckError:
        say(f"  note:  this release has no deck called {d['name']}; bro deck ride current rides {default_deck()} instead")
    return 0


def cmd_show(a) -> int:
    d = deckmod.resolve(a.deck, use_overrides=not a.raw)
    say(json.dumps(d, indent=2))
    return 0


def cmd_get(a) -> int:
    which = a.deck or riding_now() or "golden-era"
    d = deckmod.resolve(which)
    try:
        v = deckmod.get_path(d, a.key)
    except KeyError:
        warn(f"no key {a.key}")
        return 1
    say(json.dumps(v) if not isinstance(v, str) else v)
    _say_source(which, a.key)
    return 0


def _say_source(deck_name, key) -> None:
    """One line on stderr: which layer supplies the effective value."""
    try:
        deck_name = deckmod.canonical(deck_name)
        ov = deckmod.read_overrides()
        mine = ov["decks"].get(deck_name) or {}
        title = _title_of(deck_name)
        every, own = _in_layer(ov["all"], key), _in_layer(mine, key)
        if key in deckmod.SYSTEM_FONTS or key in deckmod.SYSTEM_APPEARANCE and every is not _NONE:
            source = "your setting for every deck" if every is not _NONE else "the system default"
            if key.endswith("_size") and every is _NONE and _in_layer(ov["all"], key[:-5]) is not _NONE:
                source = "your shared font"
            saved = f" ({title}'s own setting is saved but inactive)" if own is not _NONE else ""
            warn(f"from: {source}{saved}")
        elif own is not _NONE and key in deckmod.passed_over(ov):
            warn(f"from: your setting for every deck ({title}'s own is saved for when each Deck has its own wallpaper)")
        elif own is not _NONE:
            hidden = f" (your every-deck value {json.dumps(every)} is hidden here)" if every is not _NONE else ""
            warn(f"from: your setting for {title} only{hidden}")
        elif every is not _NONE:
            warn("from: your setting for every deck")
        else:
            warn(f"from: {title}'s default")
    except Exception:
        pass


_NONE = object()


def _in_layer(layer, key):
    try:
        return deckmod.get_path(layer, key)
    except KeyError:
        return _NONE


def cmd_preview(a) -> int:
    d = deckmod.resolve(a.deck)
    pal, w = d["palette"], d["window"]
    eff = deckmod.effective_colors(d)
    say(f"\n  {d['title']}  ({d['name']})")
    say(f"  {d['blurb']}\n")
    say("  border  " + gradient_bar(eff["border"]) + ("   rotates every %gs" % w["border_period"] if len(eff["border"]) > 1 and w["border_period"] else ""))
    if w["glow"]:
        say("  glow    " + gradient_bar(eff["glow"]) + f"   {w['glow_range']}px")
    say("  palette " + " ".join(swatch(pal[k], 3) for k in ("bg", "surface", "muted", "fg", "accent", "accent2", "good", "warn", "bad")))
    say("          bg  surf mute fg  acc acc2 good warn bad")
    say(f"  windows rounding {w['rounding']} (power {w['rounding_power']}), border {w['border']}px, "
        f"opacity {w['opacity_active']}/{w['opacity_inactive']}")
    blur = f"{w['blur_variant']} size {w['blur_size']} × {w['blur_passes']} passes" if w["blur"] else "off"
    say(f"  glass   blur {blur}; wobble {'on' if w['wobble'] else 'off'}; motion blur {'on' if w['motion_blur'] else 'off'}; "
        f"animations {d['animations']['preset']}")
    dr = d.get("drip", {})
    say(f"  fx      close {dr.get('close')} ({dr.get('fire')} fire), open {dr.get('open')}, cube backdrop "
        f"{d.get('kickflip', {}).get('backdrop')}, plasma {'on' if d.get('plasma', {}).get('enabled') else 'off'}")
    say(f"  shell   noctalia palette: {d['noctalia']['palette']}, motif {d['motif']}")
    say(f"  wall    {d.get('wallpaper') or '(none)'}")
    img = deckmod.picture(deckmod.find(a.deck)[0], d["name"])
    if img:
        if a.open:
            subprocess.Popen(["xdg-open", str(img)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif (os.environ.get("KITTY_WINDOW_ID") or os.environ.get("TERM") == "xterm-kitty") and shutil.which("kitty") and sys.stdout.isatty():
            say("")
            subprocess.run(["kitty", "+kitten", "icat", "--align", "left", str(img)])
        else:
            say(f"  card    {img}  (--open to view)")
    say("")
    return 0


def cmd_new(a) -> int:
    from . import owndecks
    a.title = a.title or owndecks.title_of(a.name)
    a.name = owndecks.new_id(a.name)
    dest = env.user_decks_dir() / a.name
    if dest.exists():
        warn(f"{dest} already exists")
        return 1
    base = deckmod.canonical(a.base or current_name() or "golden-era")
    deckmod.find(base)
    body = {"name": a.name, "title": a.title,
            "blurb": a.blurb or f"My spin on {base}.", "extends": base}
    dest.mkdir(parents=True)
    env.atomic_write(dest / "deck.json", json.dumps(body, indent=2) + "\n")
    say(f"new deck {a.name} (extends {base}): {dest / 'deck.json'}")
    say(f"  tweak it:  bro deck set --deck {a.name} window.rounding 20")
    say(f"  wallpaper: drop a wallpaper.jpg next to deck.json and set \"wallpaper\": \"wallpaper.jpg\"")
    say(f"  ride it:   bro deck ride {a.name}")
    return 0


def _own_deck(name):
    def run(a) -> int:
        from . import owndecks
        return getattr(owndecks, name)(a)
    return run


def scope_flags(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--deck", help="override this deck (default: the riding one)")
    group.add_argument("--all", action="store_true", help="override every deck")
    parser.add_argument("--no-apply", action="store_true")

def _scope(a, keys=()) -> tuple[str, str | None]:
    if a.all:
        return "all", None
    name = a.deck or riding_now()
    if not name:
        raise deckmod.DeckError("no current deck: pass --deck NAME or --all")
    if keys and deckmod.passed_over(deckmod.read_overrides()).intersection(keys):
        if a.deck:
            raise deckmod.DeckError(deckmod.ONE_FOR_EVERY)
        return "all", None      # what you see is your pick for every Deck, so that is what changes
    name = deckmod.canonical(name)
    deckmod.find(name)
    return "deck", name


def _spoken_setting(key: str) -> str:
    """How a person says a deck key: its area and key words in the setting index ("cursor lean"), found the way
    lingo's `@person-settings` finds them (first row outside the deck area); the key with spaces if it has none."""
    try:
        areas = json.loads((env.ROOT / "lingo" / "catalog" / "setting-index.json").read_text())["areas"]
        for area, data in areas.items():
            if area == "deck":
                continue
            for row in data["keys"].values():
                if row.get("full_key") == key:
                    return f"{area} {row['key']}".replace("-", " ").replace("_", " ")
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return key.replace(".", " ").replace("_", " ").replace("-", " ")


def _deck_titles() -> dict:
    """Deck name -> the title its deck file gives it ("golden-era" -> "Golden Era"); the name when there is none."""
    out = {}
    for entry in deckmod.all_decks():
        try:
            title = deckmod.load_json(entry["path"]).get("title")
        except (deckmod.DeckError, OSError):
            title = None
        out[entry["name"]] = title if isinstance(title, str) and title else entry["name"]
    return out


def _deck_words(deck_name: str, titles: dict) -> str:
    """A deck's name as a person says it ("golden era")."""
    return titles.get(deck_name, deck_name).lower().replace("-", " ").replace("_", " ")


def _note_copies(overrides: dict, keys: list) -> None:
    """Say which decks keep their own copy of a key just saved or cleared for every deck (never touches them)."""
    titles = _deck_titles()
    for deck_name, layer in sorted(overrides["decks"].items()):
        for key in keys:
            if isinstance(layer, dict) and _in_layer(layer, key) is not _NONE:
                spoken = _spoken_setting(key)
                if key in deckmod.SYSTEM_FONTS or (key in deckmod.SYSTEM_APPEARANCE
                                                  and _in_layer(overrides["all"], key) is not _NONE):
                    say(f"  note: {titles.get(deck_name, deck_name)}'s own {spoken} stays saved but inactive. "
                        "Your system setting applies on every deck.")
                    continue
                say(f"  note: {titles.get(deck_name, deck_name)} keeps its own {spoken} ({json.dumps(_in_layer(layer, key))}), "
                    f"which wins while you ride it. To give it yours: bro let {_deck_words(deck_name, titles)} follow my {spoken}")


def _note_riding(overrides: dict, name: str, keys) -> None:
    """A value saved for every deck that the riding deck's own saved one hides: say so, and how to drop that one."""
    hidden = deckmod.passed_over(overrides)
    for key in keys:
        own = _in_layer(overrides["decks"].get(name) or {}, key)
        if own is not _NONE and key not in hidden:
            spoken = key.replace(".", " ").replace("_", " ")
            say(f"  note: {_title_of(name)} keeps its own {spoken} ({json.dumps(own)}), "
                f"which wins while you ride it. Drop it: bro deck unset {key} --deck {name}")


def _refused_save(values: dict, error: str) -> str:
    # Studio shows this one line, so the reason is in it.
    shown = ", ".join(f"{k} {json.dumps(v)}" for k, v in values.items())
    return f"{shown} {'doesn' if len(values) == 1 else 'don'}'t work here: {error}; nothing was saved"


def save_values(a, values: dict, *, clear=()) -> int:
    scope, name = _scope(a, values)
    if scope != "all" and any(key in deckmod.SYSTEM_FONTS for key in values):
        warn("Fonts apply to every deck. Use --all to change yours.")
        return 2
    overrides = deckmod.read_overrides()
    layer = overrides["all"] if scope == "all" else overrides["decks"].setdefault(name, {})
    # lint: what is already saved is checked the way a ride reads it (sanitized), the new values exactly as given,
    # and only an error the new values add refuses the save. The file keeps every stored value as it was.
    titles = {e["name"]: e.get("title") or e["name"] for e in deckmod.all_decks()}
    trial = deckmod.sanitized_overrides(overrides, titles)
    tlayer = trial["all"] if scope == "all" else trial["decks"].setdefault(name, {})
    removed = []
    for key in clear:
        deckmod.unset_path(tlayer, key)
        if deckmod.unset_path(layer, key):
            removed.append(key)
    if not values and not removed:
        say("Already using the inherited settings.")
        return 0
    for key, value in values.items():
        deckmod.set_path(tlayer, key, value)
    for key, value in values.items():
        deckmod.set_path(layer, key, value)
    if scope == "deck" and not layer:
        overrides["decks"].pop(name, None)
    check = [name] if name else [entry["name"] for entry in deckmod.all_decks()]
    for deck_name in check:
        errors, _ = deckmod.lint_resolved(deckmod.resolve(deck_name, overrides=trial, strict_overrides=True))
        if errors:
            before = deckmod.sanitized_overrides(deckmod.read_overrides(), titles)
            had, _ = deckmod.lint_resolved(deckmod.resolve(deck_name, overrides=before, strict_overrides=True))
            errors = [e for e in errors if e not in had]
        if errors:
            for error in errors:
                warn(f"error: {error}")
            warn(_refused_save(values, errors[0]) if values else "Reset would give this Deck invalid settings. Nothing was saved.")
            return 2
    deckmod.write_overrides(overrides)
    label = "every deck" if scope == "all" else name
    for key in removed:
        say(f"unset {key} ({label})")
    for key, value in values.items():
        say(f"set {key} = {json.dumps(value)} ({label})")
    if scope == "all":
        _note_copies(overrides, [k for k in values if schema.scope(k) == "person"])
    current = riding_now(park=not a.no_apply)
    if scope == "all" and current:
        _note_riding(overrides, current, [k for k in values if schema.scope(k) != "person"])
    if not a.no_apply and current and (scope == "all" or name == current):
        return do_ride(current, quiet=True, edit=True)
    return 0


def validate_preference(key, value):
    if key in {"palette.terminal.normal", "palette.terminal.bright"}:
        from . import noctalia
        if isinstance(value, str):
            value = [color.strip() for color in value.split(",")]
        if isinstance(value, list):
            if len(value) != len(noctalia.ANSI_ORDER):
                raise deckmod.DeckError("enter exactly eight terminal colors")
            value = dict(zip(noctalia.ANSI_ORDER, value))
    elif key in {"wallpapers.continuation", "wallpapers.variants"} and isinstance(value, list):
        from . import store
        for path in value:
            if not isinstance(path, str) or not path:
                raise deckmod.DeckError("each wallpaper must be an image path")
            image = deckmod.abspath(path, env.config_dir())
            try:
                valid = store.is_image(image) and store.image_size(image) is not None
            except OSError:
                valid = False
            if not valid:
                raise deckmod.DeckError(f"not a readable wallpaper image: {path}")
    elif key == "noctalia.builtin" and not (isinstance(value, str) and 0 < len(value.strip()) <= 80
                                            and all(c.isprintable() for c in value)):
        raise deckmod.DeckError("enter the name of a built-in palette")
    elif key == "noctalia.wallpaper_transition" and value is not None:
        from . import noctalia

        if not isinstance(value, list) or not value or any(
            not isinstance(item, str) or item not in noctalia.TRANSITIONS for item in value
        ):
            raise deckmod.DeckError("choose one or more of the wallpaper transitions")
    elif key in deckmod.FONT_NAMES and isinstance(value, str) and (fonts := _fonts()):
        size = value.rpartition(" ")[2]
        family = value[:-len(size)].strip() if size.replace(".", "", 1).isdigit() else value.strip()
        found = fonts.get(value.strip().casefold()) or fonts.get(family.casefold())
        if not found:
            raise deckmod.DeckError(f"no font here is called “{family}”. “bro style fonts” shows them all, and "
                                    "“bro set the interface font size to 13” changes the size")
        value = found if found.casefold() == value.strip().casefold() else f"{found} {size}"
    return value


def _fonts() -> dict[str, str]:
    """Installed font names by their name in any case (a sentence arrives in lower case)."""
    try:
        out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {name.strip().casefold(): name.strip() for line in out.splitlines() for name in line.split(",")}


def cmd_set(a) -> int:
    if a.key in ("name", "extends", "opt_in") or a.key.startswith(("_", "opt_in.")):
        warn(f"{a.key} cannot be overridden" + (" (an opt-in belongs to a deck file: riding that deck is the opt-in)"
                                               if a.key.startswith("opt_in") else ""))
        return 2
    value = deckmod.parse_value(a.value)
    # The Customize text field accepts a comma-separated list as well as a JSON array.
    if isinstance(value, str) and a.key in {"window.border_colors", "window.glow_colors", "palette.rainbow"}:
        value = [color.strip() for color in value.split(",")]
    if isinstance(value, str) and a.key == "window.blur_tuning":
        value = deckmod.parse_value(value)
    return save_values(a, {a.key: validate_preference(a.key, value)})


def cmd_unset(a) -> int:
    scope, name = _scope(a, () if a.deck else (a.key,))
    ov = deckmod.read_overrides()
    layer = ov["all"] if scope == "all" else ov["decks"].get(name, {})
    if not deckmod.unset_path(layer, a.key):
        if scope == "deck" and schema.scope(a.key) == "person":
            warn(f"{_deck_titles().get(name, name)} already follows your {_spoken_setting(a.key)}")
        else:
            warn(f"no override {a.key} ({'all' if scope == 'all' else name})")
        return 1
    if scope == "deck" and not layer:
        ov["decks"].pop(name, None)
    deckmod.write_overrides(ov)
    say(f"unset {a.key}")
    if scope == "all" and schema.scope(a.key) == "person":
        _note_copies(ov, [a.key])
    cur = riding_now(park=not a.no_apply)
    if not a.no_apply and cur and (scope == "all" or name == cur):
        return do_ride(cur, quiet=True, edit=True)
    return 0


def cmd_overrides(a) -> int:
    say(json.dumps(deckmod.read_overrides(), indent=2))
    return 0


def cmd_lint(a) -> int:
    names = a.decks or ([e["name"] for e in deckmod.all_decks()] if a.all or not a.decks else [])
    bad = 0
    for n in names:
        try:
            errors, warnings = deckmod.lint(n)
        except deckmod.DeckError as e:
            errors, warnings = [str(e)], []
        status = "ok" if not errors and not warnings else ("FAIL" if errors else "warn")
        say(f"{n}: {status}")
        for e in errors:
            say(f"  error: {e}")
        for w in warnings:
            say(f"  warning: {w}")
        bad += bool(errors) or (a.strict and bool(warnings))
    return 1 if bad else 0


def cmd_export(a) -> int:
    name = a.deck or current_name()
    if not name:
        warn("which deck?")
        return 2
    dest = Path(a.output) if a.output else Path.cwd()
    from . import archive
    out, left = archive.export(name, dest)
    changed = archive.changes(deckmod.canonical(name))
    say(f"exported {_title_of(name)} → {out} ({out.stat().st_size // 1024} KiB)"
        + (", with what you changed on it" if changed else "") + (" and your picture" if changed.get("wallpaper") else ""))
    if left:
        say(f"  only works on this PC, so it stays here: {', '.join(map(_spoken_setting, left))}")
    return 0


def _review_import(body, files):
    import base64
    import io
    from PIL import Image
    from . import optin
    sys.path.insert(0, str(env.ROOT / "pipeup/lib"))
    import pipeup
    picture = files.get("preview.webp") or next((v for k, v in files.items() if k.startswith("wallpaper")), None)
    uri = ""
    if picture:
        try:
            with Image.open(io.BytesIO(picture)) as image:
                if image.width * image.height <= 32_000_000:
                    image.thumbnail((1056, 594))
                    out = io.BytesIO()
                    image.convert("RGB").save(out, "PNG")
                    uri = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    name = " ".join((body.get("title") or body["name"]).split()) or body["name"]
    try:
        return pipeup.ask_deck(name, optin.mark(optin.classes_of(body)), uri)
    except pipeup.Unavailable as exc:
        raise OSError("The preview couldn’t open. Your Decks are unchanged. Try opening the file again.") from exc


def cmd_import(a) -> int:
    from . import archive
    try:
        review = os.environ.get("BROS_DECK_REVIEW") == "1"
        result = archive.import_(Path(a.file), a.as_name, a.force, confirm=_review_import if review else None)
        if result is None:
            return 0
        name, dest, warnings = result
    except (archive.ImportError_, OSError) as e:
        if review:
            subprocess.run(["notify-send", "--app-name=BrOS", "--", "Couldn’t add that Deck", str(e)], check=False)
        warn(f"import refused: {e}")
        return 2
    for w in warnings:
        warn(f"warning: {w}")
    if review:
        subprocess.run(["notify-send", "--app-name=BrOS", "--", f"{_title_of(name)} is in Studio", "Choose it under Decks."], check=False)
    say(f"imported {_title_of(name)} → {dest}")
    if a.ride:
        return do_ride(name, explicit=True)
    say(f"  ride it: bro ride {_deck_words(name, _deck_titles())}")
    return 0


def cmd_pick(a) -> int:
    from . import pick
    return pick.main(a)


def cmd_reapply(a) -> int:
    from . import noctalia
    if a.if_pending and not noctalia.pending():
        return 0
    cur = riding_current()
    if not cur:
        return 0 if a.if_pending else 1
    return do_ride(cur, quiet=True)


def cmd_doctor(a) -> int:
    cur = current_name()
    if not cur:
        say("longboard: no deck riding (bro deck ride golden-era)")
        return 1
    try:
        deckmod.find(cur)
    except deckmod.DeckError:
        say(f"longboard: the deck you were riding ({cur}) is not in this release; "
            f"bro deck ride current rides {default_deck()} instead (your settings for it are kept)")
        return 1
    try:
        errors, warnings = deckmod.lint(cur)
    except deckmod.DeckError as e:
        say(f"longboard: current deck {cur} broken: {e}")
        return 2
    from . import hypr
    frag = hypr.fragment_path()
    if errors:
        say(f"longboard: deck {cur} has errors ({errors[0]})")
        return 2
    if not frag.exists():
        say(f"longboard: riding {cur}, but {frag} is missing (bro deck ride current)")
        return 1
    say(f"longboard: riding {cur}" + (f" ({len(warnings)} warnings)" if warnings else ""))
    return 1 if warnings else 0


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="bro deck", description="LongBoard: theme presets (decks) for HyprBro.")
    sp = p.add_subparsers(dest="cmd", metavar="COMMAND")

    s = sp.add_parser("list", help="list decks (▶ = riding)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_list)

    s = sp.add_parser("ride", help="switch to a deck: resolve, write $HYPRBRO_DECK, run every hooks/deck")
    s.add_argument("deck")
    s.add_argument("--no-hooks", action="store_true", help="only write the resolved deck")
    s.add_argument("--only", nargs="+", metavar="COMP", help="run only these components' deck hooks")
    s.add_argument("--yes", action="store_true",
                   help="an opt-in deck (e.g. one that glitches on purpose): yes, I know, ride it (asked once otherwise)")
    s.set_defaults(fn=cmd_ride)

    s = sp.add_parser("surprise", help="ride a random deck (never the riding one, never an opt-in deck)")
    s.add_argument("--dry-run", action="store_true", help="only say which deck")
    s.add_argument("--seed", type=int, help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_surprise)

    s = sp.add_parser("current", help="what is riding")
    s.add_argument("--json", action="store_true", help="print the resolved deck")
    s.add_argument("--path", action="store_true", help="print the resolved deck's file")
    s.set_defaults(fn=cmd_current)

    s = sp.add_parser("show", help="print a deck resolved (extends + overrides)")
    s.add_argument("deck")
    s.add_argument("--raw", action="store_true", help="without user overrides")
    s.set_defaults(fn=cmd_show)

    s = sp.add_parser("get", help="print one resolved value, e.g. window.rounding")
    s.add_argument("key")
    s.add_argument("--deck")
    s.set_defaults(fn=cmd_get)

    s = sp.add_parser("preview", help="show a deck in the terminal (palette, look, preview card)")
    s.add_argument("deck")
    s.add_argument("--open", action="store_true", help="open the preview card in an image viewer")
    s.set_defaults(fn=cmd_preview)

    s = sp.add_parser("new", help="make your own deck (extends another)")
    s.add_argument("name")
    s.add_argument("--from", dest="base", metavar="DECK")
    s.add_argument("--title")
    s.add_argument("--blurb")
    s.set_defaults(fn=cmd_new)

    s = sp.add_parser("delete", help="delete a deck of your own (asks first; restore brings it back)")
    s.add_argument("deck", help="the deck, or current")
    s.add_argument("--yes", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(fn=_own_deck("cmd_delete"))

    s = sp.add_parser("restore", help="bring back a deck you deleted, with what you had changed on it")
    s.add_argument("deck", nargs="*", help="which (default: the last one)")
    s.set_defaults(fn=_own_deck("cmd_restore"))

    s = sp.add_parser("rename", help="give a deck of your own another name")
    s.add_argument("deck", help="the deck, or current")
    s.add_argument("name", nargs="+", help="letters, digits and spaces")
    s.set_defaults(fn=_own_deck("cmd_rename"))

    for nm, fn, hp in (("set", cmd_set, "override a key, e.g. set window.rounding 20"),
                       ("unset", cmd_unset, "drop an override")):
        s = sp.add_parser(nm, help=hp)
        scope_flags(s)
        s.add_argument("key")
        if nm == "set":
            s.add_argument("value", help="JSON (20, true, \"x\", [..]) or a bare string")
        s.set_defaults(fn=fn)

    s = sp.add_parser("overrides", help="print your overrides file")
    s.set_defaults(fn=cmd_overrides)

    s = sp.add_parser("lint", help="validate decks (schema + taste checks)")
    s.add_argument("decks", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--strict", action="store_true", help="warnings fail too")
    s.set_defaults(fn=cmd_lint)

    s = sp.add_parser("export", help="pack a deck + wallpaper into one shareable .deck file")
    s.add_argument("deck", nargs="?")
    s.add_argument("-o", "--output", help="file or directory (default: .)")
    s.set_defaults(fn=cmd_export)

    s = sp.add_parser("import", help="install a .deck file as your deck")
    s.add_argument("file")
    s.add_argument("--as", dest="as_name", metavar="NAME")
    s.add_argument("--force", action="store_true")
    s.add_argument("--ride", action="store_true")
    s.set_defaults(fn=cmd_import)

    s = sp.add_parser("pick", help="visual deck picker")
    s.add_argument("--ui", choices=["auto", "gtk", "dmenu", "fzf"], default="auto")
    s.add_argument("--screenshot", metavar="PNG", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_pick)

    s = sp.add_parser("reapply", help="apply the riding deck again (e.g. once the bar is up)")
    s.add_argument("--if-pending", action="store_true", help="only if the bar wasn't up for an earlier ride")
    s.set_defaults(fn=cmd_reapply)

    s = sp.add_parser("doctor", help="one status line")
    s.set_defaults(fn=cmd_doctor)
    return p


def join_references(argv):
    """Join exact deck references before argparse handles the rest of the command."""
    if not argv:
        return argv
    cmd, *words = argv
    named = {"get": "--deck", "set": "--deck", "unset": "--deck", "new": "--from"}.get(cmd)
    positional = cmd in ("ride", "show", "preview", "lint", "export", "delete", "rename")
    if not (named or positional):
        return argv
    out = [cmd]
    i = 0
    while i < len(words):
        word = words[i]
        attached = named and word.startswith(named + "=")
        if word == named:
            out.append(word)
            i += 1
            if i == len(words):
                break
            word = words[i]
        elif attached:
            word = word.split("=", 1)[1]
        elif not positional or word.startswith("-"):
            out.append(word)
            i += 1
            if word in ("--only", "-o", "--output"):
                # --only consumes components up to the next option.
                while i < len(words) and not words[i].startswith("-"):
                    out.append(words[i])
                    i += 1
                    if word != "--only":
                        break
            continue
        for stop in range(len(words), i + 1, -1):
            parts = [word, *words[i + 1:stop]]
            if any(p.startswith("-") for p in parts):
                continue
            candidate = " ".join(parts)
            try:
                deckmod.find(candidate)
            except deckmod.DeckError:
                continue
            word, i = candidate, stop - 1
            break
        out.append(f"{named}={word}" if attached else word)
        i += 1
    return out


def _everyday_ride(argv):
    """`ride DECK [--yes]`: what the shortcuts, the picker and a person send. The whole parser is slow to build."""
    names = [w for w in argv[1:] if w != "--yes"]
    if argv[:1] != ["ride"] or len(names) != 1 or names[0].startswith("-") or not names[0]:
        return None
    return argparse.Namespace(cmd="ride", fn=cmd_ride, deck=names[0], no_hooks=False, only=None, yes="--yes" in argv)


def main(argv=None) -> int:
    argv = join_references(sys.argv[1:] if argv is None else argv)
    a = _everyday_ride(argv)
    if a is None:
        p = build_parser()
        a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        p.print_help()
        return 0
    if a.cmd in ("ride", "set", "unset", "new", "import", "pick", "reapply", "export", "surprise",
                 "delete", "restore", "rename"):
        env.require_sane_env("bro deck")
    try:
        return a.fn(a)
    except deckmod.ReviewChanged as e:
        warn(str(e))
        return 75
    except deckmod.DeckError as e:
        hint = ""
        if a.cmd == "ride" and isinstance(e, deckmod.MissingDeck) and e.name == a.deck:
            sys.path.append(str(env.ROOT / "lingo/lib"))
            try:
                from lingo.rescue import operand_hint
                rows = ((["deck", "ride", d["name"]], "ride this desktop deck") for d in deckmod.all_decks())
                hint = operand_hint(["deck", "ride"], a.deck, rows)
            except (ImportError, OSError):
                pass  # Missing suggestions must not hide the original error.
        warn(str(e) + hint)
        return 2
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
