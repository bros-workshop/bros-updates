"""The option model: chapters.json + HyprBro Customize pages + picks -> what the UI shows and what a pick runs.

An option with `source: {page, key}` takes its type, choices, default and store from that Customize page (the very
file Customize renders), so Welcome and Customize can't diverge; `only` picks and orders a subset of the page's
choices, `labels` re-words them, and option-level `set`/`get`/`try` override the page store for owners whose
page store is meant for Customize's own live window (Bouncer's `--preview`)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path

from . import env, picks as picks_mod, runner
from .customize import read_pages, resolve_image, substitute as _subst

_PAGES: dict | None = None


def chapters() -> dict:
    """Welcome's chapters plus what owner components contribute (`<comp>/welcome.json`, see contributions())."""
    data = json.loads((env.DATA / "chapters.json").read_text())
    for comp, contrib in contributions():
        merge_contribution(data, comp, contrib)
    return data


# ------------------------------------------------------------------------------------------------ contributions
# The seam for owner components (round 3): a component adds its own chapter, or options to an existing chapter,
# without touching welcome/. File `<comp>/welcome.json`, contract 1:
#   {"contract": 1,
#    "chapters": [{<a chapter, same schema as data/chapters.json>, "place": {"after": "cursor", "routes": ["full", "quick"]}}],
#    "extend":   {"cursor": {"options": [{<option>}, ...]}},      # an option with an existing id replaces Welcome's
#    "picks":    {"<chapter>.<option>": {"value": ..., "source": "...", "from": "..."}}}
# Every option still runs the owner's own `bro` sentence; `needs: {"command": "sound pack"}` keeps it "coming soon"
# until that command exists. `bro welcome check` validates contributions like Welcome's own chapters.
def contributions() -> list[tuple[str, dict]]:
    out = []
    for f in sorted(env.ROOT.glob("*/welcome.json")):
        comp = f.parent.name
        if comp == "welcome":
            continue
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if d.get("contract") == 1:
            out.append((comp, d))
    return out


def merge_contribution(data: dict, comp: str, contrib: dict) -> None:
    ids = [c["id"] for c in data["chapters"]]
    for ch in contrib.get("chapters") or []:
        ch = dict(ch)
        if ch.get("id") in ids:
            continue                                         # never replaces a whole chapter (check reports it)
        place = ch.pop("place", {}) or {}
        ch.setdefault("owner", comp)
        after = place.get("after")
        pos = ids.index(after) + 1 if after in ids else ids.index("moves") if "moves" in ids else len(ids)
        data["chapters"].insert(pos, ch)
        ids.insert(pos, ch["id"])
        for rname in place.get("routes") or ["full"]:
            route = data["routes"].get(rname)
            if route is None or ch["id"] in route:
                continue
            if after in route:
                route.insert(route.index(after) + 1, ch["id"])
            else:
                route.insert(route.index("moves") if "moves" in route else max(0, len(route) - 1), ch["id"])
    for cid, ext in (contrib.get("extend") or {}).items():
        ch = next((c for c in data["chapters"] if c["id"] == cid), None)
        if not ch:
            continue
        for opt in ext.get("options") or []:
            opt = dict(opt, owner=comp)
            i = next((k for k, o in enumerate(ch["options"]) if o["id"] == opt["id"]), None)
            if i is None:
                ch["options"].append(opt)
            else:
                ch["options"][i] = opt


def chapter(cid: str, data: dict | None = None) -> dict:
    for ch in (data or chapters())["chapters"]:
        if ch["id"] == cid:
            return ch
    raise KeyError(cid)


def pages(reload: bool = False) -> dict:
    """id -> (page dict, path). Installed pages win over the sources in the tree (same id)."""
    global _PAGES
    if _PAGES is not None and not reload:
        return _PAGES
    _PAGES = read_pages(env.customize_dirs())
    return _PAGES


def page_option(page_id: str, key: str):
    pg = pages().get(page_id)
    if not pg:
        return None, None
    page, path = pg
    for sec in page.get("sections", []):
        for o in sec.get("options", []):
            if o.get("key") == key:
                return page, o
    return page, None


# ------------------------------------------------------------------------------------------------ resolve
def _dig(obj, dotted: str, default=None):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def deck() -> dict:
    return env.read_json(env.deck_file(), {}) or {}


def _choice_preview(choice: dict) -> dict:
    """String previews declare an exemption and carry no media fields."""
    preview = choice.get("preview")
    return preview if isinstance(preview, dict) else {}


