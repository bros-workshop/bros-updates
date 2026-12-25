"""bro what / bro how / bro where — explain anything from the catalog."""
import json
import os
from pathlib import Path

from . import catalog, env, state, term, ui, values
from .term import swidth

GROUPS = [("look", "the look"), ("power", "power"), ("screens", "screens & bar"), ("system", "system"),
          ("lingo", "the lingo")]
ASK = ["what", "why", "how", "where", "keys", "sup", "oops", "rig", "say"]
MACHINE = ["battery", "heat", "load", "hogs", "changes", "undo", "kill"]
KIND_LABEL = {"command": "move", "concept": "idea", "key": "key", "component": "component", "recipe": "recipe",
              "place": "place"}
LIST_KINDS = {"moves": "command", "ideas": "concept", "keys": "key", "components": "component",
              "recipes": "recipe", "places": "place"}


def _w(p):
    return min(p.width, 96)


# ------------------------------------------------------------------------------------------- tips
def tip(cat, advance: bool = False) -> str | None:
    tips = [t["text"] for t in cat.tips]
    if not tips:
        return None
    f = env.lingo_state() / "tip"
    try:
        i = int(f.read_text().strip())
    except (OSError, ValueError):
        i = (os.getpid() * 7) % len(tips)
    t = tips[i % len(tips)]
    if advance and env.env_sane()[0] and os.environ.get("HYPRBRO_NO_STATE_WRITE") != "1":
        try:
            env.atomic_write(f, str((i + 1) % len(tips)) + "\n")
        except OSError:
            pass
    return t


# ------------------------------------------------------------------------------------------- overview
def idea_name(item):
    return env.products.TUTORIAL_GUIDE.lower() if item["id"] == "concept:lil-bro" else item["id"].split(":", 1)[1]


def overview(cat, p) -> list[str]:
    W = _w(p)
    out = [""]
    wm, wmw = ui.wordmark(p)
    st = {"deck": state.deck(), "send": state.send(), "bail": state.bail()}
    right = [p.bold(p.fg(p.fgc, "a Hyprland desktop that goes hard")) if p.color else "a Hyprland desktop that goes hard",
             ui.state_line(p, st),
             p.dim("TAB after ") + p.accent("bro ") + p.dim("lists every move")]
    if W >= wmw + 6 + 36 and p.unicode:
        for i, l in enumerate(wm):
            out.append(l + ("    " + right[i] if i < len(right) else ""))
    else:
        out += wm
        out += ["  " + r for r in right]
    out.append("")
    # ask it anything
    out.append(ui.header(p, "ask it anything", "search", W))
    rows = []
    for name in ASK:
        it = cat.command(name)
        if it:
            arg = {"what": " <thing>", "how": " <task>", "where": " <thing>", "say": " <sentence>"}.get(name, "")
            rows.append((f"bro {name}{arg}", it["summary"]))
    out += ui.twocol(p, rows, W, indent=3)
    out.append("")
    out.append(ui.header(p, "ask the machine", "rig", W))
    rows = []
    for name in MACHINE:
        it = cat.command(name)
        if it:
            rows.append((f"bro {name}" + (" <app>" if name == "kill" else ""), it["summary"]))
    out += ui.twocol(p, rows, W, indent=3)
    out.append("")
    out += ["   " + l for l in p.wrap("_or just say it:_ `bro why is my fan loud` _·_ `bro ride the hellfire deck` _·_ "
                                     "`bro what can i say`", W - 4)]
    out.append("")
    # components by group
    comps = {c["comp"]: c for c in cat.components()}
    tops = cat.top_commands()
    by_comp = {}
    for t in tops:
        by_comp.setdefault(t["comp"], []).append(t)
    for gid, gtitle in GROUPS:
        members = [c for c in comps.values() if c.get("group") == gid]
        if not members:
            continue
        order = ["longboard", "drip", "kickflip", "pacer", "fluid", "fit", "send", "lift", "topshelf", "bouncer",
                 "zone", "peaceout", "dropin", "core", "lingo"]
        members.sort(key=lambda c: order.index(c["comp"]) if c["comp"] in order else 99)
        out.append(ui.header(p, gtitle, gid if gid in term.ICONS_U else "component", W))
        tw = max(swidth(c.get("title", c["comp"])) for c in comps.values() if c.get("group")) + 2
        mw = 13
        for c in members:
            moves = [t for t in by_comp.get(c["comp"], []) if t["path"] not in ASK and t["path"] not in MACHINE]
            prim = c.get("primary")
            mv = next((t for t in moves if t["path"] == prim), moves[0] if moves else None)
            label = c.get("title", c["comp"])
            if mv:
                move = env.products.command("bro " + mv["path"])
                mtxt = p.accent(move if mv["path"] == env.products.PET_COMMAND else term.truncate(move, mw - 1))
                mlen = swidth(move)
            elif c.get("status") == "building":
                mtxt, mlen = p.dim("soon"), 4
            else:
                mtxt, mlen = "", 0
            summ = p.wrap(c.get("summary", ""), max(16, W - 3 - tw - mw))
            title = p.bold(p.fg(p.fgc, label)) if p.color else label
            out.append("   " + title + " " * (tw - swidth(label)) + mtxt + " " * max(1, mw - min(mlen, mw - 1)) + summ[0])
            for x in summ[1:]:
                out.append(" " * (3 + tw + mw) + x)
        out.append("")
    # ideas
    ideas = [idea_name(it) for it in cat.of_kind("concept")]
    out.append(ui.header(p, "words worth knowing", "concept", W))
    out += ui.chips(p, "bro what", ideas, W, indent=3)
    out.append("")
    # the panic key, always
    k = cat.get("key:" + catalog.chord_id("SUPER + CTRL + ALT + B"))
    if k:
        head = "   " + p.bad(p.bold(p.i("bail") + " panic? ")) + ui.keycaps(p, k["chord"])
        tail = p.dim("everything plain, right now ") + p.dim(p.i("dot")) + p.dim(" back: ") + p.accent("bro unbail")
        if swidth(head) + 2 + swidth(tail) <= W:
            out.append(head + "  " + tail)
        else:
            out += [head, "   " + tail]
    t = tip(cat)
    if t:
        out.append("")
        for i, l in enumerate(p.wrap(t, W - 9)):
            out.append(("   " + p.accent2(p.i("tip") + " tip ") if i == 0 else "         ") + l)
    out.append("")
    return out


