"""The wallpaper library: what the pickers show and what `bro wallpaper` sets.

Groups (in this order everywhere):
  deck        This deck: the riding deck's own picture, the other panels of its sets, and its sets
  collection  BrOS collection: shipped pictures (longboard/wallpapers/collection.json) + every other deck's
              picture and sets
  yours       Yours: pictures in your folders (default ~/Pictures/Wallpapers; `bro wallpaper add DIR`), files you
              dropped in, and sets you made from your own pictures

An item (`bro wallpaper list --json`):
  {id, kind: picture|set, group, title, blurb, credit, license, pick, deck, mode, file | files,
   thumb, path, current}   with --thumbs also thumbs and sizes, one for each picture
  `pick: true` = a recommended BrOS picture or set: pickers draw the rainbow star. `path` is the thumbnail
  (HyprBro Customize finds images as "{dir}/thumb.jpg" next to an item's path); `file`/`files` are the pictures.

What the desktop shows (precedence, highest first):
  1. your pick for this deck        deck-overrides.json decks.<deck>.wallpaper / .wallpapers
  2. your pick for every deck       deck-overrides.json all.wallpaper / .wallpapers
  3. the deck's own art             its deck.json
A pick is written to (1) while `follow_deck` is on (default: riding another deck shows that deck's own art, your
pick waits on the deck you made it on) and to (2) while it is off (your pick goes with you to every deck).
Colors: `noctalia.palette` of the deck — "wallpaper" = from the picture you see (Noctalia's generator; with
per-workspace sets: frozen once from your single picture), "deck" = the deck's fixed palette.

Your settings: ~/.config/hyprbro/wallpapers.json
  {"version": 1, "folders": ["~/Pictures/Wallpapers"], "files": [], "sets": {"name": [paths]},
   "follow_deck": true, "crossfade": "full" | "quick"}
"""
import json
import os
import re
from pathlib import Path

from . import deck as deckmod, env, store

GROUPS = ("deck", "collection", "yours")
GROUP_TITLES = {"deck": "This deck", "collection": "BrOS collection", "yours": "Yours"}
MODE_WORDS = {"continuation": "one scene", "variants": "variations"}


# --------------------------------------------------------------------------------------------- settings
def cfg_path() -> Path:
    return env.config_dir() / "wallpapers.json"


def load_cfg(*, strict=False) -> dict:
    try:
        d = json.loads(cfg_path().read_text())
        if not isinstance(d, dict):
            raise ValueError("expected an object")
        if strict:
            for key in ("folders", "files"):
                paths = d.get(key, [])
                if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
                    raise ValueError("invalid list of pictures")
            if "sets" in d and not isinstance(d["sets"], dict):
                raise ValueError("invalid sets")
        d.setdefault("version", 1)
        return d
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        if strict:
            raise deckmod.DeckError("Could not read your wallpaper preferences. Nothing was changed.") from exc
    return {"version": 1}


def save_cfg(c: dict) -> None:
    env.atomic_write(cfg_path(), json.dumps(c, indent=2) + "\n")


def follow_deck(c: dict | None = None) -> bool:
    v = (c or load_cfg()).get("follow_deck", True)
    return v is not False and v != "keep"


# How long the shell takes from one picture to the next, in ms. The person's choice for the whole desktop.
CROSSFADES = {"full": 1500, "quick": 600}


def crossfade(c: dict | None = None) -> str | None:
    """The saved choice, or None: nobody chose, and the shell keeps the time it has."""
    v = (c or load_cfg()).get("crossfade")
    return v if v in CROSSFADES else None


def pictures_dir() -> Path:
    """XDG_PICTURES_DIR from ~/.config/user-dirs.dirs, else ~/Pictures."""
    f = env.xdg("XDG_CONFIG_HOME", ".config") / "user-dirs.dirs"
    try:
        for line in f.read_text().splitlines():
            m = re.match(r'\s*XDG_PICTURES_DIR="(.*)"', line)
            if m:
                return Path(m.group(1).replace("$HOME", str(env.home())))
    except OSError:
        pass
    return env.home() / "Pictures"


def default_folder() -> Path:
    return pictures_dir() / "Wallpapers"


def expand(p: str) -> Path:
    return env.home() / p[2:] if p.startswith("~/") else Path(p)


