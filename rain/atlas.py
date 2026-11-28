"""Bake ink and bloom masks. No font or atlas is bundled in the release."""
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

font = ImageFont.truetype("/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc", 54)
glyphs = "".join(map(chr, range(0xff66, 0xff9e))) + "0123456789Z:・.=*+-<>|"
with Path(sys.argv[1]).open("wb") as out:
    for ch in glyphs:
        img = Image.new("L", (52, 64))
        box = font.getbbox(ch)
        ImageDraw.Draw(img).text(((52 - box[2] - box[0]) // 2, (64 - box[3] - box[1]) // 2),
                                 ch, 255, font)
        for depth, blur in enumerate((2.3, 1.1, 0.25)):
            ink = img.filter(ImageFilter.GaussianBlur(blur))
            glow = img.filter(ImageFilter.GaussianBlur(4.3))
            out.write(bytes(min(255, int(255 * ((i * .84 + g * 1.25) / 255) ** .57)) for i, g in zip(ink.tobytes(), glow.tobytes())))
