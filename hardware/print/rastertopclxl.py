#!/usr/bin/python3 -IB
"""A CUPS filter for lasers that speak PCL 6, also called PCL XL: drawn pages in, the printer's own language out.

It runs once per job as CUPS's own user and keeps nothing. Every number below is the language's own, and Ghostscript writes the same ones.
"""
import re
import signal
import struct
import sys

HEADER, ROWS = 1796, 128
SIZES = {(612, 792): 0, (612, 1008): 1, (595, 842): 2, (522, 756): 3, (792, 1224): 4, (842, 1191): 5, (297, 684): 6,
         (279, 540): 7, (459, 649): 8, (312, 624): 9, (516, 729): 11, (499, 709): 12, (420, 595): 16}
RUN = re.compile(rb"(?s)(.)\1{2,127}")


def byte(name, value):
    return bytes((0xc0, value, 0xf8, name))


def word(name, value):
    return struct.pack("<BHBB", 0xc1, value, 0xf8, name)


def pair(name, across, down):
    return struct.pack("<BHHBB", 0xd1, across, down, 0xf8, name)


def packed(data):
    """PackBits: a count and one byte for a run, a count and the bytes themselves for the rest."""
    out, at = bytearray(), 0

    def plain(end):
        for start in range(at, end, 128):
            piece = data[start:min(start + 128, end)]
            out.append(len(piece) - 1)
            out.extend(piece)
    for run in RUN.finditer(data):
        start, end = run.span()
        plain(start)
        out.append(257 - (end - start))
        out.append(data[start])
        at = end
    plain(len(data))
    return bytes(out)


class Page:
    def __init__(self, head):
        def whole(at):
            return struct.unpack_from("<I", head, at)[0]

        def real(at):
            return struct.unpack_from("<f", head, at)[0]
        self.two_sided, self.tumble, self.tray = whole(272), whole(368), whole(324)
        self.dpi, self.size = (whole(276), whole(280)), (real(428), real(432))
        self.width, self.height, self.line = whole(372), whole(376), whole(392)
        # Black dots, or eight bits each of red, green and blue.
        self.color = {(1, 1, 3): False, (8, 24, 1): True}.get((whole(384), whole(388), whole(400)))
        if self.color is None or whole(396) or not self.width or not self.height or self.dpi[0] != self.dpi[1]:
            raise SystemExit("ERROR: This page isn't drawn in a way the printer takes")
        left, top = real(436), self.size[1] - real(448)
        self.at = tuple(max(0, round(edge * dpi / 72)) for edge, dpi in zip((left, top), self.dpi))

    def start(self, number):
        size = next((code for (w, h), code in SIZES.items()
                     if abs(w - self.size[0]) <= 3 and abs(h - self.size[1]) <= 3), None)
        out = byte(40, 0)  # Upright.
        if size is None:
            out += struct.pack("<BffBB", 0xd5, self.size[0] / 72, self.size[1] / 72, 0xf8, 47) + byte(48, 0)
        else:
            out += byte(37, size)
        out += byte(38, self.tray or 1)
        if self.two_sided:
            out += byte(53, 0 if self.tumble else 1) + byte(54, number % 2)
        else:
            out += byte(52, 0)
        return out + b"\x43"

    def band(self, data, first):
        """A strip of the page as one picture. A strip with no color in it goes as gray, so black text uses black toner only."""
        rows, line = len(data) // self.line, self.line
        if not data.strip(b"\xff" if self.color else b"\0"):
            return b""
        if not self.color:
            # Two shades: 0 is paper, 1 is black.
            paint, depth = byte(3, 1) + byte(2, 2) + b"\xc8\xc1\2\0\xff\0\xf8\6\x6a", byte(98, 0) + byte(100, 1)
        else:
            red = data[::3]
            gray = red == data[1::3] == data[2::3]
            if gray:
                data, line = red, line // 3
            paint, depth = byte(3, 1 if gray else 2) + b"\x6a", byte(98, 2) + byte(100, 0)
        if spare := -line % 4:  # Every row ends on a multiple of four bytes.
            data = b"".join(data[at:at + line] + bytes(spare) for at in range(0, len(data), line))
        data = packed(data)
        return (paint + pair(76, self.at[0], self.at[1] + first) + b"\x6b"
                + depth + word(108, self.width) + word(107, rows) + pair(103, self.width, rows) + b"\xb0"
                + word(109, 0) + word(99, rows) + byte(101, 1) + b"\xb1\xfa" + struct.pack("<I", len(data)) + data + b"\xb2")


def session(dpi):
    return (b"\x1b%%-12345X@PJL SET RESOLUTION=%d\r\n@PJL ENTER LANGUAGE=PCLXL\r\n) HP-PCL XL;1;1;Comment BrOS\n" % dpi[0]
            + pair(137, *dpi) + byte(134, 0) + byte(143, 3) + b"\x41" + byte(136, 0) + byte(130, 1) + b"\x48")


def convert(source, send, stopped=lambda: False):
    """Every page of a CUPS raster. A canceled job still ends its page, or the printer would swallow the next job."""
    if source.read(4) != b"3SaR":
        raise SystemExit("ERROR: These pages aren't CUPS raster")
    number = 0
    while len(head := source.read(HEADER)) == HEADER and not stopped():
        page = Page(head)
        if not number:
            send(session(page.dpi))
        send(page.start(number))
        for first in range(0, page.height, ROWS):
            want = min(ROWS, page.height - first) * page.line
            data = source.read(want)
            if len(data) != want or stopped():
                break
            send(page.band(data, first))
        send(word(49, 1) + b"\x44")
        number += 1
        print(f"PAGE: {number} 1", file=sys.stderr, flush=True)
    if number:
        send(b"\x49\x42\x1b%-12345X")


if __name__ == "__main__":
    canceled = []
    signal.signal(signal.SIGTERM, lambda *_: canceled.append(1))
    try:
        with open(sys.argv[6], "rb") if len(sys.argv) > 6 else sys.stdin.buffer as pages:
            convert(pages, sys.stdout.buffer.write, lambda: canceled)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        sys.stderr.close()
        raise SystemExit(1) from None