def merged(opt: dict) -> dict:
    """The option with its page's fields filled in (option fields win)."""
    src = opt.get("source")
    if not src:
        return dict(opt)
    page, po = page_option(src["page"], src["key"])
    m: dict = {}
    if po:
        m.update({k: v for k, v in po.items() if k not in ("label", "help")})
        m["page_label"], m["page_help"] = po.get("label"), po.get("help")
        m["store"] = page.get("store")
        if page.get("try") and "try" not in opt:
            m["page_try"] = page["try"]
    else:
        m["missing_page"] = f"{src['page']}:{src['key']}"
    m.update(opt)
    if "choices" not in opt and po and po.get("choices"):
        ch = [dict(c) for c in po["choices"]]
        if opt.get("only"):
            byv = {c.get("value"): c for c in ch}
            ch = [byv[v] for v in opt["only"] if v in byv]
        if opt.get("pool_choice") and po.get("type") == "pool":
            for value, label, glyph, pool in (("shuffle", "Shuffle", "arrows-shuffle", "shuffle"),
                                               ("none", "None", "x", [])):
                ch.append({"value": value, "label": label, "glyph": glyph,
                           "run": _subst(page["store"]["set"], src["key"], pool)})
        m["choices"] = ch
    page_dir = None
    if src and po:
        page_dir = pages()[src["page"]][1].parent
    for c in m.get("choices") or []:
        lab = (opt.get("labels") or {}).get(str(c.get("value")))
        if lab:
            c.update(lab)
        pv = _choice_preview(c)
        if pv.get("glyph") and not c.get("glyph"):
            c["glyph"] = pv["glyph"]
        if pv.get("image"):
            found = resolve_image(pv["image"], page_dir, src["page"] if src else "")
            if found:
                c["image"] = found
        if not c.get("image") and (opt.get("images") or {}).get(str(c.get("value"))):
            c["image"] = str(env.WELCOME_DIR / opt["images"][str(c.get("value"))])

    if not m.get("type"):
        m["type"] = "choice"
    return m


def current_value(cid: str, m: dict, st: dict):
    """What is in effect now, from the owner (never from Welcome's memory, except Welcome-local options)."""
    if "local" in m:
        return st.get(m["local"], (st.get("local") or {}).get(m["local"], m.get("default")))
    if m.get("get"):
        r = runner.run(m["get"], timeout=10, quiet=True)
        if not r.ok:
            return None
        return parse_get(r.out, m.get("get_format") or m.get("get_json"), m)
    if m.get("set_many"):
        d = deck()
        for c in m.get("choices") or []:
            keys = c.get("keys") or {}
            if keys and all(_eq(_dig(d, k), v) for k, v in keys.items()):
                return c["value"]
        if m.get("deck_key"):
            return _dig(d, m["deck_key"])
        return None
    if m.get("choices_from"):
        return None                                   # filled from the items' `current`
    store = m.get("store")
    if store and m.get("source"):
        key = m["source"]["key"]
        if store.get("local"):
            loc = env.read_json(Path(store["local"].replace("~", str(env.home()), 1)), {}) or {}
            if key in loc:
                return loc[key]
        if store.get("deck_key"):
            v = _dig(deck(), f"{store['deck_key']}.{key}")
            if v is not None:
                return v
        elif store.get("deck_key", "x") is None and key != "name":
            v = _dig(deck(), key)
            if v is not None:
                return v
        if key == "name":
            return deck().get("name")
        return m.get("default")
    if m.get("deck_key"):
        v = _dig(deck(), m["deck_key"])
        return m.get("default") if v is None else v
    return m.get("default")


