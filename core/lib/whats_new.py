#!/usr/bin/env python3
"""Validate, assemble, and read BrOS release notes."""
import argparse
from pathlib import Path
import re
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_names import display_name, load_display_names, notes_heading, release_tag

ROOT = Path(__file__).resolve().parents[2]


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


def archive_tag(version):
    # Older notes tooling used a padded month. Keep those archived paths
    # readable while giving the canonical updater version priority.
    return release_tag(re.sub(r"^(v?20[0-9]{2}\.)0([1-9]\.)", r"\1\2", version))


def release_text(root, version):
    version = archive_tag(version)[1:]
    year, month, patch = version.split(".")
    directory = root / "core/whats-new/releases"
    for name in dict.fromkeys((version, f"{year}.{month.zfill(2)}.{patch}")):
        path = directory / f"{name}.txt"
        if not path.is_symlink() and path.is_file():
            return path.read_text(encoding="utf-8")
    raise ValueError(f"No what's-new notes are available for BrOS {version}.")


def installed_notes(root, version):
    """{"tag", "text"} of the release this PC is on, then of those its last update skipped. Newest first."""
    import update_notes
    tag = release_tag(version)
    # The 12.4 reader can leave only the newest release in reading.json. Prefer
    # the completed switch, which also survives a subsequent update offer.
    try:
        return comparison_blocks(root, previous_version(root, version), tag)
    except (OSError, ValueError):
        # Fresh installs and older layouts may have no usable previous tree.
        reading = update_notes.kept()
    skipped = reading["notes"][1:] if reading.get("tag") == tag else []
    return [{"tag": name, "text": release_text(root, name)} for name in (tag, *(block["tag"] for block in skipped))]


def version_key(tag):
    return tuple(map(int, tag[1:].split(".")))


def archive_tags(root):
    """Canonical releases on disk, newest first, including older padded months."""
    tags = set()
    for path in (root / "core/whats-new/releases").glob("*.txt"):
        if path.is_symlink() or not path.is_file() or path.stem.startswith("v"):
            continue
        try:
            tags.add(archive_tag(path.stem))
        except ValueError:
            continue
    return sorted(tags, key=version_key, reverse=True)


def since(root, start, installed):
    """Read the entire comparison before printing anything. Never consult update state."""
    first, last = archive_tag(start), archive_tag(installed)
    if first == last:
        return f"This PC is already on BrOS {last[1:]}. There are no newer releases installed.\n"
    if version_key(first) > version_key(last):
        raise ValueError(f"BrOS {first[1:]} is newer than this PC’s installed BrOS {last[1:]}.")
    return "\n".join(block["text"] for block in comparison_blocks(root, first, last))


def comparison_blocks(root, first, last, *, add_titles=True):
    """Return every release after the older tag through the newer tag, newest first."""
    tags = archive_tags(root)
    if first not in tags or last not in tags:
        missing = first if first not in tags else last
        raise ValueError(f"No archived notes for BrOS {missing[1:]} on this PC.")
    if version_key(first) > version_key(last):
        raise ValueError(f"BrOS {first[1:]} is newer than BrOS {last[1:]}. Give the older release first.")
    blocks = []
    span = tags[tags.index(last):tags.index(first) + 1]
    for tag, older in zip(span, span[1:]):
        # 2026 patches were consecutive. From 2027 milestone numbers deliberately jump.
        year, month, patch = version_key(tag)
        if year == 2026:
            expected = f"v{year}.{month}.{patch - 1}" if patch else None
            if tag == "v2026.12.0":
                expected = "v2026.11.5"  # Final November release.
            if expected and older != expected:
                raise ValueError(f"Missing release notes for BrOS {expected[1:]}.")
        try:
            text = release_text(root, tag)
        except (OSError, ValueError) as error:
            raise ValueError(f"Couldn’t read the notes for BrOS {tag[1:]}.") from error
        if not text.strip():
            raise ValueError(f"The notes for BrOS {tag[1:]} are empty.")
        # Some early signed messages begin directly with prose. Keep their text intact.
        title = text.partition("\n")[0]
        if add_titles and not re.search(rf"(?<![0-9]){year}\.0?{month}\.{patch}(?![0-9])", title):
            text = f"BrOS {tag[1:]}\n\n{text}"
        blocks.append({"tag": tag, "text": text})
    return blocks


