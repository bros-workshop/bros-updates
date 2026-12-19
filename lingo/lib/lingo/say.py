"""bro say — sentences. `bro ride the hellfire deck`, `bro why is my fan loud`, `bro i'm good now`.

Resolution is grammar.resolve (deterministic). Then:
  - ambiguous (two different commands tie) -> list them, run nothing
  - risk: the phrase's own, else the canonical command's catalog safety (read | changes | careful)
  - careful commands ask first. Guessed commands that change state offer the correction through rescue.
    The user may authorize either with --yes / BRO_YES=1.
  - run it; afterwards the canonical command is shown dimmed: "= bro deck ride hellfire"
`bro say` alone (or `bro what can i say`) is the phrasebook.
"""
import os
import re
import subprocess
import sys

from . import catalog, env, grammar, term, ui

THEMES = [("what's going on", "status"), ("the look", "look"), ("window effects", "fx"), ("power", "power"),
          ("safety", "safety"), ("screens", "screens"), ("the machine", "machine"), ("apps", "apps"),
          ("help", "help"), ("system", "system")]


def risk_of(cat, m) -> str:
    if m.phrase.risk:
        return m.phrase.risk
    words = list(m.argv)
    if item := cat.command(" ".join(words)):
        return item.get("safety", "changes")
    best = None
    path = ""
    for w in words:
        nxt = (path + " " + w).strip()
        it = cat.command(nxt) or _alias_cmd(cat, nxt)
        if not it:
            break
        path = nxt
        best = it
    return (best or {}).get("safety", "changes")


def _alias_cmd(cat, path):
    w = path.split()
    for it in cat.top_commands(include_hidden=True):
        if w and w[0] in it.get("aliases", []):
            return cat.command(" ".join([it["path"]] + w[1:]))
    return None


def run_argv(argv: list[str]) -> int:
    """Run `bro ARGV…`: lingo's own moves in-process, everything else through the dispatcher."""
    from . import main
    cat = catalog.load()
    if item := cat.builtin_paths.get(" ".join(argv)):
        return main.run_builtin(item["handler"], [], cat)
    if argv and argv[0] in main.MOVES:
        return main.run(argv[0], argv[1:]) or 0
    bro = str(env.ROOT / "bin" / "bro")
    try:
        return subprocess.call([bro] + argv)
    except KeyboardInterrupt:
        return 130


def show_canonical(p, canon: str, before: bool = False):
    s = p.dim(f"  = {canon}")
    stream = sys.stdout if sys.stdout.isatty() else sys.stderr
    try:
        stream.write(("" if before else "") + s + "\n")
        stream.flush()
    except BrokenPipeError:
        pass


def say(words: list[str], yes: bool = False, dry: bool = False) -> int:
    try:
        cat = catalog.load()
        native = env.products.pet_args(words)
        if native != words and len(native) > 1 and (native[1] in ("-h", "--help") or cat.command(f"{native[0]} {native[1]}")):
            if dry:
                import shlex
                print(shlex.join(["bro", *native]))
                return 0
            return run_argv(native)
        if len(words) == 1:
            item = cat.builtin_paths.get(words[0])
            if item and item["safety"] == "read":
                if dry:
                    print("bro " + item["path"])
                    return 0
                from .main import run_builtin
                return run_builtin(item["handler"], [], cat)
        matches, status = grammar.resolve(words, cat)
    except Exception as exc:
        from . import misses, rescue
        misses.internal_error('sentence lookup', exc)
        return rescue.offer(words, sentence=True, dry=dry)
    text = " ".join(words)
    if status == "none":
        from . import rescue
        return rescue.offer(words, sentence=True, dry=dry)
    top = matches[0]
    if status == "ambiguous":
        p = term.Paint()
        rivals = [m for m in matches if abs(m.score - top.score) < 1e-9]
        print(p.markup(f"  “{text}” could mean more than one thing, so I'm not running anything:"))
        for m in rivals[:4]:
            print("    " + p.accent(m.canonical) + p.dim("  " + (m.phrase.summary or "")))
        return 64
    canon = top.canonical
    if dry:
        print(canon)
        return 0
    risk = risk_of(cat, top)
    if top.guessed and risk != "read" and not yes:
        from . import rescue, sentence_repair
        desc = sentence_repair.description(cat, top.phrase, top.argv)
        return rescue.offer(words, sentence=True, preferred=(top.argv, desc))
    p = term.Paint()
    if risk == "careful" and not yes:
        # Verify a typed request before asking to approve it, even on the
        # first invocation of the session when completion has no hint yet.
        if top.argv == ["peace", "windows"]:
            rc = run_argv(["peace", "--check-windows"])
            if rc:
                return rc
        from .stats import ask
        why = top.phrase.summary or ""
        q = f"  {p.accent(canon)}" + (p.dim(f" — {why}") if why else "") + "\n  Run it?"
        if not ask(p, q):
            print("  not run. " + p.dim("(the move itself: ") + p.accent(canon) + p.dim(")"))
            return 1
    rc = run_argv(top.argv)
    if rc == 0 or "url" not in top.slots:
        show_canonical(p, env.products.command(canon))
    return rc


