"""Terminal typesetting for lingo: deck colors, gradients, rails, wrapping, width and fallbacks.

Rules: NO_COLOR (any value) or a pipe -> no escape codes at all (FORCE_COLOR/CLICOLOR_FORCE override the
pipe rule, never NO_COLOR). Truecolor when the terminal says so (COLORTERM, kitty), else 256, else 16.
Non-UTF-8 locale or LINGO_ASCII=1 -> pure ASCII. Width from LINGO_WIDTH, COLUMNS or the tty.
Inline markup in catalog text: `code` (a command: accent), **strong**, _muted_.
"""
from functools import lru_cache
import json
import os
import re
import sys
import unicodedata

from . import env
from .spelling import neutral as neutral_tag

GOLDEN = {
    "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"],
    "accent": "#38d9de", "accent2": "#b669ff", "bg": "#0b0d12", "surface": "#161a22",
    "fg": "#e8ecf4", "muted": "#8b93a7", "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
}

ICONS_U = {  # every glyph here is in JetBrains Mono (checked with fontTools): no tofu, no emoji width games
    "deck": "◆", "send": "▶", "bail": "⏻", "rig": "⊞", "key": "⌘", "concept": "◇", "command": "▸",
    "component": "◈", "recipe": "≡", "place": "⌂", "tip": "✶", "ok": "✓", "warn": "▲", "bad": "✗",
    "off": "○", "on": "●", "arrow": "→", "dot": "·", "bullet": "•", "more": "…", "rail": "▎",
    "full-send": "▶", "chill": "≈", "locked-in": "◎", "search": "❯", "sel": "▌", "lingo": "✶",
    "look": "◆", "power": "◔", "safety": "⏻", "screens": "⊡", "system": "⊛", "you": "●",
}
ICONS_A = {
    "deck": "*", "send": ">", "bail": "!", "rig": "#", "key": "^", "concept": "o", "command": ">",
    "component": "#", "recipe": "=", "place": "@", "tip": "*", "ok": "ok", "warn": "!!", "bad": "XX",
    "off": "o", "on": "*", "arrow": "->", "dot": "-", "bullet": "-", "more": "...", "rail": "|",
    "full-send": ">", "chill": "~", "locked-in": "o", "search": ">", "sel": ">", "lingo": "*",
    "look": "*", "power": "!", "safety": "!", "screens": "=", "system": "%", "you": ":)",
}


# ------------------------------------------------------------------------------------------- colors
def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) not in (6, 8):
        return (200, 200, 200)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_hex(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(x))) for x in c)


def mix(a: str, b: str, t: float) -> str:
    ca, cb = hex_rgb(a), hex_rgb(b)
    return rgb_hex([ca[i] + (cb[i] - ca[i]) * t for i in range(3)])


def lum(h: str) -> float:
    r, g, b = (x / 255 for x in hex_rgb(h))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def along(colors: list[str], t: float) -> str:
    """Color at t in [0,1] along a multi-stop gradient."""
    if not colors:
        return GOLDEN["accent"]
    if len(colors) == 1:
        return colors[0]
    t = max(0.0, min(1.0, t)) * (len(colors) - 1)
    i = min(int(t), len(colors) - 2)
    return mix(colors[i], colors[i + 1], t - i)


def load_palette() -> dict:
    """The riding deck's palette (resolved deck JSON), golden-era defaults for anything missing."""
    pal = dict(GOLDEN)
    pal["deck"] = None
    pal["title"] = None
    try:
        with open(env.deck_file()) as f:
            d = json.load(f)
        p = d.get("palette") or {}
        for k in GOLDEN:
            v = p.get(k)
            if k == "rainbow" and isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                pal[k] = [x[:7] for x in v]
            elif isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v):
                pal[k] = v[:7]
        w = d.get("window") or {}
        bc = w.get("border_colors")
        if isinstance(bc, list) and bc and all(isinstance(x, str) and x.startswith("#") for x in bc):
            pal["border"] = [x[:7] for x in bc]
        pal["deck"] = d.get("name")
        pal["title"] = d.get("title")
        pal["neutral"] = neutral_tag(d.get("tags"))
    except (OSError, ValueError, AttributeError):
        pass
    pal.setdefault("border", pal["rainbow"])
    pal.setdefault("neutral", False)
    # the terminal's text gradient: rainbow with a little more pink by default (lingo.text / pink_bias);
    # a color-neutral deck stays neutral unless you chose otherwise
    try:
        from . import prefs
        mode, where = prefs.get("text")
        if pal["neutral"] and where != "yours":
            pal["text"] = [pal["muted"], pal["fg"]]
        else:
            pal["text"] = prefs.text_gradient(pal, mode)
    except Exception:  # noqa: BLE001
        pal["text"] = pal["rainbow"]
    return pal


