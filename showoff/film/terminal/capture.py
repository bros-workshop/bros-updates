#!/usr/bin/env python3
"""Real `bro` terminal content for the film: typed lines highlighted by the real highlighter, real output parsed
into colored spans, per deck. Run it ONLY through the film wrapper (it refuses otherwise):

  FILM_NO_LOCK=1 showoff/film/run.sh WORKDIR python3 -I showoff/film/terminal/capture.py [--cols 72] [--out PATH]

For every deck and sentence in sentences.json it:
  1. asks `lingo/bin/bro-say --dry-run` where the sentence routes (nothing runs) and checks that the real
     highlighter (lingo.highlight.Recognizer, the same check the kitty gradient and zsh use) accepts the line;
  2. for a typed-only sentence, stops there: never executed, no output;
  3. otherwise refuses anything whose route is not on ALLOW (pure-output moves) or whose dispatch (what
     bin/bro would exec for those words) is not on ALLOW_EXE, then runs the move under a pty (the way a terminal
     shows it) with a stub PATH, the deck's resolved deck file and the HyprBro terminal's environment, twice,
     and refuses output that differs between the two runs;
  4. writes content.json: {deck: [{say, typed_spans, typed_only, route, output_spans, clipped, ...}]}.
"""
import argparse
import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or HERE.parents[2])
LINGO_LIB = ROOT / "lingo" / "lib"

# Pure-output moves: they only read the catalog (or an offline word list) and print. Everything else, including
# moves the catalog calls safety = "read" that open windows or read the live machine (arcade --greet, show off,
# customize, studio, peace, why/sup/oops/rig/heat/battery, about/version), is never executed here.
ALLOW = [
    ("what",),               # concept, key and move cards, the overview, --list moves
    ("how",),                # task recipes
    ("where",),              # where a file lives
    ("keys",),               # the keybind sheet (live binds only with a Hyprland instance; there is none)
    ("say",),                # the phrasebook
    ("list",),               # setting areas
    ("dictionary", "define"),  # offline word list (hypr/scripts/word_lookup.py, local sqlite only)
    ("zalgo",),              # text decoration, seeded: same text, same marks
]
# Executables bin/bro may hand those words to (the dispatch is predicted below and must land on one of these).
ALLOW_EXE = {"lingo/bin/bro-say", "lingo/bin/bro-what", "lingo/bin/bro-how", "lingo/bin/bro-where",
             "lingo/bin/bro-keys", "lingo/bin/bro-list", "dictionary/bin/bro-dictionary", "longboard/bin/bro-zalgo"}
# Never, whatever the catalog says (the brief's hard list), checked on every word of a route.
NEVER = {"bail", "unbail", "peace", "boot", "update", "install", "lock", "sleep", "suspend", "reboot", "poweroff",
         "shutdown", "show", "arcade", "customize", "studio", "welcome", "kill", "undo", "reset", "set", "try"}
STUBS = ["hyprctl", "systemctl", "loginctl", "reboot", "poweroff", "shutdown", "notify-send", "plymouth",
         "plymouth-set-default-theme", "limine-snapper-sync", "snapper", "mkinitcpio", "bootctl", "pacman",
         "grim", "wf-recorder", "qs", "noctalia", "Hyprland", "kitty", "mpv", "paplay", "pw-play", "xdg-open"]
STUBS_FAIL = ["sudo", "pkexec"]
MAX_LINES = 16


def die(msg):
    print(f"capture: {msg}", file=sys.stderr)
    sys.exit(2)


def sandbox_check():
    work = os.environ.get("FILM_WORK")
    if not work or os.environ.get("HYPRBRO_NO_LIVE") != "1":
        die("run me through showoff/film/run.sh WORKDIR ... (FILM_WORK / HYPRBRO_NO_LIVE missing)")
    for v in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "SWAYSOCK"):
        if os.environ.get(v):
            die(f"{v} is set: refusing to run anywhere near a live session")
    if not os.environ.get("HOME", "").startswith(work):
        die("HOME is not the wrapper's throwaway home")
    return Path(work)


