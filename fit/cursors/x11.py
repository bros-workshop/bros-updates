"""Keep XCursor files of one pointer only: the one in use, in the theme HyprBro-X11.

Every pointer Fit draws is stored once, as Hyprcursor files. The house libXcursor and libwayland-cursor
(fit/pointer-libs) read those too. Programs with a pointer reader of their own (Steam, Flatpaks, Qt in an X11
window), and every program while the house libraries are missing, want XCursor files. Each theme inherits
HyprBro-X11, so whatever name such a program knows, it finds the pointer in use here. This has to follow the
pointer, so it holds little: every frame at the size X11 apps ask for, and the first one at the larger sizes.
"""
import os
import re
import shutil
import struct
import sys
import zipfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import naming  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import theme_cache  # noqa: E402

STAMP = ".hyprbro-fit-stamp"
IMAGE = 0xFFFD0002


def in_use():
    """The pointer theme apps are told to use (toolkit/fitapply.py writes it), "" when Fit does not manage it."""
    try:
        found = re.search(r"^Inherits=([^,\s]+)", (Path.home() / ".icons/default/index.theme").read_text(), re.M)
    except OSError:
        return ""
    return found[1] if found else ""


def read(hlc):
    """-> (names, [(size, x, y, delay, PNG bytes)]) of one Hyprcursor file that Fit drew."""
    with zipfile.ZipFile(hlc) as z:
        meta = z.read("meta.hl").decode()
        spots = {int(size): (int(x), int(y)) for size, x, y in re.findall(r"^# xcursor (\d+) (\d+) (\d+)$", meta, re.M)}
        names = [Path(hlc).stem, *re.findall(r"^define_override = (\S+)$", meta, re.M)]
        return names, [(int(size), *spots[int(size)], int(delay or 0), z.read(fn)) for size, fn, delay in
                       re.findall(r"^define_size = (\d+), ([^,\s]+)(?:, (\d+))?$", meta, re.M)]


def xcursor(frames):
    """An XCursor file, the same bytes xcursorgen writes. frames: [(size, x, y, delay, PNG bytes)]"""
    import io
    from PIL import Image
    toc, images, at = [], [], 16 + 12 * len(frames)
    for size, x, y, delay, png in frames:
        with Image.open(io.BytesIO(png)) as image:
            # XCursor takes premultiplied BGRA. Pillow can pack it directly without starting NumPy.
            pixels = image.convert("RGBA").convert("RGBa").tobytes("raw", "BGRa")
            images.append(struct.pack("<9I", 36, IMAGE, size, 1, image.width, image.height, x, y, delay or 50) + pixels)
        toc.append(struct.pack("<3I", IMAGE, size, at))
        at += len(images[-1])
    return b"".join([b"Xcur", struct.pack("<3I", 16, 0x10000, len(frames)), *toc, *images])


def write(theme, folder):
    """Write the XCursor files of a theme Fit drew."""
    size, folder = naming.read_record(theme)["size"], Path(folder)
    folder.mkdir()
    for hlc in sorted(Path(theme, "hyprcursors").glob("*.hlc")):
        names, frames = read(hlc)
        seen, keep = set(), []
        for frame in frames:
            if frame[0] == size:
                keep.append(frame)
            elif frame[0] <= 2 * size and frame[0] not in seen:
                keep.append((*frame[:3], 0, frame[4]))
            seen.add(frame[0])
        with open(folder / names[0], "wb") as f:
            f.write(xcursor(keep))
            os.fdatasync(f.fileno())
        for alias in names[1:]:
            (folder / alias).symlink_to(names[0])


def sync(icons):
    """Make HyprBro-X11 hold the pointer in use. -> True when it had to change."""
    name, dest = in_use(), Path(icons) / naming.X11_THEME
    theme = Path(icons) / name
    try:
        ours = bool(name and naming.read_record(theme))
        want = name + " " + (theme / STAMP).read_text().strip() if ours else name
        have = (dest / STAMP).read_text().strip() if (dest / STAMP).exists() else None
    except OSError:
        return False
    if not name or (have is None and os.path.lexists(dest)):
        return False
    if have == want and (dest / "index.theme").is_file() and (not ours or (dest / "cursors/default").is_file()):
        return False
    stage, old = Path(str(dest) + ".hyprbro-new"), Path(str(dest) + ".hyprbro-old")
    for left in (stage, old):
        if left.exists():
            shutil.rmtree(left)
    stage.mkdir(parents=True)
    try:
        # A theme that is not Fit's has XCursor files of its own.
        if ours:
            os.utime(theme)   # tidy.py drops the longest unused pointers first
            write(theme, stage / "cursors")
            if not (stage / "cursors/default").is_file() or name + " " + (theme / STAMP).read_text().strip() != want:
                return False  # another ride changed this same name's colors while we were writing
        if in_use() != name:
            return False
        (stage / "index.theme").write_text("[Icon Theme]\nName=%s\nComment=The pointer in use, for X11 apps\nHidden=true\n"
                                           "Inherits=%s\n" % (naming.X11_THEME, "Adwaita" if ours or name == naming.X11_THEME else name))
        (stage / STAMP).write_text(want + "\n")
        if dest.exists():
            theme_cache.exchange(stage, dest)
        else:
            stage.rename(dest)
    except FileNotFoundError:   # a ride moved the theme; the tidy after it comes here again
        return False
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return True
