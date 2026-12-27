"""The wallpaper store: every picture HyprBro hands to something long-lived (Noctalia, Kickflip, the lock screen,
wallpapers.json, the resolved deck) is a copy here, named by its content, so it outlives the place it came from.

Why: a deck's pictures live inside one release (~/.local/lib/hyprbro/release/<commit>/longboard/decks/...), and
`bro release` keeps only the current and the previous one; after two updates those paths die and the desktop
shows nothing or a stale panel. User pictures move and get renamed too.

    ~/.local/share/hyprbro/wallpapers/
      files/<h>.<ext>              the picture itself (reflink copy on btrfs/xfs: no extra space; else a copy)
      display/<h>-<W>x<H>.jpg      output-sized copies (Noctalia decodes a 4K panel in ~190 ms, a 1080p one in ~32)
      thumbs/<h>/thumb.jpg         640x360 cover crop for pickers (Customize tiles, the GTK window)
      cards/<id>/thumb.jpg         a set as one card: its panels side by side + a cube corner
      index.json                   source path -> content hash (keyed by size, mtime, inode: no re-hashing)

<h> = the first 16 hex digits of the SHA-256 of the file. Nothing here is ever rewritten in place, so a path handed
out once stays valid until `bro wallpaper tidy` (which keeps everything any state file names).
Images: PIL when present, else GdkPixbuf, else ImageMagick; without any of them, thumbs/display copies are skipped
(pickers then scale the originals)."""
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import env

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".jxl", ".bmp", ".gif", ".tif", ".tiff"}
THUMB = (640, 360)
FICLONE = 0x40049409


def root() -> Path:
    # Tidy must never judge personal pictures by the references in a one-off Deck.
    if os.environ.get("BROS_HOUSE"):
        return env.state_dir() / "wallpapers"
    return env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro" / "wallpapers"


def is_image(p: Path) -> bool:
    return p.suffix.lower() in EXTS and p.is_file()


def in_store(p) -> bool:
    try:
        return Path(os.path.realpath(str(p))).is_relative_to(os.path.realpath(str(root())))
    except (OSError, ValueError):
        return False


# --------------------------------------------------------------------------------------------- index
class _Index:
    def __init__(self):
        self.path = root() / "index.json"
        self.data = None
        self.dirty = False

    def load(self) -> dict:
        if self.data is None:
            try:
                d = json.loads(self.path.read_text())
                self.data = d if isinstance(d, dict) and d.get("version") == 1 else None
            except (OSError, ValueError):
                self.data = None
            if self.data is None:
                self.data = {"version": 1, "sources": {}, "meta": {}}
        return self.data

    def save(self) -> None:
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_name(".index.lock"), "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            # merge with what another process wrote meanwhile (the daemon and the CLI share the store)
            try:
                disk = json.loads(self.path.read_text())
                if isinstance(disk, dict) and disk.get("version") == 1:
                    for k in ("sources", "meta"):
                        disk.setdefault(k, {}).update(self.data.get(k, {}))
                    self.data = disk
            except (OSError, ValueError):
                pass
            # Drop obsolete snapshot cache keys. A cache miss rehashes the current file.
            sources = self.data["sources"]
            for key in tuple(sources):
                if env.published_path(key) != key:
                    del sources[key]
            env.atomic_write(self.path, json.dumps(self.data, indent=1, sort_keys=True) + "\n")
        self.dirty = False


_IDX = _Index()


def _reset() -> None:       # tests switch HOME between cases
    global _IDX
    _IDX = _Index()


