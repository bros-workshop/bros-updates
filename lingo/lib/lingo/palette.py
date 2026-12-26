"""bro palette — a filter-as-you-type drop menu of moves → subcommands → arguments, like a slash-command menu.

Draws inline under the cursor on /dev/tty (so `--print` can hand the chosen command to a shell binding on
stdout). Keys: type to filter · ↑↓ / Ctrl-P Ctrl-N move · Tab completes the highlighted word · Shift-Tab or
Backspace on an empty word goes back up · Enter runs (careful moves ask once more) · Esc / Ctrl-C leave.
Pure stdlib; the catalog comes from the JSON cache, so it opens in well under 100 ms.
"""
import codecs
import json
import os
import re
import select
import signal
import sys
import termios
import time
import tty

from . import catalog, complete, env, term, values
from .term import swidth, truncate

FIRST = ["what", "why", "how", "sup", "deck", "send", "keys", "where", "oops", "doctor", "bail", "unbail",
         "rig", "drip", "fit", "lift", "shelf", "lock", "term"]


# ------------------------------------------------------------------------------------------- model
def split_text(text: str) -> tuple[list[str], str]:
    parts = text.split(" ")
    return [w for w in parts[:-1] if w], parts[-1]


def history_file():
    return env.lingo_state() / "history"


def load_history() -> list[str]:
    try:
        lines = history_file().read_text().splitlines()
    except OSError:
        return []
    out = []
    for l in reversed(lines):
        cmd = l.split("\t", 1)[-1]
        if cmd not in out:
            out.append(cmd)
    return out[:200]


def save_history(cmd: str) -> None:
    if os.environ.get("HYPRBRO_NO_STATE_WRITE") == "1" or not env.env_sane()[0]:
        return
    try:
        f = history_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        lines = f.read_text().splitlines()[-499:] if f.exists() else []
        lines.append(time.strftime("%Y-%m-%dT%H:%M:%S") + "\t" + cmd)
        env.atomic_write(f, "\n".join(lines) + "\n")
    except OSError:
        pass


