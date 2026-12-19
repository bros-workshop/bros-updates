"""Local process descriptions. Names are literal apart from a final prefix star."""
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Program:
    name: str
    what: str
    group: str
    plural: bool = False
    # A helper's full program name can distinguish two identical short names.
    helper: str = ""


class Catalog:
    def __init__(self, rows):
        self.exact = {}
        prefixes = {}
        self.groups = {}
        for row in rows:
            tokens = row["match"]
            name, what = row["name"], row["what"]
            group, plural = row.get("group", ""), row.get("plural", False)
            if (not isinstance(tokens, list) or not tokens or not isinstance(tokens[0], str)
                    or not all(isinstance(s, str) and s.strip() for s in (name, what))
                    or not isinstance(group, str) or type(plural) is not bool):
                raise ValueError("Invalid process description")
            key = "catalog:" + (group or tokens[0]).casefold()
            program = Program(name, " ".join(what.split()), key, plural)
            # A helper can precede the group's own entry in the file.
            if key not in self.groups or name == group:
                self.groups[key] = program
            for pattern in tokens:
                if (not isinstance(pattern, str) or not pattern.removesuffix("*") or "*" in pattern[:-1]
                        or pattern != pattern.strip().lower()):
                    raise ValueError(f"Expected an exact process name or a prefix: {pattern!r}")
                dest = prefixes if pattern.endswith("*") else self.exact
                alias = pattern.removesuffix("*").casefold()
                if dest.setdefault(alias, program) != program:
                    raise ValueError(f"Repeated process match: {pattern!r}")
        self.prefixes = sorted(prefixes.items(), key=lambda pair: -len(pair[0]))
        self.names = {program.name: program for program in self.groups.values()}

    def member(self, *names):
        keys = [name.casefold() for name in names if name]
        for key in keys:
            if key in self.exact:
                return self.exact[key]
        for prefix, program in self.prefixes:
            if any(key.startswith(prefix) for key in keys):
                return program
        return None

    def match(self, *names):
        if program := self.member(*names):
            primary = self.groups[program.group]
            if primary is program:
                return primary
            alias = next(key for key in names if key and self.member(key) is program)
            return replace(primary, helper=alias)


def read(path):
    with path.open("rb") as handle:
        return Catalog(tomllib.load(handle)["process"])


@cache
def catalog():
    try:
        return read(Path(__file__).with_name("processes.toml"))
    except (OSError, ValueError, TypeError, KeyError):
        # A missing or unreadable catalog must not prevent the instrument opening.
        return Catalog([])
