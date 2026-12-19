"""Shared readers and argv templates for HyprBro Customize contracts 1 and 2."""
from __future__ import annotations

import json
import re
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