def history(root):
    """Index only release files, including older padded months. Never consult update state."""
    import update_notes
    names = load_display_names(root)
    result = []
    for tag in archive_tags(root):
        try:
            text = release_text(root, tag)
        except (OSError, ValueError):
            text = ""
        rows = update_notes.rows(update_notes.safe_text(text))
        headings = [words for kind, _, words in rows if kind == "heading"]
        # Early tag messages started directly with a paragraph or a list.
        preview = "  ·  ".join(headings[:3]) or next(
            (words.removeprefix("- ") for _, _, words in rows if words and words != f"BrOS {tag[1:]}"), "")
        name = display_name(tag, names)
        if name != tag[1:] and text:
            preview = f"{name}  ·  {preview}" if preview else name
        result.append(dict(tag=tag, preview=preview or ("Release notes" if text else ""),
                           rows=rows, sections=update_notes.sections(rows)))
    return result


def search_notes(rows, query, *, prefer_summary=False):
    """Match within a section or bullet. A topic comparison can prefer the section’s own summary."""
    # Match Studio's release reader. Only fold spellings for lookup, never for excerpts.
    def normalize(text):
        text = " ".join(text.lower().split()).replace("’", "'").replace("‘", "'")
        text = text.replace("‐", "-").replace("‑", "-")
        return re.sub(r"\bwi(?:- ?| )?fi\b", "wi-fi", text)

    query = normalize(query)
    if prefer_summary:
        # A restart reminder can mention Halfpipe before the actual Halfpipe changes.
        for (kind, _, title), (following, _, summary) in zip(rows, rows[1:]):
            if kind == "heading" and following == "short" and query in normalize(title):
                import update_notes
                return f"{title} — {update_notes.TLDR.fullmatch(summary)[1]}"

    def continues(i):
        return (0 < i < len(rows) and rows[i-1][0] == rows[i][0] == "text"
                and not rows[i][2].startswith(("- ", "• ")))

    def excerpt(first, last):
        # Keep the whole match. Add adjacent lines only while the thought continues.
        quote = " ".join(row[2] for row in rows[first:last+1])
        endings = (".", "?", "!", "…")
        while continues(first) and not rows[first-1][2].endswith(endings):
            longer = rows[first-1][2] + " " + quote
            if len(longer) > 240:
                break
            quote = longer
            first -= 1
        while continues(last+1) and not quote.endswith(endings):
            longer = quote + " " + rows[last+1][2]
            if len(longer) > 240:
                break
            quote = longer
            last += 1
        return quote

    fallback = None
    for i, (kind, _, words) in enumerate(rows):
        if query in normalize(words):
            if kind == "text":
                return excerpt(i, i)
            fallback = fallback or words
    if " " in query or "wi-fi" in query:
        for i, (kind, _, words) in enumerate(rows):
            if kind != "text":
                continue
            line = words
            for j in range(i + 1, len(rows)):
                if not continues(j):
                    break
                line += " " + rows[j][2]
                if query in normalize(line):
                    return excerpt(i, j)
                if len(normalize(line[len(words):])) >= len(query):
                    break
    return fallback


def installed_version(root):
    words = (root / "VERSION").read_text(encoding="utf-8").split()
    if not words:
        raise ValueError("The installed BrOS release version is missing.")
    return words[0]


def previous_version(root, installed):
    """Only the most recent completed release switch, never a pending offer or a guessed neighbor."""
    from fixed_desktop_outputs import RECORD_LIMIT
    from release_store import Store, read_json

    store = Store(root)
    path = store.updates / "releases.json"
    unavailable = "BrOS couldn’t confirm the release before your last update on this PC."
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > RECORD_LIMIT:
            raise ValueError
        record = read_json(path)
        if "undone" in record:
            unavailable = "BrOS recorded a rollback. There’s no forward update to compare."
            raise ValueError
        if "pending" in record or "failed_attempt" in record:
            raise ValueError
        # Use the same unfinished-update checks and active pointers as release cleanup.
        pointer = store.release / "previous"
        if pointer.is_symlink() or not pointer.is_file():
            raise ValueError
        settled = store.settled()
        if not settled or (store.release / settled[0]).is_symlink() or not root.samefile(store.release / settled[0]):
            raise ValueError
        current, previous = record["current"], record["previous"]
        for side, ident in zip((current, previous), settled[:2]):
            if (not isinstance(side, dict) or side.get("id") != ident
                    or not re.fullmatch(r"[0-9a-f]{12,64}", ident)
                    or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", side.get("commit", ""))
                    or not side["commit"].startswith(ident)
                    or any(side.get(key) for key in ("workbench", "local_edge", "unsigned_edge"))):
                raise ValueError
        # As in update.release_for_system, an initial install can lack a tag.
        old_tree = store.release / previous["id"]
        version_file = old_tree / "VERSION"
        if old_tree.is_symlink() or version_file.is_symlink() or not version_file.is_file():
            raise ValueError
        old = archive_tag(installed_version(old_tree))
        now = archive_tag(installed)
        if (current.get("tag") != now or previous["tag"] not in (None, old)
                or previous["commit"] == current["commit"] or version_key(old) >= version_key(now)
                or read_json(path) != record):
            raise ValueError
        return old
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError(unavailable) from None