def _eq(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


def parse_get(out: str, how: str | None, m: dict):
    s = out.strip()
    if how == "pool_choice":
        try:
            pool = json.loads(s)
        except ValueError:
            return None
        if isinstance(pool, list):
            if len(pool) == 1:
                return pool[0]
            return "shuffle" if pool else "none"
        return None
    if how == "mode_or_level":
        try:
            d = json.loads(s)
        except ValueError:
            return None
        return "auto" if d.get("mode", "auto") == "auto" else d.get("level")
    if how == "bool":
        return s.lower() in ("true", "1", "on", "yes")
    if how == "onoff":
        return s.lower() in ("on", "true", "1", "yes")
    if how and how.startswith("is:"):                    # an opt-in row over another option: yes when it holds that value
        return "yes" if s == how.split(":", 1)[1] else "no"
    if how and how.startswith("contains:"):
        try:
            return how.split(":", 1)[1] in (json.loads(s) or [])
        except ValueError:
            return False
    # match a choice by value, then by label (e.g. `bro lock get slide_text` prints the text)
    vals = {str(c.get("value")): c.get("value") for c in m.get("choices") or []}
    if s in vals:
        return vals[s]
    for c in m.get("choices") or []:
        if str(c.get("label", "")).strip().lower() == s.lower():
            return c.get("value")
    try:
        return json.loads(s)
    except ValueError:
        return s


def choices_from(m: dict) -> tuple[list, object]:
    cf = m["choices_from"]
    r = runner.run(cf["argv"], timeout=30, quiet=True)
    if not r.ok:
        return [], None
    try:
        items = json.loads(r.out)
    except ValueError:
        return [], None
    if isinstance(items, dict):
        items = items.get("items") or items.get("decks") or []
    out, cur = [], None
    for it in items:
        c = {"value": it.get(cf.get("value", "value")), "label": it.get(cf.get("label", "label")) or it.get("title"),
             "help": it.get(cf.get("help", "help")) or it.get("blurb")}
        if cf.get("image") and it.get(cf["image"]):
            c["image"] = it[cf["image"]]
        if cf.get("group") and it.get(cf["group"]):
            c["group"] = it[cf["group"]]
        if cf.get("pick") and it.get(cf["pick"]):
            c["pick"] = True
        if it.get(cf.get("current", "current")):
            cur = c["value"]
        out.append(c)
    return out, cur


def deck_choices(m: dict) -> tuple[list, object]:
    """Decks: `bro deck list --json`, with the picture and the film of each one's desktop."""
    r = runner.run(["bro", "deck", "list", "--json"], timeout=30, quiet=True)
    out, cur = [], None
    try:
        items = json.loads(r.out) if r.ok else []
    except ValueError:
        items = []
    order = ["golden-era", "vaporwave", "hellfire", "hyperborea", "hackerman", "gamergirl", "totality", "abracadabro", "moonshine", "business"]
    items.sort(key=lambda d: (order.index(d["name"]) if d.get("name") in order else 99, d.get("name", "")))
    for d in items:
        if d.get("error"):
            continue
        c = {"value": d["name"], "label": d.get("title") or d["name"], "help": d.get("blurb", "")}
        shown = d.get("picture") or ""
        art = Path(d.get("path", "")).parent / "wallpaper.jpg"
        if shown and (not shown.endswith(".webp") or qt_webp()):
            c["image"] = shown
        elif art.exists():
            c["image"] = str(art)
        if d.get("film"):
            c["anim"] = d["film"]
        if d.get("opt_in"):
            c["opt_in"] = True
        if d.get("current"):
            cur = d["name"]
        out.append(c)
    return out, cur


def qt_webp() -> bool:
    """Can the UI's Qt read WebP? (qt6-imageformats; the stills Welcome ships are JPEG either way)"""
    import glob
    return bool(glob.glob("/usr/lib/qt6/plugins/imageformats/*webp*.so"))


def fits(m: dict) -> bool:
    """Is this option about something the PC has? One about a battery isn't drawn on a desktop PC."""
    need = m.get("needs") or {}
    return ("rig" not in need or bool(env.rig_get(need["rig"], True))) and ("windows" not in need or env.windows_here())


def availability(m: dict, caps: dict | None = None) -> tuple[bool, str]:
    need = m.get("needs") or {}
    if not fits(m):
        return False, "not on this PC"
    if "tier_not" in need and env.rig_get("tier") == need["tier_not"]:
        return False, "skipped on a light rig"
    if "command" in need and not command_exists(need["command"]):
        return False, f"coming soon: needs `bro {need['command']}`"
    if m.get("missing_page"):
        return False, f"{m['missing_page'].split(':')[0]} isn't installed"
    return True, ""


_HELP: str | None = None


def command_exists(path: str) -> bool:
    """Does `bro <path>` exist? Top-level via `bro help`, a subcommand via the lingo catalog when it is there."""
    from . import check
    return check.cli_has(path.split())


def label(obj: dict, guide: str) -> str:
    lab = obj.get("label")
    if isinstance(lab, dict):
        return lab.get("bro" if guide == "lilbro" else "plain") or lab.get("plain") or lab.get("bro") or ""
    return lab or obj.get("page_label") or obj.get("id", "")


def resolve_chapter(cid: str, st: dict, data: dict | None = None, *, only=None) -> dict:
    data = data or chapters()
    ch = chapter(cid, data)
    if "no_touchpad" in ch and not env.rig_get("caps.gestures", True):
        ch = {**ch, **ch["no_touchpad"]}
    guide = st.get("guide", "lilbro")
    pk = picks_mod.load()
    pages()

    def resolve(opt):
        m = merged(opt)
        ok, why = availability(m)
        cur = None
        choices = [dict(c) for c in m.get("choices") or []]
        if opt.get("source", {}).get("page") == "longboard" and opt["source"]["key"] == "name":
            choices, cur = deck_choices(m)
        elif m.get("choices_from"):
            choices, cur = choices_from(m)
        if cur is None and ok and m.get("type") != "action":
            cur = current_value(cid, m, st)
        pick = picks_mod.value(pk, cid, opt["id"])
        for c in choices:
            lab = (opt.get("labels") or {}).get(str(c.get("value")))
            if lab and m.get("choices_from"):
                c.update(lab)                                     # re-worded choices of an owner's list (Boombox's "Crt")
            c.setdefault("label", str(c.get("value")))
            im = c.get("image")
            if im and not str(im).startswith("/"):
                c["image"] = str((env.WELCOME_DIR / im).resolve())  # a path relative to welcome/ (../fluid/previews/…)
            # a re-captured animation of the real effect (tools/make-previews.py) and its peak still win over thumbnails
            an = (opt.get("anims") or {}).get(str(c.get("value")))
            if an and (env.WELCOME_DIR / an).is_file():
                c["anim"] = str(env.WELCOME_DIR / an)
                still = (env.WELCOME_DIR / an).with_suffix(".jpg")
                if still.is_file():
                    c["image"] = str(still)
            if pick is not None and _eq(c.get("value"), pick):
                c["pick"] = True
            # Sourced choices have already resolved media against their owner's page.
            if not opt.get("source") and not c.get("image") and _choice_preview(c).get("image"):
                found = resolve_image(c["preview"]["image"], env.WELCOME_DIR, "")
                if found:
                    c["image"] = found
            if c.get("image") and not Path(c["image"]).is_file():
                c.pop("image")
        o = {"id": opt["id"], "type": m.get("type", "choice"), "layout": m.get("layout") or _default_layout(m),
             "label": label(opt, guide) or m.get("page_label") or opt["id"],
             "help": opt["help"] if "help" in opt else (m.get("page_help") or ""), "choices": choices, "current": cur,
             "pick": pick, "available": ok, "why": why, "min": m.get("min"), "max": m.get("max"),
             "step": m.get("step"), "unit": m.get("unit"), "opt_in": bool(m.get("opt_in")),
             "confirm": m.get("confirm", ""), "try": bool(m.get("try") or m.get("page_try") or m.get("try_action")) and not m.get("no_try"),
             "try_action": m.get("try_action"), "when": m.get("when"), "ab": m.get("ab"),
             "text": m.get("text"), "replay": m.get("replay"),
             "preview_live": bool(m.get("preview")), "inline": bool(m.get("inline")),
             "tab": opt.get("tab"), "cols": m.get("cols"), "ratio": m.get("ratio"), "footer": bool(m.get("footer")),
             "span": m.get("span"), "show_sub": m.get("show_sub", True), "try_label": m.get("try_label", ""),
             "try_kind": m.get("try_kind", "")}
        return o

    # Skip the getters of hidden options. The rest ask their owners side by side: Sounds alone runs a hundred commands,
    # and one after another they left Next looking dead for 20 seconds.
    shown = [opt for opt in ch.get("options", []) if (only is None or opt["id"] in only) and fits(merged(opt))]
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        opts = list(pool.map(resolve, shown))
    return {"id": ch["id"], "kicker": ch.get("kicker", ""), "stage": ch.get("stage", "desktop"),
            "title": ch["title"]["bro" if guide == "lilbro" else "plain"], "title_bro": ch["title"]["bro"],
            "title_plain": ch["title"]["plain"], "sub": ch.get("sub", ""),
            "lilbro": ch.get("lilbro", "") if guide == "lilbro" else "", "options": opts, "wide": bool(ch.get("wide")),
            "owner": ch.get("owner", ""), "demo_note": ch.get("demo_note", "")}


def _default_layout(m: dict) -> str:
    t = m.get("type")
    if t == "toggle":
        return "chips"
    if t == "number":
        return "slider"
    if t == "action":
        return "button"
    if any(_choice_preview(c).get("image") for c in m.get("choices") or []):
        return "tiles"
    return "chips"


# ------------------------------------------------------------------------------------------------ apply
def _json(v) -> str:
    return json.dumps(v)


def _raw(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def set_commands(cid: str, opt_id: str, value, data: dict | None = None) -> tuple[str, list[list[str]], dict]:
    """-> (journal kind, argv list, extra). Raises ValueError for a value the option doesn't offer."""
    ch = chapter(cid, data)
    opt = next(o for o in ch["options"] if o["id"] == opt_id)
    m = merged(opt)
    kind = m.get("journal") or "deck"
    scope = ["--all"] if m.get("scope") == "all" else []
    choices = m.get("choices") or []
    if choices and m.get("type") in ("choice", None) and not m.get("choices_from") and not \
            (opt.get("source", {}).get("key") == "name"):
        allowed = [c.get("value") for c in choices]
        if not any(_eq(value, a) for a in allowed) and not (m.get("text") and isinstance(value, str)):
            raise ValueError(f"{cid}.{opt_id}: {value!r} is not one of {allowed}")
    if m.get("type") == "number":
        lo, hi = m.get("min"), m.get("max")
        if not isinstance(value, (int, float)) or (lo is not None and value < lo) or (hi is not None and value > hi):
            raise ValueError(f"{cid}.{opt_id}: {value!r} outside {lo}..{hi}")
    if "local" in m:
        return "local", [], {"local": m["local"]}
    choice = next((c for c in choices if _eq(c.get("value"), value)), None)
    if choice and choice.get("run"):
        return kind, [list(choice["run"])], {}
    if m.get("set_many"):
        keys = (choice or {}).get("keys") or {}
        if not keys:
            return kind, [], {}
        cmds = [["bro", "deck", "set", k, _json(v)] + scope + ["--no-apply"] for k, v in keys.items()]
        cmds[-1] = cmds[-1][:-1]                          # the last one applies (one ride)
        return kind, cmds, {}
    if m.get("type") == "toggle" and m.get("set_on"):
        return kind, [list(m["set_on"] if value else m["set_off"])], {"setter": {"on": m["set_on"], "off": m["set_off"]}}
    if m.get("set"):
        cmd = _subst(m["set"], (opt.get("source") or {}).get("key", ""), value)
        if cmd[:3] == ["bro", "deck", "set"] and scope:
            cmd += scope
        return kind, [cmd], {"setter": m["set"]}
    store = m.get("store")
    if store and store.get("set") and m.get("source"):
        cmd = _subst(store["set"], m["source"]["key"], value)
        if cmd[:3] == ["bro", "deck", "set"] and scope:
            cmd += scope
        return kind, [cmd], {}
    if m.get("deck_key"):
        return kind, [["bro", "deck", "set", m["deck_key"], _json(value)] + scope], {}
    raise ValueError(f"{cid}.{opt_id}: no way to apply it")


def try_command(cid: str, opt_id: str, value, data: dict | None = None) -> list[str] | None:
    ch = chapter(cid, data)
    opt = next(o for o in ch["options"] if o["id"] == opt_id)
    m = merged(opt)
    tpl = m.get("try") or m.get("page_try")
    if not tpl:
        return None
    key = (opt.get("source") or {}).get("key", "")
    return _subst(tpl, key, value)


def preview_lua(cid: str, opt_id: str, value, data: dict | None = None) -> str | None:
    """A live, session-only look at a number while a slider moves: exactly the Hyprland option LongBoard maps the
    deck key to (checked against longboard/lib/longboard/hypr.py by the tests)."""
    ch = chapter(cid, data)
    opt = next(o for o in ch["options"] if o["id"] == opt_id)
    pv = opt.get("preview") or {}
    hk = pv.get("hypr")
    if not hk:
        return None
    if pv.get("type") == "int":
        lit = str(int(round(float(value))))
    else:
        lit = f"{float(value):.3f}"
    parts = hk.split(".")
    inner = f"{parts[-1]} = {lit}"
    for p in reversed(parts[:-1]):
        inner = f"{p} = {{ {inner} }}"
    return f"hl.config({{ {inner} }})"
