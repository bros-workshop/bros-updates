"""The BrOS boot-menu font: a Limine `term_font` (code page 437, 256 glyphs, 8 x 16 dots, 1 bit, 4096 bytes).

Letters, digits and punctuation are JetBrains Mono NL Bold (the house terminal face; SIL OFL 1.1) rendered by
FreeType's hinted monochrome rasterizer at 14 px on a row-12 baseline, which is the crispest of the weights and
sizes tried (dropin/NOTES.md, round 6). Everything Limine draws as structure is drawn here by hand so it joins
up across cells: the box-drawing lines of the entry tree (├ └ │ ─; Flanterm repeats column 8 of 0xC0-0xDF into
the spacing column, so horizontals run on), the ► after the branch, the ↑↑↑ / ↓↓↓ scroll marks, blocks and
shades. The font is generated at install time from the installed TTF (ttf-jetbrains-mono), so no font file is
distributed by this repo; the OFL travels with it onto the ESP (see LICENSES.md).
"""
import os

import numpy as np

H = 16
BASE = 12
SIZE = 14
TTF_CANDIDATES = ["/usr/share/fonts/TTF/JetBrainsMonoNL-Bold.ttf", "/usr/share/fonts/TTF/JetBrainsMono-Bold.ttf"]
OFL_CANDIDATES = ["/usr/share/licenses/ttf-jetbrains-mono/LICENSE", "/usr/share/licenses/ttf-jetbrains-mono/OFL.txt"]

# rows/columns of the drawn line work (8 x 16 cell): vertical stem at column 3, horizontal at row 8
VX, HY = 3, 8


def find_ttf():
    for p in TTF_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


def _ttf_glyph(font, ch):
    from PIL import Image, ImageDraw
    im = Image.new("1", (8, H), 0)
    dr = ImageDraw.Draw(im)
    dr.fontmode = "1"
    w = font.getlength(ch)
    dr.text(((8 - w) / 2, BASE), ch, fill=1, font=font, anchor="ls")
    return np.array(im, bool)


def _box(up=0, down=0, left=0, right=0):
    """A box-drawing glyph: each arm 0 (none), 1 (single) or 2 (double)."""
    g = np.zeros((H, 8), bool)

    def vline(x, y0, y1):
        g[y0:y1, x] = True

    def hline(y, x0, x1):
        g[y, x0:x1] = True
    for arm, kind in (("u", up), ("d", down), ("l", left), ("r", right)):
        if not kind:
            continue
        offs = [0] if kind == 1 else [-1, 1]
        for o in offs:
            if arm == "u":
                vline(VX + o, 0, HY + (1 if kind == 1 else 0) + (o if kind == 2 else 0))
            elif arm == "d":
                vline(VX + o, HY - (o if kind == 2 else 0), H)
            elif arm == "l":
                hline(HY + o, 0, VX + 1 + (o if kind == 2 else 0))
            else:
                hline(HY + o, VX - (o if kind == 2 else 0), 8)
    return g


# code page 437 0xB3-0xDA: (up, down, left, right)
BOX = {
    0xB3: (1, 1, 0, 0), 0xB4: (1, 1, 1, 0), 0xB5: (1, 1, 2, 0), 0xB6: (2, 2, 1, 0), 0xB7: (0, 2, 1, 0),
    0xB8: (0, 1, 2, 0), 0xB9: (2, 2, 2, 0), 0xBA: (2, 2, 0, 0), 0xBB: (0, 2, 2, 0), 0xBC: (2, 0, 2, 0),
    0xBD: (2, 0, 1, 0), 0xBE: (1, 0, 2, 0), 0xBF: (0, 1, 1, 0), 0xC0: (1, 0, 0, 1), 0xC1: (1, 0, 1, 1),
    0xC2: (0, 1, 1, 1), 0xC3: (1, 1, 0, 1), 0xC4: (0, 0, 1, 1), 0xC5: (1, 1, 1, 1), 0xC6: (1, 1, 0, 2),
    0xC7: (2, 2, 0, 1), 0xC8: (2, 0, 0, 2), 0xC9: (0, 2, 0, 2), 0xCA: (2, 0, 2, 2), 0xCB: (0, 2, 2, 2),
    0xCC: (2, 2, 0, 2), 0xCD: (0, 0, 2, 2), 0xCE: (2, 2, 2, 2), 0xCF: (1, 0, 2, 2), 0xD0: (2, 0, 1, 1),
    0xD1: (0, 1, 2, 2), 0xD2: (0, 2, 1, 1), 0xD3: (2, 0, 0, 1), 0xD4: (1, 0, 0, 2), 0xD5: (0, 1, 0, 2),
    0xD6: (0, 2, 0, 1), 0xD7: (2, 2, 1, 1), 0xD8: (1, 1, 2, 2), 0xD9: (1, 0, 1, 0), 0xDA: (0, 1, 0, 1),
}


