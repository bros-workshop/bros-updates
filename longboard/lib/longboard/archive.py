"""Shareable decks: one `.deck` file = a gzip'd tar holding <name>/deck.json (extends flattened, with what the
person changed on that deck), its pictures, the preview card and a MANIFEST.json with sha256 sums.
Import is strict: regular files only, fixed file names, size limits, checksums, schema validation, pictures that are
pictures, and no value that could name something outside the archive (`outside`). Export leaves out what import refuses.
Pictures travel without where, when and with what they were taken, and arrive without it too (photos.py)."""
import copy
import hashlib
import io
import json
import math
import os
import re
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path

from . import deck as deckmod, env, optin, owndecks, photos, schema

FORMAT = "hyprbro-deck"
WALL_EXT = (".jpg", ".jpeg", ".png", ".webp", ".jxl")
MAX_DECK_JSON = 256 * 1024
MAX_IMAGE = 64 * 1024 * 1024
MAX_TOTAL = 160 * 1024 * 1024
PICTURE = re.compile(rb"\xff\xd8\xff|\x89PNG\r\n\x1a\n|RIFF....WEBP|\xff\x0a|\0\0\0\x0cJXL ", re.S)
# A person's own on every deck, whoever made it: their fonts, and the size and hand of their pointer.
STAYS = deckmod.SYSTEM_FONTS | {"cursor.size", "cursor.pointer", "cursor.stance", "cursor.lean"}
# Words a person reads. Any other text in a deck is the name of something, so it has to look like one.
WORDS = {("title",), ("blurb",), ("author",), ("version",), ("tags",), ("bouncer", "slide_text")}
NAME = re.compile(r"[\w#][\w .,:+#%|()-]*")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def outside(body: dict, files) -> dict[tuple[str, ...], str]:
    """What a shared deck can't carry, by key: anything but plain names, words to read, and the pictures it brings."""
    bad: dict[tuple[str, ...], str] = {}

    def look(value, path: tuple[str, ...]):
        key = path[1:] if path[:1] == ("less_motion",) else path
        if isinstance(value, dict):
            for k, v in value.items():
                if NAME.fullmatch(k):
                    look(v, path + (k,))
                else:
                    bad[path + (k,)] = "is not a plain name"
        elif isinstance(value, list):
            for v in value:
                look(v, path)
        elif isinstance(value, float) and not math.isfinite(value):
            bad[path] = "is not a number"
        elif isinstance(value, str) and value:
            if key in (("wallpaper",), ("wallpapers", "continuation"), ("wallpapers", "variants"),
                       ("bouncer", "wallpaper")):
                if value not in files:
                    bad[path] = "must name a file inside the archive"
            elif key in WORDS:
                if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]|<[A-Za-z/!?]", value):
                    bad[path] = "is not plain text"
            elif not NAME.fullmatch(value):
                bad[path] = "must be a plain name"

    look(body, ())
    return bad


def changes(name: str) -> dict:
    """What the person changed on this deck. Their choices for every deck are about them, so those stay."""
    layer = copy.deepcopy(deckmod.sanitize_layer(deckmod.read_overrides()["decks"].get(name) or {}, name)[0])
    for key in ("name", "extends", "opt_in", *STAYS, *deckmod.passed_over(deckmod.read_overrides())):
        deckmod.unset_path(layer, key)
    return deckmod._abs_paths(layer, env.config_dir())