def make_stubs(work: Path) -> Path:
    d = work / "stubs"
    d.mkdir(parents=True, exist_ok=True)
    for name in STUBS + STUBS_FAIL:
        f = d / name
        f.write_text(f'#!/bin/sh\necho "{name} $*" >> "${{STUB_LOG:-/dev/null}}"\nexit {1 if name in STUBS_FAIL else 0}\n')
        f.chmod(0o755)
    return d


def dictionary_data(work: Path):
    """What dictionary/hooks/install leaves in the data dir, for the throwaway home only: entries.sqlite, unpacked
    from the repo's .zst and checked against SHA256SUMS (the hook itself is not run). Origins are not needed."""
    import hashlib
    src = ROOT / "dictionary" / "data"
    dest = Path(os.environ["XDG_DATA_HOME"]) / "hyprbro" / "dictionary"
    want = dict(reversed(line.split()) for line in (src / "SHA256SUMS").read_text().splitlines() if line.strip())
    f = dest / "entries.sqlite"
    if f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest() == want["entries.sqlite"]:
        return
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["zstd", "-dqf", str(src / "entries.sqlite.zst"), "-o", str(f)], check=True)
    if hashlib.sha256(f.read_bytes()).hexdigest() != want["entries.sqlite"]:
        f.unlink()
        die("entries.sqlite does not match SHA256SUMS")


def resolved_deck(name: str, work: Path, raw: bool) -> Path:
    out = work / ("decks-raw" if raw else "decks") / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if raw:
        out.write_text((ROOT / "longboard" / "decks" / name / "deck.json").read_text())
        return out
    sys.path.insert(0, str(ROOT / "longboard" / "lib"))
    from longboard import deck
    out.write_text(json.dumps(deck.resolve(name, use_overrides=False), indent=1, sort_keys=True))
    return out


# ------------------------------------------------------------------------------------------- routing
def dry_run(words, env) -> tuple[int, str, str]:
    r = subprocess.run([str(ROOT / "lingo/bin/bro-say"), "--dry-run", *words], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, env=env, timeout=60)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def find_exe(sub: str):
    """bin/bro's find_sub: core/libexec first, then exactly one component bin/ (several: refuse)."""
    core = ROOT / "core" / "libexec" / f"bro-{sub}"
    if os.access(core, os.X_OK):
        return core
    hits = sorted(p for p in ROOT.glob(f"*/bin/bro-{sub}") if os.access(p, os.X_OK))
    if len(hits) > 1:
        die(f"bro-{sub} exists in several components: {hits}; dispatch order not modeled")
    return hits[0] if hits else None


def dispatch(words):
    """What bin/bro would exec for `bro WORDS…` (the subset of its rules a sentence can hit), as (exe, argv)."""
    say = ROOT / "lingo" / "bin" / "bro-say"
    sub, rest = words[0], words[1:]
    if len(rest) == 1 and rest[0] in ("options", "settings"):
        return say, words
    if sub in ("bail", "unbail", "version", "help", "-h", "--help", "-V", "--version") or "/" in sub:
        return None, words
    exe = find_exe("longboard" if sub == "deck" else sub)
    if exe:
        if sub in ("set", "get", "list", "try", "reset"):
            return exe, rest
        pairs = set((ROOT / "lingo/catalog/routes").read_text().splitlines())
        if rest and f"pair {sub} {rest[0].lower()}" in pairs:
            return say, words
        return exe, rest
    builtins = (ROOT / "lingo/catalog/rescue-builtins.bash").read_text()
    if f'"${{1-}}" == {sub} ' in builtins or f'"${{1-}}" == {sub} &&' in builtins or f'"${{1-}}" == {sub} ]]' in builtins:
        return None, words
    return say, words


def allowed(route: str) -> bool:
    w = route.split()
    if w[:1] != ["bro"]:
        return False
    w = w[1:]
    if not w or w[0] in NEVER:
        return False
    return any(tuple(w[:len(a)]) == a for a in ALLOW)