def digest(src) -> str:
    """16-hex content hash of a file (cached by realpath + size + mtime + inode)."""
    rp = os.path.realpath(str(src))
    st = os.stat(rp)
    key = [st.st_size, st.st_mtime_ns, st.st_ino]
    d = _IDX.load()
    source_key = env.published_path(rp)
    hit = d["sources"].get(source_key)
    if hit and hit.get("k") == key:
        return hit["h"]
    if in_store(rp) and Path(rp).parent.name == "files":
        h = Path(rp).stem                       # a store file is named by its hash
    else:
        hs = hashlib.sha256()
        with open(rp, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                hs.update(chunk)
        h = hs.hexdigest()[:16]
    d["sources"][source_key] = {"h": h, "k": key}
    _IDX.dirty = True
    return h


def _clone(src: str, dst: Path) -> None:
    tmp = dst.with_name(f".{dst.name}.tmp{os.getpid()}")
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        try:
            fcntl.ioctl(fo.fileno(), FICLONE, fi.fileno())      # btrfs/xfs: shares the blocks
        except OSError:
            shutil.copyfileobj(fi, fo, 1 << 20)
    os.chmod(tmp, 0o644)
    os.replace(tmp, dst)


def put(src) -> Path:
    """The store copy of `src` (made once). Raises OSError when src is missing."""
    src = str(src)
    if in_store(src):
        return Path(src)
    h = digest(src)
    ext = Path(src).suffix.lower() or ".img"
    dst = root() / "files" / f"{h}{ext}"
    if not dst.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        _clone(os.path.realpath(src), dst)
    return dst


def stable(path) -> str:
    """put() that never fails: the store path, or the original when it can't be stored (missing, unreadable)."""
    if not path:
        return path
    try:
        return str(put(path))
    except OSError:
        return str(path)


def stabilize_deck(d: dict) -> dict:
    """The resolved deck with every wallpaper path pointing into the store; the originals are kept in
    _resolved.wallpaper_sources {store path: original} (pickers show names and folders from it)."""
    srcs = {}

    def m(p):
        if not isinstance(p, str) or not p:
            return p
        s = stable(p)
        if s != p:
            srcs[s] = env.published_path(p)
        return env.published_path(s)

    d["wallpaper"] = m(d.get("wallpaper"))
    ws = d.get("wallpapers")
    if isinstance(ws, dict):
        for k in ("continuation", "variants", "active"):
            if isinstance(ws.get(k), list):
                ws[k] = [m(x) for x in ws[k]]
    lock = d.get("bouncer")
    if isinstance(lock, dict) and lock.get("wallpaper"):
        lock["wallpaper"] = m(lock["wallpaper"])
    resolved = d.get("_resolved")
    if isinstance(resolved, dict):
        for key in ("source", "dir"):
            if resolved.get(key):
                resolved[key] = env.published_path(resolved[key])
        if srcs:
            resolved["wallpaper_sources"] = srcs
    flush()
    return d


def flush() -> None:
    _IDX.save()


# --------------------------------------------------------------------------------------------- images
def image_size(src) -> tuple[int, int] | None:
    h = digest(src)
    meta = _IDX.load()["meta"].get(h)
    if meta and meta.get("w"):
        return meta["w"], meta["h"]
    wh = _probe(str(src))
    if wh:
        _IDX.load()["meta"][h] = {"w": wh[0], "h": wh[1]}
        _IDX.dirty = True
    return wh


def _probe(src: str) -> tuple[int, int] | None:
    try:
        from PIL import Image
        with Image.open(src) as im:
            return im.size
    except ImportError:
        pass
    except OSError:
        return None
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(src)
        return (w, h) if w else None
    except Exception:
        return None


def cover(src: str, dst: Path, size: tuple[int, int], quality: int = 90, upscale: bool = False) -> bool:
    """Cover-scale src to exactly `size` (keeps the aspect, crops the middle) -> dst JPEG. PIL, else GdkPixbuf,
    else ImageMagick. False when none works, or when src is not bigger than size and upscale is off."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.tmp{os.getpid()}")
    W, H = size
    try:
        from PIL import Image
        im = Image.open(src)
        if not upscale and im.width <= W and im.height <= H:
            return False
        f = max(W / im.width, H / im.height)
        if f < 0.5 and im.format == "JPEG":
            im.draft("RGB", (round(im.width * f), round(im.height * f)))   # decode at 1/2..1/8: 10x faster thumbs
            f = max(W / im.width, H / im.height)
        im = im.convert("RGB")
        im = im.resize((max(W, round(im.width * f)), max(H, round(im.height * f))), Image.LANCZOS)
        l, t = (im.width - W) // 2, (im.height - H) // 2
        im.crop((l, t, l + W, t + H)).save(tmp, "JPEG", quality=quality, subsampling=0, optimize=True)
        os.replace(tmp, dst)
        return True
    except ImportError:
        pass
    except OSError:
        return False
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        pb = GdkPixbuf.Pixbuf.new_from_file(src)
        if not upscale and pb.get_width() <= W and pb.get_height() <= H:
            return False
        f = max(W / pb.get_width(), H / pb.get_height())
        sw, sh = max(W, round(pb.get_width() * f)), max(H, round(pb.get_height() * f))
        pb = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.HYPER)
        pb = pb.new_subpixbuf((sw - W) // 2, (sh - H) // 2, W, H)
        pb.savev(str(tmp), "jpeg", ["quality"], [str(quality)])
        os.replace(tmp, dst)
        return True
    except (ImportError, ValueError):
        pass
    except Exception:  # GLib.Error
        return False
    mg = shutil.which("magick")
    if mg:
        r = subprocess.run([mg, src, "-resize", f"{W}x{H}^", "-gravity", "center", "-extent", f"{W}x{H}",
                            "-quality", str(quality), str(tmp)], capture_output=True, timeout=60)
        if r.returncode == 0:
            os.replace(tmp, dst)
            return True
    return False


def thumb(src, make: bool = True) -> Path | None:
    """thumbs/<h>/thumb.jpg (one directory per picture: the Customize contract finds images as {dir}/thumb.jpg)."""
    try:
        h = digest(src)
    except OSError:
        return None
    dst = root() / "thumbs" / h / "thumb.jpg"
    if dst.is_file():
        return dst
    if make and cover(os.path.realpath(str(src)), dst, THUMB, quality=86, upscale=True):
        return dst
    return None


def display(src, size: tuple[int, int]) -> Path | None:
    """display/<h>-<W>x<H>.jpg, or None when src is not bigger than the output (use the original)."""
    try:
        h = digest(src)
    except OSError:
        return None
    dst = root() / "display" / f"{h}-{size[0]}x{size[1]}.jpg"
    if dst.is_file():
        return dst
    return dst if cover(os.path.realpath(str(src)), dst, size, quality=92) else None


def card(card_id: str, panels: list[str], make: bool = True, gap: int = 0) -> Path | None:
    """A set as one 640x360 card: the panels side by side at their true aspect across the top (a continuation
    reads as one long scene), and below it the cube corner where panel 1 meets panel 2, the way Kickflip turns
    from one desktop to the next, with the shared edge in the rainbow. PIL only; None without it."""
    key = hashlib.sha256(("|".join(digest(p) for p in panels) + f"|{gap}").encode()).hexdigest()[:12]
    dst = root() / "cards" / f"{card_id}-{key}" / "thumb.jpg"
    if dst.is_file() or not make:
        return dst if dst.is_file() else None
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return None
    W, H = THUMB
    try:
        ims = [Image.open(os.path.realpath(p)) for p in panels[:4]]
    except OSError:
        return None

    def fit(im, w, h):
        im.draft("RGB", (w * 2, h * 2))
        im = im.convert("RGB")
        f = max(w / im.width, h / im.height)
        r = im.resize((max(w, round(im.width * f)), max(h, round(im.height * f))), Image.LANCZOS)
        l, t = (r.width - w) // 2, (r.height - h) // 2
        return r.crop((l, t, l + w, t + h))

    bg = Image.new("RGB", (W, H), (7, 8, 13))
    shade = Image.linear_gradient("L").resize((W, H)).point(lambda v: 34 - v // 9)
    bg.paste((24, 26, 40), (0, 0), shade)
    n = len(ims)
    sw = (W - gap * (n - 1)) // n
    sh_ = round(sw * 9 / 16)
    for i, im in enumerate(ims):
        bg.paste(fit(im, sw, sh_), (i * (sw + gap), 0))
    # the cube corner: two faces meeting at the near vertical edge, top edges rising away from it
    fw, fh, k = 172, 112, 0.30
    lift = round(fw * k)
    faces = [fit(ims[0], fw, fh), fit(ims[1] if n > 1 else ims[0], fw, fh)]
    left = faces[0].transform((fw, fh + lift), Image.AFFINE, (1, 0, 0, -k, 1, 0), Image.BICUBIC)
    right = faces[1].transform((fw, fh + lift), Image.AFFINE, (1, 0, 0, k, 1, -k * fw), Image.BICUBIC)
    right = Image.blend(right, Image.new("RGB", right.size, (0, 0, 0)), 0.30)     # the face turning away is darker
    ml = Image.new("L", left.size, 0)
    ImageDraw.Draw(ml).polygon([(0, 0), (fw, lift), (fw, lift + fh), (0, fh)], fill=255)
    mr = Image.new("L", right.size, 0)
    ImageDraw.Draw(mr).polygon([(0, lift), (fw, 0), (fw, fh), (0, lift + fh)], fill=255)
    cx = (W - 2 * fw) // 2
    cy = sh_ + lift + (H - sh_ - fh - 2 * lift) // 2 + 2
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).polygon([(cx, cy), (cx + fw, cy + lift), (cx + 2 * fw, cy), (cx + 2 * fw, cy + fh),
                                  (cx + fw, cy + lift + fh), (cx, cy + fh)], fill=255)
    bg.paste((70, 190, 255), (0, 0), glow.filter(ImageFilter.GaussianBlur(14)).point(lambda v: v // 3))
    bg.paste(left, (cx, cy), ml)
    bg.paste(right, (cx + fw, cy), mr)
    # the top face: smoked glass, so it reads as a cube (a convex corner) and not an open book
    top = [(cx, cy), (cx + fw, cy - lift), (cx + 2 * fw, cy), (cx + fw, cy + lift)]
    tm = Image.new("L", (W, H), 0)
    ImageDraw.Draw(tm).polygon(top, fill=150)
    bg.paste((26, 30, 46), (0, 0), tm)
    sheen = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sheen).polygon([(cx + fw * 0.35, cy - lift * 0.35), (cx + fw, cy - lift), (cx + fw * 1.25, cy - lift * 0.75),
                                   (cx + fw * 0.6, cy - lift * 0.1)], fill=60)
    bg.paste((150, 200, 255), (0, 0), sheen.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(bg)
    d.line(top + [top[0]], fill=(150, 175, 230), width=1)
    rainbow = [(255, 69, 69), (255, 146, 43), (255, 223, 68), (69, 218, 114), (56, 217, 222), (81, 133, 255), (182, 105, 255)]
    for i, c in enumerate(rainbow):           # the shared edge, like Kickflip's edge glow
        y0 = cy + lift + i * fh / len(rainbow)
        d.line([(cx + fw, y0), (cx + fw, y0 + fh / len(rainbow))], fill=c, width=3)
    d.line([(cx, cy), (cx + fw, cy + lift), (cx + 2 * fw, cy)], fill=(210, 228, 255), width=1)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.tmp{os.getpid()}")
    bg.save(tmp, "JPEG", quality=88, subsampling=0, optimize=True)
    os.replace(tmp, dst)
    return dst


# --------------------------------------------------------------------------------------------- tidy
def referenced() -> set[str]:
    """Store paths any state names (the resolved deck, wallpapers.json, overrides, deleted decks, Noctalia's
    baseline + settings)."""
    out = set()
    files = [env.deck_file(), env.state_dir() / "wallpapers.json", env.overrides_file(),
             env.noctalia_config_dir() / "hyprbro.toml",
             Path(os.getenv("NOCTALIA_STATE_HOME") or env.xdg("XDG_STATE_HOME", ".local/state")) / "noctalia/settings.toml",
             *(env.state_dir() / "longboard" / "deleted").glob("*/about.json")]
    r = str(root())
    for f in files:
        try:
            text = f.read_text()
        except OSError:
            continue
        i = text.find(r)
        while i >= 0:
            j = i
            while j < len(text) and text[j] not in "\"'\n ,]":
                j += 1
            out.add(text[i:j])
            i = text.find(r, j)
    return out


def tidy(keep_hashes: set[str], dry_run: bool = False) -> list[Path]:
    """Remove store files/display copies whose hash nothing references (thumbs/cards are tiny and kept)."""
    keep = set(keep_hashes)
    for p in referenced():
        keep.add(Path(p).name.split("-")[0].split(".")[0])
    gone = []
    for sub in ("files", "display"):
        d = root() / sub
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if f.name.split("-")[0].split(".")[0] not in keep:
                gone.append(f)
                if not dry_run:
                    f.unlink(missing_ok=True)
    return gone