def topic_since(root, args):
    """Resolve one explicit boundary and validate the whole archive slice before searching it."""
    import update_notes
    words = " ".join(args).lower().split()
    if words.count("since") != 1 or words[0] == "since" or words[-1] == "since":
        raise ValueError("Give one topic and one starting point. Try bro what changed for Halfpipe since my last update.")
    split = words.index("since")
    topic, start = " ".join(words[:split]), words[split+1:]
    last = archive_tag(installed_version(root))
    if start in (["last", "update"], ["my", "last", "update"]):
        first = previous_version(root, last)
    elif len(start) == 1:
        first = archive_tag(start[0])
    else:
        raise ValueError("Give one release number or say my last update.")
    # Early releases have no title. Don't match a heading added only for display.
    blocks = comparison_blocks(root, first, last, add_titles=False)
    if first == last:
        return f"This PC is already on BrOS {last[1:]}. There are no newer releases installed."
    lines = [f"After BrOS {first[1:]} through BrOS {last[1:]}"]
    example = None
    for block in blocks:
        rows = update_notes.rows(update_notes.safe_text(block["text"]))
        excerpt = search_notes(rows, topic, prefer_summary=True)
        if excerpt:
            version = block["tag"][1:]
            lines.append(f"{version}   {excerpt}")
            example = example or version
    if example:
        lines.append(f"Read the full notes with bro what changed in {example}")
    else:
        lines.append("No matching notes in these releases. Try fewer words or say bro show release history.")
    return "\n".join(lines)


def installed(argv, root=ROOT):
    if argv in (["-h"], ["--help"]):
        print("bro whats new — read the notes for this BrOS release")
        print("bro show release history — list releases on this PC")
        print("bro search release notes for Halfpipe — find a topic or command")
        print("bro what changed for Halfpipe since my last update — find a topic in newer releases")
        print("bro what changed since my last update — compare the last two installed releases")
        print("bro what changed since 2026.12.4 — read later releases through the installed one")
        print("bro what changed between 2026.12.4 and 2026.12.6 — read releases after the first through the second")
        print("bro what changed in 2026.12.0 — read one release")
        return 0
    try:
        if argv[:1] == ["for"]:
            print(topic_since(root, argv[1:]))
            return 0
        if argv[:1] == ["search"]:
            query = " ".join(" ".join(argv[1:]).lower().split())
            if not query:
                print("Try bro search release notes for Halfpipe", file=sys.stderr)
                return 64
            example = None
            for item in history(root):
                line = search_notes(item["rows"], query)
                if line:
                    print(f"{item['tag'][1:]}   {line}")
                    example = example or item["tag"][1:]
            if example:
                print(f"Read the full notes with bro what changed in {example}")
            else:
                print("No matching release notes. Try fewer words or say bro show release history.")
            return 0
        if argv in (["history"], ["list"]):
            import textwrap
            print("BrOS release history   ·   bro what changed in 2026.12.0")
            for item in history(root):
                preview = textwrap.shorten(item["preview"], width=60, placeholder="…")
                print(f"{item['tag'][1:]}   {preview or 'Notes unavailable'}")
            return 0
        if argv[:1] == ["between"]:
            if len(argv) != 4 or argv[2] != "and":
                print("Try bro what changed between 2026.12.4 and 2026.12.6", file=sys.stderr)
                return 64
            first, last = archive_tag(argv[1]), archive_tag(argv[3])
            blocks = comparison_blocks(root, first, last)
            if first == last:
                print(f"Both versions are BrOS {first[1:]}. There are no changes to show.")
            else:
                sys.stdout.write("\n".join(block["text"] for block in blocks))
            return 0
        if argv[:1] == ["since"]:
            if argv[1:] in (["last"], ["last", "update"], ["my", "last", "update"]):
                version = installed_version(root)
                sys.stdout.write(since(root, previous_version(root, version), version))
                return 0
            if len(argv) != 2:
                print("Try bro what changed since 2026.12.4", file=sys.stderr)
                return 64
            sys.stdout.write(since(root, argv[1], installed_version(root)))
            return 0
        if argv[:1] == ["in"]:
            argv = argv[1:] or [""]
        if len(argv) == 1:
            sys.stdout.write(release_text(root, argv[0]))
            return 0
        if argv:
            print("Usage: bro whats new [history | VERSION | search TOPIC | for TOPIC since VERSION | since VERSION | since last | between VERSION and VERSION]", file=sys.stderr)
            return 64
        sys.stdout.write("\n".join(block["text"] for block in installed_notes(root, installed_version(root))))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        if argv[:1] in (["since"], ["between"], ["for"]):
            print("Say bro show release history to see available releases.", file=sys.stderr)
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