# ------------------------------------------------------------------------------------------- typed line
def typed_spans(text: str):
    """The kitty PromptGradient's paint (lingo/term/kitty_marker.py, what fish in the HyprBro terminal uses):
    a line the Recognizer accepts gets highlight.sample(ramp, len(line)), one color per character, not bold.
    The ramp is the one PromptGradient.refresh() falls back to (no command-rainbow state file in the sandbox):
    highlight.command_ramp(term.load_palette()), i.e. the riding deck's palette."""
    from lingo import highlight, term
    rec = highlight.Recognizer()
    if not rec.valid(text):
        return None
    ramp = highlight.command_ramp(term.load_palette())
    cols = highlight.sample(tuple(ramp), len(text))
    spans = []
    for ch, c in zip(text, cols):
        c = c.lower()
        if spans and spans[-1]["fg"] == c:
            spans[-1]["text"] += ch
        else:
            spans.append({"text": ch, "fg": c})
    return spans


# ------------------------------------------------------------------------------------------- running
def run_pty(exe: Path, argv, env, cols: int, timeout=60) -> str:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, cols, 0, 0))
    attrs = termios.tcgetattr(slave)
    attrs[1] &= ~termios.ONLCR  # keep \n as \n
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    p = subprocess.Popen([str(exe), *argv], stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, env=env,
                         start_new_session=True, close_fds=True)
    os.close(slave)
    chunks = []
    while True:
        r, _, _ = select.select([master], [], [], timeout)
        if not r:
            p.kill()
            die(f"timed out: {exe} {argv}")
        try:
            b = os.read(master, 65536)
        except OSError:
            break
        if not b:
            break
        chunks.append(b)
    p.wait(timeout=10)
    os.close(master)
    return b"".join(chunks).decode("utf-8", "replace"), p.returncode


SGR = re.compile(r"\x1b\[([0-9;:]*)m")
OTHER = re.compile(r"\x1b\[[0-9;:?]*[A-Za-ln-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b_[^\x1b]*\x1b\\|\r")


def parse_sgr(params, st, default_fg):
    nums = [int(x or 0) for x in params.replace(":", ";").split(";")] if params else [0]
    i = 0
    while i < len(nums):
        n = nums[i]
        if n == 0:
            st.update(fg=default_fg, bg=None, bold=False, dim=False)
        elif n == 1:
            st["bold"] = True
        elif n == 2:
            st["dim"] = True
        elif n == 22:
            st["bold"] = st["dim"] = False
        elif n == 39:
            st["fg"] = default_fg
        elif n == 49:
            st["bg"] = None
        elif n in (38, 48) and i + 1 < len(nums):
            key = "fg" if n == 38 else "bg"
            if nums[i + 1] == 2 and i + 4 < len(nums):
                st[key] = "#%02x%02x%02x" % tuple(nums[i + 2:i + 5])
                i += 4
            elif nums[i + 1] == 5 and i + 2 < len(nums):
                st[key] = f"idx{nums[i + 2]}"  # never expected with LINGO_COLOR=truecolor; kept visible if it happens
                i += 2
        i += 1


def ansi_to_spans(text: str, default_fg: str):
    lines = []
    st = {"fg": default_fg, "bg": None, "bold": False, "dim": False}
    for raw in text.split("\n"):
        raw = OTHER.sub("", raw)
        spans, pos = [], 0
        for m in list(SGR.finditer(raw)) + [None]:
            seg = raw[pos:m.start()] if m else raw[pos:]
            if seg:
                span = {"text": seg, "fg": st["fg"], "bold": st["bold"], "dim": st["dim"]}
                if st["bg"]:
                    span["bg"] = st["bg"]
                prev = spans[-1] if spans else None
                if prev and all(prev.get(k) == span.get(k) for k in ("fg", "bg", "bold", "dim")):
                    prev["text"] += seg
                else:
                    spans.append(span)
            if m:
                parse_sgr(m.group(1), st, default_fg)
                pos = m.end()
        lines.append(spans)
    while lines and not "".join(s["text"] for s in lines[-1]).strip():
        lines.pop()
    while lines and not "".join(s["text"] for s in lines[0]).strip():
        lines.pop(0)
    return lines