# ------------------------------------------------------------------------------------------- capabilities
def _utf8() -> bool:
    if os.environ.get("LINGO_ASCII") == "1":
        return False
    for v in ("LC_ALL", "LC_CTYPE", "LANG"):
        val = os.environ.get(v)
        if val:
            return "utf-8" in val.lower() or "utf8" in val.lower()
    return (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") == "utf8"


def color_mode(stream=None) -> str:
    stream = stream or sys.stdout
    if "NO_COLOR" in os.environ:
        return "none"
    forced = os.environ.get("FORCE_COLOR") or os.environ.get("CLICOLOR_FORCE")
    if forced in ("0", "false"):
        return "none"
    if not forced:
        try:
            if not stream.isatty():
                return "none"
        except (AttributeError, ValueError):
            return "none"
    term = os.environ.get("TERM", "")
    if term == "dumb" and not forced:
        return "none"
    if os.environ.get("LINGO_COLOR") in ("16", "256", "truecolor"):
        return os.environ["LINGO_COLOR"]
    ct = os.environ.get("COLORTERM", "").lower()
    if ct in ("truecolor", "24bit") or "kitty" in term or "direct" in term or os.environ.get("KITTY_WINDOW_ID") \
            or os.environ.get("WEZTERM_PANE") or term in ("foot", "foot-extra", "alacritty", "xterm-ghostty"):
        return "truecolor"
    if forced and forced not in ("1", "true"):
        return {"2": "256", "3": "truecolor"}.get(forced, "16")
    if "256" in term:
        return "256"
    return "16"


def term_width(stream=None) -> int:
    for v in ("LINGO_WIDTH", "COLUMNS"):
        try:
            w = int(os.environ.get(v, ""))
            if w > 0:
                return w
        except ValueError:
            pass
    stream = stream or sys.stdout
    try:
        return os.get_terminal_size(stream.fileno()).columns
    except (OSError, AttributeError, ValueError):
        try:
            return os.get_terminal_size(2).columns
        except OSError:
            return 80


# ------------------------------------------------------------------------------------------- width
_ANSI = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b_[^\x1b]*\x1b\\")  # CSI, OSC, APC (kitty graphics)


def strip_ansi(s: str) -> str:
    return _ANSI.sub("", s)


@lru_cache(maxsize=4096)
def cwidth(ch: str) -> int:
    o = ord(ch)
    if o < 32 or 0x7F <= o < 0xA0:
        return 0
    if unicodedata.combining(ch) or o in (0x200B, 0x200C, 0x200D, 0xFE0F, 0xFE0E):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    if 0x1F300 <= o <= 0x1FAFF or 0x2600 <= o <= 0x26FF and unicodedata.east_asian_width(ch) == "W":
        return 2
    return 1


def swidth(s: str) -> int:
    s = strip_ansi(s)
    return len(s) if s.isascii() and s.isprintable() else sum(map(cwidth, s))


def truncate(s: str, w: int, ell: str = "…") -> str:
    """Cut plain text to w cells."""
    if swidth(s) <= w:
        return s
    out, n = [], 0
    ew = swidth(ell)
    for ch in s:
        cw = cwidth(ch)
        if n + cw > w - ew:
            break
        out.append(ch)
        n += cw
    return "".join(out) + ell


# ------------------------------------------------------------------------------------------- the painter
class Paint:
    """One output's color/glyph/width decisions + the deck palette."""

    def __init__(self, stream=None, mode=None, width=None, ascii_=None, palette=None):
        self.stream = stream or sys.stdout
        self.mode = mode or color_mode(self.stream)
        self.color = self.mode != "none"
        self.unicode = _utf8() if ascii_ is None else not ascii_
        self.cols = width or term_width(self.stream)
        self.width = max(40, min(self.cols, 108))
        self.pal = palette or load_palette()
        self.icons = ICONS_U if self.unicode else ICONS_A
        self.in_bro_term = os.environ.get("HYPRBRO_TERM") == "1"
        # house text colors; on a light terminal theme keep the terminal's own fg
        self.fgc = self.pal["fg"]
        self.mutedc = self.pal["muted"]
        self.accentc = self.pal["accent"]
        self.accent2c = self.pal["accent2"]
        self.grad = self.pal.get("text") or (self.pal["rainbow"] if not self.pal.get("neutral")
                                             else [self.pal["muted"], self.pal["fg"]])

    def i(self, name: str) -> str:
        return self.icons.get(name, "")

    # ---- raw SGR
    def _c(self, h: str, layer: int) -> str:
        if not self.color:
            return ""
        r, g, b = hex_rgb(h)
        if self.mode == "truecolor":
            return f"\x1b[{layer};2;{r};{g};{b}m"
        if self.mode == "256":
            if abs(r - g) < 10 and abs(g - b) < 10:
                n = 232 + min(23, max(0, round((r - 8) / 247 * 24)))
            else:
                q = lambda v: 0 if v < 48 else 1 if v < 115 else (v - 35) // 40  # noqa: E731
                n = 16 + 36 * q(r) + 6 * q(g) + q(b)
            return f"\x1b[{layer};5;{n}m"
        # 16 colors: nearest of the 8 hues, bright when light
        cand = {0: (0, 0, 0), 1: (205, 49, 49), 2: (13, 188, 121), 3: (229, 229, 16), 4: (36, 114, 200),
                5: (188, 63, 188), 6: (17, 168, 205), 7: (229, 229, 229)}
        best = min(cand, key=lambda k: sum((a - b) ** 2 for a, b in zip(cand[k], (r, g, b))))
        bright = (r + g + b) / 3 > 140
        base = (90 if bright else 30) if layer == 38 else (100 if bright else 40)
        return f"\x1b[{base + best}m"

    def fg(self, h: str, s: str) -> str:
        return f"{self._c(h, 38)}{s}\x1b[0m" if self.color and s else s

    def bg(self, h: str, s: str) -> str:
        return f"{self._c(h, 48)}{s}\x1b[0m" if self.color and s else s

    def bold(self, s: str) -> str:
        return f"\x1b[1m{s}\x1b[0m" if self.color and s else s

    def dim(self, s: str) -> str:
        return self.fg(self.mutedc, s)

    def accent(self, s: str) -> str:
        return self.fg(self.accentc, s)

    def accent2(self, s: str) -> str:
        return self.fg(self.accent2c, s)

    def good(self, s):
        return self.fg(self.pal["good"], s)

    def warn(self, s):
        return self.fg(self.pal["warn"], s)

    def bad(self, s):
        return self.fg(self.pal["bad"], s)

    def gradient(self, s: str, colors=None, bold=False, t0=0.0, t1=1.0) -> str:
        """Per-character gradient over the visible characters of s."""
        if not self.color or not s:
            return s
        colors = colors or self.grad
        vis = [c for c in s if c != " "]
        n = max(1, len(vis) - 1)
        out, k = [], 0
        pre = "\x1b[1m" if bold else ""
        for ch in s:
            if ch == " ":
                out.append(ch)
                continue
            out.append(self._c(along(colors, t0 + (t1 - t0) * k / n), 38) + pre + ch)
            k += 1
        return "".join(out) + "\x1b[0m"

    def rule(self, width=None, ch=None, colors=None) -> str:
        width = width or self.width
        ch = ch or ("━" if self.unicode else "=")
        return self.gradient(ch * width, colors)

    # ---- inline markup -> styled text
    _TOK = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*|(?<![\w])_[^_\s][^_]*_(?![\w]))")

    def spans(self, text: str) -> list[tuple[str, str]]:
        """[(style, text)] with style in {"", "code", "strong", "muted"}."""
        if not self.unicode:
            text = ascii_fold(text)  # before layout, so widths stay right
        out = []
        for part in self._TOK.split(text):
            if not part:
                continue
            if part.startswith("`") and part.endswith("`") and len(part) > 1:
                value = part[1:-1]
                if value.startswith("bro "):
                    from .setting_text import command
                    value = command(value)
                out.append(("code", value))
            elif part.startswith("**") and part.endswith("**") and len(part) > 3:
                out.append(("strong", part[2:-2]))
            elif part.startswith("_") and part.endswith("_") and len(part) > 2:
                out.append(("muted", part[1:-1]))
            else:
                out.append(("", part))
        return out

    def style(self, kind: str, s: str) -> str:
        if kind == "code":
            return self.accent(s)
        if kind == "strong":  # a defined term (**Drop In**, **the ring**): its own color, like a keyword in a game
            return self.bold(self.fg(self.accent2c, s)) if self.color else s
        if kind == "muted":
            return self.dim(s)
        return s

    def markup(self, text: str) -> str:
        return "".join(self.style(k, s) for k, s in self.spans(text))

    def plain(self, text: str) -> str:
        return "".join(s for _k, s in self.spans(text))

    def wrap(self, text: str, width: int) -> list[str]:
        """Wrap markup text to width cells; returns styled lines. Paragraphs split on blank lines; a line
        starting with '- ' is a bullet with a hanging indent; lines starting with two spaces stay verbatim."""
        lines = []
        paras = re.split(r"\n\s*\n", text.strip("\n"))
        for pi, para in enumerate(paras):
            if pi:
                lines.append("")
            raw_lines = para.split("\n")
            # verbatim block
            if all(l.startswith("  ") or not l.strip() for l in raw_lines):
                for l in raw_lines:
                    lines.append(self.markup(truncate(l, width)))
                continue
            # bullets: each "- " starts an item; continuation lines join it
            items, cur = [], None
            for l in raw_lines:
                s = l.strip()
                if s.startswith("- ") or s.startswith("* "):
                    cur = ["bullet", s[2:]]
                    items.append(cur)
                elif cur is None:
                    cur = ["text", s]
                    items.append(cur)
                else:
                    cur[1] += " " + s
            for kind, body in items:
                if kind == "bullet":
                    b = self.i("bullet") + " "
                    sub = self._wrap_spans(self.spans(body), width - 2)
                    for j, sl in enumerate(sub):
                        lines.append((self.accent(b) if j == 0 else "  ") + sl)
                else:
                    lines += self._wrap_spans(self.spans(body), width)
        return lines

    def _wrap_spans(self, spans, width: int) -> list[str]:
        words = []  # (style, word, space_before)
        for kind, s in spans:
            parts = re.split(r"(\s+)", s)
            for p in parts:
                if not p:
                    continue
                if p.isspace():
                    if words:
                        words[-1] = (words[-1][0], words[-1][1], words[-1][2], True)
                    continue
                words.append((kind, p, False, False))
        lines, cur, curw = [], [], 0
        for idx, (kind, w, _sb, space_after) in enumerate(words):
            ww = swidth(w)
            gap = 1 if cur and words[idx - 1][3] else 0
            if cur and curw + gap + ww > width:
                lines.append("".join(cur))
                cur, curw, gap = [], 0, 0
            if ww > width:
                w = truncate(w, width)
                ww = swidth(w)
            cur.append((" " if gap else "") + self.style(kind, w))
            curw += gap + ww
        if cur:
            lines.append("".join(cur))
        return lines or [""]

    # ---- layout helpers
    def pad(self, s: str, w: int) -> str:
        return s + " " * max(0, w - swidth(s))

    def cols2(self, left: str, right: str, lw: int, total=None) -> list[str]:
        """'left   right…' with right wrapped under itself."""
        total = total or self.width
        rw = max(10, total - lw)
        rl = self.wrap(right, rw) if right else [""]
        out = []
        for j, r in enumerate(rl):
            out.append((self.pad(left, lw) if j == 0 else " " * lw) + r)
        return out


FOLD = {"—": "--", "–": "-", "…": "...", "→": "->", "←": "<-", "↑": "^", "↓": "v", "•": "-", "·": "-", "“": '"',
        "”": '"', "‘": "'", "’": "'", "×": "x", "≤": "<=", "≥": ">=", "✓": "ok", "✗": "x", "▸": ">", "▶": ">",
        "◆": "*", "◇": "o", "⏎": "enter", "⇧": "shift-", "≈": "~", "°": " deg", "±": "+-", "½": "1/2"}


def ascii_fold(s: str) -> str:
    if s.isascii():
        return s
    return "".join(c if ord(c) < 128 else FOLD.get(c, "?") for c in s)


def out(lines, stream=None) -> None:
    s = stream or sys.stdout
    if not _utf8():
        lines = [ascii_fold(l) for l in lines]
    try:
        s.write("\n".join(lines) + "\n")
        s.flush()
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