def portable_deck(name: str) -> tuple[dict, dict[str, Path], Path | None, list[str]]:
    """Flattened deck with the person's changes + its pictures by their name in the archive + preview file + the
    settings that stay here."""
    links = deckmod.chain(name)
    out: dict = {}
    for _n, _p, d, _o, raw in links:
        out = deckmod.merge_authored(out, deckmod._abs_paths(raw, d))
    out = deckmod.merge(out, changes(name))
    out.pop("extends", None)
    # Only the deck's own file can declare an opt-in, and without one such effects stay here.
    out.pop("opt_in", None)
    direct = optin.classes_of(links[-1][4])
    if direct:
        out["opt_in"] = links[-1][4]["opt_in"]
    optin.guard(out, direct, [])
    out["name"] = name
    out["schema_version"] = 1
    wp = out.get("wallpaper") or ""
    pics: dict[str, Path] = {}
    if wp and Path(wp).is_file():
        out["wallpaper"] = "wallpaper" + _ending(Path(wp))
        pics[out["wallpaper"]] = Path(wp)
    else:
        out.pop("wallpaper", None)
    sets = out.get("wallpapers")
    for mode in ("continuation", "variants"):
        if not isinstance(sets, dict) or not isinstance(sets.get(mode), list):
            continue
        names = []
        for p in (Path(x) for x in sets[mode] if isinstance(x, str) and Path(x).is_file()):
            fname = next((k for k, v in pics.items() if v == p), f"wallpaper-{len(pics) + 1}{_ending(p)}")
            pics[fname] = p
            names.append(fname)
        sets.pop(mode)
        if names:
            sets[mode] = names
    lock = out.get("bouncer")
    if isinstance(lock, dict) and isinstance(lock.get("wallpaper"), str):
        p = Path(lock.pop("wallpaper"))
        if p.is_file():
            lock["wallpaper"] = "wallpaper-lock" + _ending(p)
            pics[lock["wallpaper"]] = p
    left = list(outside(out, pics))
    for path in left:
        optin._delete(out, path)
    return out, pics, deckmod.picture(links[0][1], name), [".".join(path) for path in left]


def _fits(p: Path) -> bool:
    """An importer takes this picture as it is."""
    with p.open("rb") as f:
        return bool(PICTURE.match(f.read(16))) and p.suffix.lower() in WALL_EXT and p.stat().st_size <= MAX_IMAGE


def _ending(p: Path) -> str:
    return p.suffix.lower() if _fits(p) else ".jpg"


def _packed(p: Path) -> bytes:
    """A picture's bytes. One an importer would not take travels as a JPEG."""
    try:
        return photos.bare(p.read_bytes() if _fits(p) else _redrawn(p, "JPEG", quality=95, subsampling=0))
    except (OSError, ValueError) as e:
        raise deckmod.DeckError(f"{p.name} can't be read as a picture ({e})") from None


def _redrawn(p: Path, kind: str, **how) -> bytes:
    """A picture in another format, the same way up and in the same colors."""
    from PIL import Image, ImageOps
    out = io.BytesIO()
    with Image.open(p) as im:
        profile = im.info.get("icc_profile") or b""
        ImageOps.exif_transpose(im).convert("RGB").save(
            out, kind, icc_profile=profile if profile[16:20] == b"RGB " else None, **how)
    return out.getvalue()


def card(picture: Path) -> bytes:
    """An importer takes a Deck's picture under one name and in one format: preview.webp."""
    try:
        return photos.bare(picture.read_bytes() if picture.suffix == ".webp" else _redrawn(picture, "WEBP", quality=88))
    except (OSError, ValueError) as e:
        raise deckmod.DeckError(f"{picture.name} can't be read as a picture ({e})") from None


