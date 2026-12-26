#!/usr/bin/env python3
"""Validate, assemble, and read BrOS release notes."""
import argparse
from pathlib import Path
import re
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_names import load_display_names, notes_heading, release_tag

ROOT = Path(__file__).resolve().parents[2]


def version_id(value):
    return release_tag(value)[1:]


def plain_line(value):
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and value.isprintable())


def read_entry(path):
    try:
        entry = tomllib.loads(path.read_text(encoding="utf-8"))
        kind = entry.get("type")
        if kind == "small":
            if set(entry) != {"type", "text"} or not plain_line(entry["text"]):
                raise ValueError("a small entry needs one plain text line")
        elif kind == "feature":
            from update_notes import SHORT
            if (set(entry) - {"tldr"} != {"type", "heading", "lines", "reach"}
                    or not plain_line(entry["heading"]) or not plain_line(entry["reach"])
                    or not isinstance(entry["lines"], list) or not 2 <= len(entry["lines"]) <= 3
                    or not all(map(plain_line, entry["lines"]))):
                raise ValueError("a feature needs a heading, two or three plain lines, and one reach line")
            if "tldr" in entry and not (plain_line(entry["tldr"]) and len(entry["tldr"]) <= SHORT):
                raise ValueError(f"tldr is one plain line of up to {SHORT} characters")
        else:
            raise ValueError('type must be "feature" or "small"')
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error
    return entry


def load_pending(directory):
    entries = [read_entry(path) for path in sorted(directory.glob("*.toml"))]
    headings = [entry["heading"].casefold() for entry in entries if entry["type"] == "feature"]
    if len(headings) != len(set(headings)):
        raise ValueError(f"{directory}: feature headings must be unique")
    return entries


def assemble(version, entries, *, root=ROOT):
    sections = [notes_heading(version, load_display_names(root))]
    small = []
    for entry in entries:
        if entry["type"] == "feature":
            short = ["  TL;DR: " + entry["tldr"]] if "tldr" in entry else []
            lines = [entry["heading"], *short, *("  " + line for line in entry["lines"]), "    " + entry["reach"]]
            sections.append("\n".join(lines))
        else:
            small.append("  - " + entry["text"])
    if small:
        sections.append("Smaller changes and fixes\n" + "\n".join(small))
    return whole("The assembled notes", "\n\n".join(sections) + "\n")


def whole(name, text):
    """An update shows a bounded number of lines. Notes past that would reach people cut."""
    from update_notes import CHARACTERS, LINES
    if len(text.splitlines()) > LINES or len(text.strip()) > CHARACTERS:
        raise ValueError(f"{name}: {len(text.splitlines())} lines and {len(text.strip()):,} characters. "
                         f"An update shows {LINES} lines and {CHARACTERS:,} characters. Shorten the notes.")
    return text


def release_text(root, version):
    # Older notes tooling used a padded month. Keep those archived paths
    # readable while giving the canonical updater version priority.
    version = version_id(re.sub(r"^(v?20[0-9]{2}\.)0([1-9]\.)", r"\1\2", version))
    year, month, patch = version.split(".")
    directory = root / "core/whats-new/releases"
    for name in dict.fromkeys((version, f"{year}.{month.zfill(2)}.{patch}")):
        try:
            return (directory / f"{name}.txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
    raise ValueError(f"No what's-new notes are available for BrOS {version}.")


def installed_notes(root, version):
    """{"tag", "text"} of the release this PC is on, then of those its last update skipped. Newest first."""
    import update_notes
    reading, tag = update_notes.kept(), release_tag(version)
    skipped = reading["notes"][1:] if reading.get("tag") == tag else []
    return [{"tag": name, "text": release_text(root, name)} for name in (tag, *(block["tag"] for block in skipped))]


def installed(argv, root=ROOT):
    if argv in (["-h"], ["--help"]):
        print("bro whats new — show the notes for this BrOS release")
        return 0
    if argv:
        print("Usage: bro whats new", file=sys.stderr)
        return 64
    try:
        words = (root / "VERSION").read_text(encoding="utf-8").split()
        if not words:
            raise ValueError("The installed BrOS release version is missing.")
        sys.stdout.write("\n".join(block["text"] for block in installed_notes(root, words[0])))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check the pending entries")
    sub.add_parser("assemble", help="write release notes for the tag message").add_argument("version")
    sub.add_parser("print", help="write stored release notes in the supplied order").add_argument("versions", nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "print":
            print("\n".join(release_text(ROOT, version) for version in args.versions), end="")
        else:
            entries = load_pending(ROOT / "core/whats-new/pending")
            if args.command == "assemble":
                if not entries:
                    raise ValueError("No pending what's-new entries to assemble.")
                sys.stdout.write(assemble(args.version, entries))
            else:
                load_display_names(ROOT)
                for path in sorted((ROOT / "core/whats-new/releases").glob("*.txt")):
                    whole(path.name, path.read_text(encoding="utf-8"))
                print(f"What's-new entries: {len(entries)} valid")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