def phrasebook(p, theme: str | None = None) -> list[str]:
    cat = catalog.load()
    W = min(p.width, 100)
    out = ["", "  " + p.gradient("the phrasebook", bold=True) + p.dim("  — say it like you'd say it to a friend; "
                                                                   "filler words like “the”, “my”, “please” are fine")]
    by = {}
    for ph in grammar.offered_phrases(cat):
        by.setdefault(ph.theme, []).append(ph)
    order = [t for t, _i in THEMES] + sorted(set(by) - {t for t, _i in THEMES})
    for th in order:
        if th not in by or (theme and not th.startswith(theme) and theme not in th):
            continue
        icon = dict(THEMES).get(th, "concept")
        out.append("")
        out.append(ui.header(p, th, {"status": "search", "look": "deck", "fx": "deck", "power": "power",
                                     "safety": "bail", "screens": "screens", "machine": "rig", "apps": "command",
                                     "help": "concept", "system": "system"}.get(icon, "concept"), W))
        rows = []
        for ph in by[th]:
            say_ = ph.patterns[0]
            left = "bro " + grammar.surface(say_)
            rows.append((left, _style_run(p, ph.run)))
        lw = min(48, max(term.swidth(l) for l, _r in rows) + 2)
        for l, r in rows:
            if term.swidth(l) + 2 > lw:
                out.append("   " + _style_sentence(p, l))
                out.append(" " * (3 + lw) + r)
            else:
                out.append("   " + _style_sentence(p, l) + " " * (lw - term.swidth(l)) + r)
    out += ["", "   " + p.dim("<deck> <level> <app> … are slots: ") + p.accent("bro ride the hyperborea deck") +
            p.dim(" · TAB completes sentences too"), ""]
    return out


def _style_run(p, run: str) -> str:
    """`= bro deck set drip.per_app.<app>.close none`: the command dim, its slots in the same color as the left side's."""
    from .setting_text import command
    run = env.products.command(command("bro " + run))[4:]
    out = [p.dim("= bro ")]
    for part in re.split(r"(\{\w+\})", run):
        if part.startswith("{") and part.endswith("}"):
            out.append(p.accent2("<" + grammar.slot_label(part[1:-1]) + ">"))
        elif part:
            out.append(p.dim(part))
    return "".join(out)


def _style_sentence(p, s: str) -> str:
    parts = []
    for w in s.split(" "):
        if w.startswith("<") and w.endswith(">"):
            parts.append(p.accent2(w))
        elif w == "bro":
            parts.append(p.gradient("bro", bold=True))
        else:
            parts.append(p.fg(p.fgc, w) if p.color else w)
    return " ".join(parts)


def cli_say(argv) -> int:
    if argv[:1] in (["-h"], ["--help"]):
        from .what import _help
        return _help(catalog.load(), "say", term.Paint())
    # A message can contain punctuation, long sentences and literal CLI flags.
    # Do not normalize the payload or interpret any part of it as a second command.
    if len(argv) > 2 and argv[0].lower() == "tell" and argv[1].lower() != "me" and "--dry-run" not in argv:
        return run_argv(["bigbro", "t3", "tell", " ".join(argv[1:])])
    yes = "--yes" in argv or os.environ.get("BRO_YES") == "1"
    dry = "--dry-run" in argv
    theme = None
    if "--theme" in argv:
        i = argv.index("--theme")
        theme = argv[i + 1] if i + 1 < len(argv) else None
    words = [a for a in argv if a not in ("--yes", "--dry-run", "--theme") and a != theme]
    if not words:
        term.out(phrasebook(term.Paint(), theme))
        return 0
    return say(words, yes=yes, dry=dry)


def try_sentence(move: str, argv: list[str], *, allow_bare_slot: bool = False) -> int | None:
    """For lingo's own moves (what/why/how/where/…): if `move argv…` is a known sentence, run it and return
    its exit code; otherwise None (the move handles its arguments itself)."""
    if not argv or any(a.startswith("-") for a in argv):
        return None
    cat = catalog.load()
    matches, status = grammar.resolve([move] + argv, cat, fuzzy=False)
    if status != "ok" or not matches:
        return None
    m = matches[0]
    if m.argv[:1] == [move] and m.argv[1:] == argv:
        return None  # resolves to itself
    if not allow_bare_slot and not any(lit for k, lit, o in m.pattern.toks
                                      if k == "lit" and not o and lit[0].split()[0] != move):
        # a pattern that is only "<move> {slot}" is the move's own syntax, not a sentence
        return None
    return say([move] + argv)
