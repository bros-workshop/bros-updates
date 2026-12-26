#!/usr/bin/python3 -I
"""make-files.py DIR: one small file of every kind Quick Peek shows, made here with FFmpeg and Pillow. Nobody's own files."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os, pathlib, shutil, struct, subprocess, sys, tarfile, zipfile
from PIL import Image, ImageDraw

out = pathlib.Path(sys.argv[1])
root = pathlib.Path(__file__).resolve().parents[2]
out.mkdir(parents=True, exist_ok=True)
wall = Image.open(root / "qoopa/assets/house-stock.jpg").convert("RGB")


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-threads", "2", *map(str, args)], check=True)


def scene(w, h):
    """The house wallpaper with a sun, so up, down, left and right can be told apart."""
    k = max(w / wall.width, h / wall.height)
    im = wall.resize((int(wall.width * k) + 1, int(wall.height * k) + 1), Image.LANCZOS).crop((0, 0, w, h))
    d = ImageDraw.Draw(im)
    r = h // 9
    d.ellipse((w // 5 - r, h // 3 - r, w // 5 + r, h // 3 + r), fill=(255, 214, 90))
    return im


def box(kind, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", len(body) + 8, kind) + body


def full(kind, flags, *parts, version=0):
    return box(kind, struct.pack(">I", version << 24 | flags), *parts)


def inner(data, kind):
    at = data.index(kind) - 4
    return data[at:at + struct.unpack_from(">I", data, at)[0]]


def heic(path, im, side=512, turn=0):
    """A phone's photo: HEVC tiles, a grid that says where they go, and which way up it was held."""
    w, h = im.size
    cols, rows = -(-w // side), -(-h // side)
    sheet = Image.new("RGB", (cols * side, rows * side))
    sheet.paste(im, (0, 0))
    tiles = []
    for i in range(cols * rows):
        x, y = i % cols * side, i // cols * side
        sheet.crop((x, y, x + side, y + side)).save(out / ".tile.png")
        ff("-i", out / ".tile.png", "-frames:v", 1, "-c:v", "libx265", "-crf", 20, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-color_range", "pc",
           "-x265-params", "log-level=none:info=0", "-tag:v", "hvc1", out / ".tile.mp4")
        mp4 = (out / ".tile.mp4").read_bytes()
        config = inner(mp4, b"hvcC")
        tiles.append(inner(mp4, b"mdat")[8:])
    os.unlink(out / ".tile.png"), os.unlink(out / ".tile.mp4")
    n = len(tiles)
    grid = struct.pack(">BBBBHH", 0, 0, rows - 1, cols - 1, w, h)
    props = [config, full(b"ispe", 0, struct.pack(">II", side, side)), full(b"ispe", 0, struct.pack(">II", w, h)), box(b"irot", bytes([turn]))]
    infe = b"".join(full(b"infe", 1, struct.pack(">HH4s", i + 1, 0, b"hvc1"), b"\0", version=2) for i in range(n))
    infe += full(b"infe", 0, struct.pack(">HH4s", n + 1, 0, b"grid"), b"\0", version=2)
    ipma = struct.pack(">I", n + 1) + b"".join(struct.pack(">HBBB", i + 1, 2, 0x81, 2) for i in range(n)) + struct.pack(">HBBB", n + 1, 2, 3, 0x84)

    def meta(start):
        at, loc = start + 8, struct.pack(">BBH", 0x44, 0, n + 1)
        for i, t in enumerate(tiles + [grid]):
            loc += struct.pack(">HHHII", i + 1, 0, 1, at, len(t))
            at += len(t)
        return full(b"meta", 0, full(b"hdlr", 0, struct.pack(">I4s12x", 0, b"pict"), b"\0"), full(b"pitm", 0, struct.pack(">H", n + 1)), full(b"iloc", 0, loc),
                    full(b"iinf", 0, struct.pack(">H", n + 1), infe), full(b"iref", 0, box(b"dimg", struct.pack(f">HH{n}H", n + 1, n, *range(1, n + 1)))),
                    box(b"iprp", box(b"ipco", *props), full(b"ipma", 0, ipma)))

    ftyp = box(b"ftyp", b"heic\0\0\0\0mif1heic")
    path.write_bytes(ftyp + meta(len(ftyp) + len(meta(0))) + box(b"mdat", *tiles, grid))


photo = scene(4032, 3024)
exif = Image.Exif()
exif[0x112] = 1
exif.get_ifd(0x8769)[0x9003] = "2026:07:04 21:14:05"
photo.save(out / "01 Fourth of July.jpg", quality=95, exif=exif)
lying = photo.transpose(Image.Transpose.ROTATE_90)
exif = Image.Exif()
exif[0x112] = 6
lying.save(out / "02 Held upright.jpg", quality=88, exif=exif)
heic(out / "03 From a phone.heic", scene(1600, 1200))
heic(out / "04 Phone on its side.heic", scene(1024, 768).transpose(Image.Transpose.ROTATE_90), turn=3)
scene(1500, 1000).save(out / "05 Web.webp", quality=80)
frames = []
for i in range(24):
    im = scene(480, 300)
    ImageDraw.Draw(im).rectangle((i * 18, 220, i * 18 + 40, 260), fill=(56, 217, 222))
    frames.append(im.quantize(128))
frames[0].save(out / "06 Moving.gif", save_all=True, append_images=frames[1:], duration=50, loop=0)
(out / "07 Drawing.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80"><path d="M10 70 L60 10 L110 70 Z" fill="none" '
                                    'stroke="#102" stroke-width="6"/><circle cx="60" cy="48" r="12" fill="#f45"/></svg>')
logo = Image.new("RGBA", (640, 420), (0, 0, 0, 0))
ImageDraw.Draw(logo).polygon([(90, 340), (320, 60), (550, 340)], outline=(240, 245, 255, 255), width=22)
logo.save(out / "08 See-through.png")
scene(1280, 720).save(out / ".film.png")
ff("-loop", 1, "-i", out / ".film.png", "-f", "lavfi", "-i", "sine=frequency=330:duration=6", "-t", 6, "-r", 30, "-vf",
   "drawbox=x='mod(t*240,1200)':y=560:w=80:h=80:color=0x38d9de:t=fill", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", out / "09 Kickflip.mp4")
os.unlink(out / ".film.png")
cover = scene(700, 700)
cover.save(out / ".cover.jpg")
ff("-f", "lavfi", "-i", "aevalsrc='0.6*sin(2*PI*220*t)*(0.25+0.75*abs(sin(t*0.35)))*(0.4+0.6*abs(sin(t*2.1)))':d=75", "-i", out / ".cover.jpg", "-map", "0", "-map", "1", "-c:a", "libmp3lame",
   "-b:a", "128k", "-metadata", "title=Midnight Sidewalk", "-metadata", "artist=The Griptapes", "-metadata", "album=Curb Appeal", "-disposition:v", "attached_pic", out / "10 Midnight Sidewalk.mp3")
os.unlink(out / ".cover.jpg")
ff("-i", out / "10 Midnight Sidewalk.mp3", "-map", "0:a", "-map_metadata", -1, "-t", 20, out / "11 no cover.flac")
(out / "20 Skate plan.md").write_text((root / "peek/test/plan.md").read_text())
shutil.copy(root / "quoin/quoin.py" if (root / "quoin/quoin.py").is_file() else __file__, out / "21 kickflip.py")
shutil.copy(root / "peek/src/scale.c", out / "22 scale.c")
(out / "23 Note to self.txt").write_text("Ask the shop about the wrench.\n\nThe small one, not the big one. It was on the bench on Tuesday and now it isn't.\n\n- grip tape\n- four bearings\n- candles\n")
(out / "24 Lined up.log").write_text("".join(f"12:{i // 60:02d}:{i % 60:02d}  wheel {i % 4 + 1}   {i * 7 % 61:4d} rpm   ok\n" for i in range(4000)))
(out / "25 Old Windows note.txt").write_bytes("Caf\u00e9 at noon \u2013 bring the \u20ac20 I owe you.\r\nJos\u00e9".encode("cp1252"))
with zipfile.ZipFile(out / "30 Trip photos.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for i in range(1, 15):
        z.writestr(f"Trip/Day {i // 5 + 1}/IMG_{i:04d}.jpg", os.urandom(20000 * i))
    z.writestr("Trip/Read me.txt", "The good ones are from day two.\n" * 40)
    z.writestr("Trip/Songs/Midnight Sidewalk.mp3", os.urandom(300000))
with tarfile.open(out / "31 source.tar.xz", "w:xz") as t:
    t.add(root / "peek/src", "peek/src"), t.add(root / "peek/dolphin", "peek/dolphin")
folder = out / "32 Road trip"
for name, size in (("Day 1/IMG_0001.jpg", 400000), ("Day 1/IMG_0002.jpg", 700000), ("Day 2/clip.mp4", 5000000), ("Music/a/b/song.flac", 1500000), ("Plan.md", 700), ("Budget.ods", 9000),
                   ("map.pdf", 220000), ("IMG_2.jpg", 90000), ("IMG_10.jpg", 80000), ("wheel.stl", 60000), (".hidden", 10), ("fix.py", 1200)):
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(bytes(size))
sys.path.insert(0, str(root / "peek/test"))
import make_office  # noqa: E402
make_office.word(out / "40 Ramp plan.docx", scene(960, 540))
make_office.sheet(out / "41 Ramp budget.xlsx")
make_office.slides(out / "42 Ramp talk.pptx", scene(960, 540))
make_office.book(out / "43 low-river.epub", scene(420, 560))
