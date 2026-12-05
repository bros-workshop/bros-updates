"""Draw the BrOS notice cards and a live preview from the same geometry."""
from functools import lru_cache
import math
from pathlib import Path
import re

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

WIDTH = 490
PAD = 12
GAP = 6
DPI = 2
DEFAULT = {
    "surface": "#151821", "fg": "#f5f8ff", "muted": "#b1bac9",
    "good": "#55ffc2", "warn": "#ffcf63", "bad": "#ff657e",
    "rainbow": ["#66ebff", "#79a9ff", "#cf88ff", "#ff75af", "#ffc176"],
}
TAGS = {"good": "Info", "warn": "Heads-up", "bad": "Problem"}


def palette(deck):
    result = DEFAULT.copy()
    raw = deck.get("palette", {}) if isinstance(deck, dict) else {}
    if not isinstance(raw, dict):
        return result
    for key in DEFAULT.keys() - {"rainbow"}:
        color = raw.get(key)
        if isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            result[key] = color
    colors = raw.get("rainbow")
    if isinstance(colors, list) and 2 <= len(colors) <= 16 and all(
        isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in colors
    ):
        result["rainbow"] = colors
    return result


def xy(points):
    return [(round(x * DPI), round(y * DPI)) for x, y in points]


def rgba(color, alpha):
    return (*ImageColor.getrgb(color), alpha)


@lru_cache(maxsize=12)
def font(face, size):
    path = Path("/usr/share/fonts/TTF") / (face + ".ttf")
    try:
        return ImageFont.truetype(str(path), size * DPI)
    except OSError:
        return ImageFont.load_default(size * DPI)


def wrap(text, face, width):
    """Wrap at spaces, or between glyphs for long paths."""
    lines = []
    while text:
        if face.getlength(text) <= width * DPI:
            lines.append(text)
            break
        end = 1
        while end < len(text) and face.getlength(text[:end + 1]) <= width * DPI:
            end += 1
        split = text.rfind(" ", 0, end + 1)
        if split > 0:
            end = split
        lines.append(text[:end])
        text = text[end:].lstrip()
    return lines


def polygon(draw, points, fill, outline=None):
    draw.polygon(xy(points), fill=fill, outline=outline, width=DPI)


def line(draw, points, fill, width=1):
    draw.line(xy(points), fill=fill, width=max(1, round(width * DPI)), joint="curve")


def hull(w, h, offset=0):
    x, y = PAD, PAD + offset
    return [(x+17,y), (x+w-8,y), (x+w,y+8), (x+w,y+h-21),
            (x+w-21,y+h), (x+7,y+h), (x,y+h-7), (x,y+17)]


@lru_cache(maxsize=24)
def rim(w, h, rainbow):
    size = ((w + 2 * PAD) * DPI, (h + 2 * PAD) * DPI)
    rail = Image.new("RGBA", size)
    draw = ImageDraw.Draw(rail)
    colors = [ImageColor.getrgb(color) for color in rainbow]
    for px in range(size[0]):
        stop = min(len(colors) - 1.0001, max(0, (px / DPI - PAD) / w * (len(colors) - 1)))
        i = int(stop)
        color = tuple(round(a + (b - a) * (stop - i)) for a, b in zip(colors[i], colors[i+1]))
        draw.line((px, 0, px, size[1]), fill=color)
    stroke = Image.new("L", size)
    shape = hull(w, h)
    line(ImageDraw.Draw(stroke), shape + [shape[0]], 230)
    scan = Image.new("L", size)
    draw = ImageDraw.Draw(scan)
    for py in range(size[1]):
        gain = .84 + .16 * math.cos(py / DPI * math.tau / 3)
        draw.line((0, py, size[0], py), fill=round(255 * gain))
    edge = rail.copy()
    edge.putalpha(ImageChops.multiply(stroke, scan))
    rail.putalpha(stroke.filter(ImageFilter.GaussianBlur(4 * DPI)).point(lambda v: round(v * .72)))
    return rail, edge


