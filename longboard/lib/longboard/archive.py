"""Shareable decks: one `.deck` file = a gzip'd tar holding <name>/deck.json (extends flattened, no
user overrides), the wallpaper, the preview card and a MANIFEST.json with sha256 sums.
Import is strict: regular files only, fixed file names, size limits, checksums, schema validation."""
import hashlib
import io
import json
import shutil
import tarfile
import time
from pathlib import Path

from . import deck as deckmod, env, schema

FORMAT = "hyprbro-deck"
WALL_EXT = (".jpg", ".jpeg", ".png", ".webp", ".jxl")
MAX_DECK_JSON = 256 * 1024
MAX_IMAGE = 64 * 1024 * 1024
MAX_TOTAL = 160 * 1024 * 1024


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def portable_deck(name: str) -> tuple[dict, Path | None, Path | None]:
    """Flattened deck (no overrides) + wallpaper file + preview file."""
    full = deckmod.resolve(name, use_overrides=False)
    src_dir = Path(full["_resolved"]["dir"])
    links = deckmod.chain(name)
    out: dict = {}
    for _n, _p, d, _o, raw in links:
        out = deckmod.merge_authored(out, deckmod._abs_paths(raw, d))
    out.pop("extends", None)
    out["name"] = name
    out["schema_version"] = 1
    wp = full.get("wallpaper") or ""
    wall = Path(wp) if wp and Path(wp).is_file() else None
    if wall is not None:
        out["wallpaper"] = "wallpaper" + wall.suffix.lower()
    else:
        out.pop("wallpaper", None)
    prev = None
    for cand in (src_dir / name / "preview.webp", src_dir / "preview.webp"):
        if cand.is_file():
            prev = cand
            break
    return out, wall, prev


def export(name: str, dest: Path) -> Path:
    name = deckmod.canonical(name)
    body, wall, prev = portable_deck(name)
    files: dict[str, bytes] = {"deck.json": (json.dumps(body, indent=2) + "\n").encode()}
    if wall:
        files[body["wallpaper"]] = wall.read_bytes()
    if prev:
        files["preview.webp"] = prev.read_bytes()
    manifest = {"format": FORMAT, "version": 1, "name": name, "exported": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "files": {k: _sha(v) for k, v in files.items()}}
    files["MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    if dest.is_dir():
        dest = dest / f"{name}.deck"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name("." + dest.name + ".tmp")
    with tarfile.open(tmp, "w:gz") as tf:
        for fname in ["MANIFEST.json", "deck.json"] + sorted(k for k in files if k not in ("MANIFEST.json", "deck.json")):
            ti = tarfile.TarInfo(f"{name}/{fname}")
            ti.size = len(files[fname])
            ti.mtime = int(time.time())
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(files[fname]))
    tmp.replace(dest)
    return dest


class ImportError_(Exception):
    pass


def read(path: Path) -> tuple[str, dict[str, bytes]]:
    """Read and verify a .deck file without writing anything. -> (deck name, {filename: bytes})."""
    try:
        tf = tarfile.open(path, "r:*")
    except (tarfile.TarError, OSError) as e:
        raise ImportError_(f"{path}: not a .deck archive ({e})") from None
    files: dict[str, bytes] = {}
    top = None
    total = 0
    with tf:
        for m in tf:
            parts = m.name.split("/")
            if m.isdir() and len(parts) == 1:
                continue
            if not m.isreg():
                raise ImportError_(f"refusing {m.name!r}: only regular files are allowed")
            if len(parts) != 2 or not parts[0] or parts[0].startswith(".") or not parts[1]:
                raise ImportError_(f"refusing {m.name!r}: unexpected path")
            if top is None:
                top = parts[0]
            elif parts[0] != top:
                raise ImportError_("refusing archive with more than one top-level directory")
            fname = parts[1]
            allowed = fname in ("deck.json", "MANIFEST.json", "preview.webp") or \
                (fname.startswith("wallpaper") and Path(fname).suffix.lower() in WALL_EXT and fname.count(".") == 1)
            if not allowed:
                raise ImportError_(f"refusing unexpected file {fname!r}")
            limit = MAX_DECK_JSON if fname.endswith(".json") else MAX_IMAGE
            if m.size > limit:
                raise ImportError_(f"{fname} is too large ({m.size} bytes)")
            total += m.size
            if total > MAX_TOTAL:
                raise ImportError_("archive too large")
            f = tf.extractfile(m)
            data = f.read(limit + 1) if f else b""
            if len(data) != m.size:
                raise ImportError_(f"{fname}: truncated")
            files[fname] = data
    if not top or "deck.json" not in files:
        raise ImportError_("no deck.json in archive")
    if "MANIFEST.json" in files:
        try:
            man = json.loads(files["MANIFEST.json"])
        except json.JSONDecodeError:
            raise ImportError_("MANIFEST.json is not JSON") from None
        if man.get("format") != FORMAT:
            raise ImportError_("not a HyprBro deck (MANIFEST format)")
        for fname, sha in (man.get("files") or {}).items():
            if fname in files and _sha(files[fname]) != sha:
                raise ImportError_(f"{fname}: checksum mismatch")
    return top, files


def import_(path: Path, as_name: str | None = None, force: bool = False) -> tuple[str, Path, list[str]]:
    top, files = read(path)
    try:
        body = json.loads(files["deck.json"])
    except json.JSONDecodeError as e:
        raise ImportError_(f"deck.json: {e}") from None
    if not isinstance(body, dict):
        raise ImportError_("deck.json must be an object")
    name = as_name or body.get("name") or top
    errs = schema.validate({"name": name})
    if errs:
        raise ImportError_(f"bad deck name {name!r}")
    body["name"] = name
    wp = body.get("wallpaper")
    if wp is not None:
        if not isinstance(wp, str) or "/" in wp or wp not in files:
            raise ImportError_("wallpaper must name a file inside the archive")
    if isinstance(body.get("extends"), str):
        try:
            deckmod.find(body["extends"])
        except deckmod.DeckError:
            raise ImportError_(f"deck extends {body['extends']!r}, which is not installed") from None
    errs = schema.validate(deckmod.strip_nulls({k: v for k, v in body.items() if k != "extends"}))
    if errs:
        raise ImportError_("deck.json does not validate:\n  " + "\n  ".join(errs))
    dest = env.user_decks_dir() / name
    if dest.exists() and not force:
        raise ImportError_(f"a user deck {name!r} already exists (use --as NEW or --force)")
    stage = env.user_decks_dir() / f".import-{name}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    for fname, data in files.items():
        if fname == "deck.json":
            data = (json.dumps(body, indent=2) + "\n").encode()
        (stage / fname).write_bytes(data)
    if dest.exists():
        shutil.rmtree(dest)
    stage.rename(dest)
    errors, warnings = deckmod.lint(name)
    if errors:
        shutil.rmtree(dest)
        raise ImportError_("deck does not lint:\n  " + "\n  ".join(errors))
    return name, dest, warnings
