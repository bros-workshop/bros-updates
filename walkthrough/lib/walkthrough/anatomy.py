"""The anatomy card: a command line split into its parts, each with a role (colored in the UI) and a plain label.

A small shell tokenizer, not a shell: words, quotes, $( ) and the operators the chapters use. Labels come from
the tables below, then from the beat's own `explain = { token = "label" }`."""
from __future__ import annotations

import re

COMMANDS = {
    "ls": "list what's in a folder", "pwd": "print where you are", "cd": "change folder",
    "mkdir": "make a folder", "touch": "make an empty file", "echo": "say these words back",
    "cat": "show a file", "cp": "copy", "mv": "move, or rename", "rm": "remove, for good",
    "head": "the first lines", "tail": "the last lines", "wc": "count", "less": "read page by page",
    "grep": "keep the lines that match", "find": "find files", "which": "where does a command live",
    "sort": "sort the lines", "sleep": "wait", "pgrep": "find running programs", "jobs": "list background jobs",
    "kill": "stop a program", "pkill": "stop programs by name", "top": "a live list of what's busy",
    "btop": "a live list of what's busy", "htop": "a live list of what's busy",
    "chmod": "change who may read, write or run it", "pacman": "the package manager", "man": "the manual",
    "date": "the date and time", "uname": "about the kernel", "hyprctl": "talk to Hyprland",
    "lspci": "list the hardware on the board", "nvidia-smi": "the NVIDIA card's status",
    "glxinfo": "which chip draws", "prime-run": "run it on the NVIDIA chip", "lsblk": "list drives and their parts",
    "df": "free space on the drives", "free": "free memory", "systemctl": "talk to systemd, the service manager",
    "journalctl": "read the journal", "coredumpctl": "the list of crashes", "tr": "swap characters",
    "bash": "start bash", "exit": "leave this shell", "bro": "BrOS's own command", "findmnt": "what's connected where",
    "export": "set it for everything started from here", "sudo": "as admin, with your password",
}
OPTIONS = {
    "ls": {"-l": "long: one line each, with details", "-a": "all, hidden ones too", "-R": "and folders inside folders",
           "-la": "long, and hidden ones too", "--help": "explain yourself"},
    "grep": {"-i": "ignore upper and lower case", "-r": "every file below here", "-E": "a pattern where | means or",
             "-A3": "and the 3 lines after each match", "-c": "just count the matches", "-v": "the lines that don't match"},
    "head": {"-n": "how many lines"}, "tail": {"-n": "how many lines", "-f": "keep following as it grows"},
    "mkdir": {"-p": "make every folder on the way"}, "rm": {"-r": "the folder and everything in it", "-f": "no questions"},
    "find": {"-name": "by name"}, "df": {"-h": "sizes for humans", "--output=avail": "only the free space"},
    "free": {"-h": "sizes for humans"},
    "journalctl": {"-b": "this boot", "-p": "only this important:", "--no-pager": "print it all, don't page",
                   "-u": "one service", "-f": "keep following"},
    "systemctl": {"--user": "your session's services", "--failed": "only the ones that failed",
                  "--no-pager": "print it all, don't page", "--lines": "how many log lines"},
    "pacman": {"-Q": "query: what's installed", "-Qi": "info about one package", "-Syu": "sync and upgrade everything",
               "-S": "install"},
    "lspci": {"-k": "and the driver for each"}, "uname": {"-r": "the kernel's version"}, "glxinfo": {"-B": "brief"},
    "sudo": {"-k": "forget my password now"}, "pgrep": {"-a": "with the full command line", "-l": "with each one's name",
                                                          "-ai": "full command, any case"},
    "wc": {"-l": "count lines"}, "chmod": {"+x": "may run"}, "coredumpctl": {"--no-pager": "print it all, don't page"},
    "findmnt": {"-no": "no header; only these columns:"},
}
SUBCOMMANDS = {
    ("systemctl", "status"): "is it running?", ("systemctl", "show-environment"): "print the session's settings",
    ("hyprctl", "version"): "which version", ("hyprctl", "binds"): "every keyboard shortcut",
    ("coredumpctl", "list"): "list them", ("bro", "doctor"): "the checkup", ("bro", "about"): "what you're running",
}
VARIABLES = {"$HOME": "your home folder", "$PATH": "where commands are looked up", "$SHELL": "your shell",
             "$USER": "your user name"}