class Model:
    def __init__(self, cat, query: str = ""):
        self.cat = cat
        self.text = query
        self.sel = 0
        self.moved = False
        self.confirm = None
        self.hist = load_history()
        self.items = []
        self.refresh()

    # ---- what's typed
    def words_cur(self):
        return split_text(self.text)

    def node(self):
        words, _cur = self.words_cur()
        words = complete._canon(self.cat, words)
        path = ""
        for w in words:
            nxt = (path + " " + w).strip()
            if self.cat.command(nxt):
                path = nxt
            else:
                break
        return self.cat.command(path) if path else None, path

    def refresh(self):
        words, cur = self.words_cur()
        raw = complete.candidates(self.cat, words, "")
        if not words:  # hide aliases at the top level unless typed
            raw = [c for c in raw if "(= " not in c[1] or (cur and c[0].startswith(cur))]
        raw = [c for c in raw if c[2] != "files"]
        if cur:
            q = catalog.norm(cur)
            scored = []
            loose = []
            weak = []
            for idx, (v, d, k) in enumerate(raw):
                s = catalog.score(q, catalog.norm(v)) if q else 1
                if not words and v in FIRST and v.startswith(q) and v != q:
                    s += 4  # Keep familiar moves first when new prefixes overlap.
                if s > 500:
                    scored.append((-s, idx, (v, d, k)))
                elif s:  # letters in order, or a typo: after the sentences that start with what's typed
                    loose.append((-s, idx, (v, d, k)))
                elif len(q) >= 3 and catalog.score(q, catalog.norm(d)):
                    weak.append((v, d, k))  # matched only through its description: after the sentences
            items = [x[2] for x in sorted(scored)]
            loose = [x[2] for x in sorted(loose)]
        else:
            items = list(raw)
            if not words:
                rank = {m: i for i, m in enumerate(FIRST)}
                hist_first = {}
                for i, h in enumerate(self.hist[:12]):
                    w0 = h.split()[0] if h.split() else ""
                    hist_first.setdefault(w0, i)
                items.sort(key=lambda c: (hist_first.get(c[0], 99), rank.get(c[0], 50), c[0]))
        # sentences: whole sentences that start with what's typed, next to the moves
        node, path = self.node()
        typed = " ".join(catalog.norm(w) for w in self.text.split())
        if typed:
            from . import grammar
            sents = [(sf, d, "say") for sf, d in grammar.surfaces(typed, self.cat)]
            if words and not path:  # inside a sentence: what can come next (deck names, levels…) first
                nxt = [(w, d, "word") for w, d in grammar.next_words(words, cur, self.cat) if not w.startswith("<")]
                items = nxt + sents
            else:
                have = {i[0] for i in items}
                items = items + [x for x in sents if x[0] not in have][:30]
        if cur and not (words and not path):
            have = {i[0] for i in items}
            items += [x for x in loose + weak if x[0] not in have]
        self.items = items
        self.sel = min(self.sel, max(0, len(items) - 1))

    def sentence(self):
        """(match, status) when the typed text reads as a sentence rather than a move path."""
        node, path = self.node()
        words, cur = self.words_cur()
        if path and len(path.split()) == len(words) and not cur:
            return None, "none"
        from . import grammar
        ms, st = grammar.resolve(self.text, self.cat)
        return (ms[0] if ms else None), st

    def set_text(self, t: str):
        self.text = t
        self.sel = 0
        self.moved = False
        self.confirm = None
        self.refresh()

    # ---- actions
    def accept(self) -> bool:
        """Put the highlighted candidate in place of the word being typed. True if text changed."""
        if not self.items:
            return False
        v, _d, kind = self.items[self.sel]
        words, _cur = self.words_cur()
        if kind == "say":
            head = v.split("<", 1)[0].rstrip()
            new = head + " "
            if new.strip() == self.text.strip():
                return False
            self.set_text(new)
            return True
        new = " ".join(words + [v]) + " "
        if new == self.text:
            return False
        self.set_text(new)
        return True

    def back(self):
        words, cur = self.words_cur()
        if cur:
            self.set_text(" ".join(words) + (" " if words else ""))
        elif words:
            self.set_text(" ".join(words[:-1]) + (" " if len(words) > 1 else ""))

    def runnable(self) -> tuple[bool, str]:
        """Can the typed text run as is? (False, why) otherwise."""
        words, cur = self.words_cur()
        if cur:
            return False, "finish the word"
        node, path = self.node()
        if not node or len(path.split()) < len(words) and not node.get("args"):
            m, st = self.sentence()
            if st == "ok" and m:
                return True, ""
            if st == "ambiguous":
                return False, "that could mean two things"
            if not node:
                return False, "pick a move" if not words else "keep going"
        if len(words) == len(path.split()):
            kids = self.cat.children(path)
            if kids and not node.get("default") and not node.get("args"):
                return False, "pick one"
        # required positionals filled?
        rest = words[len(path.split()):]
        npos, j = 0, 0
        while j < len(rest):
            if rest[j].startswith("-"):
                f = complete._flag(node, rest[j])
                if f and f.get("arg"):
                    j += 1
            else:
                npos += 1
            j += 1
        need = len([a for a in node.get("args", []) if not a.get("optional")])
        if npos < need:
            return False, f"needs {node['args'][npos]['name']}"
        return True, ""

    def command(self) -> str:
        return "bro " + " ".join(self.text.split())

    def safety(self) -> str:
        node, path = self.node()
        words, _cur = self.words_cur()
        if not node or len(path.split()) < len(words) and not node.get("args"):
            m, st = self.sentence()
            if m:
                from .say import risk_of
                r = risk_of(self.cat, m)
                return "careful" if (r == "careful" or (m.guessed and r != "read")) else r
        return (node or {}).get("safety", "read")

    def resolved(self) -> str:
        """For the footer: the move a sentence resolves to."""
        m, st = self.sentence()
        return env.products.command(m.canonical) if (m and st == "ok") else ""


