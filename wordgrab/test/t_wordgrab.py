"""Word Grab's reader on pictures drawn here: words, their places, the way they'd be typed, links, and its own seal.

make -C wordgrab test, inside tools/testguard. It never sees a screen or a clipboard.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
READER = os.environ.get("WORDGRAB", str(HERE.parent / "build/wordgrab"))
FONTS = Path("/usr/share/fonts")
SANS = FONTS / "noto/NotoSans-Regular.ttf"
MONO = FONTS / "TTF/MesloLGLDZNerdFontMono-Regular.ttf"

# A QR code for https://example.com/map, a row a word.
CODE = """1fc597f 1054f41 174145d 175de5d 174895d 105b641 1fd557f 000e500 1f7a8aa 0a358a2 1774f2b 0aa1761 016ded7
1a0092a 14c367b 133e7f1 1052df4 001d318 1fd8157 104d51a 1755ff7 175c6df 175b20d 105a1b9 1fdf0ff"""
# https://evil.example\@good.com
DRESSED = """1fc487f 1044141 174e35d 1757b5d 175295d 104c541 1fd557f 000b000 18ede18 08066be 0b696eb 0836429 07ed861
1327f22 14e973b 15244ed 13d57f4 0016110 1fdad51 1052310 1747ff6 174a4c3 1748d0d 105a5b1 1fdd3c9"""


def ask(raw):
    return subprocess.run([READER, str(HERE.parent / "models/letters.net")], input=raw, capture_output=True, timeout=20)


def read(picture):
    done = ask(b"BROSPIX %d %d\n" % picture.size + picture.convert("RGBX").tobytes())
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def typed(page):
    return "".join(before + text for text, before, *_ in page["words"])


def draw(lines, font=SANS, size=16, ink="black", ground="white", step=24, wide=640):
    picture = Image.new("RGB", (wide, 30 + step * len(lines)), ground)
    pen, letters = ImageDraw.Draw(picture), ImageFont.truetype(str(font), size)
    for i, line in enumerate(lines):
        pen.text((20, 12 + i * step), line, font=letters, fill=ink)
    return picture


def poster(code):
    picture = Image.new("RGB", (900, 220), "white")
    picture.paste(draw(["", "", "Scan for the map"], step=40), (200, 20))
    for y, row in enumerate(code.split()):
        for x in range(25):
            if int(row, 16) >> (24 - x) & 1:
                picture.paste("black", (20 + x * 7, 20 + y * 7, 27 + x * 7, 27 + y * 7))
    return picture


@unittest.skipUnless(SANS.exists() and MONO.exists(), "the house fonts are not here")
class Reader(unittest.TestCase):
    def test_words_come_with_their_places_in_any_color(self):
        for ink, ground in (("black", "white"), ("#ff5adc", "#120e1e"), ("#1010c0", "#d8d060")):
            page = read(draw(["The gate opens at noon"], ink=ink, ground=ground))
            self.assertEqual(typed(page), "The gate opens at noon")
            x, y, w, h = page["words"][1][2:6]
            left = 20 + ImageFont.truetype(str(SANS), 16).getlength("The ")
            self.assertTrue(abs(x - left) < 5 and 12 <= y < 24 and 20 < w < 45 and 8 < h < 22, page["words"][1])

    def test_a_paragraph_is_one_line_and_a_list_is_not(self):
        story = ["Visitors walk down the long stairs to reach the lamp, and the wind",
                 "has been known to carry a hat from there to the other shore."]
        self.assertEqual(typed(read(draw(story))), " ".join(story))
        chores = ["Bread", "Milk and eggs", "Lamp oil"]
        self.assertEqual(typed(read(draw(chores))), "\n".join(chores))

    def test_code_keeps_its_indents(self):
        code = ["for name in list(names):", "    if name.lower():", "        print(name, total)", "    left = count - 1", "    say(\"Quiet, {}!\" + name)"]
        self.assertEqual(typed(read(draw(code, MONO, 15))), "\n".join(code))

    def test_links_say_where_they_go_and_numbers_are_whole(self):
        page = read(draw(["Write to keeper@example.com or see www.example.com/history", "Call (555) 010-0142 before noon"]))
        found = {thing["kind"]: thing for thing in page["things"]}
        self.assertEqual((found["link"]["open"], found["link"]["note"]), ("https://www.example.com/history", "www.example.com"))
        self.assertEqual((found["mail"]["text"], found["phone"]["text"]), ("keeper@example.com", "(555) 010-0142"))
        first, last = found["phone"]["words"]
        self.assertEqual([w[0] for w in page["words"][first:last + 1]], ["(555)", "010-0142"])

    def test_a_price_keeps_its_dot_and_a_table_its_cells(self):
        picture = Image.new("RGB", (560, 130), "white")
        pen, letters = ImageDraw.Draw(picture), ImageFont.truetype(str(SANS), 16)
        rows = [("Part", "Count", "Price"), ("Lamp oil", "4", "12.50"), ("Rope", "2", "8.75"), ("Lens", "1", "310.00")]
        for i, row in enumerate(rows):
            for x, cell in zip((20, 240, 400), row):
                pen.text((x, 12 + i * 26), cell, font=letters, fill="black")
        self.assertEqual(typed(read(picture)), "\n".join("\t".join(row) for row in rows))

    def test_a_date_reads_whole_at_any_size_and_place(self):
        for size in (18, 36, 51, 66):
            for down in range(3):
                picture = Image.new("RGB", (size * 13, size * 2 + 60), "#28143c")
                ImageDraw.Draw(picture).text((20, 20 + down), "Saturday, January 16", font=ImageFont.truetype(str(SANS), size), fill="#dc7896")
                self.assertEqual(typed(read(picture)), "Saturday, January 16", (size, down))

    def test_a_streak_of_light_behind_glass_is_not_a_word(self):
        for blur, wide in ((14, 30), (18, 30), (24, 20)):
            picture = Image.new("RGB", (900, 500), "#100a20")
            ImageDraw.Draw(picture).line([(0, 420), (300, 330), (600, 300), (900, 380)], fill="#8a7a90", width=wide, joint="curve")
            picture = picture.filter(ImageFilter.GaussianBlur(blur))
            ImageDraw.Draw(picture).text((40, 60), "Rain or shine", font=ImageFont.truetype(str(SANS), 24), fill="white")
            self.assertEqual(typed(read(picture)), "Rain or shine", (blur, wide))

    def test_a_qr_code_opens_and_leaves_the_words_beside_it(self):
        page = read(poster(CODE))
        self.assertEqual(typed(page), "Scan for the map")
        self.assertEqual([thing["open"] for thing in page["things"]], ["https://example.com/map"])

    def test_a_link_dressed_as_another_place_does_not_open(self):
        page = read(poster(DRESSED))  # a browser goes to evil.example, and the tray would have said good.com
        self.assertEqual([(thing["kind"], thing["text"], thing["open"]) for thing in page["things"]], [("text", r"https://evil.example\@good.com", "")])

    def test_a_long_link_shows_whose_it_is(self):
        thing = read(draw(["https://example.com.account.login.evil.example"]))["things"][0]
        self.assertEqual(thing["note"], "…count.login.evil.example")

    def test_a_line_may_end_in_a_number(self):
        for line in ("12", "Room 12", "Page 1 of 16", "Total 4 71"):
            self.assertEqual(typed(read(draw([line]))), line)

    def test_nothing_to_read_is_no_words(self):
        self.assertEqual(read(Image.new("RGB", (300, 200), "#204060")), {"words": [], "things": []})

    def test_the_reader_a_release_carries_is_made_from_this_source(self):
        rows = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(HERE.parent)}\n"
                for path in (HERE.parent / "Makefile", *sorted((HERE.parent / "engine").iterdir()))]
        self.assertEqual((HERE.parent / "prebuilt/source").read_text().split()[0], hashlib.sha256("".join(rows).encode()).hexdigest(),
                         "run make -C wordgrab ready in the package builder and commit prebuilt/")
        notes = subprocess.run(["readelf", "-nW", HERE.parent / "prebuilt/wordgrab"], text=True, capture_output=True, check=True).stdout
        self.assertRegex(notes, r"x86 ISA needed: x86-64-baseline[,\n]")

    def test_a_broken_picture_ends_it(self):
        for raw in (b"", b"BROSPIX 9 9\n123", b"BROSPIX -4 9\n", b"BROSPIX 99999999 99999999\n", b"PNG"):
            done = ask(raw)
            self.assertTrue(done.returncode > 0 and not done.stdout, (raw, done))


if __name__ == "__main__":
    unittest.main()