OPS = {
    "|": ("pipe", "the pipe: into the next command"), "&&": ("and", "and then, if that worked"),
    "||": ("or", "or else"), ";": ("then", "and then, no matter what"), "&": ("background", "in the background"),
    ">": ("redirect", "into a file (replacing it)"), ">>": ("redirect", "onto the end of a file"),
    "<": ("redirect", "feed this file in"), "2>": ("redirect", "send the errors to…"),
    "2>&1": ("redirect", "errors go where the output goes"),
}
PLACES = {"/dev/null": "nowhere: the black hole", "~": "your home", ".": "right here", "..": "one folder up",
          "/": "the root"}
ROLES = ["command", "admin", "option", "word", "path", "quote", "variable", "subst", "wildcard", "pipe", "and", "or",
         "then", "background", "redirect", "heredoc", "file", "value"]

_OP_RE = re.compile(r"2>&1|2>|>>|&&|\|\||<<-?'?\w+'?|[|;&<>]")


def tokenize(line: str) -> list[str]:
    toks, i, cur, n = [], 0, "", len(line)

    def flush():
        nonlocal cur
        if cur:
            toks.append(cur)
            cur = ""
    while i < n:
        c = line[i]
        if c.isspace():
            flush()
            i += 1
            continue
        if c in "'\"":
            j = i + 1
            while j < n and line[j] != c:
                j += 2 if (c == '"' and line[j] == "\\") else 1
            cur += line[i:j + 1]
            i = j + 1
            continue
        if c == "$" and line[i + 1:i + 2] == "(":
            depth, j = 0, i + 1
            while j < n:
                if line[j] == "(":
                    depth += 1
                elif line[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            cur += line[i:j + 1]
            i = j + 1
            continue
        m = _OP_RE.match(line, i)
        if m and not (c in "<>" and cur and not cur.isdigit()) and not (m.group(0).startswith("2") and cur):
            flush()
            toks.append(m.group(0))
            i = m.end()
            continue
        cur += c
        i += 1
    flush()
    return toks


def _role(tok: str, expect: str, cmd: str) -> tuple[str, str]:
    if tok in OPS:
        return OPS[tok]
    if tok.startswith("<<"):
        word = tok.lstrip("<-").strip("'")
        return "heredoc", f"every line up to {word}, as one script"
    if expect == "file":
        return "file", PLACES.get(tok, "the file")
    if expect == "command":
        if tok == "sudo":
            return "admin", COMMANDS["sudo"]
        return "command", COMMANDS.get(tok, "the command" if not tok.startswith("./") else "run this file")
    if re.fullmatch(r"-\d+", tok):
        return "value", "a number"
    if tok.startswith("-") and len(tok) > 1 or (cmd == "chmod" and tok.startswith("+")):
        return "option", OPTIONS.get(cmd, {}).get(tok, "an option")
    if (cmd, tok) in SUBCOMMANDS:
        return "word", SUBCOMMANDS[(cmd, tok)]
    if tok.startswith("$("):
        return "subst", "a command inside the command"
    if tok[:1] in "'\"":
        return "quote", "words, kept together"
    if tok.startswith("$"):
        return "variable", VARIABLES.get(tok, "a variable")
    if tok in PLACES:
        return "path", PLACES[tok]
    if "*" in tok or "?" in tok:
        return "wildcard", "a pattern"
    if "/" in tok or tok.startswith(("~", ".")):
        return "path", "a place"
    if tok.startswith("%"):
        return "value", "a job number"
    if tok.isdigit():
        return "value", "a number"
    return "word", "what to work on"


def explain(line: str, overrides: dict | None = None) -> list[dict]:
    overrides = overrides or {}
    out, expect, cmd = [], "command", ""
    for tok in tokenize(line):
        role, label = _role(tok, expect, cmd)
        if role == "command":
            cmd = tok
        if tok in overrides:
            label = overrides[tok]
        out.append({"t": tok, "role": role, "label": label})
        if role in ("pipe", "and", "or", "then", "background", "admin"):
            expect = "command"
            if role != "admin":
                cmd = ""
        elif role == "redirect":
            expect = "file"
        else:
            expect = "arg"
    return out
