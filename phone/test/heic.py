"""A HEIC the way an iPhone writes one: HEVC tiles in a grid, a quarter turn, and a small thumbnail beside it."""
# testguard: not-an-entry-point
import struct
import subprocess
import tempfile


def box(name, *parts, full=None):
    body = (struct.pack(">I", full) if full is not None else b"") + b"".join(parts)
    return struct.pack(">I", 8 + len(body)) + name + body


def inside(data, *path):
    """The body of a box, by its path."""
    for name in path:
        at = 0
        while data[at + 4:at + 8] != name:
            at += struct.unpack_from(">I", data, at)[0]
        data = data[at + 8:at + struct.unpack_from(">I", data, at)[0]]
        data = data[78:] if name == b"hvc1" else data[8:] if name == b"stsd" else data
    return data


def make(film, columns, rows, wide, high, tile=512, turn=3):
    """`film` is an ffmpeg source of the whole picture. `turn` counts quarter turns to the left, as in the file."""
    cut = f"scale={columns * tile}:{rows * tile},untile={columns}x{rows}"
    with tempfile.NamedTemporaryFile(suffix=".mp4") as out:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", film, "-frames:v", str(columns * rows), "-vf", cut, "-pix_fmt", "yuv420p",
                        "-c:v", "libx265", "-x265-params", "keyint=1:log-level=none", "-tag:v", "hvc1", out.name], capture_output=True, check=True, timeout=60)
        film = out.read()
    table = (b"moov", b"trak", b"mdia", b"minf", b"stbl")
    setup = box(b"hvcC", inside(film, *table, b"stsd", b"hvc1", b"hvcC"))
    sizes, data, pieces = inside(film, *table, b"stsz"), inside(film, b"mdat"), []
    for size in struct.unpack_from(f">{columns * rows}I", sizes, 12):
        pieces.append(data[:size])
        data = data[size:]
    assert len(pieces) == columns * rows
    grid = len(pieces) + 1
    pieces.append(struct.pack(">BBBBHH", 0, 0, rows - 1, columns - 1, wide, high))
    pieces.append(pieces[0])       # the thumbnail
    kinds = [b"hvc1"] * (grid - 1) + [b"grid", b"hvc1"]
    entries = b"".join(box(b"infe", struct.pack(">HH", n + 1, 0) + kind + b"\0", full=0x02000000 | (kind == b"hvc1")) for n, kind in enumerate(kinds))
    parts = [setup, box(b"ispe", struct.pack(">II", tile, tile), full=0), box(b"ispe", struct.pack(">II", wide, high), full=0), box(b"irot", bytes([turn]))]
    ties = b"".join(struct.pack(">HBBB", n, 2, 0x81, 2) for n in range(1, grid)) + struct.pack(">HBBB", grid, 2, 3, 0x84) + struct.pack(">HBBB", grid + 1, 2, 0x81, 2)
    head = box(b"ftyp", b"heic\0\0\0\0mif1heic")

    def meta(start):
        places, at = b"", start
        for n, piece in enumerate(pieces):
            places += struct.pack(">HHHII", n + 1, 0, 1, at, len(piece))
            at += len(piece)
        return box(b"meta", box(b"hdlr", b"\0\0\0\0pict" + bytes(13), full=0), box(b"pitm", struct.pack(">H", grid), full=0),
                   box(b"iloc", struct.pack(">HH", 0x4400, len(pieces)) + places, full=0),
                   box(b"iinf", struct.pack(">H", len(pieces)) + entries, full=0),
                   box(b"iref", box(b"dimg", struct.pack(">HH", grid, grid - 1) + b"".join(struct.pack(">H", n) for n in range(1, grid))),
                                box(b"thmb", struct.pack(">HHH", grid + 1, 1, grid)), full=0),
                   box(b"iprp", box(b"ipco", *parts), box(b"ipma", struct.pack(">I", grid + 1) + ties, full=0)), full=0)
    start = len(head) + len(meta(0)) + 8
    return head + meta(start) + box(b"mdat", *pieces)