def export(name: str, dest: Path) -> tuple[Path, list[str]]:
    """-> (the file, the settings that stay here)."""
    name = deckmod.canonical(name)
    body, pics, prev, left = portable_deck(name)
    files: dict[str, bytes] = {"deck.json": (json.dumps(body, indent=2) + "\n").encode()}
    files.update({k: _packed(v) for k, v in pics.items()})
    if prev:
        files["preview.webp"] = card(prev)
    manifest = {"format": FORMAT, "version": 1, "name": name, "exported": datetime.now().astimezone().isoformat(timespec="seconds"),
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
    return dest, left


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
                (re.fullmatch(r"wallpaper[\w-]*\.\w+", fname) and Path(fname).suffix.lower() in WALL_EXT)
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
            if not fname.endswith(".json") and not PICTURE.match(data):
                raise ImportError_(f"{fname} is not a picture")
            files[fname] = data
    if not top or "deck.json" not in files:
        raise ImportError_("no deck.json in archive")
    if "MANIFEST.json" in files:
        try:
            man = json.loads(files["MANIFEST.json"])
        except (ValueError, RecursionError):
            raise ImportError_("MANIFEST.json is not JSON") from None
        if not isinstance(man, dict) or man.get("format") != FORMAT:
            raise ImportError_("not a HyprBro deck (MANIFEST format)")
        for fname, sha in (man.get("files") or {}).items():
            if fname in files and _sha(files[fname]) != sha:
                raise ImportError_(f"{fname}: checksum mismatch")
    return top, files


def _bare(files: dict[str, bytes]) -> dict[str, bytes]:
    """The same files, their pictures without where and when they were taken."""
    out = {}
    for fname, data in files.items():
        try:
            out[fname] = data if fname.endswith(".json") else photos.bare(data)
        except ValueError as e:
            raise ImportError_(f"{fname} can't be read as a picture ({e})") from None
    return out


def _same(folder: Path, files: dict[str, bytes]) -> bool:
    """This deck is already here, unchanged."""
    try:
        return _bare({k: (folder / k).read_bytes() for k in files if k != "MANIFEST.json"}) == \
            {k: v for k, v in files.items() if k != "MANIFEST.json"}
    except (OSError, ImportError_):
        return False


def _reserved(dest: Path) -> bool:
    """A directory import must never hide a single-file Deck or follow a link."""
    return dest.is_symlink() or dest.with_suffix(".json").exists(follow_symlinks=False)


def import_(path: Path, as_name: str | None = None, force: bool = False, *, confirm=None) -> tuple[str, Path, list[str]] | None:
    top, files = read(path)
    files = _bare(files)
    try:
        body = json.loads(files["deck.json"])
    except (ValueError, RecursionError) as e:
        raise ImportError_(f"deck.json: {e}") from None
    if not isinstance(body, dict):
        raise ImportError_("deck.json must be an object")
    title = body.get("title")
    if as_name and title and title == deckmod.ours(str(body.get("name"))):
        body["title"] = owndecks.title_of(as_name)
    name = as_name or body.get("name") or top
    errs = schema.validate({"name": name})
    if errs:
        raise ImportError_(f"bad deck name {name!r}")
    body["name"] = name
    for key, why in outside(body, files).items():
        raise ImportError_(f"{'.'.join(key)} {why}")
    if isinstance(body.get("extends"), str):
        try:
            deckmod.find(body["extends"])
        except deckmod.DeckError:
            raise ImportError_(f"deck extends {body['extends']!r}, which is not installed") from None
    errs = schema.validate(deckmod.strip_nulls({k: v for k, v in body.items() if k != "extends"}))
    if errs:
        raise ImportError_("deck.json does not validate:\n  " + "\n  ".join(errs))
    if as_name and not force:
        if ours := deckmod.ours(name):
            raise ImportError_(f"{ours} is a BrOS Deck. Give yours another name.")
        if (env.user_decks_dir() / name).exists():
            raise ImportError_(f"a user deck {name!r} already exists (use --as NEW or --force)")
    # A name that is taken gets a number: our deck, or the one already here, keeps its own.
    first, number = name, 1
    while True:
        dest = env.user_decks_dir() / name
        files["deck.json"] = (json.dumps(body, indent=2) + "\n").encode()
        if _reserved(dest):
            if as_name or force:
                raise ImportError_(f"A Deck or link already uses {name!r}. Choose another name.")
        elif force or not (deckmod.ours(name) or dest.exists()):
            break
        elif _same(dest, files):
            return name, dest, []
        number += 1
        name = f"{first[:36]}-{number}"
        body.update(name=name, title=f"{(title or first)[:56]} {number}")
    replacing = force and dest.exists()
    # Review the verified bytes we will publish, before creating even a staging folder.
    if confirm and not confirm(body, files):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".import-") as scratch:
        stage = Path(scratch) / name
        stage.mkdir()
        for fname, data in files.items():
            (stage / fname).write_bytes(data)
        try:
            errors, warnings = deckmod.lint_candidate(stage)
        except deckmod.DeckError as e:
            raise ImportError_(str(e)) from None
        if errors:
            raise ImportError_("deck does not lint:\n  " + "\n  ".join(errors))
        with deckmod.publishing("IMPORT"):
            if _reserved(dest) or (replacing and not (dest / "deck.json").is_file()):
                raise ImportError_(f"Another file now uses {name!r}. Open the Deck again.")
            # Exchange only complete Decks. The swap moves the old copy to the temporary folder.
            import ctypes
            rename = ctypes.CDLL(None, use_errno=True).renameat2
            mode = 2 if replacing else 1  # RENAME_EXCHANGE or RENAME_NOREPLACE
            if rename(-100, os.fsencode(stage), -100, os.fsencode(dest), mode):
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err), dest)
    return name, dest, warnings
