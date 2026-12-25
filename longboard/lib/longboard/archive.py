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


def portable_deck(name: str) -> tuple[dict, dict[str, Path], Path | None]:
    """Flattened deck (no overrides) + its pictures by their name in the archive + preview file."""
    full = deckmod.resolve(name, use_overrides=False)
    links = deckmod.chain(name)
    out: dict = {}
    for _n, _p, d, _o, raw in links:
        out = deckmod.merge_authored(out, deckmod._abs_paths(raw, d))
    out.pop("extends", None)
    out["name"] = name
    out["schema_version"] = 1
    wp = full.get("wallpaper") or ""
    pics: dict[str, Path] = {}
    if wp and Path(wp).is_file():
        out["wallpaper"] = "wallpaper" + Path(wp).suffix.lower()
        pics[out["wallpaper"]] = Path(wp)
    else:
        out.pop("wallpaper", None)
    sets = out.get("wallpapers")
    for mode in ("continuation", "variants"):
        if not isinstance(sets, dict) or not isinstance(sets.get(mode), list):
            continue
        names = []
        for p in (Path(x) for x in sets[mode] if isinstance(x, str) and Path(x).is_file()):
            fname = next((k for k, v in pics.items() if v == p), f"wallpaper-{len(pics) + 1}{p.suffix.lower()}")
            pics[fname] = p
            names.append(fname)
        sets.pop(mode)
        if names:
            sets[mode] = names
    return out, pics, deckmod.picture(links[0][1], name)


def card(picture: Path) -> bytes:
    """An importer takes a Deck's picture under one name and in one format: preview.webp."""
    if picture.suffix == ".webp":
        return picture.read_bytes()
    from PIL import Image
    out = io.BytesIO()
    Image.open(picture).save(out, "WEBP", quality=88)
    return out.getvalue()


def export(name: str, dest: Path) -> Path:
    name = deckmod.canonical(name)
    body, pics, prev = portable_deck(name)
    files: dict[str, bytes] = {"deck.json": (json.dumps(body, indent=2) + "\n").encode()}
    files.update({k: v.read_bytes() for k, v in pics.items()})
    if prev:
        files["preview.webp"] = card(prev)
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
    if not force and (ours := deckmod.ours(name)):
        raise ImportError_(f"{ours} is a BrOS Deck. Import yours under its own name: bro deck import FILE --as NAME")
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
