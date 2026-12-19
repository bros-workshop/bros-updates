"""The same tutorial as text, for a terminal with no desktop (a TTY, SSH), while bailed, or by choice (--text)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap

from . import chapters, env

ROLE_COLOR = {"command": "accent", "admin": "bad", "option": "warn", "pipe": "accent2", "and": "accent2", "or": "accent2",
              "then": "accent2", "background": "accent2", "redirect": "accent2", "heredoc": "accent2", "file": "good",
              "path": "good", "variable": "accent2", "subst": "accent2", "quote": "fg", "wildcard": "warn",
              "word": "fg", "value": "fg"}
BADGE = {"reads": ("good", "reads only"), "changes": ("warn", "changes things: shown, not run"),
         "password": ("bad", "needs your password: shown, not run"), "shown": ("warn", "shown, not run")}


class Paint:
    def __init__(self, on: bool):
        self.on = on
        self.pal = env.palette()

    def _rgb(self, hexc: str) -> str:
        h = hexc.lstrip("#")
        return f"{int(h[0:2], 16)};{int(h[2:4], 16)};{int(h[4:6], 16)}"

    def c(self, role: str, s: str, bold: bool = False) -> str:
        if not self.on:
            return s
        col = self.pal.get(role) or self.pal["fg"]
        return f"\033[{'1;' if bold else ''}38;2;{self._rgb(col)}m{s}\033[0m"

    def dim(self, s: str) -> str:
        return f"\033[2m{s}\033[0m" if self.on else s


def render(cids: list[str], width: int | None = None, color: bool | None = None) -> str:
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR") if color is None else color
    p = Paint(bool(color))
    W = min(width or shutil.get_terminal_size((96, 30)).columns, 96)
    out = []

    def wrap(s: str, indent: str = "   ") -> list[str]:
        return textwrap.wrap(s, W - len(indent), initial_indent=indent, subsequent_indent=indent) or [indent]
    for cid in cids:
        ch = chapters.build(cid)
        meta = ch["chapter"]
        out += ["", p.c("accent", meta.get("kicker", "").upper(), True), p.c("fg", meta["title"], True),
                p.dim("─" * min(W, 60))]
        section = ""
        for b in ch["beats"]:
            if b["kind"] == "quiet":
                continue
            if b.get("section") and b["section"] != section:
                section = b["section"]
                out += ["", p.c("accent2", "▌ " + section, True)]
            title = b.get("title") or ""
            if cid == env.TOUR:
                title, b = in_words(b)
            out.append("")
            if b.get("map") and b["kind"] in ("map", "live", "turn") and b["map"] not in ("*",):
                out.append(p.dim(f"   [{b['map']}]"))
            if title:
                out.append("   " + p.c("fg", title, True))
            line = b.get("run") or b.get("show") or (b.get("paste") or "")
            if line:
                for i, l in enumerate(line.split("\n")):
                    prompt = "   $ " if i == 0 else "     "
                    if i == 0 and b.get("anatomy"):
                        l = " ".join(p.c(ROLE_COLOR.get(t["role"], "fg"), t["t"]) for t in b["anatomy"])
                    out.append(p.dim(prompt) + l)
                if b.get("badge") in BADGE:
                    col, word = BADGE[b["badge"]]
                    out.append("     " + p.c(col, "● " + word))
                for t in (b.get("anatomy") or []):
                    if t["role"] in ("word", "value") and t["label"] in ("what to work on", "a number"):
                        continue
                    tok = t["t"] if len(t["t"]) >= 15 else t["t"].ljust(15)
                    out.append("     " + p.c(ROLE_COLOR.get(t["role"], "fg"), tok) + " " + p.dim(t["label"]))
            elif b.get("code"):
                out.append("   " + p.c("good", b["code"]))
            body = b.get("done") if b["kind"] == "turn" else b.get("body")
            if b["kind"] == "turn":
                body = (b.get("body", "") + " " + (b.get("done") or "")).strip()
            out += wrap(body or "")
            if b["kind"] == "end" and meta.get("next"):
                nxt = chapters.load_raw(meta["next"])["chapter"]
                out.append("   " + p.dim("Next: ") + p.c("accent", nxt["say"], True))
            if b.get("bro"):
                out.append("   " + p.dim("the bro way: ") + p.c("accent", b["bro"]))
    out.append("")
    return "\n".join(out)


def in_words(b: dict) -> tuple[str, dict]:
    """The house tour on paper: no practice panels, so it says what the real ones do."""
    title = (b.get("title") or "").removeprefix("Your turn: ")
    if b.get("press") and title == "press Enter":       # no shortcut of yours opens it: name the place
        title = b["section"]
    title = title[:1].upper() + title[1:]
    return title, {**b, "body": b.get("text", b.get("body", "")), "done": b.get("done_text", b.get("done", ""))}


def show(cids: list[str]) -> int:
    s = render(cids)
    if sys.stdout.isatty() and shutil.which("less") and s.count("\n") > shutil.get_terminal_size((80, 24)).lines:
        try:
            subprocess.run(["less", "-R", "-F", "-X"], input=s.encode(), check=False)
            return 0
        except OSError:
            pass
    sys.stdout.write(s)
    return 0
