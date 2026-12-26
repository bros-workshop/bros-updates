"""Shared readers and argv templates for HyprBro Customize contracts 1 and 2."""
from __future__ import annotations

import json
import re
from functools import cached_property
from pathlib import Path

from . import env


def read_pages(directories: list[Path]) -> dict[str, tuple[dict, Path]]:
    """Read the first valid page of each ID, honoring directory priority."""
    pages = {}
    for directory in directories:
        for path in sorted(directory.glob("*.json")):
            page = env.read_json(path)
            if not isinstance(page, dict) or page.get("contract") not in (1, 2):
                continue
            page_id = page.get("id") or path.stem
            if isinstance(page_id, str) and isinstance(page.get("sections"), list):
                pages.setdefault(page_id, (page, path))
    return pages


def options(page: dict):
    for section in page["sections"]:
        if not isinstance(section, dict) or not isinstance(section.get("options"), list):
            continue
        yield from (opt for opt in section["options"]
                    if isinstance(opt, dict) and isinstance(opt.get("key"), str))


def borrowed(page: dict):
    """Settings another page owns, shown here: (section, page id, key). Their owner still reads and writes them."""
    for section in page.get("borrow") or []:
        for key in section.get("keys") or []:
            yield section, section["page"], key


class Places:
    """Which window and page shows each setting, as the page files say it."""

    def __init__(self, pages: dict):
        self.pages = pages

    def get(self, page_id: str, key: str | None = None):
        if page_id not in self.pages:
            raise ValueError(f"Unknown page {page_id!r}")
        page, path = self.pages[page_id]
        if key is None:
            return page, path
        for _, owner, name in borrowed(page):
            if key == f"{owner}.{name}":
                return self.get(owner, name)
        option = next((opt for opt in options(page) if opt["key"] == key), None)
        if option is None:
            raise ValueError(f"Unknown option {key!r} on {page_id}")
        return page, path, option

    def windows(self, page: dict):
        """Which window shows each setting of a page. A page, a section or a setting says `"window": "toggles"`."""
        for section in page["sections"]:
            for opt in options({"sections": [section]}):
                yield opt, opt.get("window") or section.get("window") or page.get("window", "studio")

    @cached_property
    def moved(self) -> dict:
        """(page id, key) -> the Toggles page that borrows it. A setting has one place, so it left its own page."""
        return {(owner, key): page_id for page_id, (page, _) in self.pages.items() if page.get("window") == "toggles"
                for _, owner, key in borrowed(page) if owner in self.pages}

    def place(self, page_id: str, key: str = "", wanted: str = "studio") -> tuple[str, str, str]:
        """Where a page or a setting is shown: (window, page id, key). Links to its old place end up here too.

        A page with settings in both windows opens in the wanted one.
        """
        page, _ = self.get(page_id)
        owner, _, name = (self.get(page_id, key)[2].get("see") or "" if key else "").partition(".")
        if owner.startswith("@"):
            return "toggles", owner[1:], ""
        # The page it names can be the one that borrows it: then this is the place.
        if owner in self.pages and (owner, name) != (page_id, key):
            return self.place(owner, name)
        if key:
            if (page_id, key) in self.moved:
                return "toggles", self.moved[page_id, key], f"{page_id}.{key}"
            own = {opt["key"]: window for opt, window in self.windows(page)}
            return own.get(key) or page.get("window") or "studio", page_id, key
        homes = [self.place(page_id, opt["key"]) for opt in options(page) if not opt.get("see")]
        homes += [(page.get("window") or "studio", page_id, "")] if page.get("borrow") else []
        own = [home for home in homes if home[1] == page_id]
        there = [home for home in own + homes if home[0] == wanted]
        at = (there or own or homes or [("studio", page_id, "")])[0]
        return (at[0], at[1], "") if at[1] == page_id else at


def field(obj, key: str) -> tuple[object, bool]:
    """Read a literal key or a dotted path, preserving explicit null values."""
    if isinstance(obj, dict) and key in obj:
        return obj[key], True
    for part in key.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None, False
        obj = obj[part]
    return obj, True


def expand_path(value: str) -> Path:
    return Path(value.replace("{root}", str(env.ROOT))).expanduser()


def resolve_image(image: str, page_dir: Path | None, page_id: str) -> str | None:
    """Resolve previews shipped next to a page, at the plugin root, or in installed data."""
    path = expand_path(image)
    if path.is_absolute():
        candidates = [path]
    else:
        candidates = [base / path for base in [page_dir, *page_dir.parents[:2]]] if page_dir else []
        candidates.append(env.data_home() / "hyprbro" / "customize" / page_id / path.name)
    return next((str(p.resolve()) for p in candidates if p.is_file()), None)


def substitute(argv: list, key: str, value, paths: list[str] | None = None) -> list[str]:
    """Fill argv in a single pass so user text is never interpreted as a template."""
    encoded = json.dumps(value, allow_nan=False)
    if isinstance(value, str):
        raw = value
    elif isinstance(value, float) and value.is_integer():
        raw = str(int(value))
    else:
        raw = encoded
    tokens = {"key": key, "json": encoded, "value": raw}
    result = []
    for arg in argv:
        if arg == "{paths}" and paths is not None:
            result.extend(paths)
        else:
            result.append(re.sub(r"\{(key|json|value)\}", lambda match: tokens[match[1]], str(arg)))
    return result