# ------------------------------------------------------------------------------------------- view
class View:
    def __init__(self, model: Model, out, p: term.Paint, height: int):
        self.m = model
        self.out = out
        self.p = p
        self.H = height
        self.top = 1  # screen row (1-based) where our region starts
        self.drawn = 0

    def size(self):
        try:
            sz = os.get_terminal_size(self.out.fileno())
            return sz.columns, sz.lines
        except OSError:
            return 80, 24

    def frame(self) -> list[str]:
        p, m = self.p, self.m
        cols, _rows = self.size()
        W = max(40, cols - 1)
        H = self.H
        words, cur = m.words_cur()
        side = W >= 96
        lw = (W * 52 // 100) if side else W
        # ---- input line
        prompt = p.gradient("bro", bold=True) + " " + p.accent(p.i("search")) + " "
        typed = m.text
        caret = p.fg(p.accentc, "▏" if p.unicode else "_")
        line0 = " " + prompt + typed + caret
        hint = ""
        node, path = m.node()
        if not m.items and not cur:
            ok, why_ = m.runnable()
            hint = p.dim("⏎ run" if ok else why_)
        lines = [line0 + ("   " + hint if hint else "")]
        lines.append(" " + p.rule(W - 1, "─" if p.unicode else "-"))
        # ---- list
        list_h = H - 4
        items = m.items
        top = 0
        if m.sel >= list_h:
            top = m.sel - list_h + 1
        vis = items[top:top + list_h]
        vw = min(22, max([swidth(v) for v, _d, _k in vis] + [6])) + 2
        rows = []
        q = catalog.norm(cur)
        for i, (v, d, k) in enumerate(vis):
            idx = top + i
            seld = idx == m.sel
            mark = p.gradient(p.i("sel"), [p.grad[(idx * 2) % len(p.grad)], p.grad[(idx * 2 + 1) % len(p.grad)]]) if seld else " "
            icon = {"move": p.i("command"), "flag": "-", "value": p.i("dot"), "say": "“", "word": p.i("dot")}.get(k, " ")
            name = self._hl(v, q, seld)
            dd = truncate(" ".join(d.replace("`", "").replace("**", "").split()), max(4, lw - vw - 6))
            body = f"{name}{' ' * max(1, vw - swidth(v))}{p.dim(dd) if not seld else p.fg(p.fgc, dd)}"
            row = f"{mark}{p.dim(icon)} {body}"
            if seld and p.color:
                plain_w = swidth(row)
                row = row + " " * max(0, lw - plain_w)
                row = p._c(p.pal["surface"], 48) + row.replace("\x1b[0m", "\x1b[0m" + p._c(p.pal["surface"], 48)) + "\x1b[0m"
            rows.append(row)
        if not items:
            ok, why_ = m.runnable()
            if ok:
                rows.append("  " + p.good(p.i("ok")) + " " + p.accent(m.command()) + p.dim("  ⏎ to run"))
            elif cur:
                rows.append("  " + p.dim(f"nothing starts with “{cur}” here — Backspace, or Shift-Tab to go up"))
            else:
                rows.append("  " + p.dim(why_ or "type to filter"))
        while len(rows) < list_h:
            rows.append("")
        # ---- preview
        prev = self.preview(W - lw - 3 if side else W - 4, list_h if side else 2)
        if side:
            bar = p.dim("│" if p.unicode else "|")
            for i in range(list_h):
                r = rows[i]
                pad = " " * max(0, lw - swidth(r))
                lines.append(" " + r + pad + " " + bar + " " + (prev[i] if i < len(prev) else ""))
        else:
            lines += [" " + r for r in rows[:max(1, list_h - len(prev))]]
            lines += ["   " + x for x in prev]
            while len(lines) < H - 1:
                lines.insert(-len(prev) if prev else len(lines), "")
        # ---- footer
        n = len(items)
        pos = f"{m.sel + 1}/{n}" if n else "0"
        if m.confirm:
            foot = p.warn(p.i("warn") + " " + m.confirm) + p.dim("  ⏎ again to run · esc cancel")
        else:
            keys = "↑↓ move · tab complete · ⏎ run · ⇧tab back · esc leave" if p.unicode else \
                "up/down move - tab complete - enter run - shift-tab back - esc leave"
            sf = m.safety()
            tag = {"careful": p.warn(" careful"), "changes": p.accent2(" changes things")}.get(sf, "")
            rs = m.resolved() if (not m.items or m.items[m.sel][2] != "say") else ""
            foot = (p.dim("= ") + p.accent(rs) + "  " if rs else "") + p.dim(keys) + tag
        lines.append(" " + foot + " " * max(1, W - 2 - swidth(foot) - len(pos)) + p.dim(pos))
        return lines[:H]

    def _hl(self, v: str, q: str, seld: bool) -> str:
        p = self.p
        base = (lambda s: p.bold(p.fg(p.fgc, s))) if seld else p.accent
        if not q or not p.color:
            return base(v) if p.color else v
        # highlight the matched characters
        out, qi = [], 0
        qq = q.replace(" ", "")
        for ch in v:
            if qi < len(qq) and ch.lower() == qq[qi]:
                out.append(p.bold(p.fg(p.accent2c, ch)))
                qi += 1
            else:
                out.append(base(ch))
        return "".join(out)

    def preview(self, w: int, h: int) -> list[str]:
        p, m = self.p, self.m
        if not m.items:
            node, path = m.node()
            it = node
            val = None
        else:
            v, d, k = m.items[m.sel]
            words, _cur = m.words_cur()
            words = complete._canon(m.cat, words)
            node, path = m.node()
            it, val = None, None
            if k == "say":
                return self._lines_say(v, d, w, h)
            if k == "word" and " → " in (d or ""):
                # the next word of a sentence: preview the whole sentence it leads to, like a sentence item
                sent, canon = d.split(" → ", 1)
                return self._lines_say(term.strip_ansi(sent), "= " + term.strip_ansi(canon), w, h)
            if k == "move":
                it = m.cat.command((path + " " + v).strip())
            elif k == "flag" and node:
                f = complete._flag(node, v) or {}
                return self._lines_flag(node, f, w, h)
            else:
                it = node
                val = (v, d)
        if not it:
            return []
        out = []
        out.append(p.gradient(env.products.command("bro " + it["path"]), bold=True))
        if val:
            out += self._lines_value(node, val, w)
        else:
            if it.get("headline"):
                out += [p.bold(p.fg(p.fgc, term.strip_ansi(x))) for x in p._wrap_spans(p.spans(it["headline"]), w)]
            body = it.get("body") or it.get("summary") or ""
            body = re.split(r"\n\s*\n", body.strip())[0] if body else ""
            if body:
                out += p.wrap(body, w)
            ex = it.get("examples") or []
            kids = m.cat.children(it["path"])
            if kids and len(out) < h - 2:
                out.append("")
                out.append(p.dim("moves: ") + p.accent(" ".join(k["path"].split()[-1] for k in kids[:12])))
            if ex and len(out) < h - 2:
                out.append("")
                for c, d in ex[:3]:
                    from .setting_text import command
                    out.append(p.accent(truncate(env.products.command(command(c)), w)))
                    if d and len(out) < h - 1:
                        out.append("  " + p.dim(truncate(d, w - 2)))
        if len(out) > h:
            out = out[:h - 1] + [p.dim(p.i("more") + " bro what " + it["path"])]
        return out

    def _lines_say(self, sentence, desc, w, h):
        p = self.p
        from . import grammar, ui as _ui
        out = [p.gradient("bro " + sentence, bold=True)]
        canon = desc.rsplit("= ", 1)[-1] if "= " in desc else ""
        summ = desc.split("  = ")[0] if "  = " in desc else ""
        if summ:
            out += p.wrap(summ, w)
        if canon:
            out.append(p.dim("= " + canon))
            words = canon.split()[1:]
            it = None
            for j in range(len(words), 0, -1):
                it = self.m.cat.command(" ".join(words[:j]))
                if it:
                    break
            if it and len(out) < h - 3:
                out.append("")
                if it.get("headline"):
                    out.append(p.bold(p.fg(p.fgc, p.plain(it["headline"]))))
                body = re.split(r"\n\s*\n", (it.get("body") or it.get("summary") or "").strip())[0]
                out += p.wrap(body, w)
        if "<" in sentence and len(out) < h - 1:
            out.append("")
            out.append(p.dim("Tab, then pick the ") + p.accent2(sentence[sentence.index("<"):].split(">")[0] + ">"))
        return out[:h]

    def _lines_flag(self, node, f, w, h):
        p = self.p
        out = [p.gradient("bro " + node["path"] + " " + f.get("name", ""), bold=True)]
        out += p.wrap(f.get("summary", ""), w)
        vs = values.provide(f.get("values"))
        if vs:
            if node["path"] == "welcome" and f.get("arg") == "GUIDE":
                vs = [(env.products.TUTORIAL_GUIDE if v == "lilbro" else v, d) for v, d in vs]
            out.append("")
            out.append(p.dim("values: ") + p.accent(" ".join(v for v, _ in vs[:12])))
        return out[:h]

    def _lines_value(self, node, val, w):
        p = self.p
        v, d = val
        out = [p.accent(p.bold(v))]
        # what/how/where: show the thing itself
        if node and node.get("path") in ("what", "how", "where"):
            kinds = {"how": {"recipe"}, "where": {"place"}}.get(node["path"])
            hits = self.m.cat.search(v, kinds=kinds, limit=1)
            if hits:
                it = hits[0][1]
                if it.get("headline"):
                    out.append(p.bold(p.fg(p.fgc, p.plain(it["headline"]))))
                body = it.get("body") or it.get("summary") or it.get("task") or ""
                body = re.split(r"\n\s*\n", body.strip())[0] if body else ""
                out += p.wrap(body, w)
                if it.get("path") and it["kind"] == "place":
                    out.append(p.accent(env.tilde(env.expand(it["path"]))))
                for c, dd in (it.get("steps") or [])[:4]:
                    out.append(p.accent(truncate(c, w)) + (p.dim("  " + truncate(dd, max(0, w - swidth(c) - 2))) if dd else ""))
                return out
        # a deck: show its border gradient and palette
        if node and node.get("path", "").startswith("deck"):
            dk = _deck_json(v)
            if dk:
                pal = dk.get("palette") or {}
                cols = (dk.get("window") or {}).get("border_colors") or pal.get("rainbow") or []
                if p.color and cols:
                    out.append(p.gradient("█" * min(w, 30), [c[:7] for c in cols]))
                    out.append(" ".join(p.bg(pal[k][:7], "  ") for k in ("bg", "surface", "fg", "accent", "accent2") if isinstance(pal.get(k), str)))
                if dk.get("blurb"):
                    out += p.wrap(dk["blurb"], w)
                return out
        if d:
            out += p.wrap(d, w)
        return out

    # ---- terminal drawing
    def draw(self):
        lines = self.frame()
        buf = [f"\x1b[{self.top};1H"]  # top-left of our region
        for i, l in enumerate(lines):
            buf.append("\r" + l + "\x1b[K" + ("\r\n" if i < len(lines) - 1 else ""))
        buf.append("\x1b[J")
        self.out.write("".join(buf))
        self.out.flush()
        self.drawn = len(lines)


def _deck_json(name: str):
    for base in (env.config_dir() / "decks", env.ROOT / "longboard" / "decks"):
        f = base / name / "deck.json"
        if f.is_file():
            try:
                d = json.loads(f.read_text())
                if d.get("extends") and not (d.get("palette") or {}).get("rainbow"):
                    parent = _deck_json(d["extends"]) if d["extends"] != name else None
                    if parent:
                        merged = dict(parent)
                        for k, v in d.items():
                            merged[k] = {**parent.get(k, {}), **v} if isinstance(v, dict) and isinstance(parent.get(k), dict) else v
                        return merged
                return d
            except (OSError, ValueError):
                return None
    return None


# ------------------------------------------------------------------------------------------- loop
KEYS = {"\x1b[A": "up", "\x1bOA": "up", "\x1b[B": "down", "\x1bOB": "down", "\x1b[Z": "btab",
        "\x1b[5~": "pgup", "\x1b[6~": "pgdn", "\x1b[H": "home", "\x1b[F": "end", "\x1b[C": "right", "\x1b[D": "left",
        "\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "bs", "\x08": "bs", "\x03": "ctrl-c", "\x04": "ctrl-d",
        "\x10": "up", "\x0e": "down", "\x15": "ctrl-u", "\x17": "ctrl-w", "\x00": "ctrl-space"}

# CSI and SS3 keys end at the first final byte. Consume unsupported sequences whole.
ESC_PREFIX = re.compile(r"\x1b[\[O][0-?]*[ -/]*")


class KeyReader:
    def __init__(self, fd):
        self.fd = fd
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.pending = ""
        self.eof = False

    def feed(self, data):
        self.pending += self.decoder.decode(data)

    def fill(self):
        data = os.read(self.fd, 4096)
        self.eof = not data
        self.pending += self.decoder.decode(data, final=self.eof)

    def take(self, n):
        token, self.pending = self.pending[:n], self.pending[n:]
        return token

    def read_key(self):
        while not self.pending:
            if self.eof:
                return "eof"
            self.fill()
        if self.pending[0] == "\x1b":
            while True:
                prefix = ESC_PREFIX.match(self.pending)
                end = prefix.end() if prefix else 1
                if end < len(self.pending):
                    if prefix and "@" <= self.pending[end] <= "~":
                        return KEYS.get(self.take(end + 1), "ignore")
                    break
                if self.eof or not select.select([self.fd], [], [], 0.03)[0]:
                    break
                self.fill()
            return "esc" if self.take(end) == "\x1b" else "ignore"
        if not self.pending[0].isprintable():
            return KEYS.get(self.take(1), "ignore")
        # A paste can contain a whole sentence. Refresh the model once per printable run.
        n = next((i for i, ch in enumerate(self.pending) if not ch.isprintable()), len(self.pending))
        return "text:" + self.take(n)


def cursor_pos(fd, keys) -> tuple[int, int] | None:
    """Ask the terminal where the cursor is (CSI 6n). (row, col), 1-based, or None."""
    os.write(fd, b"\x1b[6n")
    buf = b""
    end = time.monotonic() + 0.25
    while time.monotonic() < end:
        r, _w, _x = select.select([fd], [], [], max(0.0, end - time.monotonic()))
        if not r:
            break
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buf += chunk
        m = re.search(rb"\x1b\[(\d+);(\d+)R", buf)
        if m:
            rest = buf[:m.start()] + buf[m.end():]
            keys.feed(rest)
            return int(m.group(1)), int(m.group(2))
    keys.feed(buf)
    return None


def run_ui(query: str = "", print_only: bool = False) -> tuple[int, str | None]:
    try:
        tty_fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return 2, None
    tout = os.fdopen(os.dup(tty_fd), "w", encoding="utf-8", errors="replace", buffering=1)
    cat = catalog.load()
    p = term.Paint(stream=tout)
    m = Model(cat, query)
    cols, rows = 80, 24
    try:
        sz = os.get_terminal_size(tty_fd)
        cols, rows = sz.columns, sz.lines
    except OSError:
        pass
    H = max(8, min(16, rows - 2))
    view = View(m, tout, p, H)
    old = termios.tcgetattr(tty_fd)
    resized = [False]

    def on_winch(_s, _f):
        resized[0] = True
    prev_winch = signal.signal(signal.SIGWINCH, on_winch)
    result = None
    rc = 1
    orow, ocol = rows, 1
    try:
        tty.setraw(tty_fd, termios.TCSANOW)  # keep typeahead (TCSAFLUSH would drop keys typed while we start)
        keys = KeyReader(tty_fd)
        pos = cursor_pos(tty_fd, keys)
        orow, ocol = pos if pos else (rows, 1)
        # our region: from the cursor's line when it's empty (bro typed at a prompt that already ended), else
        # from the line below it (a shell key binding: the prompt line stays as the shell drew it)
        start = orow if (ocol == 1 and not print_only) else orow + 1
        scroll = max(0, start + H - 1 - rows)
        if scroll:
            tout.write(f"\x1b[{rows};1H" + "\n" * scroll)
        view.top = start - scroll
        orow -= scroll
        tout.write("\x1b[?25l")
        tout.flush()
        view.draw()
        while True:
            if not keys.pending and not keys.eof:
                try:
                    r, _w, _x = select.select([tty_fd], [], [], None)
                except InterruptedError:
                    r = []
                if resized[0]:
                    resized[0] = False
                    view.draw()
                    continue
                if not r:
                    continue
            k = keys.read_key()
            if k in ("esc", "ctrl-c", "eof") or (k == "ctrl-d" and not m.text):
                rc = 130 if k == "ctrl-c" else 1
                break
            if k == "ctrl-space" and print_only:
                rc = 1
                break
            if k == "up":
                m.sel = (m.sel - 1) % max(1, len(m.items))
                m.moved = True
                m.confirm = None
            elif k == "down":
                m.sel = (m.sel + 1) % max(1, len(m.items))
                m.moved = True
                m.confirm = None
            elif k == "pgup":
                m.sel = max(0, m.sel - (H - 4))
                m.moved = True
            elif k == "pgdn":
                m.sel = min(max(0, len(m.items) - 1), m.sel + (H - 4))
                m.moved = True
            elif k == "home":
                m.sel = 0
            elif k == "end":
                m.sel = max(0, len(m.items) - 1)
            elif k == "tab":
                m.accept()
            elif k == "btab":
                m.back()
            elif k == "bs":
                if m.text.endswith(" ") or not m.text:
                    m.back()
                else:
                    m.set_text(m.text[:-1])
            elif k == "ctrl-u":
                m.set_text("")
            elif k == "ctrl-w":
                m.back()
            elif k.startswith("text:"):
                t = k[5:]
                if t == " " and (not m.text or m.text.endswith(" ")):
                    pass
                else:
                    m.set_text(m.text + t)
            elif k == "enter":
                words, cur = m.words_cur()
                ok, _why = m.runnable()
                take_selection = m.items and (cur or m.moved or not ok)
                if take_selection:
                    m.accept()
                    ok, _why = m.runnable()
                    # sentence words offered after a move are suggestions, not required: they don't block Enter
                    required = [i for i in m.items if i[2] not in ("word", "say")]
                    if not ok or required:
                        # descended: show what comes next unless it can run right away and nothing more is offered
                        if ok and not m.cat.children(m.node()[1]) and not m.items:
                            pass
                        else:
                            view.draw()
                            continue
                if ok:
                    if m.safety() == "careful" and not print_only and m.confirm is None:
                        node, _p = m.node()
                        m.confirm = f"{m.command()} — {node.get('summary', '')}" if node else m.command()
                        view.draw()
                        continue
                    result = m.command()
                    rc = 0
                    break
            view.draw()
    finally:
        tout.write(f"\x1b[{view.top};1H\x1b[J\x1b[?25h")
        if print_only:  # back where the shell left its cursor
            tout.write(f"\x1b[{max(1, orow)};{ocol}H")
        tout.flush()
        termios.tcsetattr(tty_fd, termios.TCSADRAIN, old)
        signal.signal(signal.SIGWINCH, prev_winch)
        if result and not print_only:
            tout.write(" " + p.gradient("bro", bold=True) + " " + p.accent(p.i("search")) + " " + result[4:] + "\n")
            tout.flush()
        tout.close()
        os.close(tty_fd)
    return rc, result


def run_fzf(query: str, print_only: bool) -> tuple[int, str | None]:
    import shutil
    import subprocess
    if not shutil.which("fzf"):
        return 2, None
    cat = catalog.load()
    rows = []
    for it in cat.live_commands():
        rows.append(f"{it['path']}\t{' '.join(it.get('summary', '').replace('`', '').split())}")
    lib = env.LINGO / "lib"
    prev = (f"python3 -I -S -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from lingo.main import run; "
            f"sys.exit(run(\"what\", [\"bro\"] + sys.argv[1].split()))' {lib} {{1}}")
    r = subprocess.run(["fzf", "--ansi", "--delimiter", "\t", "--with-nth", "1,2", "--prompt", "bro ❯ ", "--query", query,
                        "--height", "60%", "--layout", "reverse", "--border", "rounded", "--preview", prev,
                        "--preview-window", "right,55%,wrap"],
                       input="\n".join(rows), text=True, capture_output=True,
                       env=dict(os.environ, FORCE_COLOR="3", LINGO_WIDTH="70"))
    if r.returncode != 0 or not r.stdout.strip():
        return 1, None
    return 0, "bro " + r.stdout.split("\t", 1)[0].strip()


def dispatcher_routes_sentences() -> bool:
    try:
        return "bro-say" in (env.ROOT / "bin" / "bro").read_text()
    except OSError:
        return False


def cli_palette(argv) -> int:
    query, print_only, ui = "", False, "auto"
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            from .what import _help
            return _help(catalog.load(), "palette", term.Paint())
        if a == "--print":
            print_only = True
        elif a == "--query" and i + 1 < len(argv):
            query = argv[i + 1]
            i += 1
        elif a.startswith("--query="):
            query = a.split("=", 1)[1]
        elif a == "--ui" and i + 1 < len(argv):
            ui = argv[i + 1]
            i += 1
        i += 1
    query = re.sub(r"^\s*bro(\s+|$)", "", query)
    if ui == "fzf":
        rc, cmd = run_fzf(query, print_only)
    else:
        rc, cmd = run_ui(query, print_only)
        if rc == 2:
            print("bro palette: needs a terminal (no /dev/tty)", file=sys.stderr)
            return 2
    if not cmd:
        return rc
    save_history(cmd[4:])
    words = cmd.split()[1:]
    sentence = bool(words) and not catalog.command_exists(words[0]) and words[0] not in catalog.DISPATCHER_ALIASES
    if print_only:
        # a sentence needs a dispatcher that routes unknown words to bro-say (core patch); else spell it out
        print(cmd if not sentence or dispatcher_routes_sentences() else "bro say " + cmd[4:])
        return 0
    bro = str(env.ROOT / "bin" / "bro")
    if sentence:  # the palette already asked for anything risky
        bro_say = str(env.LINGO / "bin" / "bro-say")
        os.execv(bro_say, [bro_say, "--yes"] + words) if os.environ.get("HYPRBRO_PALETTE_WINDOW") != "1" else None
        bro, words = bro_say, ["--yes"] + words
    sys.stdout.flush()
    if os.environ.get("HYPRBRO_PALETTE_WINDOW") == "1":
        # the floating palette window (bro term --palette) closes when we exit: let the output be read first
        import subprocess
        rc = subprocess.call([bro] + words)
        p = term.Paint()
        sys.stdout.write("\n  " + p.dim("⏎ close") + " ")
        sys.stdout.flush()
        try:
            fd = os.open("/dev/tty", os.O_RDONLY)
            old = termios.tcgetattr(fd)
            tty.setraw(fd, termios.TCSANOW)
            os.read(fd, 1)
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            os.close(fd)
        except OSError:
            pass
        return rc
    os.execv(bro, [bro] + words)
