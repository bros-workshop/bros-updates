"""Release display names from metadata in the signed release tree."""
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
RELEASE_TAG = re.compile(r"v(20[0-9]{2})\.(1[0-2]|[1-9])\.(0|[1-9][0-9]{0,5})")
DISPLAY_NAMES_FILE = "core/update/display-names.json"
DISPLAY_NAMES_LIMIT = 16 * 1024


def release_tag(value):
    tag = value if value.startswith("v") else f"v{value}"
    if not RELEASE_TAG.fullmatch(tag):
        raise ValueError(f"Invalid BrOS release version {value!r}")
    return tag


def _unique_names(pairs):
    names = dict(pairs)
    if len(names) != len(pairs):
        raise ValueError("Release display names contain a duplicate tag.")
    return names


def _valid_name(name):
    return (isinstance(name, str) and 1 <= len(name) <= 64 and name == name.strip()
            and name.isprintable())


def parse_display_names(text):
    data = text.encode("utf-8") if isinstance(text, str) else text
    if len(data) > DISPLAY_NAMES_LIMIT:
        raise ValueError("Release display names exceed 16 KiB.")
    try:
        names = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_names)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Release display names must be UTF-8 JSON.") from error
    if not isinstance(names, dict):
        raise ValueError("Release display names must map tags to names.")
    for tag, name in names.items():
        if not RELEASE_TAG.fullmatch(tag) or not _valid_name(name):
            raise ValueError(f"Invalid release display name for {tag!r}.")
    return names


def load_display_names(root):
    path = root / DISPLAY_NAMES_FILE
    try:
        with path.open("rb") as stream:
            return parse_display_names(stream.read(DISPLAY_NAMES_LIMIT + 1))
    except FileNotFoundError:
        # Older releases have no separate name data.
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error


def display_name(version, names):
    tag = release_tag(version)
    return names.get(tag, tag[1:])


def format_release(tag, name=None):
    """Keep the canonical spelling, showing an alias alongside it if set."""
    if _valid_name(name) and name != tag.removeprefix("v"):
        return f"{name} ({tag})"
    return tag


def notes_heading(version, names):
    tag = release_tag(version)
    name = display_name(tag, names)
    return f"BrOS {format_release(tag, name) if name != tag[1:] else name}"


if __name__ == "__main__":
    try:
        print(display_name(sys.argv[1], load_display_names(ROOT)))
    except (IndexError, ValueError) as error:
        sys.exit(str(error))