def registered_folders(c: dict) -> list[str]:
    entries = c.get("folders")
    return entries if isinstance(entries, list) else [tilde(default_folder())]


def folders(c: dict | None = None) -> list[Path]:
    paths = dict.fromkeys(expand(str(entry)) for entry in registered_folders(c if c is not None else load_cfg()))
    return [path for path in paths if path.is_dir()]


def tilde(p) -> str:
    s, h = str(p), str(env.home())
    return "~" + s[len(h):] if s == h or s.startswith(h + "/") else s


# --------------------------------------------------------------------------------------------- items
def collection_dir() -> Path:
    return env.LONGBOARD_DIR / "wallpapers"


def collection() -> list[dict]:
    try:
        d = json.loads((collection_dir() / "collection.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for w in d.get("wallpapers") or []:
        if w.get("files"):
            files = [collection_dir() / name for name in w["files"]]
            if len(files) >= 2 and all(f.is_file() for f in files):
                out.append({"id": "bros:" + w["id"], "kind": "set", "group": "collection", "mode": "variants",
                            "title": w["title"], "blurb": w.get("blurb", ""), "pick": bool(w.get("pick")),
                            "files": [str(f.resolve()) for f in files]})
            continue
        f = collection_dir() / str(w.get("file", ""))
        if not f.is_file():
            continue
        out.append({"id": "bros:" + str(w.get("id") or f.stem), "kind": "picture", "group": "collection",
                    "title": w.get("title") or f.stem, "blurb": w.get("blurb", ""), "credit": w.get("credit", ""),
                    "license": w.get("license", ""), "pick": bool(w.get("pick")), "file": str(f.resolve())})
    return out


def deck_entries(name: str, own: bool) -> list[dict]:
    """A deck's picture and sets (its OWN art: no overrides); `own` = the riding deck (adds its other panels)."""
    try:
        d = deckmod.resolve(name, use_overrides=False)
    except deckmod.DeckError:
        return []
    group = "deck" if own else "collection"
    title = d.get("title") or name
    out = []
    from . import optin
    oc = optin.deck_classes(d)          # an opt-in deck's art (e.g. Zalgo's corrupted signal) says so in every picker
    om = optin.mark(oc)
    wp = d.get("wallpaper") or ""
    if wp and Path(wp).is_file():
        out.append({"id": f"deck:{name}", "kind": "picture", "group": group, "title": title,
                    "blurb": f"{title}'s own wallpaper", "deck": name, "file": wp, "pick": False})
    ws = d.get("wallpapers") or {}
    for mode in ("continuation", "variants"):
        lst = [p for p in (ws.get(mode) or []) if isinstance(p, str) and Path(p).is_file()]
        if len(lst) < 2:
            continue
        out.append({"id": f"deck:{name}:{mode}", "kind": "set", "group": group, "mode": mode,
                    "title": f"{title} · {MODE_WORDS[mode]}", "deck": name, "files": lst, "pick": False,
                    "blurb": (f"{len(lst)} panels that continue from desktop to desktop" if mode == "continuation"
                              else f"{len(lst)} acts of the same world, one per desktop")})
        if own:
            for i, p in enumerate(lst[1:], start=2):
                out.append({"id": f"deck:{name}:{mode}:{i}", "kind": "picture", "group": group, "deck": name,
                            "title": f"{title} · {'scene' if mode == 'continuation' else 'act'} {i}",
                            "blurb": f"panel {i} of {title}'s {MODE_WORDS[mode]}", "file": p, "pick": False})
    for it in out:
        if oc:
            it["opt_in"] = oc
            it["blurb"] = f"{it['blurb']} · {d.get('title') or name} {om}"
    return out


def yours(c: dict | None = None) -> list[dict]:
    c = c or load_cfg()
    out = []
    seen = set()
    files = []
    for fo in folders(c):
        try:
            files += sorted((p for p in fo.iterdir() if store.is_image(p)), key=lambda p: p.name.lower())
        except OSError:
            continue
    files += [expand(str(f)) for f in (c.get("files") or []) if store.is_image(expand(str(f)))]
    for f in files:
        try:
            h = store.digest(f)
        except OSError:
            continue
        if h in seen:
            continue
        seen.add(h)
        out.append({"id": f"yours:{h}", "kind": "picture", "group": "yours", "title": f.stem,
                    "blurb": tilde(f.parent), "file": str(f), "pick": False})
    for name, lst in sorted((c.get("sets") or {}).items()):
        lst = [str(expand(str(p))) for p in lst if Path(expand(str(p))).is_file()]
        if len(lst) >= 2:
            out.append({"id": f"set:{name}", "kind": "set", "group": "yours", "mode": "variants", "title": name,
                        "blurb": f"your set of {len(lst)}, one per desktop", "files": lst, "pick": False})
    return out


def current_deck() -> str | None:
    f = env.state_dir() / "longboard" / "current"
    try:
        return deckmod.canonical(f.read_text().strip()) or None
    except OSError:
        pass
    try:
        return json.loads(env.deck_file().read_text())["name"]
    except (OSError, ValueError, KeyError):
        return None


def showing() -> dict:
    """What the desktop shows now (from the resolved deck): {mode, picture hash, set hashes}."""
    try:
        d = json.loads(env.deck_file().read_text())
    except (OSError, ValueError):
        return {}
    ws = d.get("wallpapers") or {}
    mode = ws.get("mode", "single")
    out = {"mode": mode, "deck": d.get("name")}
    try:
        if d.get("wallpaper"):
            out["picture"] = store.digest(d["wallpaper"])
        act = ws.get("active") or []
        if mode != "single" and len(act) > 1:
            out["set"] = [store.digest(p) for p in act]
    except OSError:
        pass
    return out


def items(group: str | None = None, thumbs: bool = False, deck: str | None = None) -> list[dict]:
    """Every item, deduplicated by content (the first group that has a picture keeps it)."""
    cur = deck or current_deck()
    out: list[dict] = []
    # always every group, deduplicated across all of them, THEN filtered: a picture that is both shipped and in
    # your folder shows once (in the first group), whichever group a caller asks for
    if cur:
        out += deck_entries(cur, own=True)
    out += collection()
    for e in sorted(deckmod.all_decks(), key=lambda e: e["origin"] == "user"):   # a Deck before the copies made of it
        if e["name"] != cur:
            out += deck_entries(e["name"], own=False)
    out += yours()
    now = showing() if not deck or deck == cur else {}
    seen: set[str] = set()
    final = []
    for it in out:
        try:
            if it["kind"] == "picture":
                h = store.digest(it["file"])
                key = h
                it["current"] = now.get("mode", "single") == "single" and now.get("picture") == h
            else:
                hs = [store.digest(p) for p in it["files"]]
                key = "set:" + ",".join(hs)
                it["current"] = now.get("set") == hs
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        if group and it["group"] != group:
            continue
        th = (store.thumb(it["file"], make=thumbs) if it["kind"] == "picture"
              else store.card(re.sub(r"[^A-Za-z0-9_-]+", "-", it["id"]), it["files"], make=thumbs,
                              gap=0 if it.get("mode") == "continuation" else 3))
        it["thumb"] = str(th) if th else ""
        it["path"] = it["thumb"] or it.get("file") or (it.get("files") or [""])[0]
        it["group_title"] = GROUP_TITLES[it["group"]]
        if thumbs:      # what Studio's picker draws: each picture small, and its real size
            files = it.get("files") or [it["file"]]
            it["thumbs"] = [str(store.thumb(p) or p) for p in files]
            it["sizes"] = [list(store.image_size(p) or (16, 9)) for p in files]
        # for HyprBro Customize tiles: the title with the BrOS-pick star, and one hover line
        it["label"] = ("★ " if it.get("pick") else "") + it["title"] + (f" · {optin_mark(it)}" if it.get("opt_in") else "")
        it["help"] = " · ".join(x for x in (it.get("blurb"), it.get("credit"), it.get("license")) if x)
        final.append(it)
    store.flush()
    return final


def find(ref: str, pool: list[dict] | None = None) -> dict | None:
    """An item by id, file path, title (case-insensitive) or hash prefix. A path to any image works too (it becomes
    a one-off 'yours' picture)."""
    pool = pool if pool is not None else items()
    ref = ref.strip()
    for it in pool:
        if it["id"] == ref:
            return it
    deck_ref = ref.removeprefix("deck:")
    canonical = deckmod.canonical(deck_ref)
    if canonical != deck_ref:
        for it in pool:
            if it["id"] == "deck:" + canonical:
                return it
    p = expand(ref)
    if p.is_file() and store.is_image(p):
        try:
            h = store.digest(p)
        except OSError:
            h = ""
        for it in pool:
            if it["kind"] == "picture" and store.digest(it["file"]) == h:
                return it
        return {"id": f"yours:{h}", "kind": "picture", "group": "yours", "title": p.stem, "file": str(p),
                "blurb": tilde(p.parent), "pick": False}
    def norm(t: str) -> str:       # "Mike's Shot" == "mikes shot" == "mikes-shot"
        return re.sub(r"[^a-z0-9]+", "", t.lower())
    low = norm(ref)
    if not low:
        return None
    hits = [it for it in pool if norm(it["title"]) == low or norm(it["id"].split(":", 1)[-1]) == low] or \
           [it for it in pool if norm(it["title"]).startswith(low) or norm(it["id"].split(":")[-1]).startswith(low)]
    if hits:
        return hits[0]
    for art in deck_entries(canonical, own=False)[:1]:      # listed under the Deck you ride, a copy of this one
        h = store.digest(art["file"]) if "file" in art else ""
        return next((it for it in pool if it["kind"] == "picture" and store.digest(it["file"]) == h), None)
    return None


# --------------------------------------------------------------------------------------------- picking
def _layer(ov: dict, cur: str, follow: bool) -> dict:
    return ov["decks"].setdefault(cur, {}) if follow else ov["all"]


def _clean(layer: dict) -> None:
    ws = layer.get("wallpapers")
    if isinstance(ws, dict) and not ws:
        layer.pop("wallpapers")


def pick_overrides(ov: dict, it: dict, cur: str, follow: bool) -> dict:
    """The overrides after choosing `it` on deck `cur` (pure; the caller writes and applies them)."""
    ov.setdefault("all", {})
    ov.setdefault("decks", {})
    layer = _layer(ov, cur, follow)
    if not follow and follow_deck():
        # a pick for every deck while each deck brings its own: this deck's would beat it, so it goes
        mine = ov["decks"].get(cur) or {}
        mine.pop("wallpaper", None)
        if isinstance(mine.get("wallpapers"), dict):
            for k in ("mode", "continuation", "variants"):
                mine["wallpapers"].pop(k, None)
            _clean(mine)
        if cur in ov["decks"] and not ov["decks"][cur]:
            ov["decks"].pop(cur)
    ws = layer.setdefault("wallpapers", {})
    if it["kind"] == "picture":
        if it["id"] == f"deck:{cur}" and follow:
            layer.pop("wallpaper", None)          # the deck's own picture = no pick
        else:
            layer["wallpaper"] = str(store.put(it["file"]))
        ws["mode"] = "single"
    else:
        mode = it.get("mode", "variants")
        ws["mode"] = mode
        if it.get("deck") == cur and follow:
            ws.pop(mode, None)                     # the deck's own set
        else:
            ws[mode] = [str(store.put(p)) for p in it["files"]]
    store.flush()
    _clean(layer)
    if follow and cur in ov["decks"] and not ov["decks"][cur]:
        ov["decks"].pop(cur)
    return ov


def mode_overrides(ov: dict, mode: str, cur: str, follow: bool) -> dict:
    ov.setdefault("all", {})
    ov.setdefault("decks", {})
    _layer(ov, cur, follow).setdefault("wallpapers", {})["mode"] = mode
    return ov


def optin_mark(it: dict) -> str:
    from . import optin
    return optin.mark(it.get("opt_in") or [])


def step_pool() -> list[dict]:
    """What next/prev step through: every picture in picker order, minus an opt-in deck's art unless you ride
    that deck or it is showing (stepping is an automatic pick: it never lands on glitch art by surprise)."""
    cur = current_deck()
    return [it for it in items() if it["kind"] == "picture"
            and (not it.get("opt_in") or it.get("deck") == cur or it.get("current"))]


def next_item(step: int = 1) -> dict | None:
    """The next picture in the order the pickers show (This deck, BrOS collection, Yours), from what is showing."""
    pool = step_pool()
    if not pool:
        return None
    i = next((k for k, it in enumerate(pool) if it.get("current")), -1)
    return pool[(i + step) % len(pool)]
