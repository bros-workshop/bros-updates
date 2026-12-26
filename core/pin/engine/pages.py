"""Turn a PDF into the page pictures a printer accepts. Poppler draws, this file packs.

PWG Raster (PWG 5102.4) and Apple Raster share one packing: a repeat count per
line, then runs of equal or different dots. Regular expressions do the counting.
"""
from dataclasses import dataclass
import re
import struct
import subprocess

# Four equal dots make a run. Counting shorter ones takes twice as long and saves nothing.
GRAY = re.compile(rb"(?s)(.)\1{3,127}|(?:(.)(?!\2\2\2)){1,128}")
COLOR = re.compile(rb"(?s)(...)\1{3,127}|(?:(...)(?!\2\2\2)){1,128}")


class Undrawable(Exception):
    """Poppler couldn't read or draw this document."""


@dataclass(frozen=True)
class Plan:
    kind: str            # image/pwg-raster or image/urf
    dpi: tuple           # across, down
    color: bool
    size: tuple          # sheet width and length in hundredths of a millimeter
    sides: str = "one-sided"
    back: str = "normal"
    quality: int = 0
    copies: int = 1

    @property
    def dots(self):
        return tuple(round(side * dpi / 2540) for side, dpi in zip(self.size, self.dpi))


def tool(source, *command, **options):
    """Run Poppler with the document alone: no network, no home, no other files."""
    return subprocess.Popen([
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
        "--ro-bind", "/etc/fonts", "/etc/fonts", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--chdir", "/tmp", "/usr/bin/prlimit", "--as=2147483648", "--", *command],
        stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **options)


def describe(source):
    """Page count and the first page's size in hundredths of a millimeter."""
    source.seek(0)
    with tool(source, "/usr/bin/pdfinfo", "/proc/self/fd/0") as proc:
        text = proc.communicate(timeout=60)[0]
    count = re.search(rb"(?m)^Pages:\s+(\d+)$", text)
    size = re.search(rb"(?m)^Page(?:\s+1)? size:\s+([\d.]+) x ([\d.]+) pts", text)
    if proc.returncode or not count or not size or not int(count[1]):
        raise Undrawable("Unreadable document")
    return int(count[1]), tuple(round(float(side) * 2540 / 72) for side in size.groups())


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise Undrawable("The page drawing stopped early")
    return data


def drawn(source, plan):
    """Yield every page as (dots across, dots down, bytes), one at a time."""
    source.seek(0)
    across, down = plan.dpi
    # Smoothed edges help at 300. At 600 a laser printer turns them into gray specks around the text.
    crisp = ("-aa", "no", "-aaVector", "no") if min(plan.dpi) >= 600 else ()
    with tool(source, "/usr/bin/pdftoppm", "-rx", str(across), "-ry", str(down), *crisp,
              *(() if plan.color else ("-gray",)), "/proc/self/fd/0") as proc:
        try:
            while mark := proc.stdout.readline(4):
                if mark != (b"P6\n" if plan.color else b"P5\n"):
                    raise Undrawable("Unexpected page drawing")
                w, h = map(int, proc.stdout.readline(32).split())
                if proc.stdout.readline(8) != b"255\n":
                    raise Undrawable("Unexpected page drawing")
                yield w, h, _read(proc.stdout, w * h * (3 if plan.color else 1))
        except BaseException:
            proc.kill()
            raise
    if proc.returncode:
        raise Undrawable("Couldn’t draw this document")


def turn(w, h, data, depth, how):
    """Rotate or mirror with slices, which C does. how: left, half, down or across."""
    if how == "left":
        out = bytearray(len(data))
        for part in range(depth):
            plane = data[part::depth]
            out[part::depth] = b"".join(plane[x::w] for x in range(w - 1, -1, -1))
        return h, w, bytes(out)
    line = w * depth
    rows = [data[at:at + line] for at in range(0, len(data), line)]
    if how in ("half", "across"):
        def flip(row):
            if depth == 1:
                return row[::-1]
            out = bytearray(line)
            for part in range(depth):
                out[part::depth] = row[part::depth][::-1]
            return bytes(out)
        rows = [flip(row) for row in rows]
    return w, h, b"".join(reversed(rows) if how in ("half", "down") else rows)


def fit(w, h, data, depth, plan):
    """Return lines that cover the sheet exactly, centered, with white where the page ends."""
    width, length = plan.dots
    if (w > h) != (width > length) and abs(w - width) > 8:
        w, h, data = turn(w, h, data, depth, "left")
    left, top = (width - w) // 2, (length - h) // 2
    blank, line = b"\xff" * (width * depth), w * depth
    for y in range(length):
        at = y - top
        if not 0 <= at < h:
            yield blank
            continue
        row = data[at * line:(at + 1) * line]
        if left > 0 or w < width:
            row = b"\xff" * (max(left, 0) * depth) + row
            row += blank[len(row):]
        yield row[-left * depth:][:width * depth] if left < 0 else row[:width * depth]


def pack(lines, depth):
    """Compress one page. Equal lines share one count, equal dots share another."""
    runs = COLOR if depth == 3 else GRAY
    out, last, times, packed = [], None, 0, b""

    def squeeze(row):
        parts = []
        for match in runs.finditer(row):
            size = (match.end() - match.start()) // depth
            if match[1] is not None:
                parts += (bytes([size - 1]), match[1])
            elif size == 1:
                parts += (b"\0", match[0])
            else:
                parts += (bytes([257 - size]), match[0])
        return b"".join(parts)

    for row in lines:
        if row == last and times < 256:
            times += 1
            continue
        if last is not None:
            out += (bytes([times - 1]), packed)
        if row != last:
            packed = squeeze(row)
        last, times = row, 1
    out += (bytes([times - 1]), packed)
    return b"".join(out)


def pwg(plan, number, total, back):
    """The 1,796-byte page header. Every field this leaves at zero is reserved or optional."""
    width, length = plan.dots
    depth = 3 if plan.color else 1
    head = bytearray(1796)

    def text(at, value):
        head[at:at + len(value)] = value

    def number_at(at, *values):
        struct.pack_into(f">{len(values)}I", head, at, *(value & 0xffffffff for value in values))

    text(0, b"PwgRaster")
    number_at(272, plan.sides != "one-sided", *plan.dpi)
    number_at(340, 1)  # One copy: a repeat is a repeated page.
    number_at(352, *(round(side * 72 / 2540) for side in plan.size))
    number_at(368, plan.sides == "two-sided-short-edge", width, length)
    number_at(384, 8, 8 * depth, width * depth, 0, 19 if plan.color else 18)
    number_at(420, depth)
    cross, feed = {"half": (-1, -1), "down": (1, -1), "across": (-1, 1)}.get(back, (1, 1))
    number_at(452, total, cross, feed, 0, 0, width, length, 0xffffff, plan.quality)
    return bytes(head)


def urf(plan, number, total, back):
    width, length = plan.dots
    duplex = {"two-sided-short-edge": 2, "two-sided-long-edge": 3}.get(plan.sides, 1)
    return struct.pack(">8B4xIII8x", 24 if plan.color else 8, 1 if plan.color else 0, duplex,
                       plan.quality or 4, 0, 0, 0, 0, width, length, plan.dpi[0])


def backside(plan):
    """How the second side must be turned so both sides read correctly when flipped."""
    short = plan.sides == "two-sided-short-edge"
    if plan.back == "flipped":
        return "across" if short else "down"
    if plan.back == "rotated" and not short or plan.back == "manual-tumble" and short:
        return "half"
    return ""


def stream(source, count, plan):
    """The whole job as blocks. Pages leave as they are drawn, so paper can start early."""
    apple = plan.kind == "image/urf"
    depth = 3 if plan.color else 1
    two = plan.sides != "one-sided"
    each = count + (count % 2 if two and plan.copies > 1 else 0)
    total = each * plan.copies if plan.copies > 1 else count
    yield b"UNIRAST\0" + struct.pack(">I", total) if apple else b"RaS2"
    sheet = 0
    for copy in range(plan.copies):
        seen = 0

        def sides():
            for w, h, data in drawn(source, plan):
                yield fit(w, h, data, depth, plan)
            if each > count:  # The next copy starts on a fresh sheet.
                width, length = plan.dots
                yield (b"\xff" * (width * depth) for _ in range(length))
        for lines in sides():
            seen += 1
            sheet += 1
            back = backside(plan) if two and seen % 2 == 0 else ""
            if back:
                width, length = plan.dots
                _, _, data = turn(width, length, b"".join(lines), depth, back)
                lines = (data[at:at + width * depth] for at in range(0, len(data), width * depth))
            yield (urf if apple else pwg)(plan, sheet, total, back) + pack(lines, depth)
        if seen != each:
            raise Undrawable("The document ended early")
