"""Building blocks every lingo view uses: the wordmark, section headers, gradient-framed cards (the window
border, drawn in text), keycaps, two-column lists, chips. All take a term.Paint and return lines."""
from . import term
from .term import swidth, truncate

# The wordmark: a 5x6-pixel font drawn with half blocks (3 text rows per letter).
_GLYPHS = {
    "H": ["X...X", "X...X", "XXXXX", "X...X", "X...X", "X...X"],
    "Y": ["X...X", "X...X", ".X.X.", "..X..", "..X..", "..X.."],
    "P": ["XXXX.", "X...X", "XXXX.", "X....", "X....", "X...."],
    "R": ["XXXX.", "X...X", "XXXX.", "X.X..", "X..X.", "X...X"],
    "B": ["XXXX.", "X...X", "XXXX.", "X...X", "X...X", "XXXX."],
    "O": [".XXX.", "X...X", "X...X", "X...X", "X...X", ".XXX."],
}


def _glyph_rows(ch: str) -> list[str]:
    g = _GLYPHS[ch]
    rows = []
    for r in range(0, 6, 2):
        line = ""
        for c in range(5):
            top, bot = g[r][c] == "X", g[r + 1][c] == "X"
            line += "█" if top and bot else "▀" if top else "▄" if bot else " "
        rows.append(line)
    return rows


def wordmark(p: term.Paint, word: str = "HYPRBRO", indent: int = 2):
    """(lines, width): the HyprBro sign in the deck gradient, with a faint floor reflection."""
    if not p.unicode:
        s = "H Y P R B R O"
        return [" " * indent + p.gradient(s, bold=True)], len(s)
    rows = ["", "", ""]
    for i, ch in enumerate(word):
        gr = _glyph_rows(ch)
        sep = "" if i == 0 else ("   " if i == 4 else " ")
        for r in range(3):
            rows[r] += sep + gr[r]
    w = len(rows[0])
    out = []
    for r, row in enumerate(rows):
        sheen = (0.28, 0.10, 0.0)[r]  # lit from above
        cols = [term.mix(c, "#ffffff", sheen) for c in p.grad]
        out.append(" " * indent + p.gradient(row, cols, bold=True))
    if p.color:
        refl = "".join("▀" if c in "█▀▄" else " " for c in rows[2])
        cols = [term.mix(c, p.pal["bg"], 0.80) for c in p.grad]
        out.append(" " * indent + p.gradient(refl, cols))
    return out, w


def header(p: term.Paint, title: str, icon: str = "", width: int | None = None, indent: int = 1) -> str:
    width = width or p.width
    ic = (p.i(icon) + " ") if icon else ""
    label = f"{ic}{title.upper()}"
    lw = swidth(label)
    rule = ("─" if p.unicode else "-") * max(0, width - lw - indent - 2)
    return " " * indent + p.gradient(label, bold=True) + " " + p.dim(rule)


def keycaps(p: term.Paint, chord: str, color: str | None = None) -> str:
    """'SUPER + CTRL + B' -> chips (color: the cap text color, default the accent)."""
    if chord == "No shortcut":
        return p.dim(chord)
    parts = [x.strip() for x in chord.split("+")] if "+" in chord and not chord.endswith("+") else [chord]
    caps = []
    for k in parts:
        if not k:
            continue
        if p.color:
            caps.append(p.bg(p.pal["surface"], p.fg(color or p.accentc, f" {k} ")) if not p.pal.get("neutral")
                        else p.bg(p.pal["surface"], f" {k} "))
        else:
            caps.append(f"[{k}]")
    return (p.dim("+") if p.color else "+").join(caps)


