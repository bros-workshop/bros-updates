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

ASSIGNMENT = re.compile(r"""^(\s*hover\s*=\s*)(["'])(dial|simple)\2(?=\s*(?:#|$))""")
KEY = re.compile(r"^\s*hover\s*=")


def hover(text):
    value = "dial"
    for line in text.splitlines():
        if match := ASSIGNMENT.match(line):
            value = match[3]
    return value


def main(action, *args):
    path = Path(os.environ["HYPRBRO_CONFIG"]) / "peaceout.toml"

    def read():
        return path.read_text() if path.exists() else ""

    if action == "set" and len(args) == 2 and args[0] == "reopen":
        return work.choose(args[1])
    if action == "get" and args == ("reopen",):
        print(work.mode())
        return
    if action == "get" and args in ((), ("hover",), ("--json",)):
        value = hover(read())
        print(json.dumps({"peaceout.hover": value, "peaceout.reopen": work.mode()}) if args == ("--json",) else value)
        return
    if action != "set" or len(args) != 2 or args[0] != "hover" or args[1] not in ("dial", "simple"):
        raise ValueError("use bro peace set hover dial|simple or bro peace set reopen always|ask|fresh")
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        original = read()
        lines = original.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if match := ASSIGNMENT.match(line):
                lines[i] = match[1] + json.dumps(args[1]) + line[match.end():]
            elif KEY.match(line):
                raise ValueError("fix the invalid hover line in peaceout.toml first")
        if not any(KEY.match(line) for line in lines):
            lines.insert(0, f'hover = "{args[1]}"\n')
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
