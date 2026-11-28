"""bro keys — HyprBro's keys and gestures, grouped, checked against what the live session binds (read-only)."""
import json

from . import catalog, state, term, ui, what
from .term import swidth

ORDER = ["safety", "apps", "windows", "workspaces", "look", "system", "gestures"]
TITLES = {"safety": "safety first", "apps": "apps", "windows": "windows", "workspaces": "workspaces",
          "look": "the look", "system": "system", "gestures": "touchpad"}
MODS = [(64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT")]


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
        if groups:
            keys = [k for k in keys if k.get("group") in groups]
        else:
            hits = {id(it) for _s, it in cat.search(q, kinds={"key"}, limit=40) if _s >= 300}
            keys = [k for k in keys if id(k) in hits]
    live = state.live_binds()
    out = [""]
    if not keys:
        out.append("  " + p.warn(p.i("warn")) + " " + p.markup(f"no key matches **{q}** — `bro keys` lists them all"))
        return out + [""], 1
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
            if live is not None and "finger" not in k["chord"] and not any(x in k["chord"] for x in ("…", "/", "Arrows", "Drag", "Left/Right", "Plus/Minus")):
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
    out += ["", "   " + p.dim("remap or add keys: ") + p.accent("SUPER + /") + p.dim(" or ") + p.accent("bro how add a keybind"), ""]
    return out, 0


def cli_keys(argv) -> int:
    cat = catalog.load()
    p = term.Paint()
    if any(a in ("-h", "--help") for a in argv):
        return what._help(cat, "keys", p)
    words = [a for a in argv if not a.startswith("-")]
    if "--json" in argv:
        live = state.live_binds()
        print(json.dumps({"keys": cat.of_kind("key"), "live": live}, indent=1, ensure_ascii=False))
        return 0
    lines, rc = render(cat, words, p, show_all="--all" in argv)
    term.out(lines)
    return rc