def card(p: term.Paint, label: str, title: str, lines: list[str], width: int | None = None,
         headline: str | None = None, right: str = "") -> list[str]:
    """A box whose frame is the deck gradient running around it (like the window border). `lines` are
    already styled and must fit width-4."""
    W = min(width or p.width, p.width)
    inner = W - 4
    U = p.unicode
    tl, tr, bl, br, h, v = ("╭", "╮", "╰", "╯", "─", "│") if U else ("+", "+", "+", "+", "-", "|")
    body = []
    if headline:
        for hl in p._wrap_spans(p.spans(headline), inner):
            body.append(p.gradient(term.strip_ansi(hl), bold=True) if p.color else hl)
        body.append("")
    body += lines
    n = len(body)
    perim = 2 * (W - 1) + 2 * (n + 1)

    def edge(pos: int) -> str:  # color at a position along the frame, clockwise from top-left
        return term.along(p.grad, (pos % perim) / perim * 1.0)

    out = []
    # top: ╭─ label · title ──────── right ─╮
    tag = f" {label} " if label else " "
    ttl = f"{title} " if title else ""
    rt = f" {right} " if right else ""
    room = W - 4 - swidth(tag) - swidth(ttl) - swidth(rt)
    if room < 2:
        rt = ""
        room = W - 4 - swidth(tag) - swidth(ttl)
    if room < 2:
        ttl = truncate(ttl.rstrip(), max(1, swidth(ttl) - (2 - room) - 1)) + " "
        room = W - 4 - swidth(tag) - swidth(ttl)
    top_plain = tl + h + tag + ttl + h * room + rt + h + tr
    if p.color:
        seg = []
        k = 0
        lab_start = 2
        lab_end = lab_start + swidth(tag) + swidth(ttl)
        for ch in top_plain:
            c = edge(k)
            if lab_start <= k < lab_end and ch != " ":
                seg.append(p._c(term.mix(c, "#ffffff", 0.15), 38) + "\x1b[1m" + ch + "\x1b[22m")
            elif rt and len(top_plain) - 2 - len(rt) <= k < len(top_plain) - 2 and ch != " ":
                seg.append(p._c(p.mutedc, 38) + ch)
            else:
                seg.append(p._c(c, 38) + ch)
            k += 1
        out.append("".join(seg) + "\x1b[0m")
    else:
        out.append(top_plain)
    fill = p.in_bro_term and p.color
    for i, line in enumerate(body):
        lw_ = swidth(line)
        if lw_ > inner:
            line = truncate(term.strip_ansi(line), inner)
            lw_ = swidth(line)
        padding = " " * (inner - lw_)
        lc = p.fg(edge(perim - 1 - i), v) if p.color else v
        rc = p.fg(edge(W - 1 + i + 1), v) if p.color else v
        content = " " + line + padding + " "
        if fill:
            content = p._c(p.pal["surface"], 48) + content.replace("\x1b[0m", "\x1b[0m" + p._c(p.pal["surface"], 48)) + "\x1b[0m"
        out.append(lc + content + rc)
    bot = bl + h * (W - 2) + br
    if p.color:
        seg = []
        for j, ch in enumerate(bot):
            seg.append(p._c(edge(W - 1 + n + 1 + (W - 1 - j)), 38) + ch)
        out.append("".join(seg) + "\x1b[0m")
    else:
        out.append(bot)
    return out


def twocol(p: term.Paint, rows: list[tuple[str, str]], width: int, indent: int = 2, left_style=None,
           maxleft: int = 30, gap: int = 2) -> list[str]:
    """[(left, right)] aligned; left styled with left_style (default accent), right wrapped under itself."""
    if not rows:
        return []
    left_style = left_style or p.accent
    lw = min(maxleft, max(swidth(l) for l, _ in rows)) + gap
    out = []
    for l, r in rows:
        ls = l if swidth(l) <= lw - gap else truncate(l, lw - gap)
        if swidth(l) > lw - gap and swidth(l) <= width - indent - 4:
            out.append(" " * indent + left_style(l))
            for rl in (p.wrap(r, width - indent - lw) if r else []):
                out.append(" " * (indent + lw) + rl)
            continue
        rl = p.wrap(r, max(12, width - indent - lw)) if r else [""]
        out.append(" " * indent + left_style(ls) + " " * (lw - swidth(ls)) + rl[0])
        for x in rl[1:]:
            out.append(" " * (indent + lw) + x)
    return out


def chips(p: term.Paint, label: str, items: list[str], width: int, indent: int = 2) -> list[str]:
    if not items:
        return []
    sep = f" {p.i('dot')} "
    out, cur = [], " " * indent + p.dim(label + " ")
    curw = indent + swidth(label) + 1
    first = True
    for it in items:
        s = (p.dim(sep) if not first else "") + p.accent(it)
        w = (swidth(sep) if not first else 0) + swidth(it)
        if curw + w > width and not first:
            out.append(cur)
            cur = " " * (indent + swidth(label) + 1) + p.accent(it)
            curw = indent + swidth(label) + 1 + swidth(it)
        else:
            cur += s
            curw += w
        first = False
    out.append(cur)
    return out


def ref_label(cat, ref: str) -> str:
    """How a `see` reference reads: commands as `bro x y`, keys as the chord, others as their title."""
    it = cat.resolve(ref)
    if not it:
        return ref
    if it["kind"] == "command":
        return "bro " + it["path"]
    if it["kind"] == "key":
        return it["chord"]
    if it["kind"] == "recipe":
        return "bro how " + it["id"].split(":", 1)[1]
    if it["kind"] == "place":
        return "bro where " + it["id"].split(":", 1)[1]
    if it["kind"] == "component":
        return "bro what " + it["comp"]
    return "bro what " + it["id"].split(":", 1)[1]


def state_line(p: term.Paint, st: dict) -> str:
    """'◆ golden-era  ➤ full-send  ● all systems go' (from state.snapshot pieces)."""
    parts = []
    d = st.get("deck") or {}
    if d.get("name"):
        parts.append(p.i("deck") + " " + p.gradient(d["name"], bold=True))
    s = st.get("send") or {}
    if s.get("level"):
        lvl = s["level"]
        col = {"full-send": p.accentc, "chill": p.pal["good"], "locked-in": p.accent2c}.get(lvl, p.accentc)
        parts.append(p.fg(col, p.i(lvl) + " " + lvl) + (p.dim(" (pinned)") if s.get("mode") == "pinned" else ""))
    b = st.get("bail") or {}
    if b.get("bailed"):
        parts.append(p.bold(p.bad(p.i("bail") + " BAILED")))
    if not parts:
        parts.append(p.dim("not installed yet — bro install"))
    return "  ".join(parts)