# ------------------------------------------------------------------------------------------- explain
def _usage(cat, it) -> str:
    if it.get("usage"):
        return it["usage"]
    parts = ["bro", it["path"]]
    kids = cat.children(it["path"])
    if kids:
        parts.append("COMMAND")
    for a in it.get("args", []):
        n = a["name"]
        if a.get("repeat"):
            n += "…"
        parts.append(f"[{n}]" if a.get("optional") else n)
    if it.get("flags"):
        parts.append("[options]")
    return env.products.command(" ".join(parts))


def _values_line(a) -> str:
    vs = values.provide(a.get("values"))
    if not vs:
        return ""
    names = [v for v, _ in vs]
    s = " ".join(names[:10])
    return s + (f" … (+{len(names) - 10})" if len(names) > 10 else "")


def render_item(cat, it, p, others=None) -> list[str]:
    from .setting_text import command
    W = _w(p)
    inner = W - 4
    kind = it["kind"]
    lines = []

    def para(text):
        lines.extend(p.wrap(text, inner))

    def blank():
        if lines and lines[-1] != "":
            lines.append("")

    def sub(title):
        blank()
        lines.append(p.bold(p.fg(p.mutedc, title.upper())) if p.color else title.upper())

    def pairs(rows, maxleft=30):
        rows = [(env.products.command(command(left)), right) for left, right in rows]
        lines.extend(ui.twocol(p, rows, inner, indent=0, maxleft=maxleft))

    title, right = "", ""
    if kind == "command":
        title = command("bro " + it["path"])
        if title != "bro " + it["path"]:
            from .settings import help_lines
            return help_lines(title.split()[1:])
        title = env.products.command(title)
        right = {"read": "just looks", "changes": "changes things", "careful": "careful"}.get(it.get("safety"), "")
        if it.get("hidden"):
            right = "plumbing"
        lines.append(p.accent(_usage(cat, it)))
        blank()
        if it.get("body"):
            para(it["body"])
        elif it.get("summary"):
            para(it["summary"][0].upper() + it["summary"][1:] + ".")
        kids = cat.children(it["path"])
        if kids:
            sub("moves")
            pairs([(k["path"].split()[-1], k.get("summary", "")) for k in kids], maxleft=16)
        if it.get("args"):
            sub("arguments")
            rows = []
            for a in it["args"]:
                v = _values_line(a)
                rows.append((a["name"] + (" (optional)" if a.get("optional") else ""),
                             a.get("summary", "") + (f" — _{v}_" if v else "")))
            pairs(rows, maxleft=22)
        fl = [f for f in it.get("flags", []) if not f.get("hidden")]
        if fl:
            sub("options")
            pairs([(f["name"] + (" " + f["arg"] if f.get("arg") else ""), f.get("summary", "")) for f in fl], maxleft=24)
        if it.get("examples"):
            sub("try")
            pairs([(c, d) for c, d in it["examples"]], maxleft=34)
    elif kind == "key":
        title = it.get("title", "")
        lines.append(ui.keycaps(p, it["chord"]) + "  " + p.markup(it.get("summary", "")))
        if it.get("body"):
            blank()
            para(it["body"])
        live = None if "live" in it else state.live_binds()
        if "live" in it or (live is not None and "finger" not in it["chord"] and not any(x in it["chord"] for x in ("…", "/", "?", "Arrows", "Drag"))):
            bound = it["live"] if "live" in it else _bound(live, it["chord"])
            blank()
            lines.append((p.good(p.i("ok") + " bound in this session") if bound else
                          p.warn(p.i("warn") + " not bound in this session")) +
                         (p.dim(f" — {bound}") if isinstance(bound, str) and bound else ""))
    elif kind == "component":
        title = it.get("title", it["comp"])
        inst = state.installed()
        holds = state.holds()
        if it.get("status") == "building":
            right = "being built"
        elif it["comp"] in holds:
            right = "on hold"
        elif it["comp"] in inst:
            right = "installed"
        elif inst:
            right = "not installed"
        if it.get("body"):
            para(it["body"])
        moves = [t for t in cat.top_commands() if t["comp"] == it["comp"]]
        if moves:
            sub("moves")
            pairs([("bro " + t["path"], t.get("summary", "")) for t in moves], maxleft=20)
        ideas = [c for c in cat.of_kind("concept") if c["comp"] == it["comp"]]
        keys = [k for k in cat.of_kind("key") if k["comp"] == it["comp"]]
        if keys:
            sub("keys")
            for k in keys:
                lines.append(ui.keycaps(p, k["chord"]) + "  " + p.markup(k.get("summary", "")))
        if ideas:
            sub("ideas")
            lines += ui.chips(p, "bro what", [idea_name(c) for c in ideas], inner, indent=0)
    elif kind == "recipe":
        title = it.get("task", "")
        if it.get("body"):
            para(it["body"])
            blank()
        rendered = []
        for cmd, what_ in it.get("steps", []):
            cmd = command(cmd)
            is_key = "+" in cmd and cmd.upper() == cmd and " " in cmd
            left = ui.keycaps(p, cmd) if is_key else p.accent(cmd)
            rendered.append((left, swidth(left), what_))
        cap = min(34, inner // 2)
        lw = min(cap, max((w for _l, w, _d in rendered), default=0)) + 2
        for i, (left, w, what_) in enumerate(rendered, 1):
            num = p.accent2(f"{i}.") if p.color else f"{i}."
            if w + 2 > lw:
                lines.append(f"{num} {left}")
                for wl in p.wrap(what_, inner - 3):
                    lines.append("   " + (p.dim(term.strip_ansi(wl)) if p.color else wl))
            else:
                wl = p.wrap(what_, inner - 3 - lw)
                lines.append(f"{num} {left}{' ' * (lw - w)}{wl[0]}")
                for x in wl[1:]:
                    lines.append(" " * (3 + lw) + x)
    elif kind == "setting":
        title = it.get("title") or it["key"]
        para(it.get("body") or it.get("summary") or "")
        from . import setting_catalog as sc
        areas = sc.load()["areas"]
        # A local setting and a deck override can share the same stored key.
        for name in sorted(areas, key=lambda name: name == "deck"):
            area = areas[name]
            row = next((r for r in area["keys"].values() if r["full_key"] == it["key"]), None)
            if row and "set" in row["canonical"]:
                sub("set this with")
                if it.get("example"):
                    lines.append(p.accent(it["example"]))
                    break
                form = row["canonical"]["set"]
                options = form.get("values", {})
                example = next(iter(options.values()), form["argv"])
                if name == env.products.PET_COMMAND or it["key"].startswith("boombox.bruddy-"):
                    title = env.products.command("bro set " + name + " " + row["key"]).removeprefix("bro set ")
                lines.append(p.accent(env.products.command("bro " + " ".join(example).replace("{value}", "<value>"))))
                break
    elif kind == "place":
        title = it.get("thing", "")
        path = env.expand(it.get("path", ""))
        ex = os.path.exists(path)
        lines.append(p.accent(env.tilde(path)) + "  " + (p.good(p.i("ok") + " here") if ex else p.dim(p.i("off") + " not on this machine")))
        blank()
        pairs([("owner", it.get("owner", "")), ("edit it?", it.get("edit", ""))], maxleft=10)
        if it.get("body"):
            blank()
            para(it["body"])
    else:  # concept
        title = it.get("title", "")
        if it.get("body"):
            para(it["body"])
        if it.get("try"):
            sub("try")
            pairs([(c, d) for c, d in it["try"]], maxleft=34)
    see = [env.products.command(ui.ref_label(cat, r)) for r in it.get("see", [])]
    if see:
        blank()
        lines += ui.chips(p, "see also", see, inner, indent=0)
    label = (p.i(kind) + " " if p.unicode else "") + KIND_LABEL.get(kind, kind)
    out = [""] + ui.card(p, label, title, lines, W, headline=it.get("headline"), right=right)
    if others:
        out.append("")
        out += ui.chips(p, "also matched", [_others_label(cat, o) for o in others], W, indent=2)
        out.append("  " + p.dim("explain one: ") + p.accent("bro what ") + p.dim("<any of these>"))
    out.append("")
    return out


def _others_label(cat, it):
    if it["kind"] == "command":
        return env.products.command("bro " + it["path"])
    if it["kind"] == "key":
        return it["chord"]
    if it["kind"] == "recipe":
        return "how " + it["id"].split(":", 1)[1]
    if it["kind"] == "place":
        return "where " + it["id"].split(":", 1)[1]
    return idea_name(it)


def _bound(live: list, chord: str):
    """Is chord bound in the live session? Returns its description (str), True, or False."""
    mods = {"SHIFT": 1, "CTRL": 4, "CONTROL": 4, "ALT": 8, "SUPER": 64}
    parts = [x.strip() for x in chord.split("+")]
    mask, key = 0, None
    for x in parts:
        if x.upper() in mods:
            mask |= mods[x.upper()]
        else:
            key = x
    if key is None:
        return False
    for b in live:
        if b.get("submap"):
            continue
        if b.get("modmask") == mask and b.get("key", "").lower() == key.lower():
            return b.get("description") or True
    return False


def not_found(cat, q, p) -> list[str]:
    W = _w(p)
    hits = cat.search(q, limit=6)
    from .spelling import us_text
    out = ["", "  " + p.warn(p.i("warn")) + " " + p.markup(f"Never heard of **{us_text(q)}**, bro.")]
    if hits:
        out.append("")
        out.append("  " + p.dim("closest:"))
        out += ui.twocol(p, [(_others_label(cat, it), it.get("summary") or it.get("headline") or "") for _s, it in hits], W, indent=4)
    out += ["", "  " + p.dim("try ") + p.accent("bro what") + p.dim(" for the map, ") + p.accent("bro how") +
            p.dim(" for recipes, ") + p.accent("bro what --list ideas") + p.dim(" for every word."), ""]
    return out


def explain(cat, words: list[str], p, as_json=False) -> tuple[list[str], int]:
    query = words[1:] if words[:1] == ["bro"] else words
    if query and query[0] in ("set", "get", "list", "try", "reset") and not as_json:
        from .settings import help_lines
        return help_lines(query), 0
    from . import setting_catalog as sc
    subject = " ".join(query).removeprefix("setting:")
    exact = cat.get("setting:" + subject)
    if not exact and subject:
        titled = [row for row in cat.of_kind("setting") if row.get("title", "").casefold() == subject.casefold()]
        if len(titled) == 1:
            exact = titled[0]
    if exact:
        return ([json.dumps(exact, indent=2, ensure_ascii=False)] if as_json else render_item(cat, exact, p)), 0
    if len(query) > 2 and (form := sc.shortest(query)) and not as_json:
        from .settings import help_lines
        return [env.products.command("bro " + " ".join(form)), *help_lines(form)], 0
    q = " ".join(words)
    kinds = None
    if words and words[0] == "bro" and len(words) > 1:  # `bro what bro deck` = the move, not the idea
        kinds = {"command"}
    elif q.startswith("how ") and len(words) > 1:
        kinds = {"recipe"}
        q = q[4:]
    elif q.startswith("where ") and len(words) > 1:
        kinds = {"place"}
        q = q[6:]
    # A bare name asks about the character. An explicit command still names the old move.
    who = {**dict.fromkeys(env.products.spellings(env.products.TUTORIAL_GUIDE), "concept:lil-bro"),
           **dict.fromkeys(env.products.PET_SPELLINGS, "component:bruddy")}.get(q.casefold(), "")
    if kinds is None and (character := cat.get(who)):
        return ([json.dumps(character, indent=2, ensure_ascii=False)] if as_json else render_item(cat, character, p)), 0
    from .keys import exact_key
    explicit = exact_key(cat, q) if kinds is None else None
    if explicit is not None:
        if not explicit:
            return [p.dim("No matching shortcut in this list. Try ") + p.accent("bro keys --all") + "."], 1
        best = explicit[0]
        return ([json.dumps(best, indent=2, ensure_ascii=False)] if as_json else render_item(cat, best, p)), 0
    hits = cat.search(q, kinds=kinds, limit=8, include_hidden=True)
    if not hits or hits[0][0] < 200:
        return not_found(cat, q, p), 1
    best_s, best = hits[0]
    # an exact command path beats a same-scoring alias elsewhere
    others = [it for s, it in hits[1:] if s >= max(300, best_s - 120) and it is not best][:4]
    if as_json:
        return [json.dumps(best, indent=2, ensure_ascii=False)], 0
    return render_item(cat, best, p, others), 0


def listing(cat, kind_word: str, p) -> tuple[list[str], int]:
    kind = LIST_KINDS.get(kind_word.rstrip("s") + "s", LIST_KINDS.get(kind_word))
    if not kind:
        return [f"bro what --list: one of {', '.join(LIST_KINDS)}"], 64
    W = _w(p)
    out = ["", ui.header(p, kind_word, kind, W)]
    if kind == "command":
        rows = [(env.products.command("bro " + it["path"]), it.get("summary", "")) for it in cat.live_commands()]
    elif kind == "key":
        rows = [(it["chord"], it.get("summary", "")) for it in cat.of_kind("key")]
    elif kind == "recipe":
        rows = [(it["id"].split(":", 1)[1], it.get("task", "")) for it in cat.of_kind("recipe")]
    elif kind == "place":
        rows = [(it["id"].split(":", 1)[1], it.get("thing", "")) for it in cat.of_kind("place")]
    elif kind == "component":
        rows = [(it["title"] if it["comp"] == "bruddy" else it["comp"], it.get("summary", "")) for it in cat.of_kind("component")]
    else:
        rows = [(idea_name(it), it.get("summary") or it.get("headline", "")) for it in cat.of_kind(kind)]
    out += ui.twocol(p, rows, W, indent=3, maxleft=30)
    out.append("")
    return out, 0


# ------------------------------------------------------------------------------------------- how / where
def how(cat, words, p) -> tuple[list[str], int]:
    W = _w(p)
    if not words:
        out = ["", ui.header(p, "how do I …", "recipe", W)]
        rows = [(f"bro how {it['id'].split(':', 1)[1]}", it.get("task", "")) for it in cat.of_kind("recipe")]
        out += ui.twocol(p, rows, W, indent=3, maxleft=32)
        out += ["", "   " + p.dim("say it your way: ") + p.accent("bro how save battery") + p.dim(", ") +
                p.accent("bro how make my own deck"), ""]
        return out, 0
    q = " ".join(words)
    hits = cat.search(q, kinds={"recipe"}, limit=5)
    if hits and hits[0][0] >= 250:
        others = [it for s, it in hits[1:] if s >= hits[0][0] - 100][:3]
        lines = render_item(cat, hits[0][1], p)
        if others:
            lines = lines[:-1] + ui.chips(p, "also", ["bro how " + o["id"].split(":", 1)[1] for o in others], W) + [""]
        return lines, 0
    # no recipe: a task the desktop does when told ("restart", "mute discord") has its command's card
    from .grammar import resolve
    said, status = resolve(q, cat)
    if status == "ok" and not said[0].guessed:
        argv = said[0].argv
        for n in range(len(argv), 0, -1):
            card = cat.get("bro " + " ".join(argv[:n]))
            if card and card["kind"] == "command":
                return render_item(cat, card, p), 0
    # maybe it's a thing to explain; "take a screenshot" is about the screenshot
    thing = " ".join(w for w in q.split()[1:] if w not in ("a", "an", "the", "my"))
    if thing:
        named = cat.search(thing, kinds={"key", "command", "concept"}, limit=1)
        if named and named[0][0] >= 1000:
            return render_item(cat, named[0][1], p), 0
    any_hit = cat.search(q, limit=1)
    if any_hit and any_hit[0][0] >= 600:
        return render_item(cat, any_hit[0][1], p), 0
    out = not_found(cat, q, p)
    return out, 1


def where(cat, words, p, path_only=False) -> tuple[list[str], int]:
    W = _w(p)
    if not words:
        if path_only:
            return ["bro where --path needs a thing"], 64
        out = ["", ui.header(p, "where things live", "place", W)]
        rows = []
        for it in cat.of_kind("place"):
            path = env.expand(it.get("path", ""))
            mark = p.good(p.i("ok")) if os.path.exists(path) else p.dim(p.i("off"))
            rows.append((it["id"].split(":", 1)[1], f"{mark} `{env.tilde(path)}` — {it.get('thing', '')}"))
        out += ui.twocol(p, rows, W, indent=3, maxleft=18)
        out += ["", "   " + p.good(p.i("ok")) + p.dim(" exists here   ") + p.dim(p.i("off") + " not on this machine (yet)"), ""]
        return out, 0
    q = " ".join(words)
    hits = cat.search(q, kinds={"place"}, limit=4)
    if not hits or hits[0][0] < 250:  # "config for the bar" -> "bar"
        frame = {"config", "configuration", "file", "files", "settings", "setting", "conf", "for", "of", "the", "my",
                 "a", "is", "are", "where", "lives", "live", "stored", "kept", "stuff"}
        core = [w for w in words if w.lower() not in frame]
        if core and core != words:
            hits = cat.search(" ".join(core), kinds={"place"}, limit=4)
    if not hits or hits[0][0] < 250:
        if path_only:
            return [f"bro where: nothing called {q!r}"], 1
        return not_found(cat, q, p), 1
    it = hits[0][1]
    if path_only:
        return [env.expand(it.get("path", ""))], 0
    others = [o for s, o in hits[1:] if s >= hits[0][0] - 80][:3]
    lines = render_item(cat, it, p)
    if others:
        lines = lines[:-1] + ui.chips(p, "also", ["bro where " + o["id"].split(":", 1)[1] for o in others], W) + [""]
    return lines, 0


# ------------------------------------------------------------------------------------------- CLIs
def _help(cat, path, p):
    it = cat.command(path)
    term.out(render_item(cat, it, p) if it else [f"bro {path}"])
    return 0


def cli_what(argv) -> int:
    from .keys import session_catalog
    cat = session_catalog(catalog.load())
    p = term.Paint()
    words, as_json, lst = [], False, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            return _help(cat, "what", p)
        if a == "--json":
            as_json = True
        elif a == "--list":
            lst = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("-") else "moves"
            i += 1 if i + 1 < len(argv) and not argv[i + 1].startswith("-") else 0
        elif a.startswith("--list="):
            lst = a.split("=", 1)[1]
        else:
            words.append(a)
        i += 1
    if len(words) > 2 and words[0] == "does" and words[-1].rstrip("?") == "do":  # "what does bail do"
        words = words[1:-1]
    if lst:
        lines, rc = listing(cat, lst, p)
    elif not words:
        lines, rc = overview(cat, p), 0
    else:
        lines, rc = explain(cat, words, p, as_json)
    term.out(lines)
    return rc


def cli_how(argv) -> int:
    cat = catalog.load()
    p = term.Paint()
    if any(a in ("-h", "--help") for a in argv):
        return _help(cat, "how", p)
    lines, rc = how(cat, [a for a in argv if not a.startswith("-")], p)
    term.out(lines)
    return rc


def cli_where(argv) -> int:
    cat = catalog.load()
    p = term.Paint()
    if any(a in ("-h", "--help") for a in argv):
        return _help(cat, "where", p)
    path_only = "--path" in argv
    lines, rc = where(cat, [a for a in argv if not a.startswith("-")], p, path_only)
    term.out(lines, None)
    return rc