# ------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cols", type=int, default=72)
    ap.add_argument("--sentences", default=str(HERE / "sentences.json"))
    ap.add_argument("--out", default=str(HERE / "content.json"))
    ap.add_argument("--raw-decks", action="store_true", help="use longboard/decks/<deck>/deck.json as is (comparison)")
    ap.add_argument("--ansi-dir", help="also write each raw output here (WORKDIR only)")
    ap.add_argument("--decks", help="comma list: only these decks")
    a = ap.parse_args()
    work = sandbox_check()
    stubs = make_stubs(work)
    stub_log = work / "stub.log"
    dictionary_data(work)
    sys.path.insert(0, str(LINGO_LIB))
    spec = json.loads(Path(a.sentences).read_text())
    decks = [d for d in spec if not d.startswith("_")]
    if a.decks:
        decks = [d for d in decks if d in a.decks.split(",")]
    base = dict(os.environ)
    base.pop("HYPRBRO_LIB", None)  # run.sh points it at the real ~/.local/lib; bin/bro refuses a split home (exit 78)
    base.update(PATH=f"{stubs}:/usr/bin:/bin", STUB_LOG=str(stub_log), TERM="xterm-kitty", COLORTERM="truecolor",
                FORCE_COLOR="3", LINGO_COLOR="truecolor", LINGO_WIDTH=str(a.cols), COLUMNS=str(a.cols),
                HYPRBRO_TERM="1", LINGO_NO_ANIM="1", HYPRBRO_NO_STATE_WRITE="1")
    result, problems = {}, []
    for deck in decks:
        dfile = resolved_deck(deck, work, a.raw_decks)
        env = dict(base, HYPRBRO_DECK=str(dfile))
        os.environ["HYPRBRO_DECK"] = str(dfile)  # typed_spans reads the palette in-process
        from lingo import term
        pal = term.load_palette()
        rows = []
        for entry in spec[deck]:
            say_ = entry["say"]
            words = say_.split()
            if words[0] != "bro":
                die(f"{deck}: {say_!r} does not start with bro")
            rc, route, err = dry_run(words[1:], env)
            if rc != 0 or not route.startswith("bro "):
                problems.append(f"{deck}: {say_!r} does not route (rc {rc}): {err[:200]}")
                continue
            spans = typed_spans(say_)
            if spans is None:
                problems.append(f"{deck}: {say_!r} routes to {route} but the highlighter does not color it")
                continue
            row = {"say": say_, "typed_spans": spans, "typed_only": bool(entry.get("typed_only")), "route": route,
                   "output_spans": [], "clipped": False}
            if entry.get("why"):
                row["why"] = entry["why"]
            if not row["typed_only"]:
                exe, argv = dispatch(words[1:])
                rel = str(exe.relative_to(ROOT)) if exe else None
                if not allowed(route) or rel not in ALLOW_EXE:
                    problems.append(f"{deck}: {say_!r} -> {route} via {rel}: not on the allowlist, NOT run "
                                    "(mark it typed_only or pick another)")
                    continue
                before = stub_log.read_text() if stub_log.exists() else ""
                cols = int(entry.get("cols", a.cols))   # a card that shares the screen is captured at that width
                wide = dict(env, LINGO_WIDTH=str(cols), COLUMNS=str(cols))
                out1, rc1 = run_pty(exe, argv, wide, cols)
                out2, rc2 = run_pty(exe, argv, wide, cols)
                after = stub_log.read_text() if stub_log.exists() else ""
                if after != before:
                    problems.append(f"{deck}: {say_!r} called a stubbed tool: {after[len(before):].strip()[:200]}")
                if out1 != out2:
                    problems.append(f"{deck}: {say_!r} output differs between two runs: not deterministic, dropped")
                    continue
                if rc1 != 0:
                    problems.append(f"{deck}: {say_!r} exited {rc1}")
                if a.ansi_dir:
                    d = Path(a.ansi_dir) / deck
                    d.mkdir(parents=True, exist_ok=True)
                    (d / (re.sub(r"[^a-z0-9]+", "-", say_.lower()).strip("-") + ".ans")).write_text(out1)
                lines = ansi_to_spans(out1, pal["fg"])
                limit = int(entry.get("max_lines", MAX_LINES))
                row["lines_total"] = len(lines)
                if len(lines) > limit:
                    lines = lines[:limit]
                    row["clipped"] = True
                row["output_spans"] = lines
                row["exit"] = rc1
                row["ran"] = rel + (" " + " ".join(argv) if argv else "")
            rows.append(row)
        result[deck] = rows
    Path(a.out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    for p in problems:
        print("problem:", p, file=sys.stderr)
    print(f"wrote {a.out}: " + ", ".join(f"{d} {len(r)}" for d, r in result.items()))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