def _pattern(rows, top):
    g = np.zeros((H, 8), bool)
    for i, r in enumerate(rows):
        g[top + i] = [c == "#" for c in r]
    return g


# hand-drawn marks (house style: hard, faceted, symmetric on a 2-dot stem)
MARKS = {
    0x10: (["##......", "###.....", "####....", "#####...", "######..", "#####...", "####....", "###.....",
            "##......"], HY - 4),                                         # ► wedge (follows ──)
    0x11: (["......##", ".....###", "....####", "...#####", "..######", "...#####", "....####", ".....###",
            "......##"], HY - 4),                                         # ◄
    0x18: (["...##...", "..####..", ".######.", "###..###", "##.##.##", "...##...", "...##...", "...##...",
            "...##...", "...##...", "...##..."], 2),                       # ↑
    0x19: (["...##...", "...##...", "...##...", "...##...", "...##...", "...##...", "##.##.##", "###..###",
            ".######.", "..####..", "...##..."], 3),                       # ↓
    0x1A: (["....#...", "....##..", "########", "########", "....##..", "....#..."], HY - 3),   # →
    0x1B: (["...#....", "..##....", "########", "########", "..##....", "...#...."], HY - 3),   # ←
    0x1E: (["...##...", "..####..", ".######.", "########"], HY - 2),     # ▲
    0x1F: (["########", ".######.", "..####..", "...##..."], HY - 2),     # ▼
}


def build(ttf=None):
    """bytes(4096): the font, glyph i at [16 i, 16 i + 16), one byte per row, MSB = leftmost dot."""
    from PIL import ImageFont
    ttf = ttf or find_ttf()
    font = ImageFont.truetype(ttf, SIZE) if ttf else None
    glyphs = np.zeros((256, H, 8), bool)
    import codecs
    for i in range(0x20, 0x100):
        if i == 0x7F:
            continue
        ch = codecs.decode(bytes([i]), "cp437")
        if font is not None and (0x21 <= i <= 0x7E or 0x80 <= i <= 0xAF or 0xE0 <= i <= 0xFE):
            glyphs[i] = _ttf_glyph(font, ch)
    for i, arms in BOX.items():
        glyphs[i] = _box(*arms)
    # shades and blocks
    yy, xx = np.mgrid[0:H, 0:8]
    glyphs[0xB0] = (xx % 4 == 0) & (yy % 2 == 0)
    glyphs[0xB1] = (xx + yy) % 2 == 0
    glyphs[0xB2] = ~((xx % 4 == 2) & (yy % 2 == 1))
    glyphs[0xDB] = True
    glyphs[0xDC] = yy >= H // 2
    glyphs[0xDD] = xx < 4
    glyphs[0xDE] = xx >= 4
    glyphs[0xDF] = yy < H // 2
    glyphs[0xFE] = (yy >= 5) & (yy < 11) & (xx >= 1) & (xx < 7)
    # arrows and marks Limine (or its editor) prints
    for i, (rows, top) in MARKS.items():
        glyphs[i] = _pattern(rows, top)
    glyphs[0x07] = (yy >= 7) & (yy < 10) & (xx >= 2) & (xx < 5)            # •
    if font is not None:                                                    # ○ (0x09): the font's own O
        glyphs[0x09] = _ttf_glyph(font, "O")
    return np.packbits(glyphs.reshape(256 * H, 8), axis=1).reshape(-1).tobytes()


def ofl_text():
    for p in OFL_CANDIDATES:
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read()
    return None


def preview(font_bytes, scale=3, fg=(56, 217, 222), bg=(11, 13, 18)):
    """All 256 glyphs, 16 x 16, as an RGB array (for docs)."""
    g = np.unpackbits(np.frombuffer(font_bytes, np.uint8)).reshape(256, H, 8).astype(bool)
    sheet = np.zeros((16 * (H + 2), 16 * 10), bool)
    for i in range(256):
        r, c = divmod(i, 16)
        sheet[r * (H + 2):r * (H + 2) + H, c * 10:c * 10 + 8] = g[i]
    rgb = np.where(sheet[..., None], np.array(fg, np.uint8), np.array(bg, np.uint8))
    return np.repeat(np.repeat(rgb, scale, 0), scale, 1)
