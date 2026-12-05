"""What the tutorial may run by itself. A beat's `run` (and every line of a `paste`) must pass `check_line`;
`show` lines are typed and wiped, never run, and only need to parse.

The rule: commands from the read-only list run anywhere; commands that write (mkdir, touch, cp, mv, rm, chmod,
echo into a file) only with relative paths inside the practice folder; no sudo, no package changes."""
from __future__ import annotations

from . import anatomy

READ_ONLY = {
    "ls", "pwd", "cd", "cat", "head", "tail", "wc", "less", "grep", "find", "which", "sort", "sleep", "pgrep",
    "jobs", "top", "btop", "htop", "man", "date", "uname", "lspci", "nvidia-smi", "glxinfo", "lsblk", "df", "free",
    "journalctl", "coredumpctl", "tr", "findmnt", "echo", "exit", "bash",
}
PRACTICE_WRITERS = {"mkdir", "touch", "cp", "mv", "rm", "chmod"}
SUBCOMMANDS_OK = {
    "systemctl": {"--failed", "status", "show-environment", "--user", "--no-pager", "--lines", "list-units"},
    "hyprctl": {"version", "binds", "clients", "monitors"},
    "pacman": {"-Q", "-Qi", "-Qs", "-Ql", "-Qo"},
    "bro": {"doctor", "about", "update", "status", "what", "where"},
    "prime-run": None,       # checked by the command it runs
    "kill": None,            # job numbers only (below)
}


def _relative_inside(arg: str) -> bool:
    a = arg.strip("'\"")
    return bool(a) and not a.startswith(("/", "~", "$")) and ".." not in a.split("/")


def check_line(line: str, *, practice: bool) -> list[str]:
    """Reasons this line must not run by itself ([] = fine). `practice`: the beat runs in the practice folder."""
    why = []
    toks = anatomy.explain(line)
    cmd, args = "", []
    segments = []
    for t in toks:
        if t["role"] in ("command", "admin"):
            if cmd:
                segments.append((cmd, args))
            cmd, args = t["t"], []
        elif t["role"] in ("pipe", "and", "or", "then", "background"):
            if cmd:
                segments.append((cmd, args))
            cmd, args = "", []
        else:
            args.append(t)
    if cmd:
        segments.append((cmd, args))
    cwd_ok = practice
    for cmd, args in segments:
        words = [a["t"] for a in args if a["role"] not in ("redirect", "file", "heredoc")]
        for i, a in enumerate(args):
            if a["role"] == "redirect" and a["t"] in (">", ">>", "2>"):
                target = args[i + 1]["t"] if i + 1 < len(args) else ""
                if target != "/dev/null" and not (practice and _relative_inside(target)):
                    why.append(f"{cmd}: writes to {target or '?'} outside the practice folder")
        if cmd == "sudo":
            why.append("sudo never runs by itself")
            continue
        if cmd == "cd":
            # leaving the practice folder: later writes would land elsewhere
            if words and words[0] not in ("..", ".") and not _relative_inside(words[0]) and words[0] != "~/bro-practice":
                cwd_ok = False
            continue
        if cmd in PRACTICE_WRITERS:
            if not (practice and cwd_ok):
                why.append(f"{cmd} only runs inside the practice folder")
            for w in words:
                if not w.startswith(("-", "+")) and not _relative_inside(w):
                    why.append(f"{cmd}: {w} is not inside the practice folder")
            continue
        if cmd.startswith("./"):
            if not practice:
                why.append(f"{cmd}: scripts only run in the practice folder")
            continue
        if cmd in READ_ONLY:
            if cmd == "find" and any(w in ("-delete", "-exec", "-execdir", "-ok") for w in words):
                why.append("find may only look")
            continue
        if cmd in SUBCOMMANDS_OK:
            allowed = SUBCOMMANDS_OK[cmd]
            if cmd == "kill":
                if not all(w.startswith("%") for w in words):
                    why.append("kill only stops the tutorial's own background jobs (%N)")
            elif allowed is not None:
                bad = [w for w in words if w.startswith("-") and w not in allowed] if cmd != "bro" else \
                      [w for w in words[:1] if w not in allowed]
                if cmd in ("systemctl", "hyprctl"):
                    verbs = [w for w in words if not w.startswith("-")]
                    if verbs and verbs[0] not in allowed:
                        bad.append(verbs[0])
                if bad:
                    why.append(f"{cmd} {' '.join(bad)} is not on the read-only list")
            continue
        why.append(f"{cmd} is not on the read-only list")
    return why


def check_chapter(ch: dict) -> list[str]:
    out = []
    practice = ch["chapter"].get("stage") == "terminal" and ch["chapter"].get("cwd", "") in ("", "practice")
    for b in ch["beats"]:
        lines = []
        if b.get("run"):
            lines.append(b["run"])
        if b.get("paste"):
            body = b["paste"].split("\n")
            lines += [l for l in body[1:] if l.strip() and l.strip() != body[0].split("<<")[-1].strip("'\" -")]
            lines.append(body[0])
        for line in lines:
            for w in check_line(line, practice=practice):
                out.append(f"{ch['chapter']['id']}/{b['id']}: {w}")
    return out
