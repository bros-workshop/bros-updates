"""Bounded local counts of recognizable misses, with arbitrary operands removed."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
import re
import stat
import sys
import tempfile

from . import catalog, env, grammar

LIMIT = 200
MAX_READ = LIMIT * 2048
SAFE_WORD = re.compile(r"[a-z][a-z_.-]{0,31}")
PRIVATE_WORD = re.compile(r"(?:^|[_.-])(?:passwd|password|passphrase|secret|token|api[_.-]?key|cookie)(?:$|[_.-])")
ALIASES = {"longboard": "deck", "boombox": "sound", "drip": "fx"}


def _safe_file(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
        raise OSError("unsafe Lingo state file")


def _load(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, "rb") as stream:
        _safe_file(stream.fileno())
        if os.fstat(stream.fileno()).st_mode & 0o077:
            return []
        data = stream.read(MAX_READ + 1)
    if len(data) > MAX_READ:
        return []
    rows = []
    for line in data.splitlines()[-LIMIT:]:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (isinstance(row, dict) and row.get("kind") in ("command", "sentence", "error")
                and isinstance(row.get("typed"), str) and isinstance(row.get("suggested"), str)
                and row["typed"].isascii() and row["typed"].isprintable()
                and row["suggested"].isascii() and (not row["suggested"] or row["suggested"].isprintable())):
            rows.append(row)
    return rows


@contextmanager
def _locked(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.is_symlink():
        raise OSError("unsafe Lingo state directory")
    fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        _safe_file(fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _matches(typed, allowed, *, guesses, max_edits=1):
    if not SAFE_WORD.fullmatch(typed) or PRIVATE_WORD.search(typed):
        return set()
    if typed in allowed:
        return {typed}
    if guesses and 2 <= len(typed) <= 24:
        return {word for word in allowed if len(word) >= 3 and catalog._lev1(typed, word, max_edits) <= max_edits}
    return set()


def _command_words(words, rows, *, guesses):
    if words[:1] == ["help"]:
        return ["help"] + _command_words(words[1:], rows, guesses=guesses)
    kept = []
    depth = 0
    reordered = False
    for i, typed in enumerate(words[:16]):
        token = ALIASES.get(typed, typed) if i == 0 else typed
        pool = {row[i] for row in rows if len(row) > i} if not reordered else set()
        matches = _matches(token, pool, guesses=guesses)
        if matches:
            rows = [row for row in rows if len(row) > i and row[i] in matches]
            depth += 1
        elif guesses and depth:
            # A missing move or swapped key/value can put a public fixed word
            # in an unusual position. Keep it only within the established move.
            pool = {word for row in rows for word in row[depth:]}
            matches = _matches(token, pool, guesses=len(token) >= 4)
            if matches:
                reordered = True
                rows = [row for row in rows if any(word in matches for word in row[depth:])]
        if not matches:
            kept += ["<redacted>"] * (min(len(words), 16) - i)
            break
        kept.append(typed)
    return kept


def _literal_words(cat):
    return ({word for phrase in cat.of_kind("phrase") for pattern in phrase.get("_toks", [])
             for kind, alternatives, _ in pattern if kind == "lit"
             for alt in alternatives for word in alt.split()} | grammar.FILLER)


def _redact(words, chosen, sentence, repaired_word):
    from .rescue import index
    rows = [argv for argv, _ in index("rescue.json")]
    if any(part and part[0] in ("set", "get", "reset", "list", "try") for part in (words, chosen)):
        from . import setting_catalog as sc
        for area, data in sc.load()["areas"].items():
            for r in data["keys"].values():
                for verb in ["list", *r["actions"]]:
                    base = [verb, area, r["key"]]
                    rows.append(base)
                    if verb in ("set", "try"):
                        for v in r["values"]:
                            rows.extend(([verb, area, v], base + [v]))
    cat = catalog.load() if sentence else None
    if cat:
        literal_words = _literal_words(cat)
        normalized = grammar.normalize([word if SAFE_WORD.fullmatch(word.lower()) else "<redacted>"
                                        for arg in words for word in arg.split()])
        typed = []
        for word in normalized[:16]:
            max_edits = 2 if word == repaired_word and len(word) >= 7 else 1
            known = "." not in word and _matches(word, literal_words, guesses=True, max_edits=max_edits)
            typed.append(word if known else "<redacted>")
        # A fixed phrase command is public catalog text. Commands with slots
        # still go through the same positional filter as the typed CLI.
        if chosen and any("{" not in item["run"] and item["run"].split() == chosen for item in cat.of_kind("phrase")):
            rows.append(chosen)
    else:
        typed = _command_words(words, rows, guesses=True)
    suggested = _command_words(chosen or [], rows, guesses=False)
    return " ".join(typed), " ".join(suggested)


def record(words, chosen=None, sentence=False, repaired_word=None):
    """Remember a failed invocation without changing its outcome if local state is unavailable."""
    if os.environ.get("HYPRBRO_NO_STATE_WRITE") == "1" or not env.env_sane()[0]:
        return
    if not words or sum(map(len, words)) > 1024:
        return
    try:
        path = env.lingo_state() / "misses.jsonl"
        typed, suggested = _redact(words, chosen, sentence, repaired_word)
        if not typed:
            return
        row = {"kind": "sentence" if sentence else "command", "typed": typed, "suggested": suggested,
               "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        _append(path, row)
    except (OSError, ValueError, catalog.CatalogError):
        pass


def _append(path, row):
    with _locked(path):
        rows = (_load(path) + [row])[-LIMIT:]
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".misses-", delete=False) as stream:
            new_path = stream.name
            try:
                for row in rows:
                    stream.write(json.dumps(row, ensure_ascii=True) + "\n")
                stream.close()
                os.replace(new_path, path)
            finally:
                if os.path.exists(new_path):
                    os.unlink(new_path)


def internal_error(stage, exc):
    """Store the failing stage and exception type. Exception text can contain private operands."""
    if os.environ.get("HYPRBRO_NO_STATE_WRITE") == "1" or not env.env_sane()[0]:
        return
    try:
        _append(env.lingo_state() / "misses.jsonl",
                {"kind": "error", "typed": stage, "suggested": "", "error": type(exc).__name__,
                 "time": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    except OSError:
        pass


def cli(argv, item, cat):
    name = item["path"]
    if argv in (["-h"], ["--help"]):
        from . import term, what
        return what._help(cat, name, term.Paint())
    if argv:
        print(f"usage: bro {name}", file=sys.stderr)
        return 64
    try:
        rows = _load(env.lingo_state() / "misses.jsonl")
    except OSError:
        print(f"bro {name}: could not read the local log", file=sys.stderr)
        return 1
    failures = [row for row in rows if row["kind"] != "error"]
    errors = [row for row in rows if row["kind"] == "error"]
    counts = Counter((row["kind"], row["typed"]) for row in failures)
    print(item["headline"] if counts else item["empty"])
    for (kind, typed), count in sorted(counts.items(), key=lambda row: (-row[1], row[0])):
        choices = Counter(row["suggested"] for row in failures
                          if row["kind"] == kind and row["typed"] == typed and row["suggested"])
        hint = ""
        if choices:
            suggested, selection_count = choices.most_common(1)[0]
            hint = f" · you meant: bro {suggested} ({selection_count} selected)"
        print(f"{count:3}  {kind:8}  bro {typed}{hint}")
    if errors:
        print("Recovery errors")
        error_counts = Counter()
        for row in errors:
            error = row.get("error")
            if not isinstance(error, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", error):
                error = "unknown"
            error_counts[row["typed"], error] += 1
        for (stage, error), count in sorted(error_counts.items()):
            print(f"{count:3}  {stage} · {error}")
    return 0
