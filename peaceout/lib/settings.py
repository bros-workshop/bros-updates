"""Read and edit the power menu and sign-in choices."""
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work

CHOICES = {"hover": ("dial", "simple"), "arrive": ("glide", "place")}  # the first of each is the usual one


def line_of(key):
    return re.compile(rf"""^(\s*{key}\s*=\s*)(["'])({'|'.join(CHOICES[key])})\2(?=\s*(?:#|$))""")


def file():
    return Path(os.environ.get("HYPRBRO_CONFIG") or
                Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"hyprbro") / "peaceout.toml"


def chosen(key):
    value, line = CHOICES[key][0], line_of(key)
    for row in file().read_text().splitlines() if file().exists() else ():
        if match := line.match(row):
            value = match[3]
    return value


def arrive():
    try:
        return chosen("arrive")
    except (OSError, UnicodeError):
        return CHOICES["arrive"][0]


def less_motion():
    sys.path.append(str(Path(__file__).resolve().parents[2]/"longboard/lib"))
    from longboard import optin
    return optin.less_motion()


def main(action, *args):
    path = file()
    if action == "set" and len(args) == 2 and args[0] in ("reopen", "filenames"):
        choose = work.choose if args[0] == "reopen" else work.filenames
        return choose({"true": "on", "false": "off"}.get(args[1], args[1]))
    if action == "get" and args == ("filenames",):
        print("on" if work.consent() else "off")
        return
    if action == "get" and args == ("reopen",):
        print("off" if work.mode() == "fresh" else "on")
        return
    if action == "get" and args == ("--json",):
        print(json.dumps({**{f"peaceout.{key}": chosen(key) for key in CHOICES},
                          "peaceout.reopen": work.mode() != "fresh", "peaceout.filenames": bool(work.consent())}))
        return
    if action == "get" and (not args or len(args) == 1 and args[0] in CHOICES):
        print(chosen(args[0] if args else "hover"))
        return
    if action != "set" or len(args) != 2 or args[1] not in CHOICES.get(args[0], ()):
        raise ValueError("use bro peace set hover dial|simple, bro peace set arrive glide|place, bro peace set filenames on|off or bro peace set reopen on|off|fresh")
    key, line_like = args[0], line_of(args[0])
    any_like = re.compile(rf"^\s*{key}\s*=")
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        original = path.read_text() if path.exists() else ""
        lines = original.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if match := line_like.match(line):
                lines[i] = match[1] + json.dumps(args[1]) + line[match.end():]
            elif any_like.match(line):
                raise ValueError(f"fix the invalid {key} line in peaceout.toml first")
        if not any(any_like.match(line) for line in lines):
            lines.insert(0, f'{key} = "{args[1]}"\n')
        updated = "".join(lines)
        if updated != original:
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
                try:
                    tmp.write(updated)
                    tmp.flush()
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
    finally:
        os.close(directory)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(f"bro peace: {error}")
