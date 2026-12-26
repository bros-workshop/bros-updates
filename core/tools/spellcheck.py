#!/usr/bin/env python3
"""spellcheck.py [--root DIR] [--allow FILE] [--quiet] [--max N] [PATH...]: American spelling, repo-wide (HOUSE-STYLE.md 13),
and the project's spelling: BrOS (never brOS / BROS as a word).

Uses core/tools/amspell.py's rules on every tracked text file (`git ls-files`; a plain walk without git), and also
on the parts of identifiers and keys (`colour_scheme`, `fitColour`) that amspell's whole-word scan can't see.
Hits listed in the allowlist (core/spelling-allow.txt: `PATH-GLOB [word ...]`, names owned by someone else that must
stay as upstream spells them) are skipped. Prints `path:line: british -> american`; exit 1 if anything is left.
"""
import fnmatch
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(HERE, "amspell.py"), encoding="utf-8").read()
_src = re.sub(r"\nmain\(\)\s*$", "\n", _src)          # load the rules, don't run its CLI
_ns = {"__name__": "amspell"}
exec(compile(_src, "amspell.py", "exec"), _ns)
fix_line, is_text, SKIP_DIRS = _ns["fix_line"], _ns["is_text"], _ns["SKIP_DIRS"]
SKIP_FILE = re.compile(r"\.(bak|orig|jsonl|svg|png|jpe?g|webp|mp4|so|o|bin|lock)$|\.bak-")
# the OS's name is BrOS (capital B, capital OS); `bros` only in paths/identifiers, BROS_ in keys
BRAND = re.compile(r"\b(brOS|BROS)\b")
# Exact FAT labels, certificate filenames and fixture markers used by the installer.
BOOT_LITERAL = re.compile(r"\bBROS(?:-START|-PC\.CER|\\?\.CER|-WINDOWS\.json|-WIFI\.KEY|-INPLACE-COLD-BOOT-OK|-OZ-FIXTURE)\b")
IDENT = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]+)+")


def parts(ident):
    for p in ident.split("_"):
        yield from re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", p)


def hits_in(line):
    out = list(fix_line(line)[1])
    out += [(m.group(1), "BrOS") for m in BRAND.finditer(BOOT_LITERAL.sub("", line))]
    for ident in IDENT.findall(re.sub(r"\\[nrt]", " ", line)):   # "\ninterface_x" is interface_x
        for p in parts(ident):
            for a, b in fix_line(p)[1]:
                out.append((ident, ident.replace(a, b)))
    return out


def files(root, paths):
    if paths:
        for p in paths:
            if os.path.isdir(p):
                for dp, dns, fs in os.walk(p):
                    dns[:] = [d for d in dns if d not in SKIP_DIRS]
                    for f in fs:
                        yield os.path.relpath(os.path.join(dp, f), root)
            else:
                yield os.path.relpath(p, root)
        return
    try:
        r = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True)
        yield from (p for p in r.stdout.decode().split("\0") if p)
    except (OSError, subprocess.CalledProcessError):
        yield from files(root, [root])


def load_allow(path):
    rules = []
    try:
        for line in open(path, encoding="utf-8"):
            line = line.split("#", 1)[0].split()
            if line:
                rules.append((line[0], {w.lower() for w in line[1:]}))
    except OSError:
        pass
    return rules


def skip_file(rules, rel):
    for pattern, words in reversed(rules):
        if not words and fnmatch.fnmatch(rel, pattern.removeprefix("!")):
            return not pattern.startswith("!")
    return False


def allowed(rules, rel, word):
    return any(word.lower() in words and fnmatch.fnmatch(rel, pattern) for pattern, words in rules)


def main(argv):
    root = os.path.dirname(os.path.dirname(HERE))
    allow = os.path.join(root, "core", "spelling-allow.txt")
    quiet, paths, maxn = False, [], 400
    it = iter(argv)
    for a in it:
        if a == "--root": root = next(it)
        elif a == "--allow": allow = next(it)
        elif a == "--quiet": quiet = True
        elif a == "--max": maxn = int(next(it))
        else: paths.append(a)
    rules = load_allow(allow)
    left, per_dir = [], {}
    for rel in files(root, paths):
        p = os.path.join(root, rel)
        if any(part in SKIP_DIRS for part in rel.split(os.sep)[:-1]) or SKIP_FILE.search(rel) or skip_file(rules, rel):
            continue
        if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > 2_000_000 or not is_text(p):
            continue
        try:
            text = open(p, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            for a, b in hits_in(line):
                if not allowed(rules, rel, a):
                    left.append(f"{rel}:{ln}: {a} -> {b}")
                    top = rel.split("/", 1)[0]
                    per_dir[top] = per_dir.get(top, 0) + 1
    if not quiet:
        print("\n".join(left[:maxn]) + (f"\n… and {len(left) - maxn} more" if len(left) > maxn else ""))
    if left:
        print("spelling: %d left (British spellings, or the OS not written BrOS): %s" % (len(left), ", ".join(f"{d} {n}" for d, n in sorted(per_dir.items()))))
        return 1
    print("spelling: clean (American spelling, HOUSE-STYLE.md 13)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
