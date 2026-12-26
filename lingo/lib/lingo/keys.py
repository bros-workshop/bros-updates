"""bro keys — HyprBro's keys and gestures, grouped, checked against what the live session binds (read-only)."""
import json

from . import catalog, env, state, term, ui, what
from .term import swidth

ORDER = ["safety", "apps", "windows", "workspaces", "look", "system", "gestures"]
TITLES = {"safety": "safety first", "apps": "apps", "windows": "windows", "workspaces": "workspaces",
          "look": "the look", "system": "system", "gestures": "touchpad"}
MODS = [(64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT")]


# Only the slots described by each compact row belong together. For instance, "workspace"
# shows the two arrow shortcuts, not the wheel, the number row or next_empty.
_FAMILIES = {
    "window": ("drag", "resize"),
    "window.move": ("left", "right", "up", "down"),
    "window.carry": ("left", "right"),
    "window.to_monitor": ("up", "down"),
    "window.carry_workspace": ("left", "right"),
    "workspace": ("previous", "next"),
    "zoom": ("in", "out"),
}


def _chord(text):
    # The registry names keysyms. Keep the short spelling used on the keycaps.
    return " + ".join("/" if s.strip().lower() == "slash" else s.strip() for s in text.split("+"))


def _display_key(item):
    # Keep the classic link and the physical key searchable under both spellings.
    if item.get("action") == "shortcuts.overlay" and catalog.chord_id(item["chord"]) == "super+/":
        return dict(item, chord="SUPER + ?", session_chords=["SUPER + /"])
    return item


def _project(item, row):
    effective = _chord(row["effective"]) if row["live"] else "No shortcut"
    if row["live"] and catalog.chord_id(effective) == catalog.chord_id(item["chord"]):
        effective = item["chord"]
    return dict(item, classic_chord=item["chord"], chord=effective, slot=row["slot"], live=row["live"])


def _family_slots(family, slots):
    prefix = family + "."
    if family in _FAMILIES:
        return [slots[prefix + suffix] for suffix in _FAMILIES[family] if prefix + suffix in slots]
    return sorted((row for slot, row in slots.items() if slot.startswith(prefix) and slot[len(prefix):].isdigit()),
                  key=lambda row: int(row["slot"][len(prefix):]))


def _expand(item, rows):
    # One moved key makes the old "Arrows" or "1…0" promise inaccurate. Spell out exactly those slots.
    for index, row in enumerate(rows):
        suffix = row["slot"].rsplit(".", 1)[-1]
        if item["family"] == "window.opacity":
            suffix += "%"
        key = _project(item, row)
        key.pop("session_chords", None)
        key["title"] = item["title"] + " · " + suffix
        key["summary"] = key["title"]
        if index:
            key["id"] += "#" + suffix
        yield key


def _released_map(cat):
    """Show shipped defaults offline, without executing personal Lua."""
    try:
        path = env.ROOT / "hypr/config/shortcut-editions.json"
        editions = sorted(json.loads(path.read_text())["editions"], key=lambda ed: ed["edition"])
        defaults = {change["slot"]: change["to"] for ed in editions for change in ed["changes"]}
        # A second key ("window.close#w") shares its action with the first. The key it had, or came with, tells them apart.
        second = {(change["slot"].split("#")[0], catalog.chord_id(change["from"] or change["to"])): change["slot"]
                  for ed in editions for change in ed["changes"] if "#" in change["slot"] and (change["from"] or change["to"])}
    except (OSError, ValueError, KeyError, TypeError):
        return cat
    items = []
    for item in cat.items:
        slot = second.get((item.get("action"), catalog.chord_id(item.get("chord", ""))), item.get("action"))
        if item["kind"] == "key" and slot in defaults:
            chord = defaults[slot]
            if not chord:
                continue
            item = dict(item, classic_chord=item["chord"], chord=chord)
        items.append(_display_key(item))
    result = catalog.Catalog({"items": items, "tips": cat.tips, "files": cat.files, "sentences": cat.sentences}, cat.stamp)
    result.showing_defaults = True
    return result


def session_catalog(cat):
    """Resolve the installed edition in memory. The shared catalog always retains the classic link targets."""
    rows = state.live_shortcuts()
    if not rows:
        return _released_map(cat)
    slots = {row["slot"]: row for row in rows if row["slot"]}
    by_original = {(row["action_id"], catalog.chord_id(_chord(row["original"]))): row for row in rows}
    items = []
    for item in cat.items:
        if item["kind"] == "key" and item.get("action"):
            row = by_original.get((item["action"], catalog.chord_id(item["chord"])))
            if row:
                item = _project(item, row)
            elif item.get("since"):
                continue  # A previous session may not yet register newer actions.
        elif item["kind"] == "key" and item.get("family"):
            group = _family_slots(item["family"], slots)
            if group:
                item = dict(item, session_chords=[_chord(r["effective"]) for r in group if r["live"]])
            if any(not r["live"] or catalog.chord_id(r["original"]) != catalog.chord_id(r["effective"]) for r in group):
                items.extend(_expand(item, group))
                continue
        items.append(_display_key(item))
    # Local launchers can take a released chord, including Super+S. Show who owns it
    # without promoting its command, arguments or source path into searchable text.
    for row in rows:
        if not row["slot"] and row["live"]:
            chord = _chord(row["effective"])
            items.append({"kind": "key", "id": "personal:" + catalog.chord_id(chord),
                          "comp": "hyprbro", "group": "personal", "title": "Your shortcut",
                          "chord": chord, "summary": "a shortcut you set up", "live": True})
    return catalog.Catalog({"items": items, "tips": cat.tips, "files": cat.files, "sentences": cat.sentences}, cat.stamp)


def exact_key(cat, text):
    """Treat an explicit key combination as a key, never as a fuzzy match for a different one."""
    if text.lower() in ("super slash", "super question mark", "super and question mark", "super+?"):
        text = "super+/"
    if "+" not in text or text.split("+")[0].strip().upper() not in {k for _, k in MODS} | {"CONTROL"}:
        return None
    target = catalog.chord_id(_chord(text))
    return [k for k in cat.of_kind("key")
            if any(catalog.chord_id(c) == target for c in [k["chord"], *k.get("session_chords", [])])]


def chord_of(b: dict) -> str:
    m = b.get("modmask", 0)
    parts = [n for bit, n in MODS if m & bit]
    k = b.get("key") or (f"code:{b.get('keycode')}" if b.get("keycode") else "?")
    return " + ".join(parts + [k])


def render(cat, words, p, show_all=False):
    W = min(p.width, 96)
    keys = cat.of_kind("key")
    q = " ".join(words).strip().lower()
    if q:
        groups = [g for g in ORDER if g.startswith(q)]
        explicit = exact_key(cat, q)
        if explicit is not None:
            keys = explicit
        elif groups:
            keys = [k for k in keys if k.get("group") in groups]
        else:
            hits = {id(it) for _s, it in cat.search(q, kinds={"key"}, limit=40) if _s >= 300}
            keys = [k for k in keys if id(k) in hits]
    live = state.live_binds()
    out = [""]
    if not keys:
        out.append("  " + p.warn(p.i("warn")) + " " + p.markup(f"no key matches **{q}** — `bro keys` lists them all"))
        return out + [""], 1
    if getattr(cat, "showing_defaults", False):
        out.append("   " + p.dim("Default shortcuts. Your desktop’s current keys are unavailable."))
    glw = min(36, max(swidth(ui.keycaps(p, k["chord"])) for k in keys)) + 2
    for g in ORDER + sorted({k.get("group", "other") for k in keys} - set(ORDER)):
        ks = [k for k in keys if k.get("group", "other") == g]
        if not ks:
            continue
        out.append(ui.header(p, TITLES.get(g, g), "bail" if g == "safety" else "key", W))
        caps = [ui.keycaps(p, k["chord"], p.pal["bad"] if g == "safety" else None) for k in ks]
        lw = glw
        for k, c in zip(ks, caps):
            mark = ""
            if "live" in k:
                mark = p.good(p.i("ok")) if k["live"] else p.dim(p.i("off"))
            elif live is not None and "finger" not in k["chord"] and not any(x in k["chord"] for x in ("…", "/", "?", "Arrows", "Drag", "Left/Right", "Plus/Minus")):
                b = what._bound(live, k["chord"])
                mark = p.good(p.i("ok")) if b else p.dim(p.i("off"))
            summ = p.wrap(k.get("summary", ""), max(16, W - 6 - lw))
            pad = " " * max(1, lw - swidth(c))
            out.append("   " + (mark + " " if live is not None else "") + c + pad + summ[0])
            for x in summ[1:]:
                out.append(" " * (3 + (2 if live is not None else 0) + lw) + x)
        out.append("")
    if live is not None:
        out.append("   " + p.good(p.i("ok")) + p.dim(" bound in this session  ") + p.dim(p.i("off") + " not bound (or not checkable)"))
    if show_all and live is not None:
        known = set()
        for k in cat.of_kind("key"):
            known.add(catalog.chord_id(k["chord"]))
            if k.get("action") == "shortcuts.overlay" and k["chord"] == "SUPER + ?":
                known.update(("super+slash", "super+shift+slash"))
        extra = []
        for b in live:
            if b.get("submap") or b.get("mouse"):
                continue
            c = chord_of(b)
            if catalog.chord_id(c) in known:
                continue
            desc = b.get("description") or (b.get("dispatcher") or "").replace("HL.Dispatcher(", "").rstrip(")")
            extra.append((c, desc))
        if extra:
            out.append("")
            out.append(ui.header(p, "also bound in this session", "key", W))
            out += ui.twocol(p, sorted(set(extra)), W, indent=3, maxleft=34, left_style=lambda s: p.accent(s))
    elif show_all:
        out.append("   " + p.dim("(--all needs a running Hyprland session; none found)"))
    overlay = next((k for k in cat.of_kind("key") if k.get("action") == "shortcuts.overlay"), None)
    hint = p.accent(overlay["chord"]) + p.dim(" or ") if overlay and overlay.get("live", True) else ""
    out += ["", "   " + p.dim("remap or add keys: ") + hint + p.accent("bro how add a keybind"), ""]
    return out, 0


def cli_keys(argv) -> int:
    cat = catalog.load()
    p = term.Paint()
    if any(a in ("-h", "--help") for a in argv):
        return what._help(cat, "keys", p)
    cat = session_catalog(cat)
    words = [a for a in argv if not a.startswith("-")]
    if "--json" in argv:
        live = state.live_binds()
        print(json.dumps({"keys": cat.of_kind("key"), "live": live}, indent=1, ensure_ascii=False))
        return 0
    lines, rc = render(cat, words, p, show_all="--all" in argv)
    term.out(lines)
    return rc
