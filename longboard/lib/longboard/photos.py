"""A picture without its story: where and when it was taken, with what, and by whom.

`bare` takes a picture's bytes and returns them with only what draws it: the pixels as they are, never recompressed,
the color profile, and which way up it goes. Each kind has a list of parts to keep, so a tag nobody thought of here
stays behind too, and so does whatever a phone puts after the picture (a second one, or a short film).
Python alone: nothing to install, and no other program reads a stranger's picture."""
import re
import struct
import zlib

MARKER = re.compile(rb"\xff[^\x00\xff\xd0-\xd7]")     # inside JPEG scan data: not an escaped FF, not a restart
PNG = b"\x89PNG\r\n\x1a\n"
PNG_KEEP = {b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"cICP", b"mDCV", b"cLLI", b"bKGD", b"hIST", b"tRNS", b"pHYs",
            b"sPLT", b"acTL", b"fcTL", b"fdAT"}       # and every chunk PNG calls critical
WEBP_KEEP = {b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}
JXL = b"\0\0\0\x0cJXL \r\n\x87\n"
JXL_KEEP = {b"JXL ", b"ftyp", b"jxll", b"jxli", b"jxlc", b"jxlp"}


def bare(data: bytes) -> bytes:
    """ValueError when the bytes are not a whole picture of the kind they start as."""
    try:
        if data.startswith(b"\xff\xd8"):
            return _jpeg(data)
        if data.startswith(PNG):
            return _png(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data)
        if data.startswith(JXL):
            return _jxl(data)
        if data.startswith(b"\xff\x0a"):
            return data                               # a JPEG XL image with nothing around it
    except (struct.error, IndexError):
        pass
    raise ValueError("not a whole picture")


def _turn(tiff: bytes) -> int:
    """The Orientation tag in a block of camera tags: 1 is the right way up already."""
    tiff = tiff.removeprefix(b"Exif\0\0")
    order = {b"II*\0": "<", b"MM\0*": ">"}.get(tiff[:4])
    if order:
        try:
            at, = struct.unpack_from(order + "I", tiff, 4)
            count, = struct.unpack_from(order + "H", tiff, at)
            for i in range(count):
                tag, kind, _n, value = struct.unpack_from(order + "HHIH", tiff, at + 2 + 12 * i)
                if tag == 0x112 and kind == 3 and 1 <= value <= 8:
                    return value
        except struct.error:
            pass
    return 1


def _only_turn(turn: int) -> bytes:
    """Camera tags that say which way up, and nothing else."""
    return struct.pack("<4sIHHHIHHI", b"II*\0", 8, 1, 0x112, 3, 1, turn, 0, 0)


def _jpeg(data: bytes) -> bytes:
    out, at, drawing, turned = [data[:2]], 2, False, False
    while found := MARKER.search(data, at):
        if drawing:
            out.append(data[at:found.start()])
        at, kind = found.end(), data[found.end() - 1]
        if kind == 0xd9:
            out.append(b"\xff\xd9")                   # what follows the end is another picture, or a film
            return b"".join(out)
        if kind in (0x01, 0xd8):
            continue
        size, = struct.unpack_from(">H", data, at)
        part = data[at:at + size]
        if size < 2 or len(part) < size:
            raise ValueError("a part is cut short")
        at, body, drawing = at + size, part[2:], kind == 0xda
        if kind == 0xe1 and body.startswith(b"Exif\0\0") and not turned:
            turned = True
            if (turn := _turn(body)) != 1:
                tag = b"Exif\0\0" + _only_turn(turn)
                out.append(b"\xff\xe1" + struct.pack(">H", len(tag) + 2) + tag)
        keep = {0xe0: b"JFIF\0", 0xe2: b"ICC_PROFILE\0", 0xee: b"Adobe"}.get(kind)
        if keep and body.startswith(keep) or not (0xe0 <= kind <= 0xef or kind == 0xfe):
            out += b"\xff" + bytes([kind]), part
    if not drawing:
        raise ValueError("no picture inside")
    return b"".join([*out, data[at:]])                # a download that stopped halfway still shows its first half


def _png(data: bytes) -> bytes:
    out, at = [PNG], len(PNG)
    while True:
        size, kind = struct.unpack_from(">I4s", data, at)
        end = at + 12 + size
        if end > len(data):
            raise ValueError("a part is cut short")
        if not kind[0] & 32 or kind in PNG_KEEP:
            out.append(data[at:end])
        elif kind == b"eXIf" and (turn := _turn(data[at + 8:end - 4])) != 1:
            tag = kind + _only_turn(turn)
            out.append(struct.pack(">I", len(tag) - 4) + tag + struct.pack(">I", zlib.crc32(tag)))
        if kind == b"IEND":
            return b"".join(out)
        at = end


def _webp(data: bytes) -> bytes:
    end, = struct.unpack_from("<I", data, 4)
    out, at, turn = [], 12, 1
    while at + 8 <= min(end + 8, len(data)):
        kind, size = struct.unpack_from("<4sI", data, at)
        body = data[at + 8:at + 8 + size]
        if len(body) < size:
            raise ValueError("a part is cut short")
        if kind in WEBP_KEEP:
            out.append([kind, body])
        elif kind == b"EXIF" and turn == 1:
            turn = _turn(body)
        at += 8 + size + size % 2
    if not out:
        raise ValueError("no picture inside")
    if out[0][0] == b"VP8X":                          # its first byte says which extras follow: EXIF is 8, XMP is 4
        out[0][1] = bytes([out[0][1][0] & ~12 | (8 if turn != 1 else 0)]) + out[0][1][1:]
        if turn != 1:
            out.append([b"EXIF", _only_turn(turn)])
    packed = b"WEBP" + b"".join(k + struct.pack("<I", len(b)) + b + b"\0" * (len(b) % 2) for k, b in out)
    return b"RIFF" + struct.pack("<I", len(packed)) + packed


def _jxl(data: bytes) -> bytes:
    """The image keeps its own turn and color profile. The camera's tags and the recipe for the JPEG it once was, which
    holds that file's tags too, sit in boxes beside it."""
    out, at, image = [], 0, False
    while at < len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        if size == 1:
            size, = struct.unpack_from(">Q", data, at + 8)
        end = at + size if size else len(data)
        if size and size < 8 or end > len(data):
            raise ValueError("a part is cut short")
        if kind in JXL_KEEP:
            out.append(data[at:end])
            image = image or kind in (b"jxlc", b"jxlp")
        at = end
    if not image:
        raise ValueError("no picture inside")
    return b"".join(out)