def image(card, colors, pulse=0, width=WIDTH):
    title = font("OpenSans-SemiBold", 18)
    action = font("OpenSans-Regular", 14)
    code = font("JetBrainsMono-Medium", 12)
    chip = font("JetBrainsMono-SemiBold", 11)
    source = font("OpenSans-SemiBold", 12)
    lines = [
        (wrap(card.title, title, width - 88), title, colors["fg"], 27),
        (wrap(card.step, action, width - 90), action, colors["muted"], 20),
        (wrap(card.detail, code, width - 90), code, colors["rainbow"][0], 18),
    ]
    height = 61 + sum(len(text) * dy for text, _, _, dy in lines)
    size = ((width + 2 * PAD) * DPI, (height + 2 * PAD) * DPI)
    base = Image.new("RGBA", size, (2, 3, 8))
    mask = Image.new("L", size)
    polygon(ImageDraw.Draw(mask), hull(width, height, 4), 150)
    base.putalpha(mask.filter(ImageFilter.GaussianBlur(8 * DPI)))
    shape = hull(width, height)
    glass = Image.new("RGBA", size)
    surface = tuple(round(value * .42 + 5) for value in ImageColor.getrgb(colors["surface"]))
    polygon(ImageDraw.Draw(glass), shape, (*surface, 238))
    base.alpha_composite(glass)
    x, y = PAD, PAD
    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    rainbow = colors["rainbow"]
    polygon(draw, [(x,y+17),(x+17,y),(x+width*.55,y),(x+width*.39,y+35),(x,y+56)], rgba(rainbow[0],17))
    polygon(draw, [(x+width-8,y),(x+width,y+8),(x+width,y+height-21),
                   (x+width-21,y+height),(x+width-48,y+height)], rgba(rainbow[-1],16))
    base.alpha_composite(overlay)
    glow, edge = rim(width, height, tuple(rainbow))
    base.alpha_composite(glow)
    if pulse:
        shine = glow.copy()
        shine.putalpha(glow.getchannel("A").point(lambda value: round(value * pulse)))
        base.alpha_composite(shine)
    base.alpha_composite(edge)
    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    line(draw, [(x+2,y+17),(x+17,y+2),(x+80,y+2)], (245,249,255,146), .65)
    line(draw, [(x+width-2,y+height-39),(x+width-2,y+height-22),
                (x+width-22,y+height-2),(x+width-75,y+height-2)], rgba(rainbow[-1],118), .65)
    severity = card.severity
    accent = colors[severity]
    gx, gy = x+18, y+18
    polygon(draw, [(gx+7,gy),(gx+29,gy),(gx+36,gy+7),(gx+36,gy+29),
                   (gx+29,gy+36),(gx+7,gy+36),(gx,gy+29),(gx,gy+7)], rgba(accent,27), rgba(accent,142))
    for py in range(8, 30, 3):
        line(draw, [(gx+1,gy+py),(gx+4,gy+py)], rgba(accent,85), .5)
    cx, cy = gx + 18, gy + 18
    if severity == "bad":
        glyph = [(cx,cy-8),(cx+8,cy),(cx,cy+8),(cx-8,cy),(cx,cy-8)]
    elif severity == "warn":
        glyph = [(cx,cy-8),(cx+8,cy+7),(cx-8,cy+7),(cx,cy-8)]
    else:
        glyph = [(cx+7.5*math.cos(i*math.tau/24),cy+7.5*math.sin(i*math.tau/24)) for i in range(25)]
    line(draw, glyph, accent, 1.5)
    line(draw, [(cx,cy if severity == "good" else cy-3),(cx,cy+3 if severity == "good" else cy+1)], accent, 1.5)
    dot = cy-3.5 if severity == "good" else cy+3.5
    draw.ellipse(xy([(cx-.9,dot-.9),(cx+.9,dot+.9)]), fill=accent)

    tx, ty = x+66, y+17
    name = TAGS[severity]
    tag_width = math.ceil(chip.getlength(name) / DPI) + 16
    polygon(draw, [(tx+4,ty),(tx+tag_width,ty),(tx+tag_width,ty+16),
                   (tx+tag_width-4,ty+20),(tx,ty+20),(tx,ty+4)], rgba(accent,20), rgba(accent,99))
    draw.text(xy([(tx+8,ty+10)])[0], name, font=chip, fill=accent, anchor="lm")
    draw.text(xy([(tx+tag_width+10,ty+10)])[0], card.source, font=source, fill=colors["muted"], anchor="lm")
    py = y + 45
    for text, face, color, dy in lines:
        for fragment in text:
            draw.text(xy([(tx,py)])[0], fragment, font=face, fill=color, anchor="lt")
            py += dy

    qx, qy = x+width-29, y+26
    polygon(draw, [(qx-10,qy-12),(qx+13,qy-12),(qx+13,qy+8),(qx+9,qy+12),
                   (qx-13,qy+12),(qx-13,qy-9)], rgba(colors["fg"],12), rgba(colors["fg"],80))
    line(draw, [(qx-3,qy-3),(qx+3,qy+3)], colors["muted"], 1.5)
    line(draw, [(qx-3,qy+3),(qx+3,qy-3)], colors["muted"], 1.5)
    base.alpha_composite(overlay)
    return base, (qx-15, qy-15, 30, 30)
